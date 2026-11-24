"""Calendar acceptance steps over real local Settings, Connector, and CRM HTTP paths."""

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


ROOT = CONNECTOR + "/record-import/"
CALENDAR_QUERY = {
    "binding": CALENDAR,
    "calendar_id": "primary",
    "time_min": "2032-05-01T00:00:00Z",
    "time_max": "2032-05-31T00:00:00Z",
}


def selection(connector, kind, candidate, query):
    return body(
        connector.post(
            ROOT + "selections/",
            json={"kind": kind, "claim": candidate["commit_claim_token"], "query": query},
        )
    )


def resolve(connector, item, action, **fields):
    return connector.post(
        ROOT + f"{item['kind']}/{item['uid']}/resolve/",
        json={"version": item["version"], "action": action, **fields},
    )


def _calendar_page(connector, page_token=None):
    return body(connector.post(PREVIEW, json={**CALENDAR_QUERY, "page_token": page_token}))


def verify_calendar_http(settings, crm, connector, calendar_edit):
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

    item, second, raced = page["items"]
    prepared = selection(connector, "event", item, CALENDAR_QUERY)
    saved = body(resolve(connector, prepared, "create", subject="Reviewed local Calendar event"))
    uid = saved["target_uid"]
    assert body(crm.get(INTERACTIONS + uid + "/"))["subject"] == "Reviewed local Calendar event"
    assert body(resolve(connector, prepared, "create"))["target_uid"] == uid
    assert selection(connector, "event", item, CALENDAR_QUERY)["target_uid"] == uid
    other = selection(connector, "event", second, CALENDAR_QUERY)
    options = body(
        connector.post(
            ROOT + f"event/{other['uid']}/options/",
            json={"resource": "interactions", "search": "Reviewed local Calendar event"},
        )
    )
    match = next(row for row in options["items"] if row["uid"] == uid)
    assert (
        body(resolve(connector, other, "link", target={"uid": uid, "version": match["version"]}))[
            "target_uid"
        ]
        == uid
    )
    assert body(crm.get(INTERACTIONS + uid + "/"))["version"] == 1
    calendar_edit.touch()
    current = _calendar_page(connector)["items"][0]
    conflict = selection(connector, "event", current, CALENDAR_QUERY)
    assert conflict["status"] == "needs_review" and conflict["issues"][0]["path"] == "conflict"
    assert resolve(connector, conflict, "create").status_code == 409
    assert body(resolve(connector, conflict, "dismiss"))["status"] == "dismissed"
    preserved = body(crm.get(INTERACTIONS + uid + "/"))
    assert preserved["subject"] == "Reviewed local Calendar event" and preserved["version"] == 1
    outstanding = selection(connector, "event", raced, CALENDAR_QUERY)
    assert body(connector.post(disconnect, json=query))["status"] == "disconnected"
    assert resolve(connector, outstanding, "create").status_code in (403, 409)
    choose_connector_activation(settings, CALENDAR, False)
