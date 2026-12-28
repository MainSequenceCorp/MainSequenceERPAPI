"""Store connector deployment reports and manage connector activation in ERP."""

import json
import os
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from sqlalchemy import insert, select, update

from mainsequence.client import ResourceRelease
from mainsequence.client.agent_runtime_models import Agent
from mainsequence.client.exceptions import ApiError, BadRequestError, ConflictError, NotFoundError
from metatables import MetaTableTransactionGuardError
from metatables.compiled_sql.v1 import GuardedStatement
from src.erp.modules import MODULES, REQUIRED_MODULES, module_closure

from .connector_publisher import directory_workload, publisher_branch, publisher_required
from .connector_registry import KEY, SiteReleaseMetadata, local_target, read_bindings
from .errors import UserPreferencesError
from .integrations import BANKING_ADMISSION_KEY, BANKING_CONNECTOR, LEGACY
from .metatables import (
    ConnectorCatalogChange,
    ConnectorDeployment,
    ConnectorInstallation,
    ConnectorRegistryRevision,
    EnvironmentModuleActivation,
)
from .scope import provisioned_module_keys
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


def authorize_publisher(store, scope, key, actor, *, local):
    branch = publisher_branch(actor) if not local else None
    installation = require_installation(store, scope, key)
    if not local:
        _require_installation_branch(store, scope, installation, branch)
    return installation


def _deployment(store, installation):
    return store.one(select(DEPLOYMENTS).where(
        DEPLOYMENTS.c.installation_uid == UUID(str(installation["uid"])),
        DEPLOYMENTS.c.environment_uid == UUID(str(installation["environment_uid"])),
    ))


def _result(installation, *, version=None):
    return {
        "installation_uid": str(installation["uid"]),
        "version": installation["version"] if version is None else version,
    }


def _conflict():
    return UserPreferencesError(409, "connector_version_changed", "Connector settings changed; refresh and retry")


def _unavailable(message):
    return UserPreferencesError(422, "connector_resource_unavailable", message)


def _audit(installation, actor, version, kind, details, stamp, request_uid=None):
    return insert(CHANGES).values(
        uid=uuid4(), installation_uid=UUID(str(installation["uid"])),
        environment_uid=UUID(str(installation["environment_uid"])), actor_uid=actor,
        version=version, kind=kind, occurred_at=stamp, details=details, request_uid=request_uid,
    )


def _write_change(
    store, installation, actor, kind, details, *, policy=None, statements=(), guards=(), request_uid=None,
):
    uid = UUID(str(installation["uid"]))
    version = installation["version"] + 1
    stamp = now()
    try:
        store.write([
            *guards,
            GuardedStatement(
                update(INSTALLATIONS).where(
                    INSTALLATIONS.c.uid == uid,
                    INSTALLATIONS.c.version == installation["version"],
                ).values(version=version, updated_at=stamp, **(policy or {})).returning(INSTALLATIONS.c.uid),
                expect_rows=1, label="erp_connector_installation_version",
            ),
            *statements,
            _audit(installation, actor, version, kind, details, stamp, request_uid),
        ])
    except MetaTableTransactionGuardError as exc:
        raise _conflict() from exc
    return _result(installation, version=version)


def _new_installation(scope, key, *, local):
    legacy_setting = LEGACY.get(key, {}).get("legacy_installation_setting")
    adopted_uid = os.environ.get(legacy_setting) if local and legacy_setting else None
    try:
        uid = UUID(adopted_uid) if adopted_uid else uuid4()
    except ValueError as exc:
        raise _unavailable("The local connector installation UID is invalid") from exc
    return {"uid": uid, "environment_uid": scope, "connector_key": key, "version": 1}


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
    branch_uid = installation["repository_branch_uid"] if current else None
    release = _resolve_site_release(release_uid, branch_uid=branch_uid)
    return _platform_site_values(release)


def _resolve_site_release(release_uid, *, branch_uid):
    release = SiteReleaseMetadata.get(pk=str(release_uid))
    if (
        str(release.uid) != str(release_uid) or release.release_kind != "static_site"
        or (branch_uid is not None and str(release.code_repository_branch_uid) != str(branch_uid))
    ):
        raise ValueError("The selected release is not the connector's site")
    return release


def _platform_site_values(release):
    return {
        "release_uid": str(release.uid),
        "revision_uid": str(UUID(str(release.active_revision))),
        "origin": _origin(release.public_url, local=False),
    }


def _require_installation_branch(store, scope, installation, branch_uid):
    enrolled_branch = installation["repository_branch_uid"]
    if enrolled_branch is not None:
        if str(enrolled_branch) != str(branch_uid):
            raise publisher_required()
        return

    # Imported rows have no branch. Resolve their existing approval or binding
    # before recording ownership, so another branch cannot claim the legacy key.
    try:
        approved_site = installation["approved_site_release_uid"]
        if approved_site:
            _resolve_site_release(approved_site, branch_uid=branch_uid)
            return
        activation = EnvironmentModuleActivation.__table__
        policy = store.one(select(activation.c.connector_registry_revision).where(activation.c.environment_uid == scope))
        revision = policy["connector_registry_revision"] if policy else 0
        release_uids = {
            str(binding.release_uid) for binding in read_bindings(store, scope, revision).values()
            if str(binding.installation_uid) == str(installation["uid"])
        }
        for uid in release_uids:
            release = ResourceRelease.get(pk=uid)
            if (
                str(release.uid) != uid or release.release_kind != "fastapi"
                or str(release.code_repository_branch_uid) != str(branch_uid)
            ):
                raise publisher_required()
    except (NotFoundError, ValueError) as exc:
        raise publisher_required() from exc
    except ApiError as exc:
        raise UserPreferencesError(
            503, "connector_publisher_unavailable", "Existing connector deployment identity is temporarily unavailable"
        ) from exc


def _site(installation, scope, release_uid, *, current, local):
    if local:
        return _local_site(installation, release_uid, current=current)
    return _platform_site(installation, scope, release_uid, current=current)


def _reported_site(key, branch_uid, payload, *, local):
    if not local and payload.site_origin is not None:
        try:
            return {"origin": _origin(payload.site_origin, local=False)}
        except ValueError as exc:
            raise UserPreferencesError(422, "invalid_site_origin", "Supply an HTTPS origin for the connector site") from exc
    try:
        if local:
            site = _local_site({"connector_key": key}, payload.site_release_uid, current=True)
        else:
            # Older clients report only the release and revision IDs.
            release = _resolve_site_release(payload.site_release_uid, branch_uid=branch_uid)
            site = _platform_site_values(release)
        if site["revision_uid"] != str(payload.site_revision_uid):
            raise ValueError("Site revision is no longer active")
    except Exception as exc:
        raise _unavailable("The reported site release and revision are not active on the connector branch") from exc
    return site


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
    key = _key(key)
    branch_uid = None if local else publisher_branch(actor)
    for attempt in range(2):
        existing = find_installation(store, scope, key)
        if existing is not None and not local:
            _require_installation_branch(store, scope, existing, branch_uid)
        # Read after the installation snapshot. The version guard then stops
        # an older report racing with a newer registration.
        site = _reported_site(key, branch_uid, payload, local=local)
        try:
            return _register(store, scope, key, actor, payload, site, branch_uid, existing, local=local)
        except (BadRequestError, ConflictError) as exc:
            # A concurrent first registration can win the unique installation key.
            if existing is not None or find_installation(store, scope, key) is None:
                raise
            if attempt:
                raise _conflict() from exc


def _api_registration(release_uid, workload_uid, branch_uid, *, local):
    if local:
        local_target(release_uid)
        return None
    if workload_uid is None:
        raise _unavailable("An API release requires its workload UID")
    # The organization directory exposes the workload's owner even when the
    # calling application has no access to the connector repository.
    workload = directory_workload(workload_uid)
    if (
        str(workload.resource_release_uid) != str(release_uid)
        or workload.code_repository_branch_uid != branch_uid or workload.agent_uid or workload.job_uid
    ):
        raise _unavailable("The API workload must belong to the API release on the publishing connector branch")
    return workload_uid


def _rotate_bindings(scope, installation, actor, policy, bindings, *, api=None):
    """Append a snapshot for the affected installation only, inside the policy write."""
    current = policy["connector_registry_revision"]
    uid = UUID(str(installation["uid"]))
    affected = {key for key, binding in bindings.items() if binding.installation_uid == uid}
    if not affected:
        return current, []
    revision = current + 1
    snapshot = []
    for key, binding in bindings.items():
        if key in affected:
            if api and (binding.release_uid, binding.workload_uid) != api:
                # The manager must authorize workflows for the replacement API.
                continue
            binding = binding.model_copy(update={"generation": revision})
        snapshot.append(binding.model_dump(mode="json"))
    return revision, [insert(ConnectorRegistryRevision.__table__).values(
        environment_uid=scope, revision=revision, published_by_uid=actor,
        published_at=now(), bindings=snapshot,
        document_yaml=json.dumps({"kind": "retire_generation", "installation_uid": str(uid)}),
    )]


def _api_values(store, scope, key, installation, previous, payload, branch_uid, actor, *, local):
    from .admission import lock_admission, read_policy

    fields = ("api_release_uid", "api_workload_uid", "api_generation", "api_revision_uid")
    values = {field: previous[field] if previous else None for field in fields}
    release_uid = payload.api_release_uid
    if release_uid is None:
        return values, []

    workload_uid = _api_registration(release_uid, payload.api_workload_uid, branch_uid, local=local)
    revision_uid = payload.api_revision_uid
    if values["api_revision_uid"] and revision_uid is None:
        raise _unavailable("Republish the verified API revision")
    if revision_uid:
        try:
            if local:
                active = local_target(release_uid).revision_uid
            else:
                release = ResourceRelease.get(pk=str(release_uid))
                if (
                    str(release.uid) != str(release_uid)
                    or release.release_kind != "fastapi"
                    or str(release.code_repository_branch_uid) != str(branch_uid)
                    or str(release.workload_user_uid) != str(workload_uid)
                ):
                    raise ValueError
                active = release.active_revision
            if str(active) != str(revision_uid):
                raise ValueError
        except Exception as exc:
            raise _unavailable("The API revision is not active on the registered release") from exc
    if (values["api_release_uid"], values["api_workload_uid"], values["api_revision_uid"]) == (
        str(release_uid), _uuid_string(workload_uid), _uuid_string(revision_uid)
    ):
        return values, []

    policy = read_policy(store, scope, allow_uninitialized=True, include_integrations=True)
    registry_revision = policy["connector_registry_revision"] if policy else 0
    generation = (values["api_generation"] or registry_revision) + 1
    if key == BANKING_CONNECTOR and values["api_generation"] is None:
        legacy = read_bindings(store, scope, registry_revision).get(BANKING_ADMISSION_KEY)
        if legacy and (
            legacy.installation_uid == UUID(str(installation["uid"]))
            and legacy.release_uid == release_uid and legacy.workload_uid == workload_uid
        ):
            generation = legacy.generation
    guards = []
    if policy:
        state = EnvironmentModuleActivation.__table__
        bindings = read_bindings(store, scope, registry_revision)
        revision, snapshots = _rotate_bindings(
            scope, installation, actor, policy, bindings, api=(release_uid, workload_uid)
        )
        retired = {
            name for name, binding in bindings.items()
            if str(binding.installation_uid) == str(installation["uid"])
            and (binding.release_uid, binding.workload_uid) != (release_uid, workload_uid)
        }
        guards = [
            lock_admission(scope),
            *snapshots,
            GuardedStatement(
                update(state)
                .where(state.c.environment_uid == scope, state.c.version == policy["version"])
                .values(
                    version=policy["version"] + 1, connector_registry_revision=revision,
                    active_integration_keys=sorted(set(policy["active_integration_keys"]) - retired),
                )
                .returning(state.c.environment_uid),
                expect_rows=1, label="erp_connector_api_policy_version",
            ),
        ]
    return dict(zip(fields, (release_uid, workload_uid, generation, revision_uid), strict=True)), guards


def _register(store, scope, key, actor, payload, site, branch_uid, existing, *, local):
    optional_fields = OPTIONAL_SURFACES.keys() & payload.model_fields_set
    if (
        existing is not None and optional_fields and payload.expected_version is None
        or payload.expected_version is not None and (existing is None or payload.expected_version != existing["version"])
    ):
        raise _conflict()
    installation = existing if existing is not None else _new_installation(scope, key, local=local)
    authority = {}
    if branch_uid is not None and _uuid_string(installation.get("repository_branch_uid")) != str(branch_uid):
        authority["repository_branch_uid"] = branch_uid
    previous = _deployment(store, installation) if existing is not None else None
    required_modules = payload.required_module_keys
    if required_modules is None and previous is not None:
        required_modules = previous["required_module_keys"]
    values = {
        "site_release_uid": payload.site_release_uid,
        "site_revision_uid": payload.site_revision_uid,
        "site_origin": site["origin"],
        "required_module_keys": required_modules,
        "mcp_resource_release_uid": None,
        "agent_uid": None,
    }
    api_values, guards = _api_values(
        store, scope, key, installation, previous, payload, branch_uid, actor, local=local,
    )
    values.update(api_values)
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
                _optional_surface({**installation, **authority}, scope, surface, uid, local=local)
            except Exception:
                errors[field] = "This optional resource is unavailable on the enrolled connector branch"
                continue
        values[field] = uid
        if uid is None and installation.get("approved_" + field) is not None:
            approvals["approved_" + field] = None

    details = {name: str(value) if isinstance(value, UUID) else value for name, value in values.items()}
    if (
        previous is not None and not authority and not approvals
        and all(previous[name] == value for name, value in details.items())
    ):
        return {**_result(installation), "optional_errors": errors}
    uid = UUID(str(installation["uid"]))
    stamp = now()
    registration = {
        **values, "registered_at": stamp, "registered_by_workload_uid": actor,
        "version": installation["version"] + 1 if existing is not None else 1,
    }
    if previous is not None:
        deployment_write = GuardedStatement(
            update(DEPLOYMENTS).where(
                DEPLOYMENTS.c.installation_uid == uid, DEPLOYMENTS.c.version == previous["version"],
            ).values(**registration).returning(DEPLOYMENTS.c.installation_uid),
            expect_rows=1, label="erp_registered_site_version",
        )
    else:
        deployment_write = insert(DEPLOYMENTS).values(installation_uid=uid, environment_uid=scope, **registration)
    details.update({name: _uuid_string(value) for name, value in authority.items()})
    if existing is None:
        try:
            store.write([
                *guards,
                insert(INSTALLATIONS).values(**installation, **authority, publisher_workload_uids=[], updated_at=stamp),
                deployment_write,
                _audit(installation, actor, installation["version"], "deployment", details, stamp),
            ])
        except MetaTableTransactionGuardError as exc:
            raise _conflict() from exc
        result = _result(installation)
    else:
        result = _write_change(
            store, installation, actor, "deployment", details,
            policy={**authority, **approvals}, statements=[deployment_write], guards=guards,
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
                if not _catalog_site(installation, deployment, service.scope, local=local):
                    raise ValueError("The registered site is unavailable")
            else:
                _optional_surface(installation, service.scope, payload.surface, value, local=local)
        except Exception as exc:
            raise _unavailable("ERP can approve only a current, verified connector resource") from exc
    return _write_change(
        service.store, installation, service.actor, "approval",
        {"surface": payload.surface, "previous_uid": _uuid_string(previous_uid), "resource_uid": _uuid_string(value)},
        policy={approved_field: value},
    )


def _activation_replay(service, installation, payload):
    event = service.store.one(select(CHANGES).where(
        CHANGES.c.environment_uid == service.scope, CHANGES.c.request_uid == payload.request_uid,
    ))
    if event is None:
        return None
    if (
        str(event["installation_uid"]) != str(installation["uid"])
        or str(event["actor_uid"]) != str(service.actor)
        or event["kind"] != "activation"
        or event["version"] != payload.expected_version + 1
        or event["details"]["enabled"] is not payload.enabled
    ):
        raise UserPreferencesError(409, "request_conflict", "Connector activation request UID was reused")
    return _result(installation, version=event["version"])


def _available_modules(policy):
    return (frozenset(policy["active_module_keys"]) | REQUIRED_MODULES) & provisioned_module_keys()


def _activation_blocker(deployment, available_modules):
    requirements = deployment["required_module_keys"] if deployment else None
    if requirements is None:
        return {
            "code": "connector_module_requirements_missing",
            "module_keys": [],
            "message": "This connector has yet to declare its required ERP modules.",
        }
    missing = sorted(module_closure(requirements) - available_modules)
    if not missing:
        return None
    names = ", ".join(MODULES[key].title for key in missing)
    return {
        "code": "connector_required_modules_inactive",
        "module_keys": missing,
        "message": f"This connector requires {names}. Activate the required modules in ERP Settings.",
    }


def activate(service, key, payload, *, local):
    """Apply the catalog switch and its existing ERP workflow admission atomically."""
    from .admission import lock_admission

    service.require_manager()
    installation = require_installation(service.store, service.scope, key)
    replay = _activation_replay(service, installation, payload)
    if replay:
        return replay
    if installation["version"] != payload.expected_version:
        raise _conflict()
    policy = service.integration_policy()
    if not policy["version"]:
        raise UserPreferencesError(409, "module_policy_unavailable", "Initialize ERP settings before activating connectors")
    if payload.enabled:
        deployment = _deployment(service.store, installation)
        if _catalog_site(installation, deployment, service.scope, local=local) is None:
            raise _unavailable("Connector configuration is unavailable until its site is deployed")
        blocker = _activation_blocker(deployment, _available_modules(policy))
        if blocker:
            raise UserPreferencesError(409, blocker["code"], blocker["message"])

    bindings = read_bindings(service.store, service.scope, policy["connector_registry_revision"])
    installation_uid = UUID(str(installation["uid"]))
    keys = {key for key, binding in bindings.items() if binding.installation_uid == installation_uid}
    active = set(policy["active_integration_keys"])
    if payload.enabled:
        active.update(keys)
    else:
        active.difference_update(keys)
    state = EnvironmentModuleActivation.__table__
    revision = policy["connector_registry_revision"]
    changes = []
    if installation["enabled"] and not payload.enabled:
        revision, changes = _rotate_bindings(
            service.scope, installation, service.actor, policy, bindings
        )
        deployment = _deployment(service.store, installation)
        if deployment and deployment["api_generation"] is not None:
            changes.append(GuardedStatement(
                update(DEPLOYMENTS).where(
                    DEPLOYMENTS.c.installation_uid == installation_uid,
                    DEPLOYMENTS.c.environment_uid == service.scope,
                    DEPLOYMENTS.c.api_generation == deployment["api_generation"],
                ).values(api_generation=DEPLOYMENTS.c.api_generation + 1)
                .returning(DEPLOYMENTS.c.installation_uid),
                expect_rows=1, label="erp_connector_retire_api",
            ))
    activation = GuardedStatement(
        update(state)
        .where(state.c.environment_uid == service.scope, state.c.version == policy["version"])
        .values(
            active_integration_keys=sorted(active), version=policy["version"] + 1,
            connector_registry_revision=revision,
            updated_at=now(), actor_uid=service.actor,
        ).returning(state.c.environment_uid),
        expect_rows=1, label="erp_connector_activation_policy_version",
    )
    try:
        return _write_change(
            service.store, installation, service.actor, "activation",
            {"enabled": payload.enabled, "previous_enabled": installation["enabled"]},
            policy={"enabled": payload.enabled}, guards=[lock_admission(service.scope)],
            statements=[activation, *changes], request_uid=payload.request_uid,
        )
    except (UserPreferencesError, BadRequestError, ConflictError):
        replay = _activation_replay(service, installation, payload)
        if replay:
            return replay
        raise


def _catalog_site(installation, deployment, scope, *, local):
    if deployment is not None and not local:
        return {
            "release_uid": str(deployment["site_release_uid"]),
            "revision_uid": str(deployment["site_revision_uid"]),
            "origin": deployment["site_origin"],
        }
    uid = deployment["site_release_uid"] if deployment is not None else installation["approved_site_release_uid"]
    if not uid:
        return None
    try:
        return _site(installation, scope, uid, current=deployment is not None, local=local)
    except Exception:
        return None


def _catalog_optional(installation, deployment, scope, surface, *, local):
    field = SURFACE_FIELDS[surface]
    uid = deployment[field] if deployment is not None else None
    if not uid:
        return None
    try:
        return _optional_surface(installation, scope, surface, uid, local=local)
    except Exception:
        return None


def catalog(service, policy, *, may_access, local):
    records = []
    available_modules = _available_modules(policy)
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
            enabled = installation["enabled"]
            site = _catalog_site(installation, deployment, service.scope, local=local) if enabled else None
            mcp = _catalog_optional(installation, deployment, service.scope, "mcp", local=local) if enabled else None
            agent = _catalog_optional(installation, deployment, service.scope, "agent", local=local) if enabled else None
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
                "enabled": enabled, "site": site, "mcp": mcp, "agent": agent,
                "required_module_keys": deployment["required_module_keys"] if deployment else None,
                "activation_blocker": _activation_blocker(deployment, available_modules),
                "approved": approved, "pending": pending,
            })
        last_key = rows[-1]["connector_key"]
    return {"can_manage": service.can_manage, "connectors": records}
