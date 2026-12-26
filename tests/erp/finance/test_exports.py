"""Synthetic CSV and JSON traces. No file parsing, credentials or provider calls."""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import select
from tests.erp.finance.test_bank_charges import BINDING, FIN, booked, request_body
from tests.erp.finance.test_bank_charges import peer as peer
from tests.erp.finance.test_deliveries import counts
from tests.erp.finance.test_statements import OPS, ROOT, post
from tests.erp.finance.test_statements import uploaded as uploaded

from src.erp.finance.bank_charges import BankCharges
from src.erp.finance.banking import digest
from src.erp.finance.errors import FinanceError
from src.erp.finance.export_contracts import EXPORT_CONTRACT, ExportRow
from src.erp.finance.exports import Exports
from src.erp.finance.metatables import BankGrantFence, BankSourceAccountMap
from src.erp.finance.service import Service
from src.erp.finance.statement_contracts import CONTRACT

EXPORTS = FIN + "/intake/exports/"


def export(row, mapping, fmt="csv", ordinal=1, **fields):
    body = row(mapping, ordinal)
    del body["page"]
    source = (
        {"csv_record": ordinal + 1}
        if fmt == "csv"
        else {"json_pointer": f"/transactions/{ordinal - 1}"}
    )
    return {
        **body,
        "contract": EXPORT_CONTRACT,
        "source_format": fmt,
        "coverage": "partial",
        "statement_sha256": digest(fmt),
        **source,
        **fields,
    }


def history(peer, mapping, path=EXPORTS, **query):
    client = peer[0]
    params = {"bank_account_uid": mapping["bank_account_uid"], **query}
    return request_body(client.get(path, params=params))


def bindings(bank):
    return [
        bank.store.read(
            select(model.__table__).where(model.environment_uid == bank.scope).order_by(model.uid)
        )
        for model in (BankSourceAccountMap, BankGrantFence)
    ]


def test_citation_validation():
    base = dict(
        actor_uid=uuid4(),
        installation_uid=uuid4(),
        request_uid=uuid4(),
        binding_generation=1,
        origin="user_upload",
        operating_company_uid=uuid4(),
        bank_account_uid=uuid4(),
        source_account_uid=uuid4(),
        expected_mapping_version=1,
        batch_uid=uuid4(),
        evidence_uid=uuid4(),
        statement_sha256="b" * 64,
        entry_kind="purchase",
        transaction={
            "booking_status": "booked",
            "booking_date": "2026-12-01",
            "signed_amount": "-30.00",
            "currency_code": "EUR",
        },
        confirmed=True,
        row_locator=1,
        contract=EXPORT_CONTRACT,
        coverage="partial",
    )
    for pointer in ["/0", "/transactions/3", "/accounts/0/list/12", "/bank~1card/2", "/a~0b/7"]:
        assert ExportRow(**base, source_format="json", json_pointer=pointer).json_pointer == pointer
    for pointer in [
        None,
        "",
        "0",
        "/01",
        "/-1",
        "/x/*",
        "$.a[2]",
        "/a/~3/0",
        "/x/3\n",
        " /0",
        "/x/",
        "/" + "a" * 511 + "/2",
    ]:
        with pytest.raises(ValidationError):
            ExportRow(**base, source_format="json", json_pointer=pointer)
    for record in [None, False, True, 0, -1, "3", 2.5]:
        with pytest.raises(ValidationError):
            ExportRow(**base, source_format="csv", csv_record=record)


def test_partial_export_review_recovery_and_visibility(peer, uploaded):
    client, headers, bank, *_ = peer
    account, row = uploaded
    mapping = post(peer, account, ROOT + "accounts/")
    account_uid = UUID(mapping["bank_account_uid"])
    ready = request_body(client.get(FIN + "/ready/"))
    assert {CONTRACT, EXPORT_CONTRACT} <= set(ready["contracts"])
    before = counts(bank.store), bindings(bank)
    first = export(row, mapping)
    accepted = post(peer, first, EXPORTS)
    assert accepted["outcome"] == "recorded" and accepted["contract"] == EXPORT_CONTRACT
    assert accepted["csv_record"] == 2 and accepted["coverage"] == "partial"
    assert accepted["json_pointer"] is None and "page" not in accepted
    assert post(peer, first, EXPORTS) == accepted
    assert post(peer, {**first, "request_uid": str(uuid4())}, EXPORTS) == accepted
    assert (
        request_body(
            client.get(
                OPS + first["request_uid"] + "/", headers=headers, params={"binding": BINDING}
            )
        )
        == accepted
    )
    changed = {**first, "request_uid": str(uuid4()), "csv_record": 4}
    assert post(peer, changed, EXPORTS, 409)["error"]["code"] == "correction_review"
    moved = {**first, "request_uid": str(uuid4()), "row_locator": 8}
    assert post(peer, moved, EXPORTS, 409)["error"]["code"] == "correction_review"
    second = post(peer, export(row, mapping, ordinal=2), EXPORTS)
    assert second["outcome"] == "recorded" and second["movement_uid"] != accepted["movement_uid"]
    assert sum(Decimal(x["signed_amount"]) for x in bank.movements(account_uid, 0)) == -60
    new = export(
        row,
        mapping,
        "json",
        json_pointer="/private~1key/0",
        evidence_uid=str(uuid4()),
        batch_uid=str(uuid4()),
    )
    review = post(peer, new, EXPORTS)
    assert review["outcome"] == "review" and review["actions"] == ["link", "separate"]
    assert {c["display_name"] for c in review["candidates"]} == {
        "Card •1234 · CSV record 2",
        "Card •1234 · CSV record 3",
    }
    assert all(c["page"] is None for c in review["candidates"])
    assert history(peer, mapping, review=True) == {
        "contract": EXPORT_CONTRACT,
        "items": [review],
        "page_index": 0,
        "has_next": False,
    }
    assert history(peer, mapping, ROOT)["items"] == []
    another = BankCharges(
        Service(bank.store, uuid4(), {"finance.read"}, bank.finance.dependencies),
        bank.scope,
        local=True,
    )
    redacted = Exports(another).history(account_uid, review=True).items[0]
    assert (
        redacted.json_pointer is None and redacted.evidence_uid is None and redacted.actions == []
    )
    assert "private" not in redacted.model_dump_json()
    decision = dict(
        request_uid=str(uuid4()),
        expected_version=1,
        action="link",
        reason="Compared the original records",
        movement_uid=accepted["movement_uid"],
        expected_movement_version=1,
    )
    suffix = review["receipt_uid"] + "/decision/"
    post(peer, decision, EXPORTS + suffix, 403)
    post(peer, decision, ROOT + suffix, 404, direct=True)
    post(peer, {**decision, "expected_movement_version": 2}, EXPORTS + suffix, 409, direct=True)
    linked = post(peer, decision, EXPORTS + suffix, direct=True)
    assert linked["outcome"] == "linked" and linked["version"] == 2
    assert (
        linked["movement_uid"] == accepted["movement_uid"]
        and linked["json_pointer"] == new["json_pointer"]
    )
    assert request_body(client.get(OPS + decision["request_uid"] + "/")) == linked
    assert post(peer, decision, EXPORTS + suffix, direct=True) == linked
    assert post(peer, new, EXPORTS) == review
    assert history(peer, mapping, review=True)["items"] == []
    assert len(history(peer, mapping, movement_uid=accepted["movement_uid"])["items"]) == 2
    pending = post(peer, export(row, mapping, "json", 2), EXPORTS)
    assert len(pending["candidates"]) == 1
    separate = dict(
        request_uid=str(uuid4()), expected_version=1, action="separate", reason="A separate receipt"
    )
    distinct = post(peer, separate, EXPORTS + pending["receipt_uid"] + "/decision/", direct=True)
    assert distinct["outcome"] == "separate" and len(bank.movements(account_uid, 0)) == 3
    assert all(
        "json_pointer" not in m["evidence"] and not m["payment_uid"]
        for m in bank.movements(account_uid, 0)
    )
    assert before == (counts(bank.store), bindings(bank))


def test_denials_and_paged_compatibility(peer, uploaded):
    _, _, bank, policy, *_ = peer
    account, row = uploaded
    mapping = post(peer, account, ROOT + "accounts/")
    account_uid = UUID(mapping["bank_account_uid"])
    before = counts(bank.store), bindings(bank)
    first = export(row, mapping, "json")
    post(peer, first, EXPORTS, 403, direct=True)
    for permissions in ({"finance.read"}, {"finance.write"}):
        restricted = Service(bank.store, bank.actor, permissions, bank.finance.dependencies)
        caller = Exports(BankCharges(restricted, bank.scope, policy, local=True))
        with pytest.raises(FinanceError) as denied:
            caller.admit(ExportRow.model_validate(first))
        assert denied.value.status == 403
    malformed = post(peer, {**first, "json_pointer": "/private~bad/2"}, EXPORTS, 422)
    assert malformed == {
        "error": {"code": "invalid_evidence", "message": "Verify evidence fields and versions"}
    }
    for override, status in [
        ({"page": 1}, 422),
        ({"coverage": "complete"}, 422),
        ({"csv_record": 3}, 422),
        ({"actor_uid": str(uuid4())}, 403),
        ({"operating_company_uid": str(uuid4())}, 403),
        ({"expected_mapping_version": 99}, 409),
        ({"confirmed": False}, 422),
        ({"transaction": {**first["transaction"], "currency_code": "GBP"}}, 422),
        ({"entry_kind": "refund"}, 422),
        ({"closing_balance": "0"}, 422),
        ({"binding_generation": 10}, 403),
    ]:
        post(peer, {**first, **override}, EXPORTS, status)
    assert bank.movements(account_uid, 0) == [] and history(peer, mapping)["items"] == []
    accepted = post(peer, first, EXPORTS)
    assert accepted["outcome"] == "recorded"
    legacy = post(peer, row(mapping), ROOT)
    assert legacy["contract"] == CONTRACT and legacy["page"] == 1 and "coverage" not in legacy
    assert legacy["outcome"] == "review"
    assert legacy["candidates"][0]["display_name"] == "Card •1234 · JSON row 1"
    assert history(peer, mapping, ROOT)["items"] == [legacy]
    assert history(peer, mapping)["items"] == [accepted]
    assert before == (counts(bank.store), bindings(bank))


def test_booking_overlap_across_export_statement_and_feed(peer, uploaded):
    _, _, bank, _, existing, *_ = peer
    account, row = uploaded
    account["bank_account_uid"] = str(existing["bank_account_uid"])
    mapping = post(peer, account, ROOT + "accounts/")
    account_uid = UUID(mapping["bank_account_uid"])
    before = counts(bank.store), bindings(bank)
    key = digest("bank booking")
    first = post(peer, export(row, mapping, "json", booking_digest=key), EXPORTS)
    old = post(peer, row(mapping, booking_digest=key))
    duplicate = post(peer, export(row, mapping, booking_digest=key), EXPORTS)
    feed = booked(peer, identity=key, day="2026-12-01", amount="-30")
    linked = post(peer, feed, FIN + "/bank-movements/register/")
    assert {r["movement_uid"] for r in (first, old, duplicate, linked)} == {first["movement_uid"]}
    assert (
        old["outcome"] == duplicate["outcome"] == "linked"
        and linked["outcome"] == "already_registered"
    )
    later = booked(peer, identity=digest("feed-first"), day="2026-12-01", amount="-20")
    recorded = post(peer, later, FIN + "/bank-movements/register/")
    tx = {**row(mapping)["transaction"], "signed_amount": "-20.00"}
    seen = post(
        peer,
        export(row, mapping, "json", 2, booking_digest=digest("feed-first"), transaction=tx),
        EXPORTS,
    )
    assert seen["outcome"] == "linked" and seen["movement_uid"] == recorded["movement_uid"]
    conflicting = export(row, mapping, ordinal=2, booking_digest=key, entry_kind="debit")
    assert post(peer, conflicting, EXPORTS, 409)["error"]["code"] == "correction_review"
    assert len(bank.movements(account_uid, 0)) == 2 and before == (
        counts(bank.store),
        bindings(bank),
    )


def test_export_signs_and_reversal_preserve_account(peer, uploaded):
    _, _, bank, *_ = peer
    account, row = uploaded
    mapping = post(peer, account, ROOT + "accounts/")
    account_uid = UUID(mapping["bank_account_uid"])
    before = counts(bank.store), bindings(bank)
    original = bank.account(account_uid)
    receipt_ids = set()
    for ordinal, (entry, amount) in enumerate(
        (("purchase", "-50.00"), ("repayment", "10.00"), ("refund", "5.00"), ("reversal", "50.00")),
        1,
    ):
        tx = row(mapping, ordinal, entry, amount)["transaction"]
        if entry == "reversal":
            tx["correction"] = "reversal"
        command = export(row, mapping, "json", ordinal, entry_kind=entry, transaction=tx)
        got = post(peer, command, EXPORTS)
        assert got["outcome"] == "recorded" and got["entry_kind"] == entry
        assert got["signed_amount"] == amount and got["coverage"] == "partial"
        receipt_ids.add(got["receipt_uid"])
    movements = bank.movements(account_uid, 0)
    assert len(movements) == len(receipt_ids) == 4
    assert sum(Decimal(m["signed_amount"]) for m in movements) == Decimal("15.00")
    assert [m["state"] for m in movements if m["evidence"]["entry_kind"] == "reversal"] == [
        "reversal_review"
    ]
    assert all(m["payment_uid"] is None for m in movements)
    assert bank.account(account_uid) == {
        **original,
        "intake_version": original["intake_version"] + len(movements),
    }
    assert before == (counts(bank.store), bindings(bank))


def test_bank_export_rejects_repayment_and_preserves_concurrent_retry(peer, uploaded):
    _, _, bank, policy, *_ = peer
    account, row = uploaded
    account["account_kind"] = "bank"
    account["source"]["masked_label"] = "Bank •9876"
    mapping = post(peer, account, ROOT + "accounts/")
    review = Exports(BankCharges(bank.finance, bank.scope, policy, local=True))
    repayment = export(
        row,
        mapping,
        entry_kind="repayment",
        transaction=row(mapping, 1, "repayment", "30.00")["transaction"],
    )
    assert post(peer, repayment, EXPORTS, 409)["error"]["code"] == "account_kind"
    data = export(row, mapping, entry_kind="debit")
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(
                review.admit, ExportRow.model_validate({**data, "request_uid": str(uuid4())})
            )
            for _ in range(2)
        ]
        a, b = [f.result() for f in futures]
    assert a == b and a["outcome"] == "recorded" and a["account_kind"] == "bank"
    assert len(bank.movements(UUID(mapping["bank_account_uid"]), 0)) == 1
