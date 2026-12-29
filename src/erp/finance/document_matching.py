"""Deterministic Finance comparison. All extracted values and draft plans are transient."""

from dataclasses import dataclass, field
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid5

from pydantic import ValidationError
from sqlalchemy import func, or_, select

from metatables.compiled_sql.v1 import GuardedStatement
from src.erp.base.metatables import Currency, OperatingCompany, Party

from .collection_methods import imported_bill_name
from .decisions import Journal, policy_key, require, uid
from .deliveries import KIND as LEGACY
from .deliveries import OPEN, target_guard
from .employee_expense_import import active_reference, verified_supplier
from .errors import FinanceError
from .mail_import import invoice_terms_match
from .metatables import EmployeeExpense, Invoice, InvoiceDocumentChange
from .metatables import FinanceDecision as Event
from .schemas import InvoiceCreate, LineInput

KIND = "document_delivery_v2"
RETRY = "document_retry_v2"


@dataclass
class Comparison:
    differences: set[str] = field(default_factory=set)
    candidates: list[dict] = field(default_factory=list)
    guards: list = field(default_factory=list)
    draft: dict | None = None
    supplier: str | None = None
    target: dict | None = None

    @property
    def can_separate(self):
        return self.draft and self.differences <= {"possible_duplicate"} and not self.target


def draft_terms(owner, receipt, evidence, company, supplier, currency):
    facts = evidence.values_by_name()
    lines = []
    observed = []
    for item in evidence.line_items:
        values = {k: v.value for k, v in item.items()}
        observed.append(values)
        if not {"description", "tax_rate"} <= values.keys():
            return None
        line = {k: values[k] for k in ("description", "quantity", "tax_rate") if k in values}
        if "unit_price" in values and "quantity" in values:
            line["unit_price"] = values["unit_price"]
        elif "total" in values and "amount_basis" in values and "unit_price" not in values:
            line.update(line_amount=values["total"], amount_basis=values["amount_basis"])
        else:
            return None
        lines.append(LineInput(**line))
    if not lines:
        return None
    payload = InvoiceCreate(
        request_uid=receipt,
        name=imported_bill_name(owner.scope, company["uid"], supplier, facts["document_number"]),
        kind="vendor",
        party_uid=supplier,
        operating_company_uid=company["uid"],
        currency_uid=currency["uid"],
        document_date=facts["issue_date"],
        lines=lines,
    ).model_dump(mode="json", exclude={"request_uid"})
    prepared, calculated = owner.finance.prepare("invoices", payload, receipt)
    for printed, term in (("subtotal", "net_total"), ("tax", "tax_total"), ("total", "total")):
        if printed in facts and Decimal(facts[printed]) != Decimal(prepared[term]):
            return None
    for printed, computed in zip(observed, calculated, strict=True):
        if "total" in printed:
            if "amount_basis" not in printed:
                return None
            basis = "net_total" if printed["amount_basis"] == "net" else "total"
            if Decimal(printed["total"]) != Decimal(computed[basis]):
                return None
        if "tax" in printed and Decimal(printed["tax"]) != Decimal(computed["tax_total"]):
            return None
    return payload


def content_matches(owner, company, digest, plan):
    """Include legacy expense originals and superseded supporting files conservatively."""
    result = set()
    for kind, model, descriptor in (
        ("invoice", Invoice, Invoice.invoice_file),
        ("expense", EmployeeExpense, EmployeeExpense.original_document),
    ):
        query = select(model.uid).where(
            model.operating_company_uid == company, descriptor["sha256"].as_string() == digest
        )
        if kind == "invoice":
            query = query.where(Invoice.kind == "vendor")
        rows = owner.store.read(query.limit(11))
        plan.guards.append(
            GuardedStatement(
                query.limit(11).with_for_update(), expect_rows=len(rows), label="document_matches"
            )
        )
        for row in rows:
            result.add((kind, row["uid"]))
    changes = owner.store.read(
        select(InvoiceDocumentChange.invoice_uid)
        .join(Invoice, Invoice.uid == InvoiceDocumentChange.invoice_uid)
        .where(
            Invoice.operating_company_uid == company,
            Invoice.kind == "vendor",
            InvoiceDocumentChange.descriptor["sha256"].as_string() == digest,
        )
        .distinct()
        .limit(11)
    )
    result.update(("invoice", row["invoice_uid"]) for row in changes)
    return result


def compare(owner, receipt, company, digest, evidence):
    company_uid = uid(company["uid"])
    facts = evidence.values_by_name()
    reference = facts.get("document_number")
    plan = Comparison()
    diff = plan.differences
    currency = owner.finance.dependencies.get("currencies", company["currency_uid"])
    supplier = verified_supplier(
        owner.base,
        SimpleNamespace(
            kind="organization",
            name=facts.get("supplier_name"),
            tax_identifier=facts.get("supplier_tax_id"),
        ),
    )
    plan.guards.extend(
        [
            active_reference(OperatingCompany, company, "document_company"),
            active_reference(Currency, currency, "document_currency"),
        ]
    )
    if supplier:
        plan.supplier = supplier["uid"]
        plan.guards.append(active_reference(Party, supplier, "document_supplier"))
    else:
        diff.add("supplier")
    buyers = owner.bills.buyer_companies(facts.get("buyer_name"))
    if len(buyers) != 1 or buyers[0]["uid"] != company["uid"]:
        diff.add("buyer")
    else:
        buyer = owner.finance.dependencies.get("parties", company["party_uid"])
        plan.guards.append(active_reference(Party, buyer, "document_buyer"))
        tax = (buyer.get("identity") or {}).get("tax_identifier")
        if facts.get("buyer_tax_id") and (tax or "").casefold() != facts["buyer_tax_id"].casefold():
            diff.add("buyer")
    if facts.get("currency") != currency["code"]:
        diff.add("currency")
    if not facts.get("issue_date") or Decimal(facts.get("total", "0")) <= 0:
        diff.add("terms")
    if not reference:
        diff.add("reference")
    if evidence.classification == "purchase_receipt":
        diff.add("purchase_receipt")
    if not diff:
        try:
            plan.draft = draft_terms(owner, receipt, evidence, company, plan.supplier, currency)
        except (ValidationError, ValueError, ArithmeticError):
            pass
        except FinanceError as exc:
            if exc.code != "precision":
                raise
        if not plan.draft:
            diff.add("terms")

    targets = {
        (kind, row["uid"]): row
        for kind, row in owner.targets(company_uid, plan.supplier, reference)
    }
    for kind, key in content_matches(owner, company_uid, digest, plan):
        if (kind, key) not in targets:
            targets[kind, key] = owner.target(kind, key)
    if len(targets) > 1:
        diff.add("historical_duplicate")
    # Journal links preserve previous scans even when the target's active file differs.
    doc = Event.decision
    newer = Event.__table__.alias("newer_delivery")
    prior = owner.store.read(
        select(Event.decision)
        .where(
            Event.environment_uid == owner.scope,
            Event.kind.in_([KIND, LEGACY]),
            Event.subject_uid != receipt,
            doc["operating_company_uid"].as_string() == str(company_uid),
            doc["original_sha256"].as_string() == digest,
            ~select(newer.c.uid)
            .where(
                newer.c.environment_uid == Event.environment_uid,
                newer.c.kind == Event.kind,
                newer.c.subject_uid == Event.subject_uid,
                newer.c.version > Event.version,
            )
            .exists(),
        )
        .limit(100)
    )
    if len(prior) == 100:
        diff.add("historical_duplicate")
    for entry in prior:
        old = entry["decision"]
        if old.get("status") in OPEN:
            diff.add("pending_review")
        elif old.get("target_uid") and (old["target_kind"], old["target_uid"]) not in targets:
            diff.add("historical_duplicate")
    if plan.supplier and reference and not targets:
        group = owner.base.party_uid_group(plan.supplier)
        # Recheck absence inside the transaction, after locking the active company.
        for query in (
            select(Invoice.uid).where(
                Invoice.kind == "vendor",
                Invoice.operating_company_uid == company_uid,
                Invoice.party_uid.in_(group),
                or_(
                    func.lower(Invoice.snapshot["supplier_reference"].as_string())
                    == reference.lower(),
                    func.lower(Invoice.name) == reference.lower(),
                ),
            ),
            select(EmployeeExpense.uid).where(
                EmployeeExpense.operating_company_uid == company_uid,
                EmployeeExpense.supplier_uid.in_(group),
                func.lower(EmployeeExpense.supplier_reference) == reference.lower(),
            ),
        ):
            plan.guards.append(
                GuardedStatement(
                    query.limit(1).with_for_update(),
                    expect_rows=0,
                    label="document_reference",
                )
            )
        for party in group:
            key = policy_key(owner.scope, company_uid, party, reference.casefold())
            if Journal(owner.finance, owner.scope, "document_claim", key).version:
                diff.add("reference")
        if plan.draft:
            for model, party_column in (
                (Invoice, Invoice.party_uid),
                (EmployeeExpense, EmployeeExpense.supplier_uid),
            ):
                query = select(model.uid, model.total).where(
                    model.operating_company_uid == company_uid,
                    party_column.in_(group),
                    model.document_date == facts["issue_date"],
                    model.currency_code == facts["currency"],
                )
                if model is Invoice:
                    query = query.where(Invoice.kind == "vendor")
                rows = owner.store.read(query.limit(100))
                if len(rows) == 100 or any(
                    r["total"] and Decimal(r["total"]) == Decimal(facts["total"]) for r in rows
                ):
                    diff.add("possible_duplicate")

    for (kind, key), row in targets.items():
        plan.guards.append(target_guard(kind, row))
        if kind != "invoice":
            diff.add("document_kind")
            continue
        if not plan.supplier or not owner.finance.dependencies.same_party(
            row["party_uid"], plan.supplier
        ):
            diff.add("supplier")
            continue
        if row["state"] == "void" or row["currency_code"] != facts.get("currency"):
            diff.add("terms")
            continue
        if row["snapshot"].get("document_segment", 1) != 1:
            diff.add("segment")
            continue
        printed = row["snapshot"].get("supplier_reference")
        if not printed or not reference or printed.casefold() != reference.casefold():
            diff.add("reference")
        if not invoice_terms_match(
            row, plan.draft or {"document_date": facts.get("issue_date")}, facts.get("total")
        ):
            diff.add("terms")
            continue
        descriptor = owner.descriptor(kind, row)
        if descriptor:
            owner.files.read_bytes(descriptor)
        if not descriptor or descriptor["sha256"] != digest:
            diff.add("original")
        if not diff:
            plan.target = row
        # A previously open review may now have an exact manually corrected match.
        if (
            diff <= {"original", "reference", "purchase_receipt", "pending_review"}
            and (
                (reference and printed and printed.casefold() == reference.casefold())
                or (descriptor and descriptor["sha256"] == digest)
                or (not printed and reference and row["name"].casefold() == reference.casefold())
            )
            and (descriptor or (row["state"] == "draft" and not row["invoice_file"]))
        ):
            plan.candidates.append(
                dict(
                    target_kind=kind,
                    target_uid=key,
                    version=row["version"],
                    display_name=f"{printed or row['name']} · {row['document_date']} · {row['total']} {row['currency_code']}",
                )
            )
    if diff:
        plan.target = None
    return plan


def serialize_company(owner, company_uid, request_uid, digest):
    stream = Journal(owner.finance, owner.scope, "document_company", company_uid)
    return [
        stream.guard(),
        stream.append(
            uuid5(request_uid, "document_company"), digest, {"operation_uid": str(request_uid)}
        ),
    ]


def new_draft(owner, receipt, data, evidence, plan, steps):
    """Only accepted accounting terms enter Finance. Never pass an admission to mail posting."""
    require(plan.draft is not None, "draft_unavailable")
    reference = evidence.fields["document_number"].value
    claim = owner.reserve(
        steps,
        uid(data["operating_company_uid"]),
        uid(plan.supplier),
        reference,
        receipt,
        data["identity"],
    )
    data["reference_claim"] = str(claim.subject)
    content = Journal(
        owner.finance,
        owner.scope,
        "document_content_claim",
        policy_key(
            owner.scope,
            data["operating_company_uid"],
            data["original_sha256"],
            1,
            evidence.page_count,
        ),
    )
    require(not content.version, "document_claim_changed")
    steps.extend(
        [
            content.guard(),
            content.append(
                uuid5(receipt, "content"), data["identity"], {"receipt_uid": str(receipt)}
            ),
        ]
    )
    transient = {
        **data,
        "draft": plan.draft,
        "supplier_uid": plan.supplier,
        "source": data["source_channel"],
    }
    steps.extend(owner.draft(transient, receipt, reference))
    for attr in ("target_kind", "target_uid", "target_version"):
        data[attr] = transient[attr]
