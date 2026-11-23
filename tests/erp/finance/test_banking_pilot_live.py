"""Real local ERP and BankingConnectors HTTP flow with a synthetic statement."""

import base64
import json
import os
import secrets
import subprocess
import sys
from contextlib import ExitStack
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from scripts.erp.crm.agent.verify_local_agent import isolated_catalog, port, stop, wait_for_http

ROOT = Path(__file__).resolve().parents[3]
BANK_PROJECT = os.environ.get("ERP_BANKING_CONNECTOR_PROJECT")
FRONTEND_PROJECT = os.environ.get("ERP_BANKING_FRONTEND_PROJECT")
BINDING = "banking.finance.bank-reconciliation"
ERP = "/api/erp/v1"
FIN = "/api/finance/v1"
BANK = "/api/connector/v1"
FIXTURE_IBAN = "AT611904300234573201"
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
other_issuer = base.save("parties", {"name": "Second pilot issuer fixture", "kind": "organization"})
Path(sys.argv[2]).write_text(json.dumps({
    "issuer": str(issuer["uid"]), "other_issuer": str(other_issuer["uid"]),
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


def browser_pilot(stack, directory, env, erp_origin, *, provider_fixture=False):
    frontend = Path(FRONTEND_PROJECT).resolve(strict=True)
    listen_port = port()
    origin = f"http://127.0.0.1:{listen_port}"
    browser_env = {**env, "ERP_LOCAL_API_ORIGIN": erp_origin, "ERP_BANKING_BROWSER_ORIGIN": origin}
    vite = launch(
        stack,
        directory,
        frontend,
        browser_env,
        "frontend",
        [
            "node",
            "--input-type=module",
            "-e",
            "import {createServer} from 'vite'; "
            "const server = await createServer({server: {host: '127.0.0.1', "
            "port: Number(process.argv[1]), strictPort: true, watch: null}}); "
            "await server.listen();",
            str(listen_port),
        ],
    )
    with httpx.Client(base_url=origin, timeout=10, trust_env=False) as client:
        wait_for_http(client, vite, FIN + "/ready/")
    checked_setup(
        directory,
        frontend,
        browser_env,
        "browser",
        [
            "node",
            "tests/erp/finance/browser/distyra-reconciliation.browser.mjs"
            if provider_fixture
            else "tests/erp/finance/browser/bank-reconciliation.browser.mjs",
        ],
    )


def body(response, status=200):
    assert response.status_code == status, (
        response.request.url.path,
        response.status_code,
        response.text,
    )
    return response.json()


def save_bindings(erp, release, *, version=0, install=True, placement=None):
    entry = {
        "release_uid": release,
        "workflows": ["finance.bank-reconciliation"] if install else [],
    }
    if placement:
        entry["workflow_settings"] = {
            "finance.bank-reconciliation": {"admin_only": False, "placement": placement}
        }
    return body(
        erp.put(
            ERP + "/connector-bindings/banking/",
            json={"expected_revision": version, **entry},
        ),
    )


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


def source_account(bank, erp, seed, adapter):
    source = body(
        bank.post(
            BANK + "/banking/source-accounts/",
            json={
                "binding": BINDING,
                "operating_company_uid": seed["company"],
                "adapter_key": adapter,
                "account_identifier": FIXTURE_IBAN,
                "label": "Pilot operating account",
                "currency_code": "EUR",
            },
        ),
        201,
    )
    assert FIXTURE_IBAN not in json.dumps(source)
    body(bank.post(BANK + f"/banking/source-accounts/{source['uid']}/deliver/", json={}))
    mapping = body(
        erp.post(
            FIN + "/bank-accounts/source-mappings/",
            json={
                "binding": BINDING,
                "source_account_uid": source["uid"],
            },
        ),
        201,
    )
    connection = body(
        bank.post(
            BANK + "/connections/",
            json={
                "binding": BINDING,
                "source_account_uid": source["uid"],
                "request_uid": str(uuid4()),
            },
        )
    )
    assert connection["state"] == "active"
    return mapping, connection


def upload(bank, connection, content, adapter):
    return bank.post(
        BANK + "/banking/statements/",
        files={
            "file": ("statement", content, "application/octet-stream"),
        },
        data={"connection_uid": connection["uid"], "adapter_key": adapter},
    )


def submit_bookings(bank, page):
    for item in page["items"]:
        if not item.get("claim_token"):
            continue
        reference = str(uuid4())
        command = {"reference": reference, "review": item["claim_token"], "commit": item.get("commit_claim_token")}
        receipts = body(bank.post(BANK + "/banking/bookings/deliver/", json=command))["receipts"]
        item["claim_token"] = reference
        if item.get("commit_claim_token"):
            item["commit_claim_token"] = receipts["commit"]
    return page


def preview(bank, connection, statement, **extra):
    return submit_bookings(bank, body(
        bank.post(
            BANK + "/sources/banking.transactions/preview/",
            json={
                "binding": BINDING,
                "connection_uid": connection["uid"],
                "statement_uid": statement["uid"],
                **extra,
            },
        )
    ))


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
def test_erp_banking_end_to_end(tmp_path):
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
                "ERP_CONNECTOR_LOCAL_CATALOG_SITES": json.dumps({site_uid: {
                    "connector_key": "banking", "revision_uid": site_revision_uid, "origin": bank_origin,
                }}),
                "BANKING_METATABLES_SOURCE_UID": source,
                "ERP_BANKING_ERP_RELEASE_UID": str(uuid4()),
                "ERP_BANKING_ERP_WORKLOAD_UID": str(uuid4()),
                "ERP_BANKING_ERP_LOCAL_ORIGIN": erp_origin,
                "ERP_BANKING_LOCAL_TOKEN": token,
                "BANKING_CLAIM_KEY": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),
                "BANKING_ACCOUNT_KEY": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),
                "ERP_CONNECTOR_LOCAL_TARGETS": json.dumps(
                    {release: {"origin": bank_origin, "token": token}}
                ),
            }
        )
        fixture = None
        if os.environ.get("ERP_BANKING_PROVIDER_FIXTURE") == "1":
            keyfile = tmp_path / "sandbox-key"
            keyfile.write_text("sk_test_" + secrets.token_urlsafe(32))
            keyfile.chmod(0o600)
            fixture_port = port()
            fixture_origin = f"http://127.0.0.1:{fixture_port}"
            env.update(
                BANKING_PROVIDER_DISTYRA_SANDBOX_KEY_FILE=str(keyfile),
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

        def start_bank():
            nonlocal bank_process
            if bank_process:
                stop(bank_process)
            bank_process = launch(
                stack,
                tmp_path,
                bank_root,
                env,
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
        body(erp.put(
            ERP + "/connector-catalog/banking/deployment/",
            json={"site_release_uid": site_uid, "site_revision_uid": site_revision_uid},
        ))
        assert save_bindings(erp, release) == {"revision": 1}
        assert body(erp.get(ERP + "/integrations/"))["integrations"][0]["active"] is False
        switch_banking(erp, True)
        assert body(erp.get(ERP + "/integrations/"))["integrations"][0]["can_access"] is True
        assert save_bindings(erp, release, version=1, placement="module_menu") == {"revision": 2}
        banking = body(erp.get(ERP + "/integrations/"))["integrations"][0]
        assert banking["active"] and banking["can_access"]
        assert banking["placement"] == "module_menu" and banking["binding_generation"] == 1
        assert body(bank.get(BANK + "/configuration/")) == {"can_configure": True}
        assert body(bank.get(BANK + "/operating-companies/"))["items"] == []
        for key, party_key, name in (
            ("company", "issuer", "Pilot company fixture"),
            ("other_company", "other_issuer", "Second pilot company fixture"),
        ):
            seed[key] = body(erp.post("/api/base/v1/operating-companies/", json={
                "name": name, "party_uid": seed[party_key], "currency_uid": seed["currency"],
            }), 201)["uid"]
        company_choices = body(bank.get(BANK + "/operating-companies/"))["items"]
        assert {item["uid"] for item in company_choices} >= {seed["company"], seed["other_company"]}
        assert body(erp.get(FIN + "/bank-accounts/")) == {"items": []}
        assert bank.post(
            BANK + "/banking/source-accounts/",
            json={
                "binding": BINDING,
                "operating_company_uid": str(uuid4()),
                "adapter_key": "erste_george_json_v1",
                "account_identifier": FIXTURE_IBAN,
                "currency_code": "EUR",
                "label": "Missing company fixture",
            },
        ).status_code == 404

        invoices = []
        for name, price in (("PILOT-A", "100"), ("PILOT-B", "50")):
            draft = body(
                erp.post(
                    FIN + "/invoices/",
                    json={
                        "name": name,
                        "request_uid": str(uuid4()),
                        "party_uid": seed["party"],
                        "operating_company_uid": seed["company"],
                        "currency_uid": seed["currency"],
                        "document_date": "2024-01-02",
                        "due_date": "2024-01-31",
                        "lines": [{"description": "Fixture services", "unit_price": price}],
                    },
                ),
                201,
            )
            invoices.append(
                body(
                    erp.post(
                        FIN + f"/invoices/{draft['uid']}/post/",
                        json={"expected_version": draft["version"]},
                    )
                )
            )

        profile = "erste_george_json_v1"
        mapping, connection = source_account(bank, erp, seed, profile)
        second = body(bank.post(BANK + "/banking/source-accounts/", json={
            "binding": BINDING, "operating_company_uid": seed["other_company"],
            "adapter_key": profile, "account_identifier": "AT481234500000000001",
            "currency_code": "EUR", "label": "Second company account fixture",
        }), 201)
        assert second["company_uid"] == seed["other_company"]
        body(bank.post(BANK + f"/banking/source-accounts/{second['uid']}/deliver/", json={}))
        wrong_mapping = erp.post(FIN + "/bank-accounts/source-mappings/", json={
            "binding": BINDING, "source_account_uid": second["uid"],
            "bank_account_uid": mapping["bank_account_uid"],
        })
        assert wrong_mapping.status_code == 403
        assert wrong_mapping.json()["error"]["code"] == "company_scope"
        raw = (bank_root / "tests/fixtures/erste-george-json-v1.synthetic.json").read_bytes()
        line = json.loads(raw)["transactions"][0]
        assert upload(bank, connection, b'{"transactions":[{}]}', profile).status_code == 422
        assert (
            upload(
                bank,
                connection,
                raw.replace(FIXTURE_IBAN.encode(), b"AT111111111111111111"),
                profile,
            ).status_code
            == 422
        )
        statement = body(upload(bank, connection, raw, profile), 201)
        assert body(upload(bank, connection, raw, profile), 201)["uid"] == statement["uid"]
        page = preview(bank, connection, statement, limit=1)
        item = page["items"][0]
        reversal = preview(bank, connection, statement, cursor=page["next_cursor"])["items"][0]
        review = resolve(erp, item, seed["party"])
        assert {entry["uid"] for entry in review["candidate_invoices"]} == {
            invoice["uid"] for invoice in invoices
        }
        assert upload(bank, connection, raw, profile).status_code == 201
        command = decision(
            item,
            review,
            "post_customer_receipt",
            party_uid=seed["party"],
            allocations=[
                {
                    "invoice_uid": invoice["uid"],
                    "expected_version": invoice["version"],
                    "amount": amount,
                }
                for invoice, amount in zip(invoices, ["100", "15"], strict=True)
            ],
        )
        over = {
            **command,
            "request_uid": str(uuid4()),
            "allocations": [
                *command["allocations"][:1],
                {**command["allocations"][1], "amount": "50"},
            ],
        }
        assert erp.post(FIN + "/intake/commit/", json=over).status_code == 422
        assert body(erp.get(FIN + f"/invoices/{invoices[0]['uid']}/"))["payment_status"] == "unpaid"
        result = body(erp.post(FIN + "/intake/commit/", json=command))
        assert result["outcome"] == "reconciled" and Decimal(result["unallocated_amount"]) == 5
        assert body(erp.post(FIN + "/intake/commit/", json=command)) == result
        assert body(erp.get(FIN + f"/intake/operations/{command['request_uid']}/")) == result

        def mcp(name, **arguments):
            response = body(
                erp.post(
                    "/mcp",
                    headers={
                        "Accept": "application/json, text/event-stream",
                        "MCP-Protocol-Version": "2025-11-25",
                    },
                    json={
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "tools/call",
                        "params": {"name": name, "arguments": arguments},
                    },
                )
            )["result"]
            assert not response["isError"], response["structuredContent"]
            return response["structuredContent"]["data"]

        accounts = mcp("finance_bank_accounts_list")
        assert accounts == body(erp.get(FIN + "/bank-accounts/"))
        movement = next(
            row
            for account in accounts["items"]
            for row in mcp("finance_bank_movements_list", bank_account_uid=account["uid"])["items"]
            if row["uid"] == result["movement_uid"]
        )
        saved_review = mcp(
            "finance_bank_reconciliation_review",
            movement_uid=movement["uid"],
            party_uid=seed["party"],
        )
        assert saved_review["review_uid"]
        assert (
            mcp("finance_bank_reconciliation_operation_get", request_uid=command["request_uid"])
            == result
        )

        receipt = body(erp.get(FIN + f"/payments/{result['payment_uid']}/"))
        assert Decimal(receipt["total"]) == 120 and Decimal(receipt["allocated"]) == 115
        assert {row["account_role"]: Decimal(row["amount"]) for row in receipt["postings"]} == {
            "bank": Decimal(120),
            "receivable": Decimal(-120),
        }
        assert body(erp.get(FIN + f"/invoices/{invoices[0]['uid']}/"))["payment_status"] == "paid"
        assert Decimal(body(erp.get(FIN + f"/invoices/{invoices[1]['uid']}/"))["remaining"]) == 35
        assert resolve(erp, item)["outcome"] == "already_recorded"

        review = resolve(erp, reversal)
        result_reversal = body(
            erp.post(
                FIN + "/intake/commit/",
                json=decision(
                    reversal,
                    review,
                    "record_evidence",
                    reverses_movement_uid=result["movement_uid"],
                ),
            )
        )
        assert (
            result_reversal["outcome"] == "reversal_review"
            and result_reversal["payment_uid"] is None
        )

        csv_mapping, csv_connection = source_account(bank, erp, seed, "reference_csv_v1")
        assert csv_mapping["bank_account_uid"] == mapping["bank_account_uid"]
        csv = f"accountIban,bookingDate,amount,currency,creditorReference\n{FIXTURE_IBAN},2024-02-02,120,EUR,PILOT-A\n".encode()
        csv_statement = body(upload(bank, csv_connection, csv, "reference_csv_v1"), 201)
        item_again = preview(bank, csv_connection, csv_statement)["items"][0]
        duplicate = resolve(erp, item_again)
        assert duplicate["outcome"] == "duplicate_candidate"
        linked = body(
            erp.post(
                FIN + "/intake/commit/",
                json=decision(
                    item_again,
                    duplicate,
                    "link_duplicate",
                    target_movement_uid=result["movement_uid"],
                ),
            )
        )
        assert linked["payment_uid"] == result["payment_uid"]

        if fixture:
            from tests.erp.finance.distyra_checks import verify_provider

            verify_provider(
                bank, erp, fixture, seed, invoices, result, mapping["bank_account_uid"], start_bank
            )
        if FRONTEND_PROJECT and fixture:
            browser_pilot(stack, tmp_path, env, erp_origin, provider_fixture=True)
        if FRONTEND_PROJECT and not fixture:
            browser_pilot(stack, tmp_path, env, erp_origin)
            assert (
                Decimal(body(erp.get(FIN + f"/invoices/{invoices[1]['uid']}/"))["remaining"]) == 28
            )

        unposted = body(
            upload(
                bank,
                connection,
                json.dumps(
                    {
                        "accountIban": FIXTURE_IBAN,
                        "transactions": [{**line, "bookingDate": "2024-02-04"}],
                    }
                ).encode(),
                profile,
            ),
            201,
        )
        stale_item = preview(bank, connection, unposted)["items"][0]
        old_review = resolve(erp, stale_item, seed["party"])
        switch_banking(erp, False)
        assert bank.get(BANK + "/configuration/").status_code == 403
        blocked_while_off = erp.post(
            FIN + "/intake/commit/", json=decision(stale_item, old_review, "record_evidence")
        )
        assert blocked_while_off.status_code in {403, 404, 409}
        assert save_bindings(erp, release, version=2, install=False) == {"revision": 3}
        closed = body(
            bank.post(
                BANK + f"/connections/{connection['uid']}/disconnect/",
                json={
                    "binding": BINDING,
                    "expected_generation": connection["generation"],
                    "request_uid": str(uuid4()),
                },
            )
        )
        assert closed["state"] == "closed"
        blocked = erp.post(
            FIN + "/intake/commit/", json=decision(stale_item, old_review, "record_evidence")
        )
        assert blocked.status_code in {403, 404, 409}
        assert len(
            body(
                erp.get(
                    FIN + "/bank-movements/",
                    params={
                        "bank_account_uid": mapping["bank_account_uid"],
                    },
                )
            )["items"]
        ) == (3 if fixture else 2)
