"""Google provider ownership and protected CRM intake contract."""

from uuid import uuid4

from fastapi.testclient import TestClient

from api.erp.crm.main import create_app
from src.erp.crm.repositories.transfers.connections import SourceConnections


def test_crm_exposes_only_current_google_workflows(local_backend):
    app = create_app()
    schema = app.openapi()["paths"]
    assert "/api/crm/v1/intake/calendar/resolve/" in schema
    assert "/api/crm/v1/intake/calendar/commit/" in schema
    assert "/api/crm/v1/intake/grants/" in schema
    assert "/api/crm/v1/intake/email/selection/" in schema
    assert "/api/crm/v1/email-messages/intake/imports/" in schema
    assert not any(path.startswith("/extensions/google/") for path in schema)

    uid = uuid4()
    retired = [
        ("POST", "/extensions/google/oauth/start/"),
        ("GET", "/extensions/google/oauth/callback/"),
        ("GET", "/extensions/google/oauth/done/"),
        ("GET", f"/extensions/google/oauth/attempts/{uid}/"),
        ("POST", "/extensions/google/oauth/complete/"),
        ("GET", "/extensions/google/connections/"),
        ("POST", f"/extensions/google/connections/{uid}/disconnect/"),
        ("GET", "/extensions/google/calendars/"),
        ("POST", "/extensions/google/preview/"),
        ("POST", "/extensions/google/imports/"),
        ("POST", "/api/crm/v1/intake/contacts/fence/"),
    ]
    with TestClient(app, headers=local_backend.sign_in(uid)) as client:
        for method, path in retired:
            assert client.request(method, path).status_code == 404, path


def test_google_provenance_is_hidden_from_file_import_source_picker():
    class Capture(SourceConnections):
        def _operation(self, **kwargs):
            assert "adapter_id <> 'google-workspace-v1'" in kwargs["sql"]
            return {"rows": [{"items": [], "total_items": 0}]}

    assert Capture().source_connections(0, 20)["items"] == []
