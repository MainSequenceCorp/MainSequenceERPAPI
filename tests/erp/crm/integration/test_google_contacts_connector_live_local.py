"""Run the real Settings, Connector and CRM services with an isolated Google fixture."""

import base64
import json
import os
import secrets
import subprocess
import sys
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Thread
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from scripts.erp.crm.agent.verify_local_agent import isolated_catalog, port, stop, wait_for_http

from .google_calendar_http_fixture import (
    choose_connector_activation,
    submit_selected,
    verify_calendar_http,
)
from .google_contacts_protocol_fixture import (
    CALLBACK,
    CLIENT_ID,
    CLIENT_SECRET,
    CONTACTS_SCOPE,
    MAILBOX_EMAIL,
    consent_code,
)
from .google_gmail_http_fixture import verify_gmail_http

CONNECTOR_PROJECT = os.environ.get("CRM_LIVE_CONTACTS_CONNECTOR_PROJECT")
ROOT = Path(__file__).resolve().parents[4]
BINDING = "crm.google-contacts"
SETTINGS = "/api/erp/v1/integrations/"
CONNECTOR = "/api/connector/v1"
CONTACTS = "/api/crm/v1/contacts/"
RESOLVE = "/api/crm/v1/intake/resolve/"
COMMIT = "/api/crm/v1/intake/commit/"
PEER_HEADER = "X-ERP-Connector-Local-Token"


def launch(stack, directory, cwd, env, name, command):
    stream = stack.enter_context((directory / f"{name}.log").open("ab"))
    process = subprocess.Popen(command, cwd=cwd, env=env, stdout=stream, stderr=subprocess.STDOUT)
    stack.callback(stop, process)
    return process


def checked_setup(directory, cwd, env, name, command, *, stdin=None):
    log = directory / f"{name}.log"
    with log.open("wb") as output:
        result = subprocess.run(
            command,
            cwd=cwd,
            env=env,
            input=stdin,
            text=True,
            stdout=output,
            stderr=subprocess.STDOUT,
            timeout=120,
            check=False,
        )
    assert result.returncode == 0, f"See {log}"


def origin(listen_port: int) -> str:
    return f"http://127.0.0.1:{listen_port}"


def body(response, status=200):
    assert response.status_code == status, (
        response.request.url.path,
        response.status_code,
        response.text,
    )
    return response.json()


class RedemptionBarrier:
    """Hold the response to one legitimate commit until the grant is closed."""

    def __init__(self, upstream: str):
        self.forwarded = Event()
        self.resume = Event()
        self.claim_token = None
        self.read_operation = None

        barrier = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                return

            def do_GET(self):
                response = httpx.get(
                    upstream + self.path,
                    headers={PEER_HEADER: self.headers[PEER_HEADER]},
                    trust_env=False,
                    timeout=10,
                )
                self.send_response(response.status_code)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(response.content)))
                self.end_headers()
                self.wfile.write(response.content)

            def do_POST(self):
                raw = self.rfile.read(int(self.headers["Content-Length"]))
                payload = json.loads(raw)
                response = httpx.post(
                    upstream + self.path,
                    content=raw,
                    headers={
                        PEER_HEADER: self.headers[PEER_HEADER],
                        "content-type": "application/json",
                    },
                    trust_env=False,
                    timeout=10,
                )
                if (
                    response.status_code == 200
                    and (
                        (barrier.claim_token is not None and payload.get("purpose") == "commit"
                         and payload.get("claim_token") == barrier.claim_token)
                        or (barrier.read_operation is not None and payload.get("operation") == barrier.read_operation)
                    )
                ):
                    barrier.forwarded.set()
                    assert barrier.resume.wait(8), "The test did not release the CRM claim response"
                self.send_response(response.status_code)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(response.content)))
                self.end_headers()
                self.wfile.write(response.content)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.origin = origin(self.server.server_address[1])
        self.thread.start()

    def close(self):
        self.resume.set()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)


def authorize_google(connector):
    request = {"binding": BINDING}
    start = body(connector.post(f"{CONNECTOR}/oauth/start/", json=request))
    page = urlsplit(start["authorization_url"])
    assert page.hostname == "accounts.google.com" and page.scheme == "https"
    query = parse_qs(page.query)
    assert query["client_id"] == [CLIENT_ID]
    assert query["code_challenge_method"] == ["S256"]
    assert query["scope"] == [f"openid email {CONTACTS_SCOPE}"]
    assert query["redirect_uri"] == [str(connector.base_url).rstrip("/") + CALLBACK]
    code = consent_code(query["nonce"][0], query["code_challenge"][0])
    callback = connector.get(CALLBACK, params={"code": code, "state": query["state"][0]})
    assert callback.status_code == 200
    assert "Google consent received" in callback.text
    uid = start["attempt_uid"]
    status = body(
        connector.get(
            f"{CONNECTOR}/oauth/attempts/{uid}/",
            params=request,
        )
    )
    assert status == {"status": "ready"}
    completed = body(
        connector.post(f"{CONNECTOR}/oauth/complete/", json={**request, "attempt_uid": uid})
    )
    assert completed["display_email"] == MAILBOX_EMAIL
    assert completed["granted_sources"] == ["contacts"]
    assert completed["status"] == "connected"
    return completed


def review(connector):
    result = body(
        connector.post(
            f"{CONNECTOR}/sources/people.contacts/preview/",
            json={"binding": BINDING},
        )
    )
    submit_selected(connector, BINDING, result)
    return {item["candidate"]["external_id"]: item for item in result["items"]}


def intake(item):
    return {"binding": BINDING, "claim_token": item["commit_claim_token"], "action": "create"}


@pytest.mark.skipif(
    not CONNECTOR_PROJECT,
    reason="Set CRM_LIVE_CONTACTS_CONNECTOR_PROJECT to the prepared GoogleConnector checkout",
)
def test_google_contacts_live_local_services(tmp_path):
    project = Path(CONNECTOR_PROJECT).resolve(strict=True)
    connector_python = str(project / ".venv/bin/python")
    connector_port, crm_port = (port() for _ in range(2))
    connector_origin = origin(connector_port)
    crm_origin = origin(crm_port)
    settings_origin = crm_origin
    with ExitStack() as owned:
        env, catalog = isolated_catalog(
            {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}, tmp_path, owned
        )
        assert Path(catalog["database_path"]).is_relative_to(tmp_path)
        source_uid = catalog["data_source_uid"]
        assert catalog["local_mode"] is True and catalog["dialect"] == "sqlite"
        assert catalog["identity"] == "real-sdk-session"

        barrier = RedemptionBarrier(connector_origin)
        owned.callback(barrier.close)
        site_uid, site_revision_uid = (str(uuid4()) for _ in range(2))
        env.update(
            {
                "ERP_USER_PREFERENCES_DATA_SOURCE_UID": source_uid,
                "ERP_USER_PREFERENCES_LOCAL_SCOPE_UID": str(uuid4()),
                "ERP_USER_PREFERENCES_PROVISIONED_MODULES": "base,crm",
                "ERP_CONNECTOR_LOCAL_CATALOG_SITES": json.dumps({site_uid: {
                    "connector_key": "google-workspace", "revision_uid": site_revision_uid, "origin": connector_origin,
                }}),
                "ERP_GOOGLE_CONTACTS_LOCAL_ENABLED": "1",
                "ERP_GOOGLE_CONTACTS_LOCAL_TOKEN": secrets.token_urlsafe(32),
                "ERP_GOOGLE_CONTACTS_INSTALLATION_UID": str(uuid4()),
                "ERP_GOOGLE_CONTACTS_CONNECTOR_RELEASE_UID": str(uuid4()),
                "ERP_GOOGLE_CONTACTS_CRM_RELEASE_UID": str(uuid4()),
                "ERP_GOOGLE_CONTACTS_CONNECTOR_LOCAL_ORIGIN": barrier.origin,
                "ERP_GOOGLE_CONTACTS_CRM_LOCAL_ORIGIN": crm_origin,
                "ERP_GOOGLE_CONTACTS_SETTINGS_LOCAL_ORIGIN": settings_origin,
                "GOOGLE_CONNECTOR_ENCRYPTION_KEY": base64.urlsafe_b64encode(
                    secrets.token_bytes(32)
                ).decode(),
                "CONTACTS_VERIFICATION_CONNECTOR_PORT": str(connector_port),
            }
        )
        checked_setup(
            tmp_path,
            ROOT,
            env,
            "base-migration",
            [
                sys.executable,
                "-c",
                "from metatables import configure_local_client, upgrade_application;"
                "configure_local_client(); upgrade_application('src.erp.base.migrations:migration')",
            ],
        )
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
                source_uid,
                "--provisioned",
                "base,crm",
                "--active",
                "crm",
            ],
        )
        checked_setup(
            tmp_path,
            project,
            env,
            "connector-migration",
            [
                connector_python,
                "-m",
                "src.oauth_migrate",
            ],
        )
        checked_setup(
            tmp_path,
            project,
            env,
            "connector-oauth-provisioning",
            [connector_python, "-m", "src.oauth_provision"],
            stdin=json.dumps(
                {
                    "client_id": CLIENT_ID,
                    "client_secret": CLIENT_SECRET,
                    "redirect_uri": connector_origin + CALLBACK,
                }
            ),
        )

        signing_key = Ed25519PrivateKey.generate()
        private_key = signing_key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption(),
        ).decode()
        public_key = signing_key.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo,
        ).decode()
        crm_process = launch(
            owned,
            tmp_path,
            ROOT,
            {**env, "CRM_BASE_ADOPTION": "1", "ERP_GOOGLE_CONNECTOR_REQUEST_PRIVATE_KEY": private_key},
            "crm",
            [
                sys.executable,
                "-m",
                "uvicorn",
                "api.erp.local:create_app",
                "--factory",
                "--host",
                "127.0.0.1",
                "--port",
                str(crm_port),
                "--no-access-log",
            ],
        )
        provider_module = Path(__file__).with_name("google_contacts_protocol_fixture.py")
        provider_start = "import runpy, sys; runpy.run_path(sys.argv[1])['start_connector']()"
        provider_command = [connector_python, "-c", provider_start, str(provider_module)]
        connector_env = {**env, "ERP_GOOGLE_CONNECTOR_REQUEST_PUBLIC_KEY": public_key}
        connector_process = launch(owned, tmp_path, project, connector_env, "connector", provider_command)
        settings, crm, connector = [
            owned.enter_context(httpx.Client(base_url=url, timeout=12, trust_env=False))
            for url in (settings_origin, crm_origin, connector_origin)
        ]
        for client, process in (
            (crm, crm_process),
            (connector, connector_process),
        ):
            wait_for_http(client, process, "/healthz")

        assert body(settings.get(SETTINGS))["integrations"] == []
        registration = body(settings.put(
            "/api/erp/v1/connector-catalog/google-workspace/deployment/",
            json={"site_release_uid": site_uid, "site_revision_uid": site_revision_uid},
        ))
        assert registration["installation_uid"] == env["ERP_GOOGLE_CONTACTS_INSTALLATION_UID"]
        google_entry = {
            "release_uid": env["ERP_GOOGLE_CONTACTS_CONNECTOR_RELEASE_UID"],
            "workflows": [
                "crm.contacts-import",
                "crm.calendar-import",
                "crm.gmail-review-and-sync",
            ],
        }
        binding_path = "/api/erp/v1/connector-bindings/google-workspace/"
        assert body(
            settings.put(
                binding_path,
                json={"expected_revision": 0, **google_entry},
            ),
        ) == {"revision": 1}
        policy = body(settings.get(SETTINGS))
        assert policy["registry_revision"] == 1
        assert policy["can_manage"] is True
        integration = policy["integrations"][0]
        assert integration["key"] == BINDING and integration["provisioned"] is True
        assert integration["active"] is False and integration["can_access"] is False
        assert crm.post("/extensions/google/preview/", json={"source": "contacts"}).status_code == 404
        assert crm.get("/extensions/google/oauth/callback/").status_code == 404
        assert crm.post("/api/crm/v1/intake/contacts/fence/", json={}).status_code == 404
        assert (
            connector.post(f"{CONNECTOR}/oauth/start/", json={"binding": BINDING}).status_code
            == 403
        )
        enabled = choose_connector_activation(settings, BINDING, True)
        account = authorize_google(connector)

        google_entry["workflow_settings"] = {
            key: {"admin_only": False, "placement": "connector_menu"}
            for key in google_entry["workflows"]
        }
        assert body(settings.put(
            binding_path, json={"expected_revision": 1, **google_entry},
        )) == {"revision": 2}
        contacts = body(settings.get(SETTINGS))["integrations"][0]
        assert contacts["active"] and contacts["can_access"]
        assert contacts["placement"] == "connector_menu"
        assert contacts["binding_generation"] == 1

        preliminary = review(connector)["people:people/local-raced"]
        workflow_list = google_entry["workflows"]
        contacts_workflow = workflow_list.pop(0)
        contacts_settings = google_entry["workflow_settings"].pop(contacts_workflow)
        for expected_revision in (2, 3):
            assert body(
                settings.put(
                    binding_path,
                    json={"expected_revision": expected_revision, **google_entry},
                ),
            ) == {"revision": expected_revision + 1}
            if expected_revision == 2:
                assert crm.post(COMMIT, json=intake(preliminary)).status_code == 404
                workflow_list.insert(0, contacts_workflow)
                google_entry["workflow_settings"][contacts_workflow] = contacts_settings
        after_rebind = body(settings.get(SETTINGS))
        assert next(item for item in after_rebind["integrations"] if item["key"] == BINDING)["can_access"] is True
        assert crm.post(COMMIT, json=intake(preliminary)).status_code == 409
        assert body(connector.get(f"{CONNECTOR}/connections/", params={"binding": BINDING}))["items"][0]["uid"] == account["uid"]

        candidates = review(connector)
        saved = candidates["people:people/local-saved"]
        raced = candidates["people:people/local-raced"]
        resolution = body(
            crm.post(
                RESOLVE,
                json={
                    "binding": BINDING,
                    "claim_tokens": [saved["claim_token"], raced["claim_token"]],
                },
            )
        )
        assert [item["external_id"] for item in resolution["items"]] == [
            "people:people/local-saved",
            "people:people/local-raced",
        ]
        assert all(item["existing_target_uid"] is None for item in resolution["items"])
        result = body(crm.post(COMMIT, json=intake(saved)))
        assert result["status"] == "imported"
        uid = result["target_uid"]
        assert body(crm.get(f"{CONTACTS}{uid}/"))["first_name"] == "Saved"
        link = body(
            crm.post(
                RESOLVE,
                json={
                    "binding": BINDING,
                    "claim_tokens": [saved["claim_token"]],
                },
            )
        )
        assert link["items"][0]["existing_target_uid"] == uid
        assert crm.post(COMMIT, json=intake(saved)).status_code == 409
        assert (
            crm.post(
                COMMIT, json={**intake(raced), "claim_token": raced["claim_token"]}
            ).status_code
            == 409
        )

        disconnect_path = f"{CONNECTOR}/connections/{account['uid']}/disconnect/"
        closed = body(connector.post(disconnect_path, json={"binding": BINDING}))
        assert closed["status"] == "disconnected" and closed["revocation_status"] == "revoked"
        assert crm.post(COMMIT, json=intake(raced)).status_code == 409

        stop(connector_process)
        connector_process = launch(
            owned, tmp_path, project, connector_env, "connector-restart", provider_command
        )
        wait_for_http(connector, connector_process, "/healthz")
        durable = body(connector.get(f"{CONNECTOR}/connections/", params={"binding": BINDING}))
        assert durable["items"][0]["status"] == "disconnected"
        reconnected = authorize_google(connector)
        assert reconnected["uid"] == account["uid"]
        assert reconnected["generation"] > account["generation"]
        assert crm.post(COMMIT, json=intake(raced)).status_code == 409
        fresh = review(connector)
        resolution = body(
            crm.post(
                RESOLVE,
                json={
                    "binding": BINDING,
                    "claim_tokens": [
                        fresh["people:people/local-saved"]["claim_token"],
                        fresh["people:people/local-raced"]["claim_token"],
                    ],
                },
            )
        )
        assert [item["existing_target_uid"] for item in resolution["items"]] == [uid, None]
        assert resolution["items"][1]["matched_contacts"] == []

        disabled = choose_connector_activation(settings, BINDING, False)
        assert disabled["connector_release_uid"] == enabled["connector_release_uid"]
        assert (
            connector.post(
                f"{CONNECTOR}/sources/people.contacts/preview/",
                json={"binding": BINDING},
            ).status_code
            == 403
        )
        assert crm.post(COMMIT, json=intake(fresh["people:people/local-raced"])).status_code == 403
        assert body(crm.get(f"{CONTACTS}{uid}/"))["first_name"] == "Saved"
        closed = body(connector.post(disconnect_path, json={"binding": BINDING}))
        assert closed["status"] == "disconnected"
        verify_calendar_http(settings, crm, connector, barrier)
        verify_gmail_http(settings, crm, connector, barrier=barrier)
        print(f"Local Google Workspace verified on private SQLite DataSource {source_uid}")
