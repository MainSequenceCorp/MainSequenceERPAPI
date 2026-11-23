"""End-to-end finance assertions for the optional Distyra provider."""

from decimal import Decimal
from uuid import uuid4

from .test_banking_pilot_live import BANK, BINDING, FIN, body, decision, resolve, submit_bookings


def verify_provider(bank, erp, fixture, seed, invoices, original, account, restart_bank):
    prefix = BANK + "/banking/providers/distyra"
    manifest = body(bank.get(BANK + "/manifest/"))
    assert manifest["providers"][0]["mode"] == "sandbox"
    scope = {"binding": BINDING}
    company_scope = {**scope, "operating_company_uid": seed["company"]}
    banks = body(bank.get(prefix + "/banks/", params=company_scope))
    assert banks["items"] == [{"key": "bnk_fixture", "name": "Sandbox Business Bank"}]
    command = dict(**company_scope, country="AT", bank="bnk_fixture", request_uid=str(uuid4()))
    directory = prefix + "/authorizations/"
    abandoned = body(bank.post(directory, json=command), 201)
    assert body(bank.get(directory, params=company_scope))["attempt"] == abandoned
    abandoned_upstream = body(fixture.get("/fixture/last"))["id"]
    body(fixture.post(f"/fixture/{abandoned_upstream}/approve"))
    body(fixture.post(f"/fixture/{abandoned_upstream}/expire"))
    abandoned_url = directory + f"{abandoned['uid']}/"
    assert bank.get(abandoned_url, params=scope).status_code == 409
    cancel = {**scope, "request_uid": str(uuid4())}
    assert body(bank.post(abandoned_url + "cancel/", json=cancel))["state"] == "cancelled"
    assert body(bank.get(directory, params=company_scope))["attempt"] is None
    command["request_uid"] = str(uuid4())
    attempt = body(bank.post(prefix + "/authorizations/", json=command), 201)
    base = prefix + f"/authorizations/{attempt['uid']}"
    assert body(bank.post(prefix + "/authorizations/", json=command), 201) == attempt
    assert body(bank.get(base + "/", params={"binding": BINDING}))["state"] == "pending"
    upstream = body(fixture.get("/fixture/last"))["id"]
    body(fixture.post(f"/fixture/{upstream}/approve"))
    authorized = body(bank.get(base + "/", params={"binding": BINDING}))
    assert len(authorized["accounts"]) == 2
    source = body(
        bank.post(
            base + "/account/",
            json={
                "binding": BINDING,
                "account_key": "fixture-account",
            },
        ),
        201,
    )
    assert "fingerprint" not in source
    grant_command = dict(
        binding=BINDING, source_account_uid=source["uid"], request_uid=str(uuid4())
    )
    assert bank.post(BANK + "/connections/", json=grant_command).status_code == 422
    body(bank.post(BANK + f"/banking/source-accounts/{source['uid']}/deliver/", json={}))
    mapping = body(
        erp.post(
            FIN + "/bank-accounts/source-mappings/",
            json={
                "binding": BINDING,
                "source_account_uid": source["uid"],
                "bank_account_uid": account,
            },
        ),
        201,
    )
    assert mapping["bank_account_uid"] == account
    grant = body(bank.post(base + "/grant/", json=grant_command))
    assert grant["state"] == "active"
    assert body(bank.get(directory, params=company_scope))["attempt"] is None

    url = prefix + f"/connections/{grant['uid']}/sync/"
    command = dict(
        binding=BINDING, request_uid=str(uuid4()), date_from="2024-02-01", date_through="2024-02-07"
    )
    body(fixture.post(f"/fixture/{upstream}/partial"))
    assert bank.post(url, json=command).status_code == 409
    body(fixture.post(f"/fixture/{upstream}/quota"))
    assert bank.post(url, json=command).status_code == 429
    run = body(bank.post(url, json=command), 201)
    assert body(bank.post(url, json=command), 201)["uid"] == run["uid"]
    assert run["diagnostics"] == {"eligible": 2, "unstable_identity": 1, "not_booked": 1}

    def read(sync):
        return submit_bookings(bank, body(
            bank.post(
                prefix + f"/sync/{sync['uid']}/preview/",
                json={
                    "binding": BINDING,
                    "connection_uid": grant["uid"],
                },
            )
        ))["items"]

    booked, unstable, overlap, pending = read(run)
    assert booked["signed_amount"] == "7.1"
    assert not unstable["commit_claim_token"] and not pending["commit_claim_token"]
    dup = resolve(erp, overlap)
    assert dup["outcome"] == "duplicate_candidate"
    linked = body(
        erp.post(
            FIN + "/intake/commit/",
            json=decision(
                overlap,
                dup,
                "link_duplicate",
                target_movement_uid=original["movement_uid"],
            ),
        )
    )
    assert linked["payment_uid"] == original["payment_uid"]
    invoice = body(erp.get(FIN + f"/invoices/{invoices[1]['uid']}/"))
    review = resolve(erp, booked, seed["party"])
    command_post = decision(
        booked,
        review,
        "post_customer_receipt",
        party_uid=seed["party"],
        allocations=[
            dict(invoice_uid=invoice["uid"], expected_version=invoice["version"], amount="7.10")
        ],
    )
    result = body(erp.post(FIN + "/intake/commit/", json=command_post))
    assert body(erp.post(FIN + "/intake/commit/", json=command_post)) == result
    receipt = body(erp.get(FIN + f"/payments/{result['payment_uid']}/"))
    assert Decimal(receipt["total"]) == Decimal("7.10")
    assert Decimal(receipt["allocated"]) == Decimal("7.10")
    assert {p["account_role"]: Decimal(p["amount"]) for p in receipt["postings"]} == {
        "bank": Decimal("7.10"),
        "receivable": Decimal("-7.10"),
    }
    repeated = body(bank.post(url, json={**command, "request_uid": str(uuid4())}), 201)
    assert resolve(erp, read(repeated)[0])["outcome"] == "already_recorded"

    body(fixture.post(f"/fixture/{upstream}/revoke-error"))
    close = BANK + f"/connections/{grant['uid']}/disconnect/"
    disconnect = dict(
        binding=BINDING, expected_generation=grant["generation"], request_uid=str(uuid4())
    )
    assert body(bank.post(close, json=disconnect))["upstream_revocation_pending"] is True
    assert (
        erp.post(
            FIN + "/intake/resolve/",
            json={
                "binding": BINDING,
                "claim_tokens": [booked["claim_token"]],
            },
        ).status_code
        == 409
    )
    restart_bank()
    connections = body(bank.get(BANK + "/connections/", params=scope))["items"]
    assert next(row for row in connections if row["uid"] == grant["uid"])["state"] == "closing"
    assert body(bank.post(close, json=disconnect))["state"] == "closed"
    assert (
        body(
            fixture.get(
                f"/v1/connect/connections/{upstream}",
                headers={"authorization": "Bearer sk_test_fixture"},
            )
        )["status"]
        == "revoked"
    )
