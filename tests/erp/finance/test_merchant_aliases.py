from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, select
from tests.erp.finance import test_bank_charges
from tests.erp.finance.test_bank_charges import FIN, booked, request_body

from src.erp.base.metatables import AuditEvent, SupplierResolution
from src.erp.finance.banking import digest
from src.erp.finance.merchant_aliases import descriptor


@pytest.mark.parametrize(
    "text",
    [
        "GOOGLE PAY",
        "Paid GOOGLE yesterday",
        "Unknown",
        "Unassigned merchant",
        "MERCHANT",
        "GOOGLE *X",
        "",
    ],
)
def test_no_free_text(text):
    assert (
        descriptor(
            SimpleNamespace(
                remittance_text=text,
                counterparty_name=None,
                correction=None,
                counterparty_fingerprint=None,
            )
        )
        is None
    )


peer = test_bank_charges.peer


@pytest.fixture
def aliases(peer, business):
    erp, headers, bank, _, mapping, _, scope = peer
    directory = business["base"]

    def register(text, day):
        body = booked(peer, day=day)
        evidence = body["evidence"]
        transaction = evidence["transaction"]
        transaction.update(counterparty_name=None, structured_reference=None, remittance_text=text)
        evidence["evidence_sha256"] = digest(transaction)
        registered = request_body(
            erp.post(FIN + "/bank-movements/register/", json=body, headers=headers)
        )
        return FIN + "/bank-movements/" + registered["movement_uid"] + "/"

    try:
        yield register
    finally:
        directory.store.write(
            [
                delete(AuditEvent).where(
                    AuditEvent.record_uid.in_(
                        select(SupplierResolution.subject_uid).where(
                            SupplierResolution.environment_uid == bank.scope
                        )
                    )
                ),
                delete(SupplierResolution).where(SupplierResolution.environment_uid == bank.scope),
            ]
        )


def test_confirm_exact_merchant(peer, business, aliases):
    erp, headers, bank, _, mapping, _, scope = peer
    supplier = business["party"]
    draft = business["new"](
        kind="vendor",
        lines=[dict(description="Fixture", quantity="1", unit_price="24", tax_rate="0")],
    )
    root = aliases("E-COMM  24,00 XX  X1   02.11. 10:11 GOOGLE *SYNTHETIC", "2026-11-02")
    # Recreate an older provisional party and a trusted creation receipt on
    # fixture data only. Registration now retains later debits without a party.
    from sqlalchemy import insert, update

    from src.erp.finance.metatables import BankIntakeOperation, BankMovement
    from src.erp.finance.service import now

    observed = business["base"].save("parties", {"kind": "organization", "name": "GOOGLE"})
    business["import_parties"].append(UUID(observed["uid"]))
    mid = UUID(root.split("/")[-2])
    bank.store.write(
        [
            update(BankMovement)
            .where(BankMovement.uid == mid)
            .values(party_uid=UUID(observed["uid"]))
        ]
    )
    url = root + "merchant-alias/"
    assert request_body(erp.get(url)) is None  # shared placeholder
    bank.store.write(
        [
            insert(BankIntakeOperation).values(
                uid=uuid4(),
                environment_uid=bank.scope,
                actor_uid=bank.actor,
                request_uid=uuid4(),
                request_sha256=digest(["create-banking-vendor", observed["name"]]),
                result={"party_uid": observed["uid"]},
                created_at=now(),
            )
        ]
    )
    original = request_body(erp.get(url))
    assert original["descriptor"] == "GOOGLE" and original["version"] == 0
    assert (
        original["can_configure"] and original["bank_account_display_name"] == "Fixture EUR •1234"
    )
    before = bank.movement(UUID(original["movement_uid"]))
    command = dict(
        alias_uid=original["alias_uid"],
        request_uid=str(uuid4()),
        expected_version=0,
        expected_movement_version=original["movement_version"],
        expected_account_version=original["account_version"],
        canonical_party_uid=supplier["uid"],
        expected_party_version=supplier["version"],
        evidence_reference="Supplier confirmation SC-274",
    )
    assert erp.put(url, json=command, headers=headers).status_code == 403
    assert erp.put(url, json={**command, "alias_uid": str(uuid4())}).status_code == 409
    assert erp.put(url, json={**command, "expected_party_version": 33}).status_code == 409
    saved = request_body(erp.put(url, json=command))
    assert saved["decision"] == "verified" and saved["version"] == 1
    assert request_body(erp.put(url, json=command)) == saved
    assert erp.put(url, json={**command, "request_uid": str(uuid4())}).status_code == 409
    assert erp.put(url, json={**command, "evidence_reference": "changed"}).status_code == 409
    assert request_body(erp.get(FIN + "/merchant-aliases/", params={"party_uid": supplier["uid"]}))[
        "items"
    ] == [saved]
    decision = request_body(erp.get(root + "settlement-decision/"))
    assert decision["identity"]["canonical_party_uid"] == supplier["uid"]
    assert not decision["payment_uid"] and not decision["eligible"]
    assert bank.movement(UUID(original["movement_uid"])) == before
    assert business["service"].get("invoices", draft["uid"]) == draft
    future = aliases("google", "2026-11-03")
    read = request_body(
        erp.post(
            future + "reconciliation/supplier-resolution/",
            headers=headers,
            json=dict(
                scope=scope.model_dump(mode="json"),
                expected_movement_version=1,
                descriptor="GOOGLE",
            ),
        )
    )
    assert read["canonical_party_uid"] == supplier["uid"] and read["version"] == 1
    assert read["merchant_alias"]["alias_uid"] == saved["alias_uid"]
    assert not read["can_create"] and not read["can_assign"]
    assert (
        erp.post(
            future + "reconciliation/supplier-resolution/",
            headers=headers,
            json=dict(
                scope=scope.model_dump(mode="json"), expected_movement_version=1, descriptor="GOO"
            ),
        ).status_code
        == 409
    )
    different = aliases("GOOGLESTORE", "2026-11-04")
    assert request_body(erp.get(different + "merchant-alias/"))["version"] == 0
    latest = request_body(erp.get(url))
    revoke = dict(
        command,
        request_uid=str(uuid4()),
        canonical_party_uid=None,
        expected_party_version=None,
        expected_version=1,
        expected_account_version=latest["account_version"],
    )
    assert request_body(erp.put(url, json=revoke))["decision"] == "revoked"
    final = request_body(erp.get(future + "merchant-alias/"))
    assert final["canonical_party_uid"] is None and final["version"] == 2
    stale = erp.post(
        root + "reconciliation/vendor-settlement/",
        json={
            "request_uid": str(uuid4()),
            "expected_movement_version": 1,
            "party_uid": supplier["uid"],
            "alias_uid": saved["alias_uid"],
            "expected_alias_version": 1,
            "payment_choice": {"mode": "create"},
            "allocations": [
                {
                    "invoice_uid": draft["uid"],
                    "expected_version": draft["version"],
                    "amount": "24.00",
                }
            ],
        },
    )
    assert stale.status_code == 409, stale.text
    assert (
        request_body(erp.get(root + "settlement-decision/"))["decision_fingerprint"]
        != decision["decision_fingerprint"]
    )
    assert bank.movement(UUID(original["movement_uid"])) == before


def test_scope_and_conflicting_sources(peer, aliases):
    from src.erp.finance.merchant_aliases import observation, resolve_alias

    _, _, bank, _, mapping, _, _ = peer
    movement = bank.movement(UUID(aliases("GOOGLE", "2026-11-06").split("/")[-2]))
    account = bank.account(mapping["bank_account_uid"])
    key = observation(bank, account, movement)[0]
    assert resolve_alias(bank, account, movement, {"unassigned_merchant": True}) == {
        "unassigned_merchant": True
    }
    other = dict(account, uid=str(uuid4()))
    assert observation(bank, other, dict(movement, bank_account_uid=other["uid"]))[0] != key
    assert observation(bank, dict(account, company_uid=str(uuid4())), movement)[0] != key
    source = dict(
        installation_uid=str(uuid4()),
        source_account_uid=str(uuid4()),
        adapter_key="other",
        evidence_sha256=movement["evidence_sha256"],
    )

    def lookup(rows, scope=bank.scope):
        stub = SimpleNamespace(
            transaction=bank.transaction, scope=scope, store=SimpleNamespace(read=lambda q: rows)
        )
        return observation(stub, account, movement)

    assert lookup([source])[0] != key
    for field in ("installation_uid", "source_account_uid", "adapter_key"):
        assert lookup([{**source, field: str(uuid4())}])[0] != lookup([source])[0]
    assert lookup([source], uuid4())[0] != lookup([source])[0]
    assert lookup([source, source]) is None
    assert lookup([]) is None


def test_competing_decisions(peer, business, aliases):
    from concurrent.futures import ThreadPoolExecutor

    erp, _, bank, *_ = peer
    root = aliases("EXAMPLE", "2026-11-05")
    url = root + "merchant-alias/"
    original = request_body(erp.get(url))
    other = business["base"].save(
        "parties", {"kind": "organization", "name": "Test issuer " + uuid4().hex[:8]}
    )
    business["import_parties"].append(UUID(other["uid"]))

    def attempt(target):
        return erp.put(
            url,
            json=dict(
                alias_uid=original["alias_uid"],
                request_uid=str(uuid4()),
                expected_version=0,
                expected_movement_version=original["movement_version"],
                expected_account_version=original["account_version"],
                canonical_party_uid=target["uid"],
                expected_party_version=target["version"],
                evidence_reference="Independent evidence",
            ),
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, (business["party"], other)))
    assert sorted(result.status_code for result in results) == [200, 409]
    winner = next(r.json() for r in results if r.status_code == 200)
    assert winner == request_body(erp.get(url)) and winner["version"] == 1
    assert bank.movement(UUID(original["movement_uid"]))["party_uid"] is None
