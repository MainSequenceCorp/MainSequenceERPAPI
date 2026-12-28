from uuid import UUID, uuid4

from erp_mail_contracts.commands import InvoiceFileUpload

from src.erp.finance.invoice_files import InvoiceFiles
from src.erp.finance.mail_import import BillImport
from tests.erp.mail_fixtures import INVOICE_PNG, invoice_upload
from tests.erp.mail_fixtures import command as fixture_command


def test_emailed_bill_requires_receipt_and_links_the_order(purchase, monkeypatch, tmp_path):
    monkeypatch.setenv("FINANCE_LOCAL_ARTIFACT_DIR", str(tmp_path))
    purchasing, base, finance = purchase["purchasing"], purchase["base"], purchase["finance"]
    order = purchase["confirm_purchase"](
        lines=[{"item_uid": purchase["service_item"]["uid"], "quantity": "1", "unit_price": "50"}]
    )
    supplier = base.get("parties", order["supplier_uid"])
    scope = uuid4()
    importer = BillImport(finance, base, scope, lambda: [], lambda: purchasing)
    command = fixture_command(
        actor_uid=finance.actor_uid,
        installation_uid=uuid4(),
        binding_generation=1,
        event_uid=uuid4(),
        assertion={
            "classification": "finance.vendor_bill",
            "record": {
                "document_date": "2026-11-15",
                "lines": [
                    {
                        "description": order["lines"][0]["description"],
                        "quantity": "1",
                        "unit_price": "50",
                    }
                ],
            },
            "source_facts": {
                "supplier": {"name": supplier["name"], "kind": supplier["kind"]},
                "buyer_name": order["company_name"],
                "invoice_number": "S-4711",
                "currency_code": order["currency_code"],
                "printed_total": "50",
                "purchase_order": order["name"],
            },
            "evidence": [],
        },
    )
    command = command.model_copy(
        update={
            "invoice_file": InvoiceFileUpload.model_validate(
                invoice_upload("Supplier invoice.png", "image/png", INVOICE_PNG)
            )
        }
    )
    result = importer.run(command)
    assert [i.path for i in result.issues] == ["bill.fulfillment"]
    assert not purchasing.get(order["uid"])["bill_uid"]
    purchasing.accept(
        order["uid"],
        order["lines"][0]["uid"],
        {"expected_version": order["version"], "request_uid": uuid4(), "reason": "Service checked"},
    )
    assert importer.run(command).status == "ready"
    assert not purchasing.get(order["uid"])["bill_uid"]
    command = command.model_copy(update={"reviewed": True, "execute": True})
    result = importer.run(command)
    assert result.status == "created_after_review"
    purchase["purchase_bills"].append(result.invoice_uid)
    assert UUID(purchasing.get(order["uid"])["bill_uid"]) == result.invoice_uid
    bill = finance.get("invoices", result.invoice_uid)
    assert bill["snapshot"]["supplier_reference"] == "S-4711"
    assert bill["due_date"] is None
    assert InvoiceFiles(finance, scope=scope).download(result.invoice_uid)[1] == INVOICE_PNG
    assert importer.run(command) == result
