from hashlib import sha256
from uuid import UUID, uuid4

import pytest
from erp_mail_contracts import ImportCommand
from erp_mail_contracts.collection_terms import collection_method
from erp_mail_contracts.registry import binding_for
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import select
from tests.erp.mail_fixtures import evidenced, invoice_pdf, invoice_upload

from api.erp.finance import main
from api.erp.finance.local import create_app
from src.erp.finance.collection_methods import KIND, CollectionChange, change_method
from src.erp.finance.decisions import Journal
from src.erp.finance.errors import FinanceError
from src.erp.finance.invoice_files import InvoiceFiles, OriginalInvoice
from src.erp.finance.mail_import import BillImport
from src.erp.finance.metatables import Invoice, Payment

AUTO = "The amount will be charged automatically."
TRANSFER = "Please pay by bank transfer."
ROOT = "/api/finance/v1/invoices/"


def assertion(record, facts, quote=AUTO):
    data = evidenced(
        {"record": record, "source_facts": facts, "classification": "finance.vendor_bill"}
    )
    for citation in data["evidence"]:
        if citation["path"] == "/record/collection_method":
            citation.update(quote=quote, part="pdf-1-page-1")
    return data


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        (AUTO, "automatic_charge"),
        ("We will automatically charge your card.", "automatic_charge"),
        ("Payment method: SEPA direct debit", "direct_debit"),
        (TRANSFER, "bank_transfer"),
        ("Payment method: credit card", "card"),
        ("Please pay in cash", "cash"),
        ("Paid by card. Receipt issued.", None),
        ("Already paid by direct debit.", None),
        ("The amount will automatically be charged.", "automatic_charge"),
        ("You will be charged to your payment method on file.", "automatic_charge"),
        ("Payment due on 2026-12-01. Bank details enclosed.", None),
        ("This invoice will not be charged automatically.", None),
        ("You can pay by card.", None),
        ("Please pay by bank transfer or in cash.", None),
        (AUTO + " " + TRANSFER, None),
    ],
)
def test_explicit_terms_only(line, expected):
    assert collection_method(line) == expected
    if expected:
        event = binding_for("inbox", "finance.vendor_bill").assertion_type()
        parsed = event.model_validate(assertion({"collection_method": expected}, {}, line))
        parsed.verify({"pdf-1-page-1": line, "fixture": "finance.vendor_bill"})
        assert parsed.record.collection_method == expected


def test_vendor_only_citations_and_legacy_wire():
    context = dict(
        actor_uid=uuid4(), installation_uid=uuid4(), binding_generation=1, event_uid=uuid4()
    )
    legacy = ImportCommand(**context, assertion=assertion({}, {}))
    assert legacy.contract_version == "1" and legacy.assertion.record.collection_method is None
    assert "collection_method" not in legacy.model_dump()["assertion"]["record"]
    assert "collection_method" in binding_for("inbox", "finance.vendor_bill").fields
    record = {"collection_method": "automatic_charge"}
    for invalid in (
        assertion({"collection_method": "paid"}, {}),
        assertion(record, {}, TRANSFER),
        assertion(record, {}, "Payment due."),
        {**assertion(record, {}), "evidence": []},
        {**assertion(record, {}), "classification": "finance.customer_invoice"},
    ):
        with pytest.raises(ValidationError):
            ImportCommand(**context, assertion=invalid)
    cmd = ImportCommand(**context, assertion=assertion(record, {}))
    with pytest.raises(ValueError):
        cmd.assertion.verify({"pdf-1-page-1": TRANSFER, "fixture": "finance.vendor_bill"})


@pytest.fixture
def import_bill(business, tmp_path, monkeypatch):
    monkeypatch.setenv("FINANCE_LOCAL_ARTIFACT_DIR", str(tmp_path))
    finance = business["service"]
    scope = UUID(finance.store.data_source_uid)
    importer = BillImport(finance, business["base"], scope, lambda: [])

    def create(*original, cited=True):
        invoice_uid = uuid4()
        record = {
            "document_date": "2026-11-10",
            "lines": [
                {
                    "description": "Pump service",
                    "quantity": "1",
                    "unit_price": "120",
                    "tax_rate": "0",
                }
            ],
        }
        if cited:
            record["collection_method"] = "automatic_charge"
        facts = {
            "supplier": {"name": business["party"]["name"], "kind": "organization"},
            "buyer_name": business["company"]["name"],
            "currency_code": business["currency"]["code"],
            "invoice_number": str(invoice_uid),
            "printed_total": "120.00",
        }
        cmd = ImportCommand(
            actor_uid=finance.actor_uid,
            installation_uid=uuid4(),
            binding_generation=1,
            event_uid=invoice_uid,
            assertion=assertion(record, facts),
            invoice_file=invoice_upload("Bill.pdf", "application/pdf", invoice_pdf(*original)),
        )
        assert importer.run(cmd).status == "ready"
        assert not finance.store.read(select(Invoice.uid).where(Invoice.uid == invoice_uid))
        assert not Journal(finance, scope, KIND, invoice_uid).version
        business["documents"].append(("invoices", invoice_uid))
        cmd.execute = True
        result = importer.run(cmd)
        assert result.invoice_uid == invoice_uid
        return importer, cmd, finance.get("invoices", invoice_uid)

    return create


def payload(bill, **changes):
    return {
        "operating_company_uid": bill["operating_company_uid"],
        "expected_invoice_version": bill["version"],
        "expected_version": bill["collection_method_version"],
        "request_uid": str(uuid4()),
        "action": "backfill",
        **changes,
    }


def financial_fields(row):
    return {k: v for k, v in row.items() if not k.startswith("collection_method")}


def test_cited_term_is_separate_from_settlement(business, import_bill):
    finance = business["service"]
    importer, cmd, bill = import_bill(AUTO)
    assert bill["collection_method"] == "automatic_charge"
    assert bill["collection_method_source"] == "mail"
    assert bill["collection_method_version"] == 1
    assert bill["collection_method_evidence"]["event_uid"] == bill["uid"]
    assert AUTO not in str(bill)
    assert bill["due_date"] is None and bill["payment_status"] == "unpaid"
    assert bill["state"] == "draft" and bill["allocated"] == "0"
    assert bill["allocations"] == bill["postings"] == []
    assert not finance.store.read(
        select(Payment.uid).where(
            Payment.operating_company_uid == UUID(bill["operating_company_uid"])
        )
    )
    assert importer.run(cmd).invoice_uid == cmd.event_uid
    assert finance.get("invoices", bill["uid"]) == bill
    posted = finance.transition("invoices", bill["uid"], "post", bill["version"])
    pay = business["new"]("payments", kind="vendor")
    pay = finance.transition("payments", pay["uid"], "post", pay["version"])
    assert "collection_method" not in pay
    partial = finance.allocate(
        dict(
            request_uid=uuid4(),
            invoice_uid=bill["uid"],
            payment_uid=pay["uid"],
            amount="40",
            expected_invoice_version=posted["version"],
            expected_payment_version=pay["version"],
        )
    )
    row = partial["invoice"]
    assert row["payment_status"] == "partial" and row["collection_method"] == "automatic_charge"
    command = CollectionChange(
        **payload(row, action="correct", collection_method="direct_debit", execute=True)
    )
    assert change_method(finance, cmd.event_uid, command)["collection_method"] == "direct_debit"
    assert financial_fields(finance.get("invoices", cmd.event_uid)) == financial_fields(row)
    assert importer.run(cmd).invoice_uid == cmd.event_uid
    reversed_row = finance.reverse_allocation(
        partial["allocation_uid"], row["version"], partial["payment"]["version"]
    )["invoice"]
    assert reversed_row["payment_status"] == "unpaid"
    assert reversed_row["collection_method"] == "direct_debit"
    void = finance.transition("invoices", bill["uid"], "void", reversed_row["version"], "Test end")
    assert void["payment_status"] == "void" and void["collection_method"] == "direct_debit"
    with pytest.raises(FinanceError, match="decision changed") as exc:
        change_method(finance, cmd.event_uid, CollectionChange(**payload(void, execute=True)))
    assert exc.value.code == "void_invoice"


def test_preview_backfill_correction_and_recovery_http(business, import_bill, monkeypatch):
    finance = business["service"]
    importer, cmd, before = import_bill(AUTO, cited=False)
    assert before["collection_method"] is None
    files = InvoiceFiles(finance)
    original = files.download(cmd.event_uid)
    docs = files.list_documents(cmd.event_uid)
    path = ROOT + before["uid"] + "/"
    change = path + "collection-method/"
    with TestClient(
        create_app(), base_url="http://localhost", client=("127.0.0.1", 49092)
    ) as client:
        preview = payload(before)
        response = client.put(change, json=preview)
        assert response.status_code == 200, response.text
        assert response.json()["proposed_method"] == "automatic_charge"
        assert finance.get("invoices", cmd.event_uid) == before
        confirmed = {**preview, "execute": True}
        assert (
            client.put(change, json={**confirmed, "expected_invoice_version": 99}).status_code
            == 409
        )
        assert (
            client.put(
                change, json={**confirmed, "operating_company_uid": str(uuid4())}
            ).status_code
            == 409
        )
        with monkeypatch.context() as denial:
            denial.setattr(
                main, "actor_and_capabilities", lambda **_: (finance.actor_uid, {"finance.read"})
            )
            assert client.put(change, json=confirmed).status_code == 403
        assert finance.get("invoices", cmd.event_uid) == before
        saved = client.put(change, json=confirmed)
        assert saved.status_code == 200, saved.text
        assert client.put(change, json=confirmed).json() == saved.json()
        assert (
            client.put(change, json={**confirmed, "request_uid": str(uuid4())}).status_code == 409
        )
        detail = client.get(path).json()
        item = client.get(ROOT, params={"search": before["name"]}).json()["items"][0]
        for row in (detail, item):
            assert row["collection_method"] == "automatic_charge"
            assert row["collection_method_source"] == "original"
            assert row["collection_method_version"] == 1
        assert financial_fields(detail) == financial_fields(before)
        clear = payload(detail, action="correct", collection_method=None, execute=True)
        assert client.put(change, json=clear).json()["collection_method"] is None
        current = client.get(path).json()
        assert current["collection_method_source"] == "manual"
        assert client.put(change, json=confirmed).json()["collection_method"] is None
        assert (
            client.put(change, json=payload(current, execute=True)).json()["status"] == "preserved"
        )
        assert client.put(change, json={**clear, "collection_method": "cash"}).status_code == 409
        assert importer.run(cmd).invoice_uid == cmd.event_uid
        assert client.get(path).json() == current
    assert files.download(cmd.event_uid) == original
    assert files.list_documents(cmd.event_uid) == docs
    assert Journal(finance, importer.scope, KIND, cmd.event_uid).version == 2


def test_contradiction_and_replaced_original(business, import_bill):
    finance = business["service"]
    _, cmd, conflict = import_bill(AUTO, TRANSFER)
    assert conflict["collection_method"] is None
    attempted = change_method(
        finance, cmd.event_uid, CollectionChange(**payload(conflict, execute=True))
    )
    assert attempted["status"] == "unknown"
    assert finance.get("invoices", cmd.event_uid) == conflict
    _, cmd, known = import_bill(AUTO)
    files = InvoiceFiles(finance)
    content = invoice_pdf(TRANSFER)
    replacement = OriginalInvoice(
        "corrected.pdf", "application/pdf", content, sha256(content).hexdigest()
    )
    changed = files.change_document(
        cmd.event_uid,
        files.original_uid(cmd.event_uid),
        "replace",
        uuid4(),
        known["version"],
        replacement,
    )
    assert changed["collection_method"] is None
    assert changed["collection_method_version"] == 1
    assert (
        finance.collection("invoices", search=known["name"])["items"][0]["collection_method"]
        is None
    )


def test_legacy_draft_put_preserves_method_and_source(business, import_bill):
    finance = business["service"]
    importer, cmd, before = import_bill(AUTO)
    path = ROOT + before["uid"] + "/"
    legacy = finance.draft_payload("invoices", before)
    legacy.pop("due_date")
    legacy.update(expected_version=before["version"], notes="Reviewed old-style draft")
    assert not any(name.startswith("collection_method") for name in legacy)
    with TestClient(
        create_app(), base_url="http://localhost", client=("127.0.0.1", 49092)
    ) as client:
        response = client.put(path, json=legacy)
        assert response.status_code == 200, response.text
        assert response.json()["version"] == before["version"] + 1
        assert response.json()["notes"] == legacy["notes"]
        assert (
            client.put(
                path,
                json={
                    **legacy,
                    "expected_version": before["version"] + 1,
                    "collection_method": None,
                },
            ).status_code
            == 422
        )
        assert importer.run(cmd).invoice_uid == cmd.event_uid
        reread = client.get(path).json()
        item = client.get(ROOT, params={"search": before["name"]}).json()["items"][0]
        for field in ("collection_method", "collection_method_source", "collection_method_version"):
            assert response.json()[field] == reread[field] == item[field] == before[field]
        assert reread["collection_method_evidence"] == before["collection_method_evidence"]
        assert reread["invoice_file"] == before["invoice_file"]
        assert "collection_method_evidence" not in item
        assert reread["payment_status"] == "unpaid"
        assert Journal(finance, importer.scope, KIND, cmd.event_uid).version == 1
