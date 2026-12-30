"""Finance's read-only duplicate veto for scoped ERP originals."""

from sqlalchemy import select

from .deliveries import KIND as LEGACY
from .document_matching import KIND
from .metatables import FinanceDecision as Event


def confirmed_original(store, scope, company, digest):
    data = Event.decision
    query = (
        select(Event.uid)
        .where(
            Event.environment_uid == scope,
            Event.kind.in_([KIND, LEGACY]),
            data["operating_company_uid"].as_string() == str(company),
            data["original_sha256"].as_string() == digest,
            data["original_confirmed"].as_boolean().is_(True),
        )
        .limit(1)
    )
    return bool(store.read(query))
