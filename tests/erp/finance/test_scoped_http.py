"""Exercise actual local admission, catalog, delegated reads and OFF/ON via HTTP."""

import json
from datetime import date, timedelta
from secrets import token_urlsafe
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import delete
from tests.erp.people.conftest import people_services, workforce  # noqa: F401

from api.erp.finance.local import create_app as finance
from api.erp.people.local import create_app as people
from api.erp.user_preferences.local import create_app as preferences
from src.erp.modules import MODULES
from src.erp.user_preferences.integrations import LOCAL_TOKEN_HEADER
from src.erp.user_preferences.metatables import MODELS
from src.erp.user_preferences.review_access import now
from src.erp.user_preferences.scope import LOCAL_SCOPE_SETTING, MODULES_SETTING, SOURCE_SETTING
from src.erp.user_preferences.service import Service
from src.erp.user_preferences.store import configured_store


def test_local_registered_workflows(business, workforce, monkeypatch):  # noqa: F811
    emp = workforce["employee"](start_date=date(2025, 1, 1))
    scope = uuid4()
    token = token_urlsafe(32)
    site, revision, release, api_revision = [str(uuid4()) for _ in range(4)]
    key = "ledger-test"
    for setting, value in [
        (LOCAL_SCOPE_SETTING, str(scope)),
        (SOURCE_SETTING, business["service"].store.data_source_uid),
        (MODULES_SETTING, "base,finance,people"),
        (
            "ERP_CONNECTOR_LOCAL_CATALOG_SITES",
            json.dumps(
                {
                    site: dict(
                        origin="http://127.0.0.1:49411", revision_uid=revision, connector_key=key
                    )
                }
            ),
        ),
        (
            "ERP_CONNECTOR_LOCAL_TARGETS",
            json.dumps(
                {
                    release: dict(
                        origin="http://127.0.0.1:49412", revision_uid=api_revision, token=token
                    )
                }
            ),
        ),
    ]:
        monkeypatch.setenv(setting, value)
    store = configured_store(local=True)
    Service(store, scope, business["service"].actor_uid, can_manage=True).seed(
        ["finance", "people"], MODULES.keys()
    )

    def client(app):
        return TestClient(app(), base_url="http://localhost", client=("127.0.0.1", 49092))

    try:
        with client(preferences) as cfg, client(finance) as f, client(people) as p:
            root = "/api/erp/v1/connector-catalog/" + key + "/"

            def ok(response):
                assert response.status_code == 200, response.text[:280]
                return response.json()

            ok(
                cfg.put(
                    root + "deployment/",
                    json=dict(
                        site_release_uid=site,
                        site_revision_uid=revision,
                        api_release_uid=release,
                        api_revision_uid=api_revision,
                        required_module_keys=[],
                    ),
                )
            )
            ok(
                cfg.put(
                    "/api/erp/v1/connector-bindings/" + key + "/",
                    json=dict(
                        release_uid=release,
                        expected_revision=0,
                        workflows=[
                            "finance.accounting-review",
                            "finance.adjustment-submit",
                            "finance.asset-review",
                            "people.payroll-read",
                        ],
                    ),
                )
            )

            def switch(enabled, version):
                ok(
                    cfg.put(
                        root + "activation/",
                        json=dict(
                            request_uid=str(uuid4()), expected_version=version, enabled=enabled
                        ),
                    )
                )

            switch(True, 1)
            company = business["company"]["uid"]
            path = f"/api/finance/v1/accounting/{company}/"
            employee_path = "/api/people/v1/employees/" + emp["uid"] + "/terms/"
            query = {"company": emp["operating_company_uid"]}
            headers = {LOCAL_TOKEN_HEADER: token}
            assert f.get(path + "configuration/", headers=headers).status_code == 403
            assert f.get("/api/finance/v1/invoices/", headers=headers).status_code == 403
            assert p.get("/api/people/v1/employees/", headers=headers).status_code == 403
            assert len(ok(f.get(path + "grants/"))["bindings"]) == 3

            def command(workflow):
                return dict(
                    request_uid=str(uuid4()),
                    expected_version=0,
                    binding=key + "." + workflow,
                    enabled=True,
                    expires=(now() + timedelta(days=1)).isoformat(),
                )

            grant = command("finance.accounting-review")
            ok(f.post(path + "grants/", json=grant))
            current_path = path + "grants/current/"
            assert (
                ok(f.get(current_path, params={"binding": grant["binding"]}, headers=headers))[
                    "grant_uid"
                ]
                == grant["request_uid"]
            )
            assert f.get(current_path, params={"binding": grant["binding"]}).status_code == 403
            read = dict(kind="chart", grant_uid=grant["request_uid"])
            first = ok(f.post(path + "review/", json=read, headers=headers))
            assert first["company"] == company and "funding" not in first
            assert f.post(path + "review/", json=read).status_code == 403
            assert (
                f.post(
                    path.replace(company, str(uuid4())) + "review/", json=read, headers=headers
                ).status_code
                == 403
            )
            assert (
                f.post(
                    path + "preview/",
                    json={"kind": "adjustment", "uid": str(uuid4()), "version": 1},
                    headers=headers,
                ).status_code
                == 403
            )
            original = business["new"](
                kind="vendor", document_date=now().date(), due_date=now().date()
            )
            business["service"].transition("invoices", original["uid"], "post", original["version"])
            origin = ok(f.get(path + "posted-lines/"))[0]["origin"]
            producer = command("finance.adjustment-submit")
            ok(f.post(path + "grants/", json=producer))
            proposed = dict(
                kind="propose",
                request_uid=str(uuid4()),
                expected_version=0,
                origin=origin,
                grant_uid=producer["request_uid"],
                obligation="example",
                date=now().date().isoformat(),
                reason="Separate",
                translations={"de": "Getrennt"},
                rule="v1",
                evidence="private",
                currency="EUR",
                lines=[
                    dict(account=first["defaults"][role], amount=amount, description="test")
                    for role, amount in [("expense", "20"), ("tax_payable", "-20")]
                ],
            )
            result = ok(f.post(path + "adjustments/", json=proposed, headers=headers))
            intent = dict(kind="adjustment", uid=result["uid"], version=result["version"])
            proof = ok(f.post(path + "preview/", json=intent))
            assert (
                proof["adjustment"] == result["uid"]
                and proof["lines"][0]["sourceLineUid"] == origin["line_uid"]
            )
            submit = dict(operation=str(uuid4()), command=dict(kind="post", token=proof["token"]))
            assert f.post(path + "commands/", json=submit, headers=headers).status_code == 403
            receipt = ok(f.post(path + "commands/", json=submit))
            assert ok(f.get(path + "receipts/" + submit["operation"] + "/")) == receipt
            assert ok(f.get(path + "adjustments/"))[0]["entry"] == receipt["entry"]["uid"]
            terms = dict(
                request_uid=str(uuid4()),
                subject_uid=str(uuid4()),
                kind="agreement",
                name="Contract",
                reason="signed",
                expected_version=0,
                segments=[dict(start="2025-01-01", hours="40", unit="week", evidence="private")],
            )
            result = p.post(employee_path, params=query, json=terms)
            ok(result)
            assert result.headers["cache-control"] == "private, no-store"
            private = command("people.payroll-read")
            private.update(start="2025-01-01", through="2025-04-30")
            ok(p.post(employee_path + "grants/", params=query, json=private))
            assert (
                ok(
                    p.get(
                        employee_path + "grants/current/",
                        params={**query, "binding": private["binding"]},
                        headers=headers,
                    )
                )["grant_uid"]
                == private["request_uid"]
            )
            facts = dict(
                grant_uid=private["request_uid"],
                purpose="payroll",
                start="2025-02-01",
                through="2025-02-28",
            )
            result = ok(
                p.post(employee_path + "payroll/", params=query, headers=headers, json=facts)
            )
            assert result["items"][0]["segment"]["start"] == "2025-02-01" and "private" not in str(
                result
            )
            assert (
                p.post(
                    employee_path + "payroll/",
                    params=query,
                    headers=headers,
                    json={**facts, "start": "2024-12-01"},
                ).status_code
                == 403
            )
            switch(False, 2)
            assert f.post(path + "review/", json=read, headers=headers).status_code == 403
            switch(True, 3)
            assert f.post(path + "review/", json=read, headers=headers).status_code == 403
            assert (
                p.post(
                    employee_path + "payroll/", params=query, headers=headers, json=facts
                ).status_code
                == 403
            )
            assert ok(p.get(employee_path, params={**query, "kind": "agreement"}))["items"]
            assert ok(f.get(path + "configuration/"))["company"] == company
    finally:
        store.write(
            [
                delete(model.__table__).where(model.environment_uid == scope)
                for model in reversed(MODELS)
            ]
        )
