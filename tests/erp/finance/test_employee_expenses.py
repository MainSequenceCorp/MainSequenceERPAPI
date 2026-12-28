from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from uuid import UUID, uuid4

import pytest
from erp_mail_contracts.commands import InvoiceFileUpload
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from tests.erp.finance.test_bank_charges import booked, peer, request_body  # noqa: F401
from tests.erp.mail_fixtures import invoice_pdf, invoice_upload

from api.erp.finance import main
from api.erp.finance.local import create_app
from src.erp.finance.employee_expenses import AUDIT_RESOURCE, EmployeeExpenses
from src.erp.finance.errors import FinanceError
from src.erp.finance.invoice_files import InvoiceFiles, OriginalInvoice
from src.erp.finance.metatables import AuditEvent, EmployeeExpense, EmployeeExpenseSource
from src.erp.people.dependencies import Dependencies
from src.erp.people.metatables import AuditEvent as PeopleAudit
from src.erp.people.metatables import Employee
from src.erp.people.service import Service as People
from src.erp.people.store import Store as PeopleStore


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


def test_expense_read_download_and_versioned_person_correction(intake, business, monkeypatch):
    expense, args, data = intake
    row = expense.register(event_uid=uuid4(), **args)
    base = business["base"]
    finance = business["service"]
    person = base.save("parties", {"name": "Corrected employee " + uuid4().hex, "kind": "person"})
    business["import_parties"].append(UUID(person["uid"]))
    people = People(
        PeopleStore(local_only=True),
        finance.actor_uid,
        {"people.read", "people.write"},
        Dependencies(base),
    )
    employee = people.register_workspace_employee(
        person_uid=person["uid"],
        operating_company_uid=row["operating_company_uid"],
        operation_uid=uuid4(),
    )
    try:
        root = "/api/finance/v1/"
        path = root + "employee-expenses/" + row["uid"] + "/"
        download_path = path + "documents/" + row["original_document"]["uid"] + "/"
        payload = {"expected_version": 1, "person_uid": person["uid"]}
        with TestClient(
            create_app(), base_url="http://localhost", client=("127.0.0.1", 49092)
        ) as client:
            assert client.get(path).json() == expense.get(row["uid"])
            listed = client.get(
                root + "employee-expenses/", params={"search": row["supplier_reference"]}
            ).json()
            assert [item["uid"] for item in listed["items"]] == [row["uid"]]
            assert (
                client.get(root + "references/people/", params={"search": person["name"]}).json()[
                    "items"
                ][0]["uid"]
                == person["uid"]
            )
            original = client.get(download_path)
            assert original.status_code == 200 and original.content == data
            assert original.headers["content-disposition"].startswith(
                "attachment; filename*=UTF-8''"
            )
            assert client.get(path + "documents/" + str(uuid4()) + "/").status_code == 404
            bad = client.put(
                path + "person/", json={**payload, "person_uid": business["party"]["uid"]}
            )
            assert bad.status_code == 422
            response = client.put(path + "person/", json=payload)
            assert response.status_code == 200, response.text
            corrected = response.json()
            assert corrected["person_uid"] == person["uid"]
            assert corrected["employee_uid"] == employee["employee_uid"]
            assert corrected["version"] == 2
            assert corrected["person_link_status"] == "linked"
            assert corrected["printed_buyer"] == row["printed_buyer"]
            assert corrected["original_document"] == row["original_document"]
            assert client.put(path + "person/", json=payload).status_code == 409
            monkeypatch.setattr(
                main, "actor_and_capabilities", lambda **_: (finance.actor_uid, {"finance.read"})
            )
            assert client.get(download_path).status_code == 200
            assert (
                client.put(path + "person/", json={**payload, "expected_version": 2}).status_code
                == 403
            )
            monkeypatch.setattr(
                main, "actor_and_capabilities", lambda **_: (finance.actor_uid, set())
            )
            assert client.get(download_path).status_code == 403
    finally:
        uid = UUID(employee["employee_uid"])
        people.store.write(
            [
                delete(PeopleAudit).where(PeopleAudit.record_uid == uid),
                delete(Employee).where(Employee.uid == uid),
            ]
        )


@pytest.mark.parametrize("peer", [("finance", "people")], indirect=True)
@pytest.mark.parametrize("personal", [True, False])
def test_expense_settlement_and_reversal(intake, business, peer, personal, monkeypatch):  # noqa: F811
    from datetime import date
    from decimal import Decimal

    from src.erp.finance.metatables import Posting
    from src.erp.finance.schemas import ExpenseSettlement

    _, args, data = intake
    client, headers, bank, _, _, _, _ = peer
    finance = business["service"]
    base = business["base"]
    person = base.save("parties", {"name": "Employee " + uuid4().hex, "kind": "person"})
    person_uid = UUID(person["uid"])
    business["import_parties"].append(person_uid)
    people = People(PeopleStore(local_only=True), finance.actor_uid, {"people.read", "people.write"},
                    Dependencies(base))
    employee = people.register_workspace_employee(
        person_uid=person_uid, operating_company_uid=args["company"]["uid"], operation_uid=uuid4()
    )
    employee_uid = UUID(employee["employee_uid"])
    operations = []
    try:
        # Keep the original in the same Environment as the synthetic Banking fixture.
        owner = EmployeeExpenses(finance, scope=bank.scope)
        row = owner.register(event_uid=uuid4(), **args, document_date=date(2026, 11, 10),
                             supplier_uid=business["party"]["uid"], person_uid=person_uid,
                             employee_uid=employee_uid, person_name=person["name"])
        uid = UUID(row["uid"])

        path = f"/api/finance/v1/employee-expenses/{uid}/settlement/"
        with monkeypatch.context() as unauthorized:
            unauthorized.setattr(main, "actor_and_capabilities",
                                 lambda **_: (finance.actor_uid, {"finance.read", "finance.write"}))
            denied = client.post(path, json={
                "expected_version": 1, "request_uid": str(uuid4()), "action": "personal_outlay",
                "evidence_reference": "Unapproved expense",
            })
            assert denied.status_code == 403, denied.text
            assert owner.get(uid)["version"] == 1

        def perform(action, *, amount=None, version=None, expected=200):
            details = {}
            if amount:
                debit = request_body(client.post("/api/finance/v1/bank-movements/register/",
                                                json=booked(peer, amount=amount), headers=headers))
                details = dict(movement_uid=debit["movement_uid"],
                               expected_movement_version=debit["movement_version"],
                               payee_uid=person_uid if personal else business["party"]["uid"])
            command = ExpenseSettlement(
                action=action, request_uid=uuid4(), expected_version=version or row["version"],
                evidence_reference="Synthetic reviewed evidence", **details,
            )
            operations.append(command.request_uid)
            payload = command.model_dump(mode="json")
            response = client.post(path, json=payload)
            assert response.status_code == expected, response.text
            if expected != 200:
                assert owner.get(uid)["version"] == row["version"]
                return
            result = response.json()
            assert request_body(client.post(path, json=payload)) == result == owner.get(uid)
            conflicting = {**payload, "evidence_reference": "Changed on retry"}
            assert client.post(path, json=conflicting).status_code == 409
            return result

        perform("reimburse", amount="-1.00", expected=409)
        if personal:
            row = perform("personal_outlay")
            assert row["state"] == "reimbursable" and row["outstanding"] == "101.25"
            perform("personal_outlay", expected=409)
            row = perform("reimburse", amount="-1.25")
            assert row["state"] == "partial" and row["outstanding"] == "100.00"
            row = perform("reimburse", amount="-100.00")
        else:
            perform("company_paid", amount="-1.25", expected=409)
            row = perform("company_paid", amount="-101.25")
        assert row["state"] == "settled" and row["outstanding"] == "0.00"
        assert row["funding"] == ("personal" if personal else "company")
        if not personal:
            bill = business["new"](kind="vendor")
            files = InvoiceFiles(finance, scope=bank.scope)
            bill = files.attach(bill["uid"], args["original"], expected_version=bill["version"])
            with pytest.raises(FinanceError) as duplicate:
                finance.transition("invoices", bill["uid"], "post", bill["version"])
            assert duplicate.value.code == "conflict"
            assert finance.get("invoices", bill["uid"])["state"] == "draft"
        perform("reverse", version=1, expected=409)
        row = perform("reverse")
        assert row["state"] == "draft" and row["funding"] == "unknown"
        if not personal:
            posted = finance.transition("invoices", bill["uid"], "post", bill["version"])
            assert posted["state"] == "posted"
            perform("personal_outlay", expected=409)
            assert owner.get(uid)["state"] == "draft"
        assert owner.download(uid, row["original_document"]["uid"])[1] == data
        postings = finance.store.read(select(Posting.__table__).where(
            Posting.resource == "expenses", Posting.record_uid.in_(operations)))
        assert len(postings) == (12 if personal else 4)
        for role in {p["account_role"] for p in postings}:
            assert sum(Decimal(p["amount"]) for p in postings if p["account_role"] == role) == 0
    finally:
        if operations:
            finance.store.write([delete(Posting).where(
                Posting.resource == "expenses", Posting.record_uid.in_(operations))])
        people.store.write([
            delete(PeopleAudit).where(PeopleAudit.record_uid == employee_uid),
            delete(Employee).where(Employee.uid == employee_uid),
        ])
