"""Reference-first eligibility and separately approved recurring exceptions."""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import Field, model_validator
from sqlalchemy import select

from metatables.compiled_sql.v1 import GuardedStatement
from src.erp.base.supplier_resolutions import record_key, resolution

from .banking import one_guard
from .banking_contracts import BankChargeCandidates, BankChargeScope, SettleBankCharge
from .decisions import Journal, fingerprint, policy_key, require, uid
from .errors import FinanceError
from .import_posting import Approval
from .merchant_resolution import movement_identity
from .metatables import AuditEvent, BankAccount, BankMovement, BankMovementSource, Invoice, Payment
from .schemas import Input, Version
from .service import exact, now
from .source_evidence import Scheme, compare_sources
from .supplier_links import merchant_flags
from .transfer_protection import require_ordinary

Proof = Literal["mandate", "billing_account"]


class RecurringRule(Approval):
    bank_account_uid: UUID
    observed_party_uid: UUID
    canonical_party_uid: UUID | None = None
    accept_source_evidence: bool = Field(default=False, strict=True)
    scheme: Scheme | None = None
    max_days: int | None = Field(default=None, ge=1, le=90, strict=True)
    proof_kind: Proof | None = None
    evidence_reference: str | None = Field(default=None, min_length=1, max_length=255)

    @model_validator(mode="after")
    def valid(self):
        if self.accept_source_evidence and (not self.enabled or not self.scheme):
            raise ValueError("Confirm the scheme and enable the recurring rule")
        if self.enabled and not all(
            (self.canonical_party_uid, self.max_days, self.proof_kind, self.evidence_reference)
        ):
            raise ValueError("Confirm supplier, bounded date window and approved proof")
        return self


class EvidenceApproval(Input):
    request_uid: UUID
    expected_version: int = Field(strict=True, ge=0)
    expected_movement_version: Version
    expected_policy_version: int = Field(strict=True, ge=0)
    invoice_uid: UUID | None = None
    expected_invoice_version: Version | None = None
    proof_kind: Proof | None = None
    bank_reference: str | None = Field(default=None, min_length=1, max_length=255)
    bill_reference: str | None = Field(default=None, min_length=1, max_length=255)
    evidence_reference: str = Field(min_length=1, max_length=255)
    excluded: bool = Field(default=False, strict=True)

    @model_validator(mode="after")
    def valid(self):
        if not self.excluded and (
            not self.invoice_uid
            or not self.expected_invoice_version
            or not self.proof_kind
            or not self.bank_reference
            or self.bank_reference != self.bill_reference
        ):
            raise ValueError("Independent proof on both records must match")
        return self


EvidenceField = Literal[
    "amount",
    "currency",
    "supplier",
    "document_date",
    "booking_date",
    "structured_reference",
    "end_to_end_reference",
    "remittance_text",
]


class BankAdvisory(Input):
    invoice_uid: UUID
    expected_invoice_version: Version
    decision_fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    evidence_fields: list[EvidenceField] = Field(min_length=1, max_length=8)

    @model_validator(mode="after")
    def distinct(self):
        if len(set(self.evidence_fields)) != len(self.evidence_fields):
            raise ValueError("Cite each available field at most once")
        return self


class EligibilityQuery(BankChargeCandidates):
    advisory: BankAdvisory | None = None


def reviewed_eligibility(bank, movement_uid, command):
    # The proposal can never select an invoice, alter scoring or add evidence.
    decision = evaluate(bank, movement_uid, command, manual=True)
    proposal = command.advisory
    if not proposal:
        return decision
    candidate = next(
        (
            bill
            for bill in decision["candidate_bills"]
            if bill["invoice_uid"] == str(proposal.invoice_uid)
        ),
        None,
    )
    require(
        decision["mode"] == "recurring"
        and decision["reason"] == "corroboration_required"
        and decision["identity"]["decision"] == "verified"
        and decision["decision_fingerprint"] == proposal.decision_fingerprint
        and candidate is not None
        and candidate["version"] == proposal.expected_invoice_version
        and candidate["reason"] == "amount_only"
        and candidate["party_uid"] == decision["party_uid"]
        and set(proposal.evidence_fields) <= set(candidate["available_evidence_fields"]),
        "stale_advisory",
    )
    return {
        **decision,
        "advisory": {
            **proposal.model_dump(mode="json"),
            "validated": True,
            "grants_authority": False,
        },
    }


class AutomaticSettlement(SettleBankCharge):
    decision_fingerprint: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    expected_policy_version: int | None = Field(default=None, strict=True, ge=0)

    @model_validator(mode="after")
    def decision_pair(self):
        if (self.decision_fingerprint is None) != (self.expected_policy_version is None):
            raise ValueError("Include both the policy version and decision fingerprint")
        if self.decision_fingerprint is not None and not self.automatic:
            raise ValueError("Decision fingerprints apply only to automatic settlement")
        return self


class LateEvidence(Input):
    scope: BankChargeScope
    after: datetime | None = None
    cursor: UUID | None = None
    limit: int = Field(default=25, ge=1, le=100, strict=True)


def check_account(bank, account):
    return one_guard(
        select(BankAccount.uid)
        .where(
            BankAccount.uid == uid(account["uid"]),
            BankAccount.environment_uid == bank.scope,
            BankAccount.intake_version == account["intake_version"],
        )
        .with_for_update(),
        "approved_account",
    )


def identity(bank, account, party, guards=None):
    if not party:
        return None
    current = resolution(
        bank.finance.dependencies.base,
        bank.scope,
        record_key(account["company_uid"], "banking", party, account["uid"]),
        history=False,
        guards=guards,
    )
    flags = merchant_flags(bank, account["uid"], party)
    if (
        current["canonical_party_uid"]
        and current["canonical_party_uid"] != str(party)
        and not flags["unassigned_merchant"]
    ):
        flags = merchant_flags(bank, account["uid"], current["canonical_party_uid"])
    return {**current, **flags}


def rule(bank, account, party):
    return Journal(
        bank.finance, bank.scope, "recurring_policy", policy_key(bank.scope, account["uid"], party)
    )


def recurring_policy(bank, account_uid, party, command=None):
    bank.finance.require("finance.read")
    account = bank.account(account_uid)
    journal = rule(bank, account, party)
    guards = [check_account(bank, account)]
    current = identity(bank, account, party, guards)
    if command:
        bank.finance.require("finance.configure")
        bank.finance.require("finance.post")
        if (
            journal.replay(command.request_uid, fingerprint(command.model_dump(mode="json")))
            is None
        ):
            if command.enabled:
                require(not current["unassigned_merchant"], "unassigned_merchant")
                require(
                    current["canonical_party_uid"] == str(command.canonical_party_uid),
                    "supplier_unverified",
                )
            data = command.model_dump(mode="json", exclude={"expected_version", "request_uid"})
            if command.accept_source_evidence:
                from .import_posting import enrollment

                binding = enrollment(bank.finance, bank.scope)
                require(binding, "source_inactive")
                data.update({"mail_" + k: v for k, v in binding.items()})
            data.update(
                identity_version=current["version"], operating_company_uid=account["company_uid"]
            )
            journal.save(command, data, guards)
            journal = rule(bank, account, party)
    return {
        **journal.current,
        "accept_source_evidence": bool(journal.current.get("accept_source_evidence")),
        "scheme": journal.current.get("scheme"),
        "canonical_party_uid": journal.current.get("canonical_party_uid"),
        "identity_version": journal.current.get("identity_version"),
        "bank_account_uid": account["uid"],
        "observed_party_uid": str(party),
        "bank_account_display_name": account["masked_label"],
        "identity": current,
        "operating_company_uid": account["company_uid"],
        "version": journal.version,
        "enabled": bool(journal.current.get("enabled")),
        "unassigned_merchant": current["unassigned_merchant"],
        "can_configure": not current["unassigned_merchant"]
        and {"finance.configure", "finance.post"} <= bank.finance.capabilities,
        "history": journal.history(),
    }


def approve(bank, movement_uid, command):
    bank.finance.require("finance.configure")
    bank.finance.require("finance.post")
    movement = bank.movement(movement_uid)
    account = bank.account(movement["bank_account_uid"])
    journal = Journal(bank.finance, bank.scope, "settlement_evidence", movement_uid)
    if (
        journal.replay(command.request_uid, fingerprint(command.model_dump(mode="json")))
        is not None
    ):
        return evaluate(bank, movement_uid)
    bank.validate_movement(movement, account, command.expected_movement_version)
    require(
        not movement["payment_uid"] and movement["state"] in ("unmatched", "needs_review"),
        "already_settled",
    )
    guards = [
        check_account(bank, account),
        one_guard(
            select(BankMovement.uid)
            .where(BankMovement.uid == movement_uid, BankMovement.version == movement["version"])
            .with_for_update(),
            "movement_evidence",
        ),
    ]
    policy = rule(bank, account, movement["party_uid"])
    require(policy.version == command.expected_policy_version, "stale_policy")
    guards.append(policy.guard())
    data = command.model_dump(
        mode="json", exclude={"expected_version", "request_uid", "bank_reference", "bill_reference"}
    )
    if not command.excluded:
        current = identity(bank, account, movement["party_uid"], guards)
        require(
            current
            and policy.current.get("enabled")
            and current["version"] == policy.current.get("identity_version")
            and current["canonical_party_uid"] == policy.current["canonical_party_uid"]
            and command.proof_kind == policy.current["proof_kind"],
            "approval_required",
        )
        invoice = bank.finance.get("invoices", command.invoice_uid)
        require(
            invoice["state"] == "posted"
            and invoice["kind"] == "vendor"
            and invoice["version"] == command.expected_invoice_version
            and invoice["party_uid"] == current["canonical_party_uid"]
            and invoice["operating_company_uid"] == account["company_uid"]
            and invoice["currency_uid"] == account["currency_uid"]
            and Decimal(invoice["remaining"]) == -Decimal(movement["signed_amount"]),
            "invoice_conflict",
        )
        guards.append(
            one_guard(
                select(Invoice.uid)
                .where(
                    Invoice.uid == command.invoice_uid,
                    Invoice.version == command.expected_invoice_version,
                )
                .with_for_update(),
                "invoice_evidence",
            )
        )
        data.update(
            proof_digest=fingerprint([bank.scope, command.proof_kind, command.bank_reference]),
            identity_version=current["version"],
            movement_digest=movement["evidence_sha256"],
        )
    journal.save(command, data, guards)
    return evaluate(bank, movement_uid)


def deny_if_found(query, label):
    return GuardedStatement(query.with_for_update(), expect_rows=0, label=label)


def reference_text(value):
    return "".join(char for char in (value or "").casefold() if char.isalnum())


@exact
def evaluate(bank, movement_uid, command=None, *, guards=None, manual=False):
    bank.finance.require("finance.read")
    if command:
        _, account, movement = bank.vendor_movement(movement_uid, command)
        require(command.expected_movement_version == movement["version"], "stale_review")
    else:
        movement = bank.movement(movement_uid)
        account = bank.account(movement["bank_account_uid"])
        require_ordinary(movement)
    transaction = bank.transaction(movement)
    party = movement["party_uid"]
    current = movement_identity(bank, account, movement, guards)
    canonical = current["canonical_party_uid"] if current else None
    rule_log = rule(bank, account, (current or {}).get("observed_party_uid") or party)
    policy = rule_log.current
    evidence_log = Journal(bank.finance, bank.scope, "settlement_evidence", movement_uid)
    proof = evidence_log.current
    signed = Decimal(movement["signed_amount"])
    currency = bank.finance.dependencies.get("currencies", account["currency_uid"])
    total = bank.finance.quantize(str(-signed), currency, strict=True)
    refs = {
        v.strip().casefold()
        for v in (transaction.structured_reference, transaction.end_to_end_reference)
        if v and v.strip()
    }
    remittance = reference_text(transaction.remittance_text)
    mode = "reference" if refs else "recurring"
    party_uids = (
        bank.finance.dependencies.party_uids(canonical or party) if canonical or party else set()
    )
    query = select(Invoice.__table__).where(
        Invoice.kind == "vendor",
        Invoice.operating_company_uid == uid(account["company_uid"]),
        Invoice.currency_uid == uid(account["currency_uid"]),
        Invoice.state.in_(["draft", "posted"]),
        Invoice.currency_code == transaction.currency_code,
        Invoice.allocated != Invoice.total,
    )
    if manual:
        from .manual_proposals import PeerReview, guarded_pages, propose

        rows = list(guarded_pages(bank, query, Invoice, guards, "bill_candidates"))
        rows.sort(key=lambda r: str(r["document_date"]), reverse=True)
    else:
        rows = bank.store.read(
            query.order_by(Invoice.document_date.desc(), Invoice.uid).limit(101), max_rows=101
        )
    available_fields = ["amount", "currency", "document_date", "booking_date"]
    if party or (transaction.counterparty_name or "").strip():
        available_fields.append("supplier")
    for field in ("structured_reference", "end_to_end_reference", "remittance_text"):
        if (getattr(transaction, field) or "").strip():
            available_fields.append(field)
    candidates = []
    exact_refs = []
    equal = []
    competing = False
    for row in rows:
        number = row["snapshot"].get("supplier_reference") or row["name"]
        balance = Decimal(row["total"]) - Decimal(row["allocated"])
        match = number.strip().casefold() in refs
        same_party = uid(row["party_uid"]) in party_uids
        normalized = reference_text(number)
        if not match and normalized and normalized in remittance:
            competing = True
        if not same_party and not match and balance != total:
            continue
        if match and row["state"] == "posted":
            exact_refs.append(row)
        if same_party and row["state"] == "posted" and balance == total:
            equal.append(row)
        candidates.append(
            {
                "invoice_uid": row["uid"],
                "supplier_reference": number,
                "available_evidence_fields": available_fields,
                "reference": row["name"],
                "version": row["version"],
                "party_uid": row["party_uid"],
                "party_name": row["party_name"],
                "document_date": row["document_date"],
                "currency_code": row["currency_code"],
                "remaining": str(balance),
                "state": row["state"],
                "reason": "supplier_mismatch"
                if not same_party
                else "unposted"
                if row["state"] != "posted"
                else "amount_mismatch"
                if balance != total
                else "reference_match"
                if match
                else "amount_only",
            }
        )
    reversals = select(BankMovement.uid).where(BankMovement.reverses_movement_uid == movement_uid)
    payments = select(Payment.uid).where(
        Payment.kind == "vendor",
        Payment.state != "void",
        Payment.operating_company_uid == uid(account["company_uid"]),
        Payment.currency_uid == uid(account["currency_uid"]),
        Payment.party_uid.in_(sorted(party_uids)),
        Payment.total == str(total),
    )
    match_rows = exact_refs if refs else equal
    selected = match_rows[0] if len(match_rows) == 1 else None
    sources = compare_sources(
        bank, account, movement, selected, policy, command, guards if not refs else None
    )
    if movement["payment_uid"]:
        reason = "payment_linked"
    elif movement["state"] == "expense_settled":
        reason = "expense_settled"
    elif not manual and movement["evidence"].get("origin") == "user_upload":
        reason = "provider_proof_required"
    elif proof.get("excluded"):
        reason = "manual_exclusion"
    elif transaction.correction or movement["reverses_movement_uid"] or bank.one(reversals):
        reason = "reversal"
    elif (
        transaction.booking_status != "booked"
        or signed >= 0
        or transaction.booking_date > now().date()
        or movement["state"] not in ("unmatched", "needs_review")
    ):
        reason = "not_eligible_debit"
    elif (
        currency["code"] != transaction.currency_code
        or movement["currency_code"] != transaction.currency_code
        or Decimal(transaction.signed_amount) != signed
        or str(transaction.booking_date) != str(movement["booking_date"])[:10]
    ):
        reason = "evidence_conflict"
    elif not party and not canonical:
        reason = "unassigned"
    elif current["unassigned_merchant"]:
        reason = "unassigned_merchant"
    elif current["decision"] == "conflict":
        reason = "supplier_conflict"
    elif len(rows) > 100:
        reason = "candidate_limit"
    elif len(refs) > 1 or competing:
        reason = "reference_conflict"
    elif refs and not exact_refs:
        reason = "reference_mismatch"
    elif len(match_rows) > 1:
        reason = "ambiguous_bills"
    elif not selected:
        reason = "supplier_unverified" if not canonical else "no_posted_match"
    elif selected not in equal:
        reason = "supplier_or_balance_conflict"
    elif bank.one(payments):
        reason = "competing_payment"
    elif refs:
        reason = "reference_match"
    elif not canonical:
        reason = "supplier_unverified"
    elif not policy.get("enabled"):
        reason = "recurring_disabled"
    elif (
        policy["canonical_party_uid"] != canonical
        or current["version"] != policy["identity_version"]
    ):
        reason = "stale_mapping"
    elif (
        not 0
        <= (transaction.booking_date - date.fromisoformat(str(selected["document_date"])[:10])).days
        <= policy["max_days"]
    ):
        reason = "outside_window"
    elif Decimal(selected["allocated"]) != 0:
        reason = "split_charge"
    elif sources["reason"] in (
        "source_conflict",
        "source_revoked",
        "source_expired",
        "source_not_yet_valid",
    ):
        reason = sources["reason"]
    elif not proof.get("proof_digest"):
        reason = "recurring_match" if sources["verified"] else "corroboration_required"
    elif (
        proof.get("expected_policy_version") != rule_log.version
        or proof.get("invoice_uid") != selected["uid"]
        or proof["expected_invoice_version"] != selected["version"]
        or proof["expected_movement_version"] != movement["version"]
        or proof["movement_digest"] != movement["evidence_sha256"]
        or proof["proof_kind"] != policy["proof_kind"]
        or proof["identity_version"] != current["version"]
    ):
        reason = "stale_evidence"
    else:
        reason = "recurring_match"
    eligible = reason in ("recurring_match", "reference_match")
    if (
        eligible or reason == "corroboration_required"
    ) and "finance.post" not in bank.finance.capabilities:
        reason, eligible = "authority_required", False
    if (
        (eligible or reason == "corroboration_required")
        and mode == "recurring"
        and (command or eligible)
        and (
            not command
            or not bank.binding
            or not bank.one(bank.enrollment(command.scope, "automatic"))
        )
    ):
        reason, eligible = "enrollment_required", False
    if manual and guards is not None:
        guards.extend(
            [rule_log.guard(), evidence_log.guard(), deny_if_found(reversals, "charge_reversed")]
        )
    if eligible and guards is not None:
        guards.extend(
            [
                rule_log.guard(),
                evidence_log.guard(),
                deny_if_found(reversals, "charge_reversed"),
                deny_if_found(payments, "existing_payment"),
            ]
        )
        query = select(Invoice.uid).where(
            Invoice.operating_company_uid == uid(account["company_uid"]),
            Invoice.kind == "vendor",
            Invoice.state == "posted",
            Invoice.currency_uid == uid(account["currency_uid"]),
            Invoice.uid != uid(selected["uid"]),
            Invoice.total != Invoice.allocated,
        )
        if refs:
            from sqlalchemy import func

            query = query.where(
                func.lower(
                    func.trim(
                        func.coalesce(
                            Invoice.snapshot["supplier_reference"].as_string(), Invoice.name
                        )
                    )
                ).in_(sorted(refs))
            )
        else:
            query = query.where(
                Invoice.party_uid.in_(sorted(party_uids)), Invoice.total == str(total)
            )
        guards.append(deny_if_found(query, "competing_bill"))
    fingerprint_value = fingerprint(
        [
            bank.scope,
            movement_uid,
            movement["version"],
            movement["evidence_sha256"],
            account["intake_version"],
            {key: value for key, value in current.items() if key != "can_configure"}
            if current
            else None,
            rule_log.version,
            evidence_log.version,
            sources,
            candidates,
            reason,
        ]
    )
    history = [
        {
            key: value
            for key, value in event.items()
            if key not in {"proof_digest", "movement_digest"}
        }
        for event in evidence_log.history()
    ]
    events = bank.store.read(
        select(AuditEvent.action, AuditEvent.occurred_at, AuditEvent.version)
        .where(AuditEvent.resource == "bank-movements", AuditEvent.record_uid == movement_uid)
        .order_by(AuditEvent.occurred_at.desc())
        .limit(100)
    )
    payment = (
        bank.finance.get("payments", movement["payment_uid"]) if movement["payment_uid"] else None
    )
    decision = dict(
        movement_uid=str(movement_uid),
        movement_version=movement["version"],
        state=movement["state"],
        payment_uid=movement["payment_uid"],
        payment_display_name=payment["name"] if payment else None,
        payment_state=payment["state"] if payment else None,
        payment_remaining=payment["remaining"] if payment else None,
        payment_allocations=payment["allocations"] if payment else [],
        bank_account_uid=account["uid"],
        operating_company_uid=account["company_uid"],
        observed_name=transaction.counterparty_name,
        party_uid=canonical or party,
        identity=current,
        reason=reason,
        eligible=eligible,
        mode=mode,
        decision_fingerprint=fingerprint_value,
        reference_status="conflict"
        if len(refs) > 1 or competing
        else "present"
        if refs
        else "missing",
        policy_version=rule_log.version,
        source_evidence=sources,
        assignment_version=(current or {}).get("assignment_version", 0),
        can_assign_supplier=bool(
            (not party or (current or {}).get("unassigned_merchant"))
            and "finance.configure" in bank.finance.capabilities
            and "base.configure" in bank.finance.dependencies.base.capabilities
        ),
        evidence_reference=proof.get("evidence_reference"),
        evidence_version=evidence_log.version,
        excluded=bool(proof.get("excluded")),
        candidate_bills=candidates,
        history=history,
        movement_history=events,
        invoice_uid=selected["uid"] if eligible else None,
        bank_account_display_name=account["masked_label"],
        unassigned_merchant=bool(current and current["unassigned_merchant"]),
        can_configure=bool(
            current
            and not current["unassigned_merchant"]
            and {"finance.post", "finance.configure"} <= bank.finance.capabilities
        ),
    )

    if manual:
        review = propose(bank, decision, movement, account, rows, party_uids, total, guards)
        if command is not None:
            # Even a grant owner with posting rights cannot commit a proposal as a peer.
            review = PeerReview(
                status=review["status"],
                reason=review["reason"],
                invoice_uid=review["invoice_uid"],
                invoice_version=review["invoice_version"],
            ).model_dump(mode="json")
        decision["manual_proposal"] = review
    return decision


def changes(bank, command):
    """Revisit unresolved scoped debits, including records predating the last scan."""
    bank.finance.require("finance.read")
    _, account = bank.mapping_for_scope(command.scope)
    query = select(BankMovement.uid, BankMovement.version).where(
        BankMovement.bank_account_uid == uid(account["uid"]),
        BankMovement.payment_uid.is_(None),
        BankMovement.state.in_(["unmatched", "needs_review"]),
        BankMovement.signed_amount.like("-%"),
        select(BankMovementSource.uid)
        .where(
            BankMovementSource.movement_uid == BankMovement.uid,
            BankMovementSource.environment_uid == bank.scope,
            BankMovementSource.installation_uid == command.scope.installation_uid,
            BankMovementSource.source_account_uid == command.scope.source_account_uid,
        )
        .exists(),
    )
    if command.cursor:
        query = query.where(BankMovement.uid > command.cursor)
    rows = bank.store.read(
        query.order_by(BankMovement.uid).limit(command.limit + 1), max_rows=command.limit + 1
    )
    items = []
    for row in rows[: command.limit]:
        result = evaluate(
            bank,
            uid(row["uid"]),
            BankChargeCandidates(scope=command.scope, expected_movement_version=row["version"]),
        )
        items.append(
            {
                key: result[key]
                for key in (
                    "movement_uid",
                    "movement_version",
                    "party_uid",
                    "reason",
                    "eligible",
                    "decision_fingerprint",
                    "policy_version",
                    "invoice_uid",
                    "reference_status",
                    "unassigned_merchant",
                )
            }
        )
    return {
        "items": items,
        "next_cursor": rows[command.limit - 1]["uid"] if len(rows) > command.limit else None,
        "checked_at": now().isoformat(),
    }


def verified_guards(bank, movement_uid, command):
    guards = []
    decision = evaluate(bank, movement_uid, command, guards=guards)
    if not decision["eligible"]:
        raise FinanceError(
            403,
            "review_required",
            "No automatic settlement authority",
            details={"reason": decision["reason"]},
        )
    require(
        command.payment_choice.mode == "create"
        and len(command.allocations) == 1
        and decision["invoice_uid"] == str(command.allocations[0].invoice_uid)
        and decision["party_uid"] == str(command.party_uid),
        "stale_review",
    )
    if (
        decision["mode"] == "recurring"
        or getattr(command, "decision_fingerprint", None) is not None
    ):
        require(
            getattr(command, "decision_fingerprint", None) == decision["decision_fingerprint"]
            and getattr(command, "expected_policy_version", None) == decision["policy_version"],
            "stale_review",
        )
    if decision["mode"] == "recurring":
        if not bank.binding or not bank.one(bank.enrollment(command.scope, "automatic")):
            raise FinanceError(
                403,
                "enrollment_required",
                "Recurring settlement requires active automatic enrollment",
            )
        guards.append(
            one_guard(
                bank.enrollment(command.scope, "automatic").with_for_update(),
                "bank_recurring_grant",
            )
        )
    # The account and admission locks serialize incoming mutations. Combine
    # absence predicates so even a two-source match fits the 32-step limit.
    from sqlalchemy import or_

    absent = [
        guard.statement.correlate(None).exists() for guard in guards if guard.expect_rows == 0
    ]
    if absent:
        guards = [guard for guard in guards if guard.expect_rows != 0]
        guards.append(
            deny_if_found(
                select(BankMovement.uid).where(BankMovement.uid == movement_uid, or_(*absent)),
                "changed_settlement_inputs",
            )
        )
    return decision, guards
