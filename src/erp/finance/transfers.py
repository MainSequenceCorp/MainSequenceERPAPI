"""Direct, reversible card repayments. No money or underlying booking is created."""

import re
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import select

from metatables.compiled_sql.v1 import GuardedStatement
from src.erp.base.metatables import Currency, OperatingCompany
from src.erp.user_preferences.admission import guard_active

from .banking import amount_key, one_guard, uid
from .decisions import Journal, fingerprint, policy_key, require
from .employee_expense_import import active_reference
from .errors import FinanceError
from .metatables import (
    BankAccount,
    BankMovement,
    BankMovementSource,
    BankSourceAccountMap,
    FinanceDecision,
)
from .service import exact, now
from .transfer_contracts import Transfer, TransferLeg, TransferView
from .transfer_protection import LINKED

KIND = "card_repayment"
LEG = "card_repayment_leg"
WINDOW = timedelta(days=7)
FEE = re.compile(r"\b(?:fees?|commission|gebühren?|entgelt|service charge|interest|zinsen)\b", re.I)


def source_label(movement, number):
    evidence = movement["evidence"]
    ordinal = evidence.get("statement_row")
    if record := evidence.get("csv_record"):
        source = f"CSV record {record}"
    elif evidence.get("source_format") == "json" and ordinal:
        source = f"JSON row {ordinal}"
    elif page := evidence.get("statement_page"):
        source = f"Page {page}, row {ordinal}"
    else:
        source = "Bank feed"
    return f"{source} · Booking {number}"


def describe(movement, account, kind, number):
    label = {"bank": "Bank", "credit_card": "Card"}.get(kind, "Account")
    digits = "".join(re.findall(r"\d", account["masked_label"] or ""))[-4:]
    entry = movement["evidence"].get("entry_kind")
    if entry is None and kind == "bank" and Decimal(movement["signed_amount"]) < 0:
        entry = "debit"
    return TransferLeg(
        movement_uid=movement["uid"],
        version=movement["version"],
        bank_account_uid=account["uid"],
        display_name=f"{label} •{digits}" if digits else label,
        account_kind=kind,
        entry_kind=entry,
        booking_date=movement["booking_date"],
        signed_amount=movement["signed_amount"],
        currency_code=movement["currency_code"],
        state=movement["state"],
        source_label=source_label(movement, number),
    )


def reversals(movement_uid):
    return select(BankMovement.uid).where(BankMovement.reverses_movement_uid == movement_uid)


def eligible(bank, leg, movement):
    evidence = movement["evidence"]
    amount = Decimal(leg.signed_amount)
    direction = (leg.account_kind, leg.entry_kind, amount < 0)
    if (
        direction not in {("bank", "debit", True), ("credit_card", "repayment", False)}
        or not amount
        or leg.state not in {"unmatched", "needs_review"}
        or movement["party_uid"]
        or movement["payment_uid"]
        or movement["reverses_movement_uid"]
        or leg.booking_date > now().date()
        or evidence.get("booking_status") != "booked"
        or evidence.get("correction")
        or evidence.get("fee")
        or evidence.get("fee_amount")
        or evidence.get("currency_code") != leg.currency_code
        or evidence.get("booking_date") != leg.booking_date.isoformat()
        or Decimal(evidence["signed_amount"]) != amount
        or any(
            FEE.search(evidence.get(key) or "")
            for key in ("remittance_text", "structured_reference")
        )
    ):
        return False
    return not bank.one(reversals(leg.movement_uid)) and not Journal(
        bank.finance, bank.scope, "movement_supplier", leg.movement_uid
    ).current.get("canonical_party_uid")


def invalid_pair():
    return FinanceError(422, "invalid_transfer", "Choose matching bank and card bookings.")


class CardRepayments:
    def __init__(self, bank):
        self.bank = bank
        self.finance = bank.finance
        self.scope = bank.scope
        self.accounts = {}
        self.bookings = {}
        self.sources = {}

    def account(self, key):
        key = uid(key)
        if key not in self.accounts:
            account = self.bank.account(key)
            approval = Journal(self.finance, self.scope, "statement_account", key)
            self.accounts[key] = account, approval
        return self.accounts[key]

    def booking_number(self, movement):
        # A visible daily sequence distinguishes equal bookings without exposing
        # any portion of a UUID or a bank's private transaction identifier.
        key = uid(movement["bank_account_uid"]), movement["booking_date"]
        index = self.bookings.setdefault(key, {})
        while movement["uid"] not in index:
            rows = self.bank.store.read(
                select(BankMovement.uid)
                .where(
                    BankMovement.bank_account_uid == key[0],
                    BankMovement.booking_date == key[1],
                )
                .order_by(BankMovement.created_at, BankMovement.uid)
                .offset(len(index))
                .limit(100),
                max_rows=100,
            )
            require(rows, "stale_transfer")
            for row in rows:
                index[row["uid"]] = len(index) + 1
        return index[movement["uid"]]

    def leg(self, movement):
        account, approval = self.account(movement["bank_account_uid"])
        kind = approval.current.get("account_kind")
        if not kind:
            # A previously approved provider account need not have an upload
            # mapping. Require this movement's actual authorized observation.
            source, mapping = BankMovementSource, BankSourceAccountMap
            proof = (
                select(mapping.uid)
                .where(
                    mapping.environment_uid == self.scope,
                    mapping.bank_account_uid == uid(account["uid"]),
                    select(source.uid)
                    .where(
                        source.environment_uid == self.scope,
                        source.movement_uid == uid(movement["uid"]),
                        source.installation_uid == mapping.installation_uid,
                        source.source_account_uid == mapping.source_account_uid,
                        source.identity_kind == "provider_transaction",
                        source.adapter_key != "user_upload",
                    )
                    .exists(),
                )
                .order_by(mapping.uid)
                .limit(1)
            )
            if self.bank.one(proof):
                kind = "bank"
                self.sources[uid(movement["uid"])] = one_guard(
                    proof.with_for_update(), "repayment_bank_source"
                )
        return describe(movement, account, kind, self.booking_number(movement))

    def terms(self, account):
        company = self.finance.dependencies.get("operating-companies", account["company_uid"])
        currency = self.finance.dependencies.get("currencies", company["currency_uid"])
        self.bank.require_account_currency(account, uid(currency["uid"]))
        return company, currency

    def suggestions(self, leg, account, page_index):
        # Apply the page boundary after eligibility, so an excluded fee or
        # refund cannot hide other candidates. Never select one automatically.
        query = (
            select(BankMovement.__table__)
            .join(BankAccount)
            .where(
                BankAccount.environment_uid == self.scope,
                BankAccount.company_uid == uid(account["company_uid"]),
                BankAccount.currency_uid == uid(account["currency_uid"]),
                BankAccount.uid != leg.bank_account_uid,
                BankMovement.currency_code == leg.currency_code,
                BankMovement.signed_amount == amount_key(-Decimal(leg.signed_amount)),
                BankMovement.booking_date.between(
                    leg.booking_date - WINDOW, leg.booking_date + WINDOW
                ),
                BankMovement.state.in_(["unmatched", "needs_review"]),
                BankMovement.party_uid.is_(None),
                BankMovement.payment_uid.is_(None),
                BankMovement.reverses_movement_uid.is_(None),
            )
            .order_by(BankMovement.booking_date, BankMovement.uid)
        )
        offset = 0
        skip = page_index * 25
        result = []
        while True:
            batch = self.bank.store.read(query.offset(offset).limit(50), max_rows=50)
            for row in batch:
                candidate = self.leg(row)
                if candidate.account_kind == leg.account_kind or not eligible(
                    self.bank, candidate, row
                ):
                    continue
                if skip:
                    skip -= 1
                    continue
                result.append(candidate)
                if len(result) > 25:
                    return result
            if len(batch) < 50:
                return result
            offset += len(batch)

    @exact
    def view(self, movement_uid, page_index=0):
        self.finance.require("finance.read")
        movement = self.bank.movement(movement_uid)
        leg = self.leg(movement)
        candidates, actions, reason, active = [], [], None, None
        if leg.state == LINKED:
            link = Journal(self.finance, self.scope, LEG, movement_uid).current
            require(link.get("transfer_uid"), "stale_transfer")
            record = Journal(self.finance, self.scope, KIND, link["transfer_uid"]).current
            active = Transfer.model_validate(record["receipt"])
            require(
                active.status == "confirmed"
                and any(
                    side.movement_uid == movement_uid and side.version == leg.version
                    for side in (active.debit, active.repayment)
                ),
                "stale_transfer",
            )
            actions = ["undo"]
        elif eligible(self.bank, leg, movement):
            account, _ = self.account(leg.bank_account_uid)
            _, currency = self.terms(account)
            if currency["code"] == leg.currency_code:
                candidates = self.suggestions(leg, account, page_index)
            if candidates:
                actions = ["confirm"]
            else:
                reason = "no_candidates"
        else:
            reason = "ineligible"
        return TransferView(
            movement=leg,
            candidates=candidates[:25],
            page_index=page_index,
            has_next=len(candidates) > 25,
            actions=actions if "finance.write" in self.finance.capabilities else [],
            reason=reason,
            transfer=active,
        )

    def operation(self, request_uid):
        return policy_key(self.scope, KIND, self.bank.actor, request_uid)

    def prior(self, request_uid, digest=None):
        row = self.bank.one(
            select(FinanceDecision.__table__).where(
                FinanceDecision.uid == self.operation(request_uid),
                FinanceDecision.environment_uid == self.scope,
                FinanceDecision.kind == KIND,
                FinanceDecision.actor_uid == self.bank.actor,
            )
        )
        if row:
            require(digest is None or digest == row["request_digest"], "request_conflict")
            return Transfer.model_validate(row["decision"]["receipt"])

    def recover(self, request_uid):
        self.finance.require("finance.read")
        result = self.prior(request_uid)
        if result is None:
            raise FinanceError(404, "operation_not_found", "This transfer decision is unavailable.")
        return result

    @exact
    def decide(self, command, transfer_uid=None):
        self.finance.require("finance.read")
        self.finance.require("finance.write")
        digest = fingerprint([str(transfer_uid), command.model_dump(mode="json")])
        if replay := self.prior(command.request_uid, digest):
            return replay
        try:
            return self.save(command, transfer_uid, digest)
        except FinanceError as exc:
            if exc.status in {409, 422} and (replay := self.prior(command.request_uid, digest)):
                return replay
            raise

    def save(self, command, transfer_uid, digest):
        undo = transfer_uid is not None
        transfer_uid = transfer_uid or uuid4()
        journal = Journal(self.finance, self.scope, KIND, transfer_uid)
        if undo:
            if not journal.current:
                raise FinanceError(404, "transfer_unavailable", "This transfer is unavailable.")
            prior = Transfer.model_validate(journal.current["receipt"])
            require(
                prior.status == "confirmed" and journal.version == command.expected_version,
                "stale_transfer",
            )
            debit_uid, repayment_uid = prior.debit.movement_uid, prior.repayment.movement_uid
        else:
            debit_uid, repayment_uid = command.debit_uid, command.repayment_uid
        rows = [self.bank.movement(key) for key in (debit_uid, repayment_uid)]
        debit, repayment = legs = [self.leg(row) for row in rows]
        require(
            debit.version == command.expected_debit_version
            and repayment.version == command.expected_repayment_version,
            "stale_transfer",
        )
        accounts = [self.account(leg.bank_account_uid) for leg in legs]
        bank, card = [pair[0] for pair in accounts]
        if (
            debit.account_kind != "bank"
            or repayment.account_kind != "credit_card"
            or bank["uid"] == card["uid"]
            or bank["company_uid"] != card["company_uid"]
            or bank["currency_uid"] != card["currency_uid"]
            or debit.currency_code != repayment.currency_code
            or Decimal(debit.signed_amount) != -Decimal(repayment.signed_amount)
            or abs(repayment.booking_date - debit.booking_date) > WINDOW
        ):
            raise invalid_pair()
        company, currency = self.terms(bank)
        if debit.currency_code != currency["code"]:
            raise invalid_pair()
        self.finance.quantize(debit.signed_amount, currency, strict=True)
        if undo:
            # Source labels can evolve when another observation arrives. The
            # active subject and both guarded movement versions are authoritative.
            require(
                all(
                    current.state == LINKED
                    and current.version == saved.version
                    and current.bank_account_uid == saved.bank_account_uid
                    and current.signed_amount == saved.signed_amount
                    and current.currency_code == saved.currency_code
                    and current.booking_date == saved.booking_date
                    for current, saved in zip(legs, (prior.debit, prior.repayment))
                ),
                "stale_transfer",
            )
            original = journal.current["original_states"]
        else:
            require(all(leg.state != LINKED for leg in legs), "transfer_in_use")
            if not all(eligible(self.bank, leg, row) for leg, row in zip(legs, rows)):
                raise invalid_pair()
            original = [leg.state for leg in legs]
        steps = [
            *guard_active(
                self.scope,
                ("base", "finance"),
                self.bank.store.data_source_uid,
                local=self.bank.local,
            ),
            active_reference(OperatingCompany, company, "repayment_company"),
            active_reference(Currency, currency, "repayment_currency"),
            journal.guard(),
        ]
        for account, approval in sorted(accounts, key=lambda pair: pair[0]["uid"]):
            steps.extend([approval.guard(), self.bank.account_guard(account)])
        for i in sorted(range(2), key=lambda index: legs[index].movement_uid):
            leg = legs[i]
            if leg.movement_uid in self.sources:
                steps.append(self.sources[leg.movement_uid])
            link = Journal(self.finance, self.scope, LEG, leg.movement_uid)
            require(
                link.current.get("transfer_uid") == (str(transfer_uid) if undo else None),
                "stale_transfer",
            )
            if not undo:
                supplier = Journal(self.finance, self.scope, "movement_supplier", leg.movement_uid)
                require(not supplier.current.get("canonical_party_uid"), "stale_transfer")
                steps.append(supplier.guard())
                steps.append(
                    GuardedStatement(
                        reversals(leg.movement_uid).with_for_update(),
                        expect_rows=0,
                        label="repayment_reversal",
                    )
                )
            leg.state = original[i] if undo else LINKED
            leg.version += 1
            steps.extend(
                [
                    link.guard(),
                    self.bank.movement_guard(rows[i], state=leg.state, version=leg.version),
                    link.append(
                        uuid4(), digest, {"transfer_uid": None if undo else str(transfer_uid)}
                    ),
                    self.finance.audit(
                        "bank-movements",
                        leg.movement_uid,
                        "undo-card-repayment" if undo else "card-repayment",
                        leg.version,
                        ["state"],
                    ),
                ]
            )
        result = Transfer(
            transfer_uid=transfer_uid,
            version=journal.version + 1,
            status="undone" if undo else "confirmed",
            debit=debit,
            repayment=repayment,
            reason=command.reason,
        )
        steps.append(
            journal.append(
                self.operation(command.request_uid),
                digest,
                {"original_states": original, "receipt": result.model_dump(mode="json")},
            )
        )
        self.finance.transact(steps)
        return result
