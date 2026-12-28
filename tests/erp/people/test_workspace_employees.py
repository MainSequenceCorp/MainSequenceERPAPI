"""People's side of the delegated Workspace command on the verified local runtime."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import select

from api.erp.people.local import create_app
from metatables.compiled_sql.v1 import GuardedStatement
from src.erp.people.errors import PeopleError
from src.erp.people.metatables import AuditEvent, Department, Employee
from src.erp.people.service import Service


def register(workforce, *, service=None, **changes):
    svc = service or workforce["service"]
    result = svc.register_workspace_employee(
        **{
            "person_uid": workforce["person"]["uid"],
            "operating_company_uid": workforce["company"]["uid"],
            "operation_uid": uuid4(),
            **changes,
        }
    )
    if result["employee_outcome"] == "created":
        workforce["records"].append(("employees", UUID(result["employee_uid"])))
    return result


def test_workspace_unknown_start_and_date_dependent_actions(workforce):
    svc = workforce["service"]
    operation = uuid4()
    result = register(workforce, operation_uid=operation)
    assert result["employee_outcome"] == "created"
    uid = result["employee_uid"]
    employee = svc.get("employees", uid)
    company = workforce["company"]
    assert employee["start_date"] is employee["end_date"] is None
    assert employee["state"] == "active" and employee["company_name"] == company["name"]
    page = svc.collection("employees", operating_company_uid=company["uid"])
    assert page["items"] == [employee]
    assert register(workforce, operation_uid=operation) == {
        "employee_uid": uid,
        "employee_outcome": "reused",
    }
    assert register(workforce, start_date=date.today())["employee_outcome"] == "reused"
    assert svc.get("employees", uid) == employee
    events = svc.store.read(select(AuditEvent.__table__).where(AuditEvent.record_uid == UUID(uid)))
    assert len(events) == 1
    assert events[0]["actor_uid"] == str(svc.actor_uid)
    assert events[0]["context"] == {"workspace_operation_uid": str(operation)}
    with pytest.raises(PeopleError) as missing:
        workforce["absence"](employee)
    assert missing.value.code == "employment_start_required"
    with pytest.raises(PeopleError) as missing:
        svc.staff(
            uid,
            {
                "expected_version": 1,
                "task_uid": uuid4(),
                "expected_task_version": 1,
                "expected_project_version": 1,
            },
        )
    assert missing.value.code == "employment_start_required"
    with pytest.raises(ValidationError):
        workforce["employee"](start_date=None)
    verified = svc.save_employee(
        {
            "person_uid": employee["person_uid"],
            "operating_company_uid": company["uid"],
            "start_date": date.today(),
        },
        uid=uid,
        expected_version=1,
    )
    assert workforce["absence"](verified)["state"] == "draft"


def test_workspace_preserves_employment_history_and_allows_another_company(workforce):
    svc = workforce["service"]
    employee = workforce["employee"](end_date=date.today() - timedelta(days=1))
    for archived in (False, True):
        if archived:
            employee = svc.archive("employees", employee["uid"], "archive", employee["version"])
        assert register(workforce) == {
            "employee_uid": employee["uid"],
            "employee_outcome": "reused",
        }
        assert svc.get("employees", employee["uid"]) == employee
    issuer = workforce["base_create"]("parties", kind="organization")
    company = workforce["base_create"](
        "operating-companies",
        party_uid=issuer["uid"],
        currency_uid=workforce["company"]["currency_uid"],
    )
    new = register(workforce, operating_company_uid=company["uid"], start_date=date.today())
    assert new["employee_outcome"] == "created" and new["employee_uid"] != employee["uid"]
    assert svc.get("employees", new["employee_uid"])["start_date"] == date.today().isoformat()


def test_workspace_guarded_registration_and_reuse(workforce):
    svc = workforce["service"]
    reader = Service(svc.store, svc.actor_uid, {"people.read"}, svc.dependencies)
    with pytest.raises(PeopleError) as denied:
        register(workforce, service=reader)
    assert denied.value.status == 403
    with pytest.raises(PeopleError) as invalid:
        register(workforce, person_uid=workforce["issuer"]["uid"])
    assert invalid.value.code == "person"
    department = workforce["department"]()

    def guards(uid):
        return [
            GuardedStatement(
                select(Department.uid).where(Department.uid == uid).with_for_update(),
                expect_rows=1,
                label="workspace_test_guard",
            )
        ]

    with pytest.raises(PeopleError) as stale:
        register(workforce, guards=guards(uuid4()))
    assert stale.value.code == "conflict"
    assert not svc.count(Employee, Employee.person_uid == UUID(workforce["person"]["uid"]))
    allowed = guards(UUID(department["uid"]))
    assert register(workforce, guards=allowed)["employee_outcome"] == "created"
    assert register(workforce, guards=allowed)["employee_outcome"] == "reused"
    with pytest.raises(PeopleError) as stale:
        register(workforce, guards=guards(uuid4()))
    assert stale.value.code == "conflict"


def test_workspace_concurrent_registration_reuses_unique_pair(workforce):
    svc = workforce["service"]
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: register(workforce), range(2)))
    assert sorted(result["employee_outcome"] for result in results) == ["created", "reused"]
    assert results[0]["employee_uid"] == results[1]["employee_uid"]
    assert svc.count(AuditEvent, AuditEvent.record_uid == UUID(results[0]["employee_uid"])) == 1


@pytest.mark.parametrize("resource", ["parties", "operating-companies"])
def test_workspace_requires_active_base_references(workforce, resource):
    row = workforce["person" if resource == "parties" else "company"]
    workforce["base"].archive(resource, row["uid"], row["version"])
    with pytest.raises(PeopleError) as inactive:
        register(workforce)
    assert inactive.value.code == "inactive_reference"


def test_workspace_employee_public_read_and_write_contract(workforce):
    uid = register(workforce)["employee_uid"]
    company = workforce["company"]["uid"]
    employees = "/api/people/v1/employees/"
    with TestClient(
        create_app(), base_url="http://127.0.0.1", client=("127.0.0.1", 54003)
    ) as client:
        assert client.get("/api/people/v1/ready/").json()["schema_revision"] == "0002"
        columns = client.get(employees + "discovery/").json()["list"]["columns"]
        assert "start_date" in {c.get("value_path") for c in columns}
        page = client.get(employees, params={"operating_company_uid": company}).json()
        assert len(page["items"]) == 1 and page["items"][0]["uid"] == uid
        assert page["items"][0]["start_date"] is None
        detail = client.get(f"{employees}{uid}/").json()
        assert detail["start_date"] is None
        payload = {
            "person_uid": detail["person_uid"],
            "operating_company_uid": company,
            "start_date": None,
        }
        assert (
            client.post(employees, json={**payload, "request_uid": str(uuid4())}).status_code == 422
        )
        assert (
            client.put(f"{employees}{uid}/", json={**payload, "expected_version": 1}).status_code
            == 422
        )
        rejected = client.post(
            "/api/people/v1/absences/",
            json={
                "request_uid": str(uuid4()),
                "employee_uid": uid,
                "expected_employee_version": 1,
                "name": "Time off",
                "start_date": date.today().isoformat(),
                "end_date": date.today().isoformat(),
            },
        )
        assert rejected.status_code == 409
        assert rejected.json()["error"]["code"] == "employment_start_required"
