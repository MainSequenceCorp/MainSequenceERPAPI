"""Google protocol substitute for the isolated live Workspace verification."""

import base64
import hashlib
import json
import os
import runpy
import time
from pathlib import Path
from urllib.parse import parse_qs

import httpx
import jwt
import uvicorn
from cryptography.hazmat.primitives.asymmetric import rsa

AUTHORITY = "https://accounts.google.com"
CONTACTS_SCOPE = "https://www.googleapis.com/auth/contacts.readonly"
CALENDAR_LIST_SCOPE = "https://www.googleapis.com/auth/calendar.calendarlist.readonly"
CALENDAR_EVENTS_SCOPE = "https://www.googleapis.com/auth/calendar.events.readonly"

CLIENT_ID = "local-contacts-verification.apps.googleusercontent.com"
CLIENT_SECRET = "local-contacts-verification-secret"
MAILBOX_SUBJECT = "google-local-contacts-fixture"
MAILBOX_EMAIL = "google-contacts-owner@example.com"
ACCESS_TOKEN = "local-fixture-people-access"
REFRESH_TOKEN = "local-fixture-people-refresh"
KEY_ID = "google-contacts-fixture-jwk"
CALLBACK = "/integrations/google-workspace/oauth/callback/"


def encoded(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def consent_code(
    nonce: str, code_challenge: str, scopes: str = CONTACTS_SCOPE, subject: str = MAILBOX_SUBJECT
) -> str:
    """Create a one-time fixture code for the scopes approved by the Google account."""
    return encoded(
        json.dumps(
            {
                "nonce": nonce,
                "challenge": code_challenge,
                "scopes": scopes,
                "subject": subject,
            }
        ).encode()
    )


def calendar(request: httpx.Request) -> httpx.Response:
    assert request.headers["authorization"] == f"Bearer {ACCESS_TOKEN}"
    if request.url.path == "/calendar/v3/users/me/calendarList":
        assert request.url.params["maxResults"] == "100"
        if request.url.params.get("pageToken"):
            assert request.url.params["pageToken"] == "calendar-list-tail"
            return httpx.Response(
                200, json={"items": [{"id": "team@example.com", "summary": "Team"}]}
            )
        return httpx.Response(
            200,
            json={
                "items": [{"id": "primary", "summary": "My Calendar", "primary": True}],
                "nextPageToken": "calendar-list-tail",
            },
        )
    assert request.url.path == "/calendar/v3/calendars/primary/events"
    assert request.url.params["singleEvents"] == "true"
    assert request.url.params["orderBy"] == "startTime"
    assert request.url.params["showDeleted"] == "true"
    assert request.url.params["maxResults"] == "50"
    event_ids = ["calendar-review", "calendar-link", "calendar-race"]
    edited = Path(os.environ["CONTACTS_VERIFICATION_CALENDAR_EDIT"]).exists()
    page_token = request.url.params.get("pageToken")
    if page_token:
        assert page_token == "event-list-tail"
        event_ids = ["calendar-next-page"]
    return httpx.Response(
        200,
        json={
            "items": [
                {
                    "id": event_id,
                    "summary": "Changed provider subject" if edited and event_id == "calendar-review" else f"Fixture {event_id}",
                    "start": {"dateTime": "2032-05-04T10:00:00Z", "timeZone": "Europe/Vienna"},
                    "end": {"dateTime": "2032-05-04T10:30:00Z"},
                    "organizer": {"email": "organizer@example.com"},
                    "attendees": [{"email": "attendee@example.com"}],
                    "status": "cancelled" if event_id == "calendar-next-page" else "confirmed",
                }
                for event_id in event_ids
            ],
            **({} if page_token else {"nextPageToken": "event-list-tail"}),
        },
    )


def start_connector() -> None:
    from api.app.local import local_app
    from src.google_oauth import verify_id_token

    connector_port = int(os.environ["CONTACTS_VERIFICATION_CONNECTOR_PORT"])
    redirect_uri = f"http://127.0.0.1:{connector_port}{CALLBACK}"
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key(), as_dict=True)
    jwk.update(kid=KEY_ID, alg="RS256", use="sig")
    signer = jwt.PyJWK.from_dict(jwk)
    used_codes = set()
    gmail_fixture = Path(__file__).with_name("google_gmail_protocol_fixture.py")
    gmail = runpy.run_path(str(gmail_fixture))["gmail"] if gmail_fixture.is_file() else None

    def google(request: httpx.Request) -> httpx.Response:
        endpoint = (request.method, request.url.host, request.url.path)
        if endpoint == ("POST", "oauth2.googleapis.com", "/token"):
            fields = {
                name: values[0] for name, values in parse_qs(request.content.decode()).items()
            }
            assert fields["client_id"] == CLIENT_ID
            assert fields["client_secret"] == CLIENT_SECRET
            if fields["grant_type"] == "refresh_token":
                prefix, delimiter, encoded_scopes = fields["refresh_token"].partition(".")
                assert prefix == REFRESH_TOKEN and delimiter
                scopes = base64.urlsafe_b64decode(
                    encoded_scopes + "=" * (-len(encoded_scopes) % 4)
                ).decode()
                return httpx.Response(
                    200,
                    json={
                        "token_type": "Bearer",
                        "access_token": ACCESS_TOKEN,
                        "scope": scopes,
                    },
                )
            assert fields["grant_type"] == "authorization_code"
            assert fields["redirect_uri"] == redirect_uri
            code = fields["code"]
            assert code not in used_codes
            used_codes.add(code)
            grant = json.loads(base64.urlsafe_b64decode(code + "=" * (-len(code) % 4)))
            verifier_hash = hashlib.sha256(fields["code_verifier"].encode()).digest()
            assert encoded(verifier_hash) == grant["challenge"]
            now = int(time.time())
            identity = jwt.encode(
                {
                    "iss": AUTHORITY,
                    "aud": CLIENT_ID,
                    "azp": CLIENT_ID,
                    "iat": now,
                    "exp": now + 60,
                    "sub": grant["subject"],
                    "nonce": grant["nonce"],
                    "email": MAILBOX_EMAIL,
                    "email_verified": True,
                },
                key,
                algorithm="RS256",
                headers={"kid": KEY_ID},
            )
            scopes = f"openid email {grant['scopes']}"
            token = f"{REFRESH_TOKEN}.{encoded(scopes.encode())}"
            return httpx.Response(
                200,
                json={
                    "token_type": "Bearer",
                    "access_token": ACCESS_TOKEN,
                    "refresh_token": token,
                    "id_token": identity,
                    "scope": scopes,
                },
            )
        if endpoint == ("POST", "oauth2.googleapis.com", "/revoke"):
            assert parse_qs(request.content.decode())["token"][0].startswith(f"{REFRESH_TOKEN}.")
            return httpx.Response(200, json={})
        if endpoint == ("GET", "people.googleapis.com", "/v1/people/me/connections"):
            assert request.headers["authorization"] == f"Bearer {ACCESS_TOKEN}"
            assert request.url.params["pageSize"] == "50"
            contacts = [
                ("people/local-saved", "Saved", "contacts-pilot-saved@example.com"),
                ("people/local-match", "Another", "contacts-pilot-saved@example.com"),
                ("people/local-raced", "Raced", "contacts-pilot-raced@example.com"),
            ]
            return httpx.Response(
                200,
                json={
                    "connections": [
                        {
                            "resourceName": uid,
                            "names": [{"givenName": first, "familyName": "Pilot"}],
                            "emailAddresses": [{"value": email}],
                        }
                        for uid, first, email in contacts
                    ]
                },
            )
        if request.method == "GET" and request.url.host == "www.googleapis.com":
            return calendar(request)
        if request.url.host == "gmail.googleapis.com" and gmail is not None:
            return gmail(request, access_token=ACCESS_TOKEN)
        raise AssertionError(f"Unexpected Google protocol operation: {endpoint}")

    def verify(token: str, client_id: str, nonce: str) -> dict:
        assert jwt.get_unverified_header(token)["kid"] == signer.key_id
        return verify_id_token(token, client_id, nonce, signing_key=signer.key)

    with httpx.Client(transport=httpx.MockTransport(google), trust_env=False) as provider:
        app = local_app(google_http=provider, verify_token=verify)
        uvicorn.run(
            app,
            host="127.0.0.1",
            port=connector_port,
            access_log=False,
        )
