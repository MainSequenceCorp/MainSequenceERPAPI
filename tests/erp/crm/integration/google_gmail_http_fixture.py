"""Gmail acceptance tests using real local HTTP, governed writes, and signed Google fixture."""

from .google_calendar_http_fixture import (
    ROOT,
    authorize_workspace,
    body,
    choose_connector_activation,
    resolve,
    selection,
)

GMAIL = "crm.google-gmail"
SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
EMAILS = "/api/crm/v1/email-messages/"
SMALL_QUERY = {
    "query": "from:gmail-correspondent@example.com",
    "time_min": "2026-11-01T00:00:00Z",
    "time_max": "2026-12-01T00:00:00Z",
}


def verify_gmail_http(settings, crm, connector):
    original_id = "gmail-fixture-original"
    other_id = "gmail-fixture-other"
    assert connector.post("/api/connector/v1/mailbox/search/", json=SMALL_QUERY).status_code == 403
    choose_connector_activation(settings, GMAIL, True)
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

    query = {
        "binding": GMAIL,
        "gmail_query": SMALL_QUERY["query"],
        "time_min": SMALL_QUERY["time_min"],
        "time_max": SMALL_QUERY["time_max"],
    }
    person = selection(connector, "correspondent", correspondents["items"][0], query)
    contact = body(resolve(connector, person, "create", first_name="Gmail fixture"))
    target = {"uid": contact["target_uid"], "version": 1}
    mailbox = "/api/connector/v1/mailbox/"
    preview = body(connector.get(mailbox + "messages/" + original_id + "/"))
    assert preview["message"]["body_text"] == "Reviewed & published"
    command = {"kind": "message", "message_id": original_id, "fingerprint": preview["fingerprint"]}
    assert (
        connector.post(ROOT + "selections/", json={**command, "fingerprint": "0" * 64}).status_code
        == 409
    )
    review = body(connector.post(ROOT + "selections/", json=command))
    assert review["status"] == "needs_review"
    assert body(crm.get(EMAILS))["pageInfo"]["totalItems"] == 0
    assert body(settings.get("/api/erp/v1/intake/crm/"))["items"] == []
    assert resolve(connector, review, "create", target=target).status_code == 422
    published = body(
        resolve(connector, review, "create", target=target, audience="shared_crm_readers")
    )
    assert published["status"] == "created_after_review"
    uid = published["target_uid"]
    assert (
        body(resolve(connector, review, "create", target=target, audience="shared_crm_readers"))[
            "target_uid"
        ]
        == uid
    )
    assert body(crm.get(EMAILS))["pageInfo"]["totalItems"] == 1
    assert body(connector.post(ROOT + "selections/", json=command))["target_uid"] == uid
    saved = body(crm.get(EMAILS + uid + "/"))
    assert saved["body_text"] == "Reviewed & published" and not saved["thread"]["sync_enabled"]
    choose_connector_activation(settings, GMAIL, False)
    assert connector.post(ROOT + "selections/", json=command).status_code == 403
    assert (
        body(
            connector.post(
                f"/api/connector/v1/connections/{account['uid']}/disconnect/",
                json={"binding": GMAIL},
            )
        )["status"]
        == "disconnected"
    )
