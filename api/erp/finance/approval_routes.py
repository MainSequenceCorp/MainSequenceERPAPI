"""Versioned Finance approvals and read-only re-evaluation."""

from uuid import UUID

from erp_mail_contracts import FINANCE_MAIL
from fastapi import Request

from api.erp.approval_identity import direct_approver
from mainsequence.client import User
from src.erp.finance.collection_methods import CollectionChange, change_method
from src.erp.finance.continuation import PendingImports, resume
from src.erp.finance.errors import FinanceError
from src.erp.finance.import_posting import (
    PostingRule,
    Recheck,
    Source,
    policy_view,
    posting_decision,
)
from src.erp.user_preferences.scope import scope_for_request


def mount(app, prefix, service, local):
    def policy(request, company, command=None):
        data = policy_view(service(), scope_for_request(request, local=local), company, command)
        actor = User.get_requester() or User.get_logged_user()
        name = " ".join(
            filter(None, [getattr(actor, "first_name", None), getattr(actor, "last_name", None)])
        )
        label = (name or getattr(actor, "username", None) or "").strip()
        try:
            UUID(label)
        except ValueError:
            pass
        else:
            label = ""
        data["current_actor_display_name"] = label or "Current user"
        return data

    @app.get(prefix + "/import-posting-policy/")
    def read(request: Request, operating_company_uid: UUID, source: Source = FINANCE_MAIL):
        direct_approver(request, local=local, error=FinanceError)
        return policy(request, operating_company_uid)

    @app.put(prefix + "/import-posting-policy/")
    def configure(request: Request, payload: PostingRule):
        direct_approver(request, local=local, error=FinanceError)
        return policy(request, payload.operating_company_uid, payload)

    @app.post(prefix + "/import-posting-continuations/")
    def recover(request: Request, payload: PendingImports):
        direct_approver(request, local=local, error=FinanceError)
        return resume(
            service(),
            scope_for_request(request, local=local),
            payload.operating_company_uid,
            command=payload,
        )

    @app.put(prefix + "/invoices/{uid}/collection-method/")
    def update_collection_method(request: Request, uid: UUID, payload: CollectionChange):
        direct_approver(request, local=local, error=FinanceError)
        return change_method(service(), uid, payload)

    @app.get(prefix + "/invoices/{uid}/posting-decision/")
    def decision(request: Request, uid: UUID):
        direct_approver(request, local=local, error=FinanceError)
        return posting_decision(service(), scope_for_request(request, local=local), uid)

    @app.post(prefix + "/invoices/{uid}/posting-recheck/")
    def recheck(request: Request, uid: UUID, payload: Recheck):
        direct_approver(request, local=local, error=FinanceError)
        return posting_decision(service(), scope_for_request(request, local=local), uid, payload)
