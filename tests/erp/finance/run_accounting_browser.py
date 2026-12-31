"""Run the companion Chrome suite against disposable records on a verified private source."""

import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

import requests
from sqlalchemy import select
from tests.erp.finance.conftest import business, finance_services

from src.erp.finance.metatables import JournalEntry
from src.erp.finance.service import now
from src.erp.finance.store import require_local_runtime


def main():
    frontend = Path(sys.argv[1]).resolve()
    origin = os.environ["ACCOUNTING_TEST_API"]
    if origin != "http://127.0.0.1:39650":
        raise RuntimeError("The test API must be the dedicated local ERP test server")
    services = finance_services.__wrapped__()
    expected = os.environ["FINANCE_LOCAL_SOURCE_UID"]
    ready = requests.get(origin + "/api/finance/v1/ready/", timeout=30).json()
    assert ready["local"] and ready["data_source_uid"] == str(require_local_runtime()) == expected
    assert "finance.accounting@v1" in ready["contracts"] and ready["accounting_session"]
    fixture = business.__wrapped__(services)
    data = next(fixture)
    company = UUID(str(data["company"]["uid"]))
    store = services[0].store
    people_fixture = None
    private = {}
    try:
        if os.environ.get("ACCOUNTING_TEST_PRIVATE") == "1":
            from tests.erp.people.conftest import people_services, workforce

            people_ready = requests.get(origin + "/api/people/v1/ready/", timeout=30).json()
            assert people_ready["local"] and people_ready["data_source_uid"] == expected
            assert "people.compensation@v1" in people_ready["contracts"]
            assert {"finance.assets@v1", "finance.adjustments@v1"} <= set(ready["contracts"])
            people_fixture = workforce.__wrapped__(people_services.__wrapped__())
            people = next(people_fixture)
            employee = people["employee"]()
            private = {"employee": employee["uid"], "start": str(employee["start_date"])}
        bill = data["new"](kind="vendor", document_date=now().date(), due_date=now().date())
        with TemporaryDirectory() as folder:
            path = Path(folder) / "accounting.json"
            path.write_text(
                json.dumps(dict(company=str(company), bill=bill["uid"], source=expected, **private))
            )
            subprocess.run(
                ["node", "tests/erp/finance/browser/accounting.live.mjs"],
                cwd=frontend,
                env={**os.environ, "ACCOUNTING_TEST_FIXTURE": str(path)},
                check=True,
            )
            after = services[0].get("invoices", bill["uid"])
            assert after["state"] == "posted" and len(after["postings"]) == 3
            entries = store.read(
                select(JournalEntry.uid).where(JournalEntry.company_uid == company)
            )
            assert len(entries) == (4 if private else 3)
            if private:
                from src.erp.finance.accounting import Accounting
                from src.erp.finance.assets import register
                from src.erp.people.terms import RIGHTS, Terms
                from src.erp.user_preferences.scope import configured_scope

                scope = configured_scope(local=True)
                assert (
                    register(Accounting(services[0], scope, company))["assets"][0]["remaining"]
                    == "60"
                )
                history = Terms(
                    people["service"],
                    scope,
                    UUID(employee["operating_company_uid"]),
                    UUID(employee["uid"]),
                    RIGHTS,
                )
                assert len(history.history("agreement")["items"]) == 2
                assert (
                    history.history("compensation")["items"][0]["segments"][0]["amount"] == "3100"
                )
                print(
                    "Verified adjustment, asset basis, agreement correction and pay in the governed store"
                )
            print("Verified durable entries and the posted bill through the governed store")
    finally:
        assert str(require_local_runtime()) == expected
        # Exhaust the fixture so document, journal and Directory cleanup runs.
        assert next(fixture, None) is None
        if people_fixture:
            assert next(people_fixture, None) is None


if __name__ == "__main__":
    main()
