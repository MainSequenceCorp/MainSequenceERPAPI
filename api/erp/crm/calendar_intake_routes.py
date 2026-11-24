"""CRM-owned Calendar review resolution and Interaction commands."""

from fastapi import APIRouter, HTTPException, Request

from src.erp.crm.intake.calendar_intake import (
    CalendarIntake,
    CommitCalendar,
    ResolveCalendar,
)
from src.erp.crm.intake.connector import ConnectorBinding
from src.erp.module_access import require_integration

from .intake_routes import _intake_scope
from .service_adapter import context_for, invoke

router = APIRouter(prefix="/api/crm/v1/intake/calendar")


def _calendar_context(request: Request, key: str):
    context = context_for(request)
    invoke(lambda: context.require("crm.read"))
    invoke(lambda: context.require("crm.transfer.import"))
    policy = require_integration(key)
    if policy["connector_binding"].workflow_key != "crm.calendar-import":
        raise HTTPException(403, "Calendar intake requires an authorized calendar workflow")
    scope_uid, registry, local = _intake_scope(request)
    binding = invoke(lambda: ConnectorBinding.from_registration(policy["connector_binding"], local=local))
    return context, CalendarIntake(binding, scope_uid, registry)


@router.post("/resolve/")
def resolve_calendar(request: Request, payload: ResolveCalendar):
    context, intake = _calendar_context(request, payload.binding)
    return invoke(lambda: intake.resolve(context.actor_uid, payload))


@router.post("/commit/")
def commit_calendar(request: Request, payload: CommitCalendar):
    context, intake = _calendar_context(request, payload.binding)
    if payload.action == "create":
        invoke(lambda: context.require("crm.create"))
    if payload.action == "update":
        if intake.binding.registration.connector_key == "google-workspace":
            raise HTTPException(410, "Edit the existing Interaction in CRM.")
        invoke(lambda: context.require("crm.edit"))
    return invoke(lambda: intake.commit(context.actor_uid, payload))
