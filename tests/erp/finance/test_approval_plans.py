"""Compile proposed Finance commands without any connection or write."""

from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from sqlalchemy.dialects import sqlite

from src.erp.finance import import_posting
from src.erp.finance.employee_expenses import EmployeeExpenses
from src.erp.finance.errors import FinanceError
from src.erp.finance.expense_settlement import settle
from src.erp.finance.invoice_files import InvoiceFiles
from src.erp.finance.ledger import Book
from src.erp.finance.schemas import ExpenseSettlement
from src.erp.finance.service import Service


def compile_plan(steps):
    return [getattr(item, "statement", item).compile(dialect=sqlite.dialect()) for item in steps]


def test_import_policy_denies_unapproved_and_compiles_one_balanced_post(monkeypatch):
    actor, company, supplier, currency, event = [uuid4() for _ in range(5)]
    finance = Service(Mock(), actor, {"finance.read", "finance.post"}, Mock())
    finance.store.read.return_value = []
    values = dict(
        operating_company_uid=company,
        party_uid=supplier,
        currency_uid=currency,
        document_date=date.today(),
        total="12",
        net_total="10",
        tax_total="2",
        kind="vendor",
        snapshot={"supplier_reference": "A"},
        created_by_uid=actor,
        name="Bill",
        state="draft",
    )
    command = SimpleNamespace(
        event_uid=event,
        reviewed=False,
        answers={},
        invoice_file=True,
        assertion=SimpleNamespace(
            source_facts=SimpleNamespace(
                invoice_number="A", printed_total="12", purchase_order=None
            ),
            record=SimpleNamespace(lines=[SimpleNamespace(tax_rate="20")]),
        ),
    )

    binding = dict(installation_uid=str(uuid4()), binding_generation=1)
    digest = "a" * 64
    policy = dict(
        actor_uid=str(actor),
        supplier_uid=str(supplier),
        currency_uid=str(currency),
        period_start="2026-01-01",
        period_end="2099-12-31",
        maximum="15",
        tax_rates=["20"],
        enabled=True,
        **binding,
    )
    from sqlalchemy import select

    rule = SimpleNamespace(current={}, version=0, guard=lambda: select(1))
    finance.dependencies.get.side_effect = lambda name, key: {
        "operating-companies": dict(uid=company, currency_uid=currency, version=1),
        "currencies": dict(uid=currency, code="EUR", minor_units=2, rounding="half_up", version=1),
    }[name]
    monkeypatch.setattr(import_posting, "policy", lambda *_: rule)
    monkeypatch.setattr(import_posting, "enrollment", lambda *_: binding)
    monkeypatch.setattr(
        import_posting,
        "resolution",
        lambda *_, **kw: dict(
            decision="verified", canonical_party_uid=str(supplier), reason="verified"
        ),
    )
    monkeypatch.setattr(
        import_posting,
        "capture",
        lambda *_: dict(
            actor_uid=str(actor),
            event_uid=str(event),
            printed_total="12",
            original_sha256=digest,
            complete=True,
            origin="human_correction" if command.reviewed else "automatic",
            **binding,
        ),
    )
    owner = SimpleNamespace(finance=finance, scope=uuid4(), review_origin=None)
    lines = [dict(uid=uuid4(), description="Repair", total="12", tax_rate="20", tax_total="2")]

    def plan():
        return import_posting.plan_import(
            owner,
            command,
            values,
            SimpleNamespace(digest=digest),
            {"sha256": digest},
            command.assertion.record,
            known_supplier=True,
            planned_lines=lines,
        )

    assert not plan() and values["snapshot"]["import_posting"]["reason"] == "manual"
    rule.current, rule.version = policy, 1
    compiled = compile_plan(plan())
    postings = [step.params for step in compiled if "amount_m0" in step.params]
    assert len(postings) == 1
    assert {v for k, v in postings[0].items() if k.startswith("amount")} == {
        "10.00",
        "2.00",
        "-12.00",
    }
    command.reviewed = True
    assert not plan()
    command.reviewed = False
    finance.capabilities.remove("finance.post")
    assert not plan()
    finance.capabilities.add("finance.post")
    finance.store.read.return_value = [{"uid": str(uuid4())}]
    assert not plan()


@pytest.mark.parametrize("company_paid", [True, False])
def test_expense_command_plan_guards_scope_and_payer(monkeypatch, company_paid):
    actor, uid, company, person, employee, currency, scope, supplier = [uuid4() for _ in range(8)]
    store = Mock(local_only=True, data_source_uid=str(uuid4()))
    store.read.return_value = []
    finance = Service(store, actor, {"finance.post", "finance.read"}, Mock())
    finance.dependencies.get.side_effect = lambda name, key: {
        "parties": dict(kind="person", version=1),
        "operating-companies": dict(currency_uid=str(currency), version=1),
        "currencies": dict(code="EUR", minor_units=2, rounding="half_up", version=1),
    }[name]
    row = dict(
        settlement=None,
        version=1,
        operating_company_uid=str(company),
        state="draft",
        person_uid=str(person),
        employee_uid=str(employee),
        supplier_uid=str(supplier),
        document_date=date.today(),
        currency_code="EUR",
        total="12.00",
        original_document={"sha256": "b" * 64},
    )
    monkeypatch.setattr(EmployeeExpenses, "_row", lambda *_: row)
    monkeypatch.setattr(EmployeeExpenses, "get", lambda *_: row)
    monkeypatch.setattr(InvoiceFiles, "read_bytes", lambda *_: None)
    movement = dict(
        bank_account_uid=str(uuid4()),
        booking_date=date.today(),
        uid=str(uuid4()),
        party_uid=str(supplier),
        version=1,
        state="unmatched",
        signed_amount="-12.00",
        payment_uid=None,
        currency_code="EUR",
    )
    account = {"company_uid": str(company)}
    from src.erp.finance.bank_charges import BankCharges

    monkeypatch.setattr(BankCharges, "movement", lambda *_: movement)
    monkeypatch.setattr(BankCharges, "account", lambda *_: account)
    monkeypatch.setattr(
        BankCharges,
        "validate_movement",
        lambda *_: SimpleNamespace(
            currency_code="EUR", signed_amount=movement["signed_amount"], booking_date=date.today()
        ),
    )

    def perform(action, **changes):
        request = ExpenseSettlement(
            expected_version=row["version"],
            action=action,
            request_uid=uuid4(),
            evidence_reference="verified",
            **changes,
        )
        return settle(finance, scope, uid, request, plan_employee=lambda **kw: (employee, []))

    finance.capabilities.remove("finance.post")
    with pytest.raises(FinanceError, match="access"):
        perform("personal_outlay")
    finance.capabilities.add("finance.post")
    row["employee_uid"] = None
    with pytest.raises(FinanceError, match="Employee"):
        perform("personal_outlay")
    row["employee_uid"] = str(employee)
    details = dict(movement_uid=movement["uid"], expected_movement_version=1, payee_uid=supplier)
    account["company_uid"] = str(uuid4())
    with pytest.raises(FinanceError, match="company"):
        perform("company_paid", **details)
    account["company_uid"] = str(company)
    store.write.assert_not_called()
    if company_paid:
        perform("company_paid", **details)
    else:
        perform("personal_outlay")
    store.write.assert_called_once()
    steps = compile_plan(store.write.call_args.args[0])
    result = next(s.params for s in steps if "settlement" in s.params)
    assert result["state"] == ("settled" if company_paid else "reimbursable")
    assert result["settlement"]["funding"] == ("company" if company_paid else "personal")
    assert {v for k, v in steps[-1].params.items() if k.startswith("amount")} == {"12.00", "-12.00"}

    row.update(state=result["state"], settlement=result["settlement"], version=2)
    if not company_paid:
        movement.update(signed_amount="-5.00", party_uid=str(person))
        details.update(payee_uid=person)
        perform("reimburse", **details)
        partial = next(
            s.params
            for s in compile_plan(store.write.call_args.args[0])
            if "settlement" in s.params
        )
        assert partial["state"] == "partial"
        assert partial["settlement"]["outstanding"] == "7.00"
        row.update(state="partial", settlement=partial["settlement"], version=3)
        movement["signed_amount"] = "-8.00"
        with pytest.raises(FinanceError, match="balance"):
            perform("reimburse", **details)
    movement.update(version=2, state="expense_settled")
    monkeypatch.setattr(
        Book,
        "origin",
        lambda self, resource, record: [
            dict(
                uid=uuid4(),
                resource=resource,
                record_uid=record,
                company_uid=company,
                phase="post",
                reference="Receipt",
                source_uid=uid,
                source_version=1,
                accounting_date=date.today(),
            )
        ],
    )
    monkeypatch.setattr(
        Book,
        "original_lines",
        lambda *_: [
            dict(
                account_label=role,
                account_role=role,
                amount=amount,
                account_uid=uuid4(),
                description="",
                party_uid=person,
                source_line_uid=None,
            )
            for role, amount in [("expense", "12.00"), ("bank", "-12.00")]
        ],
    )
    perform("reverse")
    reversed_plan = compile_plan(store.write.call_args.args[0])
    draft = next(s.params for s in reversed_plan if "settlement" in s.params)
    assert draft["state"] == "draft"
    assert draft["settlement"].keys() == {"history"}
    assert any(step.params.get("state") == "unmatched" for step in reversed_plan)
    assert {
        v for step in reversed_plan for k, v in step.params.items() if k.startswith("phase")
    } == {"void"}


def test_supplier_match_rejects_ambiguous_names_and_conflicting_tax_ids():
    from src.erp.finance.employee_expense_import import verified_supplier

    base = Mock()
    source = SimpleNamespace(name="Example vendor", kind="organization", tax_identifier="XY-1")
    candidate = dict(uid=uuid4(), version=1, identity={"tax_identifier": "XY-1"})
    base.store.read.return_value = [candidate]
    assert verified_supplier(base, source) == candidate
    base.store.read.return_value = [candidate, {**candidate, "uid": uuid4()}]
    assert verified_supplier(base, source) is None
    base.store.read.return_value = [candidate]
    source.tax_identifier = "XY-2"
    assert verified_supplier(base, source) is None
    source.kind = "person"
    assert verified_supplier(base, source) is None
    base.store.write.assert_not_called()
