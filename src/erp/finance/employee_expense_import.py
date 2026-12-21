"""Convert a personally addressed invoice into a Finance-owned expense draft."""

import re
from decimal import Decimal
from uuid import UUID, uuid5

from erp_mail_contracts import ExpenseOriginal, ImportResult, Issue, ObjectDecision
from sqlalchemy import func, or_, select

from metatables.compiled_sql.v1 import GuardedStatement
from src.erp.base.identity_contracts import email_key
from src.erp.base.metatables import OperatingCompany, Party, PersonEmail
from src.erp.base.party_references import MERGES
from src.erp.base.service import BaseError
from src.erp.finance.errors import FinanceError
from src.erp.people.errors import PeopleError


def expense_company(base, uid):
    try:
        company = base.get("operating-companies", uid)
    except BaseError as exc:
        if exc.status != 404:
            raise
        company = None
    if not company or company["archived_at"]:
        raise FinanceError(
            422,
            "expense_company_unavailable",
            "Select an active default operating company for this mailbox.",
        )
    return company


def printed_buyer_email(event):
    facts = event.source_facts
    if not facts.buyer_name or not facts.buyer_email:
        return None
    # GoogleConnector only forwards buyer email evidence from the selected
    # original. Require a citation for both facts from the same PDF page.
    by_field = {
        path: {
            entry.part
            for entry in event.evidence
            if entry.path == path and re.fullmatch(r"pdf-\d+-page-\d+", entry.part)
        }
        for path in ("/source_facts/buyer_name", "/source_facts/buyer_email")
    }
    if set.intersection(*by_field.values()):
        return email_key(facts.buyer_email)
    return None


def active_reference(model, row, label):
    return GuardedStatement(
        select(model.uid)
        .where(
            model.uid == UUID(str(row["uid"])),
            model.version == row["version"],
            model.archived_at.is_(None),
        )
        .with_for_update(),
        expect_rows=1,
        label=label,
    )


def personal_name_supported(name, email):
    # An unclaimed address does not establish a Person. Use a corroborated
    # full name only where the original's mailbox includes both name parts.
    name_parts = re.findall(r"[^\W\d_]+", name.casefold())
    local_parts = re.findall(r"[^\W\d_]+", email.split("@", 1)[0].casefold())
    return len(name_parts) >= 2 and name_parts[0] in local_parts and name_parts[-1] in local_parts


def plan_person(base, scope, command):
    event = command.assertion
    email = printed_buyer_email(event)
    if not email:
        return None, []
    rows = base.store.read(
        select(Party.uid, Party.name, Party.kind, Party.version, Party.archived_at)
        .join(PersonEmail, Party.uid == PersonEmail.party_uid)
        .where(PersonEmail.email_key == email)
    )
    if rows:
        person = rows[0]
        if person["archived_at"] or person["kind"] != "person":
            return None, []
        return person, [active_reference(Party, person, "expense_person_changed")]
    name = event.source_facts.buyer_name
    if not personal_name_supported(name, email):
        return None, []
    uid = uuid5(scope, f"mail-expense-person/{email}")
    try:
        steps, _ = base.plan_save(
            "parties",
            {"kind": "person", "name": name, "emails": [email]},
            create_uid=uid,
            provenance={
                "source": "gmail-employee-expense",
                "event_uid": str(command.event_uid),
                "verification": "provisional",
            },
        )
    except BaseError as exc:
        if exc.status in {403, 409, 422}:
            return None, []
        raise
    return {"uid": uid, "name": name, "provisional": True}, steps


def expense_decision(command):
    decision = ObjectDecision(
        label=command.assertion.source_facts.invoice_number or "Employee expense",
        candidate_path="/record",
        action="create",
    )
    return {"expense": decision}


def expense_result(command, saved):
    objects = expense_decision(command)
    decision = objects["expense"]
    decision.uid = UUID(str(saved["uid"]))
    decision.action = "create" if saved["created"] else "match"
    original_fields = saved["original_document"]
    status = "created_after_review" if command.reviewed else "automatically_classified"
    return ImportResult(
        status=status if saved["created"] else "already_exists",
        objects=objects,
        expense_uid=decision.uid,
        expense_original=ExpenseOriginal(
            **{key: original_fields[key] for key in ("uid", "filename", "media_type", "sha256")}
        ),
    )


def verified_supplier(base, supplier):
    """Reuse an unambiguous active supplier without creating Directory records."""
    if not supplier or not supplier.name or supplier.kind not in (None, "organization"):
        return None
    rows = base.store.read(
        select(Party.uid, Party.version, Party.identity)
        .where(
            Party.kind == "organization",
            Party.archived_at.is_(None),
            or_(
                func.lower(Party.name) == supplier.name.lower(),
                Party.uid.in_(
                    select(MERGES.c.canonical_uid).where(
                        func.lower(MERGES.c.previous_name) == supplier.name.lower()
                    )
                ),
            ),
        )
        .limit(2)
    )
    if len(rows) != 1:
        return None
    row = rows[0]
    tax = (row["identity"] or {}).get("tax_identifier") or ""
    if supplier.tax_identifier and supplier.tax_identifier.casefold() != tax.casefold():
        return None
    return row


def import_expense(finance, base, scope, command, company, original, policy_guards, people, *, receipt_steps=None):
    from src.erp.finance.employee_expenses import EmployeeExpenses
    from src.erp.finance.metatables import Invoice

    facts = command.assertion.source_facts
    objects = expense_decision(command)
    if original is None:
        return ImportResult(
            status="needs_review",
            objects=objects,
            issues=[
                Issue(
                    path="invoice_file",
                    question="Identify the original invoice attachment for this expense.",
                )
            ],
        )
    if not command.execute:
        return ImportResult(status="ready", objects=objects)

    guards = [
        *policy_guards(),
        active_reference(OperatingCompany, company, "expense_operating_company_changed"),
        GuardedStatement(
            select(Invoice.uid).where(Invoice.uid == command.event_uid).with_for_update(),
            expect_rows=0,
            label="expense_source_already_a_bill",
        ),
    ]
    person, person_steps = plan_person(base, scope, command)
    employee_uid = None
    if person and not person.get("provisional") and people:
        service = people()
        if service:
            try:
                employee_uid, steps = service.plan_active_employment_reference(
                    person_uid=person["uid"],
                    operating_company_uid=company["uid"],
                    data_source_uid=finance.store.data_source_uid,
                )
                person_steps.extend(steps)
            except PeopleError as exc:
                if exc.status not in {403, 404, 503}:
                    raise
    supplier = facts.supplier
    linked_supplier = verified_supplier(base, supplier)
    if linked_supplier:
        guards.append(active_reference(Party, linked_supplier, "expense_supplier_changed"))
    expense = EmployeeExpenses(finance, scope=scope)
    values = dict(
        event_uid=command.event_uid,
        company=company,
        supplier_name=supplier.name if supplier else None,
        supplier_uid=linked_supplier["uid"] if linked_supplier else None,
        supplier_reference=facts.invoice_number,
        printed_buyer=facts.buyer_name,
        document_date=command.assertion.record.document_date,
        currency_code=facts.currency_code,
        total=Decimal(facts.printed_total) if facts.printed_total else None,
        original=original,
        person_uid=person["uid"] if person else None,
        person_name=person["name"] if person else None,
        employee_uid=employee_uid,
        guards=guards,
        person_steps=person_steps,
        receipt_steps=receipt_steps,
    )
    try:
        saved = expense.register(**values)
    except FinanceError as exc:
        if not person or not person.get("provisional") or exc.code != "constraint_conflict":
            raise
        # A concurrent expense can claim the same unowned printed email.
        # Replan once with the canonical owner before retrying the expense.
        current, current_steps = plan_person(base, scope, command)
        if not current or current.get("provisional"):
            raise
        saved = expense.register(
            **{
                **values,
                "person_uid": current["uid"],
                "person_name": current["name"],
                "person_steps": current_steps,
            }
        )
    return expense_result(command, saved)
