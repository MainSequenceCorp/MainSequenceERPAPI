"""Dispatch an admitted connector command to business owners under the enrolled person's identity."""

from erp_mail_contracts.commands import PURCHASING_MAIL

from api.erp.base.identity import capabilities_for_person as directory_permissions
from src.erp.base.service import BaseError
from src.erp.base.service import Service as Directory
from src.erp.base.store import Store as DirectoryStore
from src.erp.catalog.service import CatalogError
from src.erp.finance.errors import FinanceError
from src.erp.purchasing.errors import PurchasingError
from src.erp.user_preferences.admission import guard_active
from src.erp.user_preferences.errors import UserPreferencesError


def dispatch(key, command, person, scope, policy_version, *, local):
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
        from src.erp.finance.dependencies import Dependencies
        from src.erp.finance.mail_import import BillImport
        from src.erp.finance.service import Service as Finance
        from src.erp.finance.store import Store as FinanceStore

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
        ).run(command)
    except (
        BaseError,
        CatalogError,
        FinanceError,
        PurchasingError,
    ) as error:
        raise UserPreferencesError(error.status, error.code, error.message) from error
