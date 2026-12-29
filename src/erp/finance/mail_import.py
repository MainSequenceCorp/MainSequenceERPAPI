"""Resolve an independent supplier bill and its Directory dependencies before any write."""

from decimal import Decimal
from uuid import UUID

from erp_mail_contracts import Choice, ImportCommand, ImportResult, Issue, ObjectDecision
from pydantic import ValidationError
from sqlalchemy import func, or_, select

from metatables.compiled_sql.v1 import GuardedStatement
from src.erp.base.metatables import Currency, OperatingCompany, Party
from src.erp.base.party_references import MERGES, alternate_names, canonical_party_uid
from src.erp.finance.collection_methods import imported_bill_name, plan_import_method
from src.erp.finance.errors import FinanceError
from src.erp.finance.invoice_files import InvoiceFiles, OriginalInvoice
from src.erp.finance.metatables import EmployeeExpenseSource, Invoice
from src.erp.finance.schemas import InvoiceCreate


def distinct(rows, uid):
    return next((row for row in rows if str(row["uid"]) == str(uid)), None)


def invoice_terms_match(row, fields, printed_total):
    if printed_total is not None and Decimal(row["total"]) != Decimal(printed_total):
        return False
    for key in ("document_date", "due_date"):
        if fields.get(key) is not None and str(row[key]) != str(fields[key]):
            return False
    lines = fields.get("lines")
    if lines:
        if len(row["lines"]) != len(lines):
            return False
        for saved, line in zip(row["lines"], lines):
            if line.get("description") is not None and saved["description"] != line["description"]:
                return False
            if line.get("amount_basis") is not None and saved.get("amount_basis") != line["amount_basis"]:
                return False
            for key in ("quantity", "unit_price", "discount", "tax_rate", "line_amount"):
                if line.get(key) is not None and (
                    saved.get(key) is None or Decimal(saved[key]) != Decimal(line[key])
                ):
                    return False
    return True


class BillImport:
    def __init__(
        self, finance, base, scope, policy_guards, purchasing=None, *,
        expense_guards=None, people=None, review_origin=None,
    ):
        self.finance, self.base = finance, base
        self.purchasing = purchasing
        self.scope, self.policy_guards = scope, policy_guards
        self.expense_guards = expense_guards or policy_guards
        self.people = people
        self.review_origin = review_origin

    def buyer_companies(self, buyer):
        if not buyer:
            return []
        return self.base.store.read(
            select(OperatingCompany.__table__)
            .join(Party, Party.uid == canonical_party_uid(OperatingCompany.party_uid))
            .where(
                OperatingCompany.archived_at.is_(None),
                Party.archived_at.is_(None),
                or_(
                    func.lower(OperatingCompany.name) == buyer.lower(),
                    func.lower(Party.name) == buyer.lower(),
                    alternate_names(Party.__table__)
                    .where(func.lower(MERGES.c.previous_name) == buyer.lower())
                    .exists(),
                ),
            )
            .limit(101),
            max_rows=101,
        )

    def rows(self, model, predicate):
        return self.base.store.read(
            select(model.__table__).where(predicate).limit(101), max_rows=101
        )

    def run(self, command: ImportCommand):
        receipt_uid = command.answers.get("expense.original_uid")
        if receipt_uid is not None and (
            command.assertion.classification != "finance.vendor_bill"
            or command.default_operating_company_uid is None
            or command.invoice_file is None
        ):
            raise FinanceError(409, "expense_source_conflict", "Verify the original expense receipt.")
        if command.assertion.classification == "finance.customer_invoice":
            return self.reconcile_sent(command)
        self.finance.require("finance.write")
        self.base.require("base.read")
        if self.base.store.data_source_uid != self.finance.store.data_source_uid:
            raise FinanceError(
                503, "source_mismatch", "Directory and Finance must share a governed data source"
            )
        files = InvoiceFiles(self.finance, scope=self.scope)
        original = (
            OriginalInvoice.from_upload(command.invoice_file) if command.invoice_file else None
        )
        from .mail_receipts import receipt

        prior = receipt(self, command, files, original)
        if prior is not None:
            return prior
        event = command.assertion
        answers = command.answers
        facts = event.source_facts
        default_company_uid = command.default_operating_company_uid
        if default_company_uid is not None:
            from src.erp.finance.employee_expense_import import (
                expense_company,
                expense_result,
                import_expense,
            )
            from src.erp.finance.employee_expenses import EmployeeExpenses

            if original is not None:
                replay = EmployeeExpenses(self.finance, scope=self.scope).replay(
                    command.event_uid, default_company_uid, original,
                    execute=command.execute, guards=self.expense_guards, receipt_uid=receipt_uid,
                )
                if replay:
                    if replay.get("missing_original"):
                        return ImportResult(status="ready", objects={
                            "expense": ObjectDecision(
                                label="Restore expense original", candidate_path="/record",
                                action="match", uid=UUID(replay["uid"]),
                            ),
                        })
                    return expense_result(command, replay)

            if (
                original is not None
                and not command.answers
                and not event.record.model_dump(exclude_none=True)
                and not facts.model_dump(exclude_none=True)
            ):
                raise FinanceError(409, "receipt_not_found", "No receipt matches this event")
            default_company = expense_company(self.base, default_company_uid)
            printed_matches = self.buyer_companies(facts.buyer_name)
            existing_invoice = self.finance.store.read(
                select(Invoice.uid).where(Invoice.uid == command.event_uid)
            )
            if len(printed_matches) != 1 and not existing_invoice:
                return import_expense(
                    self.finance, self.base, self.scope, command, default_company, original,
                    self.expense_guards, self.people,
                )
            # The invoice's evidenced buyer controls Company routing. The default supplies
            # an expense owner when that lookup cannot identify exactly one company.
            answers = {k: v for k, v in answers.items() if k not in {"bill.buyer", "bill.company_match"}}
        else:
            printed_matches = None
        issues = []

        def need(path, question, choices=()):
            issues.append(Issue(path=path, question=question, choices=list(choices)))

        def value(path, original, question):
            chosen = answers.get(path, original)
            if chosen is None or chosen == "":
                need(path, question)
                return None
            return chosen

        observed_supplier = facts.supplier.model_dump(exclude_none=True) if facts.supplier else {}
        if tax := observed_supplier.pop("tax_identifier", None):
            observed_supplier["identity"] = {"tax_identifier": tax}
        buyer = value("bill.buyer", facts.buyer_name, "Which operating company was billed?")
        currency_code = value(
            "bill.currency", facts.currency_code, "What currency is the invoice in?"
        )
        number = value(
            "bill.reference", facts.invoice_number, "What is the supplier’s invoice number?"
        )
        fields = event.record.model_dump(exclude_none=True, exclude={"collection_method"})
        fields["document_date"] = value(
            "bill.document_date", fields.get("document_date"), "What is the invoice date?"
        )
        if due_date := answers.get("bill.due_date", "").strip():
            fields["due_date"] = due_date
        lines = fields.get("lines") or []
        if "bill.lines" in answers:
            try:
                from pydantic import TypeAdapter

                from src.erp.finance.schemas import LineInput

                supplied = TypeAdapter(list[LineInput]).validate_json(answers["bill.lines"])
                if not 1 <= len(supplied) <= 100:
                    raise ValueError
                lines = fields["lines"] = [line.model_dump(exclude_unset=True) for line in supplied]
            except ValueError:
                lines = []
        if not lines:
            need(
                "bill.lines",
                "Supply the itemized invoice lines as a JSON array with description and either priced terms or a printed amount, basis and tax rate.",
            )
        has_amount = any(line.get("line_amount") is not None for line in lines)
        if has_amount and facts.printed_total is None:
            need("bill.lines", "Verify the printed invoice total before using line amounts.")
        if has_amount and facts.purchase_order:
            need("bill.lines", "Verify priced terms against the purchase order before importing.")
        for index, line in enumerate(lines):
            required = ("description", "quantity", "unit_price")
            if line.get("line_amount") is not None:
                required = ("description", "amount_basis", "tax_rate")
                if line.get("unit_price") is not None:
                    need("bill.lines", "Confirm one pricing basis per line before importing.")
            for field in required:
                line[field] = value(
                    f"bill.lines.{index}.{field}",
                    line.get(field),
                    f"What is the {field.replace('_', ' ')} for line {index + 1}?",
                )

        printed_total = facts.printed_total
        from src.erp.base.mail_import import plan_party

        supplier_plan = plan_party(
            self.base, self.scope, "supplier", "/source_facts/supplier", observed_supplier, answers
        )
        issues.extend(supplier_plan.issues)
        supplier = supplier_plan.row
        new_party = supplier_plan.decision.action == "create"
        if new_party:
            # Unknown printed sellers require a Directory decision before first creation.
            need("supplier.match","Resolve the unverified issuer in Business Directory before importing this bill.")
            supplier_plan.decision.action=None
            supplier_plan.decision.uid=None
            supplier=None
        company = None
        currency = None
        if buyer:
            rows = printed_matches if printed_matches is not None else self.buyer_companies(buyer)
            company = (
                distinct(rows, answers.get("bill.company_match"))
                if "bill.company_match" in answers
                else (rows[0] if len(rows) == 1 else None)
            )
            if not company:
                if rows:
                    need(
                        "bill.company_match",
                        "Which active operating company was billed?",
                        [Choice(value=r["uid"], label=r["name"]) for r in rows],
                    )
                else:
                    need("bill.buyer", "Enter the registered name of the billed operating company.")
        if currency_code:
            rows = self.rows(
                Currency, (Currency.code == currency_code.upper()) & Currency.archived_at.is_(None)
            )
            currency = rows[0] if rows else None
            if not currency or (company and str(currency["uid"]) != str(company["currency_uid"])):
                need("bill.currency", "Which supported operating-company currency is evidenced?")
        order = None
        purchasing = None
        if facts.purchase_order:
            if not self.purchasing:
                raise FinanceError(
                    503, "purchasing_unavailable", "The Purchasing bill command is unavailable"
                )
            from src.erp.purchasing.metatables import Order

            purchasing = self.purchasing()
            purchasing.require("purchasing.read")
            purchasing.same_source(self.finance)
            reference = answers.get("bill.purchase_order", facts.purchase_order)
            rows = purchasing.store.read(
                select(Order.uid).where(func.lower(Order.name) == reference.casefold()).limit(2)
            )
            if len(rows) == 1:
                order = purchasing.get(rows[0]["uid"])
            if (
                not order
                or (supplier and str(order["supplier_uid"]) != str(supplier["uid"]))
                or (company and str(order["operating_company_uid"]) != str(company["uid"]))
                or (currency and str(order["currency_uid"]) != str(currency["uid"]))
            ):
                need(
                    "bill.purchase_order",
                    "Verify the purchase order reference for this supplier, buyer and currency.",
                )
            elif not order["bill_uid"] and (
                order["state"] not in {"confirmed", "closed"}
                or not purchasing.fulfillment(order["uid"])["all_received"]
            ):
                need(
                    "bill.fulfillment",
                    "Verify receipt and order confirmation in Purchasing, then recheck this bill.",
                )
        decisions = {
            "supplier": supplier_plan.decision,
            "bill": ObjectDecision(
                label=number or "Vendor bill",
                candidate_path="/record",
                depends_on=["supplier"],
            ),
        }
        name = None
        if number and company and supplier:
            name = imported_bill_name(self.scope, company["uid"], supplier["uid"], number)
            if not (has_amount and issues) and not new_party and not any(
                i.path.startswith(
                    (
                        "supplier.",
                        "bill.purchase_order",
                        "bill.fulfillment",
                        "bill.currency",
                        "bill.company",
                    )
                )
                for i in issues
            ):
                result = self.existing_vendor(
                    command,
                    number,
                    supplier,
                    company,
                    currency,
                    order,
                    fields,
                    files=files,
                    original=original,
                )
                if result:
                    if result.status == "needs_review":
                        result.objects = decisions
                    return result
        if issues:
            return ImportResult(status="needs_review", issues=issues, objects=decisions)
        payload = dict(
            **fields,
            name=name,
            kind="vendor",
            party_uid=supplier["uid"],
            operating_company_uid=company["uid"],
            currency_uid=currency["uid"],
            request_uid=command.event_uid,
        )
        try:
            validated = InvoiceCreate.model_validate(payload)
        except ValidationError as exc:
            for error in exc.errors(include_input=False):
                path = (
                    "bill." + ".".join(map(str, error["loc"])) if error["loc"] else "bill.due_date"
                )
                need(path, error["msg"])
            return ImportResult(status="needs_review", issues=issues, objects=decisions)
        steps = supplier_plan.steps if new_party else []
        try:
            planned_lines = []
            invoice_uid, invoice_steps, values = self.finance.plan_save(
                "invoices",
                planned_lines=planned_lines,
                payload=validated.model_dump(exclude={"request_uid"}),
                request_uid=command.event_uid,
                planned_party=supplier if new_party else None,
                supplier_reference=number,
            )
        except FinanceError as exc:
            if exc.code != "precision":
                raise
            need("bill.lines", "Verify printed amounts at the invoice currency precision.")
            return ImportResult(status="needs_review", issues=issues, objects=decisions)
        if printed_total is not None and Decimal(values["total"]) != Decimal(printed_total):
            return ImportResult(
                status="needs_review",
                objects=decisions,
                issues=[
                    Issue(
                        path="bill.lines",
                        question="Enter the corrected itemized invoice lines that reconcile to the printed total.",
                    )
                ],
            )
        if order:
            rates = {Decimal(line.tax_rate) for line in validated.lines}
            if (
                len(rates) != 1
                or len(order["lines"]) != len(validated.lines)
                or any(
                    row["description"] != line.description
                    or any(
                        Decimal(row[k]) != Decimal(getattr(line, k))
                        for k in ("quantity", "unit_price", "discount")
                    )
                    for row, line in zip(order["lines"], validated.lines)
                )
            ):
                return ImportResult(
                    status="needs_review",
                    objects=decisions,
                    issues=[
                        Issue(
                            path="bill.lines",
                            question="Verify the invoice lines against the PO. Purchasing requires matching terms and one tax rate.",
                        )
                    ],
                )
            invoice_uid, invoice_steps = purchasing.plan_bill(
                order["uid"],
                {
                    "request_uid": command.event_uid,
                    "name": name,
                    "expected_version": order["version"],
                    "document_date": validated.document_date,
                    "due_date": validated.due_date,
                    "tax_rate": validated.lines[0].tax_rate,
                },
                supplier_reference=number,
            )
        invoice_steps.extend(plan_import_method(
            self, command, original, invoice_uid, company["uid"], supplier["uid"]
        ))
        decisions["bill"].action = "create"
        if not command.execute:
            return ImportResult(status="ready", objects=decisions)
        # Guard all read references in the same transaction as both owner inserts.
        guards = list(self.policy_guards())
        guards.append(GuardedStatement(
            select(EmployeeExpenseSource.uid).where(
                EmployeeExpenseSource.uid == command.event_uid
            ).with_for_update(),
            expect_rows=0,
            label="invoice_source_already_an_expense",
        ))
        for model, row in [(OperatingCompany, company), (Currency, currency)] + (
            [] if new_party else [(Party, supplier)]
        ):
            guards.append(
                GuardedStatement(
                    select(model.uid)
                    .where(
                        model.uid == UUID(str(row["uid"])),
                        model.version == row["version"],
                        model.archived_at.is_(None),
                    )
                    .with_for_update(),
                    expect_rows=1,
                    label="mail_reference_changed",
                )
            )
        if original is not None:
            descriptor = files.stage(invoice_uid, original)
            new_bill = {
                "uid": str(invoice_uid), "version": 1, "state": "draft",
                "operating_company_uid": company["uid"],
            }
            invoice_steps.extend(files.link_steps(new_bill, descriptor))
            if not order:
                from src.erp.finance.import_posting import plan_import

                invoice_steps.extend(plan_import(
                    self, command, values, original, descriptor, validated,
                    known_supplier=not new_party, planned_lines=planned_lines,
                ))
        (purchasing or self.finance).transact([*guards, *steps, *invoice_steps])
        result = self.finance.get("invoices", invoice_uid)
        return ImportResult(
            status="created_after_review" if command.reviewed else "automatically_classified",
            party_uid=result["party_uid"],
            invoice_uid=result["uid"],
        )

    def existing_vendor(
        self, command, number, supplier, company, currency, order, fields, *, files, original
    ):
        supplier_uids = self.base.party_uid_group(supplier["uid"])
        prior_names = [
            imported_bill_name(self.scope, company["uid"], uid, number)
            for uid in sorted(supplier_uids)
        ]
        identities = [
            Invoice.uid == command.event_uid,
            Invoice.name.in_(prior_names),
            Invoice.party_uid.in_(sorted(supplier_uids))
            & (Invoice.operating_company_uid == UUID(str(company["uid"])))
            & (Invoice.kind == "vendor")
            & (func.lower(Invoice.name) == number.lower()),
        ]
        if order and order["bill_uid"]:
            identities.append(Invoice.uid == UUID(str(order["bill_uid"])))
        existing = self.finance.store.read(select(Invoice.uid).where(or_(*identities)).limit(2))
        if not existing:
            return None
        row = self.finance.get("invoices", existing[0]["uid"])
        facts = command.assertion.source_facts
        if (
            len(existing) != 1
            or row["kind"] != "vendor"
            or row["state"] == "void"
            or UUID(row["party_uid"]) not in supplier_uids
            or str(row["operating_company_uid"]) != str(company["uid"])
            or currency
            and str(row["currency_uid"]) != str(currency["uid"])
            or order
            and str(row["source_purchase_order_uid"]) != str(order["uid"])
            or not invoice_terms_match(row, fields, facts.printed_total)
        ):
            return ImportResult(
                status="needs_review",
                issues=[
                    Issue(
                        path="bill.reference",
                        question="The existing invoice conflicts with this document. Verify the supplier invoice number or reconcile its terms in Finance.",
                    )
                ],
            )
        if original is not None and not files.already_attached(row, original):
            if not command.execute:
                return ImportResult(
                    status="ready",
                    objects={
                        "bill": ObjectDecision(
                            label=row["name"],
                            candidate_path="/record",
                            action="match",
                            uid=row["uid"],
                        )
                    },
                )
            row = files.attach(
                row["uid"], original, expected_version=row["version"], guards=self.policy_guards
            )
        own = str(row["uid"]) == str(command.event_uid)
        status = (
            ("created_after_review" if command.reviewed else "automatically_classified")
            if own
            else "already_exists"
        )
        return ImportResult(status=status, party_uid=row["party_uid"], invoice_uid=row["uid"])

    def reconcile_sent(self, command):
        """An outgoing invoice can only identify an already-issued customer invoice."""
        self.finance.require("finance.read")
        facts = command.assertion.source_facts
        terms = {
            "reference": (facts.invoice_number, "Which customer invoice did we send?"),
            "customer": (facts.customer_name, "Which customer was invoiced?"),
            "issuer": (facts.issuer_name, "Which operating company issued the invoice?"),
        }
        values = {
            key: command.answers.get("sent." + key, original)
            for key, (original, _) in terms.items()
        }
        issues = [
            Issue(path="sent." + key, question=terms[key][1])
            for key, val in values.items()
            if not val
        ]
        if issues:
            return ImportResult(status="needs_review", issues=issues)
        records = self.finance.store.read(
            select(Invoice.__table__)
            .where(
                func.lower(Invoice.name) == values["reference"].casefold(),
                Invoice.kind == "customer",
                Invoice.state == "posted",
            )
            .limit(2)
        )
        record = records[0] if len(records) == 1 else None
        if record is None:
            return ImportResult(
                status="needs_review",
                issues=[
                    Issue(
                        path="sent.reference",
                        question="Enter the reference of the issued Finance customer invoice.",
                    )
                ],
            )
        for key, field in (("customer", "party_name"), ("issuer", "company_name")):
            if record[field].casefold() != values[key].casefold():
                issues.append(Issue(path="sent." + key, question=terms[key][1]))
        record = self.finance.get("invoices", record["uid"])
        if (
            facts.currency_code and record["currency_code"] != facts.currency_code
        ) or not invoice_terms_match(
            record, command.assertion.record.model_dump(exclude_none=True), facts.printed_total
        ):
            issues.append(
                Issue(
                    path="sent.reference",
                    question="The issued invoice terms disagree. Verify the invoice reference or dismiss this communication.",
                )
            )
        if issues:
            return ImportResult(status="needs_review", issues=issues)
        return ImportResult(
            status="already_exists", invoice_uid=record["uid"], party_uid=record["party_uid"]
        )
