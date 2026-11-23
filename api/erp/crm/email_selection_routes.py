"""Connector-only check immediately before reading one selected email thread."""

from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from pydantic import Field

from src.erp.crm.emails.evidence import MailboxGrant
from src.erp.crm.emails.store import EmailStore
from src.erp.user_preferences.admission import require_integration
from src.erp.user_preferences.identity import connector_request_person, require_workflow_admin

from .intake_routes import _authorize_fence, _intake_scope
from .service_adapter import invoke

SELECTION_PATH = "/api/crm/v1/intake/email/selection/"
email_selection_router = APIRouter()


class SelectionCheck(MailboxGrant):
    actor_uid: UUID
    selection_uid: UUID
    thread_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,256}$")
    cutoff_ms: int = Field(ge=0, le=2**63 - 1, strict=True)
    selection_version: int = Field(ge=1, le=2**63 - 1, strict=True)


@email_selection_router.post(SELECTION_PATH)
def validate_email_selection(request: Request, payload: SelectionCheck):
    scope, registry, local = _intake_scope(request)
    policy = require_integration(scope, payload.binding, local=local)
    binding = policy["connector_binding"]
    if binding.workflow_key != "crm.gmail-review-and-sync" or not _authorize_fence(request, payload, binding, local=local):
        raise HTTPException(403, "The submitting workload is not authorized")
    require_workflow_admin(
        binding, lambda: connector_request_person(payload.actor_uid, scope, local=local)
    )
    if local:
        from src.erp.crm.emails.sqlite_store import SQLiteEmailStore

        store = SQLiteEmailStore(registry)
    else:
        store = EmailStore(registry)
    invoke(
        lambda: store.validate_selection(
            payload.actor_uid,
            {
                "uid": payload.selection_uid,
                "provider_thread_id": payload.thread_id,
                "sync_after_ms": payload.cutoff_ms,
                "version": payload.selection_version,
                "source_key": payload.account_key,
            },
            payload,
            scope=scope,
        )
    )
    return {"selection_active": True}
