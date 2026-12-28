"""Coordinate the independently committed Directory and People parts of a roster row."""

import logging
from typing import Literal
from uuid import UUID

from api.erp.people.identity import capabilities_for_person
from src.erp.base.service import BaseError
from src.erp.base.workspace_directory import WorkspaceUserResult
from src.erp.people.dependencies import Dependencies
from src.erp.people.errors import PeopleError
from src.erp.people.service import Service
from src.erp.people.store import Store
from src.erp.user_preferences.admission import guard_active
from src.erp.user_preferences.errors import UserPreferencesError

logger = logging.getLogger(__name__)


class WorkspaceImportResult(WorkspaceUserResult):
    employee_outcome: Literal["created", "reused", "skipped", "blocked", "retry_pending"]
    employee_uid: UUID | None = None
    employee_reason: str | None = None


def authorized_people(workspace, command, person, policy_version, *, local):
    base = workspace.directory
    capabilities = capabilities_for_person(person, local=local)
    if "people.write" not in capabilities:
        raise PeopleError(403, "forbidden", "People write access is required")
    guards = guard_active(
        workspace.environment,
        ("base", "people"),
        base.store.data_source_uid,
        local=local,
        policy_version=policy_version,
    )
    store = Store(local_only=local)
    if str(store.data_source_uid) != str(base.store.data_source_uid):
        raise PeopleError(503, "source_mismatch", "People and Base must share a DataSource")
    return Service(store, command.actor_uid, capabilities, Dependencies(base)), guards


def sync_workspace_user(workspace, command, person, policy_version, *, local):
    # Commit the Directory receipt first. Replays can independently finish employment.
    directory = workspace.sync_user(command)
    result = directory.model_dump()
    if directory.outcome == "superseded" or directory.source_state != "active":
        return WorkspaceImportResult(**result, employee_outcome="skipped")
    try:
        link_guards = workspace.employment_guards(command, directory.person_uid)
        if link_guards is None:
            return WorkspaceImportResult(
                **{**result, "outcome": "superseded"}, employee_outcome="skipped"
            )
        people, admission = authorized_people(
            workspace, command, person, policy_version, local=local
        )
        employee = people.register_workspace_employee(
            person_uid=directory.person_uid,
            operating_company_uid=command.pinned_operating_company_uid,
            operation_uid=command.operation_uid,
            guards=[*admission, *link_guards],
        )
        return WorkspaceImportResult(**result, **employee)
    except (PeopleError, BaseError, UserPreferencesError) as exc:
        if exc.code in {
            "workspace_enrollment_changed",
            "workspace_company_changed",
            "module_policy_changed",
        }:
            raise
        if exc.status < 500 and exc.status != 409:
            reason = {
                "workspace_company_unavailable": "Select an active operating company or set one in ERP Shared defaults.",
                "module_disabled": "Enable the People module in ERP to register employees.",
                "forbidden": "The Workspace administrator needs People write access.",
                "inactive_reference": "Check the archived Person or operating company in Business Directory.",
            }.get(
                exc.code,
                "Check the Person and operating company in ERP before retrying employment.",
            )
            return WorkspaceImportResult(
                **result, employee_outcome="blocked", employee_reason=reason
            )
    except Exception as exc:
        # A transport failure may follow a successful commit. Never return private row data.
        logger.warning("Workspace Employee confirmation interrupted (%s)", type(exc).__name__)
    return WorkspaceImportResult(
        **result,
        employee_outcome="retry_pending",
        employee_reason="ERP saved the Person but has not confirmed employment. Retry the sync.",
    )
