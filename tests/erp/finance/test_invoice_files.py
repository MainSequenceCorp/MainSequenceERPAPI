from datetime import UTC, datetime
from hashlib import sha256
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from tests.erp.mail_fixtures import INVOICE_PNG, invoice_pdf, invoice_upload

from api.erp.finance import main
from api.erp.finance.local import create_app
from src.erp.finance.errors import FinanceError
from src.erp.finance.invoice_files import BUCKET_NAME, InvoiceFiles, PlatformInvoiceArtifacts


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
