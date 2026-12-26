"""Shared guards for existing payment, vendor and connector operations."""

from .errors import FinanceError
from .transfer_contracts import TransferStatus

LINKED = "internal_transfer"


def exclusion(movement):
    if movement["state"] == LINKED:
        return LINKED
    if movement["evidence"].get("entry_kind") == "repayment":
        return "repayment"
    return None


def require_ordinary(movement):
    if exclusion(movement):
        raise FinanceError(
            409,
            "transfer_excluded",
            "Review this booking in Bank reconciliation as a card repayment.",
        )


def transfer_status(bank, movement_uid, query):
    bank.finance.require("finance.read")
    _, _, movement = bank.scoped_movement(movement_uid, query.scope, status_read=True)
    reason = exclusion(movement)
    return TransferStatus(
        movement_uid=movement_uid,
        movement_version=movement["version"],
        state=movement["state"],
        excluded=reason is not None,
        reason=reason,
    )
