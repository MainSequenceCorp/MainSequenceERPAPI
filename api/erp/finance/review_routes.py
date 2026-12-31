"""Separate direct ERP actions and delegated read or proposal authority."""

from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import Body, Request

from api.erp.approval_identity import direct_approver
from api.erp.team_memberships import verified_memberships
from src.erp.finance import adjustments, assets
from src.erp.finance.accounting import Accounting
from src.erp.finance.errors import FinanceError
from src.erp.finance.metatables import FinanceDecision
from src.erp.finance.review import Review, review
from src.erp.user_preferences.integrations import SCOPED_WORKFLOWS
from src.erp.user_preferences.review_access import Grant, Grants, options
from src.erp.user_preferences.scope import scope_for_request

from .identity import finance_capabilities, finance_role_groups


def grants_for(svc, scope, company, local):
    def authorized(person, workflow):
        if local:
            return True
        groups = finance_role_groups()
        memberships = verified_memberships(person, set().union(*groups.values()))
        return SCOPED_WORKFLOWS[workflow][2] in finance_capabilities(
            memberships, person.is_organization_admin, groups
        )

    return Grants(svc, scope, company, FinanceDecision, FinanceError, authorized)


def mount(app, root, service, local):
    def context(request, company, grant=None, workflow=None):
        if grant is None:
            direct_approver(request, local=local, error=FinanceError)
        svc = service()
        scope = scope_for_request(request, local=local)
        grants = grants_for(svc, scope, company, local)
        if grant:
            grants.check(grant, workflow, request)
        book = Accounting(svc, scope, company)
        book.grants = grants
        return book

    @app.get(root + "/grants/current/")
    def current_accounting_grant(request: Request, company: UUID, binding: str):
        svc = service()
        svc.require("finance.read")
        return grants_for(svc, scope_for_request(request, local=local), company, local).current(
            binding, request
        )

    @app.get(root + "/grants/")
    def accounting_grants(request: Request, company: UUID):
        a = context(request, company)
        a.finance.require("finance.configure")
        return dict(bindings=options(a.scope, local, "finance"), history=a.grants.history())

    @app.post(root + "/grants/")
    def accounting_grant(request: Request, company: UUID, payload: Grant):
        a = context(request, company)
        a.finance.require("finance.configure")
        return a.grants.save(payload)

    @app.post(root + "/review/")
    def accounting_review(request: Request, company: UUID, payload: Review):
        a = context(request, company, payload.grant_uid, "finance.accounting-review")
        result = review(a, payload)
        a.grants.check(payload.grant_uid, "finance.accounting-review", request)
        return result

    @app.get(root + "/posted-lines/")
    def posted_lines(request: Request, company: UUID):
        return adjustments.sources(context(request, company).book)

    @app.get(root + "/adjustments/")
    def adjustment_history(request: Request, company: UUID):
        return adjustments.history(context(request, company))

    @app.post(root + "/adjustments/")
    def adjustment_decision(
        request: Request,
        company: UUID,
        payload: Annotated[adjustments.Proposal | adjustments.Reject, Body(discriminator="kind")],
    ):
        grant = getattr(payload, "grant_uid", None)
        a = context(request, company, grant, "finance.adjustment-submit")
        return adjustments.decide(a, payload, request if grant else None)

    @app.get(root + "/assets/")
    def asset_register(
        request: Request, company: UUID, through: date | None = None, grant_uid: UUID | None = None
    ):
        a = context(request, company, grant_uid, "finance.asset-review")
        result = assets.register(a, through, delegated=bool(grant_uid))
        if grant_uid:
            a.grants.check(grant_uid, "finance.asset-review", request)
        return result

    @app.post(root + "/assets/")
    def record_asset(request: Request, company: UUID, payload: assets.AssetEvent):
        return assets.record(context(request, company), payload)
