"""Reviewed user uploads share Finance movements, never a provider grant."""

from uuid import uuid4, uuid5

from sqlalchemy import insert, select

from src.erp.base.metatables import Currency, OperatingCompany
from src.erp.user_preferences.admission import guard_active

from .banking import amount_key, digest, one_guard, stale, uid
from .decisions import Journal, fingerprint, policy_key, require
from .employee_expense_import import active_reference
from .errors import FinanceError
from .evidence_history import latest
from .metatables import BankMovement, BankMovementSource, BankSourceAccountMap, FinanceDecision
from .service import exact, now
from .statement_contracts import CONTRACT, StatementPage, StatementReceipt, StatementRow
from .transfer_protection import LINKED, require_ordinary

ROW = "statement_row"
MAPPING = "statement_mapping"
BOOKING = "statement_booking"


def booking(bank, account, identity):
    return Journal(
        bank.finance, bank.scope, BOOKING, policy_key(bank.scope, account["uid"], identity)
    )


def same_booking(movement, tx):
    return (
        str(movement["booking_date"]) == str(tx.booking_date)
        and movement["currency_code"] == tx.currency_code
        and movement["signed_amount"] == amount_key(tx.signed_amount)
        and movement["evidence"].get("correction") == tx.correction
    )


def upload_for_live(bank, account, evidence):
    """Treat a strong previously registered occurrence as one movement across sources."""
    if not evidence.source_identity:
        return None
    data = booking(bank, account, evidence.source_identity.digest).current
    if not data:
        return None
    movement = bank.movement(uid(data["movement_uid"]))
    require(
        movement["bank_account_uid"] == str(account["uid"])
        and same_booking(movement, evidence.transaction),
        "correction_review",
        "The booking identifier has conflicting amounts, dates or direction.",
    )
    return movement


class Statements:
    contract = CONTRACT
    row_type = StatementRow
    receipt_type = StatementReceipt
    page_type = StatementPage
    private_fields = ("evidence_uid",)

    def __init__(self, bank, policy=None):
        self.bank = bank
        self.finance = bank.finance
        self.scope = bank.scope
        self.policy = policy or bank.policy
        self.store = bank.store

    def authorize(self, command, *, owner=True):
        self.finance.require("finance.read")
        binding = self.policy["connector_binding"]
        if (owner and command.actor_uid != self.bank.actor) or (
            binding.installation_uid != command.installation_uid
            or binding.generation != command.binding_generation
        ):
            raise FinanceError(
                403, "source_scope", "Use the approved Banking installation and actor"
            )
        return guard_active(
            self.scope,
            ("base", "finance"),
            self.store.data_source_uid,
            local=self.bank.local,
            policy_version=self.policy["version"],
        )

    def references(self, company_uid, code):
        company = self.finance.dependencies.get("operating-companies", company_uid)
        currency = self.finance.dependencies.get("currencies", company["currency_uid"])
        if code != currency["code"]:
            raise FinanceError(422, "company_currency", "Verify the company currency")
        return currency, [
            active_reference(OperatingCompany, company, "statement_company"),
            active_reference(Currency, currency, "statement_currency"),
        ]

    def register(self, command):
        self.finance.require("finance.configure")
        guards = self.authorize(command)
        source = command.source
        _, references = self.references(source.company_uid, source.currency_code)
        guards.extend(references)
        request_digest = fingerprint(command.model_dump(mode="json"))
        if prior := self.bank.get_result(command.request_uid, request_digest):
            return prior
        approved = {"source": source.model_dump(mode="json"), "account_kind": command.account_kind}
        previous = self.bank.source_mapping(command.installation_uid, source.uid)
        if previous:
            mapping = Journal(self.finance, self.scope, MAPPING, previous["uid"]).current
            require(
                mapping == approved
                and (
                    not command.bank_account_uid
                    or str(command.bank_account_uid) == previous["bank_account_uid"]
                ),
                "mapping_conflict",
            )
            result = dict(
                contract=CONTRACT,
                mapping_uid=previous["uid"],
                bank_account_uid=previous["bank_account_uid"],
                version=previous["version"],
                account_kind=command.account_kind,
            )
            return self.bank.finalize(command.request_uid, request_digest, guards, result)

        def finish(steps, result):
            mapping = Journal(self.finance, self.scope, MAPPING, result["mapping_uid"])
            account = Journal(
                self.finance, self.scope, "statement_account", result["bank_account_uid"]
            )
            if account.current:
                require(account.current["account_kind"] == command.account_kind, "account_kind")
                steps.append(account.guard())
            else:
                # A bank feed may already have funded an active transfer. A new
                # upload approval cannot turn that account into its card side.
                if command.account_kind == "credit_card":
                    require(
                        not self.bank.one(
                            select(BankMovement.uid).where(
                                BankMovement.bank_account_uid == uid(result["bank_account_uid"]),
                                BankMovement.state == LINKED,
                            )
                        ),
                        "account_kind",
                    )
                steps.append(
                    account.append(uuid4(), request_digest, {"account_kind": command.account_kind})
                )
            steps.append(mapping.append(uuid4(), request_digest, approved))
            response = dict(
                contract=CONTRACT,
                account_kind=command.account_kind,
                mapping_uid=str(result["mapping_uid"]),
                version=result["version"],
                bank_account_uid=str(result["bank_account_uid"]),
            )
            return self.bank.finalize(command.request_uid, request_digest, steps, response)

        try:
            return self.bank.save_source_mapping(
                source,
                command.installation_uid,
                command.bank_account_uid,
                guards=guards,
                finalize=finish,
            )
        except FinanceError as exc:
            if exc.status == 409 and (
                prior := self.bank.get_result(command.request_uid, request_digest)
            ):
                return prior
            raise

    def context(self, row, *, owner=True):
        self.finance.require("finance.write")
        guards = self.authorize(row, owner=owner)
        mapping, account = self.bank.mapping(row.installation_uid, row.source_account_uid)
        approval = Journal(self.finance, self.scope, MAPPING, mapping["uid"])
        if (
            not approval.current
            or mapping["version"] != row.expected_mapping_version
            or uid(account["uid"]) != row.bank_account_uid
        ):
            raise stale()
        self.bank.require_account_company(account, row.operating_company_uid)
        currency, references = self.references(
            row.operating_company_uid, row.transaction.currency_code
        )
        self.bank.require_account_currency(account, uid(currency["uid"]))
        self.finance.quantize(row.transaction.signed_amount, currency, strict=True)
        kind = approval.current["account_kind"]
        require(row.entry_kind != "repayment" or kind == "credit_card", "account_kind")
        guards.extend(
            [
                *references,
                approval.guard(),
                one_guard(
                    select(BankSourceAccountMap.uid)
                    .where(
                        BankSourceAccountMap.uid == uid(mapping["uid"]),
                        BankSourceAccountMap.bank_account_uid == row.bank_account_uid,
                        BankSourceAccountMap.version == row.expected_mapping_version,
                    )
                    .with_for_update(),
                    "statement_mapping",
                ),
            ]
        )
        return kind, account, guards

    def candidate(self, account, movement):
        details = movement["evidence"]
        page = details.get("statement_page")
        ordinal = details.get("statement_row")
        source = "user_upload" if ordinal else "other"
        if details.get("source_format") == "csv":
            suffix = f"CSV record {details['csv_record']}"
        elif details.get("source_format") == "json":
            suffix = f"JSON row {ordinal}"
        elif page and ordinal:
            suffix = f"page {page}, row {ordinal}"
        else:
            suffix = f"booking {movement['uid'][:8]}"
        return dict(
            movement_uid=movement["uid"],
            version=movement["version"],
            display_name=f"{account['masked_label']} · {suffix}",
            origin=source,
            page=page,
            row_locator=ordinal,
            booking_date=movement["booking_date"],
            signed_amount=movement["signed_amount"],
            currency_code=movement["currency_code"],
        )

    def classify(self, account, row):
        tx = row.transaction
        marker = None
        if row.booking_digest:
            marker = booking(self.bank, account, row.booking_digest)
            known = {
                item["movement_uid"]
                for item in self.store.read(
                    select(BankMovementSource.movement_uid)
                    .join(BankMovement)
                    .where(
                        BankMovement.bank_account_uid == row.bank_account_uid,
                        BankMovementSource.environment_uid == self.scope,
                        BankMovementSource.identity_kind == "provider_transaction",
                        BankMovementSource.identity_key == row.booking_digest,
                    )
                    .distinct()
                    .limit(2)
                )
            }
            if marker.current:
                known.add(marker.current["movement_uid"])
            require(len(known) <= 1, "booking_conflict")
            if known:
                movement = self.bank.movement(uid(next(iter(known))))
                same_file = self.bank.one(
                    select(BankMovementSource.uid)
                    .where(
                        BankMovementSource.environment_uid == self.scope,
                        BankMovementSource.movement_uid == uid(movement["uid"]),
                        BankMovementSource.statement_sha256 == row.statement_sha256,
                    )
                    .limit(1)
                )
                recorded_kind = movement["evidence"].get("entry_kind")
                require(
                    not same_file
                    and same_booking(movement, tx)
                    and (not recorded_kind or recorded_kind == row.entry_kind),
                    "correction_review",
                )
                return marker, movement, []
        # Distinct statement ordinals represent distinct occurrences even at the
        # same price. Never collapse two of them onto an earlier statement row.
        same_file = (
            select(BankMovementSource.uid)
            .where(
                BankMovementSource.environment_uid == self.scope,
                BankMovementSource.movement_uid == BankMovement.uid,
                BankMovementSource.statement_sha256 == row.statement_sha256,
            )
            .exists()
        )
        rows = self.store.read(
            select(BankMovement.__table__)
            .where(
                BankMovement.bank_account_uid == row.bank_account_uid,
                BankMovement.booking_date == tx.booking_date,
                BankMovement.currency_code == tx.currency_code,
                BankMovement.signed_amount == amount_key(tx.signed_amount),
                ~same_file,
            )
            .order_by(BankMovement.uid)
            .limit(50)
        )
        return (
            marker,
            None,
            [
                self.candidate(account, r)
                for r in rows
                if r["evidence"].get("correction") == tx.correction
            ],
        )

    def project(self, data):
        receipt = data["receipt"].copy()
        if data["command"]["actor_uid"] != str(self.bank.actor):
            for field in self.private_fields:
                receipt[field] = None
        if "finance.write" not in self.finance.capabilities:
            receipt["actions"] = []
        return self.receipt_type.model_validate(receipt)

    def history(self, account_uid, *, movement_uid=None, review=False, page_index=0):
        self.finance.require("finance.read")
        self.bank.account(account_uid)
        receipt = FinanceDecision.decision["receipt"]
        filters = [
            receipt["bank_account_uid"].as_string() == str(account_uid),
            receipt["contract"].as_string() == self.contract,
        ]
        if movement_uid:
            filters.append(receipt["movement_uid"].as_string() == str(movement_uid))
        if review:
            filters.append(receipt["outcome"].as_string() == "review")
        rows = latest(self.store, self.scope, ROW, *filters, page_index=page_index)
        return self.page_type(
            items=[self.project(row["decision"]) for row in rows[:25]],
            has_next=len(rows) > 25,
            page_index=page_index,
        )

    @exact
    def admit(self, row):
        require(row.contract == self.contract, "contract_mismatch")
        for attempt in range(3):
            try:
                return self.save(row)
            except FinanceError as exc:
                if attempt == 2 or exc.code not in {"conflict", "constraint_conflict"}:
                    raise

    @exact
    def decide(self, receipt_uid, decision):
        self.finance.require("finance.read")
        self.finance.require("finance.write")
        data = Journal(self.finance, self.scope, ROW, receipt_uid).current
        if not data or data["receipt"]["contract"] != self.contract:
            raise FinanceError(404, "review_unavailable", "The review is unavailable")
        return self.save(self.row_type.model_validate(data["command"]), decision=decision)

    def citation(self, row):
        # Page number is part of the v1 idempotency digest.
        return row.page, {"page": row.page}, {"statement_page": row.page}

    def reserve_locator(self, row, receipt_uid, identity):
        # A statement's whole-file ordinal is already its authoritative locator.
        return []

    def save(self, row, decision=None):
        kind, account, steps = self.context(row, owner=not decision)
        command = decision or row
        receipt_uid = policy_key(
            self.scope, "statement", row.bank_account_uid, row.statement_sha256, row.row_locator
        )
        journal = Journal(self.finance, self.scope, ROW, receipt_uid)
        request_digest = fingerprint([receipt_uid, command.model_dump(mode="json")])
        if prior := self.bank.get_result(command.request_uid, request_digest):
            return prior
        tx = row.transaction
        locator, receipt_fields, movement_fields = self.citation(row)
        identity = fingerprint(
            [locator, row.entry_kind, row.booking_digest, tx.model_dump(mode="json")]
        )
        if decision:
            require(
                journal.version == decision.expected_version
                and journal.current["receipt"]["outcome"] == "review",
                "stale_review",
            )
        elif journal.version:
            require(identity == journal.current["identity"], "correction_review")
            return self.bank.finalize(
                command.request_uid,
                request_digest,
                steps,
                self.project(journal.current).model_dump(mode="json"),
            )

        if not journal.version:
            steps.extend(self.reserve_locator(row, receipt_uid, identity))
        marker, movement, candidates = self.classify(account, row)
        if decision:
            require(not movement, "stale_review")
            if decision.action == "link":
                for choices in (journal.current["receipt"]["candidates"], candidates):
                    require(
                        any(
                            c["movement_uid"] == str(decision.movement_uid)
                            and c["version"] == decision.expected_movement_version
                            for c in choices
                        ),
                        "stale_review",
                    )
                movement = self.bank.movement(decision.movement_uid)
                require(movement["version"] == decision.expected_movement_version, "stale_review")
                if movement["state"] == LINKED:
                    require_ordinary(movement)
                recorded = movement["evidence"].get("entry_kind")
                if "repayment" in (recorded, row.entry_kind) and recorded:
                    require(recorded == row.entry_kind, "correction_review")
            else:
                earlier = journal.current["receipt"]["candidates"]
                require(candidates == earlier, "stale_review")
        outcome = (
            "linked"
            if movement
            else "separate"
            if decision
            else "review"
            if candidates
            else "recorded"
        )
        receipt = self.receipt_type(
            receipt_uid=receipt_uid,
            version=journal.version + 1,
            bank_account_uid=row.bank_account_uid,
            account_kind=kind,
            outcome=outcome,
            entry_kind=row.entry_kind,
            booking_date=tx.booking_date,
            signed_amount=tx.signed_amount,
            currency_code=tx.currency_code,
            **receipt_fields,
            row_locator=row.row_locator,
            evidence_uid=row.evidence_uid,
            candidates=candidates if outcome == "review" else [],
            actions=["link", "separate"] if outcome == "review" else [],
            reason=decision.reason if decision else None,
        )
        steps.extend([journal.guard(), self.bank.account_guard(account)])
        if outcome != "review":
            normalized = tx.model_dump(mode="json")
            tx_digest = digest(normalized)
            if movement:
                receipt.movement_uid = uid(movement["uid"])
                receipt.movement_version = movement["version"]
                if row.entry_kind == "repayment" and not movement["evidence"].get("entry_kind"):
                    # A provider observation may predate the reviewed card export.
                    # Retain every original field and digest, add only the confirmed role.
                    require(
                        movement["state"] in {"unmatched", "needs_review"}
                        and not movement["payment_uid"]
                        and not movement["party_uid"],
                        "correction_review",
                    )
                    receipt.movement_version += 1
                    steps.append(
                        self.bank.movement_guard(
                            movement,
                            evidence={**movement["evidence"], "entry_kind": "repayment"},
                            version=receipt.movement_version,
                        )
                    )
                else:
                    steps.append(self.bank.movement_guard(movement))
            else:
                receipt.movement_uid = uuid4()
                receipt.movement_version = 1
                steps.append(
                    insert(BankMovement).values(
                        uid=receipt.movement_uid,
                        bank_account_uid=row.bank_account_uid,
                        booking_date=tx.booking_date,
                        signed_amount=amount_key(tx.signed_amount),
                        currency_code=tx.currency_code,
                        evidence_sha256=tx_digest,
                        evidence={
                            **normalized,
                            "origin": "user_upload",
                            "entry_kind": row.entry_kind,
                            **movement_fields,
                            "statement_row": row.row_locator,
                        },
                        party_uid=None,
                        payment_uid=None,
                        reverses_movement_uid=None,
                        state="reversal_review" if tx.correction else "unmatched",
                        actor_uid=self.bank.actor,
                        created_at=now(),
                        version=1,
                    )
                )
            if marker and not marker.current:
                steps.append(
                    marker.append(uuid4(), identity, {"movement_uid": str(receipt.movement_uid)})
                )
            steps.extend(
                [
                    insert(BankMovementSource).values(
                        uid=uuid4(),
                        movement_uid=receipt.movement_uid,
                        environment_uid=self.scope,
                        installation_uid=row.installation_uid,
                        source_account_uid=row.source_account_uid,
                        adapter_key="user_upload",
                        identity_kind="statement_row",
                        identity_key=f"{row.statement_sha256}:{row.row_locator}",
                        statement_uid=row.batch_uid,
                        statement_sha256=row.statement_sha256,
                        row_locator=row.row_locator,
                        evidence_sha256=tx_digest,
                    ),
                    self.finance.audit(
                        "bank-movements",
                        receipt.movement_uid,
                        "statement-" + outcome,
                        receipt.movement_version,
                        ["source"],
                    ),
                ]
            )
        data = {
            "command": row.model_dump(mode="json"),
            "identity": identity,
            "receipt": receipt.model_dump(mode="json"),
        }
        steps.append(
            journal.append(uuid5(receipt_uid, str(journal.version + 1)), request_digest, data)
        )
        try:
            return self.bank.finalize(
                command.request_uid,
                request_digest,
                steps,
                self.project(data).model_dump(mode="json"),
            )
        except FinanceError as exc:
            if exc.status == 409 and (
                prior := self.bank.get_result(command.request_uid, request_digest)
            ):
                return prior
            raise
