"""Verify connector deployments and manage their approved ERP catalog surfaces."""

import json
import os
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from sqlalchemy import insert, select, update

from mainsequence.client import CodeRepositoryBranch, Job, ResourceRelease, User
from mainsequence.client.agent_runtime_models import Agent
from mainsequence.client.exceptions import BadRequestError
from metatables import MetaTableTransactionGuardError
from metatables.compiled_sql.v1 import GuardedStatement

from .connector_registry import KEY, SiteReleaseMetadata
from .errors import UserPreferencesError
from .integrations import LEGACY
from .metatables import ConnectorCatalogChange, ConnectorDeployment, ConnectorInstallation
from .service import now

LOCAL_SITES_SETTING = "ERP_CONNECTOR_LOCAL_CATALOG_SITES"
OPTIONAL_SURFACES = {"mcp_resource_release_uid": "mcp", "agent_uid": "agent"}
SURFACE_FIELDS = {"site": "site_release_uid", "mcp": "mcp_resource_release_uid", "agent": "agent_uid"}
INSTALLATIONS = ConnectorInstallation.__table__
DEPLOYMENTS = ConnectorDeployment.__table__
CHANGES = ConnectorCatalogChange.__table__


def _uuid_string(value):
    return str(value) if value is not None else None


def _key(key):
    if not KEY.fullmatch(key):
        raise UserPreferencesError(422, "invalid_connector_key", "Connector keys must be lowercase slugs")
    return key


def find_installation(store, scope, key):
    return store.one(select(INSTALLATIONS).where(
        INSTALLATIONS.c.environment_uid == scope,
        INSTALLATIONS.c.connector_key == _key(key),
    ))


def require_installation(store, scope, key):
    installation = find_installation(store, scope, key)
    if installation is None:
        raise UserPreferencesError(404, "connector_not_enrolled", "ERP has not enrolled this connector")
    return installation


def authorize_publisher(store, scope, key, actor):
    installation = find_installation(store, scope, key)
    if installation is None or str(actor) not in installation["publisher_workload_uids"]:
        raise UserPreferencesError(403, "connector_publisher_required", "The caller is not enrolled to register this connector")
    return installation


def _deployment(store, installation):
    return store.one(select(DEPLOYMENTS).where(
        DEPLOYMENTS.c.installation_uid == UUID(str(installation["uid"])),
        DEPLOYMENTS.c.environment_uid == UUID(str(installation["environment_uid"])),
    ))


def _result(installation, *, version=None):
    return {"installation_uid": installation["uid"], "version": installation["version"] if version is None else version}


def _conflict():
    return UserPreferencesError(409, "connector_version_changed", "Connector settings changed; refresh and retry")


def _unavailable(message):
    return UserPreferencesError(422, "connector_resource_unavailable", message)


def _audit(installation, actor, version, kind, details, stamp):
    return insert(CHANGES).values(
        uid=uuid4(), installation_uid=UUID(str(installation["uid"])),
        environment_uid=UUID(str(installation["environment_uid"])), actor_uid=actor,
        version=version, kind=kind, occurred_at=stamp, details=details,
    )


def _write_change(store, installation, actor, kind, details, *, policy=None, statements=()):
    uid = UUID(str(installation["uid"]))
    version = installation["version"] + 1
    stamp = now()
    try:
        store.write([
            GuardedStatement(
                update(INSTALLATIONS).where(
                    INSTALLATIONS.c.uid == uid,
                    INSTALLATIONS.c.version == installation["version"],
                ).values(version=version, updated_at=stamp, **(policy or {})).returning(INSTALLATIONS.c.uid),
                expect_rows=1, label="erp_connector_installation_version",
            ),
            *statements,
            _audit(installation, actor, version, kind, details, stamp),
        ])
    except MetaTableTransactionGuardError as exc:
        raise _conflict() from exc
    return _result(installation, version=version)


def _branch_exists(branch_uid, scope):
    branch = CodeRepositoryBranch.get(pk=str(branch_uid))
    return str(branch.uid) == str(branch_uid) and str(branch.organization_environment_uid) == str(scope)


def _enrollment_authority(payload, scope, actor, *, local):
    if local:
        if payload.publisher_workload_uids != [actor]:
            raise _unavailable("Local connectors use the signed-in operator as publisher")
        return
    try:
        if not _branch_exists(payload.repository_branch_uid, scope):
            raise ValueError
        for uid in payload.publisher_workload_uids:
            user = User.get_by_uid(str(uid))
            if str(user.uid) != str(uid) or user.identity_type != "workload" or user.is_active is not True or not user.job_uid:
                raise ValueError
            job = Job.get(pk=str(user.job_uid))
            if (
                str(job.uid) != str(user.job_uid)
                or str(job.workload_user_uid) != str(uid)
                or str(job.code_repository_branch_uid) != str(payload.repository_branch_uid)
                or str(job.organization_environment_uid) != str(scope)
            ):
                raise ValueError
    except Exception as exc:
        raise _unavailable("Each publisher must be an active job workload on the connector's Environment branch") from exc


def enroll(service, key, payload, *, local):
    service.require_manager()
    existing = find_installation(service.store, service.scope, key)
    authority = {
        "repository_branch_uid": payload.repository_branch_uid,
        "publisher_workload_uids": [str(uid) for uid in payload.publisher_workload_uids],
        "site_resource_name": payload.site_resource_name,
    }
    details = {name: _uuid_string(value) if isinstance(value, UUID) else value for name, value in authority.items()}
    if existing and all(existing[name] == value for name, value in details.items()):
        return _result(existing)
    allowed_versions = {None, 0} if existing is None else {existing["version"]}
    if existing is not None and not existing["publisher_workload_uids"]:
        allowed_versions.add(None)
    if payload.expected_version not in allowed_versions:
        raise _conflict()
    _enrollment_authority(payload, service.scope, service.actor, local=local)
    if existing:
        return _write_change(service.store, existing, service.actor, "enrollment", details, policy=authority)
    legacy_setting = LEGACY.get(key, {}).get("legacy_installation_setting")
    adopted_uid = os.environ.get(legacy_setting) if local and legacy_setting else None
    try:
        uid = UUID(adopted_uid) if adopted_uid else uuid4()
    except ValueError as exc:
        raise _unavailable("The local connector installation UID is invalid") from exc
    installation = {"uid": uid, "environment_uid": service.scope, "connector_key": key, "version": 1}
    stamp = now()
    try:
        service.store.write([
            insert(INSTALLATIONS).values(**installation, updated_at=stamp, **authority),
            _audit(installation, service.actor, 1, "enrollment", details, stamp),
        ])
    except BadRequestError as exc:
        if find_installation(service.store, service.scope, key) is not None:
            raise _conflict() from exc
        raise
    return _result(installation)


def _origin(value, *, local):
    parsed = urlsplit(value)
    if (
        not parsed.hostname or parsed.scheme != ("http" if local else "https")
        or parsed.username or parsed.password or parsed.path not in ("", "/")
        or parsed.query or parsed.fragment
        or (local and (parsed.hostname != "127.0.0.1" or not parsed.port))
    ):
        raise ValueError("Invalid site origin")
    return parsed.geturl().rstrip("/")


def _local_site(installation, release_uid, *, current):
    release_uid = str(release_uid)
    sites = json.loads(os.environ.get(LOCAL_SITES_SETTING, "{}"))
    site = sites.get(release_uid)
    if site is None and not current:
        origin = json.loads(os.environ.get("ERP_CONNECTOR_LOCAL_SITES", "{}")).get(release_uid)
        if origin:
            return {"release_uid": release_uid, "revision_uid": None, "origin": _origin(origin, local=True)}
    if not isinstance(site, dict) or site.get("connector_key") != installation["connector_key"]:
        raise ValueError("No matching local site")
    if current and sum(
        isinstance(item, dict) and item.get("connector_key") == installation["connector_key"]
        for item in sites.values()
    ) != 1:
        raise ValueError("Local connector site is ambiguous")
    return {
        "release_uid": release_uid,
        "revision_uid": str(UUID(site["revision_uid"])),
        "origin": _origin(site["origin"], local=True),
    }


def _platform_site(installation, scope, release_uid, *, current):
    branch_uid = installation["repository_branch_uid"]
    if current:
        matches = ResourceRelease.filter_admin(
            code_repository_branch_uid=str(branch_uid),
            release_kind="static_site",
            name=installation["site_resource_name"],
        )
        if len(matches) != 1 or str(matches[0].uid) != str(release_uid):
            raise ValueError("Reported site is not the enrolled branch's current declared site")
    release = SiteReleaseMetadata.get(pk=str(release_uid))
    if (
        str(release.uid) != str(release_uid) or release.release_kind != "static_site"
        or (current and str(release.code_repository_branch_uid) != str(branch_uid))
    ):
        raise ValueError("The selected release is not the connector's site")
    if not _branch_exists(release.code_repository_branch_uid, scope):
        raise ValueError("Site Environment did not match enrollment")
    return {
        "release_uid": str(release_uid),
        "revision_uid": str(UUID(str(release.active_revision))),
        "origin": _origin(release.public_url, local=False),
    }


def _site(installation, scope, release_uid, *, current, local):
    if local:
        return _local_site(installation, release_uid, current=current)
    return _platform_site(installation, scope, release_uid, current=current)


def _optional_surface(installation, scope, surface, uid, *, local):
    if local:
        raise ValueError("Local fixtures do not supply a Main Sequence resource")
    branch = str(installation["repository_branch_uid"])
    if surface == "mcp":
        release = ResourceRelease.get(pk=str(uid))
        connection = release.mcp_connection
        if (
            str(release.uid) != str(uid) or release.release_kind != "fastapi"
            or str(release.code_repository_branch_uid) != branch or not release.active_revision
            or connection is None or connection.transport != "streamable-http"
            or str(connection.organization_environment_uid) != str(scope)
            or str(connection.active_revision_uid) != str(release.active_revision)
        ):
            raise ValueError("MCP release scope or active revision did not match")
        url = urlsplit(connection.url)
        if url.scheme != "https" or not url.hostname or url.username or url.password or url.fragment:
            raise ValueError("Invalid platform MCP connection URL")
        return {"resource_release_uid": uid}
    agent = Agent.get(pk=str(uid))
    if (
        str(agent.uid) != str(uid) or str(agent.code_repository_branch_uid) != branch
        or str(agent.organization_environment_uid) != str(scope) or not agent.runtime_release_uid
    ):
        raise ValueError("Agent scope or runtime did not match")
    return {"uid": uid}


def register(store, scope, key, actor, payload, *, local):
    installation = authorize_publisher(store, scope, key, actor)
    optional_fields = OPTIONAL_SURFACES.keys() & payload.model_fields_set
    if ((optional_fields and payload.expected_version is None)
            or payload.expected_version is not None and payload.expected_version != installation["version"]):
        raise _conflict()
    try:
        site = _site(installation, scope, payload.site_release_uid, current=True, local=local)
        if site["revision_uid"] != str(payload.site_revision_uid):
            raise ValueError("Site revision is no longer active")
    except Exception as exc:
        raise _unavailable("The reported site release and revision are not active on the enrolled connector branch") from exc
    previous = _deployment(store, installation)
    values = {
        "site_release_uid": payload.site_release_uid,
        "site_revision_uid": payload.site_revision_uid,
        "site_origin": site["origin"],
        "mcp_resource_release_uid": None,
        "agent_uid": None,
    }
    approvals = {}
    errors = {}
    for field, surface in OPTIONAL_SURFACES.items():
        existing_value = previous[field] if previous else None
        values[field] = UUID(str(existing_value)) if existing_value is not None else None
        if field not in optional_fields:
            continue
        uid = getattr(payload, field)
        if uid is not None:
            try:
                _optional_surface(installation, scope, surface, uid, local=local)
            except Exception:
                errors[field] = "This optional resource is unavailable on the enrolled connector branch"
                continue
        values[field] = uid
        if uid is None and installation["approved_" + field] is not None:
            approvals["approved_" + field] = None

    details = {name: _uuid_string(value) if isinstance(value, UUID) else value for name, value in values.items()}
    if previous is not None and not approvals and all(previous[name] == value for name, value in details.items()):
        return {**_result(installation), "optional_errors": errors}
    uid = UUID(str(installation["uid"]))
    registration = {
        **values, "registered_at": now(), "registered_by_workload_uid": actor,
        "version": installation["version"] + 1,
    }
    if previous is None:
        statement = insert(DEPLOYMENTS).values(installation_uid=uid, environment_uid=scope, **registration)
    else:
        statement = GuardedStatement(
            update(DEPLOYMENTS).where(
                DEPLOYMENTS.c.installation_uid == uid, DEPLOYMENTS.c.version == previous["version"],
            ).values(**registration).returning(DEPLOYMENTS.c.installation_uid),
            expect_rows=1, label="erp_registered_site_version",
        )
    result = _write_change(
        store, installation, actor, "deployment", details, policy=approvals, statements=[statement],
    )
    return {**result, "optional_errors": errors}


def approve(service, key, payload, *, local):
    service.require_manager()
    installation = require_installation(service.store, service.scope, key)
    if installation["version"] != payload.expected_version:
        raise _conflict()
    field = SURFACE_FIELDS[payload.surface]
    approved_field = "approved_" + field
    previous_uid = installation[approved_field]
    value = payload.resource_uid
    if _uuid_string(value) == _uuid_string(previous_uid):
        return _result(installation)
    if value is not None:
        deployment = _deployment(service.store, installation)
        if deployment is None or str(deployment[field]) != str(value):
            raise _conflict()
        try:
            if payload.surface == "site":
                _site(installation, service.scope, value, current=True, local=local)
            else:
                _optional_surface(installation, service.scope, payload.surface, value, local=local)
        except Exception as exc:
            raise _unavailable("ERP can approve only a current, verified connector resource") from exc
    return _write_change(
        service.store, installation, service.actor, "approval",
        {"surface": payload.surface, "previous_uid": _uuid_string(previous_uid), "resource_uid": _uuid_string(value)},
        policy={approved_field: value},
    )


def _catalog_site(installation, scope, *, local):
    uid = installation["approved_site_release_uid"]
    if not uid:
        return None
    try:
        return _site(installation, scope, uid, current=False, local=local)
    except Exception:
        return None


def _catalog_optional(installation, deployment, scope, surface, *, local):
    field = SURFACE_FIELDS[surface]
    uid = installation["approved_" + field]
    if not uid or deployment is None or str(deployment[field]) != str(uid):
        return None
    try:
        return _optional_surface(installation, scope, surface, uid, local=local)
    except Exception:
        return None


def catalog(service, *, may_access, local):
    records = []
    last_key = ""
    while True:
        rows = service.store.rows(
            select(INSTALLATIONS).where(
                INSTALLATIONS.c.environment_uid == service.scope, INSTALLATIONS.c.connector_key > last_key,
            ).order_by(INSTALLATIONS.c.connector_key),
            limit=100,
        )
        if not rows:
            break
        for installation in rows:
            if not may_access(installation["connector_key"]):
                continue
            deployment = _deployment(service.store, installation)
            site = _catalog_site(installation, service.scope, local=local)
            mcp = _catalog_optional(installation, deployment, service.scope, "mcp", local=local)
            agent = _catalog_optional(installation, deployment, service.scope, "agent", local=local)
            if not service.can_manage and not (site or mcp or agent):
                continue
            approved = pending = None
            if service.can_manage:
                approved = {field: installation["approved_" + field] for field in SURFACE_FIELDS.values()}
                if deployment is not None:
                    pending = {
                        field: deployment[field] if deployment[field] != approved[field] else None
                        for field in SURFACE_FIELDS.values()
                    }
            records.append({
                "key": installation["connector_key"], **_result(installation),
                "site": site, "mcp": mcp, "agent": agent, "approved": approved, "pending": pending,
            })
        last_key = rows[-1]["connector_key"]
    return {"can_manage": service.can_manage, "connectors": records}
