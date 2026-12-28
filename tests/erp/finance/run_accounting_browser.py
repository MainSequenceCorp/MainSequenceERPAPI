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
    try:
        bill = data["new"](kind="vendor")
        with TemporaryDirectory() as folder:
            path = Path(folder) / "accounting.json"
            path.write_text(
                json.dumps(dict(company=str(company), bill=bill["uid"], source=expected))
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
            assert len(entries) == 3
            print("Verified three durable entries and the posted bill through the governed store")
    finally:
        assert str(require_local_runtime()) == expected
        # Exhaust the fixture so document, journal and Directory cleanup runs.
        assert next(fixture, None) is None


if __name__ == "__main__":
    main()
