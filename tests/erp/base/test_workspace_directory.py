import os
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import delete, select

from api.erp.user_preferences.main import create_app
from api.erp.user_preferences.workspace_users import sync_workspace_user
from mainsequence.client import User
from metatables import upgrade_application
from src.erp.base.metatables import AuditEvent, Party
from src.erp.base.schemas import SettingsInput
from src.erp.base.service import BaseError
from src.erp.base.workspace_directory import (
    ENROLLMENTS,
    LINKS,
    OPERATIONS,
    WorkspaceCompanyQuery,
    WorkspaceDirectory,
    WorkspaceEnrollmentCommand,
    WorkspaceImportCommand,
    WorkspaceUserCommand,
    source_link_uid,
)
from src.erp.people.metatables import AuditEvent as EmployeeAudit
from src.erp.people.metatables import Employee
from src.erp.user_preferences.integrations import WORKSPACE_USERS_BINDING
from src.erp.user_preferences.metatables import MODELS as POLICY_MODELS
from src.erp.user_preferences.scope import MODULES_SETTING, SOURCE_SETTING, configured_source
from src.erp.user_preferences.service import Service as Policy
from src.erp.user_preferences.store import configured_store


@pytest.fixture
def workspace(base_service, records):
    environment, installation, enrollment, token = uuid4(), uuid4(), uuid4(), uuid4().hex
    shared = {
        "actor_uid": base_service.actor_uid,
        "installation_uid": installation,
        "binding_generation": 1,
        "enrollment_revision": enrollment,
        "customer_id": "C" + token,
    }
    directory = WorkspaceDirectory(base_service, environment, lambda: [])
    people = set()

    def command(revision, **fields):
        return WorkspaceUserCommand(
            **{
                **shared,
                "user_id": "user-1",
                "operation_uid": uuid4(),
                "observation_revision": revision,
                "source_state": "active",
                "primary_email": f"workspace-{token}@example.org",
                "name": "Workspace test Person",
                **fields,
            }
        )

    def apply(observation):
        result = directory.sync_user(observation)
        if result.outcome == "created":
            people.add(result.person_uid)
        return result

    def enroll(**values):
        return directory.configure(
            WorkspaceEnrollmentCommand(**{**shared, "enabled": True, **values})
        )

    yield SimpleNamespace(
        created_people=people,
        apply=apply,
        command=command,
        enroll=enroll,
        directory=directory,
        environment=environment,
        shared=shared,
        store=base_service.store,
    )
    enrollments = select(ENROLLMENTS.c.uid).where(ENROLLMENTS.c.environment_uid == environment)
    links = select(LINKS.c.uid).where(LINKS.c.environment_uid == environment)
    audit = AuditEvent.__table__
    base_service.store.write(
        [
            delete(OPERATIONS).where(OPERATIONS.c.enrollment_uid.in_(enrollments)),
            delete(audit).where(audit.c.record_uid.in_(links)),
            delete(audit).where(audit.c.record_uid.in_(enrollments)),
            delete(LINKS).where(LINKS.c.environment_uid == environment),
            delete(ENROLLMENTS).where(ENROLLMENTS.c.environment_uid == environment),
        ]
    )
    if people:
        base_service.store.write(
            [
                delete(audit).where(audit.c.record_uid.in_(people)),
                delete(Party).where(Party.uid.in_(people)),
            ]
        )


def test_workspace_uses_email_owner_without_writing_existing_people(
    workspace, records, base_service
):
    workspace.enroll()
    observation = workspace.command(10)
    existing = records(
        "parties",
        {
            "kind": "person",
            "name": "An existing ERP name",
            "emails": [str(observation.primary_email).upper()],
            "phones": ["+43 12345"],
        },
    )
    existing = base_service.get("parties", existing["uid"])
    linked = workspace.apply(observation)
    assert linked.outcome == "linked" and linked.person_uid == UUID(existing["uid"])
    assert workspace.apply(observation) == linked
    rename = workspace.apply(workspace.command(11, name="A new Google name"))
    assert rename.outcome == "unchanged"
    assert base_service.get("parties", linked.person_uid) == existing

    other_email = f"other-{uuid4().hex}@example.org"
    other = records(
        "parties", {"kind": "person", "name": "Another Person", "emails": [other_email]}
    )
    base_service.archive("parties", other["uid"], other["version"])
    archived = base_service.get("parties", other["uid"])
    moved = workspace.apply(workspace.command(13, primary_email=other_email))
    assert moved.outcome == "linked" and moved.person_uid == UUID(other["uid"])
    assert workspace.apply(workspace.command(12)).outcome == "superseded"
    assert workspace.apply(observation) == linked
    assert base_service.get("parties", linked.person_uid) == existing
    assert base_service.get("parties", moved.person_uid) == archived

    following = workspace.apply(
        workspace.command(14, user_id="replacement", primary_email=other_email)
    )
    assert following.outcome == "linked" and following.person_uid == moved.person_uid
    inactive = workspace.apply(
        workspace.command(15, source_state="inactive", primary_email=None, name=None)
    )
    assert inactive.outcome == "inactive" and inactive.person_uid == moved.person_uid
    assert base_service.get("parties", moved.person_uid) == archived

    link_uid = source_link_uid(workspace.environment, observation.customer_id, observation.user_id)
    audit = workspace.store.read(
        select(AuditEvent.__table__).where(AuditEvent.record_uid == link_uid)
    )
    assert len(audit) == 3


def test_workspace_recovers_create_and_races_on_unique_email(workspace, base_service):
    workspace.enroll()
    first = workspace.command(100)
    second = workspace.command(101, user_id="concurrent")
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(workspace.apply, [first, second]))
    assert {result.outcome for result in results} == {"created", "linked"}
    [person] = {result.person_uid for result in results}
    assert base_service.get("parties", person)["version"] == 1
    assert [workspace.apply(first), workspace.apply(second)] == results
    with pytest.raises(BaseError, match="different request"):
        workspace.apply(first.model_copy(update={"name": "Different operation contents"}))


def test_workspace_enrollment_revision_roster_and_company(workspace, base_service, records):
    organization = records(
        "parties", {"kind": "organization", "name": "Workspace test organization"}
    )
    currency = base_service.collection("currencies", search="EUR")["items"][0]
    company = records(
        "operating-companies",
        {
            "name": "Workspace test operating company",
            "party_uid": organization["uid"],
            "currency_uid": currency["uid"],
        },
    )
    company = base_service.get("operating-companies", company["uid"])
    request = WorkspaceCompanyQuery(
        **{
            **{
                key: workspace.shared[key]
                for key in WorkspaceCompanyQuery.model_fields
                if key in workspace.shared
            },
            "search": company["name"],
        }
    )
    [item] = workspace.directory.companies(request).items
    assert item.uid == UUID(company["uid"]) and item.display_name == company["display_name"]
    accepted = {"operating_company_uid": company["uid"], "org_unit_path": "/Engineering"}
    configured = workspace.enroll(**accepted)
    assert configured.operating_company_display_name == company["display_name"]
    assert workspace.enroll(**accepted) == configured
    with pytest.raises(BaseError, match="different settings"):
        workspace.enroll(org_unit_path="/Other")
    with pytest.raises(BaseError, match="outside the approved roster"):
        workspace.apply(workspace.command(10, org_unit_path="/EngineeringOther"))
    created = workspace.apply(workspace.command(11, org_unit_path="/Engineering/Data"))
    assert created.outcome == "created"
    inactive = workspace.apply(
        workspace.command(12, source_state="inactive", primary_email=None, name=None)
    )
    assert inactive.person_uid == created.person_uid
    workspace.enroll(
        **accepted,
        expected_enrollment_revision=configured.enrollment_revision,
        enrollment_revision=uuid4(),
        enabled=False,
    )
    with pytest.raises(BaseError, match="no longer admits"):
        workspace.apply(workspace.command(13, org_unit_path="/Engineering"))


def test_workspace_delegated_openapi_and_source_validation():
    prefix = f"/api/erp/v1/integrations/{WORKSPACE_USERS_BINDING}"
    schema = create_app(install_identity=False).openapi()
    paths = schema["paths"]
    for action in ("companies", "enrollment", "users"):
        assert "post" in paths[f"{prefix}/workspace-directory-{action}/"]
    keys = {
        "actor_uid": uuid4(),
        "installation_uid": uuid4(),
        "binding_generation": 1,
        "enrollment_revision": uuid4(),
        "customer_id": "Customer1",
        "user_id": "User1",
        "operation_uid": uuid4(),
        "observation_revision": 1,
    }
    with pytest.raises(ValidationError, match="valid primary email"):
        WorkspaceUserCommand(**keys, source_state="active", name="A person")
    WorkspaceUserCommand(**keys, source_state="inactive")
    models = schema["components"]["schemas"]
    assert "pinned_operating_company_uid" in models["WorkspaceImportCommand"]["required"]
    assert "resolved_operating_company_uid" in models["WorkspaceEnrollmentResult"]["properties"]
    assert "employee_outcome" in models["WorkspaceImportResult"]["required"]


def test_inactive_person_is_recovered_without_overwriting_a_prior_link(workspace, base_service):
    workspace.enroll()
    initial = workspace.apply(
        workspace.command(1, source_state="inactive", primary_email=None, name=None)
    )
    assert initial.outcome == "inactive" and initial.person_uid is None
    unknown = workspace.apply(workspace.command(2, source_state="inactive", name=None))
    assert unknown.person_uid is None
    linked = workspace.apply(workspace.command(3, source_state="inactive"))
    assert linked.outcome == "inactive" and linked.person_uid
    workspace.created_people.add(linked.person_uid)
    person = base_service.get("parties", linked.person_uid)
    assert person["name"] == "Workspace test Person" and person["archived_at"] is None
    replacement = workspace.apply(
        workspace.command(4, user_id="replacement", source_state="inactive", name=None)
    )
    assert replacement.person_uid == linked.person_uid
    changed = workspace.apply(
        workspace.command(5, source_state="inactive", primary_email="elsewhere@example.org")
    )
    assert changed.person_uid == linked.person_uid
    assert base_service.get("parties", linked.person_uid) == person


@pytest.fixture
def roster(workspace, base_service, records, monkeypatch):
    """Run the actual People and policy transactions only on a designated test source."""
    expected = os.environ.get("ERP_USER_PREFERENCES_TEST_SOURCE_UID")
    if not expected:
        pytest.skip("Set ERP_USER_PREFERENCES_TEST_SOURCE_UID to an isolated local test source")
    monkeypatch.setenv(SOURCE_SETTING, expected)
    monkeypatch.setenv(MODULES_SETTING, "base,people")
    assert str(configured_source(local=True)) == base_service.store.data_source_uid == expected
    upgrade_application("src.erp.people.migrations:migration")
    upgrade_application("src.erp.user_preferences.migrations:migration")
    store = configured_store(local=True)
    actor = User.get_authenticated_user_details()
    scope = workspace.environment
    policy = Policy(store, scope, base_service.actor_uid, can_manage=True)
    version = policy.seed(["people"], {"base", "people"})["version"]
    company = records(
        "operating-companies",
        {
            "name": "Roster test company",
            "party_uid": records("parties", {"kind": "organization", "name": "Roster test entity"})[
                "uid"
            ],
            "currency_uid": base_service.collection("currencies", search="EUR")["items"][0]["uid"],
        },
    )
    original = base_service.collection("settings")["items"][0]
    defaults = SettingsInput.model_validate({k: original[k] for k in SettingsInput.model_fields})
    settings = original

    def set_default(uid):
        nonlocal settings
        settings = base_service.save(
            "settings",
            {**defaults.model_dump(), "operating_company_uid": uid},
            uid=settings["uid"],
            expected_version=settings["version"],
        )

    def sync(observation, pin):
        command = WorkspaceImportCommand(
            **observation.model_dump(), pinned_operating_company_uid=pin
        )
        result = sync_workspace_user(workspace.directory, command, actor, version, local=True)
        if result.outcome == "created":
            workspace.created_people.add(result.person_uid)
        return result

    try:
        yield SimpleNamespace(sync=sync, company=UUID(company["uid"]), set_default=set_default)
    finally:
        if settings is not original:
            set_default(defaults.operating_company_uid)
        employees = select(Employee.uid).where(
            Employee.operating_company_uid == UUID(company["uid"])
        )
        store.write(
            [
                delete(EmployeeAudit).where(EmployeeAudit.record_uid.in_(employees)),
                delete(Employee).where(Employee.operating_company_uid == UUID(company["uid"])),
                *(
                    delete(m.__table__).where(m.environment_uid == scope)
                    for m in reversed(POLICY_MODELS)
                ),
            ]
        )


def test_workspace_backfills_default_employment_and_preserves_inactive_history(workspace, roster):
    roster.set_default(None)
    assert workspace.enroll().resolved_operating_company_uid is None
    missing = roster.sync(workspace.command(1), None)
    assert missing.outcome == "created" and missing.employee_outcome == "blocked"
    assert "Shared defaults" in missing.employee_reason
    roster.set_default(roster.company)
    pin = workspace.enroll(expected_enrollment_revision=workspace.shared["enrollment_revision"])
    assert pin.operating_company_uid is None
    assert pin.resolved_operating_company_uid == roster.company
    assert pin.operating_company_display_name == "Roster test company"
    observation = workspace.command(2)
    with pytest.raises(BaseError, match="operating company changed"):
        roster.sync(observation, uuid4())
    registered = roster.sync(observation, roster.company)
    assert registered.person_uid == missing.person_uid
    assert registered.outcome == "unchanged" and registered.employee_outcome == "created"
    replay = roster.sync(observation, roster.company)
    assert replay.employee_outcome == "reused" and replay.employee_uid == registered.employee_uid
    inactive = roster.sync(workspace.command(3, source_state="inactive"), roster.company)
    assert inactive.employee_outcome == "skipped" and inactive.person_uid == registered.person_uid
    stale = roster.sync(observation, roster.company)
    assert stale.outcome == "superseded" and stale.employee_outcome == "skipped"
    [employee] = workspace.store.read(
        select(Employee.__table__).where(Employee.uid == registered.employee_uid)
    )
    assert employee["state"] == "active" and employee["version"] == 1
    assert employee["start_date"] is None and employee["end_date"] is None
    assert employee["operating_company_uid"] == str(roster.company)
    assert (
        len(
            workspace.store.read(
                select(EmployeeAudit.uid).where(EmployeeAudit.record_uid == registered.employee_uid)
            )
        )
        == 1
    )


def test_workspace_selected_company_and_independent_people_admission(
    workspace, roster, monkeypatch
):
    configured = workspace.enroll(operating_company_uid=roster.company)
    assert configured.resolved_operating_company_uid == roster.company
    observation = workspace.command(1)
    with monkeypatch.context() as disabled:
        disabled.setenv(MODULES_SETTING, "base")
        denied = roster.sync(observation, roster.company)
    assert denied.outcome == "created" and denied.employee_outcome == "blocked"
    assert "Enable the People module" in denied.employee_reason
    assert not workspace.store.read(
        select(Employee.uid).where(Employee.person_uid == denied.person_uid)
    )
    completed = roster.sync(observation, roster.company)
    assert completed.person_uid == denied.person_uid and completed.employee_outcome == "created"
    assert roster.sync(workspace.command(2), roster.company).employee_uid == completed.employee_uid


def test_workspace_employee_retries_an_uncertain_response_without_duplicate_audit(
    workspace, roster, monkeypatch
):
    from src.erp.people.service import Service

    workspace.enroll(operating_company_uid=roster.company)
    observation = workspace.command(1)
    register = Service.register_workspace_employee

    def lose_response(service, **kwargs):
        register(service, **kwargs)
        raise TimeoutError("Lost after commit")

    with monkeypatch.context() as transport:
        transport.setattr(Service, "register_workspace_employee", lose_response)
        pending = roster.sync(observation, roster.company)
    assert pending.person_uid and pending.employee_outcome == "retry_pending"
    assert "Lost after commit" not in pending.employee_reason
    recovered = roster.sync(observation, roster.company)
    assert recovered.person_uid == pending.person_uid and recovered.employee_outcome == "reused"
    audit = select(EmployeeAudit.uid).where(EmployeeAudit.record_uid == recovered.employee_uid)
    assert len(workspace.store.read(audit)) == 1


def test_workspace_forbids_an_employment_write_after_the_company_changes(
    workspace, roster, base_service
):
    roster.set_default(roster.company)
    workspace.enroll()
    observation = workspace.command(1)
    command = WorkspaceImportCommand(
        **observation.model_dump(), pinned_operating_company_uid=roster.company
    )
    confirmed = workspace.apply(command)
    guards = workspace.directory.employment_guards(command, confirmed.person_uid)
    roster.set_default(None)
    with pytest.raises(BaseError, match="Record version"):
        base_service.transact(guards)
    blocked = roster.sync(observation, roster.company)
    assert blocked.employee_outcome == "blocked" and blocked.person_uid == confirmed.person_uid
