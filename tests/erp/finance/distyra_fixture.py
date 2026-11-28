"""Distyra Connect protocol fixture served only on the private pilot loopback."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from fastapi import FastAPI, HTTPException, Request, Response

app = FastAPI()
connections = {}
operations = {}
api_root = "/v1/connect"
bank = "bnk_fixture"
account = "fixture-account"
other_account = "other-fixture-account"
revoke_errors = set()
pull_errors = set()
quota_errors = set()
transaction_reads = {}


@app.get("/fixture/{identifier}/reads")
def reads(identifier: UUID):
    return transaction_reads.get(str(identifier), [])


@app.get("/healthz")
def health():
    return {"status": "ready"}


@app.middleware("http")
async def authenticate(request: Request, call_next):
    if request.url.path.startswith(api_root) and not request.headers.get(
        "authorization", ""
    ).startswith("Bearer sk_test_"):
        return Response(status_code=401)
    return await call_next(request)


@app.get(api_root + "/aspsps")
def banks(country: str, psu_type: str):
    assert (country, psu_type) == ("AT", "business")
    return {"aspsps": [{"bank_id": bank, "name": "Sandbox Business Bank"}]}


@app.post(api_root + "/connections", status_code=201)
async def consent(request: Request):
    assert await request.json() == {
        "country": "AT",
        "bank_id": bank,
        "psu_type": "business",
        "mode": "own",
    }
    operation = request.headers["idempotency-key"]
    identifier = operations.setdefault(operation, str(uuid4()))
    connections.setdefault(
        identifier,
        {
            "id": identifier,
            "country": "AT",
            "bank_id": bank,
            "psu_type": "business",
            "mode": "own",
            "status": "pending",
            "consent_expires_at": (datetime.now(UTC) + timedelta(days=90)).isoformat(),
        },
    )
    return {"connection_id": identifier, "authorization_url": "https://sandbox.distyra.com/verify"}


@app.post("/fixture/{identifier}/approve")
def approve(identifier: UUID):
    connections[str(identifier)]["status"] = "active"
    return {"status": "active"}


@app.get("/fixture/last")
def last():
    return {"id": next(reversed(connections))}


@app.post("/fixture/{identifier}/revoke-error")
def fail_revoke(identifier: UUID):
    revoke_errors.add(str(identifier))
    return {"queued": True}


@app.post("/fixture/{identifier}/partial")
def fail_pull(identifier: UUID):
    pull_errors.add(str(identifier))
    return {"queued": True}


@app.post("/fixture/{identifier}/quota")
def limit_pull(identifier: UUID):
    quota_errors.add(str(identifier))
    return {"queued": True}


@app.post("/fixture/{identifier}/expire")
def expire(identifier: UUID):
    connections[str(identifier)]["consent_expires_at"] = (
        datetime.now(UTC) - timedelta(hours=1)
    ).isoformat()
    return {"status": "expired"}


@app.get(api_root + "/connections/{identifier}")
def status(identifier: UUID):
    return connections[str(identifier)]


@app.get(api_root + "/connections/{identifier}/accounts")
def accounts(identifier: UUID, balances: bool):
    assert not balances and connections[str(identifier)]["status"] == "active"
    return {
        "accounts": [
            {
                "account_id": kind,
                "account_key": kind + "-stable",
                "account_key_basis": "iban",
                "holder_name": "Pilot issuer fixture",
                "currency": "EUR",
                "iban_masked": "•••• " + suffix,
                "cash_account_type": "CACC",
                "account_type": "business",
                "shares_iban": False,
            }
            for kind, suffix in [(account, "3201"), (other_account, "1234")]
        ]
    }


@app.get(api_root + "/connections/{identifier}/transactions")
def transactions(
    identifier: UUID, enrich: bool, account_id: str | None = None, continuation: str | None = None,
    date_from: str | None = None, date_to: str | None = None,
):
    if not continuation:
        transaction_reads.setdefault(str(identifier), []).append({"from": date_from, "through": date_to})
    assert not enrich and connections[str(identifier)]["status"] == "active"
    if str(identifier) in quota_errors:
        quota_errors.remove(str(identifier))
        raise HTTPException(429)
    if str(identifier) in pull_errors:
        pull_errors.remove(str(identifier))
        return {"complete": True, "truncated": True, "transactions": []}
    row = {
        "account_id": account,
        "account_key": account + "-stable",
        "account_key_basis": "iban",
        "id_source": "entry_reference",
        "status": "BOOK",
        "credit_debit": "CRDT",
        "amount": 7.10,
        "currency": "EUR",
        "booking_date": "2024-02-05",
        "counterparty_name": "Pilot customer fixture",
        "remittance_information": ["PILOT-B"],
    }
    if continuation:
        assert continuation == "page-two" and account_id is None
        return {
            "complete": True,
            "transactions": [
                {**row, "id_source": "transaction_id"},
                {
                    **row,
                    "entry_reference": "overlap",
                    "booking_date": "2024-02-02",
                    "amount": 120,
                    "remittance_information": ["PILOT-A"],
                },
                {**row, "status": "PDNG"},
            ],
        }
    if date_to == "2024-03-05":
        return {"complete": True, "transactions": [{
            **row, "entry_reference": "open-ai-oct-123", "booking_date": date_to,
            "credit_debit": "DBIT", "amount": -24.00, "counterparty_name": "OPEN-AI",
            "remittance_information": ["OA-123"],
        }]}
    if date_to and date_to != "2024-02-07":
        return {"complete": True, "transactions": [{
            **row, "entry_reference": "scheduled-booking", "booking_date": date_to,
            "remittance_information": ["Scheduled fixture booking"],
        }]}
    assert account_id == account
    return {
        "complete": False,
        "continuation": "page-two",
        "transactions": [{**row, "entry_reference": "fixture-1"}],
    }


@app.delete(api_root + "/connections/{identifier}", status_code=204)
def revoke(identifier: UUID):
    key = str(identifier)
    if key in revoke_errors:
        revoke_errors.remove(key)
        raise HTTPException(503)
    connections[key]["status"] = "revoked"
    return Response(status_code=204)
