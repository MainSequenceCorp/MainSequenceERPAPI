"""Finance-owned employee expense drafts and exact original attachment receipts."""

import json
import re
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
from uuid import NAMESPACE_URL, UUID, uuid5

from sqlalchemy import func, insert, or_, select, update

from metatables.compiled_sql.v1 import GuardedStatement
from src.erp.base.metatables import OperatingCompany, Party
from src.erp.collections import read_page
from src.erp.display_names import display_label

from .errors import FinanceError
from .invoice_files import InvoiceFiles, missing_document
from .metatables import EmployeeExpense, EmployeeExpenseSource

AUDIT_RESOURCE = "expenses"


def fingerprint(*values):
    return sha256(
        json.dumps(values, separators=(",", ":"), ensure_ascii=False).encode()
    ).hexdigest()


def normalized(value):
    return " ".join((value or "").split()).casefold()


def printed_reference(reference, filename):
    if not reference or reference.isprintable():
        return reference
    clean = "".join(char for char in reference if char.isprintable()).strip()
    # Some PDF fonts emit a control character for a visible delimiter. Keep
    # the attachment spelling when the printed reference otherwise agrees.
    named_reference = re.fullmatch(r"(?i)(?:invoice|rechnung)[ _-]+(.+)\.[^.]+", filename)
    if clean and named_reference:
        candidate = named_reference[1]
        if candidate.isprintable() and re.sub(r"\W", "", candidate.casefold()) == re.sub(
            r"\W", "", clean.casefold()
        ):
            return candidate
    return clean or None


def expense_summary(row):
    original = {
        key: row["original_document"][key] for key in ("uid", "filename", "media_type", "sha256")
    }
    reference = printed_reference(row["supplier_reference"], original["filename"])
    name = reference or "Employee expense"
    return {
        **{
            key: row[key]
            for key in (
                "uid",
                "operating_company_uid",
                "company_name",
                "supplier_name",
                "supplier_uid",
                "printed_buyer",
                "person_uid",
                "employee_uid",
                "person_name",
                "document_date",
                "currency_code",
                "total",
                "state",
                "version",
                "created_at",
            )
        },
        "funding": (row.get("settlement") or {}).get("funding", "unknown"),
        "outstanding": (row.get("settlement") or {}).get("outstanding"),
        "supplier_reference": reference,
        "name": name,
        "display_name": display_label(name, row["supplier_name"]),
        "person_link_status": "linked" if row["person_uid"] else "pending",
        "original_document": {**original, "original": True},
    }


class EmployeeExpenses:
    def __init__(self, finance, *, scope=None):
        self.finance = finance
        self.files = InvoiceFiles(finance, scope=scope)

    def _find(self, table, *predicates):
        rows = self.finance.store.read(select(table.__table__).where(*predicates).limit(1))
        return rows[0] if rows else None

    def _row(self, uid):
        self.finance.require("finance.read")
        row = self._find(EmployeeExpense, EmployeeExpense.uid == UUID(str(uid)))
        if row is None:
            raise FinanceError(404, "not_found", "Employee expense not found")
        return row

    def get(self, uid):
        return expense_summary(self._row(uid))

    def collection(self, *, page_index=0, page_size=25, search=""):
        self.finance.require("finance.read")
        terms = ()
        if search:
            terms = (
                or_(
                    *(
                        func.lower(column).contains(search.lower(), autoescape=True)
                        for column in (
                            EmployeeExpense.supplier_reference,
                            EmployeeExpense.supplier_name,
                            EmployeeExpense.company_name,
                            EmployeeExpense.person_name,
                            EmployeeExpense.printed_buyer,
                        )
                    )
                ),
            )
        result = read_page(
            self.finance.store,
            EmployeeExpense.__table__,
            terms,
            (EmployeeExpense.created_at.desc(), EmployeeExpense.uid),
            page_index=page_index,
            page_size=page_size,
        )
        return {**result, "items": [expense_summary(row) for row in result["items"]]}

    def download(self, expense_uid, document_uid):
        document = self._row(expense_uid)["original_document"]
        if document["uid"] != str(document_uid):
            raise missing_document()
        return self.files.read_bytes(document)

    def _by_source(self, event_uid, source_key):
        source = self._find(EmployeeExpenseSource, EmployeeExpenseSource.uid == event_uid)
        if source is None:
            return None
        if source["source_key"] != source_key or str(source["actor_uid"]) != str(
            self.finance.actor_uid
        ):
            raise FinanceError(
                409, "expense_source_conflict", "This import already has different source evidence."
            )
        return self._row(source["expense_uid"])

    def _confirm(self, row, original, *, created):
        descriptor, content = self.files.read_bytes(row["original_document"])
        if descriptor["sha256"] != original.digest or content != original.content:
            raise FinanceError(409, "expense_source_conflict", "The retained original differs.")
        return {**expense_summary(row), "created": created}

    def replay(self, event_uid, company_uid, original, *, execute, guards, receipt_uid=None):
        self.finance.require("finance.read")
        event_uid, company_uid = UUID(str(event_uid)), UUID(str(company_uid))
        key = fingerprint(str(company_uid), original.digest)
        row = self._by_source(event_uid, key)
        if receipt_uid is not None and (
            not row or not receipt_uid or row["original_document"].get("uid") != receipt_uid
        ):
            raise FinanceError(409, "expense_source_conflict", "Verify the original expense receipt.")
        if not row:
            return None
        try:
            return self._confirm(row, original, created=False)
        except FinanceError as error:
            if error.code != "invoice_file_missing" or not self.finance.store.local_only:
                raise

        # Expense originals are immutable. Never apply this to removable bill documents.
        self.finance.require("finance.write")
        uid = UUID(str(row["uid"]))
        artifacts = self.files.artifacts()
        name = f"expense-{uid.hex}-{original.digest}"
        descriptor = {
            **original.descriptor(uuid5(artifacts.scope, name)),
            "uid": str(uuid5(uid, "original")),
        }
        if (
            row["original_document"] != descriptor
            or UUID(str(row["operating_company_uid"])) != company_uid
            or sha256(original.content).hexdigest() != original.digest
        ):
            raise FinanceError(409, "expense_source_conflict", "The retained original differs.")
        if not execute:
            return {"uid": str(uid), "missing_original": True}

        source = EmployeeExpenseSource
        expense = EmployeeExpense
        receipt = (
            select(source.uid)
            .join(expense, expense.uid == source.expense_uid)
            .join(OperatingCompany, OperatingCompany.uid == expense.operating_company_uid)
            .where(
                source.uid == event_uid,
                source.actor_uid == UUID(str(self.finance.actor_uid)),
                source.source_key == key,
                expense.uid == uid,
                expense.version == row["version"],
                expense.operating_company_uid == company_uid,
                OperatingCompany.archived_at.is_(None),
                *(expense.original_document[k].as_string() == v for k, v in descriptor.items()),
            )
        )
        self.finance.transact([
            *guards(),
            GuardedStatement(
                receipt.with_for_update(), expect_rows=1, label="expense_original_recovery"
            ),
        ])
        # LocalInvoiceArtifacts.store creates an exclusive hard link and never overwrites.
        artifacts.store(name, original)
        return self._confirm(row, original, created=False)

    def register(
        self,
        *,
        event_uid,
        company,
        original,
        supplier_name=None,
        supplier_uid=None,
        supplier_reference=None,
        printed_buyer=None,
        document_date=None,
        currency_code=None,
        total=None,
        person_uid=None,
        employee_uid=None,
        person_name=None,
        guards=(),
        person_steps=(),
        receipt_steps=None,
    ):
        self.finance.require("finance.write")
        self.finance.require("finance.read")
        event_uid = UUID(str(event_uid))
        company_uid = UUID(str(company["uid"]))
        source_key = fingerprint(str(company_uid), original.digest)
        seller_key = normalized(supplier_name)
        supplier_reference = printed_reference(supplier_reference, original.filename)
        reference_key = normalized(supplier_reference)
        # A forwarded original can reuse a draft when the supplier and reference corroborate it.
        document_key = fingerprint(
            original.digest,
            seller_key,
            reference_key,
            None if seller_key and reference_key else str(event_uid),
        )
        expense_uid = uuid5(NAMESPACE_URL, f"erp.finance.expense:{company_uid}:{document_key}")
        if total is not None:
            amount = Decimal(str(total))
            if not amount.is_finite() or not -63 <= amount.adjusted() <= 63:
                raise FinanceError(422, "invalid_expense_total", "The printed total is invalid.")
            total = format(amount, "f")
            if len(total) > 64:
                raise FinanceError(
                    422, "invalid_expense_total", "The printed total is too precise."
                )
        guards, person_steps = tuple(guards), tuple(person_steps)
        for attempt in range(3):
            if row := self._by_source(event_uid, source_key):
                if guards:
                    self.finance.transact(list(guards))
                return self._confirm(row, original, created=False)
            row = self._find(EmployeeExpense, EmployeeExpense.uid == expense_uid)
            if row is None and seller_key and reference_key:
                # Older drafts can contain a control character emitted by a PDF font.
                prior = self._find(
                    EmployeeExpense,
                    EmployeeExpense.operating_company_uid == company_uid,
                    EmployeeExpense.original_document["sha256"].as_string() == original.digest,
                )
                if (
                    prior
                    and normalized(prior["supplier_name"]) == seller_key
                    and normalized(expense_summary(prior)["supplier_reference"]) == reference_key
                ):
                    row = prior
            steps = list(guards)
            if row:
                self._confirm(row, original, created=False)
            else:
                from .document_guards import delivery_guards

                steps.extend(delivery_guards(
                    self.finance, company_uid, scope=self.files.scope, supplier=supplier_uid,
                    reference=supplier_reference, digest=original.digest,
                ))
                artifact_name = f"expense-{expense_uid.hex}-{original.digest}"
                artifact_uid = self.files.artifacts().store(artifact_name, original)
                descriptor = {
                    **original.descriptor(artifact_uid),
                    "uid": str(uuid5(expense_uid, "original")),
                }
                # Confirm the stored bytes before publishing the durable attachment reference.
                self.files.read_bytes(descriptor)
                values = {
                    "operating_company_uid": company_uid,
                    "company_name": company["name"],
                    "supplier_name": supplier_name,
                    "supplier_uid": UUID(str(supplier_uid)) if supplier_uid else None,
                    "supplier_reference": supplier_reference,
                    "printed_buyer": printed_buyer,
                    "person_uid": UUID(str(person_uid)) if person_uid else None,
                    "employee_uid": UUID(str(employee_uid)) if employee_uid else None,
                    "person_name": person_name,
                    "document_date": document_date,
                    "currency_code": currency_code,
                    "total": total,
                    "state": "draft",
                    "version": 1,
                    "original_document": descriptor,
                    "document_key": document_key,
                    "created_by_uid": self.finance.actor_uid,
                    "created_at": datetime.now(timezone.utc),
                }
                steps.extend(
                    (
                        *person_steps,
                        insert(EmployeeExpense).values(uid=expense_uid, **values),
                        self.finance.audit(AUDIT_RESOURCE, expense_uid, "create", 1, values),
                    )
                )
            steps.append(
                insert(EmployeeExpenseSource).values(
                    uid=event_uid,
                    expense_uid=UUID(str(row["uid"])) if row else expense_uid,
                    actor_uid=self.finance.actor_uid,
                    source_key=source_key,
                )
            )
            if receipt_steps:
                steps.extend(receipt_steps(row or {**values, "uid": str(expense_uid)}, row is None))
            try:
                self.finance.transact(steps)
            except FinanceError as exc:
                if exc.code != "constraint_conflict" or attempt == 2:
                    raise
            else:
                return {**self.get(row["uid"] if row else expense_uid), "created": row is None}
        raise AssertionError("Employee expense transaction did not return")

    def link_person(self, uid, person_uid, *, expected_version, plan_employee=None):
        self.finance.require("finance.write")
        row = self._row(uid)
        if row["state"] != "draft":
            raise FinanceError(409, "expense_locked", "Reverse approval before correcting the Person.")
        if row["version"] != expected_version:
            raise FinanceError(409, "conflict", "The expense changed. Reload it before linking.")
        person = self.finance.dependencies.get("parties", person_uid)
        if person["kind"] != "person" or person["uid"] != str(person_uid):
            raise FinanceError(422, "invalid_person", "Select an active Business Directory Person.")
        source = self.finance.store.data_source_uid
        if str(self.finance.dependencies.ready()["base"]) != str(source):
            raise FinanceError(
                503, "base_unavailable", "Expense and Person must share a DataSource."
            )
        person_uid = UUID(str(person_uid))
        employee_uid, employee_guards = (
            plan_employee(
                person_uid=person_uid,
                operating_company_uid=row["operating_company_uid"],
                data_source_uid=source,
            )
            if plan_employee
            else (None, ())
        )
        if str(person_uid) == row["person_uid"] and employee_uid is None:
            # A user without People access can confirm an unchanged existing Person.
            employee_uid = row["employee_uid"]
        if str(person_uid) == row["person_uid"] and employee_uid == row["employee_uid"]:
            return expense_summary(row)
        version = expected_version + 1
        values = {
            "person_uid": person_uid,
            "employee_uid": UUID(str(employee_uid)) if employee_uid else None,
            "person_name": person["name"],
        }
        self.finance.transact(
            [
                GuardedStatement(
                    select(Party.uid)
                    .where(
                        Party.uid == person_uid,
                        Party.kind == "person",
                        Party.archived_at.is_(None),
                        Party.version == person["version"],
                    )
                    .with_for_update(),
                    expect_rows=1,
                    label="expense_person_reference",
                ),
                *employee_guards,
                GuardedStatement(
                    update(EmployeeExpense)
                    .where(
                        EmployeeExpense.uid == UUID(str(uid)),
                        EmployeeExpense.version == expected_version,
                    )
                    .values(**values, version=version)
                    .returning(EmployeeExpense.uid),
                    expect_rows=1,
                    label="expense_version",
                ),
                self.finance.audit(AUDIT_RESOURCE, uid, "link-person", version, values),
            ]
        )
        return self.get(uid)
