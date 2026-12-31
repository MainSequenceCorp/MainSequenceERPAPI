"""Direct-person Finance accounting operations under shared module admission."""

from uuid import UUID

from fastapi import Query, Request

from api.erp.approval_identity import direct_approver
from src.erp.finance.accounting import Accounting, companies
from src.erp.finance.accounting_contracts import Intent, ReportQuery, Source, SourceKind, Submission
from src.erp.finance.accounting_reports import Reports
from src.erp.finance.errors import FinanceError
from src.erp.user_preferences.scope import scope_for_request


def mount(app, prefix, service, local):
    root = prefix + "/accounting"
    company = root + "/{company}"

    from .review_routes import grants_for
    from .review_routes import mount as mount_review

    mount_review(app, company, service, local)

    def books(request, company):
        direct_approver(request, local=local, error=FinanceError)
        a = Accounting(service(), scope_for_request(request, local=local), company)
        a.grants = grants_for(a.finance, a.scope, company, local)
        return a

    @app.get(root + "/companies/")
    def accounting_companies(request: Request):
        direct_approver(request, local=local, error=FinanceError)
        return companies(service())

    @app.get(company + "/configuration/")
    def accounting_configuration(request: Request, company: UUID):
        return books(request, company).configuration()

    @app.get(company + "/sources/{kind}/{source}/")
    def accounting_source(request: Request, company: UUID, kind: SourceKind, source: UUID):
        return books(request, company).review(Source(kind=kind, uid=source))

    @app.get(company + "/journals/")
    def accounting_journals(
        request: Request, company: UUID, cursor: int = Query(0, ge=0, le=999999999)
    ):
        return books(request, company).journals(cursor)

    @app.get(company + "/journals/{entry}/")
    def accounting_entry(request: Request, company: UUID, entry: UUID):
        return books(request, company).detail(entry)

    @app.post(company + "/preview/")
    def accounting_preview(request: Request, company: UUID, payload: Intent):
        return books(request, company).preview(payload)

    @app.post(company + "/commands/")
    def accounting_command(request: Request, company: UUID, payload: Submission):
        return books(request, company).submit(payload)

    @app.get(company + "/receipts/{operation}/")
    def accounting_receipt(request: Request, company: UUID, operation: UUID):
        return books(request, company).receipt(operation)

    @app.post(company + "/reports/")
    def accounting_report(request: Request, company: UUID, payload: ReportQuery):
        return Reports(books(request, company).book).run(payload)
