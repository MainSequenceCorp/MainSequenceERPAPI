"""End-to-end Finance assertions against the isolated bank protocol fixture."""

from decimal import Decimal
from uuid import uuid4

from .test_banking_pilot_live import (
    BANK,
    BINDING,
    ERP,
    FIN,
    body,
    decision,
    resolve,
    submit_bookings,
)


def verify_provider(
    bank, erp, fixture, seed, invoice, restart_bank, verify_schedule, load_charge_evidence, headers,
):
    prefix = BANK + "/banking/providers/distyra"
    manifest = body(bank.get(BANK + "/manifest/"))
    assert manifest["adapters"] == []
    assert [provider["key"] for provider in manifest["providers"]] == ["distyra"]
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
    assert body(bank.get(abandoned_url, params=scope))["state"] == "expired"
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
    options = body(bank.get(base + "/link-options/", params=scope))
    assert options == {"items": [], "currency_code": "EUR", "linked_account_uid": None}
    link_command = dict(
        binding=BINDING, account_key="fixture-account", bank_account_uid=None, request_uid=str(uuid4())
    )
    grant = body(bank.post(base + "/link/", json=link_command))
    assert grant["state"] == "active"
    assert body(bank.post(base + "/link/", json=link_command)) == grant
    [source] = body(bank.get(BANK + "/banking/source-accounts/", params=scope))["items"]
    assert "fingerprint" not in source
    assert source["masked_label"].endswith("3201")
    assert "distyra" not in source["masked_label"].casefold()
    assert grant["source_uid"] == source["uid"]
    assert grant["masked_label"] == source["masked_label"]
    grant_command = dict(
        binding=BINDING, source_account_uid=source["uid"], request_uid=str(uuid4())
    )
    retired = body(bank.post(BANK + "/connections/", json=grant_command), 410)
    assert retired["error"]["code"] == "statement_upload_retired"
    [account] = body(erp.get(FIN + "/bank-accounts/"))["items"]
    assert account["masked_label"] == source["masked_label"]
    linked_options = body(bank.get(base + "/link-options/", params=scope))
    assert linked_options["linked_account_uid"] == account["uid"]
    assert linked_options["items"] == [{"uid": account["uid"], "display_name": account["masked_label"]}]
    assert body(erp.get(ERP + "/intake/finance/"))["items"] == []
    assert body(bank.get(directory, params=company_scope))["attempt"] is None

    url = prefix + f"/connections/{grant['uid']}/sync/"
    command = dict(
        binding=BINDING, request_uid=str(uuid4()), date_from="2024-02-01", date_through="2024-02-07"
    )
    body(fixture.post(f"/fixture/{upstream}/partial"))
    assert bank.post(url, json=command).status_code == 409
    body(fixture.post(f"/fixture/{upstream}/quota"))
    assert bank.post(url, json=command).status_code == 429

    def listed_connection():
        rows = body(bank.get(BANK + "/connections/", params=scope))["items"]
        return next(row for row in rows if row["uid"] == grant["uid"])

    before = listed_connection()
    assert before["linked_at"] == grant["linked_at"] and before["linked_at"]
    assert before["last_synced_at"] is None and before["has_synced"] is False
    run = body(bank.post(url, json=command), 201)
    after = listed_connection()
    assert after["linked_at"] == before["linked_at"]
    assert after["has_synced"] is True and after["last_synced_at"] >= after["linked_at"]
    assert body(bank.post(url, json=command), 201)["uid"] == run["uid"]
    assert listed_connection()["last_synced_at"] == after["last_synced_at"]
    assert run["diagnostics"] == {"eligible": 2, "unstable_identity": 1, "not_booked": 1}

    def read(sync):
        return submit_bookings(
            bank,
            body(
                bank.post(
                    prefix + f"/sync/{sync['uid']}/preview/",
                    json={
                        "binding": BINDING,
                        "connection_uid": grant["uid"],
                    },
                )
            ),
        )["items"]

    booked, unstable, second_booking, pending = read(run)
    assert booked["signed_amount"] == "7.1"
    assert not unstable["commit_claim_token"] and not pending["commit_claim_token"]
    assert second_booking["signed_amount"] == "120" and second_booking["commit_claim_token"]
    invoice = body(erp.get(FIN + f"/invoices/{invoice['uid']}/"))
    review = resolve(erp, booked, seed["party"])
    assert review["candidate_invoices"][0]["uid"] == invoice["uid"]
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
    verify_schedule(grant["uid"], upstream)

    debit_request = {
        **command, "request_uid": str(uuid4()), "date_from": "2024-03-01", "date_through": "2024-03-05",
    }
    debit_run = body(bank.post(url, json=debit_request), 201)
    [charge] = read(debit_run)
    assert "signed_amount" in charge, charge.get("diagnostic")
    assert Decimal(charge["signed_amount"]) == Decimal("-24.00")
    evidence = load_charge_evidence(charge["claim_token"])
    assert evidence["transaction"]["counterparty_name"] == "OPEN-AI"
    charge_result = verify_vendor_charge(erp, seed, account, evidence, headers)
    debit_run = body(bank.post(url, json={**debit_request, "request_uid": str(uuid4())}), 201)
    [refreshed] = read(debit_run)
    refreshed_evidence = load_charge_evidence(refreshed["claim_token"])
    assert refreshed_evidence["source_identity"] == evidence["source_identity"]
    mapping = body(erp.get(FIN + "/intake/", headers=headers, params={
        "binding": BINDING, "source_account_uid": evidence["source_account_uid"],
    }))
    repeated_charge = body(erp.post(FIN + "/bank-movements/register/", headers=headers, json={
        "binding": BINDING, "request_uid": str(uuid4()),
        "expected_mapping_version": mapping["mapping_version"], "evidence": refreshed_evidence,
    }))
    assert repeated_charge["outcome"] == "already_registered"
    assert repeated_charge["movement_uid"] == charge_result["movement_uid"]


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

    movements = body(
        erp.get(FIN + "/bank-movements/", params={"bank_account_uid": account["uid"]})
    )["items"]
    assert {row["uid"] for row in movements} == {result["movement_uid"], charge_result["movement_uid"]}

def verify_vendor_charge(erp, seed, account, evidence, headers):
    root = FIN + "/bank-movements/"
    operations = FIN + "/intake/operations/"
    discovery = body(erp.get(FIN + "/intake/", headers=headers, params={
        "binding": BINDING, "source_account_uid": evidence["source_account_uid"],
    }))
    assert discovery["bank_account_uid"] == account["uid"]
    registration = {
        "binding": BINDING, "request_uid": str(uuid4()),
        "expected_mapping_version": discovery["mapping_version"], "evidence": evidence,
    }
    registered = body(erp.post(root + "register/", headers=headers, json=registration))
    movement = registered["movement_uid"]
    assert registered["outcome"] == "registered"
    assert body(erp.get(operations + registration["request_uid"] + "/", headers=headers, params={
        "binding": BINDING,
    })) == registered
    assert body(erp.post(root + "register/", headers=headers, json=registration)) == registered
    [recorded] = [
        row for row in body(erp.get(root, params={"bank_account_uid": account["uid"]}))["items"]
        if row["uid"] == movement
    ]
    assert recorded["payment_uid"] is None
    assert Decimal(recorded["signed_amount"]) == Decimal("-24.00")

    supplier = body(erp.post("/api/base/v1/parties/", json={
        "name": "OpenAI fixture vendor", "kind": "organization",
    }), 201)
    path = root + movement + "/reconciliation/"
    scope = {**{key: evidence[key] for key in (
        "installation_uid", "connection_uid", "source_account_uid", "binding_generation",
    )}, "binding": BINDING, "grant_generation": evidence["generation"]}
    query = {"scope": scope, "expected_movement_version": registered["movement_version"], "party_uid": supplier["uid"]}
    assert body(erp.post(path + "candidates/", headers=headers, json=query))["candidate_bills"] == []
    draft = body(erp.post(FIN + "/invoices/", json={
        "name": "OA-123", "kind": "vendor", "request_uid": str(uuid4()),
        "party_uid": supplier["uid"], "operating_company_uid": seed["company"], "currency_uid": seed["currency"],
        "document_date": "2024-03-01", "due_date": "2024-03-05",
        "lines": [{"description": "Fixture subscription", "unit_price": "24.00"}],
    }), 201)
    body(erp.post(FIN + f"/invoices/{draft['uid']}/post/", json={"expected_version": draft["version"]}))
    [bill] = body(erp.post(path + "candidates/", headers=headers, json=query))["candidate_bills"]
    assert bill["invoice_uid"] == draft["uid"] and bill["supplier_reference"] == "OA-123"
    settlement = {
        **query, "request_uid": str(uuid4()), "payment_choice": {"mode": "create"},
        "allocations": [{"invoice_uid": bill["invoice_uid"], "expected_version": bill["version"], "amount": "24.00"}],
    }
    result = body(erp.post(path + "vendor-payment/", headers=headers, json=settlement))
    assert result["movement_uid"] == movement and Decimal(result["unallocated_amount"]) == 0
    assert body(erp.get(operations + settlement["request_uid"] + "/", headers=headers, params={
        "binding": BINDING,
    })) == result
    assert body(erp.post(path + "vendor-payment/", headers=headers, json=settlement)) == result
    payment = body(erp.get(FIN + f"/payments/{result['payment_uid']}/"))
    assert payment["kind"] == "vendor" and Decimal(payment["remaining"]) == 0
    assert len(payment["allocations"]) == 1
    assert {row["account_role"]: Decimal(row["amount"]) for row in payment["postings"]} == {
        "bank": Decimal("-24.00"), "payable": Decimal("24.00"),
    }
    assert Decimal(body(erp.get(FIN + f"/invoices/{draft['uid']}/"))["remaining"]) == 0
    return result
