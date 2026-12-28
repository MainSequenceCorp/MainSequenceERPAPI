"""Finance commands for bank bookings and saved vendor debits."""

import base64
import binascii
import json
from decimal import Decimal
from uuid import NAMESPACE_URL, uuid4, uuid5

from sqlalchemy import insert, select, update

from src.erp.base.service import BaseError

from .banking import Banking, amount_key, digest, fence_uid, one_guard, uid
from .errors import FinanceError
from .metatables import (
    Allocation,
    BankGrantFence,
    BankIntakeOperation,
    BankMovement,
    BankMovementSource,
    BankSourceAccountMap,
    Invoice,
    Payment,
)
from .service import exact, now
from .transfer_protection import require_ordinary

CONTRACT = "erp.finance.bank-charges@v1"


def movement_details(row):
    return {"movement_uid": row["uid"], "movement_version": row["version"]}


def stale_movement(row=None):
    return FinanceError(
        409,
        "stale_review",
        "Finance records or balances changed. Refresh the review.",
        details=movement_details(row) if row else None,
    )


def grant_required():
    return FinanceError(
        403, "grant_unavailable", "An active grant for this Banking account is required"
    )


def supplier_reference(row):
    return row["snapshot"].get("supplier_reference") or row["name"]


def enrollment_uid(environment, scope, purpose):
    grant = fence_uid(
        environment,
        scope.binding,
        scope.installation_uid,
        scope.binding_generation,
        scope.connection_uid,
    )
    return uuid5(grant, f"vendor-charge:{purpose}")


def encode_cursor(context, position):
    return base64.urlsafe_b64encode(
        json.dumps([context, position], separators=(",", ":")).encode()
    ).decode()


def decode_cursor(value, context):
    if value is None:
        return {}
    try:
        scope, position = json.loads(base64.b64decode(value, altchars=b"-_", validate=True))
        if (
            scope == context
            and isinstance(position, dict)
            and position.keys() <= {"party_page", "bill_after", "payment_after"}
        ):
            page = position.get("party_page", 0)
            if type(page) is not int or not 0 <= page <= 100_000:
                raise ValueError
            for key in ("bill_after", "payment_after"):
                if position.get(key) not in (None, "-"):
                    uid(position[key])
            return position
    except (ValueError, TypeError, binascii.Error):
        pass
    raise FinanceError(
        422, "invalid_cursor", "The cursor does not match this movement and candidate filter"
    )


class BankCharges(Banking):
    def __init__(self, finance, environment, policy=None, *, local=False, scheduled=False):
        super().__init__(finance, environment, local=local)
        self.policy = policy
        self.binding = policy["connector_binding"] if policy is not None else None
        self.scheduled = scheduled

    def enrollment(self, scope, purpose):
        return select(BankGrantFence.__table__).where(
            BankGrantFence.uid == enrollment_uid(self.scope, scope, purpose),
            BankGrantFence.state == "open",
            BankGrantFence.generation == scope.grant_generation,
            BankGrantFence.actor_uid == self.actor,
            BankGrantFence.source_account_uid == scope.source_account_uid,
        )

    def policy_steps(self, scope, mapping, *, purpose="register"):
        from src.erp.user_preferences.admission import guard_active

        steps = [
            *guard_active(
                self.scope,
                ("finance",),
                self.store.data_source_uid,
                local=self.local,
                policy_version=self.policy["version"],
            ),
            one_guard(self.fence_query(scope.binding, scope).with_for_update(), "bank_grant_open"),
            one_guard(
                select(BankSourceAccountMap.uid)
                .where(
                    BankSourceAccountMap.uid == uid(mapping["uid"]),
                    BankSourceAccountMap.version == mapping["version"],
                )
                .with_for_update(),
                "bank_mapping_version",
            ),
        ]
        if self.scheduled:
            steps.append(
                one_guard(
                    self.enrollment(scope, purpose).with_for_update(), "bank_charge_enrollment"
                )
            )
        return steps

    def mapping_for_scope(self, scope, *, purpose="register"):
        if (scope.installation_uid, scope.binding_generation) != (
            self.binding.installation_uid,
            self.binding.generation,
        ):
            raise grant_required()
        if not self.one(self.fence_query(scope.binding, scope)):
            raise grant_required()
        if self.scheduled and not self.one(self.enrollment(scope, purpose)):
            raise FinanceError(
                403,
                "enrollment_required",
                "This account has no active scheduled reconciliation authority",
            )
        return self.mapping(scope.installation_uid, scope.source_account_uid)

    def set_enrollment(self, command):
        self.finance.require("finance.read")
        self.finance.require("finance.write")
        if command.mode == "automatic":
            self.finance.require("finance.post")
        scope = command.scope
        mapping, account = self.mapping_for_scope(scope)
        steps = self.policy_steps(scope, mapping)
        # Use separate purpose fences. A closed or rotated read grant also
        # invalidates these rows because each write checks the primary fence.
        for purpose, enabled in (
            ("register", command.mode != "disabled"),
            ("automatic", command.mode == "automatic"),
        ):
            key = enrollment_uid(self.scope, scope, purpose)
            state = "open" if enabled else "closed"
            criteria = BankGrantFence.uid == key
            if self.one(select(BankGrantFence.uid).where(criteria)):
                steps.append(
                    update(BankGrantFence)
                    .where(criteria)
                    .values(
                        state=state,
                        generation=scope.grant_generation,
                    )
                )
            else:
                steps.append(
                    insert(BankGrantFence).values(
                        uid=key,
                        environment_uid=self.scope,
                        installation_uid=scope.installation_uid,
                        binding_key=scope.binding,
                        binding_generation=scope.binding_generation,
                        connection_uid=scope.connection_uid,
                        source_account_uid=scope.source_account_uid,
                        actor_uid=self.actor,
                        generation=scope.grant_generation,
                        state=state,
                    )
                )
        steps.append(
            self.finance.audit(
                "bank-accounts",
                uid(account["uid"]),
                f"charge-enrollment-{command.mode}",
                mapping["version"],
                ["source_account_uid"],
            )
        )
        self.finance.transact(steps)
        return {"mode": command.mode}

    def operation_key(self, request_uid):
        if self.binding is None:
            return request_uid
        return uuid5(
            NAMESPACE_URL,
            f"erp:bank-charge:{self.scope}:{self.actor}:{self.binding.installation_uid}:"
            f"{self.binding.key}:{request_uid}",
        )

    def get_result(self, request_uid, fingerprint=None):
        row = self.operation(self.operation_key(request_uid))
        if row and fingerprint and row["request_sha256"] != fingerprint:
            raise FinanceError(
                409, "request_conflict", "This request UID was already used for another action"
            )
        return row["result"] if row else None

    def recover(self, request_uid):
        self.finance.require("finance.read")
        result = self.get_result(request_uid)
        if result is None:
            raise FinanceError(
                404, "operation_not_found", "Bank reconciliation result is unavailable"
            )
        return result

    def finalize(self, request_uid, fingerprint, steps, result):
        self.finance.transact(
            [
                *steps,
                insert(BankIntakeOperation).values(
                    uid=uuid4(),
                    environment_uid=self.scope,
                    actor_uid=self.actor,
                    request_uid=self.operation_key(request_uid),
                    request_sha256=fingerprint,
                    result=result,
                    created_at=now(),
                ),
            ]
        )
        return result

    def registration_result(self, movement, outcome):
        return {
            "outcome": outcome,
            **movement_details(movement),
            "bank_account_uid": movement["bank_account_uid"],
        }

    def duplicate_rows(self, account, transaction):
        return self.store.read(
            select(BankMovement.uid, BankMovement.version)
            .where(
                BankMovement.bank_account_uid == uid(account["uid"]),
                BankMovement.booking_date == transaction.booking_date,
                BankMovement.currency_code == transaction.currency_code,
                BankMovement.signed_amount == amount_key(transaction.signed_amount),
            )
            .order_by(BankMovement.uid)
            .limit(50)
        )

    @exact
    def register(self, command):
        self.finance.require("finance.read")
        self.finance.require("finance.write")
        fingerprint = digest(["register", command.model_dump(mode="json")])
        for attempt in range(2):
            try:
                return self.register_once(command, fingerprint)
            except FinanceError as error:
                if error.code not in {"conflict", "constraint_conflict"}:
                    raise
                if attempt:
                    raise stale_movement() from error

    def register_once(self, command, fingerprint):
        evidence = command.evidence
        transaction = evidence.transaction
        if evidence.actor_uid != self.actor:
            raise grant_required()
        if digest(transaction.model_dump(mode="json")) != evidence.evidence_sha256:
            raise FinanceError(
                422, "invalid_evidence", "The normalized bank evidence digest does not match"
            )
        # Transaction validation already requires a nonzero signed amount.
        if transaction.booking_status != "booked":
            raise FinanceError(422, "invalid_bank_charge", "Register a booked bank transaction")
        if command.duplicate_resolution and self.scheduled:
            raise FinanceError(
                403, "review_required", "A person must confirm a duplicate resolution"
            )
        mapping, account = self.mapping_for_scope(command.scope)
        self.require_account_company(account, evidence.operating_company_uid)
        currency_uid, currency_code = self.company_bank_currency(evidence.operating_company_uid)
        self.require_account_currency(account, currency_uid)
        if transaction.currency_code != currency_code:
            raise FinanceError(
                422,
                "company_currency",
                "The transaction must use the Finance bank account currency",
            )
        replay = self.get_result(command.request_uid, fingerprint)
        if mapping["version"] != command.expected_mapping_version:
            raise stale_movement()
        if replay:
            return replay

        steps = self.policy_steps(command.scope, mapping)
        source = self.one(select(BankMovementSource.__table__).where(*self.source_rule(evidence)))
        if source:
            movement = self.movement(uid(source["movement_uid"]))
            if movement["bank_account_uid"] != account["uid"]:
                raise stale_movement(movement)
            if source["evidence_sha256"] != evidence.evidence_sha256:
                raise FinanceError(
                    409,
                    "correction_review",
                    "Evidence changed for a registered source identity",
                    details=movement_details(movement),
                )
            return self.finalize(
                command.request_uid,
                fingerprint,
                steps,
                self.registration_result(
                    movement,
                    "already_registered",
                ),
            )

        steps.append(self.account_guard(account))
        duplicates = self.duplicate_rows(account, transaction)
        from .statements import upload_for_live

        matched = upload_for_live(self, account, evidence)
        resolution = command.duplicate_resolution
        if matched:
            if resolution and (
                resolution.mode != "link_existing"
                or uid(matched["uid"]) != resolution.movement_uid
                or matched["version"] != resolution.expected_movement_version
            ):
                raise stale_movement(matched)
            steps.append(self.movement_guard(matched))
            movement = matched
            action, outcome = "link-charge-source", "already_registered"
        elif resolution is None and duplicates:
            raise FinanceError(
                409,
                "duplicate_candidate",
                "Review the existing bookings for this transaction",
                details={"candidates": [movement_details(row) for row in duplicates]},
            )
        elif resolution and resolution.mode == "link_existing":
            movement = self.movement(resolution.movement_uid)
            if (
                movement["bank_account_uid"] != account["uid"]
                or not any(row["uid"] == movement["uid"] for row in duplicates)
                or movement["version"] != resolution.expected_movement_version
            ):
                raise (
                    stale_movement(movement)
                    if movement["bank_account_uid"] == account["uid"]
                    else stale_movement()
                )
            require_ordinary(movement)
            steps.append(self.movement_guard(movement))
            action, outcome = "link-charge-source", "already_registered"
        else:
            movement = {"uid": str(uuid4()), "bank_account_uid": account["uid"], "version": 1}
            data = transaction.model_dump(mode="json")
            if resolution:
                data["separate_movement_reason"] = resolution.reason
            steps.append(
                insert(BankMovement).values(
                    **{
                        **movement,
                        "uid": uid(movement["uid"]),
                        "bank_account_uid": uid(account["uid"]),
                    },
                    booking_date=transaction.booking_date,
                    signed_amount=amount_key(transaction.signed_amount),
                    currency_code=transaction.currency_code,
                    evidence=data,
                    evidence_sha256=evidence.evidence_sha256,
                    party_uid=None,
                    payment_uid=None,
                    reverses_movement_uid=None,
                    state="reversal_review" if transaction.correction else "unmatched",
                    actor_uid=self.actor,
                    created_at=now(),
                )
            )
            action, outcome = "register-bank-charge", "registered"
        identity_kind, identity_key = evidence.identity
        steps.extend(
            [
                insert(BankMovementSource).values(
                    uid=uuid4(),
                    movement_uid=uid(movement["uid"]),
                    environment_uid=self.scope,
                    installation_uid=evidence.installation_uid,
                    source_account_uid=evidence.source_account_uid,
                    adapter_key=evidence.adapter_key,
                    identity_kind=identity_kind,
                    identity_key=identity_key,
                    statement_uid=evidence.statement_uid,
                    statement_sha256=evidence.statement_sha256,
                    row_locator=evidence.row_locator,
                    evidence_sha256=evidence.evidence_sha256,
                ),
                self.finance.audit(
                    "bank-movements",
                    uid(movement["uid"]),
                    action,
                    movement["version"],
                    ["source"],
                ),
            ]
        )
        return self.finalize(
            command.request_uid, fingerprint, steps, self.registration_result(movement, outcome)
        )

    def movement_guard(self, movement, **values):
        rule = (
            BankMovement.uid == uid(movement["uid"]),
            BankMovement.version == movement["version"],
        )
        statement = (
            update(BankMovement).where(*rule).values(**values).returning(BankMovement.uid)
            if values
            else select(BankMovement.uid).where(*rule).with_for_update()
        )
        return one_guard(statement, "bank_movement_version")

    def scoped_movement(self, movement_uid, scope, *, purpose="register", status_read=False):
        mapping, account = self.mapping_for_scope(scope, purpose=purpose)
        movement = self.movement(movement_uid)
        source = self.one(
            select(BankMovementSource.uid).where(
                BankMovementSource.movement_uid == movement_uid,
                BankMovementSource.environment_uid == self.scope,
                BankMovementSource.installation_uid == scope.installation_uid,
                BankMovementSource.source_account_uid == scope.source_account_uid,
            )
        )
        if not source or movement["bank_account_uid"] != account["uid"]:
            raise FinanceError(404, "movement_unavailable", "Bank movement is unavailable")
        if not status_read:
            require_ordinary(movement)
        return mapping, account, movement

    def vendor_movement(self, movement_uid, command, *, purpose="register"):
        if self.binding is not None:
            return self.scoped_movement(movement_uid, command.scope, purpose=purpose)
        movement = self.movement(movement_uid)
        return None, self.account(movement["bank_account_uid"]), movement

    def validate_movement(self, movement, account, version):
        require_ordinary(movement)
        if movement["version"] != version or movement["state"] == "expense_settled":
            raise stale_movement(movement)
        transaction = self.transaction(movement)
        if (
            transaction.correction
            or movement["reverses_movement_uid"]
            or transaction.booking_status != "booked"
            or Decimal(movement["signed_amount"]) >= 0
        ):
            raise FinanceError(422, "invalid_bank_charge", "Select an uncorrected booked debit")
        currency_uid, currency_code = self.company_bank_currency(uid(account["company_uid"]))
        self.require_account_currency(account, currency_uid)
        if transaction.currency_code != currency_code:
            raise stale_movement(movement)
        return transaction

    @staticmethod
    def recorded_vendor(directory, party_uid):
        try:
            return directory.get("parties", party_uid)
        except BaseError as error:
            if error.status != 404:
                raise
            return None

    @exact
    def vendor_directory(self, movement_uid, command):
        self.finance.require("finance.read")
        scope = command.scope
        mapping, account, movement = self.scoped_movement(movement_uid, scope, purpose="automatic")
        directory = self.finance.dependencies
        if command.action == "get":
            self.validate_movement(movement, account, command.expected_movement_version)
            return directory.get("parties", command.party_uid)
        name = " ".join(command.name.split())
        if command.action == "search":
            self.validate_movement(movement, account, command.expected_movement_version)
            return directory.collection(
                "parties",
                kind="organization",
                search=name,
                page_index=command.page_index,
                page_size=command.page_size,
            )

        self.finance.require("finance.write")
        base = directory.base
        base.require("base.read")
        base.require("base.write")
        fingerprint = digest(["create-banking-vendor", name])
        if replay := self.get_result(command.request_uid, fingerprint):
            return directory.get("parties", replay["party_uid"])
        self.validate_movement(movement, account, command.expected_movement_version)
        party_uid = uuid5(self.scope, f"banking-vendor:{command.request_uid}")
        if recorded := self.recorded_vendor(directory, party_uid):
            return recorded
        # Registration has already preserved the immutable source observation.
        # A descriptor or a model proposal alone must not create an organization.
        raise FinanceError(409, "supplier_unverified", "Register the booking and resolve its supplier in Directory")

    @staticmethod
    def vendor_identity(movement):
        return {
            **movement_details(movement),
            "party_uid": movement["party_uid"],
            "payment_uid": movement["payment_uid"],
        }

    @exact
    def vendor_assignment(self, movement_uid, command):
        self.finance.require("finance.read")
        scope = command.scope
        mapping, account, movement = self.scoped_movement(movement_uid, scope, purpose="automatic")
        self.validate_movement(movement, account, movement["version"])
        if command.party_uid is None:
            return self.vendor_identity(movement)
        self.finance.require("finance.write")
        if movement["party_uid"]:
            return self.vendor_identity(movement)
        if movement["payment_uid"] or movement["version"] != command.expected_movement_version:
            raise stale_movement(movement)
        from .decisions import require
        from .merchant_resolution import movement_identity
        guards=[]
        current=movement_identity(self,account,movement,guards)
        require(current and current["decision"]=="verified" and current["canonical_party_uid"]==str(command.party_uid)
            and current["version"]==getattr(command,"expected_resolution_version",None),"supplier_unverified")
        self.finance.dependencies.get("parties", command.party_uid)
        if current.get("assignment_version") or current.get("basis") == "merchant_alias":
            # This booking already has a scoped operator attribution. Never
            # transform it into a reusable alias by assigning a physical UID.
            return {**self.vendor_identity(movement),"party_uid":current["canonical_party_uid"]}
        version = movement["version"] + 1
        changes = {"party_uid": uid(current["observed_party_uid"]), "version": version}
        try:
            self.finance.transact(
                [
                    *self.policy_steps(scope, mapping, purpose="automatic"),
                    self.account_guard(account),
                    *guards,
                    self.movement_guard(movement, **changes),
                    self.finance.audit(
                        "bank-movements", movement_uid, "assign-bank-vendor", version, changes
                    ),
                ]
            )
        except FinanceError as error:
            if error.code not in {"conflict", "constraint_conflict"}:
                raise
            _, _, current = self.scoped_movement(movement_uid, scope, purpose="automatic")
            self.validate_movement(current, account, current["version"])
            if current["party_uid"]:
                return self.vendor_identity(current)
            raise stale_movement(current) from error
        return self.vendor_identity({**movement, **changes})

    @staticmethod
    def records(model, account, party_uids):
        return (
            model.operating_company_uid == uid(account["company_uid"]),
            model.currency_uid == uid(account["currency_uid"]),
            model.state == "posted",
            model.kind == "vendor",
            model.party_uid.in_(sorted(party_uids)),
        )

    def allocations(self, payment_uid):
        query = (
            select(
                Allocation.uid.label("allocation_uid"), Allocation.invoice_uid, Allocation.amount
            )
            .where(Allocation.payment_uid == uid(payment_uid), Allocation.state == "active")
            .order_by(Allocation.uid)
        )
        items = []
        while True:
            rows = self.store.read(query.offset(len(items)).limit(100))
            items.extend(rows)
            if len(rows) < 100:
                return items

    def page(self, query, model, position, key, limit):
        after = position.get(key)
        if after == "-":
            return [], "-"
        if after:
            query = query.where(model.uid > uid(after))
        rows = self.store.read(query.order_by(model.uid).limit(limit + 1))
        return rows[:limit], rows[limit - 1]["uid"] if len(rows) > limit else "-"

    @exact
    def candidates(self, movement_uid, command):
        self.finance.require("finance.read")
        _, account, movement = self.vendor_movement(movement_uid, command)
        transaction = self.validate_movement(movement, account, command.expected_movement_version)
        context = digest(
            [
                str(self.actor),
                str(self.scope),
                str(movement_uid),
                command.model_dump(mode="json", exclude={"cursor"}),
            ]
        )
        position = decode_cursor(command.cursor, context)
        party_uid = command.party_uid
        parties, bills, payments, following = [], [], [], {}
        if party_uid:
            party = self.finance.dependencies.get("parties", party_uid)
            parties = [party]
            party_uids = self.finance.dependencies.party_uids(party_uid)
            invoice_query = select(Invoice.__table__).where(
                *self.records(Invoice, account, party_uids),
                Invoice.currency_code == transaction.currency_code,
                Invoice.total != Invoice.allocated,
            )
            bills, following["bill_after"] = self.page(
                invoice_query,
                Invoice,
                position,
                "bill_after",
                command.limit,
            )
            currency = self.finance.dependencies.get("currencies", account["currency_uid"])
            total = self.finance.quantize(
                str(abs(Decimal(movement["signed_amount"]))), currency, strict=True
            )
            payment_query = select(Payment.__table__).where(
                *self.records(Payment, account, party_uids),
                Payment.currency_code == transaction.currency_code,
                Payment.total == str(total),
                ~select(BankMovement.uid).where(BankMovement.payment_uid == Payment.uid).exists(),
            )
            payments, following["payment_after"] = self.page(
                payment_query,
                Payment,
                position,
                "payment_after",
                command.limit,
            )
            if all(value == "-" for value in following.values()):
                following = {}
        elif descriptor := command.merchant_query or transaction.counterparty_name:
            current = position.get("party_page", 0)
            page = self.finance.dependencies.collection(
                "parties",
                page_index=current,
                page_size=command.limit,
                search=descriptor,
            )
            parties = page["items"]
            if page["pageInfo"]["hasNextPage"]:
                following = {"party_page": current + 1}

        if movement["payment_uid"]:
            payment = self.finance.get("payments", movement["payment_uid"])
            payments.insert(0, payment)
        return {
            **movement_details(movement),
            "payment_uid": movement["payment_uid"],
            "candidate_parties": [
                {
                    "party_uid": row["uid"],
                    "label": row.get("display_name") or row["name"],
                    "version": row["version"],
                }
                for row in parties
            ],
            "candidate_bills": [
                {
                    "invoice_uid": row["uid"],
                    "reference": row["name"],
                    "supplier_reference": supplier_reference(row),
                    "remaining": str(Decimal(row["total"]) - Decimal(row["allocated"])),
                    **{
                        key: row[key]
                        for key in (
                            "version",
                            "party_uid",
                            "currency_code",
                            "document_date",
                            "due_date",
                        )
                    },
                }
                for row in bills
            ],
            "candidate_payments": [
                {
                    "payment_uid": row["uid"],
                    "reference": row["name"],
                    "remaining": str(Decimal(row["total"]) - Decimal(row["allocated"])),
                    "applied_allocations": self.allocations(row["uid"]),
                    **{
                        key: row[key]
                        for key in (
                            "version",
                            "party_uid",
                            "total",
                            "currency_code",
                            "document_date",
                            "external_reference",
                        )
                    },
                }
                for row in payments
            ],
            "next_cursor": encode_cursor(context, following) if following else None,
        }

    def require_automatic_match(
        self, command, account, transaction, invoices, total, movement, party_uids
    ):
        refs = {
            value.strip().casefold()
            for value in (transaction.structured_reference, transaction.end_to_end_reference)
            if value
        }
        if (
            command.payment_choice.mode != "create"
            or movement["payment_uid"]
            or len(invoices) != 1
            or not refs
            or Decimal(command.allocations[0].amount) != total
            or Decimal(invoices[0]["remaining"]) != total
            or supplier_reference(invoices[0]).strip().casefold() not in refs
        ):
            raise FinanceError(
                403,
                "review_required",
                "Automatic settlement requires one exact bill reference and full balances",
            )
        eligible = (
            select(
                Invoice.uid,
                Invoice.name,
                Invoice.snapshot,
            )
            .where(
                *self.records(Invoice, account, party_uids),
                Invoice.currency_code == transaction.currency_code,
                Invoice.total != Invoice.allocated,
            )
            .order_by(Invoice.uid)
            .limit(101)
        )
        rows = self.store.read(eligible, max_rows=101)
        matches = [row["uid"] for row in rows if supplier_reference(row).strip().casefold() in refs]
        if len(rows) > 100 or matches != [invoices[0]["uid"]]:
            raise FinanceError(
                403, "review_required", "The booking does not resolve to one eligible vendor bill"
            )

    @exact
    def settle(self, movement_uid, command):
        self.finance.require("finance.read")
        self.finance.require("finance.post")
        mapping, account, movement = self.vendor_movement(
            movement_uid, command, purpose="automatic"
        )
        # Preserve the wire fingerprint of pre-automatic connector requests.
        payload = command.model_dump(mode="json")
        for key in ("decision_fingerprint", "expected_policy_version", "alias_uid", "expected_alias_version", "proposal_fingerprint"):
            if payload.get(key) is None:
                payload.pop(key, None)
        automatic = payload.pop("automatic", False)
        if automatic:
            payload["automatic"] = True
        fingerprint = digest(["vendor-payment", str(movement_uid), payload])
        if replay := self.get_result(command.request_uid, fingerprint):
            return replay
        transaction = self.validate_movement(movement, account, command.expected_movement_version)
        if transaction.booking_date > now().date():
            raise FinanceError(422, "invalid_bank_charge", "The booked debit is future dated")
        self.finance.dependencies.get("parties", command.party_uid)
        party_uids = self.finance.dependencies.party_uids(command.party_uid)
        automatic_guards = []
        decision = None
        if automatic or self.scheduled:
            if movement["evidence"].get("origin") == "user_upload":
                raise FinanceError(409, "provider_proof_required", "Review the uploaded statement manually")
            from .recurring import verified_guards

            decision, automatic_guards = verified_guards(self, movement_uid, command)
        proposal = None
        if getattr(command, "proposal_fingerprint", None):
            from .manual_proposals import verify_confirmation

            proposal = verify_confirmation(self, movement_uid, command, automatic_guards)
        elif command.alias_uid:
            from .merchant_resolution import movement_identity

            current = movement_identity(self, account, movement, automatic_guards) or {}
            alias = current.get("merchant_alias") or {}
            if (alias.get("decision") != "verified"
                    or alias.get("alias_uid") != str(command.alias_uid)
                    or alias.get("version") != command.expected_alias_version
                    or alias.get("canonical_party_uid") != str(command.party_uid)):
                raise stale_movement(movement)
        if (
            movement["party_uid"]
            and not decision
            and uid(movement["party_uid"]) not in party_uids
            and (self.binding is not None or movement["payment_uid"])
        ):
            raise stale_movement(movement)
        currency = self.finance.dependencies.get("currencies", account["currency_uid"])
        total = self.finance.quantize(
            str(abs(Decimal(movement["signed_amount"]))), currency, strict=True
        )
        choice = command.payment_choice
        new_payment = choice.mode == "create"
        if new_payment:
            if movement["payment_uid"]:
                raise stale_movement(movement)
            payment_uid = uuid4()
            allocated, payment_version = Decimal("0").quantize(total), 1
        else:
            payment_uid = choice.payment_uid
            payment = self.finance.get("payments", payment_uid)
            if (
                payment["version"] != choice.expected_payment_version
                or payment["state"] != "posted"
                or payment["kind"] != "vendor"
                or uid(payment["party_uid"]) not in party_uids
                or uid(payment["operating_company_uid"]) != uid(account["company_uid"])
                or uid(payment["currency_uid"]) != uid(account["currency_uid"])
                or payment["currency_code"] != transaction.currency_code
                or Decimal(payment["total"]) != total
                or (movement["payment_uid"] and uid(movement["payment_uid"]) != payment_uid)
                or self.one(
                    select(BankMovement.uid).where(
                        BankMovement.payment_uid == payment_uid,
                        BankMovement.uid != movement_uid,
                    )
                )
            ):
                raise stale_movement(movement)
            allocated = Decimal(payment["allocated"])
            if not command.allocations and not self.allocations(payment_uid):
                raise FinanceError(
                    422, "allocation_required", "Select a payment with existing allocations"
                )
            payment_version = payment["version"] + bool(command.allocations)

        invoice_steps, allocation_steps, allocation_uids, invoices = [], [], [], []
        for item in sorted(command.allocations, key=lambda entry: str(entry.invoice_uid)):
            invoice = self.finance.get("invoices", item.invoice_uid)
            if (
                invoice["version"] != item.expected_version
                or invoice["state"] != "posted"
                or invoice["kind"] != "vendor"
                or uid(invoice["party_uid"]) not in party_uids
                or uid(invoice["operating_company_uid"]) != uid(account["company_uid"])
                or uid(invoice["currency_uid"]) != uid(account["currency_uid"])
                or invoice["currency_code"] != transaction.currency_code
            ):
                raise stale_movement(movement)
            amount = self.finance.quantize(item.amount, invoice["snapshot"], strict=True)
            allocated += amount
            if amount <= 0 or amount > Decimal(invoice["remaining"]) or allocated > total:
                raise stale_movement(movement)
            key = uuid4()
            allocation_uids.append(str(key))
            invoices.append(invoice)
            invoice_steps.append(
                self.finance.guard(
                    "invoices",
                    invoice,
                    invoice["version"],
                    {"allocated": str(Decimal(invoice["allocated"]) + amount)},
                )
            )
            allocation_steps.extend(
                [
                    insert(Allocation).values(
                        uid=key,
                        invoice_uid=item.invoice_uid,
                        payment_uid=payment_uid,
                        amount=str(amount),
                        state="active",
                        created_by_uid=self.actor,
                        created_at=now(),
                        reversed_at=None,
                    ),
                    self.finance.audit(
                        "invoices",
                        item.invoice_uid,
                        "allocate",
                        invoice["version"] + 1,
                        ["allocated"],
                    ),
                ]
            )

        if decision:
            if Decimal(command.allocations[0].amount) != total or Decimal(invoices[0]["remaining"]) != total:
                raise stale_movement(movement)
            if decision["mode"] == "reference":
                self.require_automatic_match(
                    command, account, transaction, invoices, total, movement, party_uids
                )
        steps = []
        if mapping is not None:
            steps.extend(self.policy_steps(command.scope, mapping, purpose="automatic"))
        steps.append(self.account_guard(account))
        steps.extend(automatic_guards)
        steps.extend(invoice_steps)
        if new_payment:
            values, _ = self.finance.prepare(
                "payments",
                {
                    "name": "BANK-" + payment_uid.hex.upper(),
                    "kind": "vendor",
                    "party_uid": command.party_uid,
                    "operating_company_uid": uid(account["company_uid"]),
                    "currency_uid": uid(account["currency_uid"]),
                    "document_date": transaction.booking_date,
                    "amount": str(total),
                    "external_reference": transaction.structured_reference
                    or transaction.end_to_end_reference
                    or "",
                    "notes": "",
                },
                payment_uid,
            )
            stamp = now()
            values.update(
                uid=payment_uid,
                state="posted",
                allocated=str(allocated),
                version=payment_version,
                created_at=stamp,
                updated_at=stamp,
                posted_at=stamp,
                void_reason="",
                created_by_uid=self.actor,
                updated_by_uid=self.actor,
            )
            steps.extend(
                [
                    insert(Payment).values(**values),
                    *self.finance.posting_steps("payments", values, "post", bank=account["uid"]),
                    self.finance.audit(
                        "payments",
                        payment_uid,
                        "bank-vendor-payment",
                        payment_version,
                        values.keys(),
                    ),
                ]
            )
        elif command.allocations:
            steps.extend(
                [
                    self.finance.guard(
                        "payments", payment, payment["version"], {"allocated": str(allocated)}
                    ),
                    self.finance.audit(
                        "payments", payment_uid, "allocate", payment_version, ["allocated"]
                    ),
                ]
            )
        else:
            steps.append(
                one_guard(
                    select(Payment.uid)
                    .where(
                        Payment.uid == payment_uid,
                        Payment.version == payment["version"],
                    )
                    .with_for_update(),
                    "bank_payment_version",
                )
            )
        remainder = total - allocated
        version = movement["version"] + 1
        movement_changes = {
            "party_uid": (uid(movement["party_uid"]) if movement["party_uid"] else None)
            if (decision or proposal or command.alias_uid) else command.party_uid,
            "payment_uid": payment_uid,
            "state": "reconciled" if remainder == 0 else "unmatched",
            "version": version,
        }
        result = {
            "movement_uid": str(movement_uid),
            "movement_version": version,
            "payment_uid": str(payment_uid),
            "payment_version": payment_version,
            "allocation_uids": allocation_uids,
            "unallocated_amount": str(remainder),
        }
        if proposal:
            result["manual_proposal"] = {
                "status": "confirmed",
                "proposal_fingerprint": proposal["proposal_fingerprint"],
                "invoice_uid": proposal["invoice_uid"],
                "invoice_version": proposal["invoice_version"] + 1,
                "alias_uid": proposal["alias_uid"],
                "alias_version": proposal["alias_version"],
                "amount": proposal["amount"],
                "currency_code": proposal["currency_code"],
                "payment_choice": proposal["payment_choice"],
            }
        if decision:
            result["decision"] = {key: decision[key] for key in (
                "mode", "decision_fingerprint", "policy_version", "evidence_version", "reason"
            )}
        try:
            return self.finalize(
                command.request_uid,
                fingerprint,
                [
                    *steps,
                    *allocation_steps,
                    self.movement_guard(movement, **movement_changes),
                    self.finance.audit(
                        "bank-movements",
                        movement_uid,
                        "settle-bank-charge",
                        version,
                        movement_changes,
                    ),
                ],
                result,
            )
        except FinanceError as error:
            if error.code not in {"conflict", "constraint_conflict"}:
                raise
            _, _, current = self.vendor_movement(movement_uid, command, purpose="automatic")
            if replay := self.get_result(command.request_uid, fingerprint):
                return replay
            raise stale_movement(current) from error
