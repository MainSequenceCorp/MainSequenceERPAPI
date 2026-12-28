"""A saved debit may suggest one full allocation. Only a person can confirm it."""

from datetime import date
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import and_, or_, select

from metatables.compiled_sql.v1 import GuardedStatement

from .banking import amount_key
from .banking_contracts import (
    DIGEST,
    CreateVendorPayment,
    ReviewedAllocation,
    SettleSavedVendorMovement,
    UseVendorPayment,
)
from .decisions import fingerprint, require, uid
from .merchant_resolution import approved_invoice_identity, movement_identity
from .metatables import Allocation, BankAccount, BankMovement, Payment
from .schemas import Input
from .service import now


class ManualSettlement(SettleSavedVendorMovement):
    # A peer's SettleBankCharge must never inherit this field.
    proposal_fingerprint: DIGEST | None = None


ReviewStatus = Literal["blocked", "draft", "proposed", "automatic", "confirmed"]


class PeerReview(Input):
    status: ReviewStatus
    reason: str
    invoice_uid: UUID | None
    invoice_version: int | None
    can_confirm: Literal[False] = False


class ManualProposal(Input):
    status: ReviewStatus
    reason: str
    can_confirm: bool = False
    proposal_fingerprint: DIGEST | None = None
    movement_uid: UUID
    movement_version: int
    booking_date: date
    booking_label: str
    party_uid: UUID | None
    party_display_name: str | None
    invoice_uid: UUID | None = None
    invoice_version: int | None = None
    invoice_reference: str | None = None
    document_date: date | None = None
    amount: str
    currency_code: str
    alias_uid: UUID | None
    alias_version: int | None
    payment_choice: CreateVendorPayment | UseVendorPayment | None = None
    allocations: list[ReviewedAllocation] = Field(default_factory=list, max_length=1)


class DecisionFields(BaseModel):
    # Retain all established evidence, eligibility and history projections.
    model_config = ConfigDict(extra="allow")
    movement_uid: UUID
    movement_version: int
    party_uid: UUID | None
    identity: dict | None
    eligible: bool
    reason: str
    decision_fingerprint: DIGEST


class SettlementDecision(DecisionFields):
    manual_proposal: ManualProposal


class PeerEligibility(DecisionFields):
    manual_proposal: PeerReview


def guarded_pages(bank, query, model, guards, label):
    """Keyset scan. At commit reject insertions and changes in every observed range."""
    after = None
    while True:
        page = query if after is None else query.where(model.uid > after)
        rows = bank.store.read(page.order_by(model.uid).limit(50))
        full = len(rows) == 50
        if guards is not None:
            check = page.with_only_columns(model.uid, maintain_column_froms=True)
            if full:
                check = check.where(model.uid <= uid(rows[-1]["uid"]))
            if rows:
                known = or_(
                    *(and_(model.uid == uid(r["uid"]), model.version == r["version"]) for r in rows)
                )
                check = check.where(~known)
            guards.append(GuardedStatement(check.with_for_update(), expect_rows=0, label=label))
        yield from rows
        if not full:
            return
        after = uid(rows[-1]["uid"])


def has_row(bank, query, guards, label):
    if guards is not None:
        guards.append(GuardedStatement(query.with_for_update(), expect_rows=0, label=label))
    return bool(bank.one(query))


def competing_debit(bank, account, movement, bill, canonical, guards):
    accounts = select(BankAccount.uid).where(
        BankAccount.environment_uid == bank.scope,
        BankAccount.company_uid == uid(account["company_uid"]),
        BankAccount.currency_uid == uid(account["currency_uid"]),
    )
    query = select(BankMovement.__table__).where(
        BankMovement.uid != uid(movement["uid"]),
        BankMovement.bank_account_uid.in_(accounts),
        BankMovement.payment_uid.is_(None),
        BankMovement.currency_code == movement["currency_code"],
        BankMovement.signed_amount == amount_key(movement["signed_amount"]),
        BankMovement.state.in_(["unmatched", "needs_review"]),
        BankMovement.booking_date >= date.fromisoformat(str(bill["document_date"])[:10]),
        BankMovement.booking_date <= now().date(),
        BankMovement.reverses_movement_uid.is_(None),
    )
    for other in guarded_pages(bank, query, BankMovement, guards, "competing_debit"):
        tx = bank.transaction(other)
        if tx.booking_status != "booked" or tx.correction:
            continue
        acct = bank.account(other["bank_account_uid"])
        ident = movement_identity(bank, acct, other, guards) or {}
        if ident.get("canonical_party_uid") in (None, canonical):
            return True
    return False


def payment_choice(bank, account, movement, parties, amount, guards):
    query = select(Payment.__table__).where(
        Payment.kind == "vendor",
        Payment.state != "void",
        Payment.operating_company_uid == uid(account["company_uid"]),
        Payment.currency_uid == uid(account["currency_uid"]),
        Payment.party_uid.in_(sorted(parties)),
        Payment.total == str(amount),
    )
    payments = list(guarded_pages(bank, query, Payment, guards, "competing_payment"))
    if not payments:
        return {"mode": "create"}
    if len(payments) != 1:
        return None
    payment = payments[0]
    key = uid(payment["uid"])
    # Only an unclaimed, untouched posting on this booking date may be reused.
    if (
        payment["state"] != "posted"
        or payment["currency_code"] != movement["currency_code"]
        or str(payment["document_date"])[:10] != str(movement["booking_date"])[:10]
        or payment["external_reference"]
        or Decimal(payment["allocated"])
        or has_row(
            bank,
            select(BankMovement.uid).where(BankMovement.payment_uid == key),
            guards,
            "payment_linked",
        )
        or has_row(
            bank,
            select(Allocation.uid).where(Allocation.payment_uid == key),
            guards,
            "payment_history",
        )
    ):
        return None
    return {
        "mode": "use_existing",
        "payment_uid": str(key),
        "expected_payment_version": payment["version"],
    }


def propose(bank, decision, movement, account, rows, parties, amount, guards):
    current = decision["identity"] or {}
    alias = current.get("merchant_alias") or {}
    canonical = current.get("canonical_party_uid")
    booking_date = str(movement["booking_date"])[:10]
    fields = dict(
        movement_uid=movement["uid"],
        movement_version=movement["version"],
        booking_date=booking_date,
        booking_label=alias.get("descriptor")
        or decision["observed_name"]
        or current.get("observed_party_display_name")
        or account["masked_label"],
        party_uid=canonical,
        party_display_name=current.get("canonical_party_display_name"),
        amount=str(abs(amount)),
        currency_code=movement["currency_code"],
        alias_uid=alias.get("alias_uid") if alias.get("decision") == "verified" else None,
        alias_version=alias.get("version") if alias.get("decision") == "verified" else None,
    )

    def result(reason, status="blocked", **extra):
        return ManualProposal(**fields, reason=reason, status=status, **extra).model_dump(
            mode="json"
        )

    reason = decision["reason"]
    if amount <= 0:
        return result("not_eligible_debit")
    if decision["payment_uid"]:
        if (
            decision["state"] == "reconciled"
            and decision["payment_state"] == "posted"
            and decision["payment_allocations"]
            and Decimal(decision["payment_remaining"]) == 0
        ):
            return result("payment_linked", "confirmed")
        return result("payment_linked")
    if decision["eligible"]:
        return result(reason, "automatic")
    if reason not in {
        "no_posted_match",
        "recurring_disabled",
        "corroboration_required",
        "candidate_limit",
        "competing_payment",
    }:
        return result(reason)
    if not canonical or current.get("decision") != "verified":
        return result("supplier_unverified")
    if decision["reference_status"] != "missing":
        return result("reference_conflict")
    if movement["state"] != "unmatched":
        return result("review_required")
    company_currency, code = bank.company_bank_currency(uid(account["company_uid"]))
    if company_currency != uid(account["currency_uid"]) or code != movement["currency_code"]:
        return result("currency_mismatch")
    matches = [
        r
        for r in rows
        if uid(r["party_uid"]) in parties
        and Decimal(r["total"]) - Decimal(r["allocated"]) == amount
    ]
    if len(matches) != 1:
        return result("ambiguous_bills" if matches else "no_posted_match")
    bill = matches[0]
    if str(bill["document_date"])[:10] > booking_date:
        return result("outside_window")
    if Decimal(bill["allocated"]) or has_row(
        bank,
        select(Allocation.uid).where(Allocation.invoice_uid == uid(bill["uid"])),
        guards,
        "invoice_history",
    ):
        return result("split_or_reversed")
    legal = approved_invoice_identity(bank, account, canonical, guards)
    if (
        bill["party_uid"] != canonical
        or legal["observed_party_uid"] != canonical
        or legal["canonical_party_uid"] not in (None, canonical)
        or legal["reason"] not in ("verified_supplier", "unverified_supplier")
        or legal["issuer_reason"] not in ("verified_supplier", "independent_evidence_missing")
    ):
        return result("supplier_conflict")
    fields.update(
        invoice_uid=bill["uid"],
        invoice_version=bill["version"],
        invoice_reference=bill["snapshot"].get("supplier_reference") or bill["name"],
        document_date=str(bill["document_date"])[:10],
    )
    if bill["state"] == "draft":
        return result("posting_required", "draft")
    if not bill["posted_at"]:
        return result("posting_required")
    sources = decision["source_evidence"]
    if sources["reason"] not in ("source_approval_required", "source_missing", "grant_required"):
        return result(sources["reason"])
    if decision["evidence_version"] or (
        sources.get("bank", {}).get("version") and (sources.get("invoice") or {}).get("version")
    ):
        return result("review_required")
    if competing_debit(bank, account, movement, bill, canonical, guards):
        return result("ambiguous_debits")
    choice = payment_choice(bank, account, movement, parties, amount, guards)
    if not choice:
        return result("competing_payment")
    allocation = dict(invoice_uid=bill["uid"], expected_version=bill["version"], amount=str(amount))
    digest = fingerprint(
        [
            "manual-proposal-v1",
            bank.scope,
            bank.actor,
            decision["decision_fingerprint"],
            legal,
            fields,
            choice,
            allocation,
        ]
    )
    return result(
        "payment_proof_missing",
        "proposed",
        can_confirm="finance.post" in bank.finance.capabilities,
        proposal_fingerprint=digest,
        payment_choice=choice,
        allocations=[allocation],
    )


def verify_confirmation(bank, movement_uid, command, guards):
    from .recurring import evaluate

    require(bank.binding is None and not bank.scheduled, "person_required")
    decision = evaluate(bank, movement_uid, guards=guards, manual=True)
    proposal = decision["manual_proposal"]
    require(
        proposal["status"] == "proposed"
        and proposal["can_confirm"]
        and proposal["proposal_fingerprint"] == command.proposal_fingerprint
        and proposal["movement_version"] == command.expected_movement_version
        and proposal["party_uid"] == str(command.party_uid)
        and proposal["alias_uid"] == (str(command.alias_uid) if command.alias_uid else None)
        and proposal["alias_version"] == command.expected_alias_version
        and proposal["payment_choice"] == command.payment_choice.model_dump(mode="json")
        and proposal["allocations"] == [a.model_dump(mode="json") for a in command.allocations],
        "stale_proposal",
    )
    return proposal
