"""Synthetic cross-account bookings using the real local HTTP and SQLite boundary."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select, update
from tests.erp.base.conftest import base_service as base_service
from tests.erp.base.conftest import records as records
from tests.erp.finance.test_bank_charges import FIN, booked, request_body
from tests.erp.finance.test_bank_charges import peer as peer
from tests.erp.finance.test_deliveries import counts
from tests.erp.finance.test_exports import EXPORTS, bindings, export
from tests.erp.finance.test_statements import ROOT, post
from tests.erp.finance.test_statements import uploaded as uploaded

from src.erp.finance.bank_charges import BankCharges
from src.erp.finance.banking import digest
from src.erp.finance.errors import FinanceError
from src.erp.finance.metatables import AuditEvent, BankAccount, BankMovement, BankMovementSource
from src.erp.finance.recurring import EligibilityQuery, reviewed_eligibility
from src.erp.finance.service import Service
from src.erp.finance.transfer_contracts import ConfirmTransfer, TransferStatusQuery
from src.erp.finance.transfer_protection import transfer_status
from src.erp.finance.transfers import CardRepayments

TRANSFER = FIN + "/card-repayments/"
MOVEMENTS = FIN + "/bank-movements/"


def seed(peer, uploaded):
    account, row = uploaded
    card = post(peer, account, ROOT + "accounts/")
    tx = row(card, 1, "repayment", "50.00")["transaction"]
    payment = export(row, card, "json", entry_kind="repayment", transaction=tx)
    credit = post(peer, payment, EXPORTS)
    first = booked(peer, day="2026-11-30", amount="-50.00")
    debit = post(peer, first, MOVEMENTS + "register/")
    second = booked(peer, day="2026-11-30", amount="-50.00")
    second["duplicate_resolution"] = {
        "mode": "register_distinct",
        "reason": "Compared two separate statement entries",
    }
    alternative = post(peer, second, MOVEMENTS + "register/")
    return (
        debit["movement_uid"],
        credit["movement_uid"],
        alternative["movement_uid"],
        first,
        payment,
    )


def view(peer, key):
    return request_body(peer[0].get(MOVEMENTS + key + "/card-repayment/"))


def command(debit, credit, dv=1, cv=1):
    return dict(
        request_uid=str(uuid4()),
        debit_uid=debit,
        repayment_uid=credit,
        expected_debit_version=dv,
        expected_repayment_version=cv,
        reason="Compared the two booked entries",
    )


def reverse(result):
    return dict(
        request_uid=str(uuid4()),
        expected_version=result["version"],
        expected_debit_version=result["debit"]["version"],
        expected_repayment_version=result["repayment"]["version"],
        reason="Selected the wrong debit",
    )


def test_confirm_from_provider_and_card_recover_undo_and_relink(peer, uploaded):
    client, _, bank, *_ = peer
    debit, credit, other, first, payment = seed(peer, uploaded)
    before = counts(bank.store), bindings(bank)
    assert view(peer, debit)["candidates"][0]["movement_uid"] == credit
    opened = view(peer, credit)
    assert opened["actions"] == ["confirm"] and opened["transfer"] is None
    assert {leg["movement_uid"] for leg in opened["candidates"]} == {debit, other}
    assert {leg["source_label"] for leg in opened["candidates"]} == {
        "Bank feed · Booking 1",
        "Bank feed · Booking 2",
    }
    data = command(debit, credit)
    result = post(peer, data, TRANSFER, direct=True)
    assert result["status"] == "confirmed" and result["version"] == 1
    assert result["debit"]["state"] == result["repayment"]["state"] == "internal_transfer"
    assert result["debit"]["version"] == result["repayment"]["version"] == 2
    assert post(peer, data, TRANSFER, direct=True) == result
    for key in (credit, debit):
        page = view(peer, key)
        assert (
            page["transfer"] == result and page["actions"] == ["undo"] and page["candidates"] == []
        )
    assert view(peer, other)["candidates"] == []
    assert post(peer, first, MOVEMENTS + "register/")["movement_uid"] == debit
    assert post(peer, payment, EXPORTS)["movement_uid"] == credit
    undo = reverse(result)
    path = TRANSFER + result["transfer_uid"] + "/undo/"
    undone = post(peer, undo, path, direct=True)
    assert undone["status"] == "undone" and undone["version"] == 2
    assert undone["debit"]["version"] == undone["repayment"]["version"] == 3
    assert undone["debit"]["state"] == undone["repayment"]["state"] == "unmatched"
    assert post(peer, undo, path, direct=True) == undone
    for body, expected in [(data, result), (undo, undone)]:
        assert (
            request_body(client.get(TRANSFER + "operations/" + body["request_uid"] + "/"))
            == expected
        )
    assert (
        post(peer, command(other, credit, 1, 3), TRANSFER, direct=True)["debit"]["movement_uid"]
        == other
    )
    assert len(bank.movements(UUID(result["debit"]["bank_account_uid"]), 0)) == 2
    assert len(bank.movements(UUID(result["repayment"]["bank_account_uid"]), 0)) == 1
    assert before == (counts(bank.store), bindings(bank))


def test_scoped_banking_scheduled_and_manual_exclusion(peer, uploaded, business):
    client, headers, bank, policy, _, _, scope = peer
    debit, credit, _, first, _ = seed(peer, uploaded)
    route = MOVEMENTS + debit + "/reconciliation/"
    query = {"scope": scope.model_dump(mode="json")}
    status_path = route + "transfer-status/"
    worker = BankCharges(bank.finance, bank.scope, policy, local=True, scheduled=True)
    typed = TransferStatusQuery(**query)
    with pytest.raises(FinanceError) as denied:
        transfer_status(worker, UUID(debit), typed)
    assert denied.value.code == "enrollment_required"
    post(peer, query, status_path, 403, direct=True)
    post(peer, query, MOVEMENTS + credit + "/reconciliation/transfer-status/", 404)
    request_body(
        client.put(
            FIN + "/intake/reconciliation-enrollment/",
            headers=headers,
            json={**query, "mode": "automatic"},
        )
    )
    assert transfer_status(worker, UUID(debit), typed).excluded is False
    assert post(peer, query, status_path)["excluded"] is False
    before = counts(bank.store), bindings(bank)
    automatic = {
        **query,
        "expected_movement_version": 1,
        "party_uid": business["party"]["uid"],
        "request_uid": str(uuid4()),
        "automatic": True,
        "payment_choice": {"mode": "create"},
        "allocations": [{"invoice_uid": str(uuid4()), "expected_version": 1, "amount": "50"}],
    }
    # A possible card counterpart is neither proof of a vendor bill nor
    # authority to reserve an ordinary bank debit without a choice.
    assert (
        post(peer, automatic, route + "vendor-payment/", 403)["error"]["code"] == "review_required"
    )
    assert bank.movement(UUID(debit))["version"] == 1
    result = post(peer, command(debit, credit), TRANSFER, direct=True)
    projected = post(peer, query, status_path)
    assert projected == {
        "contract": "finance.card-repayment@v1",
        "movement_uid": debit,
        "movement_version": 2,
        "state": "internal_transfer",
        "excluded": True,
        "reason": "internal_transfer",
    }
    assert transfer_status(worker, UUID(debit), typed).model_dump(mode="json") == projected
    common = {**query, "expected_movement_version": 1}
    with pytest.raises(FinanceError) as eligibility:
        reviewed_eligibility(worker, UUID(debit), EligibilityQuery.model_validate(common))
    assert eligibility.value.code == "transfer_excluded"
    decision = request_body(client.get(MOVEMENTS + debit + "/settlement-decision/"), 409)
    assert decision["error"]["code"] == "transfer_excluded"
    for path, body in (
        ("candidates/", common),
        ("supplier-resolution/", common),
        ("vendor-assignment/", common),
        ("vendor-directory/", {**common, "action": "search", "name": "Example"}),
        ("vendor-payment/", automatic),
    ):
        assert post(peer, body, route + path, 409)["error"]["code"] == "transfer_excluded"
    for key in (debit, credit):
        assert (
            request_body(client.post(MOVEMENTS + key + "/reconciliation/reviews/"), 409)["error"][
                "code"
            ]
            == "transfer_excluded"
        )
        assert (
            post(
                peer,
                {"expected_movement_version": 2},
                MOVEMENTS + key + "/reconciliation/vendor-candidates/",
                409,
                direct=True,
            )["error"]["code"]
            == "transfer_excluded"
        )
    changed = {**first, "request_uid": str(uuid4())}
    replay = post(peer, changed, MOVEMENTS + "register/")
    assert replay["outcome"] == "already_registered" and replay["movement_version"] == 2
    assert replay["movement_uid"] == debit and view(peer, debit)["transfer"] == result
    ambiguous = booked(peer, day="2026-11-30", amount="-50.00")
    assert (
        post(peer, ambiguous, MOVEMENTS + "register/", 409)["error"]["code"]
        == "duplicate_candidate"
    )
    ambiguous["duplicate_resolution"] = {
        "mode": "link_existing",
        "movement_uid": debit,
        "expected_movement_version": 2,
    }
    assert (
        post(peer, ambiguous, MOVEMENTS + "register/", 409)["error"]["code"] == "transfer_excluded"
    )
    post(peer, reverse(result), TRANSFER + result["transfer_uid"] + "/undo/", direct=True)
    assert post(peer, query, status_path)["excluded"] is False
    assert post(peer, common, route + "candidates/", 409)["error"]["code"] == "stale_review"
    assert before == (counts(bank.store), bindings(bank))


def test_direct_person_permissions_recovery_and_versions(peer, uploaded, monkeypatch):
    from api.erp.finance import main

    client, headers, bank, *_ = peer
    debit, credit, other, _, _ = seed(peer, uploaded)
    data = command(debit, credit)
    assert (
        request_body(client.get(MOVEMENTS + credit + "/card-repayment/", headers=headers), 403)[
            "error"
        ]["code"]
        == "person_required"
    )
    post(peer, data, TRANSFER, 403)
    post(peer, {**data, "reason": "   "}, TRANSFER, 422, direct=True)
    post(peer, {**data, "expected_debit_version": True}, TRANSFER, 422, direct=True)
    post(peer, command(credit, debit), TRANSFER, 422, direct=True)
    post(peer, command(other, debit), TRANSFER, 422, direct=True)
    post(peer, command(debit, credit, 2), TRANSFER, 409, direct=True)
    with monkeypatch.context() as patch:
        patch.setattr(main, "actor_and_capabilities", lambda **_: (bank.actor, {"finance.read"}))
        assert view(peer, credit)["actions"] == []
        post(peer, data, TRANSFER, 403, direct=True)
    result = post(peer, data, TRANSFER, direct=True)
    assert (
        post(peer, {**data, "reason": "Changed operation"}, TRANSFER, 409, direct=True)["error"][
            "code"
        ]
        == "request_conflict"
    )
    assert (
        post(peer, command(other, credit, 1, 2), TRANSFER, 409, direct=True)["error"]["code"]
        == "transfer_in_use"
    )
    undo = reverse(result)
    path = TRANSFER + result["transfer_uid"] + "/undo/"
    post(peer, undo, path, 403)
    post(peer, {**undo, "expected_version": 2}, path, 409, direct=True)
    post(peer, {**undo, "expected_repayment_version": 1}, path, 409, direct=True)
    assert (
        request_body(
            client.get(TRANSFER + "operations/" + data["request_uid"] + "/", headers=headers), 403
        )["error"]["code"]
        == "person_required"
    )
    other_actor = Service(bank.store, uuid4(), {"finance.read"}, bank.finance.dependencies)
    viewer = CardRepayments(BankCharges(other_actor, bank.scope, local=True))
    with pytest.raises(FinanceError) as missing:
        viewer.recover(UUID(data["request_uid"]))
    assert missing.value.code == "operation_not_found"
    with pytest.raises(FinanceError) as hidden:
        CardRepayments(BankCharges(bank.finance, uuid4(), local=True)).view(UUID(debit))
    assert hidden.value.status == 404
    assert viewer.view(UUID(credit)).actions == []
    post(peer, undo, path, direct=True)
    post(peer, {**undo, "request_uid": str(uuid4())}, path, 409, direct=True)
    events = bank.store.read(
        select(AuditEvent.action, AuditEvent.record_uid).where(
            AuditEvent.record_uid.in_([UUID(credit), UUID(debit)]),
            AuditEvent.action.in_(["card-repayment", "undo-card-repayment"]),
        )
    )
    assert len(events) == 4


def test_competing_debits_claim_one_repayment(peer, uploaded):
    _, _, bank, *_ = peer
    debit, credit, other, _, _ = seed(peer, uploaded)
    before = counts(bank.store), bindings(bank)

    def submit(key):
        try:
            return CardRepayments(BankCharges(bank.finance, bank.scope, local=True)).decide(
                ConfirmTransfer.model_validate(command(key, credit))
            )
        except FinanceError as exc:
            assert exc.status == 409
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(submit, (debit, other)))
    assert results.count(None) == 1
    chosen = next(x for x in results if x)
    assert view(peer, credit)["transfer"] == chosen.model_dump(mode="json")
    assert sorted(bank.movement(UUID(k))["version"] for k in (debit, other)) == [1, 2]
    assert before == (counts(bank.store), bindings(bank))


def test_invalid_booking_terms_do_not_reserve_or_create_money(peer, uploaded, business, records):
    _, _, bank, *_ = peer
    debit, credit, _, _, _ = seed(peer, uploaded)
    original = bank.movement(UUID(credit))
    account = UUID(original["bank_account_uid"])
    before = counts(bank.store), bindings(bank)

    def replace(model, key, **fields):
        if isinstance(fields.get("booking_date"), str):
            fields["booking_date"] = date.fromisoformat(fields["booking_date"])
        bank.store.write([update(model).where(model.uid == key).values(**fields)])

    for changes in (
        {"state": "expense_settled"},
        {"state": "reconciled"},
        {"signed_amount": "49"},
        {"currency_code": "USD"},
        {"booking_date": date(2026, 12, 15)},
        *(
            {"evidence": {**original["evidence"], **evidence}}
            for evidence in (
                {"entry_kind": "refund"},
                {"entry_kind": "fee"},
                {"entry_kind": "reversal"},
                {"booking_status": "pending"},
                {"correction": "reversal"},
                {"remittance_text": "Annual fee"},
                {"signed_amount": "500.00"},
            )
        ),
    ):
        replace(BankMovement, UUID(credit), **changes)
        try:
            post(peer, command(debit, credit), TRANSFER, 422, direct=True)
        finally:
            replace(BankMovement, UUID(credit), **{field: original[field] for field in changes})
    current = bank.account(account)
    other_company = records(
        "operating-companies",
        {
            "name": "Transfer fixture " + uuid4().hex[:8],
            "party_uid": business["party"]["uid"],
            "currency_uid": business["currency"]["uid"],
        },
    )
    for field, foreign in (("company_uid", UUID(other_company["uid"])), ("currency_uid", uuid4())):
        replace(BankAccount, account, **{field: foreign})
        try:
            post(peer, command(debit, credit), TRANSFER, 422, direct=True)
            assert view(peer, debit)["candidates"] == []
        finally:
            replace(BankAccount, account, **{field: UUID(current[field])})
    assert original == bank.movement(UUID(credit)) and bank.movement(UUID(debit))["version"] == 1
    assert before == (counts(bank.store), bindings(bank))


def test_reviewed_card_export_identifies_prior_feed_without_rebooking(peer, uploaded):
    _, _, bank, _, existing, _, scope = peer
    account, row = uploaded
    account["bank_account_uid"] = str(existing["bank_account_uid"])
    mapping = post(peer, account, ROOT + "accounts/")
    reference = digest("provider credit before upload")
    source = booked(peer, identity=reference, day="2026-12-01", amount="50.00")
    credit = post(peer, source, MOVEMENTS + "register/")["movement_uid"]
    original = bank.movement(UUID(credit))
    path = MOVEMENTS + credit + "/reconciliation/transfer-status/"
    query = {"scope": scope.model_dump(mode="json")}
    assert not post(peer, query, path)["excluded"]
    repayment = row(mapping, 1, "repayment", "50.00", booking_digest=reference)
    receipt = post(peer, repayment)
    assert receipt["outcome"] == "linked" and receipt["movement_uid"] == credit
    assert receipt["movement_version"] == 2
    assert post(peer, query, path)["reason"] == "repayment"
    after = bank.movement(UUID(credit))
    assert after["evidence"] == {**original["evidence"], "entry_kind": "repayment"}
    assert after["evidence_sha256"] == original["evidence_sha256"]
    assert len(bank.movements(UUID(mapping["bank_account_uid"]), 0)) == 1
    assert (
        len(
            bank.store.read(
                select(BankMovementSource.uid).where(
                    BankMovementSource.movement_uid == UUID(credit)
                )
            )
        )
        == 2
    )
    assert post(peer, repayment) == receipt
    assert post(peer, query, path)["movement_version"] == 2
