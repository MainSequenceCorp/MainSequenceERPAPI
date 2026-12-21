"""An upload can be reconciled in Finance without creating live access."""

from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from tests.erp.base.conftest import base_service as base_service
from tests.erp.base.conftest import records as records
from tests.erp.finance.test_bank_charges import BINDING, FIN, booked, request_body
from tests.erp.finance.test_bank_charges import peer as peer
from tests.erp.finance.test_deliveries import counts

from api.erp.user_preferences import main as settings
from api.erp.user_preferences.local import create_app as settings_app
from src.erp.finance.bank_charges import BankCharges
from src.erp.finance.banking import digest
from src.erp.finance.metatables import (
    AuditEvent,
    BankAccount,
    BankGrantFence,
    BankMovement,
    BankMovementSource,
    BankSourceAccountMap,
    FinanceDecision,
)
from src.erp.finance.service import Service
from src.erp.finance.statement_contracts import CONTRACT
from src.erp.finance.statements import Statements

ROOT = FIN + "/intake/statements/"
OPS = FIN + "/intake/operations/"


@pytest.fixture
def uploaded(peer, business):
    client, headers, bank, policy, existing, fence, _ = peer
    company = business["company"]
    source = uuid4()
    common = dict(
        contract=CONTRACT,
        actor_uid=str(bank.actor),
        installation_uid=str(fence.installation_uid),
        binding_generation=1,
    )
    account = {
        **common,
        "request_uid": str(uuid4()),
        "account_kind": "credit_card",
        "source": {
            "uid": str(source),
            "company_uid": company["uid"],
            "adapter_key": "user_upload",
            "masked_label": "Card •1234",
            "currency_code": "EUR",
            "account_fingerprint": "b" * 64,
        },
    }

    def row(mapping, number=1, entry="purchase", amount="-30.00", **overrides):
        return {
            **common,
            "request_uid": str(uuid4()),
            "origin": "user_upload",
            "source_account_uid": str(source),
            "bank_account_uid": mapping["bank_account_uid"],
            "operating_company_uid": company["uid"],
            "expected_mapping_version": mapping["version"],
            "batch_uid": str(batch),
            "evidence_uid": str(evidence),
            "statement_sha256": "c" * 64,
            "page": 1 if number < 3 else 2,
            "row_locator": number,
            "entry_kind": entry,
            "transaction": {
                "booking_status": "booked",
                "booking_date": "2026-12-01",
                "signed_amount": amount,
                "currency_code": "EUR",
            },
            "confirmed": True,
            **overrides,
        }

    batch, evidence = uuid4(), uuid4()
    try:
        yield account, row
    finally:
        bank.store.write(
            [delete(FinanceDecision).where(FinanceDecision.environment_uid == bank.scope)]
        )
        mapping = bank.source_mapping(fence.installation_uid, source)
        if mapping:
            key = UUID(mapping["uid"])
            bank.store.write([delete(AuditEvent).where(AuditEvent.record_uid == key)])
            target = UUID(mapping["bank_account_uid"])
            if target != UUID(str(existing["bank_account_uid"])):
                bank.store.write(
                    [
                        delete(AuditEvent).where(
                            AuditEvent.record_uid.in_(
                                select(BankMovement.uid).where(
                                    BankMovement.bank_account_uid == target
                                )
                            )
                        ),
                        delete(BankMovementSource).where(
                            BankMovementSource.source_account_uid == source
                        ),
                        delete(BankMovement).where(BankMovement.bank_account_uid == target),
                        delete(BankSourceAccountMap).where(BankSourceAccountMap.uid == key),
                        delete(BankAccount).where(BankAccount.uid == target),
                    ]
                )


def post(peer, body, path=ROOT, status=200, *, direct=False):
    client, headers, *_ = peer
    return request_body(client.post(path, json=body, headers={} if direct else headers), status)


def test_statement_only_card_retries_and_overlaps(peer, uploaded):
    client, headers, bank, _, existing, fence, _ = peer
    account, row = uploaded
    before = counts(bank.store)

    def grants():
        return bank.store.read(
            select(BankGrantFence.__table__).where(BankGrantFence.environment_uid == bank.scope)
        )

    original = grants()
    post(peer, account, ROOT + "accounts/", 403, direct=True)
    mapping = post(peer, account, ROOT + "accounts/")
    assert post(peer, account, ROOT + "accounts/") == mapping
    assert set(mapping) == {
        "contract",
        "account_kind",
        "mapping_uid",
        "bank_account_uid",
        "version",
    }
    assert (
        request_body(
            client.get(
                OPS + account["request_uid"] + "/", headers=headers, params={"binding": BINDING}
            )
        )
        == mapping
    )
    assert request_body(
        client.get(OPS + str(uuid4()) + "/", headers=headers, params={"binding": BINDING}), 404
    ) == {
        "error": {
            "code": "operation_not_found",
            "message": "Bank reconciliation result is unavailable",
        }
    }
    account_uid = UUID(mapping["bank_account_uid"])
    assert account_uid != UUID(str(existing["bank_account_uid"]))
    first = row(mapping, booking_digest=digest("booking 1"))
    for override, status in (
        ({"actor_uid": str(uuid4())}, 403),
        ({"operating_company_uid": str(uuid4())}, 403),
        ({"expected_mapping_version": 2}, 409),
        ({"transaction": {**first["transaction"], "currency_code": "GBP"}}, 422),
        ({"confirmed": False}, 422),
        ({"entry_kind": "refund"}, 422),
    ):
        post(peer, {**first, **override}, status=status)
    assert bank.movements(account_uid, 0) == []
    accepted = post(peer, first)
    assert post(peer, first) == accepted
    assert accepted == {
        "contract": CONTRACT,
        "origin": "user_upload",
        "receipt_uid": accepted["receipt_uid"],
        "version": 1,
        "bank_account_uid": str(account_uid),
        "account_kind": "credit_card",
        "outcome": "recorded",
        "movement_uid": accepted["movement_uid"],
        "movement_version": 1,
        "entry_kind": "purchase",
        "booking_date": "2026-12-01",
        "signed_amount": "-30.00",
        "currency_code": "EUR",
        "page": 1,
        "row_locator": 1,
        "evidence_uid": first["evidence_uid"],
        "reason": None,
        "actions": [],
        "candidates": [],
    }
    assert (
        request_body(
            client.get(
                OPS + first["request_uid"] + "/", headers=headers, params={"binding": BINDING}
            )
        )
        == accepted
    )
    assert post(peer, {**first, "request_uid": str(uuid4())}) == accepted
    conflict = post(peer, row(mapping, 2, booking_digest=first["booking_digest"]), status=409)
    assert conflict["error"]["code"] == "correction_review"
    second = post(peer, row(mapping, 2))
    refund = post(peer, row(mapping, 3, "refund", "10.00"))
    repayment = post(peer, row(mapping, 4, "repayment", "40.00"))
    assert {r["outcome"] for r in (accepted, second, refund, repayment)} == {"recorded"}
    movements = bank.movements(account_uid, 0)
    assert len(movements) == 4 and all(not m["payment_uid"] for m in movements)
    assert Decimal(-100) + sum(Decimal(m["signed_amount"]) for m in movements) == -110
    overlap = row(
        mapping, 4, statement_sha256="d" * 64, batch_uid=str(uuid4()), evidence_uid=str(uuid4())
    )
    review = post(peer, overlap)
    assert review["outcome"] == "review" and sorted(
        c["row_locator"] for c in review["candidates"]
    ) == [1, 2]
    items = request_body(
        client.get(ROOT, params={"bank_account_uid": str(account_uid), "review": True})
    )["items"]
    assert items == [review]
    direct = BankCharges(
        Service(bank.store, uuid4(), {"finance.read"}, bank.finance.dependencies),
        bank.scope,
        local=True,
    )
    hidden = Statements(direct).history(account_uid, review=True).items[0]
    assert hidden.evidence_uid is None and hidden.actions == []
    url = ROOT + review["receipt_uid"] + "/decision/"
    decision = {
        "request_uid": str(uuid4()),
        "expected_version": review["version"],
        "action": "link",
        "reason": "The first purchase reappears",
        "movement_uid": accepted["movement_uid"],
        "expected_movement_version": 1,
    }
    post(peer, decision, url, 403)
    post(peer, {**decision, "expected_movement_version": 42}, url, 409, direct=True)
    linked = post(peer, decision, url, direct=True)
    assert linked["outcome"] == "linked" and linked["movement_uid"] == accepted["movement_uid"]
    assert post(peer, decision, url, direct=True) == linked
    assert linked["version"] == 2 and linked["movement_version"] == 1
    assert (
        linked["reason"] == decision["reason"] and linked["actions"] == linked["candidates"] == []
    )
    assert request_body(client.get(OPS + decision["request_uid"] + "/")) == linked
    assert len(bank.movements(account_uid, 0)) == 4
    next_row = post(peer, {**overlap, "request_uid": str(uuid4()), "row_locator": 5})
    assert next_row["outcome"] == "review"
    separate = {
        "request_uid": str(uuid4()),
        "expected_version": 1,
        "action": "separate",
        "reason": "Distinct shop",
    }
    assert (
        post(peer, separate, ROOT + next_row["receipt_uid"] + "/decision/", direct=True)["outcome"]
        == "separate"
    )
    assert len(bank.movements(account_uid, 0)) == 5 and counts(bank.store) == before
    assert grants() == original and bank.source_mapping(
        fence.installation_uid, fence.source_account_uid
    )["uid"] == str(existing["mapping_uid"])


def test_later_feed_and_reverse_order(peer, uploaded):
    client, headers, bank, _, existing, fence, _ = peer
    account, row = uploaded
    before = counts(bank.store)
    account["bank_account_uid"] = str(existing["bank_account_uid"])
    mapping = post(peer, account, ROOT + "accounts/")
    first = row(mapping, booking_digest=digest("booking 1"))
    saved = post(peer, first)
    feed = booked(peer, identity=first["booking_digest"], day="2026-12-01", amount="-30")
    registered = post(peer, feed, FIN + "/bank-movements/register/")
    assert (
        registered["outcome"] == "already_registered"
        and registered["movement_uid"] == saved["movement_uid"]
    )
    next_feed = booked(peer, identity=digest("booking 2"), day="2026-12-01", amount="-15")
    second = post(peer, next_feed, FIN + "/bank-movements/register/")
    overlapping = post(peer, row(mapping, 2, "purchase", "-15", booking_digest=digest("booking 2")))
    assert (
        overlapping["outcome"] == "linked" and overlapping["movement_uid"] == second["movement_uid"]
    )
    assert len(bank.movements(UUID(mapping["bank_account_uid"]), 0)) == 2
    reversal = row(mapping, 3, "reversal", "15")
    reversal["transaction"]["correction"] = "reversal"
    reversed_item = post(peer, reversal)
    assert reversed_item["movement_uid"] != second["movement_uid"]
    assert bank.movement(UUID(reversed_item["movement_uid"]))["state"] == "reversal_review"
    assert len(bank.movements(UUID(mapping["bank_account_uid"]), 0)) == 3
    assert counts(bank.store) == before


def test_card_picker_without_provider_connection(peer, uploaded, business, records, monkeypatch):
    _, headers, bank, policy, _, _, _ = peer
    account, _ = uploaded
    mapping = post(peer, account, ROOT + "accounts/")
    other = records(
        "operating-companies",
        {
            "name": "Options fixture " + uuid4().hex[:8],
            "party_uid": business["party"]["uid"],
            "currency_uid": business["currency"]["uid"],
        },
    )
    monkeypatch.setattr(settings, "require_integration", lambda *a, **kw: policy)
    root = "/api/erp/v1/integrations/" + BINDING + "/bank-account-options/"
    query = {key: account[key] for key in ("actor_uid", "installation_uid", "binding_generation")}
    query.update(operating_company_uid=business["company"]["uid"], source_account_uid=None)
    with TestClient(
        settings_app(), base_url="http://localhost", client=("127.0.0.1", 49092)
    ) as client:
        assert client.post(root, json=query).status_code == 403

        def options(**overrides):
            return client.post(root, headers=headers, json={**query, **overrides})

        choices = request_body(options())
        assert set(choices) == {"items", "currency_code", "linked_account_uid"}
        assert choices["linked_account_uid"] is None and choices["currency_code"] == "EUR"
        expected = {"uid": mapping["bank_account_uid"], "display_name": "Card •1234"}
        assert expected in choices["items"]
        assert expected not in request_body(options(operating_company_uid=other["uid"]))["items"]
        query["source_account_uid"] = account["source"]["uid"]
        assert request_body(options()) == {
            **choices,
            "linked_account_uid": mapping["bank_account_uid"],
        }
        assert (
            request_body(options(operating_company_uid=other["uid"]), 403)["error"]["code"]
            == "company_scope"
        )
        assert options(binding_generation=42).status_code == 409
