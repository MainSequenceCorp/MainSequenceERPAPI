"""The Contacts workflow is optional and shares the versioned module policy."""

import json
import os
from contextlib import nullcontext
from secrets import token_urlsafe
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import delete, insert, select, update

from api.erp.user_preferences.local import create_app
from mainsequence.client import User
from metatables import MetaTableTransactionGuardError, configure_local_client
from src.erp.module_access import admission, admission_for, require_integration
from src.erp.modules import MODULES
from src.erp.user_preferences.admission import POLICY_LABEL, guard_active, require_active
from src.erp.user_preferences.errors import UserPreferencesError
from src.erp.user_preferences.integrations import LOCAL_TOKEN_HEADER, Binding
from src.erp.user_preferences.metatables import (
    MODELS,
    ConnectorCatalogChange,
    ConnectorInstallation,
    ConnectorRegistryRevision,
    EnvironmentModuleActivation,
    ModuleAdmissionLock,
)
from src.erp.user_preferences.schemas import ConnectorDeploymentInput
from src.erp.user_preferences.scope import (
    LOCAL_SCOPE_SETTING,
    MODULES_SETTING,
    SOURCE_SETTING,
    configured_source,
)
from src.erp.user_preferences.service import Service
from src.erp.user_preferences.store import configured_store

GOOGLE_CONTACTS, GOOGLE_GMAIL, GOOGLE_CALENDAR = "crm.google-contacts", "crm.google-gmail", "crm.google-calendar"
INSTALLATION_SETTING = "ERP_GOOGLE_CONTACTS_INSTALLATION_UID"
RELEASE_SETTING = "ERP_GOOGLE_CONTACTS_CONNECTOR_RELEASE_UID"
LOCAL_TOKEN_SETTING = "ERP_GOOGLE_CONTACTS_LOCAL_TOKEN"
SETTINGS = "/api/erp/v1/integrations/"
CONTACTS = SETTINGS + GOOGLE_CONTACTS + "/"
GOOGLE_ACTIVATION = "/api/erp/v1/connector-catalog/google-workspace/activation/"


CATALOG = "/api/erp/v1/connector-catalog/"
BINDINGS = "/api/erp/v1/connector-bindings/"


def register_local(client, monkeypatch, key):
    site, revision = str(uuid4()), str(uuid4())
    setting = "ERP_CONNECTOR_LOCAL_CATALOG_SITES"
    sites = json.loads(os.environ.get(setting, "{}"))
    sites[site] = {"origin": "http://127.0.0.1:49411", "revision_uid": revision, "connector_key": key}
    monkeypatch.setenv(setting, json.dumps(sites))
    response = client.put(CATALOG + key + "/deployment/", json={
        "site_release_uid": site, "site_revision_uid": revision,
    })
    assert response.status_code == 200, response.text
    return response.json()


def publish(client, key, release, workflows, expected, status=200, **extra):
    response = client.put(BINDINGS + key + "/", json={
        "release_uid": str(release), "workflows": workflows, "expected_revision": expected, **extra,
    })
    assert response.status_code == status, response.text
    return response.json()


@pytest.fixture
def integration_environment(monkeypatch, request):
    expected = os.environ.get("ERP_USER_PREFERENCES_TEST_SOURCE_UID")
    if not expected:
        pytest.skip("Set ERP_USER_PREFERENCES_TEST_SOURCE_UID to the verified local DataSource")
    configure_local_client()
    monkeypatch.setenv(SOURCE_SETTING, expected)
    monkeypatch.setenv(MODULES_SETTING, "base,crm")
    assert configured_source(local=True) == UUID(expected)
    scope, installation, release, second_release = (uuid4() for _ in range(4))
    local_token = token_urlsafe(32)
    monkeypatch.setenv(LOCAL_SCOPE_SETTING, str(scope))
    monkeypatch.setenv(INSTALLATION_SETTING, str(installation))
    monkeypatch.setenv(RELEASE_SETTING, str(release))
    monkeypatch.setenv("ERP_GOOGLE_CONTACTS_CONNECTOR_LOCAL_ORIGIN", "http://127.0.0.1:49402")
    monkeypatch.setenv("ERP_CONNECTOR_LOCAL_TARGETS", json.dumps({
        str(second_release): {"origin": "http://127.0.0.1:49403"},
    }))
    monkeypatch.setenv(LOCAL_TOKEN_SETTING, local_token)
    actor = UUID(str(User.get_authenticated_user_details().uid))
    store = configured_store(local=True)
    assert Service(store, scope, actor, can_manage=True).seed(["crm"], MODULES.keys())["version"] == 1
    try:
        yield store, scope, actor, installation, local_token, release, second_release
    finally:
        store.write([
            delete(model.__table__).where(model.environment_uid == scope)
            for model in reversed(MODELS)
        ])


def test_optional_connector_settings_fresh_policy_and_atomic_guard(integration_environment, monkeypatch):
    store, scope, actor, installation, local_token, release, _ = integration_environment
    headers = {LOCAL_TOKEN_HEADER: local_token}
    payload = {"actor_uid": str(actor)}
    with TestClient(create_app(), base_url="http://localhost", client=("127.0.0.1", 49092)) as client:
        assert client.get(SETTINGS).json()["integrations"] == []
        register_local(client, monkeypatch, "google-workspace")
        assert publish(client, "google-workspace", release, [
            "crm.contacts-import", "crm.gmail-review-and-sync", "crm.calendar-import",
        ], 0) == {"revision": 1}
        before = client.get(SETTINGS)
        assert before.status_code == 200, before.text
        before_info = before.json()
        assert before_info["policy_version"] == 2
        assert before_info["can_manage"] is True
        assert before_info["integrations"][:1] == [
            {
                "key": GOOGLE_CONTACTS,
                "title": "Contacts import",
                "connector_key": "google-workspace",
                "workflow_key": "crm.contacts-import",
                "module_key": "crm",
                "capability": "people.contacts",
                "provisioned": True,
                "active": False,
                "can_access": False,
                "connector_release_uid": str(release),
                "admin_only": False,
                "placement": None,
                "binding_generation": 1,
                "frontend": None,
            }
        ]
        assert [entry["key"] for entry in before_info["integrations"]] == [GOOGLE_CONTACTS, GOOGLE_GMAIL, GOOGLE_CALENDAR]
        assert all(not entry["can_access"] for entry in before_info["integrations"])
        assert client.post(CONTACTS + "admission/", json=payload, headers=headers).status_code == 403
        assert client.put(CONTACTS, json={"active": True, "expected_version": 2, "request_uid": str(uuid4())}).status_code == 409
        enable = {"enabled": True, "expected_version": 1, "request_uid": str(uuid4())}
        result = client.put(GOOGLE_ACTIVATION, json=enable)
        assert result.status_code == 200, result.text
        enabled = client.get(SETTINGS).json()
        assert enabled["policy_version"] == 3
        assert all(entry["can_access"] for entry in enabled["integrations"])
        assert client.put(GOOGLE_ACTIVATION, json=enable).json() == result.json()
        assert client.put(GOOGLE_ACTIVATION, json={**enable, "enabled": False}).status_code == 409
        assert client.post(CONTACTS + "admission/", json=payload).status_code == 403
        assert client.post(
            CONTACTS + "admission/", json={"actor_uid": str(uuid4())}, headers=headers
        ).status_code == 403
        admitted = client.post(CONTACTS + "admission/", json=payload, headers=headers)
        assert admitted.status_code == 200, admitted.text
        assert admitted.json() == {
            "policy_version": 3,
            "binding": GOOGLE_CONTACTS,
            "binding_generation": 1,
            "environment_uid": str(scope),
            "installation_uid": str(installation),
        }
        guard = guard_active(scope, ["crm"], store.data_source_uid, local=True, policy_version=3)
        disabled = client.put(
            GOOGLE_ACTIVATION, json={"enabled": False, "expected_version": 2, "request_uid": str(uuid4())}
        )
        assert disabled.status_code == 200, disabled.text
        inactive = client.get(SETTINGS).json()
        assert inactive["policy_version"] == 4
        assert all(not entry["can_access"] for entry in inactive["integrations"])
        assert client.post(CONTACTS + "admission/", json=payload, headers=headers).status_code == 403

    lock = ModuleAdmissionLock.__table__
    with pytest.raises(MetaTableTransactionGuardError) as error:
        store.write([
            *guard,
            update(lock).where(lock.c.environment_uid == scope).values(lock_marker=7),
        ])
    assert error.value.label == POLICY_LABEL
    assert store.one(select(lock).where(lock.c.environment_uid == scope))["lock_marker"] == 0
    assert require_active(scope, ["crm"], local=True)["version"] == 4
    audit = ConnectorCatalogChange.__table__
    saved = store.one(select(audit).where(audit.c.environment_uid == scope, audit.c.version == 3))
    assert saved["kind"] == "activation" and saved["details"]["enabled"] is False



def test_workflow_binding_updates_preserve_other_installations(integration_environment, monkeypatch):
    store, scope, actor, installation, local_token, release, second_release = integration_environment
    from src.erp.user_preferences.connector_registry import cleanup_registrations, read_bindings

    workflow = ["crm.contacts-import"]
    headers = {LOCAL_TOKEN_HEADER: local_token}

    with TestClient(create_app(), base_url="http://localhost", client=("127.0.0.1", 49092)) as client:
        assert register_local(client, monkeypatch, "google-workspace")["installation_uid"] == str(installation)
        register_local(client, monkeypatch, "test-contacts")
        assert publish(client, "google-workspace", release, workflow, 0) == {"revision": 1}
        previous = read_bindings(store, scope, 1)[GOOGLE_CONTACTS]
        assert previous.installation_uid == installation
        activation = client.put(GOOGLE_ACTIVATION, json={
            "enabled": True, "expected_version": 1, "request_uid": str(uuid4()),
        })
        assert activation.status_code == 200, activation.text

        assert publish(client, "test-contacts", second_release, workflow, 0, 409)["error"]["code"] == "registry_revision_changed"
        assert publish(client, "test-contacts", second_release, ["finance.future-workflow"], 1, 422)["error"]["code"] == "unknown_workflow"
        assert publish(client, "test-contacts", second_release, workflow, 1) == {"revision": 2}
        assert publish(client, "test-contacts", second_release, workflow, 2) == {"revision": 2}
        active_registry = client.get("/api/erp/v1/connector-registry/").json()
        assert active_registry["revision"] == 2
        assert len(active_registry["bindings"]) == 2
        derived = read_bindings(store, scope, 2)
        assert derived[GOOGLE_CONTACTS] == previous
        assert derived["test-contacts.crm.contacts-import"].installation_uid != installation
        assert {item["key"]: item["active"] for item in client.get(SETTINGS).json()["integrations"]} == {
            GOOGLE_CONTACTS: True,
            "test-contacts.crm.contacts-import": False,
        }

        assert publish(client, "google-workspace", release, [], 2) == {"revision": 3}
        assert [binding.release_uid for binding in cleanup_registrations(
            store, scope, "google-workspace", installation
        )] == [release]
        assert client.post(CONTACTS + "admission/", json={"actor_uid": str(actor)}, headers=headers).status_code == 404
        assert publish(client, "google-workspace", release, workflow, 3) == {"revision": 4}
        rebound = read_bindings(store, scope, 4)[GOOGLE_CONTACTS]
        assert rebound.installation_uid == installation
        assert rebound.generation == 4
        assert {item["key"]: item["active"] for item in client.get(SETTINGS).json()["integrations"]} == {
            GOOGLE_CONTACTS: True,
            "test-contacts.crm.contacts-import": False,
        }
        assert client.post("/api/erp/v1/connector-registry/revisions/", json={}).status_code == 404


@pytest.mark.parametrize("settings", [
    {"crm.calendar-import": {"admin_only": True}},
    {"crm.contacts-import": {"admin_only": "true"}},
    {"crm.contacts-import": {"placement": "settings"}},
    {"crm.contacts-import": {"placement": "unknown"}},
    {"crm.contacts-import": {"operations": {}}},
])
def test_connector_binding_rejects_invalid_workflow_settings(settings):
    from src.erp.user_preferences.schemas import ConnectorBindingInput

    with pytest.raises(ValidationError):
        ConnectorBindingInput.model_validate({
            "expected_revision": 0,
            "release_uid": str(uuid4()),
            "workflows": ["crm.contacts-import"],
            "workflow_settings": settings,
        })


def test_admin_only_workflow_uses_verified_requester(monkeypatch):
    from types import SimpleNamespace

    from src.erp.user_preferences import admission as policy_admission
    from src.erp.user_preferences.integrations import Binding

    binding = Binding(
        key=GOOGLE_CONTACTS, connector_key="google-workspace", workflow_key="crm.contacts-import",
        release_uid=uuid4(), workload_uid=uuid4(), installation_uid=uuid4(), generation=2,
        admin_only=True,
    )
    policy = {"version": 3, "active_module_keys": ["crm"], "connector_binding": binding}
    monkeypatch.setattr(policy_admission, "require_integration", lambda *_args, **_kwargs: policy)
    monkeypatch.setattr(User, "get_logged_user", lambda: SimpleNamespace(is_organization_admin=True))
    requester = SimpleNamespace(is_organization_admin=False)
    monkeypatch.setattr(User, "get_requester", lambda: requester)
    token = admission.set(admission_for(uuid4(), local=False, policy=policy, provisioned={"base", "crm"}))
    try:
        with pytest.raises(UserPreferencesError) as error:
            require_integration(GOOGLE_CONTACTS)
        assert error.value.code == "integration_admin_required"
        requester.is_organization_admin = True
        assert require_integration(GOOGLE_CONTACTS) == policy
    finally:
        admission.reset(token)


def test_binding_settings_preserve_unchanged_generation():
    from src.erp.user_preferences.connector_registry import _replacement_bindings
    from src.erp.user_preferences.integrations import integration_overview
    from src.erp.user_preferences.schemas import ConnectorBindingInput

    google_uid, banking_uid, google_release, bank_release = (uuid4() for _ in range(4))
    contacts = ConnectorBindingInput(
        expected_revision=0, release_uid=google_release, workflows=["crm.contacts-import"],
    )
    banking = ConnectorBindingInput(
        expected_revision=0, release_uid=bank_release, workflows=["finance.bank-reconciliation"],
    )
    first = _replacement_bindings("google-workspace", contacts, google_uid, None, {}, 1)
    first = _replacement_bindings("banking", banking, banking_uid, None, first, 1)
    contacts_changed = ConnectorBindingInput(
        expected_revision=1, release_uid=google_release, workflows=["crm.contacts-import"],
        workflow_settings={"crm.contacts-import": {"admin_only": True, "placement": "settings"}},
    )
    banking_changed = ConnectorBindingInput(
        expected_revision=1, release_uid=bank_release, workflows=["finance.bank-reconciliation"],
        workflow_settings={"finance.bank-reconciliation": {"placement": "module_menu"}},
    )
    second = _replacement_bindings("google-workspace", contacts_changed, google_uid, None, first, 2)
    second = _replacement_bindings("banking", banking_changed, banking_uid, None, second, 2)
    policy = {
        "version": 4, "connector_registry_revision": 2,
        "active_module_keys": ["crm", "finance"], "active_integration_keys": list(first),
    }
    provisioned = {"base", "crm", "finance"}
    regular = integration_overview(policy, second, provisioned, may_use=lambda _: True, can_manage=False)
    admin = integration_overview(policy, second, provisioned, may_use=lambda _: True, can_manage=True)
    contacts = next(entry for entry in regular["integrations"] if entry["key"] == GOOGLE_CONTACTS)
    banking = next(entry for entry in regular["integrations"] if entry["connector_key"] == "banking")
    assert contacts["active"] and not contacts["can_access"]
    assert contacts["placement"] == "settings" and contacts["binding_generation"] == 1
    assert next(entry for entry in admin["integrations"] if entry["key"] == GOOGLE_CONTACTS)["can_access"] is True
    assert banking["active"] and banking["can_access"]
    assert banking["placement"] == "module_menu" and banking["binding_generation"] == 1
    assert all(first[key].installation_uid == binding.installation_uid for key, binding in second.items())


def test_connector_switch_controls_current_site(integration_environment, monkeypatch):
    _, _, _, installation, _, _, _ = integration_environment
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


@pytest.mark.parametrize("imported", ["new", "site-less", "approved"])
def test_verified_deployment_adopts_installation_and_survives_job_recreation(
    integration_environment, monkeypatch, imported,
):
    from src.erp.user_preferences import connector_catalog, connector_publisher
    from src.erp.user_preferences.service import now

    store, scope, operator, installation_uid, _, legacy_release_uid, _ = integration_environment
    key = "banking"
    branch_uid, site_uid, revision, deployment_run_uid = (uuid4() for _ in range(4))
    existing_approval = site_uid if imported == "approved" else None
    if imported != "new":
        store.write([insert(ConnectorInstallation.__table__).values(
            uid=installation_uid, environment_uid=scope, connector_key=key, version=1,
            publisher_workload_uids=[], updated_at=now(), approved_site_release_uid=existing_approval,
        )])
    if imported == "site-less":
        registry, activation = ConnectorRegistryRevision.__table__, EnvironmentModuleActivation.__table__
        binding = Binding(
            key="banking.finance.bank-reconciliation", connector_key=key, workflow_key="finance.bank-reconciliation",
            release_uid=legacy_release_uid, workload_uid=None, installation_uid=installation_uid, generation=1,
        )
        store.write([
            insert(registry).values(
                environment_uid=scope, revision=1, published_by_uid=operator, published_at=now(),
                document_yaml="", bindings=[binding.model_dump(mode="json")],
            ),
            update(activation).where(activation.c.environment_uid == scope).values(connector_registry_revision=1),
        ])
    current = SimpleNamespace(
        branch_uid=branch_uid, actor=uuid4(), job_uid=uuid4(), job_run_uid=uuid4(),
        api_state="succeeded", site_state="succeeded", promoted_revision=revision,
    )

    def platform_site(pk):
        assert pk == str(site_uid)
        return SimpleNamespace(
            uid=site_uid, code_repository_branch_uid=branch_uid, active_revision=revision,
            release_kind="static_site", public_url="https://banking.example.com",
        )

    def platform_branch(pk, include):
        assert (pk, include) == (str(current.branch_uid), "workflow_runs")
        return SimpleNamespace(
            uid=current.branch_uid, organization_environment_uid=scope,
            workflow_runs=[connector_publisher._WorkflowRun(
                workflow_path=connector_publisher.WORKFLOW_PATH,
                steps=[
                    {"operation": "deploy", "resource_key": key, "state": current.api_state},
                    {"operation": "deploy", "resource_key": key + "-site", "state": current.site_state,
                     "deployment_run_uid": deployment_run_uid},
                    {"operation": "run_job", "resource_key": "register-" + key, "state": "running",
                     "job_run_uid": current.job_run_uid},
                ],
            )],
        )

    monkeypatch.setattr(connector_publisher, "reads_as_caller", nullcontext)
    monkeypatch.setattr(connector_publisher._DirectoryUser, "get_by_uid", lambda uid: SimpleNamespace(
        uid=current.actor, is_active=True, identity_type="workload", job_uid=current.job_uid,
        code_repository_branch_uid=current.branch_uid,
    ))
    monkeypatch.setattr(connector_publisher.JobRun, "get", lambda pk: SimpleNamespace(
        uid=current.job_run_uid, job_uid=current.job_uid, code_repository_branch_uid=current.branch_uid,
        organization_environment_uid=scope,
    ))
    monkeypatch.setattr(connector_publisher._PublisherBranch, "get", platform_branch)
    monkeypatch.setattr(connector_publisher._SiteDeploymentRun, "get", lambda pk: SimpleNamespace(
        uid=deployment_run_uid, state="succeeded", code_repository_branch_uid=current.branch_uid,
        target=SimpleNamespace(uid=site_uid, kind="static_site", revision=SimpleNamespace(uid=current.promoted_revision)),
    ))
    monkeypatch.setattr(connector_catalog.SiteReleaseMetadata, "get", platform_site)
    def legacy_release(uid__in, code_repository_branch_uid, release_kind):
        assert (uid__in, code_repository_branch_uid, release_kind) == (
            [str(legacy_release_uid)], str(branch_uid), "fastapi",
        )
        return [SimpleNamespace(uid=legacy_release_uid, release_kind="fastapi", code_repository_branch_uid=branch_uid)]

    monkeypatch.setattr(connector_catalog.ResourceRelease, "filter_admin", legacy_release)

    def publish():
        return connector_catalog.register(
            store, scope, key, current.actor,
            ConnectorDeploymentInput(site_release_uid=site_uid, site_revision_uid=revision, job_run_uid=current.job_run_uid),
            local=False,
        )

    for attr in ("api_state", "site_state"):
        setattr(current, attr, "failed")
        with pytest.raises(UserPreferencesError, match="verified deployment Job"):
            publish()
        setattr(current, attr, "succeeded")
    current.promoted_revision = uuid4()
    with pytest.raises(UserPreferencesError, match="verified deployment Job"):
        publish()
    current.promoted_revision = revision
    assert (connector_catalog.find_installation(store, scope, key) is None) == (imported == "new")
    registered = publish()
    saved = connector_catalog.find_installation(store, scope, key)
    assert saved["repository_branch_uid"] == str(branch_uid)
    assert saved["approved_site_release_uid"] == (str(existing_approval) if existing_approval else None)
    assert saved["publisher_workload_uids"] == []
    assert registered["version"] == (1 if imported == "new" else 2)
    if imported != "new":
        assert registered["installation_uid"] == str(installation_uid)
    if imported == "site-less":
        assert connector_catalog.read_bindings(store, scope, 1)[binding.key] == binding
    current.actor, current.job_uid, current.job_run_uid = (uuid4() for _ in range(3))
    assert publish() == registered
    current.branch_uid = uuid4()
    with pytest.raises(UserPreferencesError, match="verified deployment Job"):
        publish()


def test_connector_switch_controls_optional_resources(integration_environment, monkeypatch):
    from src.erp.user_preferences import connector_catalog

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
