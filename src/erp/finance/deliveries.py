"""An admitted file is a delivery. A Finance target can have many deliveries."""

import json
from decimal import Decimal
from uuid import uuid5

from erp_mail_contracts import ImportCommand
from pydantic import ValidationError
from sqlalchemy import func, or_, select

from metatables.compiled_sql.v1 import GuardedStatement
from src.erp.base.metatables import Currency, OperatingCompany, Party

from .collection_methods import imported_bill_name, plan_import_method
from .decisions import Journal, fingerprint, policy_key, require, uid
from .delivery_contracts import DeliveryPage, DeliveryReceipt
from .employee_expense_import import active_reference, import_expense, verified_supplier
from .employee_expenses import EmployeeExpenses
from .errors import FinanceError
from .evidence_history import latest
from .invoice_files import InvoiceFiles, OriginalInvoice
from .mail_import import BillImport, invoice_terms_match
from .metatables import EmployeeExpense, FinanceDecision, Invoice
from .schemas import InvoiceCreate

KIND = "document_delivery"
OPEN = ("review", "deferred")


def target_guard(kind, row):
    model = Invoice if kind == "invoice" else EmployeeExpense
    return GuardedStatement(
        select(model.uid)
        .where(model.uid == uid(row["uid"]), model.version == row["version"])
        .with_for_update(),
        expect_rows=1,
        label="document_target_version",
    )


class Deliveries:
    def __init__(self, finance, scope, guards=lambda: (), people=None):
        self.finance = finance
        self.scope = uid(scope)
        self.store = finance.store
        self.base = finance.dependencies.base
        self.guards = guards
        self.people = people
        self.files = InvoiceFiles(finance, scope=scope)
        self.bills = BillImport(finance, self.base, scope, guards)

    def private_legacy_data(self, data, key):
        from .document_media import store_private

        metadata = data.copy()
        private = {
            field: metadata.pop(field)
            for field in ("reference", "draft", "candidates", "reason", "distinct_reference")
            if field in metadata
        }
        metadata["legacy_private_ref"] = store_private(self.files, key, json.dumps(private).encode())
        return metadata

    def legacy_data(self, data):
        if ref := data.get("legacy_private_ref"):
            return {**data, **json.loads(self.files.read_bytes(ref)[1])}
        return data

    def project(self, row, *, connector=False):
        data = self.legacy_data(row["decision"])
        visible = {k: v for k, v in data.items() if k in DeliveryReceipt.model_fields}
        if not connector:
            visible.pop("original_sha256", None)
        if connector or "finance.write" not in self.finance.capabilities:
            visible["actions"] = []
        return DeliveryReceipt(
            **visible,
            receipt_uid=row["subject_uid"],
            version=row["version"],
            occurred_at=row["occurred_at"],
        )

    def operation(self, request_uid, *, source=None, installation=None):
        self.finance.require("finance.read")
        event = FinanceDecision
        rows = self.store.read(
            select(event.__table__).where(
                event.environment_uid == self.scope,
                event.kind.in_([KIND, "document_retry"]),
                event.uid == uid(request_uid),
                event.actor_uid == self.finance.actor_uid,
            )
        )
        row = rows[0] if rows else None
        if not row or (
            source
            and (
                row["decision"]["source"] != source
                or row["decision"]["installation_uid"] != str(installation)
                or row["decision"]["owner_uid"] != str(self.finance.actor_uid)
            )
        ):
            raise FinanceError(404, "receipt_unavailable", "This receipt is unavailable")
        if source:
            stream = Journal(self.finance, self.scope, KIND, row["subject_uid"])
            row = stream.rows[0]
            if descriptor := row["decision"].get("descriptor"):
                self.files.read_bytes(descriptor)
        return self.project(row, connector=bool(source))

    def history(
        self, *, target_kind=None, target_uid=None, review=False, company=None, page_index=0
    ):
        self.finance.require("finance.read")
        doc = FinanceDecision.decision
        if review and not (target_kind or target_uid):
            filters = [doc["status"].as_string().in_(OPEN)]
        elif not review and target_kind and target_uid:
            self.target(target_kind, target_uid)
            filters = [
                doc["target_kind"].as_string() == target_kind,
                doc["target_uid"].as_string() == str(target_uid),
            ]
        else:
            raise FinanceError(422, "invalid_query", "Select one target or the review queue")
        if company:
            filters.append(doc["operating_company_uid"].as_string() == str(company))
        rows = latest(self.store, self.scope, KIND, *filters, page_index=page_index)
        return DeliveryPage(
            items=[self.project(row) for row in rows[:25]],
            page_index=page_index,
            has_next=len(rows) > 25,
        )

    def target(self, kind, key):
        if kind == "invoice":
            row = self.finance.get("invoices", key)
            require(row["kind"] == "vendor", "vendor_required")
            return row
        return EmployeeExpenses(self.finance, scope=self.scope)._row(key)

    def descriptor(self, kind, row):
        if kind == "invoice":
            return self.files.active_document(row, self.files.original_uid(row["uid"]))
        return row["original_document"]

    def targets(self, company, supplier, reference):
        if not (supplier and reference):
            return []
        group = self.base.party_uid_group(supplier)
        invoices = self.store.read(
            select(Invoice.uid)
            .where(
                Invoice.operating_company_uid == company,
                Invoice.kind == "vendor",
                Invoice.party_uid.in_(group),
                or_(
                    func.lower(Invoice.snapshot["supplier_reference"].as_string())
                    == reference.lower(),
                    func.lower(Invoice.name) == reference.lower(),
                    Invoice.name.in_(
                        [imported_bill_name(self.scope, company, k, reference) for k in group]
                    ),
                ),
            )
            .limit(10)
        )
        expenses = self.store.read(
            select(EmployeeExpense.uid)
            .where(
                EmployeeExpense.operating_company_uid == company,
                EmployeeExpense.supplier_uid.in_(group),
                func.lower(EmployeeExpense.supplier_reference) == reference.lower(),
            )
            .limit(10)
        )
        return [
            (kind, self.target(kind, row["uid"]))
            for kind, rows in (("invoice", invoices), ("expense", expenses))
            for row in rows
        ]

    def admit(self, command):
        self.finance.require("finance.read")
        self.finance.require("finance.write")
        self.base.require("base.read")
        require(self.store.data_source_uid == self.base.store.data_source_uid, "source_mismatch")
        if command.actor_uid != self.finance.actor_uid:
            raise FinanceError(403, "actor_mismatch", "Verify the submitting person")
        original = (
            OriginalInvoice.from_upload(command.invoice_file) if command.invoice_file else None
        )
        require(not original or original.digest == command.original_sha256, "original_mismatch")
        receipt = policy_key(
            self.scope,
            KIND,
            command.actor_uid,
            command.installation_uid,
            command.source,
            command.event_uid,
        )
        digest = fingerprint(command.model_dump(mode="json"))
        for attempt in range(3):
            try:
                return self.admit_once(command, original, receipt, digest)
            except FinanceError as error:
                if attempt == 2 or error.code not in {
                    "constraint_conflict",
                    "conflict",
                    "document_claim_changed",
                }:
                    raise

    def admit_once(self, command, original, receipt, digest):
        stream = Journal(self.finance, self.scope, KIND, receipt)
        previous = stream.current
        identity = fingerprint(
            command.model_dump(
                mode="json",
                exclude={"request_uid", "execute", "invoice_file", "binding_generation"},
            )
        )
        if previous:
            require(previous["identity"] == identity, "delivery_conflict")
            rows = self.store.read(
                select(FinanceDecision.__table__).where(FinanceDecision.uid == command.request_uid)
            )
            if rows:
                require(rows[0]["request_digest"] == digest, "request_conflict")
                return self.operation(
                    command.request_uid,
                    source=command.source,
                    installation=command.installation_uid,
                )
            if previous["status"] != "pending_original" or not original:
                if command.execute:
                    retry = Journal(self.finance, self.scope, "document_retry", receipt)
                    self.finance.transact(
                        [
                            *self.guards(),
                            stream.guard(),
                            retry.append(command.request_uid, digest, previous),
                        ]
                    )
                return self.project(stream.rows[0], connector=True)

        company_uid = command.default_operating_company_uid
        company = self.finance.dependencies.get("operating-companies", company_uid)
        currency = self.finance.dependencies.get("currencies", company["currency_uid"])
        facts = command.assertion.source_facts
        record = command.assertion.record
        supplier = verified_supplier(self.base, facts.supplier)
        supplier_uid = uid(supplier["uid"]) if supplier else None
        reference = facts.invoice_number
        data = dict(
            identity=identity,
            installation_uid=str(command.installation_uid),
            owner_uid=str(command.actor_uid),
            source=command.source,
            reference=reference,
            operating_company_uid=str(company_uid),
            operating_company_display_name=company["display_name"],
            segment=command.segment,
            original_sha256=command.original_sha256,
            supplier_uid=str(supplier_uid) if supplier else None,
            original_confirmed=False,
            status="pending_original",
        )
        guards = [
            active_reference(OperatingCompany, company, "document_company"),
            active_reference(Currency, currency, "document_currency"),
        ]
        if supplier:
            guards.append(active_reference(Party, supplier, "document_supplier"))
        if original and command.execute and self.store.local_only:
            from .document_matching import serialize_company

            guards.extend(serialize_company(self, company_uid, command.request_uid, digest))

        def save(steps=()):
            metadata = data
            if self.store.local_only and data["status"] in (*OPEN, "pending_original"):
                metadata = self.private_legacy_data(data, command.request_uid)
            return [
                *self.guards(),
                *guards,
                stream.guard(),
                *steps,
                stream.append(command.request_uid, digest, metadata),
            ]

        def confirm(steps=()):
            if not command.execute:
                return DeliveryReceipt(
                    **{
                        **{k: v for k, v in data.items() if k in DeliveryReceipt.model_fields},
                        "status": "ready"
                        if data["status"] in ("created", "existing")
                        else data["status"],
                        "original_confirmed": False,
                        "actions": [],
                    },
                    receipt_uid=receipt,
                    version=stream.version,
                )
            self.finance.transact(save(steps))
            return self.operation(
                command.request_uid, source=command.source, installation=command.installation_uid
            )

        if not original:
            return confirm()
        buyers = self.bills.buyer_companies(facts.buyer_name)
        kind = "invoice" if len(buyers) == 1 else "expense"
        differences = []
        if (
            not facts.buyer_name
            or len(buyers) > 1
            or (buyers and buyers[0]["uid"] != str(company_uid))
        ):
            differences.append("buyer")
        if not supplier:
            differences.append("supplier")
        if not reference:
            differences.append("reference")
        if facts.currency_code != currency["code"]:
            differences.append("currency")
        if facts.purchase_order:
            differences.append("purchase_order")
        if not record.document_date or not facts.printed_total or Decimal(facts.printed_total) <= 0:
            differences.append("terms")

        inputs = record.model_dump(mode="json", exclude_none=True, exclude={"collection_method"})
        targets = self.targets(company_uid, supplier_uid, reference)
        if not targets and self.store.local_only:
            doc = FinanceDecision.decision
            if self.store.read(select(FinanceDecision.uid).where(
                FinanceDecision.environment_uid == self.scope,
                FinanceDecision.kind == "document_delivery_v2",
                doc["operating_company_uid"].as_string() == str(company_uid),
                doc["original_sha256"].as_string() == original.digest,
                doc["original_confirmed"].as_boolean().is_(True),
            ).limit(1)):
                differences.append("original")
        if kind == "expense":
            # The expense record itself does not contain line tax or segment metadata.
            data["terms_digest"] = fingerprint(inputs)
        if kind == "invoice" and not differences:
            try:
                lines = record.lines or []
                if not lines or any(
                    line.tax_rate is None
                    or (
                        line.line_amount is None
                        and (line.quantity is None or line.unit_price is None)
                    )
                    for line in lines
                ):
                    raise ValueError
                payload = InvoiceCreate(
                    name=imported_bill_name(self.scope, company_uid, supplier_uid, reference),
                    kind="vendor",
                    party_uid=supplier_uid,
                    operating_company_uid=company_uid,
                    currency_uid=currency["uid"],
                    request_uid=receipt,
                    **inputs,
                )
                prepared, _ = self.finance.prepare(
                    "invoices", payload.model_dump(exclude={"request_uid"}), receipt
                )
                if Decimal(prepared["total"]) != Decimal(facts.printed_total):
                    raise ValueError
                data["draft"] = payload.model_dump(mode="json", exclude={"request_uid"})
            except FinanceError as exc:
                if exc.code != "precision":
                    raise
                differences.append("terms")
            except (ValidationError, ValueError):
                differences.append("terms")
        if len(targets) > 1:
            differences.extend(["multiple_targets", "historical_duplicate"])
        candidates = []
        for target_kind, row in targets:
            if target_kind != kind:
                differences.append("document_kind")
                continue
            if row["state"] == "void" or row["currency_code"] != facts.currency_code:
                differences.append("terms")
                continue
            descriptor = self.descriptor(kind, row)
            if not descriptor or descriptor["sha256"] != original.digest:
                differences.append("original")
            elif self.files.read_bytes(descriptor)[1] != original.content:
                differences.append("original")
            if kind == "invoice":
                if row["snapshot"].get("document_segment", 1) != command.segment:
                    differences.append("segment")
                if not invoice_terms_match(row, inputs, facts.printed_total):
                    differences.append("terms")
                if (row["snapshot"].get("supplier_reference") or row["name"]) != reference:
                    differences.append("reference")
            else:
                prior = self.store.read(
                    select(FinanceDecision.decision)
                    .where(
                        FinanceDecision.environment_uid == self.scope,
                        FinanceDecision.kind == KIND,
                        FinanceDecision.decision["target_uid"].as_string() == row["uid"],
                        FinanceDecision.decision["status"].as_string() == "created",
                    )
                    .limit(1)
                )
                saved = prior[0]["decision"] if prior else {}
                if saved.get("segment", 1) != command.segment:
                    differences.append("segment")
                if (
                    saved.get("terms_digest") != data["terms_digest"]
                    or row["printed_buyer"] != facts.buyer_name
                    or row["document_date"] != str(record.document_date)
                    or not row["total"]
                    or not facts.printed_total
                    or Decimal(row["total"]) != Decimal(facts.printed_total)
                ):
                    differences.append("terms")
            candidates.append(
                dict(
                    target_kind=kind,
                    target_uid=row["uid"],
                    version=row["version"],
                    display_name=f"{reference} · {row['document_date']} · {row['total']} {row['currency_code']}",
                )
            )
        if differences:
            data.update(
                status="review",
                differences=sorted(set(differences)),
                candidates=candidates,
                actions=["defer"],
            )
            if candidates and not set(differences).intersection(
                {"buyer", "purchase_order", "reference"}
            ):
                data["actions"].append("link")
            if data.get("draft"):
                data["actions"].append("separate")
            if command.execute:
                descriptor = self.files.stage(receipt, original)
                self.files.read_bytes(descriptor)
                data.update(descriptor=descriptor, original_confirmed=True)
            return confirm()

        if targets:
            _, row = targets[0]
            data.update(
                status="existing",
                target_kind=kind,
                target_uid=row["uid"],
                target_version=row["version"],
                descriptor=descriptor,
                original_confirmed=True,
            )
            return confirm([target_guard(kind, row)])

        # A unique first write for a reference serializes collisions across mailboxes,
        # different bytes and both possible business destinations.
        claim = self.reserve(guards, company_uid, supplier_uid, reference, receipt, identity)
        data.update(status="created", target_kind=kind)
        if not command.execute:
            return confirm()
        plan = ImportCommand(
            **command.model_dump(
                exclude={
                    "contract",
                    "request_uid",
                    "source",
                    "segment",
                    "original_sha256",
                    "event_uid",
                }
            ),
            event_uid=receipt,
        )
        if kind == "expense":

            def expense_steps(row, created):
                data.update(
                    target_uid=row["uid"],
                    target_version=row["version"],
                    status="created" if created else "existing",
                    descriptor=row["original_document"],
                    original_confirmed=True,
                )
                return save()

            import_expense(
                self.finance,
                self.base,
                self.scope,
                plan,
                company,
                original,
                lambda: (),
                self.people,
                receipt_steps=expense_steps,
            )
            return self.operation(
                command.request_uid, source=command.source, installation=command.installation_uid
            )
        data["descriptor"] = self.files.stage(claim.subject, original)
        self.files.read_bytes(data["descriptor"])
        steps = self.draft(data, receipt, reference, command=plan, original=original)
        return confirm(steps)

    def reserve(self, steps, company, supplier, reference, receipt, identity):
        claim = Journal(
            self.finance,
            self.scope,
            "document_claim",
            policy_key(self.scope, company, supplier, reference.casefold()),
        )
        require(not claim.version, "document_claim_changed")
        steps.extend(
            [
                claim.guard(),
                claim.append(uuid5(receipt, "claim"), identity, {"receipt_uid": str(receipt)}),
            ]
        )
        return claim

    def draft(self, data, receipt, reference, *, command=None, original=None):
        payload = data["draft"].copy()
        payload["name"] = imported_bill_name(
            self.scope, data["operating_company_uid"], data["supplier_uid"], reference
        )
        planned_lines = []
        key, steps, values = self.finance.plan_save(
            "invoices", payload, request_uid=receipt, supplier_reference=reference,
            planned_lines=planned_lines,
        )
        values["snapshot"]["document_segment"] = data["segment"]
        values["snapshot"]["document_source"] = data["source"]
        steps.extend(
            self.files.link_steps(
                {
                    "uid": str(key), "version": 1, "state": "draft",
                    "operating_company_uid": data["operating_company_uid"],
                }, data["descriptor"]
            )
        )
        if command and data["source"] == "inbox":
            from .import_posting import plan_import

            steps.extend(
                plan_import_method(
                    self.bills,
                    command,
                    original,
                    key,
                    data["operating_company_uid"],
                    data["supplier_uid"],
                )
            )
            steps.extend(
                plan_import(
                    self.bills,
                    command,
                    values,
                    original,
                    data["descriptor"],
                    InvoiceCreate(request_uid=receipt, **payload),
                    known_supplier=True,
                    planned_lines=planned_lines,
                )
            )
        posted = values["snapshot"].get("import_posting", {}).get("reason") == "approved"
        data.update(
            target_kind="invoice",
            target_uid=str(key),
            target_version=3 if posted else 2,
            original_confirmed=True,
        )
        return steps

    def decide(self, receipt, command, *, via_v2=False):
        self.finance.require("finance.read")
        self.finance.require("finance.write")
        stream = Journal(self.finance, self.scope, KIND, receipt)
        values = command.model_dump(mode="json")
        digest = fingerprint(["decision", receipt, values] if via_v2 else values)
        if stream.replay(command.request_uid, digest):
            return self.operation(command.request_uid)
        data = self.legacy_data(stream.current).copy()
        require(
            stream.version == command.expected_version and data.get("status") in OPEN,
            "stale_version",
        )
        require(command.action in data["actions"], "decision_unavailable")
        steps = [stream.guard()]
        if command.action == "defer":
            data.update(status="deferred")
        else:
            self.files.read_bytes(data["descriptor"])
            company = uid(data["operating_company_uid"])
            supplier = uid(data["supplier_uid"])
            for model, resource, key in (
                (OperatingCompany, "operating-companies", company),
                (Party, "parties", supplier),
            ):
                row = self.finance.dependencies.get(resource, key)
                require(uid(row["uid"]) == key, "stale_version")
                steps.append(active_reference(model, row, "review_reference"))
            if command.action == "link":
                target = self.target(command.target_kind, command.target_uid)
                require(
                    any(
                        c["target_uid"] == str(command.target_uid)
                        and c["target_kind"] == command.target_kind
                        and c["version"] == command.expected_target_version == target["version"]
                        for c in data["candidates"]
                    ),
                    "stale_version",
                )
                require(target["operating_company_uid"] == str(company), "company_mismatch")
                steps.append(target_guard(command.target_kind, target))
                if command.target_kind == "invoice" and not target["invoice_file"]:
                    steps.extend(self.files.link_steps(target, data["descriptor"]))
                    target["version"] += 1
                data.update(
                    status="linked",
                    target_kind=command.target_kind,
                    target_uid=target["uid"],
                    target_version=target["version"],
                )
            else:
                reference = command.distinct_reference
                require(
                    reference.casefold() != data["reference"].casefold()
                    and not self.targets(company, supplier, reference),
                    "reference_in_use",
                )
                self.reserve(steps, company, supplier, reference, receipt, digest)
                steps.extend(self.draft(data, receipt, reference))
                data.update(status="separate", distinct_reference=reference)
            data.update(actions=[], candidates=[])
        data["reason"] = command.reason
        if via_v2 or "legacy_private_ref" in data:
            data = self.private_legacy_data(data, command.request_uid)
            data["operation"] = "decision" if via_v2 else "legacy_decision"
        steps.append(stream.append(command.request_uid, digest, data))
        try:
            self.finance.transact(steps)
        except FinanceError as exc:
            if exc.status != 409 or not stream.replay(command.request_uid, digest):
                raise
        return self.operation(command.request_uid)
