"""Cross-writer guards for an adjudicated delivery, including a different source."""

from sqlalchemy import or_, select

from metatables.compiled_sql.v1 import GuardedStatement
from src.erp.base.metatables import OperatingCompany

from .collection_methods import scope_for_store
from .decisions import policy_key, uid
from .metatables import FinanceDecision as Event


def delivery_guards(
    finance, company, *, scope=None, supplier=None, reference=None, digest=None, target=None
):
    if not company or not finance.store.local_only:
        return []
    scope = scope or scope_for_store(finance.store)
    doc = Event.decision
    collisions = []
    if digest:
        collisions.append(doc["original_sha256"].as_string() == digest)
    if reference and supplier:
        aliases = finance.dependencies.party_uids(supplier)
        keys = [str(policy_key(scope, company, party, reference.casefold())) for party in aliases]
        if keys:
            collisions.append(doc["reference_claim"].as_string().in_(keys))
    if not collisions:
        return []
    # Every writer locks the same company before checking for competing v2 deliveries.
    query = select(Event.uid).where(
        Event.environment_uid == uid(scope),
        Event.kind == "document_delivery_v2",
        doc["operating_company_uid"].as_string() == str(company),
        doc["target_uid"].as_string().is_not(None),
        or_(*collisions),
    )
    if target:
        query = query.where(doc["target_uid"].as_string() != str(target))
    return [
        GuardedStatement(
            select(OperatingCompany.uid)
            .where(OperatingCompany.uid == uid(company))
            .with_for_update(),
            expect_rows=1,
            label="document_company_lock",
        ),
        GuardedStatement(
            query.limit(1).with_for_update(), expect_rows=0, label="document_already_admitted"
        ),
    ]
