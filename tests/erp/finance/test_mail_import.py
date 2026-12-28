from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from tests.erp.mail_fixtures import command as fixture_command

from src.erp.finance.mail_import import BillImport
from src.erp.finance.metatables import Invoice


@pytest.mark.parametrize("missing_due_date", [True, False])
def test_directory_approval_then_bill_and_replay(business, missing_due_date):
    finance, base = business["service"], business["base"]
    party_name = f"Alba {uuid4().hex} GmbH"
    importer = BillImport(finance, base, uuid4(), lambda: [])
    facts = {
        "supplier": {"name": party_name, "kind": "organization"},
        "buyer_name": business["company"]["name"],
        "currency_code": business["currency"]["code"],
        "invoice_number": "S-4711",
        "printed_total": "240.00",
    }
    record = {
        "document_date": "2026-11-10",
        "lines": [{"description": "Pump service", "quantity": "2", "unit_price": "120.00"}],
    }
    if not missing_due_date:
        record["due_date"] = "2026-12-10"
    event_uid = uuid4()
    command = fixture_command(
        actor_uid=finance.actor_uid,
        installation_uid=uuid4(),
        binding_generation=1,
        event_uid=event_uid,
        execute=True,
        assertion={
            "classification": "finance.vendor_bill",
            "record": record,
            "source_facts": facts,
            "evidence": [],
        },
    )
    own_party = None
    try:
        pending = importer.run(command)
        assert pending.status == "needs_review"
        assert not finance.store.read(select(Invoice.uid).where(Invoice.uid == event_uid))
        supplier = base.save("parties", {"name": party_name, "kind": "organization"})
        own_party = UUID(supplier["uid"])
        result = importer.run(command)
        assert result.status == "automatically_classified"
        assert result.party_uid == own_party
        business["documents"].append(("invoices", result.invoice_uid))
        invoice = finance.get("invoices", result.invoice_uid)
        assert invoice["state"] == "draft"
        assert invoice["due_date"] == record.get("due_date")
        assert UUID(invoice["party_uid"]) == own_party
        assert importer.run(command) == result
        duplicate = importer.run(command.model_copy(update={"event_uid": uuid4()}))
        assert duplicate.status == "already_exists"
        assert duplicate.invoice_uid == event_uid
        if not missing_due_date:
            survivor = business["merge_supplier"](base.get("parties", own_party))
            after_merge = importer.run(command.model_copy(update={"event_uid": uuid4()}))
            assert after_merge.status == "already_exists" and after_merge.invoice_uid == event_uid
            assert finance.get("invoices", event_uid)["party_name"] == party_name
            assert base.get("parties", own_party)["uid"] == survivor["uid"]
    finally:
        if own_party:
            # The fixture removes the invoice before its referenced party.
            business["import_parties"].append(own_party)


def test_review_validates_a_supplied_due_date_and_still_requires_line_prices(business):
    finance, base = business["service"], business["base"]
    event_uid = uuid4()
    importer = BillImport(finance, base, uuid4(), lambda: [])
    command = fixture_command(
        actor_uid=finance.actor_uid,
        installation_uid=uuid4(),
        binding_generation=1,
        event_uid=event_uid,
        execute=True,
        reviewed=True,
        assertion={
            "classification": "finance.vendor_bill",
            "record": {
                "document_date": "2026-11-10",
                "lines": [{"description": "Pump service", "quantity": "2"}],
            },
            "source_facts": {
                "supplier": {"name": business["party"]["name"], "kind": "organization"},
                "buyer_name": business["company"]["name"],
                "currency_code": business["currency"]["code"],
                "invoice_number": "REVIEW-11",
                "printed_total": "240.00",
            },
            "evidence": [],
        },
    )
    assert [issue.path for issue in importer.run(command).issues] == ["bill.lines.0.unit_price"]
    reviewed = command.model_copy(update={"answers": {
        "bill.lines.0.unit_price": "120.00", "bill.due_date": "2026-11-09"
    }})
    result = importer.run(reviewed)
    assert result.status == "needs_review"
    assert [issue.path for issue in result.issues] == ["bill.due_date"]
    assert not finance.store.read(select(Invoice.uid).where(Invoice.uid == event_uid))
    reviewed.answers["bill.due_date"] = "2026-12-10"
    business["documents"].append(("invoices", event_uid))
    assert importer.run(reviewed).status == "created_after_review"
    assert finance.get("invoices", event_uid)["due_date"] == "2026-12-10"


def test_sent_reconciles_only_a_posted_customer_invoice(business):
    finance = business["service"]
    row = business["new"](kind="customer")
    importer = BillImport(finance, business["base"], uuid4(), lambda: [])
    cmd = fixture_command(
        stream="sent",
        actor_uid=finance.actor_uid,
        installation_uid=uuid4(),
        binding_generation=1,
        event_uid=uuid4(),
        execute=True,
        assertion={
            "classification": "finance.customer_invoice",
            "record": {},
            "source_facts": {
                "invoice_number": row["name"],
                "issuer_name": row["company_name"],
                "customer_name": row["party_name"],
                "printed_total": row["total"],
            },
            "evidence": [],
        },
    )
    assert importer.run(cmd).status == "needs_review"
    finance.transition("invoices", row["uid"], "post", row["version"])
    result = importer.run(cmd)
    assert result.status == "already_exists" and result.invoice_uid == UUID(row["uid"])
    assert not finance.store.read(select(Invoice.uid).where(Invoice.uid == cmd.event_uid))


def test_matching_a_known_supplier_needs_no_new_party_fields(business):
    from src.erp.base.mail_import import plan_party

    party = business["base"].get("parties", business["company"]["party_uid"])
    result = plan_party(
        business["base"], uuid4(), "supplier", "/source_facts/supplier", {"name": party["name"]}, {}
    )
    assert result.issues == []
    assert result.decision.action == "match" and str(result.decision.uid) == str(party["uid"])
