from concurrent.futures import ThreadPoolExecutor
from datetime import date
from hashlib import sha256
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select
from tests.erp.base.conftest import base_service as base_service
from tests.erp.base.conftest import records as records
from tests.erp.mail_fixtures import evidenced, invoice_pdf, invoice_upload
from tests.erp.user_preferences.test_integrations import (
    GOOGLE_ACTIVATION,
    SETTINGS,
    publish,
    register_local,
)
from tests.erp.user_preferences.test_integrations import (
    integration_environment as integration_environment,
)

from api.erp.finance.local import create_app as finance_app
from api.erp.user_preferences.local import create_app as settings_app
from src.erp.finance.deliveries import Deliveries
from src.erp.finance.delivery_contracts import CONTRACT, DeliveryDecision, DocumentAdmission
from src.erp.finance.errors import FinanceError
from src.erp.finance.invoice_files import InvoiceFiles
from src.erp.finance.metatables import (
    Allocation,
    AuditEvent,
    EmployeeExpense,
    EmployeeExpenseSource,
    FinanceDecision,
    Invoice,
    Payment,
    Posting,
)
from src.erp.finance.service import Service
from src.erp.user_preferences.integrations import LOCAL_TOKEN_HEADER


@pytest.fixture
def owner(business, tmp_path, monkeypatch):
    monkeypatch.setenv("FINANCE_LOCAL_ARTIFACT_DIR", str(tmp_path))
    finance = business["service"]
    scope = uuid4()
    service = Deliveries(finance, scope)
    yield service
    scope = service.scope
    company = UUID(business["company"]["uid"])
    expenses = [
        UUID(row["uid"])
        for row in finance.store.read(
            select(EmployeeExpense.uid).where(EmployeeExpense.operating_company_uid == company)
        )
    ]
    if expenses:
        finance.store.write(
            [
                delete(EmployeeExpenseSource).where(
                    EmployeeExpenseSource.expense_uid.in_(expenses)
                ),
                delete(AuditEvent).where(AuditEvent.record_uid.in_(expenses)),
                delete(EmployeeExpense).where(EmployeeExpense.uid.in_(expenses)),
            ]
        )
    finance.store.write([delete(FinanceDecision).where(FinanceDecision.environment_uid == scope)])
    for row in finance.store.read(
        select(Invoice.uid).where(Invoice.operating_company_uid == company)
    ):
        item = ("invoices", UUID(row["uid"]))
        if item not in business["documents"]:
            business["documents"].append(item)


def document(business, *, actor=None, reference="A-104", source="inbox", content=None, buyer=None):
    company = business["company"]
    content = content or invoice_pdf(reference)
    return DocumentAdmission(
        contract=CONTRACT,
        actor_uid=actor or business["service"].actor_uid,
        installation_uid=uuid4(),
        binding_generation=1,
        request_uid=uuid4(),
        source=source,
        event_uid=uuid4(),
        default_operating_company_uid=company["uid"],
        segment=1,
        original_sha256=sha256(content).hexdigest(),
        invoice_file=invoice_upload("private.pdf", "application/pdf", content),
        execute=True,
        assertion=evidenced(
            {
                "classification": "finance.vendor_bill",
                "source_facts": {
                    "supplier": {"name": business["party"]["name"], "kind": "organization"},
                    "invoice_number": reference,
                    "currency_code": "EUR",
                    "printed_total": "120.00",
                    "buyer_name": buyer or company["name"],
                },
                "record": {
                    "document_date": "2026-12-01",
                    "lines": [
                        {
                            "description": "Service",
                            "quantity": "1",
                            "unit_price": "100",
                            "tax_rate": "20",
                        }
                    ],
                },
            }
        ),
    )


def counts(store):
    return [
        store.read(select(func.count().label("n")).select_from(model))[0]["n"]
        for model in (Invoice, EmployeeExpense, Payment, Allocation, Posting)
    ]


def test_racing_inboxes_and_changed_scan(owner, business):
    before = counts(owner.store)
    first, second = document(business), document(business, actor=uuid4())
    other = Deliveries(
        Service(
            owner.store, second.actor_uid, owner.finance.capabilities, owner.finance.dependencies
        ),
        owner.scope,
    )
    assert owner.admit(first.model_copy(update={"execute": False})).status == "ready"
    assert counts(owner.store) == before
    with ThreadPoolExecutor(max_workers=2) as pool:
        calls = [pool.submit(o.admit, c) for o, c in ((owner, first), (other, second))]
        a, b = [call.result() for call in calls]
    assert {a.status, b.status} == {"created", "existing"}
    assert a.target_uid == b.target_uid and a.receipt_uid != b.receipt_uid
    assert a.original_confirmed and b.original_confirmed
    assert len(list(owner.files.artifacts().directory.iterdir())) == 1
    assert owner.admit(first) == a and other.admit(second) == b
    assert InvoiceFiles(owner.finance, scope=owner.scope).download(a.target_uid)[1] == invoice_pdf(
        "A-104"
    )
    assert counts(owner.store) == [before[0] + 1, *before[1:]]
    with pytest.raises(FinanceError, match="unavailable"):
        owner.operation(second.request_uid, source="inbox", installation=second.installation_uid)
    scan = document(business, source="drive", content=invoice_pdf("scan"))
    reviewed = owner.admit(scan)
    assert reviewed.status == "review" and reviewed.target_uid is None
    review = owner.history(review=True).items[0]
    assert review.differences == ["original"] and "link" in review.actions
    assert "private.pdf" not in review.model_dump_json() and review.original_sha256 is None
    link = DeliveryDecision(
        action="link",
        reason="Compared the supplier copy",
        expected_version=1,
        target_kind="invoice",
        target_uid=a.target_uid,
        expected_target_version=a.target_version,
        request_uid=uuid4(),
    )
    with pytest.raises(FinanceError):
        owner.decide(review.receipt_uid, link.model_copy(update={"expected_target_version": 42}))
    result = owner.decide(review.receipt_uid, link)
    assert result.status == "linked" and owner.decide(review.receipt_uid, link) == result
    assert owner.operation(link.request_uid) == result
    assert (
        owner.operation(scan.request_uid, source="drive", installation=scan.installation_uid).status
        == "linked"
    )
    assert len(owner.history(target_kind="invoice", target_uid=a.target_uid).items) == 3
    assert counts(owner.store) == [before[0] + 1, *before[1:]]
    assert owner.admit(document(business, reference="A-105")).status == "created"


def test_drive_pending_denial_separation_and_expense(owner, business):
    command = document(business, source="drive")
    pending = owner.admit(command.model_copy(update={"invoice_file": None}))
    assert pending.status == "pending_original"
    created = owner.admit(command.model_copy(update={"request_uid": uuid4()}))
    assert created.receipt_uid == pending.receipt_uid and created.version == 2
    bill = owner.finance.get("invoices", created.target_uid)
    assert bill["state"] == "draft" and "mail_proof" not in bill["snapshot"]
    assert owner.admit(document(business)).status == "existing"
    review = owner.admit(document(business, content=invoice_pdf("another")))
    defer = DeliveryDecision(
        action="defer", expected_version=1, request_uid=uuid4(), reason="Check series"
    )
    reader = Deliveries(
        Service(owner.store, uuid4(), {"finance.read"}, owner.finance.dependencies), owner.scope
    )
    assert reader.history(review=True).items[0].actions == []
    with pytest.raises(FinanceError):
        reader.decide(review.receipt_uid, defer)
    assert owner.decide(review.receipt_uid, defer).status == "deferred"
    separate = DeliveryDecision(
        action="separate",
        expected_version=2,
        request_uid=uuid4(),
        reason="Separate series on scan",
        distinct_reference="B-104",
    )
    assert owner.decide(review.receipt_uid, separate).target_uid != created.target_uid
    assert not owner.history(review=True).items
    expense = owner.admit(document(business, buyer="Personal Buyer", reference="E-1"))
    assert expense.target_kind == "expense" and expense.original_confirmed
    assert (
        owner.admit(
            document(business, buyer="Personal Buyer", reference="E-1", source="drive")
        ).target_uid
        == expense.target_uid
    )
    changed = document(business, buyer="Personal Buyer", reference="E-1")
    second_segment = owner.admit(changed.model_copy(update={"segment": 2}))
    assert second_segment.status == "review" and "segment" in second_segment.differences
    conflict = owner.admit(document(business, reference="E-1"))
    assert conflict.status == "review" and "document_kind" in conflict.differences


@pytest.mark.parametrize("integration_environment", [("finance",)], indirect=True)
def test_admitted_delivery_http(owner, business, integration_environment, monkeypatch):
    _, scope, actor, installation, token, release, _ = integration_environment
    owner.scope = scope
    options = {"base_url": "http://localhost", "client": ("127.0.0.1", 49092)}
    headers = {LOCAL_TOKEN_HEADER: token}
    finance_root = "/api/finance/v1/"
    with (
        TestClient(settings_app(), **options) as receiver,
        TestClient(finance_app(), **options) as client,
    ):
        register_local(receiver, monkeypatch, "google-workspace")
        publish(
            receiver,
            "google-workspace",
            release,
            ["finance.mail-import", "finance.drive-import"],
            0,
        )
        response = receiver.put(
            GOOGLE_ACTIVATION,
            json={"enabled": True, "expected_version": 1, "request_uid": str(uuid4())},
        )
        assert response.status_code == 200, response.text
        active = receiver.get(SETTINGS).json()
        assert CONTRACT in client.get(finance_root + "ready/").json()["contracts"]
        for source, suffix in (("drive", "drive-import"), ("inbox", "mail-import")):
            root = SETTINGS + "google-workspace.finance." + suffix + "/"
            cmd = document(business, source=source, content=invoice_pdf(source))
            payload = cmd.model_dump(mode="json")
            payload["installation_uid"] = str(installation)
            company_query = {
                k: payload[k] for k in ("actor_uid", "installation_uid", "binding_generation")
            }
            options_url = root + "operating-companies/"
            assert receiver.post(options_url, json=company_query).status_code == 403
            assert (
                receiver.post(
                    options_url, headers=headers, json={**company_query, "binding_generation": 5}
                ).status_code
                == 409
            )
            company_response = receiver.post(options_url, headers=headers, json=company_query)
            assert company_response.status_code == 200, company_response.text
            choices = company_response.json()
            assert set(choices) == {"items", "default_operating_company_uid"}
            assert {
                "uid": business["company"]["uid"],
                "display_name": business["company"]["name"],
            } in choices["items"]
            url = root + "document-admission/"
            assert receiver.post(url, json=payload).status_code == 403
            assert (
                receiver.post(
                    url, json={**payload, "binding_generation": 5}, headers=headers
                ).status_code
                == 409
            )
            result = receiver.post(url, json=payload, headers=headers)
            assert result.status_code == 200, result.text
            receipt = result.json()
            assert receipt["status"] == ("created" if source == "drive" else "review")
            lookup = {
                k: payload[k]
                for k in (
                    "contract",
                    "actor_uid",
                    "request_uid",
                    "installation_uid",
                    "binding_generation",
                )
            }
            assert (
                receiver.post(root + "document-receipts/", headers=headers, json=lookup).json()
                == receipt
            )
        queue = finance_root + "document-deliveries/"
        review = client.get(queue, params={"review": "true"}).json()["items"][0]
        candidate = review["candidates"][0]
        decision = dict(
            action="link",
            reason="Compared the supplier original",
            request_uid=str(uuid4()),
            expected_version=review["version"],
            target_kind="invoice",
            target_uid=candidate["target_uid"],
            expected_target_version=candidate["version"],
        )
        url = queue + review["receipt_uid"] + "/decision/"
        assert client.post(url, json=decision, headers=headers).status_code == 403
        result = client.post(url, json=decision)
        assert result.status_code == 200, result.text
        assert result.json()["status"] == "linked" and result.json()["version"] == 2
        assert (
            client.get(queue + "operations/" + decision["request_uid"] + "/").json()
            == result.json()
        )
        assert receiver.get(SETTINGS).json() == active


@pytest.mark.parametrize("integration_environment", [("finance",)], indirect=True)
def test_drive_only_company_picker(business, integration_environment, records, monkeypatch):
    _, _, actor, installation, token, release, _ = integration_environment
    archived = records(
        "operating-companies",
        {
            "name": "Options fixture " + uuid4().hex[:8],
            "party_uid": business["party"]["uid"],
            "currency_uid": business["currency"]["uid"],
        },
    )
    business["base"].archive("operating-companies", archived["uid"], archived["version"])
    headers = {LOCAL_TOKEN_HEADER: token}
    with TestClient(
        settings_app(), base_url="http://localhost", client=("127.0.0.1", 49092)
    ) as client:
        register_local(client, monkeypatch, "google-workspace")
        publish(client, "google-workspace", release, ["finance.drive-import"], 0)
        response = client.put(
            GOOGLE_ACTIVATION,
            json={"enabled": True, "expected_version": 1, "request_uid": str(uuid4())},
        )
        assert response.status_code == 200, response.text
        url = SETTINGS + "google-workspace.finance.drive-import/operating-companies/"
        query = {
            "actor_uid": str(actor),
            "installation_uid": str(installation),
            "binding_generation": 1,
        }
        assert client.post(url, json=query).status_code == 403
        assert (
            client.post(url, headers=headers, json={**query, "actor_uid": str(uuid4())}).status_code
            == 403
        )
        assert (
            client.post(url, headers=headers, json={**query, "binding_generation": 5}).status_code
            == 409
        )
        assert (
            client.post(
                url.replace("drive-import", "mail-import"), headers=headers, json=query
            ).status_code
            != 200
        )
        response = client.post(url, headers=headers, json=query)
        assert response.status_code == 200, response.text
        choices = response.json()
        assert {
            "uid": business["company"]["uid"],
            "display_name": business["company"]["name"],
        } in choices["items"]
        assert all(item["uid"] != archived["uid"] for item in choices["items"])
        assert choices["default_operating_company_uid"] in [
            None,
            *(row["uid"] for row in choices["items"]),
        ]


def test_manual_missing_original_and_historical_duplicate(owner, business):
    def manual(reference):
        return business["new"](
            name=reference,
            kind="vendor",
            document_date=date(2026, 12, 1),
            due_date=None,
            lines=[
                {"description": "Service", "quantity": "1", "unit_price": "100", "tax_rate": "20"}
            ],
        )

    reference = "M-" + uuid4().hex[:8].upper()
    existing = manual(reference)
    incoming = owner.admit(document(business, reference=reference))
    assert incoming.status == "review" and "original" in incoming.differences
    assert not owner.finance.get("invoices", existing["uid"])["invoice_file"]
    link = DeliveryDecision(
        action="link",
        expected_version=1,
        request_uid=uuid4(),
        reason="Compared manual bill",
        target_kind="invoice",
        target_uid=existing["uid"],
        expected_target_version=existing["version"],
    )
    linked = owner.decide(incoming.receipt_uid, link)
    assert linked.target_version == existing["version"] + 1
    assert owner.files.download(linked.target_uid)[1] == invoice_pdf(reference)
    assert owner.admit(document(business, reference=reference)).status == "existing"

    duplicate = "D-" + uuid4().hex[:8].upper()
    imported = owner.admit(document(business, reference=duplicate))
    other = manual(duplicate)
    before = counts(owner.store)
    hold = owner.admit(document(business, reference=duplicate))
    assert hold.status == "review" and "historical_duplicate" in hold.differences
    assert {item.target_uid for item in hold.candidates} == {
        imported.target_uid,
        UUID(other["uid"]),
    }
    assert counts(owner.store) == before


def test_supplier_company_segment_and_merge(owner, business, records):
    created = owner.admit(document(business))
    changed = owner.admit(document(business).model_copy(update={"segment": 2}))
    assert changed.status == "review" and "segment" in changed.differences
    supplier = business["base"].save(
        "parties", {"name": "Supplier " + uuid4().hex[:8], "kind": "organization"}
    )
    business["import_parties"].append(UUID(supplier["uid"]))
    different = owner.admit(document({**business, "party": supplier}))
    assert different.status == "created" and different.target_uid != created.target_uid
    other = records(
        "operating-companies",
        {
            "name": "Options fixture " + uuid4().hex[:8],
            "party_uid": supplier["uid"],
            "currency_uid": business["currency"]["uid"],
        },
    )
    mismatch = document(business).model_copy(
        update={"default_operating_company_uid": UUID(other["uid"])}
    )
    wrong = owner.admit(mismatch)
    assert wrong.status == "review" and "buyer" in wrong.differences and wrong.target_uid is None
    business["merge_supplier"]()
    same = owner.admit(document(business))
    assert same.status == "existing" and same.target_uid == created.target_uid
