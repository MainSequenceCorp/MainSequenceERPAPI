"""Approval and enrollment contracts used by bank reconciliation."""

from uuid import UUID
from erp_mail_contracts import FINANCE_MAIL
from pydantic import Field
from src.erp.user_preferences.admission import require_integration
from src.erp.user_preferences.errors import UserPreferencesError
from .schemas import Input


class Approval(Input):
    request_uid: UUID
    expected_version: int = Field(strict=True, ge=0)
    enabled: bool = Field(strict=True)
    reason: str = Field(min_length=1, max_length=255)


def enrollment(finance, scope):
    try:
        binding = require_integration(scope, FINANCE_MAIL, local=finance.store.local_only)[
            "connector_binding"
        ]
        return {
            "installation_uid": str(binding.installation_uid),
            "binding_generation": binding.generation,
        }
    except UserPreferencesError as exc:
        if exc.status not in (403, 404, 409):
            raise
        return None
