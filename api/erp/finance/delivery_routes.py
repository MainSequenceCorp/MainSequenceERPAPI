"""Direct-person delivery review, isolated from connector intake."""

from uuid import UUID

from fastapi import Query, Request, Response

from api.erp.approval_identity import direct_approver
from src.erp.finance.deliveries import Deliveries
from src.erp.finance.delivery_contracts import (
    DeliveryDecision,
    DeliveryPage,
    DeliveryReceipt,
    Target,
)
from src.erp.finance.errors import FinanceError
from src.erp.user_preferences.scope import scope_for_request


def mount(app, prefix, service, local):
    root = prefix + "/document-deliveries/"

    def deliveries(request):
        return Deliveries(service(), scope_for_request(request, local=local))

    @app.get(root, response_model=DeliveryPage)
    def document_deliveries(
        request: Request,
        target_kind: Target | None = None,
        target_uid: UUID | None = None,
        review: bool = False,
        operating_company_uid: UUID | None = None,
        page_index: int = Query(default=0, ge=0, le=100_000),
    ):
        return deliveries(request).history(
            target_kind=target_kind,
            target_uid=target_uid,
            review=review,
            company=operating_company_uid,
            page_index=page_index,
        )

    @app.get(root + "operations/{request_uid}/", response_model=DeliveryReceipt)
    def document_operation(request: Request, request_uid: UUID):
        return deliveries(request).operation(request_uid)

    @app.post(root + "{receipt_uid}/decision/", response_model=DeliveryReceipt)
    def document_decision(request: Request, receipt_uid: UUID, payload: DeliveryDecision):
        direct_approver(request, local=local, error=FinanceError)
        return deliveries(request).decide(receipt_uid, payload)


def mount_v2(app, service, document_download, *, local):
    from src.erp.finance.document_admission import Documents
    from src.erp.finance.document_contracts import DecisionV2, DeliveryPageV2, ReceiptV2

    root = "/api/finance/v2/document-deliveries/"

    def documents(request):
        direct_approver(request, local=local, error=FinanceError)
        return Documents(service(), scope_for_request(request, local=local))

    @app.get(root, response_model=DeliveryPageV2)
    def document_deliveries_v2(
        request: Request,
        target_kind: Target | None = None,
        target_uid: UUID | None = None,
        review: bool = False,
        operating_company_uid: UUID | None = None,
        page_index: int = Query(default=0, ge=0, le=100_000),
    ):
        return documents(request).history(
            target_kind=target_kind,
            target_uid=target_uid,
            review=review,
            company=operating_company_uid,
            page_index=page_index,
        )

    @app.get(root + "operations/{request_uid}/", response_model=ReceiptV2)
    def document_operation_v2(request: Request, request_uid: UUID):
        return documents(request).operation(request_uid)

    @app.get(root + "{receipt_uid}/", response_model=ReceiptV2)
    def document_receipt_v2(request: Request, receipt_uid: UUID):
        return documents(request).detail(receipt_uid)

    @app.get(root + "{receipt_uid}/original/", response_class=Response)
    def document_original_v2(
        request: Request, receipt_uid: UUID, expected_version: int = Query(ge=1)
    ):
        return document_download(*documents(request).download(receipt_uid, expected_version))

    @app.post(root + "{receipt_uid}/decision/", response_model=ReceiptV2)
    def document_decision_v2(request: Request, receipt_uid: UUID, payload: DecisionV2):
        return documents(request).decide(receipt_uid, payload)
