"""Dispatch an admitted connector command to business owners under the enrolled person's identity."""

from erp_mail_contracts.commands import PURCHASING_MAIL
from sqlalchemy import select

from api.erp.base.identity import capabilities_for_person as directory_permissions
from src.erp.base.service import BaseError
from src.erp.base.service import Service as Directory
from src.erp.base.store import Store as DirectoryStore
from src.erp.catalog.service import CatalogError
from src.erp.finance.errors import FinanceError
from src.erp.purchasing.errors import PurchasingError
from src.erp.user_preferences.admission import guard_active
from src.erp.user_preferences.errors import UserPreferencesError


def _company_directory(actor, person, scope, policy_version, *, local):
    base = Directory(
        DirectoryStore(local_only=local), actor, directory_permissions(person, local=local)
    )
    guard_active(
        scope,
        ("base", "finance"),
        base.store.data_source_uid,
        local=local,
        policy_version=policy_version,
    )
    return base


def active_company(actor, person, scope, policy_version, company_uid, *, local):
    """Check one selection under the same policy and visibility rules as the picker."""
    base = _company_directory(actor, person, scope, policy_version, local=local)
    try:
        company = base.get("operating-companies", company_uid)
    except BaseError as error:
        raise UserPreferencesError(error.status, error.code, error.message) from error
    if company["archived_at"] is not None:
        raise UserPreferencesError(403, "inactive_company", "Choose an active operating company")
    return company["uid"]


def companies(actor, person, scope, policy_version, *, local):
    base = _company_directory(actor, person, scope, policy_version, local=local)
    try:
        items = []
        page_index = 0
        while True:
            page = base.collection("operating-companies", page_index=page_index, page_size=100)
            items.extend(
                {"uid": row["uid"], "display_name": row["display_name"]} for row in page["items"]
            )
            if not page["pageInfo"]["hasNextPage"]:
                break
            page_index += 1
        settings = base.table("settings")
        defaults = base.store.read(
            select(settings.c.operating_company_uid).where(settings.c.key == "default")
        )
        selected = defaults[0]["operating_company_uid"] if defaults else None
        return {
            "items": items,
            "default_operating_company_uid": selected
            if any(row["uid"] == selected for row in items)
            else None,
        }
    except BaseError as error:
        raise UserPreferencesError(error.status, error.code, error.message) from error


def dispatch(key, command, person, scope, policy_version, *, local, review_origin=None, document_binding=None):
    actor = command.actor_uid
    base = Directory(
        DirectoryStore(local_only=local), actor, directory_permissions(person, local=local)
    )

    def guards(*modules):
        return guard_active(
            scope, modules, base.store.data_source_uid, local=local, policy_version=policy_version
        )

    try:
        from api.erp.purchasing.mail import mail_service

        if key == PURCHASING_MAIL:
            from src.erp.purchasing.mail_import import PurchaseImport

            owner = mail_service(person, base, None, local=local)
            return PurchaseImport(
                owner, scope, lambda: guards("base", "catalog", "purchasing")
            ).run(command)
        from api.erp.finance.identity import (
            ALL_CAPABILITIES,
            finance_capabilities,
            finance_role_groups,
        )
        from api.erp.people.identity import capabilities_for_person as people_permissions
        from src.erp.finance.dependencies import Dependencies
        from src.erp.finance.mail_import import BillImport
        from src.erp.finance.service import Service as Finance
        from src.erp.finance.store import Store as FinanceStore
        from src.erp.people.dependencies import Dependencies as PeopleDependencies
        from src.erp.people.service import Service as People
        from src.erp.people.store import Store as PeopleStore

        caps = (
            ALL_CAPABILITIES
            if local
            else finance_capabilities(
                {str(getattr(t, "uid", t)) for t in person.organization_teams},
                person.is_organization_admin is True,
                finance_role_groups(),
            )
        )
        finance = Finance(FinanceStore(local_only=local), actor, caps, Dependencies(base))

        from src.erp.finance.source_evidence import InvoiceObservation, invoice_observation
        if isinstance(command,InvoiceObservation):
            if str(finance.store.data_source_uid)!=str(base.store.data_source_uid):
                raise FinanceError(503,"source_mismatch","Directory and Finance must share storage")
            return invoice_observation(finance,scope,command,guards("base","finance") if command.execute else [])

        def people_service():
            permissions = people_permissions(person, local=local)
            if "people.read" not in permissions:
                return None
            try:
                # The Base/Finance guard uses the same policy row and version.
                guards("people")
            except UserPreferencesError as exc:
                if exc.status in {403, 404, 503}:
                    return None
                raise
            return People(
                PeopleStore(local_only=local), actor, permissions, PeopleDependencies(base)
            )

        from src.erp.finance.deliveries import Deliveries
        from src.erp.finance.delivery_contracts import DocumentAdmission, ReceiptQuery
        from src.erp.finance.document_contracts import DocumentAdmissionV2, ReceiptQueryV2
        from src.erp.user_preferences.integrations import FINANCE_DRIVE

        if isinstance(command, ReceiptQueryV2):
            from src.erp.finance.document_admission import Documents
            from src.erp.user_preferences.integrations import document_label, document_workflow

            guards("base", "finance")
            owner = Documents(finance, scope, lambda: guards("base", "finance"))
            if isinstance(command, DocumentAdmissionV2):
                return owner.admit(
                    command, binding=key, label=document_label(document_binding),
                    legacy_source=document_workflow(document_binding).legacy_source,
                )
            return owner.operation(
                command.request_uid, binding=key, installation=command.installation_uid,
            )

        if isinstance(command, ReceiptQuery):
            owner = Deliveries(finance, scope, lambda: guards("base", "finance"), people_service)
            if isinstance(command, DocumentAdmission):
                return owner.admit(command)
            return owner.operation(
                command.request_uid,
                source="drive" if key == FINANCE_DRIVE else "inbox",
                installation=command.installation_uid,
            )

        modules = (
            ("base", "finance", "purchasing")
            if getattr(command.assertion.source_facts, "purchase_order", None)
            else ("base", "finance")
        )
        return BillImport(
            finance,
            base,
            scope,
            lambda: guards(*modules),
            lambda: mail_service(person, base, finance, local=local),
            expense_guards=lambda: guards("base", "finance"),
            people=people_service, review_origin=review_origin,
        ).run(command)
    except (
        BaseError,
        CatalogError,
        FinanceError,
        PurchasingError,
    ) as error:
        diagnostic = None
        if isinstance(error, FinanceError) and error.status == 409:
            diagnostic = error.details.get("proof_reason")
        raise UserPreferencesError(
            error.status, error.code, error.message, proof_reason=diagnostic
        ) from error
