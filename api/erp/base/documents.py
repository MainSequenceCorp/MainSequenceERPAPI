"""Authenticated direct-document routes. No provider, grant or actor selector."""

from uuid import UUID

from fastapi import APIRouter, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute

from api.erp.approval_identity import direct_approver
from src.erp.base.documents.contracts import (
    Capabilities,
    History,
    Revision,
    Snapshot,
    Sync,
    Upload,
    configured,
)
from src.erp.base.documents.service import Intake
from src.erp.base.service import BaseError
from src.erp.module_access import require_module
from src.erp.user_preferences.admission import guard_active, require_active
from src.erp.user_preferences.errors import UserPreferencesError
from src.erp.user_preferences.scope import scope_for_request


class PrivateRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def private(request):
            try:
                if request.method == "POST":
                    size = request.headers.get("content-length", "")
                    if not size.isdecimal() or int(size) > 2_700_000:
                        raise BaseError(413, "original_too_large", "Check the document size")
                    if request.headers.get("content-type", "").split(";")[0] != "application/json":
                        raise BaseError(415, "invalid_document", "Use a JSON submission")
                response = await handler(request)
                response.headers["Cache-Control"] = "private, no-store"
                return response
            except RequestValidationError:
                raise BaseError(
                    422, "invalid_document", "Check the document and request fields"
                ) from None
            except UserPreferencesError as exc:
                raise BaseError(
                    exc.status, "document_unavailable", "Check active module access"
                ) from None
            except BaseError:
                raise
            except Exception:
                # Validation errors, SDK exceptions and URLs can contain private material.
                raise BaseError(
                    503, "document_unavailable", "Direct documents are unavailable"
                ) from None

        return private


def mount(app, prefix, service, local):
    router = APIRouter(prefix=prefix + "/documents", route_class=PrivateRoute)

    def authorized(request, *, optional=False):
        base = service()
        base.require("base.read")
        grant = configured(local=local)
        if not grant or grant.actor_uid != base.actor_uid:
            if optional:
                return None
            raise BaseError(403, "document_disabled", "Direct documents are unavailable")
        direct_approver(request, local=local, error=BaseError)
        scope = scope_for_request(request, local=local)
        require_module("finance")
        policy = require_active(scope, ("finance",), local=local)
        from api.erp.finance.identity import actor_and_capabilities
        from src.erp.finance.direct_originals import confirmed_original
        from src.erp.finance.store import Store

        actor, caps = actor_and_capabilities(local=local)
        if actor != base.actor_uid or "finance.read" not in caps:
            raise BaseError(403, "document_denied", "Check access to Finance")
        finance = Store(local_only=local)
        if finance.data_source_uid != base.store.data_source_uid:
            raise BaseError(503, "document_unavailable", "Check the ERP DataSource")

        def guards():
            return guard_active(
                scope,
                ("finance",),
                base.store.data_source_uid,
                local=local,
                policy_version=policy["version"],
            )

        def confirmed(company, digest):
            require_active(scope, ("finance",), local=local)
            return confirmed_original(finance, scope, company, digest)

        return Intake(base, scope, grant, confirmed, guards=guards)

    @router.get("/capabilities/", response_model=Capabilities)
    def capabilities(request: Request):
        intake = authorized(request, optional=True)
        return intake.capabilities() if intake else Capabilities()

    @router.get("/", response_model=History)
    def history(
        request: Request,
        operating_company_uid: UUID,
        document_uid: UUID | None = None,
        page_index: int = Query(0, ge=0, le=100000),
        page_size: int = Query(25, ge=1, le=100),
    ):
        return authorized(request).history(
            operating_company_uid, document_uid, page_index, page_size
        )

    @router.post("/", response_model=Revision)
    def upload(request: Request, payload: Upload):
        return authorized(request).register(payload)

    @router.post("/artifacts/", response_model=Revision)
    def snapshot(request: Request, payload: Snapshot):
        return authorized(request).register(payload)

    @router.post("/{document_uid}/revisions/{revision}/sync/", response_model=Revision)
    def sync(request: Request, document_uid: UUID, revision: int, payload: Sync):
        return authorized(request).sync(document_uid, revision, payload)

    app.include_router(router)
