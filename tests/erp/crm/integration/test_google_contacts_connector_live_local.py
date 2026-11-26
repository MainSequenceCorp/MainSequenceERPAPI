"""Run the real Settings, Connector and CRM services with an isolated Google fixture."""

import base64
import json
import os
import secrets
import subprocess
import sys
from contextlib import ExitStack
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from scripts.erp.crm.agent.verify_local_agent import isolated_catalog, port, stop, wait_for_http

from .google_calendar_http_fixture import (
    ROOT as ROOT_IMPORT,
)
from .google_calendar_http_fixture import (
    choose_connector_activation,
    resolve,
    selection,
    verify_calendar_http,
)
from .google_contacts_protocol_fixture import (
    CALENDAR_EVENTS_SCOPE,
    CALENDAR_LIST_SCOPE,
    CALLBACK,
    CLIENT_ID,
    CLIENT_SECRET,
    CONTACTS_SCOPE,
    MAILBOX_EMAIL,
    consent_code,
)
from .google_gmail_http_fixture import SCOPE as GMAIL_SCOPE, SMALL_QUERY, verify_gmail_http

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


def authorize_google(connector, *, contacts_only=False):
    request = {"binding": BINDING if contacts_only else "google-workspace.account"}
    start = body(connector.post(f"{CONNECTOR}/oauth/start/", json=request))
    page = urlsplit(start["authorization_url"])
    assert page.hostname == "accounts.google.com" and page.scheme == "https"
    query = parse_qs(page.query)
    assert query["client_id"] == [CLIENT_ID]
    assert query["code_challenge_method"] == ["S256"]
    scopes = {CONTACTS_SCOPE} if contacts_only else {CONTACTS_SCOPE, CALENDAR_EVENTS_SCOPE, CALENDAR_LIST_SCOPE, GMAIL_SCOPE}
    assert set(query["scope"][0].split()) == {"openid", "email", *scopes}
    assert query["redirect_uri"] == [str(connector.base_url).rstrip("/") + CALLBACK]
    code = consent_code(query["nonce"][0], query["code_challenge"][0], " ".join(sorted(scopes)))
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
    assert set(completed["granted_sources"]) == ({"contacts"} if contacts_only else {"contacts", "gmail", "calendar"})
    assert bool(completed["missing_permissions"]) == contacts_only
    assert completed["status"] == "connected"
    return completed


def review(connector):
    result = body(
        connector.post(
            f"{CONNECTOR}/sources/people.contacts/preview/",
            json={"binding": BINDING},
        )
    )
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

        site_uid, site_revision_uid = (str(uuid4()) for _ in range(2))
        env.update(
            {
                "ERP_USER_PREFERENCES_DATA_SOURCE_UID": source_uid,
                "ERP_USER_PREFERENCES_LOCAL_SCOPE_UID": str(uuid4()),
                "ERP_USER_PREFERENCES_PROVISIONED_MODULES": "base,crm",
                "ERP_CONNECTOR_LOCAL_CATALOG_SITES": json.dumps(
                    {
                        site_uid: {
                            "connector_key": "google-workspace",
                            "revision_uid": site_revision_uid,
                            "origin": connector_origin,
                        }
                    }
                ),
                "ERP_GOOGLE_CONTACTS_LOCAL_ENABLED": "1",
                "ERP_GOOGLE_CONTACTS_LOCAL_TOKEN": secrets.token_urlsafe(32),
                "ERP_GOOGLE_CONTACTS_INSTALLATION_UID": str(uuid4()),
                "ERP_GOOGLE_CONTACTS_CONNECTOR_RELEASE_UID": str(uuid4()),
                "ERP_GOOGLE_CONTACTS_CRM_RELEASE_UID": str(uuid4()),
                "ERP_GOOGLE_CONTACTS_CONNECTOR_LOCAL_ORIGIN": connector_origin,
                "ERP_GOOGLE_CONTACTS_CRM_LOCAL_ORIGIN": crm_origin,
                "ERP_GOOGLE_CONTACTS_SETTINGS_LOCAL_ORIGIN": settings_origin,
                "GOOGLE_CONNECTOR_ENCRYPTION_KEY": base64.urlsafe_b64encode(
                    secrets.token_bytes(32)
                ).decode(),
                "CONTACTS_VERIFICATION_CONNECTOR_PORT": str(connector_port),
                "CONTACTS_VERIFICATION_CALENDAR_EDIT": str(tmp_path / "calendar-edited"),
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
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ).decode()
        public_key = (
            signing_key.public_key()
            .public_bytes(
                serialization.Encoding.PEM,
                serialization.PublicFormat.SubjectPublicKeyInfo,
            )
            .decode()
        )
        crm_process = launch(
            owned,
            tmp_path,
            ROOT,
            {
                **env,
                "CRM_BASE_ADOPTION": "1",
                "ERP_GOOGLE_CONNECTOR_REQUEST_PRIVATE_KEY": private_key,
            },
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
        connector_process = launch(
            owned, tmp_path, project, connector_env, "connector", provider_command
        )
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
        registration = body(
            settings.put(
                "/api/erp/v1/connector-catalog/google-workspace/deployment/",
                json={"site_release_uid": site_uid, "site_revision_uid": site_revision_uid, "required_module_keys": []},
            )
        )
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
                json={"expected_revision": 0, **google_entry, "workflows": ["crm.contacts-import"]},
            ),
        ) == {"revision": 1}
        policy = body(settings.get(SETTINGS))
        assert policy["registry_revision"] == 1
        assert policy["can_manage"] is True
        integration = policy["integrations"][0]
        assert integration["key"] == BINDING and integration["provisioned"] is True
        assert integration["active"] is False and integration["can_access"] is False
        assert (
            crm.post("/extensions/google/preview/", json={"source": "contacts"}).status_code == 404
        )
        assert crm.get("/extensions/google/oauth/callback/").status_code == 404
        assert crm.post("/api/crm/v1/intake/contacts/fence/", json={}).status_code == 404
        assert (
            connector.post(f"{CONNECTOR}/oauth/start/", json={"binding": BINDING}).status_code
            == 403
        )
        choose_connector_activation(settings, BINDING, True)
        limited_install = authorize_google(connector)
        assert review(connector)
        assert connector.post(f"{CONNECTOR}/mailbox/search/", json=SMALL_QUERY).status_code == 403
        assert body(connector.post(f"{CONNECTOR}/connections/{limited_install['uid']}/disconnect/",
                                   json={"binding": "google-workspace.account"}))["status"] == "disconnected"

        google_entry["workflow_settings"] = {
            key: {"admin_only": False, "placement": "connector_menu"}
            for key in google_entry["workflows"]
        }
        assert body(
            settings.put(
                binding_path,
                json={"expected_revision": 1, **google_entry},
            )
        ) == {"revision": 2}
        contacts = body(settings.get(SETTINGS))["integrations"][0]
        assert contacts["active"] and contacts["can_access"]
        assert contacts["placement"] == "connector_menu"
        assert contacts["binding_generation"] == 1

        account = authorize_google(connector)
        query = {"binding": BINDING}
        assert body(connector.get(f"{CONNECTOR}/sources/calendar.events/calendars/",
                                  params={"binding": "crm.google-calendar"}))["items"]
        assert body(connector.post(f"{CONNECTOR}/mailbox/search/", json=SMALL_QUERY))["items"]

        def select_person(external_id):
            return selection(connector, "contact", review(connector)[external_id], query)

        saved_key, raced_key = "people:people/local-saved", "people:people/local-raced"
        selected = select_person(saved_key)
        raced = select_person(raced_key)
        assert selected["status"] == "ready"
        assert {item["uid"] for item in body(connector.get(ROOT_IMPORT + "contact/"))["items"]} == {
            selected["uid"],
            raced["uid"],
        }
        result = body(resolve(connector, selected, "create", first_name="Saved"))
        uid = result["target_uid"]
        assert body(crm.get(CONTACTS + uid + "/"))["first_name"] == "Saved"
        assert body(resolve(connector, selected, "create", first_name="Saved"))["target_uid"] == uid
        assert select_person(saved_key)["target_uid"] == uid
        ambiguous = select_person("people:people/local-match")
        assert ambiguous["status"] == "needs_review"
        assert [m["uid"] for m in ambiguous["matches"]] == [uid]
        pending = body(connector.get(ROOT_IMPORT + "contact/"))["items"]
        assert sum(row["uid"] == ambiguous["uid"] for row in pending) == 1
        assert body(settings.get("/api/erp/v1/intake/crm/"))["items"] == []
        assert body(resolve(connector, ambiguous, "dismiss"))["status"] == "dismissed"
        ambiguous = select_person("people:people/local-match")
        matched = body(resolve(connector, ambiguous, "link", target={"uid": uid, "version": 1}))
        assert matched["target_uid"] == uid and matched["status"] == "created_after_review"
        assert body(crm.get(CONTACTS + uid + "/"))["version"] == 1
        disconnect_path = f"{CONNECTOR}/connections/{account['uid']}/disconnect/"
        assert body(connector.post(disconnect_path, json=query))["status"] == "disconnected"
        assert resolve(connector, raced, "create").status_code in (403, 409)
        stop(connector_process)
        connector_process = launch(
            owned, tmp_path, project, connector_env, "connector-restart", provider_command
        )
        wait_for_http(connector, connector_process, "/healthz")
        previous = authorize_google(connector, contacts_only=True)
        assert previous["generation"] > account["generation"]
        upgraded = authorize_google(connector)
        assert (upgraded["uid"], upgraded["generation"]) == (previous["uid"], previous["generation"])
        assert resolve(connector, raced, "create").status_code in (403, 409)
        assert select_person(saved_key)["target_uid"] == uid
        fresh = select_person(raced_key)
        choose_connector_activation(settings, BINDING, False)
        assert resolve(connector, fresh, "create").status_code == 403
        assert body(connector.post(disconnect_path, json=query))["status"] == "disconnected"
        verify_calendar_http(settings, crm, connector, tmp_path / "calendar-edited")
        verify_gmail_http(settings, crm, connector)
        print(f"Local Google Workspace verified on private SQLite DataSource {source_uid}")
