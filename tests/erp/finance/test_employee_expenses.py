from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from uuid import UUID, uuid4

import pytest
from erp_mail_contracts.commands import InvoiceFileUpload
from sqlalchemy import delete, select
from tests.erp.mail_fixtures import invoice_pdf, invoice_upload

from src.erp.finance.employee_expenses import AUDIT_RESOURCE, EmployeeExpenses
from src.erp.finance.errors import FinanceError
from src.erp.finance.invoice_files import OriginalInvoice
from src.erp.finance.metatables import AuditEvent, EmployeeExpense, EmployeeExpenseSource


@pytest.fixture
def intake(business, monkeypatch, tmp_path):
    finance = business["service"]
    monkeypatch.setenv("FINANCE_LOCAL_ARTIFACT_DIR", str(tmp_path))
    data = invoice_pdf()
    original = OriginalInvoice.from_upload(
        InvoiceFileUpload.model_validate(invoice_upload("Original.pdf", "application/pdf", data))
    )
    args = {
        "company": business["company"],
        "original": original,
        "supplier_name": "Example AI",
        "supplier_reference": uuid4().hex,
        "printed_buyer": "A. Employee",
        "currency_code": "EUR",
        "total": "101.25",
    }
    try:
        yield EmployeeExpenses(finance), args, data
    finally:
        ids = [
            UUID(row["uid"])
            for row in finance.store.read(
                select(EmployeeExpense.uid).where(
                    EmployeeExpense.operating_company_uid == UUID(business["company"]["uid"]),
                    EmployeeExpense.supplier_reference == args["supplier_reference"],
                )
            )
        ]
        if ids:
            finance.store.write(
                [
                    delete(EmployeeExpenseSource).where(EmployeeExpenseSource.expense_uid.in_(ids)),
                    delete(AuditEvent).where(
                        AuditEvent.resource == AUDIT_RESOURCE, AuditEvent.record_uid.in_(ids)
                    ),
                    delete(EmployeeExpense).where(EmployeeExpense.uid.in_(ids)),
                ]
            )


def test_forwarded_original_is_one_draft_and_source_retries_validate_bytes(intake, business):
    expense, args, data = intake
    events = [uuid4(), uuid4()]
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda event: expense.register(event_uid=event, **args), events))
    first, second = results
    assert first["uid"] == second["uid"]
    assert {first["created"], second["created"]} == {True, False}
    row = expense.get(first["uid"])
    assert row["printed_buyer"] == args["printed_buyer"]
    assert row["person_link_status"] == "pending"
    assert "artifact_uid" not in row["original_document"]
    download = expense.download(row["uid"], row["original_document"]["uid"])
    assert download[1] == data
    assert row["original_document"]["sha256"] == sha256(data).hexdigest()

    retry = expense.register(event_uid=events[0], **{**args, "supplier_reference": "re-extracted"})
    assert retry["uid"] == first["uid"]
    assert retry["supplier_reference"] == args["supplier_reference"]
    changed = OriginalInvoice.from_upload(
        InvoiceFileUpload.model_validate(
            invoice_upload("Original.pdf", "application/pdf", data + b"different")
        )
    )
    with pytest.raises(FinanceError, match="different source evidence"):
        expense.register(event_uid=events[0], **{**args, "original": changed})
    audit = business["service"].store.read(
        select(AuditEvent.action).where(
            AuditEvent.resource == AUDIT_RESOURCE, AuditEvent.record_uid == UUID(row["uid"])
        )
    )
    assert audit == [{"action": "create"}]
