"""Bounded Gmail wire responses for the isolated Google protocol stand-in."""

import base64
import time

import httpx

ROOT = "/gmail/v1/users/me"
THREAD = "gmail-fixture-thread"
ORIGINAL = "gmail-fixture-original"
OTHER = "gmail-fixture-other"
OLDER = "gmail-fixture-too-old-for-sync"
NEW = "gmail-fixture-new"
REST = "gmail-fixture-different-thread"
CREATED = int(time.time() * 1000)
READS = {}


def message(message_id, date, *, thread=THREAD, text="Fixture reviewed email", html=False):
    return {
        "id": message_id,
        "threadId": thread,
        "internalDate": str(date),
        "payload": {
            "mimeType": "text/html" if html else "text/plain",
            "headers": [
                {"name": name, "value": value}
                for name, value in (
                    ("From", "Fixture Author <gmail-correspondent@example.com>"),
                    ("To", "Fixture Mailbox <google-contacts-owner@example.com>"),
                    ("Subject", "Fixture Gmail conversation"),
                    ("Date", "Tue, 10 Nov 2026 09:00:00 +0100"),
                    ("Message-ID", f"<{message_id}@example.test>"),
                )
            ],
            "body": {"data": base64.urlsafe_b64encode(text.encode()).rstrip(b"=").decode("ascii")},
        },
    }


MESSAGES = {
    ORIGINAL: message(
        ORIGINAL,
        CREATED - 40000,
        text="<p>Reviewed &amp; published</p><script>ignore()</script>",
        html=True,
    ),
    OTHER: message(OTHER, CREATED - 30000),
    OLDER: message(OLDER, CREATED - 20000),
    NEW: message(NEW, CREATED + 7200000, text="Future reply selected by enrollment"),
    REST: message(REST, CREATED + 7200000, thread="unselected-thread"),
}


def gmail(request: httpx.Request, *, access_token: str) -> httpx.Response:
    assert request.method == "GET"
    assert request.headers["authorization"] == f"Bearer {access_token}"
    params = request.url.params
    path = request.url.path
    if path == ROOT + "/messages":
        assert "after:" in params["q"] and "before:" in params["q"]
        assert params["maxResults"] == "25"
        return httpx.Response(200, json={"messages": [{"id": ORIGINAL}, {"id": OTHER}]})
    if path == ROOT + "/threads/" + THREAD:
        assert params["format"] == "metadata"
        ids = [ORIGINAL, OTHER]
        if READS.get(ORIGINAL, 0) >= 2:
            ids += [OLDER, NEW]
        return httpx.Response(
            200,
            json={
                "id": THREAD,
                "messages": [
                    {
                        name: MESSAGES[identifier][name]
                        for name in ("id", "threadId", "internalDate")
                    }
                    for identifier in ids
                ],
            },
        )
    assert path.startswith(ROOT + "/messages/")
    identifier = path.removeprefix(ROOT + "/messages/")
    assert identifier != REST, "An unselected thread must never be read"
    data = MESSAGES[identifier]
    if params["format"] == "full":
        assert identifier != OLDER, "The refresh must never fetch a pre-cutoff body"
        READS[identifier] = READS.get(identifier, 0) + 1
    else:
        assert params["format"] == "metadata"
    return httpx.Response(200, json=data)
