"""Direct Finance transfers and source-scoped read-only Banking exclusion."""

from uuid import UUID

from fastapi import Query, Request

from api.erp.approval_identity import direct_approver
from src.erp.finance.errors import FinanceError
from src.erp.finance.transfer_contracts import (
    ConfirmTransfer,
    Transfer,
    TransferStatus,
    TransferStatusQuery,
    TransferView,
    UndoTransfer,
)
from src.erp.finance.transfer_protection import transfer_status
from src.erp.finance.transfers import CardRepayments


def mount(router, root, saved_vendor, charge_peer, *, local):
    def direct(request):
        direct_approver(request, local=local, error=FinanceError)
        return CardRepayments(saved_vendor(request))

    @router.get(
        root + "/bank-movements/{movement_uid}/card-repayment/", response_model=TransferView
    )
    def repayment_view(
        request: Request, movement_uid: UUID, page_index: int = Query(0, ge=0, le=100_000)
    ):
        return direct(request).view(movement_uid, page_index)

    @router.post(root + "/card-repayments/", response_model=Transfer)
    def confirm_repayment(request: Request, payload: ConfirmTransfer):
        return direct(request).decide(payload)

    @router.post(root + "/card-repayments/{transfer_uid}/undo/", response_model=Transfer)
    def undo_repayment(request: Request, transfer_uid: UUID, payload: UndoTransfer):
        return direct(request).decide(payload, transfer_uid)

    @router.get(root + "/card-repayments/operations/{request_uid}/", response_model=Transfer)
    def repayment_result(request: Request, request_uid: UUID):
        return direct(request).recover(request_uid)

    @router.post(
        root + "/bank-movements/{movement_uid}/reconciliation/transfer-status/",
        response_model=TransferStatus,
    )
    def scoped_transfer_status(request: Request, movement_uid: UUID, payload: TransferStatusQuery):
        bank = charge_peer(request, payload.scope.binding, payload.scope)
        return transfer_status(bank, movement_uid, payload)
