"""Company grants live in each owner's immutable history. Settings supplies live admission."""

import json
from datetime import date, datetime, timezone
from hashlib import sha256
from hmac import compare_digest
from uuid import UUID, uuid5

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import insert, select

from mainsequence.client import ResourceRelease, User
from metatables.compiled_sql.v1 import GuardedStatement
from src.erp.module_access import admission, require_integration

from .admission import read_policy
from .connector_registry import local_target, read_bindings
from .errors import UserPreferencesError
from .identity import connector_request_person
from .integrations import LOCAL_TOKEN_HEADER, SCOPED_WORKFLOWS
from .metatables import ConnectorDeployment, ConnectorInstallation
from .store import configured_store


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    request_uid: UUID
    expected_version: int = Field(strict=True, ge=0)


class Grant(Command):
    binding: str = Field(min_length=1, max_length=240)
    requester_uid: UUID | None = None
    enabled: StrictBool
    expires: AwareDatetime | None = None
    start: date | None = None
    through: date | None = None


def now():
    return datetime.now(timezone.utc)


def timestamp(value):
    dt = datetime.fromisoformat(str(value))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def pages(store, query):
    rows = []
    while True:
        batch = store.read(query.limit(100).offset(len(rows)))
        rows.extend(batch)
        if len(batch) < 100:
            return rows


def deny():
    raise UserPreferencesError(
        403, "scope_denied", "This operation requires current authorization."
    )


def options(scope, local, module):
    store = configured_store(local=local)
    policy = read_policy(store, scope, include_integrations=True)
    bindings = read_bindings(store, scope, policy["connector_registry_revision"])
    return [
        dict(key=b.key, workflow=b.workflow_key, display_name=f"{b.connector_key} · {b.title}")
        for b in bindings.values()
        if b.workflow_key in SCOPED_WORKFLOWS
        and b.workflow.module == module
        and b.key in policy["active_integration_keys"]
    ]


def live(scope, key, requester, module, request=None):
    """A direct approval rechecks the producer without impersonating that producer."""
    current = admission.get()
    if not current or str(current.scope) != str(scope):
        deny()
    policy = require_integration(key)
    b = policy["connector_binding"]
    if b.workflow_key not in SCOPED_WORKFLOWS or b.workflow.module != module:
        deny()
    store = configured_store(local=current.local)
    i, d = ConnectorInstallation.__table__, ConnectorDeployment.__table__
    row = store.one(
        select(
            d.c.api_generation,
            d.c.api_revision_uid,
            d.c.required_module_keys,
            i.c.repository_branch_uid,
        )
        .join(i, d.c.installation_uid == i.c.uid)
        .where(
            i.c.environment_uid == scope,
            d.c.environment_uid == scope,
            i.c.enabled.is_(True),
            i.c.uid == b.installation_uid,
            i.c.connector_key == b.connector_key,
            d.c.api_release_uid == b.release_uid,
            d.c.api_workload_uid == b.workload_uid,
        )
    )
    if not row or not row["api_revision_uid"] or not row["api_generation"]:
        deny()
    for required in row["required_module_keys"] or []:
        current.require(required)
    if current.local:
        target = local_target(b.release_uid)
        revision = target.revision_uid
        if request is not None and (
            not target.token
            or not compare_digest(
                target.token.encode(), request.headers.get(LOCAL_TOKEN_HEADER, "").encode()
            )
        ):
            deny()
    else:
        release = ResourceRelease.get(pk=str(b.release_uid))
        revision = release.active_revision
        if (
            not b.workload_uid
            or str(release.uid) != str(b.release_uid)
            or release.release_kind != "fastapi"
            or str(release.workload_user_uid) != str(b.workload_uid)
            or str(release.code_repository_branch_uid) != str(row["repository_branch_uid"])
        ):
            deny()
        if request is not None and (
            str(User.get_logged_user().uid) != str(b.workload_uid)
            or str(getattr(User.get_requester(), "uid", None)) != str(requester)
        ):
            deny()
    person = connector_request_person(requester, scope, local=current.local)
    if (
        not person
        or (b.admin_only and not person.is_organization_admin)
        or str(revision) != str(row["api_revision_uid"])
    ):
        deny()
    return dict(
        policy=policy["version"],
        installation=str(b.installation_uid),
        generation=b.generation,
        workload=str(b.workload_uid),
        release=str(b.release_uid),
        api_generation=row["api_generation"],
        revision=str(revision),
        workflow=b.workflow_key,
    ), person


class Grants:
    def __init__(self, service, scope, company, table, error, authorize, employee=None):
        self.service, self.scope, self.company = service, scope, company
        self.model, self.error, self.authorize = table, error, authorize
        self.employee = employee
        self.module = "people" if employee else "finance"

    def stream(self, subject=None):
        t = self.model
        q = select(t.__table__).where(t.environment_uid == self.scope, t.kind == "scope.grant")
        if subject:
            q = q.where(t.subject_uid == subject)
        if self.employee:
            q = q.where(t.employee_uid == self.employee, t.company_uid == self.company)
        return q.order_by(t.version.desc(), t.uid)

    def history(self):
        return [
            dict(
                **r["decision"],
                self=r["decision"]["requester_uid"] == str(self.service.actor_uid),
                grant_uid=r["uid"],
                version=r["version"],
                actor_uid=r["actor_uid"],
                recorded=r["occurred_at"],
                subject_uid=r["subject_uid"],
            )
            for r in pages(self.service.store, self.stream())
            if r["decision"]["company"] == str(self.company)
        ]

    def pin(self, key, actor, request):
        pin, person = live(self.scope, key, actor, self.module, request)
        if not self.authorize(person, pin["workflow"]):
            deny()
        return pin

    def current(self, binding, request):
        """Resolve only a known company and requester. Never enumerate employees or grants."""
        subject = uuid5(
            self.scope, f"{self.company}/{self.employee}/{binding}/{self.service.actor_uid}"
        )
        rows = self.service.store.read(self.stream(subject).limit(1))
        if not rows or not rows[0]["decision"]["enabled"]:
            deny()
        grant = UUID(rows[0]["uid"])
        workflow = rows[0]["decision"]["pin"]["workflow"]
        data, _ = self.check(grant, workflow, request)
        return dict(
            grant_uid=grant,
            workflow=workflow,
            expires=data["expires"],
            start=data["start"],
            through=data["through"],
        )

    def save(self, command, guards=()):
        target = command.requester_uid or self.service.actor_uid
        subject = uuid5(self.scope, f"{self.company}/{self.employee}/{command.binding}/{target}")
        rows = self.service.store.read(self.stream(subject).limit(1))
        version = rows[0]["version"] if rows else 0
        data = command.model_dump(mode="json", exclude={"request_uid", "expected_version"})
        data.update(company=str(self.company), requester_uid=str(target))
        fingerprint = digest([command.model_dump(mode="json"), self.service.actor_uid, subject])
        t = self.model
        if self.service.store.read(
            self.stream(subject).where(
                t.uid == command.request_uid, t.request_digest == fingerprint
            )
        ):
            return self.history()
        if version != command.expected_version or (not command.enabled and not version):
            raise self.error(409, "scope_changed", "Reload access settings before retrying.")
        if command.enabled:
            if (
                not command.expires
                or command.expires <= now()
                or (
                    self.employee
                    and (
                        not command.start or not command.through or command.start > command.through
                    )
                )
                or (not self.employee and (command.start or command.through))
            ):
                raise self.error(422, "invalid_scope", "Set a future expiration and a valid scope.")
            data["pin"] = self.pin(command.binding, target, None)
        extra = dict(employee_uid=self.employee, company_uid=self.company) if self.employee else {}
        self.service.transact(
            [
                *guards,
                insert(t).values(
                    uid=command.request_uid,
                    environment_uid=self.scope,
                    kind="scope.grant",
                    subject_uid=subject,
                    version=version + 1,
                    actor_uid=self.service.actor_uid,
                    occurred_at=now(),
                    request_digest=fingerprint,
                    decision=data,
                    **extra,
                ),
            ]
        )
        return self.history()

    def check(self, grant_uid, workflow, request=None):
        t = self.model
        rows = self.service.store.read(self.stream().where(t.uid == grant_uid))
        if not rows:
            deny()
        row = rows[0]
        data = row["decision"]
        actor = UUID(data["requester_uid"])
        newer = select(t.uid).where(
            t.environment_uid == self.scope,
            t.kind == "scope.grant",
            t.subject_uid == UUID(row["subject_uid"]),
            t.version > row["version"],
        )
        if (
            data["company"] != str(self.company)
            or not data["enabled"]
            or data["pin"]["workflow"] != workflow
            or timestamp(data["expires"]) <= now()
            or (request is not None and actor != self.service.actor_uid)
            or self.service.store.read(newer.limit(1))
            or self.pin(data["binding"], actor, request) != data["pin"]
        ):
            deny()
        return data, GuardedStatement(newer.with_for_update(), expect_rows=0, label="grant_changed")
