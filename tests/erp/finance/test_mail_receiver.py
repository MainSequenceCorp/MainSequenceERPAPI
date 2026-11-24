from uuid import UUID, uuid4

import pytest
from erp_mail_contracts import FINANCE_MAIL
from fastapi.testclient import TestClient
from sqlalchemy import select
from tests.erp.mail_fixtures import evidenced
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
from src.erp.finance.metatables import Invoice
from src.erp.user_preferences.integrations import LOCAL_TOKEN_HEADER


@pytest.mark.parametrize("integration_environment", [("crm", "finance")], indirect=True)
def test_mail_receiver_checks_binding_and_executes_preflight_separately(
    integration_environment, monkeypatch, business
):
    _, _, actor, installation, token, release, _ = integration_environment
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
        payload = {
            "actor_uid": str(actor),
            "installation_uid": str(installation),
            "binding_generation": admission["binding_generation"],
            "event_uid": str(request_uid),
            "assertion": {
                "classification": "finance.vendor_bill",
                "record": {
                    "document_date": "2026-11-10", "due_date": "2026-12-10",
                    "lines": [{"description": "Pump service", "quantity": "2", "unit_price": "120.00"}],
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
        assert client.post(root + "mail-import/", json=payload, headers=headers).status_code == 422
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
        response = client.post(
            root + "mail-import/", json={**payload, "execute": True}, headers=headers
        )
        assert response.status_code == 200, response.text
        uid = UUID(response.json()["invoice_uid"])
        business["documents"].append(("invoices", uid))
        assert response.json()["status"] == "automatically_classified"
        assert client.post(
            root + "mail-import/", json={**payload, "execute": True}, headers=headers
        ).json()["invoice_uid"] == str(uid)
