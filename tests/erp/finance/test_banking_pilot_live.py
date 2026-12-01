"""Run Banking and Finance against isolated SQLite and a loopback bank fixture."""

import base64
import json
import os
import secrets
import subprocess
import sys
from contextlib import ExitStack
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from scripts.erp.crm.agent.verify_local_agent import isolated_catalog, port, stop, wait_for_http

from src.erp.user_preferences.integrations import LOCAL_TOKEN_HEADER

ROOT = Path(__file__).resolve().parents[3]
BANK_PROJECT = os.environ.get("ERP_BANKING_CONNECTOR_PROJECT")
BINDING = "banking.finance.bank-reconciliation"
ERP = "/api/erp/v1"
FIN = "/api/finance/v1"
BANK = "/api/connector/v1"
SEED = """
import json, sys
from pathlib import Path
from mainsequence.client import User
from metatables import configure_local_client, get_runtime_status, upgrade_application
from src.erp.base.store import Store
from src.erp.base.service import Service
from src.erp.base.seed import seed
configure_local_client()
status = get_runtime_status()
assert status["local_mode"] is True and status["dialect"] == "sqlite"
assert status["bootstrap"]["status"] == "ready" and status["data_source"]["uid"] == sys.argv[1]
upgrade_application("src.erp.base.migrations:migration")
upgrade_application("src.erp.finance.migrations:migration")
actor = User.get_authenticated_user_details().uid
base = Service(Store(local_only=True), actor, {"base.read", "base.write", "base.configure"})
seed(base)
eur = base.collection("currencies", search="EUR")["items"][0]
issuer = base.save("parties", {"name": "Pilot issuer fixture", "kind": "organization"})
customer = base.save("parties", {"name": "Pilot customer fixture", "kind": "organization"})
Path(sys.argv[2]).write_text(json.dumps({
    "actor": str(actor), "issuer": str(issuer["uid"]),
    "party": str(customer["uid"]), "currency": str(eur["uid"]),
}))
"""


def launch(stack, directory, cwd, env, name, command):
    stream = stack.enter_context((directory / f"{name}.log").open("ab"))
    process = subprocess.Popen(command, cwd=cwd, env=env, stdout=stream, stderr=subprocess.STDOUT)
    stack.callback(stop, process)
    return process


def checked_setup(directory, cwd, env, name, command):
    log = directory / f"{name}.log"
    with log.open("wb") as output:
        result = subprocess.run(
            command, cwd=cwd, env=env, stdout=output, stderr=subprocess.STDOUT, timeout=180
        )
    assert result.returncode == 0, log.read_text()[-5000:]


def body(response, status=200):
    assert response.status_code == status, (
        response.request.url.path,
        response.status_code,
        response.text,
    )
    return response.json()


def switch_banking(erp, enabled):
    settings = body(erp.get(ERP + "/connector-catalog/"))
    banking = next(item for item in settings["connectors"] if item["key"] == "banking")
    return body(
        erp.put(
            ERP + "/connector-catalog/banking/activation/",
            json={
                "enabled": enabled,
                "expected_version": banking["version"],
                "request_uid": str(uuid4()),
            },
        )
    )


def submit_bookings(bank, page):
    for item in page["items"]:
        if not item.get("claim_token"):
            continue
        reference = str(uuid4())
        command = {
            "reference": reference,
            "review": item["claim_token"],
            "commit": item.get("commit_claim_token"),
        }
        receipts = body(bank.post(BANK + "/banking/bookings/deliver/", json=command))["receipts"]
        item["claim_token"] = reference
        if item.get("commit_claim_token"):
            item["commit_claim_token"] = receipts["commit"]
    return page


def resolve(erp, item, party=None):
    return body(
        erp.post(
            FIN + "/intake/resolve/",
            json={
                "binding": BINDING,
                "claim_tokens": [item["claim_token"]],
                "party_uid": party,
            },
        )
    )["items"][0]


def decision(item, review, action, **extra):
    return dict(
        binding=BINDING,
        commit_claim=item["commit_claim_token"],
        review_uid=review["review_uid"],
        expected_mapping_version=review["mapping_version"],
        request_uid=str(uuid4()),
        action=action,
        **extra,
    )


@pytest.mark.skipif(
    not BANK_PROJECT, reason="Set ERP_BANKING_CONNECTOR_PROJECT to the workbench checkout"
)
@pytest.mark.parametrize("with_browser", [
    False,
    pytest.param(True, marks=pytest.mark.skipif(
        os.environ.get("ERP_TEST_BANKING_BROWSER") != "1", reason="Set ERP_TEST_BANKING_BROWSER=1 for the Chromium Job test"
    )),
], ids=["finance", "scheduled-browser"])
def test_erp_banking_end_to_end(tmp_path, with_browser):
    bank_root = Path(BANK_PROJECT).resolve(strict=True)
    bank_python = str(bank_root / ".venv/bin/python")
    bank_port, erp_port = port(), port()
    bank_origin, erp_origin = f"http://127.0.0.1:{bank_port}", f"http://127.0.0.1:{erp_port}"
    with ExitStack() as stack:
        env, catalog = isolated_catalog(
            {**os.environ, "OTEL_SDK_DISABLED": "true"}, tmp_path, stack
        )
        assert catalog["identity"] == "real-sdk-session" and catalog["dialect"] == "sqlite"
        assert Path(catalog["database_path"]).is_relative_to(tmp_path)
        source = catalog["data_source_uid"]
        seed_path = tmp_path / "seed.json"
        checked_setup(
            tmp_path,
            ROOT,
            env,
            "finance-seed",
            [sys.executable, "-c", SEED, source, str(seed_path)],
        )
        seed = json.loads(seed_path.read_text())
        token = secrets.token_urlsafe(32)
        release, scope = str(uuid4()), str(uuid4())
        site_uid, site_revision_uid = (str(uuid4()) for _ in range(2))
        env.update(
            {
                "ERP_USER_PREFERENCES_DATA_SOURCE_UID": source,
                "ERP_USER_PREFERENCES_LOCAL_SCOPE_UID": scope,
                "ERP_USER_PREFERENCES_PROVISIONED_MODULES": "base,finance",
                "ERP_CONNECTOR_LOCAL_CATALOG_SITES": json.dumps(
                    {
                        site_uid: {
                            "connector_key": "banking",
                            "revision_uid": site_revision_uid,
                            "origin": bank_origin,
                        }
                    }
                ),
                "BANKING_METATABLES_SOURCE_UID": source,
                "ERP_BANKING_ERP_RELEASE_UID": str(uuid4()),
                "ERP_BANKING_ERP_WORKLOAD_UID": str(uuid4()),
                "ERP_BANKING_ERP_LOCAL_ORIGIN": erp_origin,
                "ERP_BANKING_LOCAL_TOKEN": token,
                "BANKING_CLAIM_KEY": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),
                "ERP_CONNECTOR_LOCAL_TARGETS": json.dumps(
                    {release: {"origin": bank_origin, "token": token}}
                ),
            }
        )
        keyfile = tmp_path / "sandbox-key"
        alphabet = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
        keyfile.write_text("sk_test_" + "".join(secrets.choice(alphabet) for _ in range(32)))
        keyfile.chmod(0o600)
        fixture_port = port()
        fixture_origin = f"http://127.0.0.1:{fixture_port}"
        env.update(
            BANKING_PROVIDER_DISTYRA_KEY_FILE=str(keyfile),
            BANKING_PROVIDER_DISTYRA_EXPECTED_MODE="sandbox",
            BANKING_PROVIDER_DISTYRA_FIXTURE_ORIGIN=fixture_origin,
            BANKING_PROVIDER_DISTYRA_AUTH_HOSTS="sandbox.distyra.com",
        )
        fixture_process = launch(
            stack,
            tmp_path,
            ROOT,
            env,
            "distyra-fixture",
            [
                sys.executable,
                "-m",
                "uvicorn",
                "tests.erp.finance.distyra_fixture:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(fixture_port),
                "--no-access-log",
            ],
        )
        fixture = stack.enter_context(
            httpx.Client(base_url=fixture_origin, timeout=25, trust_env=False)
        )
        wait_for_http(fixture, fixture_process, "/healthz")
        checked_setup(
            tmp_path,
            ROOT,
            env,
            "settings-migration",
            [
                sys.executable,
                "-m",
                "scripts.erp.user_preferences.setup_local",
                "--source-uid",
                source,
                "--provisioned",
                "base,finance",
                "--active",
                "finance",
            ],
        )
        checked_setup(
            tmp_path,
            bank_root,
            env,
            "banking-migration",
            [
                bank_python,
                "-c",
                "import os; from metatables import configure_local_client, upgrade_application; "
                "from src.banking_connectors.runtime import require_local; configure_local_client(); "
                "require_local(os.environ['BANKING_METATABLES_SOURCE_UID']); "
                "upgrade_application('src.banking_connectors.migrations:migration')",
            ],
        )
        erp_process = launch(
            stack,
            tmp_path,
            ROOT,
            env,
            "erp",
            [
                sys.executable,
                "-m",
                "uvicorn",
                "api.erp.local:create_app",
                "--factory",
                "--host",
                "127.0.0.1",
                "--port",
                str(erp_port),
                "--no-access-log",
            ],
        )
        erp = stack.enter_context(httpx.Client(base_url=erp_origin, timeout=30, trust_env=False))
        bank = stack.enter_context(httpx.Client(base_url=bank_origin, timeout=30, trust_env=False))
        bank_process = None
        bank_env = env
        if with_browser:
            clock_file = tmp_path / "banking-test-clock"
            clock_hook = tmp_path / "banking-test-python"
            clock_hook.mkdir()
            (clock_hook / "sitecustomize.py").write_text(
                "from pathlib import Path\n"
                "from datetime import UTC, datetime\n"
                "from src.banking_connectors import scheduled_reads, providers\n"
                f"path = Path({str(clock_file)!r})\n"
                "def clock():\n"
                "    return datetime.fromisoformat(path.read_text()) if path.exists() else datetime.now(UTC)\n"
                "scheduled_reads.now = providers.now = clock\n"
            )
            bank_env = {**env, "PYTHONPATH": os.pathsep.join((str(clock_hook), str(bank_root), env.get("PYTHONPATH", "")))}

        def start_bank():
            nonlocal bank_process
            if bank_process:
                stop(bank_process)
            bank_process = launch(
                stack,
                tmp_path,
                bank_root,
                bank_env,
                "banking",
                [
                    bank_python,
                    "-m",
                    "uvicorn",
                    "api.app.main:create_local_app",
                    "--factory",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(bank_port),
                    "--no-access-log",
                ],
            )
            wait_for_http(bank, bank_process, "/healthz")

        wait_for_http(erp, erp_process, "/healthz")
        start_bank()
        assert body(erp.get(FIN + "/ready/"))["data_source_uid"] == source
        assert body(erp.get(ERP + "/integrations/"))["integrations"] == []
        deployment_path = ERP + "/connector-catalog/banking/deployment/"
        deployment = {
            "site_release_uid": site_uid, "site_revision_uid": site_revision_uid,
            "api_release_uid": release, "required_module_keys": ["finance"],
        }
        reported = body(erp.put(deployment_path, json=deployment))
        assert body(erp.put(deployment_path, json=deployment)) == reported
        assert body(erp.get(ERP + "/connector-registry/")) == {"revision": 0, "bindings": []}
        assert body(erp.get(ERP + "/integrations/"))["integrations"][0]["active"] is False
        switch_banking(erp, True)
        assert body(
            erp.put(ERP + "/connector-bindings/banking/", json={
                "release_uid": release, "workflows": ["finance.bank-reconciliation"], "expected_revision": 0,
            }),
            409,
        )["error"]["code"] == "connector_managed_workflow"
        banking = body(erp.get(ERP + "/integrations/"))["integrations"][0]
        assert banking["active"] and banking["can_access"]
        assert banking["placement"] == "module_menu" and banking["binding_generation"] == 1
        assert body(bank.get(BANK + "/configuration/")) == {
            "can_read": True, "can_configure": True, "erp_status": "ready",
        }
        assert body(bank.get(BANK + "/operating-companies/"))["items"] == []
        seed["company"] = body(
            erp.post(
                "/api/base/v1/operating-companies/",
                json={
                    "name": "Pilot company fixture",
                    "party_uid": seed["issuer"],
                    "currency_uid": seed["currency"],
                },
            ),
            201,
        )["uid"]
        [company] = body(bank.get(BANK + "/operating-companies/"))["items"]
        assert company["uid"] == seed["company"]
        assert body(erp.get(FIN + "/bank-accounts/")) == {"items": []}
        for path in ("/banking/source-accounts/", "/banking/statements/"):
            retired = body(bank.post(BANK + path), 410)
            assert retired["error"]["code"] == "statement_upload_retired"

        draft = body(
            erp.post(
                FIN + "/invoices/",
                json={
                    "name": "PILOT-B",
                    "request_uid": str(uuid4()),
                    "party_uid": seed["party"],
                    "operating_company_uid": seed["company"],
                    "currency_uid": seed["currency"],
                    "document_date": "2024-01-02",
                    "due_date": "2024-01-31",
                    "lines": [{"description": "Fixture services", "unit_price": "50"}],
                },
            ),
            201,
        )
        invoice = body(
            erp.post(
                FIN + f"/invoices/{draft['uid']}/post/",
                json={"expected_version": draft["version"]},
            )
        )

        from tests.erp.finance.distyra_checks import verify_provider

        def verify_schedule(account_uid, upstream):
            if not with_browser:
                return
            checked_setup(tmp_path, bank_root, env, "scheduled-browser", [
                "node", "tests/scheduled.browser.mjs", bank_origin, str(clock_file), account_uid, fixture_origin, upstream,
            ])
            assert "Completed scheduled windows: 1" in (tmp_path / "banking.log").read_text()

        def load_charge_evidence(reference):
            script = """
import json, sys
from uuid import UUID
from metatables import configure_local_client, get_runtime_status
from src.erp.user_preferences.admission import require_integration
from src.erp.user_preferences.evidence import received
configure_local_client()
scope, actor, reference, source = sys.argv[1:]
state = get_runtime_status()
assert state["local_mode"] and state["dialect"] == "sqlite" and state["data_source"]["uid"] == source
key = "banking.finance.bank-reconciliation"
binding = require_integration(UUID(scope), key, local=True)["connector_binding"]
print(json.dumps(received(UUID(scope), binding, UUID(actor), "resolve", UUID(reference), local=True)))
"""
            data = subprocess.check_output(
                [sys.executable, "-c", script, scope, seed["actor"], reference, source],
                cwd=ROOT, env=env, text=True, timeout=30,
            )
            return json.loads(data)

        verify_provider(
            bank, erp, fixture, seed, invoice, start_bank, verify_schedule,
            load_charge_evidence, {LOCAL_TOKEN_HEADER: token},
        )
        switch_banking(erp, False)
        assert body(bank.get(BANK + "/configuration/")) == {
            "can_read": False, "can_configure": False, "erp_status": "inactive",
        }
        assert bank.get(BANK + "/operating-companies/").status_code == 403
        assert body(erp.get(ERP + "/connector-registry/")) == {"revision": 0, "bindings": []}
