"""Finance API with independent identity, readiness and module-owned storage."""

import logging
import os
from typing import Annotated, Literal
from urllib.parse import quote
from uuid import UUID

from erp_mail_contracts.commands import INVOICE_FILE_MAX_BASE64, InvoiceFileUpload
from fastapi import FastAPI, Query, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic import ValidationError
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from api.erp.base.identity import actor_and_capabilities as base_identity
from api.erp.collections import (
    PageIndex,
    PageSize,
    SearchText,
    collection_get,
    reference_page,
    reference_record,
)
from mainsequence.server.fastapi import install_request_identity
from src.erp.base.service import BaseError
from src.erp.base.service import Service as BaseService
from src.erp.base.store import Store as BaseStore
from src.erp.finance.dependencies import Dependencies
from src.erp.finance.employee_expenses import AUDIT_RESOURCE as EXPENSE_AUDIT_RESOURCE
from src.erp.finance.employee_expenses import EmployeeExpenses
from src.erp.finance.errors import FinanceError
from src.erp.finance.invoice_files import InvoiceFiles, OriginalInvoice
from src.erp.finance.metatables import AuditEvent
from src.erp.finance.schemas import (
    AllocationInput,
    ExpensePersonLink,
    ExpenseSettlement,
    FromSalesInput,
    InvoiceCreate,
    InvoiceUpdate,
    PaymentCreate,
    PaymentUpdate,
    ReverseAllocation,
    VersionInput,
    VoidInput,
)
from src.erp.finance.service import Service
from src.erp.finance.store import SCHEMA_REVISION, Store
from src.erp.module_access import module_available
from src.erp.module_access.http import install_module_admission
from src.erp.modules import resolve_modules

from .banking_routes import FENCE_PATH, banking_routes
from .identity import actor_and_capabilities

PREFIX = "/api/finance/v1"
INVOICE_DOCUMENTS = PREFIX + "/invoices/{uid}/documents/"
EMPLOYEE_EXPENSES = PREFIX + "/employee-expenses"
DOCUMENT_UPLOAD = {
    "requestBody": {
        "required": True,
        "content": {"application/json": {"schema": InvoiceFileUpload.model_json_schema()}},
    }
}


async def invoice_upload(request: Request):
    media_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if media_type != "application/json":
        raise FinanceError(415, "invalid_invoice_file", "Send the invoice file as JSON")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > INVOICE_FILE_MAX_BASE64 + 4096:
            raise FinanceError(
                413, "invoice_file_too_large", "The invoice file must be 2 MB or smaller"
            )
        body.extend(chunk)
    try:
        upload = InvoiceFileUpload.model_validate_json(body)
    except ValidationError:
        raise FinanceError(
            422, "invalid_invoice_file", "Send a filename, media type and Base64 invoice file"
        ) from None
    return OriginalInvoice.from_upload(upload)


def document_download(descriptor, content):
    filename = quote(descriptor["filename"], safe="")
    return Response(
        content,
        media_type=descriptor["media_type"],
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{filename}",
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


def discovery(resource):
    invoice = resource == "invoices"
    fields = [
        ("name", "Reference", "primary"),
        ("party_name", "Customer / vendor", "secondary"),
        ("state", "Status", "secondary"),
        ("total", "Total", "secondary"),
        ("allocated", "Allocated", "secondary"),
        ("currency_code", "Currency", "secondary"),
    ]
    if invoice:
        fields.append(("collection_method", "Collection method", "secondary"))
    return {
        "contract": "command-center.resource_discovery@v1",
        "resource": {
            "id": resource,
            "label": "Invoices and bills" if invoice else "Payments",
            "item_label": "invoice" if invoice else "payment",
            "identity": {"fields": ["uid"]},
        },
        "list": {
            "controls": {
                "search": {
                    "placeholder": "Search by reference or party",
                    "fields": ["name", "party_name"],
                },
                "filters": [
                    {
                        "key": "state",
                        "label": "Status",
                        "type": "select",
                        "options": [
                            {"value": s, "label": s.title()} for s in ["draft", "posted", "void"]
                        ],
                    }
                ],
                "ordering": [],
            },
            "columns": [
                {
                    "id": key.replace("_", "-"),
                    "header": label,
                    "value_path": key,
                    "data_type": "text",
                    "default_visible": True,
                    "hideable": key != "name",
                    "importance": importance,
                }
                for key, label, importance in fields
            ],
        },
        "bulk_actions": [],
    }


def expense_discovery():
    fields = (
        ("name", "Reference"),
        ("supplier_name", "Supplier"),
        ("company_name", "Operating company"),
        ("person_name", "Person"),
        ("person_link_status", "Person link"),
        ("total", "Total"),
        ("currency_code", "Currency"),
        ("state", "Status"),
    )
    return {
        "contract": "command-center.resource_discovery@v1",
        "resource": {
            "id": "employee-expenses",
            "label": "Employee expenses",
            "item_label": "expense",
            "identity": {"fields": ["uid"]},
        },
        "list": {
            "controls": {
                "search": {
                    "placeholder": "Search by reference, supplier, company or person",
                    "fields": [
                        "supplier_reference", "supplier_name", "company_name", "person_name", "printed_buyer"
                    ],
                },
                "filters": [],
                "ordering": [],
            },
            "columns": [
                {
                    "id": key.replace("_", "-"),
                    "header": title,
                    "value_path": key,
                    "data_type": "text",
                    "default_visible": True,
                    "hideable": key != "name",
                    "importance": "primary" if key == "name" else "secondary",
                }
                for key, title in fields
            ],
        },
        "bulk_actions": [],
    }


def expense_people_lookup(finance, *, local):
    if not module_available("people"):
        return None
    from api.erp.people.identity import actor_and_capabilities as people_identity
    from src.erp.people.dependencies import Dependencies as PeopleDependencies
    from src.erp.people.errors import PeopleError
    from src.erp.people.service import Service as PeopleService
    from src.erp.people.store import Store as PeopleStore

    actor, capabilities = people_identity(local=local)
    if actor != finance.actor_uid or "people.read" not in capabilities:
        return None
    people = PeopleService(
        PeopleStore(local_only=local), actor, capabilities, PeopleDependencies(finance.dependencies.base)
    )

    def optional_employment(**references):
        try:
            return people.plan_active_employment_reference(**references)
        except PeopleError as exc:
            if exc.status != 503:
                raise
            return None, []

    return optional_employment


def service_for(app: FastAPI, *, local: bool) -> Service:
    actor, caps = actor_and_capabilities(local=local)
    base_actor, base_caps = base_identity(local=local)

    def sales():
        from src.erp.finance.sales_integration import configured_sales

        return configured_sales(local=local)

    dependencies = Dependencies(
        BaseService(BaseStore(local_only=local), base_actor, base_caps),
        sales if os.environ.get("FINANCE_SALES_ENABLED", "true") != "false" else None,
    )
    return Service(app.state.finance_store, actor, caps, dependencies)


def create_app(*, enabled=True, local=False, install_identity=True):
    resolve_modules(["base", "finance"] if enabled else [])
    app = FastAPI(title="Finance API", version="0.1.0")
    app.state.finance_store = Store(local_only=local)

    def service():
        return service_for(app, local=local)

    async def domain_error(_request, error):
        return JSONResponse(
            {"error": {"code": error.code, "message": error.message, **getattr(error, "details", {})}},
            status_code=error.status
        )

    from src.erp.user_preferences.errors import UserPreferencesError
    for error in [FinanceError, BaseError, UserPreferencesError]:
        app.add_exception_handler(error, domain_error)

    @app.exception_handler(RequestValidationError)
    async def validation_errors(request, error):
        path = request.url.path
        if (
            "/accounting/" in path
            or "/document-deliveries/" in path
            or "/intake/statements/" in path
            or "/intake/exports/" in path
            or "/card-repayments/" in path
            or path.endswith(("/card-repayment/", "/transfer-status/"))
            or path.endswith(
                (
                    "/issuer-verifications/",
                    "/collection-method/",
                    "/recurring-evidence/",
                    "/settlement-evidence/",
                    "/supplier-resolution/",
                )
            )
        ):
            return JSONResponse({"error":{"code":"invalid_evidence","message":"Verify evidence fields and versions"}},status_code=422)
        return await request_validation_exception_handler(request,error)

    @app.exception_handler(Exception)
    async def unexpected(_request, error):
        logging.getLogger(__name__).exception("Finance request failed", exc_info=error)
        return JSONResponse(
            {
                "error": {
                    "code": "unavailable",
                    "message": "Finance storage or identity is unavailable. Check readiness before retrying.",
                }
            },
            status_code=503,
        )

    @app.get("/healthz")
    def health():
        return {"status": "running", "module": "finance", "enabled": enabled}

    if enabled:
        from src.erp.base.documents.contracts import CONTRACT as intake_contract
        from src.erp.base.documents.contracts import configured as intake_grant
        from src.erp.finance.accounting_contracts import CONTRACT as accounting_contract
        from src.erp.finance.document_contracts import CONTRACT as document_v2

        from .accounting_routes import mount as mount_accounting
        from .approval_routes import mount as mount_approvals
        from .delivery_routes import mount as mount_deliveries
        from .delivery_routes import mount_v2

        mount_approvals(app, PREFIX, service, local)
        mount_accounting(app, PREFIX, service, local)
        mount_deliveries(app, PREFIX, service, local)
        if local:
            mount_v2(app, service, document_download, local=local)

        @app.get(PREFIX + "/ready/")
        def ready():
            from src.erp.finance.decisions import fingerprint
            current = service()
            current.require("finance.read")
            grant = intake_grant(local=local)
            return {
                "status": "ready",
                "module": "finance",
                "local": local,
                "schema_revision": SCHEMA_REVISION,
                "accounting_session": fingerprint([current.actor_uid, current.store.data_source_uid]),
                "contracts": [
                    accounting_contract,
                    "finance.review@v1", "finance.adjustments@v1", "finance.assets@v1",
                    "finance.document-admission@v1",
                    *([document_v2] if local else []),
                    *([intake_contract] if grant and grant.actor_uid == current.actor_uid else []),
                    "finance.statement-intake@v1",
                    "finance.export-intake@v1",
                    "finance.card-repayment@v1",
                ],
                "data_source_uid": current.store.data_source_uid,
                "dependencies": current.dependencies.ready(),
                "capabilities": sorted(current.capabilities),
                "sales_enabled": module_available("sales") and current.dependencies.sales_factory is not None,
            }

        # Direct document routes cannot be used to expand a scoped delegation.
        from api.erp.approval_identity import direct_routes

        previous_route = app.router.route_class
        app.router.route_class = direct_routes(local=local, error=FinanceError)

        @app.get(PREFIX + "/references/{resource}/")
        def references(
            resource: str,
            page_index: PageIndex = 0,
            page_size: PageSize = 25,
            search: SearchText = "",
        ):
            current = service()
            current.require("finance.read")
            return reference_page(
                current.dependencies.collection(
                    resource, page_index=page_index, page_size=page_size, search=search
                )
            )

        @app.get(PREFIX + "/sales-orders/{uid}/")
        def sales_order(uid: UUID):
            current = service()
            current.require("finance.read")
            return current.dependencies.sales().get(uid)

        @app.post(PREFIX + "/invoices/from-sales/", status_code=201)
        def from_sales(payload: FromSalesInput):
            return service().from_sales(payload.model_dump())

        @app.post(PREFIX + "/allocations/", status_code=201)
        def allocate(payload: AllocationInput):
            return service().allocate(payload.model_dump())

        @app.post(PREFIX + "/allocations/{uid}/reverse/")
        def reverse(uid: UUID, payload: ReverseAllocation):
            return service().reverse_allocation(uid, **payload.model_dump())

        @app.get(PREFIX + "/audit/")
        def audit(resource: Literal["invoices", "payments", "employee-expenses"], record_uid: UUID):
            current = service()
            current.require("finance.configure")
            stored_resource = EXPENSE_AUDIT_RESOURCE if resource == "employee-expenses" else resource
            return {
                "items": current.store.read(
                    select(AuditEvent.__table__)
                    .where(AuditEvent.resource == stored_resource, AuditEvent.record_uid == record_uid)
                    .order_by(AuditEvent.occurred_at.desc())
                    .limit(100)
                )
            }

        @app.get(EMPLOYEE_EXPENSES + "/discovery/")
        def describe_expenses():
            service().require("finance.read")
            return expense_discovery()

        @collection_get(app, EMPLOYEE_EXPENSES + "/")
        def employee_expenses(
            request: Request,
            page_index: PageIndex = 0,
            page_size: PageSize = 25,
            search: SearchText = "",
        ):
            allowed = {"page_index", "page_size", "search"}
            if set(request.query_params) - allowed:
                raise FinanceError(422, "invalid_query", "Unsupported employee expense query")
            return EmployeeExpenses(service()).collection(
                page_index=page_index, page_size=page_size, search=search
            )

        @app.get(EMPLOYEE_EXPENSES + "/{uid}/")
        def employee_expense(uid: UUID):
            return EmployeeExpenses(service()).get(uid)

        @app.get(EMPLOYEE_EXPENSES + "/{uid}/documents/{document_uid}/", response_class=Response)
        def download_expense_original(uid: UUID, document_uid: UUID):
            return document_download(*EmployeeExpenses(service()).download(uid, document_uid))

        @app.post(EMPLOYEE_EXPENSES + "/{uid}/settlement/")
        def settle_expense(request: Request, uid: UUID, payload: ExpenseSettlement):
            from src.erp.finance.expense_settlement import settle
            from src.erp.user_preferences.scope import scope_for_request

            current = service()
            current.require("finance.post")
            return settle(
                current, scope_for_request(request, local=local), uid, payload,
                plan_employee=expense_people_lookup(current, local=local)
                if payload.action != "reverse" else None,
            )

        @app.put(EMPLOYEE_EXPENSES + "/{uid}/person/")
        def link_expense_person(uid: UUID, payload: ExpensePersonLink):
            current = service()
            current.require("finance.write")
            return EmployeeExpenses(current).link_person(
                uid,
                payload.person_uid,
                expected_version=payload.expected_version,
                plan_employee=expense_people_lookup(current, local=local),
            )

        @collection_get(app, PREFIX + "/inventory-valuations/")
        def inventory_valuations(
            page_index: PageIndex = 0, page_size: PageSize = 25
        ):
            return service().inventory_valuations(page_index=page_index, page_size=page_size)

        @app.get(PREFIX + "/inventory-valuations/{uid}/")
        def inventory_valuation(uid: UUID):
            return service().inventory_valuation(uid)

        @app.put(
            PREFIX + "/invoices/{uid}/invoice-file/",
            openapi_extra=DOCUMENT_UPLOAD,
        )
        async def attach_invoice_file(
            uid: UUID, expected_version: Annotated[int, Query(ge=1)], request: Request
        ):
            current = await run_in_threadpool(service)
            current.require("finance.write")
            original = await invoice_upload(request)
            row = await run_in_threadpool(
                InvoiceFiles(current).attach, uid, original, expected_version=expected_version
            )
            return reference_record(row)

        @app.get(PREFIX + "/invoices/{uid}/invoice-file/", response_class=Response)
        def download_invoice_file(uid: UUID):
            return document_download(*InvoiceFiles(service()).download(uid))

        @app.get(INVOICE_DOCUMENTS)
        def list_invoice_documents(uid: UUID):
            return InvoiceFiles(service()).list_documents(uid)

        @app.get(INVOICE_DOCUMENTS + "{document_uid}/", response_class=Response)
        def download_supporting_document(uid: UUID, document_uid: UUID):
            return document_download(*InvoiceFiles(service()).download_document(uid, document_uid))

        async def change_invoice_document(
            uid, document_uid, action, request_uid, expected_version, request
        ):
            current = await run_in_threadpool(service)
            current.require("finance.write")
            original = await invoice_upload(request)
            return await run_in_threadpool(
                InvoiceFiles(current).change_document,
                uid,
                document_uid,
                action,
                request_uid,
                expected_version,
                original,
            )

        @app.post(INVOICE_DOCUMENTS, status_code=201, openapi_extra=DOCUMENT_UPLOAD)
        async def add_invoice_document(
            uid: UUID,
            request_uid: UUID,
            expected_version: Annotated[int, Query(ge=1)],
            request: Request,
        ):
            return await change_invoice_document(
                uid, request_uid, "add", request_uid, expected_version, request
            )

        @app.put(INVOICE_DOCUMENTS + "{document_uid}/", openapi_extra=DOCUMENT_UPLOAD)
        async def replace_invoice_document(
            uid: UUID,
            document_uid: UUID,
            request_uid: UUID,
            expected_version: Annotated[int, Query(ge=1)],
            request: Request,
        ):
            return await change_invoice_document(
                uid, document_uid, "replace", request_uid, expected_version, request
            )

        @app.delete(INVOICE_DOCUMENTS + "{document_uid}/")
        def remove_invoice_document(
            uid: UUID,
            document_uid: UUID,
            request_uid: UUID,
            expected_version: Annotated[int, Query(ge=1)],
        ):
            return InvoiceFiles(service()).change_document(
                uid, document_uid, "remove", request_uid, expected_version
            )

        def mount(resource, create_schema, update_schema):
            prefix = PREFIX + "/" + resource

            @app.get(prefix + "/discovery/", name=resource + "-discovery")
            def describe():
                service().require("finance.read")
                return discovery(resource)

            @collection_get(app, prefix + "/", name=resource + "-list")
            def collection(
                request: Request,
                page_index: PageIndex = 0,
                page_size: PageSize = 25,
                search: SearchText = "",
                state: Literal["draft", "posted", "void"] | None = None,
            ):
                if set(request.query_params) - {"page_index", "page_size", "search", "state"}:
                    raise FinanceError(422, "invalid_query", "Unsupported Finance query")
                result = service().collection(
                    resource, page_index=page_index, page_size=page_size, search=search, state=state
                )
                return reference_page(result) if resource == "invoices" else result

            @app.post(prefix + "/", status_code=201, name=resource + "-create")
            def create(payload: create_schema):
                return service().save(
                    resource,
                    payload.model_dump(exclude={"request_uid"}),
                    request_uid=payload.request_uid,
                )

            @collection_get(app, prefix + "/{uid}/allocations/", name=resource + "-allocations")
            def allocations(
                uid: UUID,
                page_index: PageIndex = 0,
                page_size: PageSize = 25,
            ):
                return service().allocation_collection(
                    resource, uid, page_index=page_index, page_size=page_size
                )

            @app.get(prefix + "/{uid}/", name=resource + "-detail")
            def detail(uid: UUID):
                result = service().get(resource, uid)
                return reference_record(result) if resource == "invoices" else result

            @app.put(prefix + "/{uid}/", name=resource + "-update")
            def edit(uid: UUID, payload: update_schema):
                excluded = {"expected_version"}
                if resource == "invoices" and "due_date" not in payload.model_fields_set:
                    excluded.add("due_date")
                return service().save(
                    resource,
                    payload.model_dump(exclude=excluded),
                    uid=uid,
                    expected_version=payload.expected_version,
                )

            @app.post(prefix + "/{uid}/post/", name=resource + "-post")
            def post(uid: UUID, payload: VersionInput):
                return service().transition(resource, uid, "post", payload.expected_version)

            @app.post(prefix + "/{uid}/void/", name=resource + "-void")
            def void(uid: UUID, payload: VoidInput):
                return service().transition(
                    resource, uid, "void", payload.expected_version, payload.reason
                )

        mount("invoices", InvoiceCreate, InvoiceUpdate)
        mount("payments", PaymentCreate, PaymentUpdate)
        app.router.route_class = previous_route
        banking = banking_routes(service, app.state.finance_store, local=local)
        app.state.erp_mcp_banking_routes = tuple(banking.routes)
        app.include_router(banking)
    install_module_admission(app, "finance", policy_exempt=(("POST", FENCE_PATH),))
    if install_identity:
        install_request_identity(app)
    return app


app = create_app()
