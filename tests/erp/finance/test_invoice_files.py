from datetime import UTC, datetime
from hashlib import sha256
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from tests.erp.mail_fixtures import INVOICE_PNG, command, invoice_pdf, invoice_upload

from api.erp.finance import main
from api.erp.finance.local import create_app
from src.erp.finance.errors import FinanceError
from src.erp.finance.invoice_files import BUCKET_NAME, InvoiceFiles, PlatformInvoiceArtifacts
from src.erp.finance.mail_import import BillImport
from src.erp.finance.metatables import InvoiceDocumentChange


@pytest.mark.parametrize(
    ("filename", "media_type", "content"),
    [
        ("Original Rechnung ä.pdf", "application/pdf", invoice_pdf()),
        ("Original invoice.png", "image/png", INVOICE_PNG),
    ],
    ids=["pdf", "png"],
)
def test_manual_original_download_and_access(
    business, monkeypatch, tmp_path, filename, media_type, content
):
    monkeypatch.setenv("FINANCE_LOCAL_ARTIFACT_DIR", str(tmp_path))
    finance = business["service"]
    today = datetime.now(UTC).date()
    bill = business["new"](kind="vendor", document_date=today, due_date=today)
    if media_type == "application/pdf":
        bill = finance.transition("invoices", bill["uid"], "post", bill["version"])
    customer = business["new"]()
    root = "/api/finance/v1/invoices/"
    path = root + bill["uid"] + "/invoice-file/"
    data = invoice_upload(filename, media_type, content)
    with TestClient(
        create_app(), base_url="http://localhost", client=("127.0.0.1", 49092)
    ) as client:
        assert client.get(root + bill["uid"] + "/").json()["invoice_file"] is None
        assert client.get(path).status_code == 404
        assert (
            client.put(
                root + customer["uid"] + "/invoice-file/",
                params={"expected_version": customer["version"]},
                json=data,
            ).status_code
            == 404
        )
        assert (
            client.put(
                path,
                params={"expected_version": bill["version"]},
                json={
                    **data,
                    "filename": "../bill.pdf",
                },
            ).status_code
            == 422
        )
        stale = client.put(path, params={"expected_version": bill["version"] + 1}, json=data)
        assert stale.status_code == 409
        assert not list(tmp_path.glob("*/*"))
        response = client.put(path, params={"expected_version": bill["version"]}, json=data)
        assert response.status_code == 200, response.text
        saved = response.json()
        assert saved["state"] == bill["state"] and saved["total"] == bill["total"]
        assert saved["version"] == bill["version"] + 1
        assert client.get(root + bill["uid"] + "/").json()["invoice_file"] == saved["invoice_file"]
        with pytest.raises(FinanceError) as wrong_scope:
            InvoiceFiles(finance, scope=uuid4()).download(bill["uid"])
        assert wrong_scope.value.status == 404
        descriptor = saved["invoice_file"]
        assert descriptor == {
            "artifact_uid": descriptor["artifact_uid"],
            "filename": filename,
            "media_type": media_type,
            "sha256": sha256(content).hexdigest(),
        }
        assert (
            client.put(path, params={"expected_version": bill["version"]}, json=data).json()[
                "invoice_file"
            ]
            == descriptor
        )
        assert (
            client.put(
                path,
                params={"expected_version": saved["version"]},
                json=invoice_upload(
                    filename,
                    media_type,
                    content + b"changed",
                ),
            ).json()["error"]["code"]
            == "invoice_file_conflict"
        )
        assert list(tmp_path.glob("*/*")) == [
            tmp_path / finance.store.data_source_uid / descriptor["artifact_uid"],
        ]
        monkeypatch.setattr(
            main, "actor_and_capabilities", lambda **_: (finance.actor_uid, {"finance.read"})
        )
        downloaded = client.get(path)
        assert downloaded.status_code == 200
        assert downloaded.content == content
        assert sha256(downloaded.content).hexdigest() == descriptor["sha256"]
        assert downloaded.headers["content-type"] == media_type
        assert downloaded.headers["content-disposition"].startswith("attachment; filename*=UTF-8''")
        assert downloaded.headers["cache-control"] == "private, no-store"
        assert (
            client.put(path, params={"expected_version": saved["version"]}, json=data).status_code
            == 403
        )
        monkeypatch.setattr(main, "actor_and_capabilities", lambda **_: (finance.actor_uid, set()))
        assert client.get(path).status_code == 403


def test_platform_artifact_lookup_rejects_foreign_environment(monkeypatch):
    from src.erp.finance import invoice_files

    scope, foreign_scope, uid = uuid4(), uuid4(), uuid4()
    monkeypatch.setattr(
        invoice_files.Artifact,
        "get_by_uid",
        lambda *_args, **_kwargs: SimpleNamespace(
            uid=str(uid),
            bucket_name=BUCKET_NAME,
            organization_environment_uid=str(foreign_scope),
        ),
    )
    with pytest.raises(FinanceError) as denied:
        PlatformInvoiceArtifacts(scope).read(uid)
    assert denied.value.status == 404


def test_supporting_documents_on_posted_invoice(business, monkeypatch, tmp_path):
    monkeypatch.setenv("FINANCE_LOCAL_ARTIFACT_DIR", str(tmp_path))
    finance = business["service"]
    invoice = business["new"]()
    invoice = finance.transition("invoices", invoice["uid"], "post", invoice["version"])
    other = business["new"]()
    root = "/api/finance/v1/invoices/"
    path = root + invoice["uid"] + "/documents/"
    pdf = invoice_pdf()
    upload = invoice_upload("Delivery note.pdf", "application/pdf", pdf)
    photo = invoice_upload("Photo.png", "image/png", INVOICE_PNG)

    def request(version, uid=None):
        return {"expected_version": version, "request_uid": str(uid or uuid4())}

    with TestClient(
        create_app(), base_url="http://localhost", client=("127.0.0.1", 49092)
    ) as client:
        assert client.get(path).json() == {"items": [], "invoice_version": invoice["version"]}
        add = request(invoice["version"])
        first = client.post(path, params=add, json=upload)
        assert first.status_code == 201, first.text
        assert (
            client.post(path, params=add, json=upload).json()["version"] == first.json()["version"]
        )
        assert (
            client.post(path, params=add, json=photo).json()["error"]["code"] == "request_conflict"
        )
        second = request(first.json()["version"])
        response = client.post(path, params=second, json=photo)
        assert response.status_code == 201, response.text
        version = response.json()["version"]
        items = client.get(path).json()["items"]
        assert {item["filename"] for item in items} == {"Delivery note.pdf", "Photo.png"}
        assert all("artifact_uid" not in item and not item["original"] for item in items)
        first_path = path + add["request_uid"] + "/"
        assert client.get(first_path).content == pdf
        second_path = path + second["request_uid"] + "/"
        assert client.get(second_path).content == INVOICE_PNG
        assert (
            client.get(root + other["uid"] + "/documents/" + add["request_uid"] + "/").status_code
            == 404
        )
        assert (
            client.put(first_path, params=request(invoice["version"]), json=photo).status_code
            == 409
        )
        assert client.get(first_path).content == pdf

        updated_photo = invoice_upload("Corrected note.png", "image/png", INVOICE_PNG)
        replaced = client.put(first_path, params=request(version), json=updated_photo)
        assert replaced.status_code == 200, replaced.text
        assert client.get(first_path).content == INVOICE_PNG
        assert client.get(path).json()["invoice_version"] == replaced.json()["version"]
        remove = request(replaced.json()["version"])
        removed = client.delete(first_path, params=remove)
        assert removed.status_code == 200, removed.text
        assert (
            client.delete(first_path, params=remove).json()["version"] == removed.json()["version"]
        )
        assert client.get(first_path).status_code == 404
        assert [item["uid"] for item in client.get(path).json()["items"]] == [second["request_uid"]]
        assert all(
            removed.json()[name] == invoice[name]
            for name in ("uid", "state", "total", "party_uid", "snapshot", "lines", "posted_at")
        )

        monkeypatch.setattr(
            main, "actor_and_capabilities", lambda **_: (finance.actor_uid, {"finance.read"})
        )
        assert client.get(path).status_code == 200
        assert client.get(second_path).content == INVOICE_PNG
        assert (
            client.post(path, params=request(removed.json()["version"]), json=upload).status_code
            == 403
        )
        assert (
            client.put(
                second_path, params=request(removed.json()["version"]), json=upload
            ).status_code
            == 403
        )
        assert (
            client.delete(second_path, params=request(removed.json()["version"])).status_code == 403
        )
        monkeypatch.setattr(main, "actor_and_capabilities", lambda **_: (finance.actor_uid, set()))
        assert client.get(path).status_code == 403
        assert client.get(second_path).status_code == 403

    table = InvoiceDocumentChange.__table__
    history = finance.store.read(
        select(table)
        .where(table.c.document_uid == UUID(add["request_uid"]))
        .order_by(table.c.invoice_version)
    )
    assert [row["action"] for row in history] == ["add", "replace", "remove"]
    assert all(row["actor_uid"] == str(finance.actor_uid) and row["occurred_at"] for row in history)
    assert InvoiceFiles(finance).artifacts().read(history[0]["descriptor"]["artifact_uid"]) == pdf
    assert (
        InvoiceFiles(finance).artifacts().read(history[1]["descriptor"]["artifact_uid"])
        == INVOICE_PNG
    )


def test_gmail_retries_preserve_finance_correction_and_removal(business, monkeypatch, tmp_path):
    monkeypatch.setenv("FINANCE_LOCAL_ARTIFACT_DIR", str(tmp_path))
    finance = business["service"]
    importer = BillImport(
        finance, business["base"], UUID(finance.store.data_source_uid), lambda: []
    )
    original = invoice_pdf()
    event_uid = uuid4()
    imported = command(
        actor_uid=finance.actor_uid,
        installation_uid=uuid4(),
        binding_generation=1,
        event_uid=event_uid,
        execute=True,
        invoice_file=invoice_upload("Original.pdf", "application/pdf", original),
        assertion={
            "classification": "finance.vendor_bill",
            "record": {
                "document_date": "2026-11-10",
                "due_date": "2026-12-10",
                "lines": [{"description": "Pump service", "quantity": "2", "unit_price": "120.00"}],
            },
            "source_facts": {
                "supplier": {"kind": "organization", "name": business["party"]["name"]},
                "buyer_name": business["company"]["name"],
                "invoice_number": str(event_uid),
                "currency_code": business["currency"]["code"],
                "printed_total": "240.00",
            },
        },
    )
    result = importer.run(imported)
    assert result.invoice_uid == event_uid
    business["documents"].append(("invoices", event_uid))
    root = f"/api/finance/v1/invoices/{event_uid}/"
    with TestClient(
        create_app(), base_url="http://localhost", client=("127.0.0.1", 49092)
    ) as client:
        page = client.get(root + "documents/").json()
        [document] = page["items"]
        path = root + "documents/" + document["uid"] + "/"
        assert document["original"] and client.get(path).content == original
        response = client.put(
            path,
            params={"expected_version": page["invoice_version"], "request_uid": str(uuid4())},
            json=invoice_upload("Corrected.png", "image/png", INVOICE_PNG),
        )
        assert response.status_code == 200, response.text
        assert importer.run(imported) == result
        assert client.get(root + "invoice-file/").content == INVOICE_PNG
        assert client.get(path).content == INVOICE_PNG
        version = response.json()["version"]
        removed = client.delete(
            path, params={"expected_version": version, "request_uid": str(uuid4())}
        )
        assert removed.status_code == 200, removed.text
        after = importer.run(imported.model_copy(update={"event_uid": uuid4()}))
        assert after.status == "already_exists" and after.invoice_uid == event_uid
        assert client.get(root + "documents/").json()["items"] == []
        assert client.get(root + "invoice-file/").status_code == 404
        assert client.get(path).status_code == 404
        invoice = finance.get("invoices", event_uid)
        assert invoice["version"] == removed.json()["version"]
        assert (
            InvoiceFiles(finance).artifacts().read(invoice["invoice_file"]["artifact_uid"])
            == original
        )
