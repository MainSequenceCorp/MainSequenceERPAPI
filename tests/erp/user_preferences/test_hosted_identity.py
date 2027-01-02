from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from api.erp.main import create_app
from api.erp.user_preferences import main as settings_api
from mainsequence.client import OrganizationEnvironment, User
from mainsequence.client.models_user import RequestUserIdentity
from mainsequence.server import fastapi as identity

ASSERTION = {"X-MainSequence-Caller-Assertion": "fixture"}


@pytest.fixture
def hosted_caller(monkeypatch):
    caller = SimpleNamespace(
        user_uid=str(uuid4()),
        is_organization_admin=False,
        release_uid=str(uuid4()),
        environment_uid=str(uuid4()),
        _requester=None,
    )

    def verify(assertion):
        assert assertion == "fixture"
        return caller

    monkeypatch.setenv("MAINSEQUENCE_CALLER_AUTH_MODE", "assertion")
    monkeypatch.setenv("MAINSEQUENCE_ORGANIZATION_ENVIRONMENT_UID", caller.environment_uid)
    monkeypatch.setattr(
        identity.CallerAssertionVerifier,
        "from_environment",
        lambda: SimpleNamespace(verify=verify),
    )
    return caller


@pytest.mark.parametrize(
    ("profile_type", "filter_match", "status"),
    [
        (None, "exact", 200),
        (None, "different", 403),
        (None, "inactive", 403),
        (None, "workload", 403),
        ("workload", "unused", 403),
    ],
)
def test_hosted_bootstrap_requires_exact_active_human_proof(
    monkeypatch, hosted_caller, profile_type, filter_match, status
):
    actor = hosted_caller.user_uid
    calls = []

    def profile(uid, *, as_caller):
        assert as_caller is True
        assert uid == actor
        return SimpleNamespace(
            uid=uid, is_active=True, identity_type=profile_type, is_organization_admin=True
        )

    def filtered(*, uid, identity_type, as_caller):
        assert as_caller is True
        assert uid == actor and identity_type == "human"
        calls.append(uid)
        return [SimpleNamespace(
            uid=str(uuid4()) if filter_match == "different" else uid,
            is_active=filter_match != "inactive",
            identity_type="workload" if filter_match == "workload" else None,
        )]

    monkeypatch.setattr(User, "get_by_uid", profile)
    monkeypatch.setattr(User, "filter", filtered)

    async def assistant(*_args, **_kwargs):
        return {"enabled": False, "runtime": None, "agent_uid": None, "environment_uid": None}

    monkeypatch.setattr(settings_api, "configured_store", lambda **kwargs: SimpleNamespace(one=lambda _: None))
    monkeypatch.setattr(settings_api, "module_overview", lambda *_args, **_kwargs: {})
    monkeypatch.setattr(settings_api, "resolve_assistant", assistant)

    with TestClient(create_app(), headers=ASSERTION) as client:
        response = client.get("/api/erp/v1/bootstrap/")

    assert response.status_code == status
    assert calls == ([actor] if profile_type is None else [])
    if status == 200:
        assert response.json()["current_user"]["uid"] == actor
        assert response.json()["can_manage"] is False
    else:
        assert response.json()["error"]["code"] == "person_required"


@pytest.mark.parametrize(("module", "path", "team_variable"), [
    ("crm", "/api/erp/v1/integrations/crm.google-contacts/admission/", "CRM_WRITER_TEAM_UIDS"),
    ("base", "/api/erp/v1/integrations/google-workspace.base.people-import/admission/", "BASE_READER_TEAM_UIDS"),
    ("finance", "/api/erp/v1/integrations/google-workspace.finance.drive-import/admission/", "FINANCE_WRITER_TEAM_UIDS"),
])
def test_hosted_connector_lookup_keeps_workload_and_role_checks(
    monkeypatch, hosted_caller, module, path, team_variable
):
    actor = str(uuid4())
    org = str(uuid4())
    team = str(uuid4())
    installation = uuid4()
    person = SimpleNamespace(
        uid=actor,
        is_active=True,
        identity_type=None,
        organization=SimpleNamespace(uid=org),
        organization_teams=[],
        is_organization_admin=False,
    )
    registration = SimpleNamespace(
        installation_uid=installation, workload_uid=uuid4(), generation=1,
        key=path.split("/")[-3], workflow_key=path.split("/")[-3].removeprefix("google-workspace."),
        workflow=SimpleNamespace(module=module), admin_only=False,
    )
    monkeypatch.setenv(team_variable, team)
    monkeypatch.setattr(User, "get_by_uid", lambda uid, *, as_caller: person)
    monkeypatch.setattr(User, "filter", lambda **query: [person])
    monkeypatch.setattr(
        OrganizationEnvironment,
        "get_by_uid",
        lambda uid: SimpleNamespace(organization_owner_uid=org),
    )
    monkeypatch.setattr(
        settings_api, "require_integration",
        lambda *_args, **_kwargs: {"version": 1, "connector_binding": registration},
    )

    with TestClient(create_app(), headers=ASSERTION) as client:
        assert client.post(path, json={"actor_uid": actor}).status_code == 403
        registration.workload_uid = UUID(str(hosted_caller.user_uid))
        assert client.post(path, json={"actor_uid": actor}).status_code == 403
        person.organization_teams = [team]
        response = client.post(path, json={"actor_uid": actor})
        assert response.status_code == 200
        assert response.json()["installation_uid"] == str(installation)
        if module == "finance":
            person.organization.uid = str(uuid4())
            assert client.post(path, json={"actor_uid": actor}).status_code == 403
            person.organization.uid = org
            person.organization_teams = []
            assert client.post(path, json={"actor_uid": actor}).status_code == 403
            person.organization_teams = [team]
        if module == "base":
            command = {"actor_uid": actor, "operation": "configure"}
            assert client.post(path, json=command).status_code == 403
            monkeypatch.setenv("BASE_WRITER_TEAM_UIDS", team)
            assert client.post(path, json=command).status_code == 200
        registration.admin_only = True
        denied = client.post(path, json={"actor_uid": actor})
        assert denied.status_code == 403
        assert denied.json()["error"]["code"] == "integration_admin_required"
        person.is_organization_admin = True
        assert client.post(path, json={"actor_uid": actor}).status_code == 200


def test_banking_admission_requires_exact_signed_person_and_finance_access(monkeypatch, hosted_caller):
    from src.erp.user_preferences.integrations import BANKING_ADMISSION_KEY

    actor = str(uuid4())
    team = str(uuid4())
    path = f"/api/erp/v1/integrations/{BANKING_ADMISSION_KEY}/admission/"
    registration = SimpleNamespace(
        key=BANKING_ADMISSION_KEY, workload_uid=uuid4(),
        installation_uid=uuid4(), generation=1, admin_only=False,
    )
    monkeypatch.setattr(
        settings_api, "require_integration",
        lambda *_args, **_kwargs: {"version": 1, "connector_binding": registration},
    )
    monkeypatch.setattr(User, "get_by_uid", lambda *_, **__: pytest.fail("called the directory"))
    monkeypatch.setattr(RequestUserIdentity, "in_teams", lambda self, teams, **kwargs: {team} & set(teams))
    monkeypatch.setenv("FINANCE_READER_TEAM_UIDS", team)
    with TestClient(create_app(), headers=ASSERTION) as client:
        hosted_caller._requester = SimpleNamespace(user_uid=actor, is_organization_admin=False)
        assert client.post(path, json={"actor_uid": actor}).status_code == 403
        registration.workload_uid = UUID(hosted_caller.user_uid)
        assert client.post(path, json={"actor_uid": str(uuid4())}).status_code == 403
        assert client.post(path, json={"actor_uid": actor}).status_code == 200
        configure = {"actor_uid": actor, "operation": "configure"}
        assert client.post(path, json=configure).status_code == 403
        hosted_caller._requester.is_organization_admin = True
        assert client.post(path, json=configure).status_code == 200
        hosted_caller._requester = None
        assert client.post(path, json=configure).status_code == 403


def test_connector_registration_requires_direct_workload(monkeypatch, hosted_caller):
    path = "/api/erp/v1/connector-catalog/google-workspace/deployment/"
    branch, job_run = uuid4(), uuid4()
    caller_uid = hosted_caller.user_uid
    installation = {"version": 3, "repository_branch_uid": str(branch), "publisher_workload_uids": []}
    store = SimpleNamespace(one=lambda _: installation)
    monkeypatch.setattr(settings_api, "configured_store", lambda: store)

    def publisher_branch(actor):
        if str(actor) != caller_uid:
            raise settings_api.connector_catalog.publisher_required()
        return branch

    monkeypatch.setattr(settings_api.connector_catalog, "publisher_branch", publisher_branch)
    query = {"job_run_uid": str(job_run)}
    with TestClient(create_app(), headers=ASSERTION) as client:
        assert client.get(path).json() == {"version": 3}
        assert client.get(path, params=query).json() == {"version": 3}
        assert client.get(path, params={**query, "unexpected": "1"}).status_code == 422
        assert client.put(path.replace("deployment", "enrollment")).status_code == 404
        hosted_caller._requester = SimpleNamespace(user_uid=str(uuid4()), is_organization_admin=True)
        response = client.get(path, params=query)
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "connector_publisher_required"
        hosted_caller._requester = None
        hosted_caller.user_uid = str(uuid4())
        response = client.get(path, params=query)
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "connector_publisher_required"
