"""Join authorized Finance observations to Directory decisions on demand."""

from uuid import UUID

from fastapi import Request

from api.erp.approval_identity import direct_approver
from src.erp.base.authorities import IssuerVerification, support, verify
from src.erp.base.service import BaseError
from src.erp.base.supplier_resolutions import (
    ResolutionChange,
    Source,
    change,
    record_key,
    resolution,
)
from src.erp.module_access import admitted_guards, module_available, require_module
from src.erp.user_preferences.scope import scope_for_request


def mount(app, prefix, service, local):
    def authorized(directory, scope, *, needed):
        if module_available("finance"):
            from api.erp.finance.identity import actor_and_capabilities

            actor, caps = actor_and_capabilities(local=local)
            if str(actor) == str(directory.actor_uid) and "finance.read" in caps:
                require_module("finance")
                from src.erp.finance.bank_charges import BankCharges
                from src.erp.finance.dependencies import Dependencies
                from src.erp.finance.service import Service
                from src.erp.finance.store import Store

                finance = Service(Store(local_only=local), actor, caps, Dependencies(directory))
                if str(finance.store.data_source_uid) != str(directory.store.data_source_uid):
                    raise BaseError(
                        503, "source_mismatch", "Directory and Finance must share storage"
                    )
                return BankCharges(finance, scope, local=local)
        if needed:
            raise BaseError(403, "forbidden", "Banking observations require Finance access")

    def account(directory, scope, key, *, target=None):
        bank = authorized(directory, scope, needed=True)
        from src.erp.finance.supplier_links import checked_account

        return checked_account(bank, key, target=target)

    def issuer_changed(directory, scope, company, party):
        bank = authorized(directory, scope, needed=False)
        if bank is not None:
            from src.erp.finance.continuation import notify

            notify(bank.finance, scope, company, party=party)

    @app.get(prefix + "/issuer-verifications/")
    def validators():
        service().require("base.read")
        return support()

    @app.post(prefix + "/issuer-verifications/")
    def authority(request: Request, payload: IssuerVerification):
        directory = service()
        direct_approver(request, local=local, error=BaseError)
        scope = scope_for_request(request, local=local)
        outcome = verify(
            directory, scope, payload, admitted_guards("base", directory.store.data_source_uid)
        )
        if outcome["changed"] and outcome["status"] == "verified":
            issuer_changed(
                directory, scope, payload.operating_company_uid, outcome["canonical_party_uid"]
            )
        return outcome

    @app.get(prefix + "/supplier-resolutions/")
    def read(
        request: Request,
        operating_company_uid: UUID,
        observed_party_uid: UUID,
        source: Source,
        bank_account_uid: UUID | None = None,
    ):
        directory = service()
        scope = scope_for_request(request, local=local)
        key = record_key(operating_company_uid, source, observed_party_uid, bank_account_uid)
        info = account(directory, scope, key)[0] if bank_account_uid else {}
        return {**resolution(directory, scope, key), **info}

    @app.put(prefix + "/supplier-resolutions/")
    def save(request: Request, payload: ResolutionChange):
        directory = service()
        direct_approver(request, local=local, error=BaseError)
        directory.require("base.configure")
        scope = scope_for_request(request, local=local)
        info, steps = {}, []
        if payload.bank_account_uid:
            key = record_key(
                payload.operating_company_uid,
                payload.source,
                payload.observed_party_uid,
                payload.bank_account_uid,
            )
            info, steps = account(directory, scope, key, target=payload.canonical_party_uid)
            if info.get("unassigned_merchant") and payload.basis != "revoked":
                raise BaseError(
                    409, "unassigned_merchant", "Identify the merchant before correcting a mapping"
                )
        guards = [*admitted_guards("base", directory.store.data_source_uid), *steps]
        response = {**change(directory, scope, payload, guards=guards), **info}
        if payload.source == "finance.mail-import" and response["decision"] == "verified":
            issuer_changed(
                directory, scope, payload.operating_company_uid, payload.observed_party_uid
            )
        return response

    @app.get(prefix + "/parties/{uid}/supplier-resolutions/")
    def observed(request: Request, uid: UUID):
        directory = service()
        scope = scope_for_request(request, local=local)
        party = directory.get("parties", uid)
        bank = authorized(directory, scope, needed=False)
        items = []
        if bank and party["kind"] == "organization":
            from src.erp.finance.supplier_links import observations

            for key, info in observations(bank, uid):
                items.append({**resolution(directory, scope, key), **info})
        return {
            "observed_party_uid": str(uid),
            "observed_party_display_name": party["display_name"],
            "items": items,
            "unassigned_merchant": bool(items)
            and all(item.get("unassigned_merchant") for item in items),
            "can_configure": "base.configure" in directory.capabilities
            and any(item.get("can_configure") for item in items),
        }
