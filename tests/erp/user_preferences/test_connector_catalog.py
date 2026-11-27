"""Exercise connector registration, activation and optional surfaces on verified local SQLite."""

import json
import os
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from api.erp.user_preferences.local import create_app
from mainsequence.client import User
from metatables import configure_local_client
from src.erp.modules import MODULES
from src.erp.user_preferences import connector_catalog
from src.erp.user_preferences.errors import UserPreferencesError
from src.erp.user_preferences.metatables import MODELS
from src.erp.user_preferences.schemas import ActivationInput
from src.erp.user_preferences.scope import (
    LOCAL_SCOPE_SETTING,
    MODULES_SETTING,
    SOURCE_SETTING,
    configured_source,
)
from src.erp.user_preferences.service import Service
from src.erp.user_preferences.store import configured_store

CATALOG = "/api/erp/v1/connector-catalog/"


def test_hosted_registration_matches_the_api_workload_to_the_publishing_branch(monkeypatch):
    branch, release, workload_uid = (uuid4() for _ in range(3))
    directory_entry = SimpleNamespace(
        code_repository_branch_uid=branch, resource_release_uid=release, agent_uid=None, job_uid=None,
    )
    looked_up = []

    def lookup(uid):
        looked_up.append(uid)
        return directory_entry

    monkeypatch.setattr(connector_catalog, "directory_workload", lookup)
    assert connector_catalog._api_registration(release, workload_uid, branch, local=False) == workload_uid
    assert looked_up == [workload_uid]
    for other_release, other_branch in ((uuid4(), branch), (release, uuid4())):
        with pytest.raises(UserPreferencesError) as rejected:
            connector_catalog._api_registration(other_release, workload_uid, other_branch, local=False)
        assert rejected.value.status == 422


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


def test_connector_switch_controls_current_site(integration_environment, monkeypatch):
    _, installation = integration_environment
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
        return {"site_release_uid": release_uid, "site_revision_uid": revision_uid, "required_module_keys": []}

    payload = select_site(site, revision, origin)
    with TestClient(create_app(), base_url="http://localhost", client=("127.0.0.1", 49092)) as client:
        assert client.put(path + "deployment/", json={**payload, "site_revision_uid": str(uuid4())}).status_code == 422
        assert client.get(CATALOG).json()["connectors"] == []
        initial = client.put(path + "deployment/", json=payload)
        assert initial.status_code == 200, initial.text
        assert initial.json()["installation_uid"] == str(installation)
        assert initial.json()["version"] == 1
        assert client.put(path + "deployment/", json=payload).json() == initial.json()
        inactive = client.get(CATALOG).json()["connectors"][0]
        assert inactive["site"] is None and inactive["enabled"] is False
        activated = client.put(path + "activation/", json={
            "expected_version": 1, "enabled": True, "request_uid": str(uuid4()),
        })
        assert activated.status_code == 200, activated.text
        current = client.get(CATALOG).json()["connectors"][0]
        assert current["enabled"] is True
        assert current["site"] == {
            "release_uid": site, "revision_uid": revision, "origin": origin,
        }
        updated = client.put(path + "deployment/", json=select_site(site, next_revision, origin))
        assert updated.status_code == 200, updated.text
        assert client.get(CATALOG).json()["connectors"][0]["site"]["revision_uid"] == next_revision
        replacement_payload = select_site(replacement, replacement_revision, replacement_origin)
        assert client.put(path + "deployment/", json=replacement_payload).status_code == 200
        current = client.get(CATALOG).json()["connectors"][0]
        assert current["site"]["release_uid"] == replacement
        assert current["enabled"] is True
        assert client.put(path + "activation/", json={
            "expected_version": current["version"] - 1, "enabled": False, "request_uid": str(uuid4()),
        }).status_code == 409
        assert client.put(path + "activation/", json={
            "expected_version": current["version"], "enabled": False, "request_uid": str(uuid4()),
        }).status_code == 200
        assert client.put(path + "deployment/", json=replacement_payload).status_code == 200
        assert client.get(CATALOG).json()["connectors"][0]["site"] is None


def test_connector_switch_requires_declared_active_modules(integration_environment, monkeypatch):
    actor, _ = integration_environment
    monkeypatch.setenv(MODULES_SETTING, "base,crm,finance")
    scope = UUID(os.environ[LOCAL_SCOPE_SETTING])
    service = Service(configured_store(local=True), scope, actor, can_manage=True)
    site, revision = str(uuid4()), str(uuid4())
    path = CATALOG + "fixture-connector/"
    registration = {"site_release_uid": site, "site_revision_uid": revision}
    monkeypatch.setenv("ERP_CONNECTOR_LOCAL_CATALOG_SITES", json.dumps({
        site: {"origin": "http://127.0.0.1:49411", "revision_uid": revision, "connector_key": "fixture-connector"},
    }))

    def set_modules(keys):
        return service.save_activation(ActivationInput(
            active_module_keys=keys,
            expected_version=service.integration_policy()["version"],
            request_uid=uuid4(),
        ), set(MODULES))

    with TestClient(create_app(), base_url="http://localhost", client=("127.0.0.1", 49092)) as client:
        def entry():
            return client.get(CATALOG).json()["connectors"][0]

        def toggle(enabled, version):
            return client.put(path + "activation/", json={
                "enabled": enabled, "expected_version": version, "request_uid": str(uuid4()),
            })

        legacy = client.put(path + "deployment/", json=registration)
        assert legacy.status_code == 200, legacy.text
        assert entry()["required_module_keys"] is None
        blocked = toggle(True, legacy.json()["version"])
        assert blocked.status_code == 409
        assert blocked.json()["error"]["code"] == "connector_module_requirements_missing"

        for invalid in (None, ["unknown"], ["finance", "finance"]):
            assert client.put(path + "deployment/", json={
                **registration, "required_module_keys": invalid,
            }).status_code == 422
        declared = client.put(path + "deployment/", json={**registration, "required_module_keys": ["finance"]})
        assert declared.status_code == 200, declared.text
        assert client.put(path + "deployment/", json=registration).json() == declared.json()
        version = declared.json()["version"]
        current = entry()
        assert current["required_module_keys"] == ["finance"]
        assert current["activation_blocker"]["module_keys"] == ["finance"]
        blocked = toggle(True, version)
        assert blocked.status_code == 409
        assert blocked.json()["error"]["code"] == "connector_required_modules_inactive"
        assert not entry()["enabled"]
        assert entry()["version"] == version

        set_modules(["crm", "finance"])
        assert entry()["activation_blocker"] is None
        enabled = toggle(True, version)
        assert enabled.status_code == 200, enabled.text
        set_modules(["crm"])
        assert entry()["enabled"]
        assert entry()["activation_blocker"]["module_keys"] == ["finance"]
        assert toggle(False, enabled.json()["version"]).status_code == 200
        assert not entry()["enabled"]


def test_connector_switch_controls_optional_resources(integration_environment, monkeypatch):
    from src.erp.user_preferences import connector_catalog

    site, revision, mcp, agent, replacement, unavailable = (str(uuid4()) for _ in range(6))
    key = "google-workspace"
    path = CATALOG + key + "/"
    payload = {"site_release_uid": site, "site_revision_uid": revision, "required_module_keys": []}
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
        base_registration = client.put(path + "deployment/", json=payload)
        assert base_registration.status_code == 200, base_registration.text
        assert client.put(path + "deployment/", json={**payload, "mcp_resource_release_uid": mcp}).status_code == 409
        first = client.put(path + "deployment/", json={
            **payload, "mcp_resource_release_uid": mcp, "agent_uid": unavailable,
            "expected_version": base_registration.json()["version"],
        })
        assert first.status_code == 200, first.text
        assert first.json()["optional_errors"]["agent_uid"]
        pending = client.get(CATALOG).json()["connectors"][0]["pending"]
        assert pending == {"site_release_uid": site, "mcp_resource_release_uid": mcp, "agent_uid": None}
        second = client.put(path + "deployment/", json={
            **payload, "agent_uid": agent, "expected_version": first.json()["version"],
        })
        assert second.status_code == 200, second.text
        decision = client.put(path + "activation/", json={
            "expected_version": second.json()["version"], "enabled": True, "request_uid": str(uuid4()),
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
        assert pending["mcp"] is None and pending["agent"]["uid"] == replacement
        assert client.put(path + "deployment/", json={
            **payload, "agent_uid": agent, "expected_version": version,
        }).status_code == 409
