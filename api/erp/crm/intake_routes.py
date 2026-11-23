"""CRM-owned Contacts intake and the Connector's authenticated grant lifecycle."""

from secrets import compare_digest
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request

from mainsequence.client import User
from src.erp.crm.intake.connector import (
    FENCE_PATH,
    LOCAL_TOKEN_HEADER,
    CommitContact,
    ConnectorBinding,
    FenceTransition,
    ResolveContacts,
    is_loopback,
)
from src.erp.crm.intake.connector_intake import (
    ContactsIntake,
    IntakeStore,
    transition_fence,
)
from src.erp.crm.platform.catalog import configured_registry
from src.erp.crm.platform.runtime import request_port
from src.erp.module_access import require_integration
from src.erp.user_preferences.admission import guard_active
from src.erp.user_preferences.admission import require_integration as require_scope_integration
from src.erp.user_preferences.connector_registry import cleanup_registrations
from src.erp.user_preferences.identity import connector_request_person, require_workflow_admin
from src.erp.user_preferences.integrations import CRM_IMPORT_PERMISSIONS
from src.erp.user_preferences.scope import configured_source, scope_for_request
from src.erp.user_preferences.store import configured_store

from .service_adapter import context_for, invoke

router = APIRouter()


def _intake_scope(request: Request):
    local = request.app.state.mainsequence_request_identity["mode"] == "local"
    if local and not is_loopback(request.client.host if request.client else None):
        raise HTTPException(status_code=403, detail="Local CRM intake accepts loopback requests only")
    scope_uid = scope_for_request(request, local=local)
    registry = request_port(request, "crm_registry") or configured_registry()
    if local and configured_source(local=True) != UUID(str(registry.data_source_uid)):
        raise HTTPException(status_code=503, detail="Local CRM intake is outside the selected DataSource")
    return scope_uid, registry, local


def _business_intake(request: Request, workflow: str):
    context = context_for(request)
    for capability in sorted(CRM_IMPORT_PERMISSIONS):
        invoke(lambda: context.require(capability))
    policy = require_integration(workflow)
    if policy["connector_binding"].workflow_key not in {"crm.contacts-import", "crm.gmail-review-and-sync"}:
        raise HTTPException(403, "This workflow cannot submit contacts")
    scope_uid, registry, local = _intake_scope(request)
    binding = invoke(lambda: ConnectorBinding.from_registration(policy["connector_binding"], local=local))
    return context, ContactsIntake(binding, scope_uid, registry=registry, workflow=workflow)


@router.post("/api/crm/v1/intake/resolve/")
def resolve_contacts(request: Request, payload: ResolveContacts):
    context, intake = _business_intake(request, payload.binding)
    return invoke(lambda: intake.resolve(context.actor_uid, payload))


@router.post("/api/crm/v1/intake/commit/")
def commit_contact(request: Request, payload: CommitContact):
    context, intake = _business_intake(request, payload.binding)
    if payload.action == "create":
        invoke(lambda: context.require("crm.create"))
    return invoke(lambda: intake.commit(context.actor_uid, payload))


def _authorize_fence(request, payload, registration, *, local):
    caller = UUID(str(User.get_logged_user().uid))
    if payload.installation_uid != registration.installation_uid:
        return False
    if local:
        binding = invoke(lambda: ConnectorBinding.from_registration(registration, local=True))
        token = request.headers.get(LOCAL_TOKEN_HEADER, "")
        return caller == payload.actor_uid and compare_digest(
            token.encode(), (binding.local_token or "").encode()
        )
    return caller == registration.workload_uid


@router.post(FENCE_PATH)
def update_fence(request: Request, payload: FenceTransition):
    scope_uid, registry, local = _intake_scope(request)
    store = IntakeStore(registry)
    guards = ()
    if payload.action == "open":
        policy = require_scope_integration(scope_uid, payload.binding, local=local)
        registration = policy["connector_binding"]
        allowed = registration.workflow.module == "crm" and _authorize_fence(request, payload, registration, local=local)
        if not allowed:
            raise HTTPException(status_code=403, detail="The submitting workload is not authorized")
        require_workflow_admin(
            registration, lambda: connector_request_person(payload.actor_uid, scope_uid, local=local)
        )
        guards = guard_active(
            scope_uid, (registration.workflow.module,), store.data_source_uid, local=local,
            policy_version=policy["version"],
        )
    else:
        caller = UUID(str(User.get_logged_user().uid))
        registrations = cleanup_registrations(
            configured_store(local=local, policy_only=True), scope_uid, None,
            payload.installation_uid, workload_uid=None if local else caller,
        )
        allowed = False
        for registration in registrations:
            try:
                if registration.workflow.module == "crm" and registration.key == payload.binding and _authorize_fence(request, payload, registration, local=local):
                    allowed = True
                    break
            except HTTPException as exc:
                if not local or exc.status_code != 503:
                    raise
    if not allowed:
        raise HTTPException(status_code=403, detail="The submitting workload is not authorized")
    return invoke(lambda: transition_fence(store, scope_uid, payload, policy_guards=guards))
