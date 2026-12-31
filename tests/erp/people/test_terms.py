from datetime import date, timedelta
from uuid import UUID, uuid4

import pytest

from src.erp.people.errors import PeopleError
from src.erp.people.metatables import PrivateRevision
from src.erp.people.terms import RIGHTS, Agreement, Compensation, Payroll, Terms
from src.erp.user_preferences.errors import UserPreferencesError
from src.erp.user_preferences.review_access import Grant, Grants, now


def test_private_revisions_and_processing(workforce, monkeypatch):
    emp = workforce["employee"](start_date=date(2025, 1, 1))
    svc = workforce["service"]
    scope, company, employee = uuid4(), UUID(emp["operating_company_uid"]), UUID(emp["uid"])
    terms = Terms(svc, scope, company, employee, RIGHTS)

    def schedule(kind, subject, value, version=0, **extra):
        def segment(start, end, val):
            data = (
                dict(hours=val, unit="week")
                if kind == "agreement"
                else dict(amount=val, currency="EUR", basis="month", recurrence="recurring")
            )
            return dict(start=start, end=end, evidence="private-proof", **data)

        cls = Agreement if kind == "agreement" else Compensation
        return cls(
            kind=kind,
            subject_uid=subject,
            request_uid=uuid4(),
            expected_version=version,
            reason="verified",
            name="private",
            segments=[
                segment("2025-01-01", "2025-01-31", "20"),
                segment("2025-02-01", "2025-02-28", value),
                segment("2025-03-01", None, "30"),
            ],
            **extra,
        )

    a, c = uuid4(), uuid4()
    initial = schedule("agreement", a, "40")
    assert len(terms.save(initial)["items"]) == len(terms.save(initial)["items"]) == 1
    terms.save(schedule("agreement", uuid4(), "10"))
    original = schedule("compensation", c, "3000", agreement_uid=a)
    first = terms.save(original)["cutoff"]
    terms.save(schedule("agreement", a, "35", 1))
    terms.save(schedule("compensation", c, "3100", 1, agreement_uid=a))
    for cutoff, hours, amount in [(first, "40", "3000"), (None, "35", "3100")]:
        for kind, field, value in [
            ("agreement", "hours", hours),
            ("compensation", "amount", amount),
        ]:
            row = [
                i
                for i in terms.history(kind, cutoff)["items"]
                if i["subject_uid"] in (str(a), str(c))
            ][-1]
            assert row["segments"][1][field] == value and row["segments"][2][field] == "30"
    once = schedule("compensation", uuid4(), "100", agreement_uid=a)
    once.segments = [once.segments[1]]
    once.segments[0].recurrence = "once"
    with pytest.raises(PeopleError):
        terms.save(once)
    once.segments[0].end = once.segments[0].start
    terms.save(once)
    with pytest.raises(PeopleError):
        terms.save(schedule("compensation", c, "9", 1, agreement_uid=a))
    with pytest.raises(PeopleError):
        terms.save(schedule("compensation", uuid4(), "9", agreement_uid=uuid4()))
    for co, rights in [(uuid4(), RIGHTS), (company, set()), (company, {"agreement.read"})]:
        with pytest.raises(PeopleError):
            Terms(svc, scope, co, employee, rights).history("compensation")
    assert "private" not in str(svc.get("employees", employee))
    grants = Grants(svc, scope, company, PrivateRevision, PeopleError, lambda *_: True, employee)
    pin = dict(workflow="people.payroll-read", generation=1)
    monkeypatch.setattr(grants, "pin", lambda *_: dict(pin))
    grant = Grant(
        request_uid=uuid4(),
        expected_version=0,
        binding="processor",
        expires=now() + timedelta(days=1),
        enabled=True,
        start="2025-02-01",
        through="2025-02-28",
    )
    grants.save(grant)
    query = Payroll(
        purpose="payroll",
        grant_uid=grant.request_uid,
        start=grant.start,
        through=grant.through,
        cutoff=first,
    )
    result = terms.payroll(query, grants, object())
    assert "3000" in str(result) and "3100" not in str(result) and "private" not in str(result)
    query.cutoff = None
    records = terms.payroll(query, grants, object())["items"]
    assert sum(x["segment"].get("recurrence") == "once" for x in records) == 1
    assert "3100" in str(records)
    # Two parallel daily schedules force a real page boundary without generating
    # a large employee population or a synthetic reduced page size.
    for _ in range(2):
        terms.save(
            Agreement(
                kind="agreement",
                name="Daily",
                request_uid=uuid4(),
                subject_uid=uuid4(),
                expected_version=0,
                reason="verified",
                segments=[
                    dict(
                        start=date(2025, 2, i),
                        end=date(2025, 2, i),
                        evidence="daily",
                        hours="1",
                        unit="day",
                    )
                    for i in range(1, 29)
                ],
            )
        )
    page = terms.payroll(query, grants, object())
    assert page["next"] == 50
    query = query.model_copy(
        update=dict(cursor=page["next"], snapshot=page["snapshot"], cutoff=page["cutoff"])
    )
    assert len(terms.payroll(query, grants, object())["items"]) == 10
    with pytest.raises(PeopleError):
        terms.payroll(query.model_copy(update={"snapshot": "stale"}), grants, object())
    pin["generation"] = 2
    with pytest.raises(UserPreferencesError):
        terms.payroll(query, grants, object())
    pin["generation"] = 1
    grants.save(
        grant.model_copy(update=dict(request_uid=uuid4(), enabled=False, expected_version=1))
    )
    with pytest.raises(UserPreferencesError):
        terms.payroll(query, grants, object())
    svc.archive("employees", employee, "archive", emp["version"])
    assert terms.history("agreement")["items"]
    with pytest.raises(PeopleError):
        terms.save(schedule("agreement", uuid4(), "20"))


def test_unknown_start_termination_rehire_and_concurrent_correction(workforce):
    from concurrent.futures import ThreadPoolExecutor

    from tests.erp.people.test_workspace_employees import register

    svc = workforce["service"]
    emp = register(workforce)
    employee = UUID(emp["employee_uid"])
    company = UUID(workforce["company"]["uid"])
    scope = uuid4()
    terms = Terms(svc, scope, company, employee, RIGHTS)

    def contract(start, end=None, subject=None, version=0):
        return Agreement(
            kind="agreement",
            name="Contract",
            request_uid=uuid4(),
            subject_uid=subject or uuid4(),
            expected_version=version,
            reason="verified",
            segments=[dict(start=start, end=end, evidence="document", hours="40", unit="week")],
        )

    first = contract("2025-01-01")
    terms.save(first)
    data = dict(
        person_uid=workforce["person"]["uid"],
        operating_company_uid=company,
        start_date="2025-01-01",
        end_date="2025-12-31",
    )
    with pytest.raises(PeopleError):
        svc.save_employee(data, uid=employee, expected_version=1)

    def end(_):
        try:
            terms.save(contract("2025-01-01", "2025-12-31", first.subject_uid, 1))
            return True
        except PeopleError as exc:
            assert exc.status == 409
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sum(pool.map(end, range(2))) == 1
    svc.save_employee(data, uid=employee, expected_version=1)
    with pytest.raises(PeopleError):
        terms.save(contract("2026-01-01"))
    svc.save_employee(dict(data, end_date=None), uid=employee, expected_version=2)
    rehired = contract("2026-01-01")
    terms.save(rehired)
    assert len(terms.history("agreement")["items"]) == 3
    with pytest.raises(PeopleError):
        Terms(svc, scope, uuid4(), employee, RIGHTS).save(contract("2026-02-01"))
    overlap = contract("2026-01-01")
    overlap.segments.append(overlap.segments[0])
    with pytest.raises(PeopleError):
        terms.save(overlap)


def test_separate_team_authority(monkeypatch):
    import json
    from types import SimpleNamespace

    from api.erp.people.term_routes import permissions

    team, company = uuid4(), uuid4()
    requester = SimpleNamespace(is_organization_admin=True, organization_teams=[team])
    monkeypatch.setenv(
        "PEOPLE_PRIVATE_TEAMS", json.dumps({str(company): {"agreement.read": [str(team)]}})
    )
    assert permissions(requester, company, False) == {"agreement.read"}
    assert not permissions(requester, uuid4(), False)
    requester.organization_teams = []
    assert not permissions(requester, company, False)
