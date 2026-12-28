"""Vendor bill evidence must survive round trips without a fabricated price."""

from hashlib import sha256
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import select
from tests.erp.mail_fixtures import command, invoice_pdf, invoice_upload

from src.erp.finance.invoice_files import InvoiceFiles
from src.erp.finance.mail_import import BillImport
from src.erp.finance.metatables import Invoice, Payment

AMOUNT = {"description": "Service", "line_amount": "10.00", "amount_basis": "net", "tax_rate": "0"}


def example(business, lines, total):
    finance = business["service"]
    event = uuid4()
    pdf = invoice_pdf("Service", f"Invoice {event}", f"Total EUR {total}")
    request = command(
        actor_uid=finance.actor_uid,
        installation_uid=uuid4(),
        binding_generation=1,
        event_uid=event,
        execute=False,
        invoice_file=invoice_upload("bill.pdf", "application/pdf", pdf),
        assertion={
            "classification": "finance.vendor_bill",
            "record": {"document_date": "2026-11-10", "lines": lines},
            "source_facts": {
                "supplier": {"kind": "organization", "name": business["party"]["name"]},
                "buyer_name": business["company"]["name"],
                "invoice_number": str(event),
                "currency_code": business["currency"]["code"],
                "printed_total": total,
            },
        },
    )
    return request, pdf


@pytest.mark.parametrize(
    ("lines", "total", "net"),
    [
        ([dict(AMOUNT, quantity="3")], "10.00", "10.00"),
        ([AMOUNT], "10.00", "10.00"),
        ([dict(AMOUNT, discount="15", tax_rate="20")], "12.00", "10.00"),
        (
            [
                dict(AMOUNT, amount_basis="gross", tax_rate="20"),
                {"description": "Hours", "quantity": "2", "unit_price": "4"},
            ],
            "18.00",
            "16.33",
        ),
    ],
)
def test_original_amount_survives_replay(business, monkeypatch, tmp_path, lines, total, net):
    monkeypatch.setenv("FINANCE_LOCAL_ARTIFACT_DIR", str(tmp_path))
    finance = business["service"]
    scope = UUID(finance.store.data_source_uid)
    importer = BillImport(finance, business["base"], scope, lambda: [])
    request, pdf = example(business, lines, total)
    assert importer.run(request).status == "ready"
    assert not finance.store.read(select(Invoice.uid).where(Invoice.uid == request.event_uid))
    request.execute = True
    result = importer.run(request)
    uid = result.invoice_uid
    assert uid == request.event_uid
    business["documents"].append(("invoices", uid))
    row = finance.get("invoices", uid)
    assert row["state"] == "draft" and row["due_date"] is None
    assert row["total"] == total and row["net_total"] == net
    first = row["lines"][0]
    assert first["line_amount"] == "10.00" and first["unit_price"] is None
    assert first["quantity"] == lines[0].get("quantity")
    assert first["amount_basis"] == lines[0]["amount_basis"]
    assert importer.run(request) == result
    assert importer.run(request.model_copy(update={"event_uid": uuid4()})).invoice_uid == uid
    assert finance.get("invoices", uid) == row
    descriptor, body = InvoiceFiles(finance, scope=scope).download(uid)
    assert body == pdf and descriptor["sha256"] == sha256(pdf).hexdigest()
    assert not finance.store.read(
        select(Payment.uid).where(Payment.operating_company_uid == UUID(business["company"]["uid"]))
    )
    calculated, _ = finance.prepare("invoices", finance.draft_payload("invoices", row), uid)
    assert calculated["total"] == total


def test_incomplete_or_conflicting_amounts_stay_in_review(business):
    finance = business["service"]
    importer = BillImport(finance, business["base"], uuid4(), lambda: [])
    for change, total in [
        ({"amount_basis": None}, "10.00"),
        ({"tax_rate": None}, "10.00"),
        ({"unit_price": "4"}, "10.00"),
        ({"line_amount": "10.001"}, "10.00"),
        ({}, "9.99"),
        ({}, None),
    ]:
        request, _ = example(business, [{**AMOUNT, **change}], total)
        request.execute = True
        assert importer.run(request).status == "needs_review"
        assert not finance.store.read(select(Invoice.uid).where(Invoice.uid == request.event_uid))
    request, _ = example(business, [AMOUNT], "10.00")
    evidence = next(c for c in request.assertion.evidence if c.path.endswith("/line_amount"))
    evidence.quote = "100.00"
    with pytest.raises(ValidationError, match="cited text"):
        type(request).model_validate(request.model_dump())


@pytest.mark.parametrize(
    "outcome", ["manual", "approved", "authority_required", "no_capability", "period_or_limit", "tax_review"]
)
def test_opt_in_import_posting_is_separate_from_payment(business, monkeypatch, tmp_path, outcome):
    from src.erp.finance import import_posting

    from src.erp.finance.bank_charges import BankCharges

    monkeypatch.setenv("FINANCE_LOCAL_ARTIFACT_DIR", str(tmp_path))
    finance = business["service"]
    scope = UUID(finance.store.data_source_uid)
    importer = BillImport(finance, business["base"], scope, lambda: [])
    request, _ = example(business, [AMOUNT], "10.00")
    # Simulate the installed source and verified Directory identity, leaving
    # the policy, evidence checks, journal and transaction on real storage.
    monkeypatch.setattr(import_posting, "enrollment", lambda *_: dict(
        installation_uid=str(request.installation_uid), binding_generation=request.binding_generation,
    ))
    monkeypatch.setattr(import_posting, "resolution", lambda *_, **kw: dict(
        decision="verified", canonical_party_uid=business["party"]["uid"],
        version=1, issuer_version=1, reason="verified",
    ))
    policy = dict(
        request_uid=uuid4(), expected_version=0, enabled=True, reason="Fixture approval",
        actor_uid=str(finance.actor_uid),
        operating_company_uid=business["company"]["uid"],
        supplier_uid=business["party"]["uid"],
        currency_uid=business["currency"]["uid"],
        period_start="2026-01-01",
        period_end="2099-12-31",
        maximum="100",
        tax_rates=["0"],
    )
    if outcome == "period_or_limit":
        policy["maximum"] = "9"
    if outcome == "tax_review":
        policy["tax_rates"] = ["20"]
    def authorize():
        return import_posting.policy_view(finance, scope, UUID(policy["operating_company_uid"]),
                                          import_posting.PostingRule(**policy))
    if outcome == "authority_required":
        with monkeypatch.context() as context:
            approver = uuid4()
            context.setattr(finance, "actor_uid", approver)
            policy["actor_uid"] = str(approver)
            authorize()
    elif outcome != "manual":
        authorize()
    if outcome == "no_capability":
        monkeypatch.setattr(finance, "capabilities", finance.capabilities - {"finance.post"})
    assert importer.run(request).status == "ready"
    assert not finance.store.read(select(Invoice.uid).where(Invoice.uid == request.event_uid))
    request.execute = True
    result = importer.run(request)
    assert result.invoice_uid == request.event_uid
    business["documents"].append(("invoices", result.invoice_uid))
    assert importer.run(request) == result
    row = finance.get("invoices", result.invoice_uid)
    reason = {"no_capability": "authority_required", "period_or_limit": "amount_limit"}.get(outcome, outcome)
    assert row["snapshot"]["import_posting"]["reason"] == reason
    assert row["state"] == ("posted" if outcome == "approved" else "draft")
    assert len(row["postings"]) == (2 if outcome == "approved" else 0)
    assert not row["allocations"] and row["payment_status"] == "unpaid"
    account = {"company_uid": policy["operating_company_uid"], "currency_uid": policy["currency_uid"]}
    matches = finance.store.read(
        select(Invoice.uid).where(
            *BankCharges.records(Invoice, account, [UUID(policy["supplier_uid"])])
        )
    )
    assert bool(matches) == (outcome == "approved")
    if outcome == "manual":
        # A late policy change cannot auto-post an earlier draft on replay.
        authorize()
        assert importer.run(request) == result
        assert finance.get("invoices", result.invoice_uid)["state"] == "draft"
        finance.transition("invoices", row["uid"], "post", row["version"])
        assert finance.store.read(select(Invoice.uid).where(
            *BankCharges.records(Invoice, account, [UUID(policy["supplier_uid"])])
        )) == [{"uid": row["uid"]}]
