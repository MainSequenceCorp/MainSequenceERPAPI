"""Exercise registration and independent approvals on verified local SQLite."""

import json
import os
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from api.erp.user_preferences.local import create_app
from mainsequence.client import User
from metatables import configure_local_client
from src.erp.modules import MODULES
from src.erp.user_preferences.metatables import MODELS
from src.erp.user_preferences.scope import (
    LOCAL_SCOPE_SETTING,
    MODULES_SETTING,
    SOURCE_SETTING,
    configured_source,
)
from src.erp.user_preferences.service import Service
from src.erp.user_preferences.store import configured_store

CATALOG = "/api/erp/v1/connector-catalog/"


def enroll(client, key, actor):
    response = client.put(CATALOG + key + "/enrollment/", json={
        "repository_branch_uid": str(uuid4()),
        "publisher_workload_uids": [str(actor)],
        "site_resource_name": f"{key} configuration",
    })
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture
def integration_environment(monkeypatch):
    expected = os.environ.get("ERP_USER_PREFERENCES_TEST_SOURCE_UID")
    if not expected:
        pytest.skip("Set ERP_USER_PREFERENCES_TEST_SOURCE_UID to the verified local DataSource")
    configure_local_client()
    monkeypatch.setenv(SOURCE_SETTING, expected)
    monkeypatch.setenv(MODULES_SETTING, "base,crm")
    assert configured_source(local=True) == UUID(expected)
    scope, installation = uuid4(), uuid4()
    monkeypatch.setenv(LOCAL_SCOPE_SETTING, str(scope))
    monkeypatch.setenv("ERP_GOOGLE_CONTACTS_INSTALLATION_UID", str(installation))
    actor = UUID(str(User.get_authenticated_user_details().uid))
    store = configured_store(local=True)
    assert Service(store, scope, actor, can_manage=True).seed(["crm"], MODULES.keys())["version"] == 1
    try:
        yield actor, installation
    finally:
        store.write([
            delete(model.__table__).where(model.environment_uid == scope)
            for model in reversed(MODELS)
        ])


def test_connector_catalog_scopes_current_site_and_approval(integration_environment, monkeypatch):
    actor, installation = integration_environment
    site, revision, next_revision, replacement, replacement_revision = (str(uuid4()) for _ in range(5))
    origin = "http://127.0.0.1:49411"
    replacement_origin = "http://127.0.0.1:49412"
    key = "google-workspace"
    path = CATALOG + key + "/"
    setting = "ERP_CONNECTOR_LOCAL_CATALOG_SITES"

    def select_site(release_uid, revision_uid, site_origin):
        monkeypatch.setenv(setting, json.dumps({
            release_uid: {"origin": site_origin, "revision_uid": revision_uid, "connector_key": key},
        }))
        return {"site_release_uid": release_uid, "site_revision_uid": revision_uid}

    payload = select_site(site, revision, origin)
    with TestClient(create_app(), base_url="http://localhost", client=("127.0.0.1", 49092)) as client:
        assert client.put(path + "deployment/", json=payload).status_code == 403
        assert enroll(client, key, actor) == {"installation_uid": str(installation), "version": 1}
        assert client.put(path + "deployment/", json={**payload, "site_revision_uid": str(uuid4())}).status_code == 422
        initial = client.put(path + "deployment/", json=payload)
        assert initial.status_code == 200, initial.text
        assert initial.json()["version"] == 2
        assert client.put(path + "deployment/", json=payload).json() == initial.json()
        pending = client.get(CATALOG).json()["connectors"][0]
        assert pending["site"] is None and pending["pending"]["site_release_uid"] == site
        approval = client.put(path + "approval/", json={
            "expected_version": 2, "surface": "site", "resource_uid": site,
        })
        assert approval.status_code == 200, approval.text
        assert client.get(CATALOG).json()["connectors"][0]["site"] == {
            "release_uid": site, "revision_uid": revision, "origin": origin,
        }
        updated = client.put(path + "deployment/", json=select_site(site, next_revision, origin))
        assert updated.status_code == 200, updated.text
        assert client.get(CATALOG).json()["connectors"][0]["site"]["revision_uid"] == next_revision
        monkeypatch.setenv("ERP_CONNECTOR_LOCAL_SITES", json.dumps({site: origin}))
        replacement_payload = select_site(replacement, replacement_revision, replacement_origin)
        assert client.put(path + "deployment/", json=replacement_payload).status_code == 200
        current = client.get(CATALOG).json()["connectors"][0]
        assert current["site"]["release_uid"] == site
        assert current["pending"]["site_release_uid"] == replacement
        assert client.put(path + "approval/", json={
            "expected_version": current["version"] - 1, "surface": "site", "resource_uid": replacement,
        }).status_code == 409
        assert client.put(path + "approval/", json={
            "expected_version": current["version"], "surface": "site", "resource_uid": None,
        }).status_code == 200
        assert client.put(path + "deployment/", json=replacement_payload).status_code == 200
        assert client.get(CATALOG).json()["connectors"][0]["site"] is None


def test_optional_connector_resources_have_independent_approval(integration_environment, monkeypatch):
    from src.erp.user_preferences import connector_catalog

    actor, _ = integration_environment
    site, revision, mcp, agent, replacement, unavailable = (str(uuid4()) for _ in range(6))
    key = "google-workspace"
    path = CATALOG + key + "/"
    payload = {"site_release_uid": site, "site_revision_uid": revision}
    monkeypatch.setenv("ERP_CONNECTOR_LOCAL_CATALOG_SITES", json.dumps({
        site: {"origin": "http://127.0.0.1:49411", "revision_uid": revision, "connector_key": key},
    }))

    def verify(_installation, _scope, surface, uid, *, local):
        assert local
        if str(uid) == unavailable:
            raise ValueError
        if surface == "mcp":
            return {"resource_release_uid": str(uid)}
        return {"uid": str(uid)}

    monkeypatch.setattr(connector_catalog, "_optional_surface", verify)
    with TestClient(create_app(), base_url="http://localhost", client=("127.0.0.1", 49092)) as client:
        enrollment = enroll(client, key, actor)
        assert client.put(path + "deployment/", json={**payload, "mcp_resource_release_uid": mcp}).status_code == 409
        first = client.put(path + "deployment/", json={
            **payload, "mcp_resource_release_uid": mcp, "agent_uid": unavailable,
            "expected_version": enrollment["version"],
        })
        assert first.status_code == 200, first.text
        assert first.json()["optional_errors"]["agent_uid"]
        pending = client.get(CATALOG).json()["connectors"][0]["pending"]
        assert pending == {"site_release_uid": site, "mcp_resource_release_uid": mcp, "agent_uid": None}
        second = client.put(path + "deployment/", json={
            **payload, "agent_uid": agent, "expected_version": first.json()["version"],
        })
        assert second.status_code == 200, second.text
        version = second.json()["version"]
        for surface, uid in (("site", site), ("mcp", mcp), ("agent", agent)):
            decision = client.put(path + "approval/", json={
                "expected_version": version, "surface": surface, "resource_uid": uid,
            })
            assert decision.status_code == 200, decision.text
            version = decision.json()["version"]
        approved = client.get(CATALOG).json()["connectors"][0]
        assert approved["site"]["release_uid"] == site
        assert approved["agent"]["uid"] == agent
        assert approved["mcp"]["resource_release_uid"] == mcp
        changed = client.put(path + "deployment/", json={
            **payload, "agent_uid": replacement, "mcp_resource_release_uid": None, "expected_version": version,
        })
        assert changed.status_code == 200, changed.text
        pending = client.get(CATALOG).json()["connectors"][0]
        assert pending["site"]["release_uid"] == site
        assert pending["mcp"] is None and pending["agent"] is None
        assert pending["approved"]["mcp_resource_release_uid"] is None
        assert pending["pending"]["agent_uid"] == replacement
        assert client.put(path + "deployment/", json={
            **payload, "agent_uid": agent, "expected_version": version,
        }).status_code == 409
