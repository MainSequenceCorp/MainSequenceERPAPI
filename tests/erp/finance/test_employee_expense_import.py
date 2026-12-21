from hashlib import sha256
from uuid import UUID, uuid4

import pytest
from erp_mail_contracts import ImportCommand
from sqlalchemy import delete
from tests.erp.mail_fixtures import evidenced, invoice_pdf, invoice_upload

from src.erp.finance.employee_expenses import EmployeeExpenses
from src.erp.finance.mail_import import BillImport
from src.erp.finance.metatables import AuditEvent, EmployeeExpense, EmployeeExpenseSource


@pytest.mark.parametrize("linked", [True, False])
def test_unmatched_buyer_creates_expense_with_verified_original(
    business,
    monkeypatch,
    tmp_path,
    linked,
):
    finance, base = business["service"], business["base"]
    company = business["company"]
    monkeypatch.setenv("FINANCE_LOCAL_ARTIFACT_DIR", str(tmp_path))
    address = f"jose-{uuid4().hex}@example.com"
    person = base.save("parties", {"kind": "person", "name": "Jose Example", "emails": [address]})
    business["import_parties"].append(UUID(person["uid"]))
    scope = uuid4()
    workflow = BillImport(finance, base, scope, lambda: [])
    original = invoice_pdf()
    assertion = evidenced(
        {
            "classification": "finance.vendor_bill",
            "record": {"document_date": "2026-11-17"},
            "source_facts": {
                "supplier": {
                    "name": business["party"]["name"] if linked else "Example AI",
                    "kind": "organization",
                },
                "buyer_name": "Jose",
                "buyer_email": address,
                "currency_code": "EUR",
                "invoice_number": uuid4().hex,
                "printed_total": "180.00",
            },
        }
    )
    for citation in assertion["evidence"]:
        if citation["path"] == "/source_facts/buyer_name" or (
            linked and citation["path"] == "/source_facts/buyer_email"
        ):
            citation["part"] = "pdf-2-page-1"
    proposed = ImportCommand(
        actor_uid=finance.actor_uid,
        installation_uid=uuid4(),
        binding_generation=1,
        event_uid=uuid4(),
        default_operating_company_uid=company["uid"],
        assertion=assertion,
        invoice_file=invoice_upload("Invoice.pdf", "application/pdf", original),
    )
    assert workflow.run(proposed).status == "ready"
    saved = workflow.run(proposed.model_copy(update={"execute": True}))
    try:
        assert saved.status == "automatically_classified"
        assert saved.expense_uid and saved.expense_original
        assert saved.expense_original.sha256 == sha256(original).hexdigest()
        expense = EmployeeExpenses(finance, scope=scope)
        row = expense.get(saved.expense_uid)
        assert row["printed_buyer"] == "Jose"
        assert row["supplier_uid"] == (business["party"]["uid"] if linked else None)
        assert str(row["operating_company_uid"]) == str(company["uid"])
        assert str(row["person_uid"]) == person["uid"] if linked else row["person_uid"] is None
        monkeypatch.setattr(workflow, "buyer_companies", lambda _: [company])
        replay = workflow.run(proposed.model_copy(update={"execute": True}))
        assert replay.status == "already_exists"
        assert replay.expense_uid == saved.expense_uid
        assert replay.expense_original == saved.expense_original
    finally:
        finance.store.write(
            [
                delete(EmployeeExpenseSource).where(
                    EmployeeExpenseSource.uid == proposed.event_uid
                ),
                delete(AuditEvent).where(AuditEvent.record_uid == saved.expense_uid),
                delete(EmployeeExpense).where(EmployeeExpense.uid == saved.expense_uid),
            ]
        )
