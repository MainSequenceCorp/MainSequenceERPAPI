"""Calendar acceptance steps over real local Settings, Connector, and CRM HTTP paths."""

from concurrent.futures import ThreadPoolExecutor
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from .google_contacts_protocol_fixture import (
    CALENDAR_EVENTS_SCOPE,
    CALENDAR_LIST_SCOPE,
    CALLBACK,
    CLIENT_ID,
    MAILBOX_EMAIL,
    MAILBOX_SUBJECT,
    consent_code,
)

CALENDAR = "crm.google-calendar"
SETTINGS = "/api/erp/v1/integrations/"
CATALOG = "/api/erp/v1/connector-catalog/"
CONNECTOR = "/api/connector/v1"
CALENDARS = f"{CONNECTOR}/sources/calendar.events/calendars/"
PREVIEW = f"{CONNECTOR}/sources/calendar.events/preview/"
RESOLVE = "/api/crm/v1/intake/calendar/resolve/"
COMMIT = "/api/crm/v1/intake/calendar/commit/"
INTERACTIONS = "/api/crm/v1/interactions/"


def body(response, status=200):
    assert response.status_code == status, (
        response.request.url.path,
        response.status_code,
        response.text,
    )
    return response.json()


def authorize_workspace(connector, *, binding, requested, granted, subject=MAILBOX_SUBJECT):
    request = {"binding": binding}
    start = body(connector.post(f"{CONNECTOR}/oauth/start/", json=request))
    page = urlsplit(start["authorization_url"])
    assert page.hostname == "accounts.google.com" and page.scheme == "https"
    query = parse_qs(page.query)
    assert query["client_id"] == [CLIENT_ID]
    assert query["code_challenge_method"] == ["S256"]
    assert {"openid", "email", *requested} <= set(query["scope"][0].split())
    assert query["redirect_uri"] == [str(connector.base_url).rstrip("/") + CALLBACK]
    code = consent_code(query["nonce"][0], query["code_challenge"][0], " ".join(granted), subject)
    callback = connector.get(CALLBACK, params={"code": code, "state": query["state"][0]})
    assert callback.status_code == 200
    assert "Google consent received" in callback.text
    uid = start["attempt_uid"]
    assert body(connector.get(f"{CONNECTOR}/oauth/attempts/{uid}/", params=request)) == {
        "status": "ready"
    }
    completed = body(
        connector.post(f"{CONNECTOR}/oauth/complete/", json={**request, "attempt_uid": uid})
    )
    assert completed["display_email"] == MAILBOX_EMAIL
    assert completed["status"] == "connected"
    return completed


def choose_connector_activation(settings, binding, enabled):
    catalog = body(settings.get(CATALOG))
    row = next(item for item in catalog["connectors"] if item["key"] == "google-workspace")
    assert row["enabled"] is not enabled
    receipt = body(
        settings.put(
            CATALOG + "google-workspace/activation/",
            json={
                "enabled": enabled,
                "expected_version": row["version"],
                "request_uid": str(uuid4()),
            },
        )
    )
    assert receipt["version"] == row["version"] + 1
    integrations = body(settings.get(SETTINGS))["integrations"]
    selected = next(item for item in integrations if item["key"] == binding)
    assert selected["can_access"] is enabled
    assert all(item["active"] is enabled for item in integrations)
    return selected


def submit_selected(connector, binding, page):
    for item in page["items"]:
        request = {"binding": binding, "reference": str(uuid4()), "review": item["claim_token"], "commit": item["commit_claim_token"]}
        receipts = body(connector.post("/api/connector/v1/selections/", json=request))["receipts"]
        item["claim_token"] = receipts["resolve"]
        item["commit_claim_token"] = receipts.get("commit")
    return page


def _calendar_page(connector, page_token=None):
    return submit_selected(connector, CALENDAR, body(
        connector.post(
            PREVIEW,
            json={
                "binding": CALENDAR,
                "calendar_id": "primary",
                "page_token": page_token,
                "time_min": "2032-05-01T00:00:00Z",
                "time_max": "2032-05-31T00:00:00Z",
            },
        )
    ))


def _resolve(crm, *items, status=200):
    return body(
        crm.post(
            RESOLVE,
            json={"binding": CALENDAR, "claim_tokens": [item["claim_token"] for item in items]},
        ),
        status,
    )


def _command(item, action, **fields):
    return {
        "binding": CALENDAR,
        "claim_token": item["commit_claim_token"],
        "action": action,
        **fields,
    }


def verify_calendar_http(settings, crm, connector, barrier):
    query = {"binding": CALENDAR}
    assert connector.post(f"{CONNECTOR}/oauth/start/", json=query).status_code == 403
    enabled = choose_connector_activation(settings, CALENDAR, True)
    assert enabled["provisioned"] is True
    requested = (CALENDAR_LIST_SCOPE, CALENDAR_EVENTS_SCOPE)
    partial = authorize_workspace(
        connector, binding=CALENDAR, requested=requested, granted=(CALENDAR_EVENTS_SCOPE,)
    )
    assert "calendar" in partial["granted_sources"]
    assert connector.get(CALENDARS, params=query).status_code in {403, 409}
    assert len(_calendar_page(connector)["items"]) == 3
    disconnect = f"{CONNECTOR}/connections/{partial['uid']}/disconnect/"
    assert body(connector.post(disconnect, json=query))["status"] == "disconnected"
    account = authorize_workspace(
        connector, binding=CALENDAR, requested=requested, granted=requested
    )
    assert account["uid"] == partial["uid"]
    assert account["generation"] > partial["generation"]

    calendars = body(connector.get(CALENDARS, params=query))
    assert calendars["items"] == [{"id": "primary", "summary": "My Calendar", "primary": True}]
    more_calendars = body(
        connector.get(
            CALENDARS,
            params={
                **query,
                "page_token": calendars["next_page_token"],
            },
        )
    )
    assert more_calendars["items"][0]["id"] == "team@example.com"

    page = _calendar_page(connector)
    assert page["next_page_token"] == "event-list-tail"
    assert {item["candidate"]["external_id"] for item in page["items"]} == {
        "calendar:primary:calendar-review",
        "calendar:primary:calendar-link",
        "calendar:primary:calendar-race",
    }
    saved, skipped, raced = page["items"]
    tail = _calendar_page(connector, page["next_page_token"])
    assert tail["items"][0]["candidate"]["status"] == "cancelled"
    assert tail["next_page_token"] is None
    assert not _resolve(crm, saved)["items"][0]["existing_target_uid"]
    _resolve(crm, {"claim_token": saved["commit_claim_token"]}, status=409)

    participants = [{"email": "organizer@example.com", "role": "organizer"}]
    created = body(
        crm.post(
            COMMIT,
            json=_command(
                saved,
                "create",
                participants=participants,
                subject="Reviewed local Calendar event",
            ),
        )
    )
    assert created["entity_type"] == "interaction"
    uid = created["target_uid"]
    loaded = body(crm.get(INTERACTIONS + uid + "/"))
    assert loaded["subject"] == "Reviewed local Calendar event"
    assert loaded["version"] == 1
    assert loaded["participants"][0]["email"] == "organizer@example.com"
    body(crm.post(COMMIT, json=_command(saved, "create", participants=participants)), 409)

    resolved = _resolve(crm, saved)["items"][0]
    assert resolved["existing_target_uid"] == uid
    assert resolved["existing_target_version"] == 1
    assert not resolved["existing_target_archived"]
    updated = body(
        crm.post(
            COMMIT,
            json=_command(
                saved,
                "update",
                participants=participants,
                subject="Updated local Calendar event",
                target_uid=uid,
                expected_version=1,
                status="cancelled",
            ),
        )
    )
    assert updated["target_uid"] == uid
    loaded = body(crm.get(INTERACTIONS + uid + "/"))
    assert (loaded["subject"], loaded["status"], loaded["version"]) == (
        "Updated local Calendar event",
        "cancelled",
        2,
    )
    body(
        crm.post(
            COMMIT,
            json=_command(
                saved,
                "update",
                participants=participants,
                target_uid=uid,
                expected_version=1,
            ),
        ),
        409,
    )

    assert body(crm.post(COMMIT, json=_command(skipped, "skip"))) == {"status": "skipped"}
    assert not _resolve(crm, skipped)["items"][0]["existing_target_uid"]
    assert (
        body(
            crm.post(
                COMMIT,
                json=_command(
                    skipped,
                    "link",
                    target_uid=uid,
                    expected_version=2,
                ),
            )
        )["target_uid"]
        == uid
    )
    assert _resolve(crm, skipped)["items"][0]["existing_target_uid"] == uid

    closed = body(connector.post(disconnect, json=query))
    assert closed["status"] == "disconnected"
    body(crm.post(COMMIT, json=_command(raced, "create", participants=participants)), 409)
    authorize_workspace(connector, binding=CALENDAR, requested=requested, granted=requested)
    fresh = _calendar_page(connector)["items"]
    reconciliation = _resolve(crm, *fresh)["items"]
    assert [item["existing_target_uid"] for item in reconciliation] == [uid, uid, None]
    disabled = choose_connector_activation(settings, CALENDAR, False)
    assert disabled["connector_release_uid"] == enabled["connector_release_uid"]
    assert (
        connector.post(
            PREVIEW,
            json={
                "binding": CALENDAR,
                "calendar_id": "primary",
                "time_min": "2032-05-01T00:00:00Z",
                "time_max": "2032-05-31T00:00:00Z",
            },
        ).status_code
        == 403
    )
    body(crm.post(COMMIT, json=_command(fresh[2], "create", participants=participants)), 403)
    assert body(crm.get(INTERACTIONS + uid + "/"))["subject"] == "Updated local Calendar event"
    assert body(connector.post(disconnect, json=query))["status"] == "disconnected"
