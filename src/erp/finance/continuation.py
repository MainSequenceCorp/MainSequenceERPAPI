"""Resume only imports whose original authority and current versions still agree."""

from decimal import Decimal
from uuid import UUID, uuid5

from pydantic import Field
from sqlalchemy import select

from .decisions import fingerprint, require, uid
from .errors import FinanceError
from .metatables import Invoice
from .schemas import Input
from .service import now


class PendingImports(Input):
    operating_company_uid: UUID
    expected_policy_version: int = Field(strict=True, ge=0)
    cursor: UUID | None = None
    limit: int = Field(default=20, ge=1, le=50, strict=True)


def admission(finance, scope, row, proof, rule, identity, reason):
    from .import_posting import enrollment

    data = rule.current
    allowed = reason in ("approved", "supplier_unverified", "incomplete_evidence")
    if allowed:
        active = enrollment(finance, scope)
        allowed = bool(
            active
            and data.get("enabled")
            and "finance.post" in finance.capabilities
            and proof.get("origin") in ("automatic", "system_recheck")
            and proof.get("event_uid") == str(row["uid"])
            and proof.get("actor_uid") == data.get("actor_uid") == str(finance.actor_uid)
            and all(proof.get(k) == data.get(k) == v for k, v in active.items())
            and data["supplier_uid"] == str(row["party_uid"])
            and data["currency_uid"] == str(row["currency_uid"])
            and data["period_start"]
            <= str(row["document_date"])[:10]
            <= now().date().isoformat()
            <= data["period_end"]
            and 0 < Decimal(row["total"]) <= Decimal(data["maximum"])
            and all(
                Decimal(line["tax_rate"]) in {Decimal(t) for t in data["tax_rates"]}
                for line in row["lines"]
            )
            and row["invoice_file"]["sha256"] == proof["original_sha256"]
            and identity
            and identity["decision"] != "conflict"
            and identity["reason"] != "revoked"
        )
    return {
        "automatic_at_receipt": allowed,
        "pending": allowed and reason != "approved",
        "policy_version": rule.version,
        "actor_uid": str(finance.actor_uid),
        "issuer_version": (identity or {}).get("issuer_version", 0),
        "mapping_version": (identity or {}).get("version", 0),
        "original_sha256": proof["original_sha256"],
        "reason": reason,
    }


def continuation(row, finance, rule, identity, proof_log, proof, journal):
    admitted = row["snapshot"].get("import_admission") or {}
    if row["state"] != "draft":
        return row["state"]
    if not admitted.get("pending"):
        return "explicit_recheck_required"
    if not rule.current.get("enabled") or rule.version != admitted.get("policy_version"):
        return "policy_changed"
    if (
        str(finance.actor_uid) != admitted.get("actor_uid")
        or "finance.post" not in finance.capabilities
    ):
        return "authority_required"
    if (
        row["version"] != 2
        or admitted["original_sha256"] != proof.get("original_sha256")
        or proof.get("origin") == "human_correction"
    ):
        return "draft_changed"
    if journal.version and journal.current.get("trigger") != "late_evidence":
        return "manual_review"
    if (identity["version"], identity.get("issuer_version", 0), proof_log.version) == (
        admitted["mapping_version"],
        admitted["issuer_version"],
        0,
    ):
        return "awaiting_evidence"
    if not proof.get("complete"):
        return "awaiting_source_proof"
    if identity["decision"] != "verified":
        return "awaiting_issuer"
    return "ready"


def resume(finance, scope, company, *, party=None, invoice=None, command=None):
    from .import_posting import Recheck, policy, posting_decision

    finance.require("finance.post")
    rule = policy(finance, scope, company)
    if command:
        require(rule.version == command.expected_policy_version, "stale_policy")
    response = {"items": [], "next_cursor": None, "policy_version": rule.version}
    if not rule.current.get("enabled") or rule.current["actor_uid"] != str(finance.actor_uid):
        return {
            **response,
            "reason": "authority_required" if rule.current.get("enabled") else "manual",
        }
    query = select(Invoice.uid).where(
        Invoice.kind == "vendor",
        Invoice.operating_company_uid == uid(company),
        Invoice.created_by_uid == uid(finance.actor_uid),
        Invoice.state == "draft",
        Invoice.version == 2,
        Invoice.snapshot["import_admission"]["pending"].as_boolean().is_(True),
        Invoice.snapshot["import_admission"]["policy_version"].as_integer() == rule.version,
    )
    if party:
        query = query.where(Invoice.party_uid == uid(party))
    if invoice:
        query = query.where(Invoice.uid == uid(invoice))
    if command and command.cursor:
        query = query.where(Invoice.uid > command.cursor)
    limit = command.limit if command else 25
    rows = finance.store.read(query.order_by(Invoice.uid).limit(limit + 1))
    if len(rows) > limit:
        response["next_cursor"] = rows[limit - 1]["uid"]
    for row in rows[:limit]:
        target = uid(row["uid"])
        decision = posting_decision(finance, scope, target)
        if decision["continuation_reason"] == "ready" and decision["eligible"]:
            identity = decision["supplier"]
            event = fingerprint(
                [
                    scope,
                    rule.version,
                    identity["version"],
                    identity["issuer_version"],
                    decision["proof_version"],
                ]
            )
            request = Recheck(
                request_uid=uuid5(target, "continuation/" + event),
                expected_version=decision["version"],
                expected_policy_version=rule.version,
                execute=True,
            )
            try:
                decision = posting_decision(finance, scope, target, request, automatic=True)
            except FinanceError as exc:
                if exc.status != 409:
                    raise
                decision = posting_decision(finance, scope, target)
        response["items"].append(
            {
                k: decision[k]
                for k in (
                    "invoice_uid",
                    "version",
                    "reason",
                    "state",
                    "posting_uid",
                    "continuation_reason",
                )
            }
        )
    return response


def notify(finance, scope, company, **target):
    # The source receipt is already committed. A failed handoff must be recoverable.
    if "finance.post" not in finance.capabilities:
        return {"reason": "authority_required"}
    try:
        return resume(finance, scope, company, **target)
    except Exception:
        import logging

        logging.getLogger(__name__).warning("Posting continuation deferred to authorized catch-up")
        return {"reason": "continuation_deferred"}
