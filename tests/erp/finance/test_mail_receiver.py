from uuid import UUID, uuid4

import pytest
from erp_mail_contracts import FINANCE_MAIL
from fastapi.testclient import TestClient
from sqlalchemy import select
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

from api.erp.user_preferences.local import create_app
from src.erp.finance.errors import FinanceError
from src.erp.finance.invoice_files import InvoiceFiles
from src.erp.finance.metatables import Invoice
from src.erp.finance.service import Service as Finance
from src.erp.user_preferences.integrations import LOCAL_TOKEN_HEADER


@pytest.mark.parametrize("integration_environment", [("crm", "finance")], indirect=True)
def test_mail_receiver_checks_binding_and_executes_preflight_separately(
    integration_environment, monkeypatch, business, tmp_path
):
    _, scope, actor, installation, token, release, _ = integration_environment
    monkeypatch.setenv("FINANCE_LOCAL_ARTIFACT_DIR", str(tmp_path))
    request_uid = uuid4()
    store = business["service"].store
    with TestClient(
        create_app(), base_url="http://localhost", client=("127.0.0.1", 49092)
    ) as client:
        register_local(client, monkeypatch, "google-workspace")
        publish(client, "google-workspace", release, ["finance.mail-import"], 0)
        assert (
            client.put(
                GOOGLE_ACTIVATION,
                json={"enabled": True, "expected_version": 1, "request_uid": str(uuid4())},
            ).status_code
            == 200
        )
        root = SETTINGS + FINANCE_MAIL + "/"
        headers = {LOCAL_TOKEN_HEADER: token}
        admission = client.post(
            root + "admission/", json={"actor_uid": str(actor)}, headers=headers
        ).json()
        original = invoice_pdf()
        payload = {
            "invoice_file": invoice_upload("Invoice.pdf", "application/pdf", original),
            "actor_uid": str(actor),
            "installation_uid": str(installation),
            "binding_generation": admission["binding_generation"],
            "event_uid": str(request_uid),
            "assertion": {
                "classification": "finance.vendor_bill",
                "record": {
                    "document_date": "2026-11-10",
                    "due_date": "2026-12-10",
                    "lines": [
                        {"description": "Pump service", "quantity": "2", "unit_price": "120.00"}
                    ],
                },
                "evidence": [],
                "source_facts": {
                    "supplier": {"kind": "organization", "name": business["party"]["name"]},
                    "buyer_name": business["company"]["name"],
                    "invoice_number": str(request_uid),
                    "currency_code": business["currency"]["code"],
                    "printed_total": "240.00",
                },
            },
        }
        invalid = client.post(root + "mail-import/", json=payload, headers=headers)
        assert invalid.status_code == 422
        assert payload["invoice_file"]["content_base64"] not in invalid.text
        payload["assertion"] = evidenced(payload["assertion"])
        assert client.post(root + "mail-import/", json=payload).status_code == 403
        assert (
            client.post(
                root + "mail-import/", json={**payload, "binding_generation": 200}, headers=headers
            ).status_code
            == 409
        )
        ready = client.post(root + "mail-import/", json=payload, headers=headers)
        assert ready.status_code == 200, ready.text
        assert ready.json()["status"] == "ready"
        assert not store.read(select(Invoice.uid).where(Invoice.uid == request_uid))
        assert not list(tmp_path.glob("*/*"))

        def fail(_self, _steps):
            raise FinanceError(503, "test_rollback", "Simulated failure before commit")

        with monkeypatch.context() as failure:
            failure.setattr(Finance, "transact", fail)
            response = client.post(
                root + "mail-import/",
                json={**payload, "execute": True},
                headers=headers,
            )
        assert response.status_code == 503, response.text
        assert not store.read(select(Invoice.uid).where(Invoice.uid == request_uid))
        staged = list(tmp_path.glob("*/*"))
        assert len(staged) == 1

        response = client.post(
            root + "mail-import/",
            json={**payload, "execute": True},
            headers=headers,
        )
        assert response.status_code == 200, response.text
        uid = UUID(response.json()["invoice_uid"])
        business["documents"].append(("invoices", uid))
        assert response.json()["status"] == "automatically_classified"

        finance = business["service"]
        bill = finance.get("invoices", uid)
        descriptor, saved = InvoiceFiles(finance, scope=scope).download(uid)
        assert bill["state"] == "draft"
        assert bill["invoice_file"] == descriptor and saved == original
        assert [staged[0].name] == [descriptor["artifact_uid"]]
        assert client.post(
            root + "mail-import/",
            json={**payload, "execute": True},
            headers=headers,
        ).json()["invoice_uid"] == str(uid)
        duplicate = client.post(
            root + "mail-import/",
            json={**payload, "event_uid": str(uuid4()), "execute": True},
            headers=headers,
        ).json()
        assert duplicate["status"] == "already_exists"
        assert duplicate["invoice_uid"] == str(uid)
        changed = client.post(
            root + "mail-import/",
            json={
                **payload,
                "execute": True,
                "invoice_file": invoice_upload("Invoice.pdf", "application/pdf", original + b"changed"),
            },
            headers=headers,
        )
        assert changed.status_code == 409
        assert changed.json()["error"]["code"] == "invoice_file_conflict"
        assert finance.get("invoices", uid)["invoice_file"] == descriptor
        assert list(tmp_path.glob("*/*")) == staged
        assert len(store.read(select(Invoice.uid).where(Invoice.name == bill["name"]))) == 1

        legacy = business["new"](
            name="LEGACY-ORIGINAL",
            kind="vendor",
            document_date="2026-11-10",
            due_date="2026-12-10",
            lines=payload["assertion"]["record"]["lines"],
        )
        legacy_import = {
            **payload,
            "event_uid": str(uuid4()),
            "assertion": evidenced(
                {
                    **payload["assertion"],
                    "source_facts": {
                        **payload["assertion"]["source_facts"],
                        "invoice_number": legacy["name"],
                    },
                }
            ),
        }
        plan = client.post(root + "mail-import/", json=legacy_import, headers=headers)
        assert plan.json()["status"] == "ready", plan.text
        assert finance.get("invoices", legacy["uid"])["invoice_file"] is None
        result = client.post(
            root + "mail-import/",
            json={**legacy_import, "execute": True},
            headers=headers,
        )
        assert result.json()["status"] == "already_exists", result.text
        assert result.json()["invoice_uid"] == legacy["uid"]
        assert InvoiceFiles(finance, scope=scope).download(legacy["uid"])[1] == original
