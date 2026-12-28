"""Resolve and publish ERP-owned connector workflow bindings."""

import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import ClassVar
from urllib.parse import urlsplit
from uuid import UUID

from sqlalchemy import insert, select, update

from mainsequence.client import CodeRepositoryBranch, ResourceRelease
from metatables import MetaTableTransactionGuardError
from metatables.compiled_sql.v1 import GuardedStatement

from .errors import UserPreferencesError
from .integrations import (
    BANKING_ADMISSION_KEY,
    BANKING_CONNECTOR,
    BANKING_WORKFLOW,
    LEGACY,
    WORKFLOWS,
    WORKSPACE_USERS_BINDING,
    WORKSPACE_USERS_WORKFLOW,
    Binding,
)
from .metatables import (
    ConnectorDeployment,
    ConnectorInstallation,
    ConnectorRegistryRevision,
    EnvironmentModuleActivation,
)
from .schemas import WorkflowSettings

KEY = re.compile(r"[a-z][a-z0-9-]{0,47}")
LOCAL_TARGETS_SETTING = "ERP_CONNECTOR_LOCAL_TARGETS"


def invalid(message, code="invalid_connector_registry", status=422):
    return UserPreferencesError(status, code, message)


@dataclass(frozen=True)
class LocalTarget:
    origin: str
    token: str | None = field(repr=False)
    revision_uid: UUID | None = None


def local_target(release_uid):
    release = str(release_uid)
    try:
        targets = json.loads(os.environ.get(LOCAL_TARGETS_SETTING, "{}"))
        configured = targets.get(release)
        if configured is None:
            for legacy in LEGACY.values():
                if release == os.environ.get(legacy["legacy_release_setting"]):
                    configured = {"origin": os.environ.get(legacy["legacy_origin_setting"]),
                                  "token": os.environ.get(legacy["legacy_token_setting"])}
                    break
        origin = urlsplit(configured["origin"])
        token = configured.get("token")
        if (
            origin.scheme != "http" or origin.hostname not in {"127.0.0.1", "localhost", "::1"}
            or not origin.port or origin.path not in {"", "/"} or origin.query or origin.fragment
            or origin.username or origin.password or (token is not None and len(token) < 32)
        ):
            raise ValueError
        revision = configured.get("revision_uid")
        return LocalTarget(origin.geturl().rstrip("/"), token, UUID(revision) if revision else None)
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        raise invalid("The connector has no approved loopback target", "connector_unavailable", 503) from exc


class SiteReleaseMetadata(ResourceRelease):
    # ResourceRelease.get drops extra platform fields unless they are declared.
    CLASS_NAME: ClassVar[str] = "ResourceRelease"
    public_url: str


def verified_release(release_uid, scope, *, branch_uid, local):
    if local:
        local_target(release_uid)
        return None
    try:
        release = ResourceRelease.get(pk=str(release_uid))
        branch = CodeRepositoryBranch.get(pk=release.code_repository_branch_uid)
        if (
            str(release.uid) != str(release_uid) or release.release_kind != "fastapi"
            or str(branch.uid) != str(release.code_repository_branch_uid)
            or str(branch.uid) != str(branch_uid)
            or str(branch.organization_environment_uid) != str(scope)
        ):
            raise ValueError
        return UUID(str(release.workload_user_uid))
    except Exception as exc:
        raise invalid(
            "The registered API is unavailable on the connector branch",
            "connector_unavailable", 503,
        ) from exc


def read_bindings(store, scope, revision):
    if revision == 0:
        return {}
    table = ConnectorRegistryRevision.__table__
    row = store.one(select(table.c.bindings).where(table.c.environment_uid == scope, table.c.revision == revision))
    if row is None:
        raise invalid("The published ERP connector revision is unavailable", "connector_registry_unavailable", 503)
    try:
        bindings = [Binding.model_validate(binding) for binding in row["bindings"]]
        # Historical revisions can include retired mail imports.
        bindings = [
            binding for binding in bindings
            if binding.workflow_key not in {"people.mail-import", "base.mail-import", "projects.mail-import"}
        ]
        if any(binding.workflow_key not in WORKFLOWS for binding in bindings):
            raise ValueError
        return {binding.key: binding for binding in bindings}
    except (TypeError, ValueError) as exc:
        raise invalid("The published ERP connector revision is invalid", "connector_registry_unavailable", 503) from exc


def banking_registration(store, scope):
    """Project the registered Banking API onto the existing Finance wire contract."""
    installation = ConnectorInstallation.__table__
    deployment = ConnectorDeployment.__table__
    row = store.one(
        select(
            installation.c.uid, installation.c.enabled, deployment.c.api_release_uid,
            deployment.c.api_workload_uid, deployment.c.api_generation, deployment.c.required_module_keys,
        )
        .join(deployment, deployment.c.installation_uid == installation.c.uid)
        .where(
            installation.c.environment_uid == scope, installation.c.connector_key == BANKING_CONNECTOR,
            deployment.c.environment_uid == scope, deployment.c.api_release_uid.is_not(None),
        )
    )
    if row is None:
        return None
    binding = Binding(
        key=BANKING_ADMISSION_KEY, workflow_key=BANKING_WORKFLOW, connector_key=BANKING_CONNECTOR,
        release_uid=row["api_release_uid"], workload_uid=row["api_workload_uid"],
        installation_uid=row["uid"], generation=row["api_generation"], placement="module_menu",
    )
    return binding, row["enabled"], row["required_module_keys"] or []


def cleanup_registrations(store, scope, connector_key, installation_uid, *, workload_uid=None):
    """Find historically approved targets for a close-only lifecycle request."""
    table = ConnectorRegistryRevision.__table__
    before = None
    seen = set()
    while True:
        query = select(table.c.revision, table.c.bindings).where(table.c.environment_uid == scope)
        if before is not None:
            query = query.where(table.c.revision < before)
        rows = store.rows(query.order_by(table.c.revision.desc()), limit=25)
        if not rows:
            return
        for row in rows:
            for entry in row["bindings"]:
                if (
                    (connector_key is not None and entry["connector_key"] != connector_key)
                    or entry["installation_uid"] != str(installation_uid)
                    or (workload_uid is not None and entry["workload_uid"] != str(workload_uid))
                ):
                    continue
                release = entry["release_uid"]
                identity = (release, entry["key"]) if connector_key is None else release
                if identity not in seen:
                    seen.add(identity)
                    yield Binding.model_validate(entry)
        before = rows[-1]["revision"]

def _replacement_bindings(connector_key, payload, installation_uid, workload_uid, previous, revision):
    resolved = {name: binding for name, binding in previous.items() if binding.connector_key != connector_key}
    for workflow_key in payload.workflows:
        workflow = WORKFLOWS[workflow_key]
        name = workflow.binding_key(connector_key)
        if name in resolved:
            raise invalid("Workflow conflicts with another connector binding", "binding_key_conflict")
        settings = payload.workflow_settings.get(workflow_key, WorkflowSettings())
        if workflow_key == WORKSPACE_USERS_WORKFLOW:
            if name != WORKSPACE_USERS_BINDING:
                raise invalid("Workspace Users requires the Google Workspace connector", "invalid_workspace_binding")
            settings = settings.model_copy(update={"admin_only": True})
        old = previous.get(name)
        binding = Binding(
            key=name, connector_key=connector_key, workflow_key=workflow_key,
            installation_uid=installation_uid, release_uid=payload.release_uid,
            workload_uid=workload_uid, generation=revision, **settings.model_dump(),
        )
        if old and binding.model_copy(update={
            "generation": old.generation, "admin_only": old.admin_only, "placement": old.placement,
            "frontend_release_uid": old.frontend_release_uid, "frontend_origin": old.frontend_origin,
        }) == old:
            binding = binding.model_copy(update={"generation": old.generation})
        resolved[name] = binding
    return resolved


def publish_bindings(service, connector_key, installation, payload, *, local):
    """Change one connector's business workflow authority."""
    from .admission import lock_admission

    service.require_manager()
    if connector_key == BANKING_CONNECTOR and BANKING_WORKFLOW in payload.workflows:
        if banking_registration(service.store, service.scope):
            raise invalid("Manage Banking through its installation switch", "connector_managed_workflow", 409)
    if set(payload.workflows) - WORKFLOWS.keys():
        raise invalid("An ERP workflow in this binding update is unsupported", "unknown_workflow")
    policy = service.integration_policy()
    current = policy["connector_registry_revision"]
    if current != payload.expected_revision:
        raise invalid("Connector bindings changed. Reload and try again.", "registry_revision_changed", 409)
    if not policy["version"]:
        raise invalid("Initialize ERP policy before publishing bindings", "module_policy_unavailable", 409)
    previous = read_bindings(service.store, service.scope, current)
    revision = current + 1
    installation_uid = UUID(str(installation["uid"]))
    workload_uid = None
    if payload.workflows:
        workload_uid = verified_release(
            payload.release_uid, service.scope, branch_uid=installation["repository_branch_uid"], local=local,
        )
    deployment = ConnectorDeployment.__table__
    pinned = service.store.one(
        select(deployment.c.api_release_uid, deployment.c.api_workload_uid).where(
            deployment.c.installation_uid == installation_uid,
            deployment.c.environment_uid == service.scope,
        )
    )
    if payload.workflows and pinned and pinned["api_release_uid"] and (
        str(payload.release_uid) != str(pinned["api_release_uid"])
        or str(workload_uid) != str(pinned["api_workload_uid"])
    ):
        raise invalid("Publish workflows for the registered API", "connector_api_changed", 409)
    resolved = _replacement_bindings(
        connector_key, payload, installation_uid, workload_uid, previous, revision,
    )
    if previous == resolved:
        return current
    active_keys = {
        key for key in policy["active_integration_keys"]
        if key in previous and key in resolved and resolved[key].generation == previous[key].generation
    }
    if installation["enabled"]:
        active_keys.update(key for key, binding in resolved.items() if binding.installation_uid == installation_uid)
    stamp = datetime.now(timezone.utc)
    state = EnvironmentModuleActivation.__table__
    installations = ConnectorInstallation.__table__
    publication = {
        "kind": "workflow_bindings", "connector_key": connector_key,
        "installation_uid": str(installation_uid),
        **payload.model_dump(mode="json", exclude={"expected_revision"}),
    }
    try:
        service.store.write([
            lock_admission(service.scope),
            GuardedStatement(
                update(installations).where(
                    installations.c.uid == installation_uid,
                    installations.c.version == installation["version"],
                ).values(version=installations.c.version).returning(installations.c.uid),
                expect_rows=1, label="erp_connector_binding_installation_version",
            ),
            GuardedStatement(
                update(state).where(
                    state.c.environment_uid == service.scope,
                    state.c.connector_registry_revision == current,
                    state.c.version == policy["version"],
                ).values(
                    connector_registry_revision=revision, version=policy["version"] + 1,
                    active_integration_keys=sorted(active_keys), updated_at=stamp, actor_uid=service.actor,
                ).returning(state.c.environment_uid),
                expect_rows=1, label="erp_connector_registry_version",
            ),
            insert(ConnectorRegistryRevision.__table__).values(
                environment_uid=service.scope, revision=revision, published_by_uid=service.actor,
                published_at=stamp, document_yaml=json.dumps(publication, sort_keys=True),
                bindings=[binding.model_dump(mode="json") for binding in resolved.values()],
            ),
        ])
    except MetaTableTransactionGuardError as exc:
        raise invalid("Connector bindings or policy changed. Reload and try again.", "registry_revision_changed", 409) from exc
    return revision
