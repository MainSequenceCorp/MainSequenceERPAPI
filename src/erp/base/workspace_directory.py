"""Register a Workspace account against the Base Person that owns its email."""

import json
from hashlib import sha256
from typing import Annotated, Literal
from uuid import UUID, uuid5

from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert

from metatables.compiled_sql.v1 import GuardedStatement
from src.erp.base.identity_contracts import email_key
from src.erp.base.metatables import (
    WorkspaceDirectoryEnrollment,
    WorkspaceDirectoryOperation,
    WorkspaceDirectoryUser,
)
from src.erp.base.person_emails import CLAIMS
from src.erp.base.service import BaseError

ENROLLMENTS = WorkspaceDirectoryEnrollment.__table__
LINKS = WorkspaceDirectoryUser.__table__
OPERATIONS = WorkspaceDirectoryOperation.__table__
GoogleIdentifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9._-]{1,128}$")]
PositiveRevision = Annotated[int, Field(strict=True, gt=0, le=2**63 - 1)]
OrgUnitPath = Annotated[
    str, Field(pattern=r"^/(?:[^/\x00-\x1f]+(?:/[^/\x00-\x1f]+)*)?$", max_length=1024)
]
SourceState = Literal["active", "inactive"]


class WorkspaceActor(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    actor_uid: UUID
    installation_uid: UUID
    binding_generation: PositiveRevision


class WorkspaceCompanyQuery(WorkspaceActor):
    search: str = Field(default="", max_length=200)
    page_index: int = Field(default=0, ge=0, le=100000, strict=True)


class WorkspaceCompany(BaseModel):
    uid: UUID
    display_name: str


class WorkspaceCompanies(BaseModel):
    items: list[WorkspaceCompany]
    has_next: bool


class WorkspaceEnrollmentSettings(WorkspaceActor):
    customer_id: GoogleIdentifier
    enrollment_revision: UUID
    enabled: bool = Field(strict=True)
    operating_company_uid: UUID | None = None
    org_unit_path: OrgUnitPath | None = None


class WorkspaceEnrollmentCommand(WorkspaceEnrollmentSettings):
    expected_enrollment_revision: UUID | None = None


class WorkspaceEnrollmentResult(WorkspaceEnrollmentSettings):
    resolved_operating_company_uid: UUID | None = None
    operating_company_display_name: str | None = None


class WorkspaceUserCommand(WorkspaceActor):
    customer_id: GoogleIdentifier
    enrollment_revision: UUID
    user_id: GoogleIdentifier
    operation_uid: UUID
    observation_revision: PositiveRevision
    source_state: SourceState
    name: str | None = Field(default=None, min_length=1, max_length=511)
    primary_email: EmailStr | None = None
    org_unit_path: OrgUnitPath | None = None

    @model_validator(mode="after")
    def active_person_fields(self):
        if self.source_state == "active" and (self.name is None or self.primary_email is None):
            raise ValueError("An active Workspace user needs a name and a valid primary email")
        return self


class WorkspaceImportCommand(WorkspaceUserCommand):
    # A null pin explicitly means the run started without an available company.
    pinned_operating_company_uid: UUID | None


class WorkspaceUserResult(BaseModel):
    outcome: Literal["created", "linked", "unchanged", "inactive", "superseded"]
    person_uid: UUID | None
    source_state: SourceState


def enrollment_uid(environment, installation, customer):
    return uuid5(environment, f"workspace-directory/enrollment/{installation}/{customer}")


def source_link_uid(environment, customer, user):
    return uuid5(environment, f"workspace-directory/user/{customer}/{user}")


def by_uid(table, uid):
    return table.c.uid == uid


def ensure(statement, label):
    return GuardedStatement(statement, expect_rows=1, label=label)


def insert_once(table, values):
    return insert(table).values(**values).on_conflict_do_nothing(index_elements=[table.c.uid])


class WorkspaceDirectory:
    def __init__(self, directory, environment, guard_admission):
        self.directory = directory
        self.environment = UUID(str(environment))
        self.guard_admission = guard_admission

    def find(self, table, uid):
        rows = self.directory.store.read(select(table).where(by_uid(table, uid)))
        return rows[0] if rows else None

    def companies(self, command):
        page = self.directory.collection(
            "operating-companies", page_index=command.page_index, search=command.search
        )
        return WorkspaceCompanies(
            items=[WorkspaceCompany(**row) for row in page["items"]],
            has_next=page["pageInfo"]["hasNextPage"],
        )

    def company_guard(self, company_uid):
        table = self.directory.table("operating-companies")
        return ensure(
            select(table.c.uid)
            .where(by_uid(table, company_uid), table.c.archived_at.is_(None))
            .with_for_update(),
            "workspace_operating_company",
        )

    def check_company(self, company_uid):
        company = self.find(self.directory.table("operating-companies"), company_uid)
        if not company or company["archived_at"]:
            raise BaseError(
                422, "workspace_company_unavailable", "Choose an active operating company"
            )

    def configure(self, command):
        self.directory.require("base.write")
        uid = enrollment_uid(self.environment, command.installation_uid, command.customer_id)
        result = WorkspaceEnrollmentSettings.model_validate(
            command.model_dump(exclude={"expected_enrollment_revision"})
        )
        current = self.find(ENROLLMENTS, uid)
        if current and current["enrollment_revision"] == str(command.enrollment_revision):
            return self.replay_enrollment(current, result)
        expected = command.expected_enrollment_revision
        if (current and current["enrollment_revision"]) != (str(expected) if expected else None):
            raise BaseError(409, "workspace_enrollment_changed", "Reload the Workspace enrollment")
        version = current["version"] + 1 if current else 1
        values = {**result.model_dump(), "version": version}
        steps = self.guard_admission()
        if result.enabled and result.operating_company_uid:
            self.check_company(result.operating_company_uid)
            steps.append(self.company_guard(result.operating_company_uid))
        if current:
            write = (
                update(ENROLLMENTS)
                .where(by_uid(ENROLLMENTS, uid), ENROLLMENTS.c.version == current["version"])
                .values(**values)
            )
        else:
            write = insert_once(
                ENROLLMENTS, {**values, "uid": uid, "environment_uid": self.environment}
            )
        try:
            self.directory.transact(
                [
                    *steps,
                    ensure(write.returning(ENROLLMENTS.c.uid), "workspace_enrollment_version"),
                    self.directory.audit(
                        "workspace-directory-enrollments",
                        uid,
                        "update" if current else "create",
                        version,
                        values,
                    ),
                ]
            )
        except BaseError as exc:
            if exc.status != 409:
                raise
            applied = self.find(ENROLLMENTS, uid)
            if applied and applied["enrollment_revision"] == str(command.enrollment_revision):
                return self.replay_enrollment(applied, result)
            raise
        return self.enrollment_result(result)

    def replay_enrollment(self, current, expected):
        fields = WorkspaceEnrollmentSettings.model_fields
        result = WorkspaceEnrollmentSettings.model_validate({key: current[key] for key in fields})
        if result != expected:
            raise BaseError(
                409,
                "workspace_revision_conflict",
                "This enrollment revision belongs to different settings",
            )
        return self.enrollment_result(result)

    def resolve_company(self, selected):
        self.directory.require("base.read")
        if not selected:
            defaults = self.directory.table("settings")
            rows = self.directory.store.read(
                select(defaults.c.operating_company_uid).where(defaults.c.key == "default")
            )
            selected = rows[0]["operating_company_uid"] if rows else None
        if not selected:
            return None
        try:
            company = self.directory.get("operating-companies", selected)
        except BaseError as exc:
            if exc.status == 404:
                return None
            raise
        return None if company["archived_at"] else company

    def enrollment_result(self, settings):
        company = self.resolve_company(settings.operating_company_uid) if settings.enabled else None
        return WorkspaceEnrollmentResult(
            **settings.model_dump(),
            resolved_operating_company_uid=company["uid"] if company else None,
            operating_company_display_name=company["display_name"] if company else None,
        )

    def active_enrollment(self, uid, command):
        row = self.find(ENROLLMENTS, uid)
        if (
            not row
            or not row["enabled"]
            or row["actor_uid"] != str(command.actor_uid)
            or row["binding_generation"] != command.binding_generation
            or row["enrollment_revision"] != str(command.enrollment_revision)
        ):
            raise BaseError(
                409,
                "workspace_enrollment_changed",
                "The Workspace enrollment no longer admits this request",
            )
        return row

    def sync_user(self, command):
        self.directory.require("base.write")
        enrollment = enrollment_uid(self.environment, command.installation_uid, command.customer_id)
        link = source_link_uid(self.environment, command.customer_id, command.user_id)
        digest = sha256(
            json.dumps(command.model_dump(mode="json"), sort_keys=True).encode()
        ).hexdigest()
        for attempt in range(3):
            authorized = self.active_enrollment(enrollment, command)
            if isinstance(command, WorkspaceImportCommand):
                company = self.resolve_company(authorized["operating_company_uid"])
                if company and str(command.pinned_operating_company_uid) != str(company["uid"]):
                    raise BaseError(
                        409,
                        "workspace_company_changed",
                        "The operating company changed. Start a fresh Workspace sync.",
                    )
            receipt = self.find(OPERATIONS, command.operation_uid)
            if receipt:
                if receipt["request_digest"] != digest or receipt["enrollment_uid"] != str(
                    enrollment
                ):
                    raise BaseError(
                        409,
                        "workspace_operation_conflict",
                        "This Workspace operation ID already has a different request",
                    )
                return WorkspaceUserResult.model_validate(receipt["result"])
            current = self.find(LINKS, link)
            steps = [*self.guard_admission(), self.enrollment_guard(authorized, enrollment)]
            result = self.plan_link(command, link, current, authorized, steps)
            steps.append(
                ensure(
                    insert_once(
                        OPERATIONS,
                        {
                            "uid": command.operation_uid,
                            "enrollment_uid": enrollment,
                            "source_link_uid": link,
                            "request_digest": digest,
                            "result": result.model_dump(mode="json"),
                        },
                    ).returning(OPERATIONS.c.uid),
                    "workspace_operation_receipt",
                )
            )
            try:
                self.directory.transact(steps)
            except BaseError as exc:
                if exc.status != 409 or attempt == 2:
                    raise
            else:
                return result

    def enrollment_guard(self, authorized, enrollment):
        return ensure(
            select(ENROLLMENTS.c.uid)
            .where(by_uid(ENROLLMENTS, enrollment), ENROLLMENTS.c.version == authorized["version"])
            .with_for_update(),
            "workspace_enrollment_version",
        )

    def employment_guards(self, command, person_uid):
        """Fence the People transaction against the exact confirmed Base observation."""
        enrollment = enrollment_uid(self.environment, command.installation_uid, command.customer_id)
        authorized = self.active_enrollment(enrollment, command)
        link = source_link_uid(self.environment, command.customer_id, command.user_id)
        current = select(LINKS.c.uid).where(
            by_uid(LINKS, link),
            LINKS.c.person_uid == person_uid,
            LINKS.c.source_state == "active",
            LINKS.c.observation_revision == command.observation_revision,
        )
        if not self.directory.store.read(current):
            # A receipt may refer to a Person that a later observation superseded.
            return None
        company = command.pinned_operating_company_uid
        resolved = self.resolve_company(authorized["operating_company_uid"])
        if not company or not resolved:
            raise BaseError(422, "workspace_company_unavailable", "Choose an operating company")
        if str(company) != str(resolved["uid"]):
            raise BaseError(409, "workspace_company_changed", "Reload the Workspace enrollment")
        people = self.directory.table("parties")
        steps = [
            self.enrollment_guard(authorized, enrollment),
            ensure(current.with_for_update(), "workspace_current_source"),
            self.company_guard(company),
            ensure(
                select(people.c.uid)
                .where(
                    by_uid(people, person_uid),
                    people.c.kind == "person",
                    people.c.archived_at.is_(None),
                )
                .with_for_update(),
                "workspace_employee_person",
            ),
            ensure(
                select(CLAIMS.c.party_uid)
                .where(
                    CLAIMS.c.email_key == email_key(command.primary_email),
                    CLAIMS.c.party_uid == person_uid,
                )
                .with_for_update(),
                "workspace_employee_email",
            ),
        ]
        if not authorized["operating_company_uid"]:
            defaults = self.directory.table("settings")
            steps.append(
                ensure(
                    select(defaults.c.uid)
                    .where(defaults.c.key == "default", defaults.c.operating_company_uid == company)
                    .with_for_update(),
                    "workspace_default_company",
                )
            )
        return steps

    def plan_link(self, command, uid, current, enrollment, steps):
        current = current or {}
        previous_person = UUID(current["person_uid"]) if current.get("person_uid") else None
        previous_state = current.get("source_state")
        previous_revision = current.get("observation_revision", 0)
        org_unit = command.org_unit_path
        if command.source_state == "inactive" and org_unit is None:
            org_unit = current.get("org_unit_path")
        unit = enrollment["org_unit_path"]
        if unit and not (
            org_unit and (org_unit == unit or org_unit.startswith(unit.rstrip("/") + "/"))
        ):
            raise BaseError(
                422,
                "workspace_user_out_of_scope",
                "The Workspace user is outside the approved roster",
            )
        if previous_revision >= command.observation_revision:
            return WorkspaceUserResult(
                outcome="superseded", person_uid=previous_person, source_state=previous_state
            )

        if command.source_state == "active":
            person, created = self.resolve_person(command, steps)
            outcome = "linked"
            if created:
                outcome = "created"
            elif person == previous_person and previous_state == "active":
                outcome = "unchanged"
        else:
            person, outcome = previous_person, "inactive"
            if person is None and command.primary_email:
                person, _ = self.resolve_person(command, steps)
        values = {
            "person_uid": person,
            "source_state": command.source_state,
            "org_unit_path": org_unit if unit else None,
            "observation_revision": command.observation_revision,
        }
        if current:
            write = (
                update(LINKS)
                .where(by_uid(LINKS, uid), LINKS.c.observation_revision == previous_revision)
                .values(**values)
            )
        else:
            write = insert_once(
                LINKS,
                {
                    **values,
                    "uid": uid,
                    "environment_uid": self.environment,
                    "customer_id": command.customer_id,
                    "user_id": command.user_id,
                },
            )
        steps.append(ensure(write.returning(LINKS.c.uid), "workspace_user_observation"))
        if person != previous_person or command.source_state != previous_state:
            steps.append(
                self.directory.audit(
                    "workspace-directory-users",
                    uid,
                    "update" if current else "create",
                    command.observation_revision,
                    ("person_uid", "source_state"),
                )
            )
        return WorkspaceUserResult(
            outcome=outcome, person_uid=person, source_state=command.source_state
        )

    def resolve_person(self, command, steps):
        claim = select(CLAIMS.c.party_uid).where(
            CLAIMS.c.email_key == email_key(command.primary_email)
        )
        owners = self.directory.store.read(claim)
        if owners:
            owner = UUID(owners[0]["party_uid"])
            steps.append(
                ensure(
                    claim.where(CLAIMS.c.party_uid == owner).with_for_update(),
                    "workspace_email_owner",
                )
            )
            return owner, False
        if not command.name:
            # An inactive account can match by email alone, but needs a name for creation.
            return None, False
        creation, person = self.directory.plan_save(
            "parties", {"kind": "person", "name": command.name, "emails": [command.primary_email]}
        )
        steps.extend(creation)
        return person, True
