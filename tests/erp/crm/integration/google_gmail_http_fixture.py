"""Gmail acceptance tests using real local HTTP, governed writes, and signed Google fixture."""

from uuid import uuid4

from .google_calendar_http_fixture import (
    authorize_workspace,
    body,
    choose_connector_activation,
    submit_selected,
)

GMAIL = "crm.google-gmail"
SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
EXTENSION = "/extensions/google"
EMAILS = "/api/crm/v1/email-messages/"
SMALL_QUERY = {
    "query": "from:gmail-correspondent@example.com",
    "time_min": "2026-11-01T00:00:00Z",
    "time_max": "2026-12-01T00:00:00Z",
}


def verify_gmail_http(settings, crm, connector, barrier=None):
    original_id = "gmail-fixture-original"
    other_id = "gmail-fixture-other"
    new_id = "gmail-fixture-new"
    select_path = f"{EXTENSION}/email-threads/{{}}/selection/"
    sync_path = f"{EXTENSION}/email-threads/{{}}/sync/"
    assert connector.post("/api/connector/v1/mailbox/search/", json=SMALL_QUERY).status_code == 403
    selected = choose_connector_activation(settings, GMAIL, True)
    account = authorize_workspace(connector, binding=GMAIL, requested={SCOPE}, granted={SCOPE})
    search = body(connector.post("/api/connector/v1/mailbox/search/", json=SMALL_QUERY))
    assert {item["message_id"] for item in search["items"]} == {original_id, other_id}

    correspondents = body(
        connector.post(
            "/api/connector/v1/sources/gmail.correspondents/preview/",
            json={
                "binding": GMAIL,
                "gmail_query": SMALL_QUERY["query"],
                "time_min": SMALL_QUERY["time_min"],
                "time_max": SMALL_QUERY["time_max"],
            },
        )
    )
    assert [item["candidate"]["email"] for item in correspondents["items"]] == [
        "gmail-correspondent@example.com"
    ]
    submit_selected(connector, GMAIL, correspondents)
    resolved = body(
        crm.post(
            "/api/crm/v1/intake/resolve/",
            json={
                "binding": GMAIL,
                "claim_tokens": [correspondents["items"][0]["claim_token"]],
            },
        )
    )
    assert resolved["items"][0]["existing_target_uid"] is None

    contact = body(
        crm.post("/api/crm/v1/contacts/", json={"first_name": "Gmail fixture Contact"}), 201
    )
    context = {"contact_uid": contact["uid"]}
    mailbox = "/api/connector/v1/mailbox/"
    selected_message = body(connector.get(mailbox + "messages/" + original_id + "/"))
    assert selected_message["message"]["body_text"] == "Reviewed & published"
    assert body(crm.get(EMAILS))["pageInfo"]["totalItems"] == 0
    approved = {"message_id": original_id, "reference": str(uuid4()), "fingerprint": selected_message["fingerprint"],
                "audience": "shared_crm_readers"}
    assert connector.post(mailbox + "selections/", json={**approved, "fingerprint": "0" * 64}).status_code == 409
    receipts = body(connector.post(mailbox + "selections/", json=approved))["receipts"]
    command = {**context, "binding": GMAIL, "reference": receipts["commit"], "audience": "shared_crm_readers"}
    imports = EMAILS + "intake/imports/"
    imported = body(crm.post(imports, json=command), 201)
    assert imported["provider_message_id"] == original_id
    assert not imported["thread"]["sync_enabled"]
    assert body(crm.post(imports, json=command), 201)["uid"] == imported["uid"]
    assert body(crm.get(EMAILS))["pageInfo"]["totalItems"] == 1
    disabled = choose_connector_activation(settings, GMAIL, False)
    assert disabled["connector_release_uid"] == selected["connector_release_uid"]
    assert connector.post(mailbox + "selections/", json=approved).status_code == 403
    assert crm.post(imports, json=command).status_code == 403
    closed = body(connector.post(f"/api/connector/v1/connections/{account['uid']}/disconnect/", json={"binding": GMAIL}))
    assert closed["status"] == "disconnected"
    assert body(crm.get(f"{EMAILS}{imported['uid']}/"))["body_text"] == "Reviewed & published"
