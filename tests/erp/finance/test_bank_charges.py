"""Exercise the Banking peer contract over the local Finance HTTP surface."""

import json
from decimal import Decimal
from uuid import UUID, uuid4, uuid5

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, update

from api.erp.finance import banking_routes
from api.erp.finance.local import create_app
from src.erp.finance.bank_charges import BankCharges
from src.erp.finance.banking import Banking, change_fence, digest
from src.erp.finance.banking_contracts import (
    BankChargeScope,
    FenceChange,
    SourceAccount,
    Transaction,
)
from src.erp.finance.errors import FinanceError
from src.erp.finance.metatables import (
    Allocation,
    AuditEvent,
    BankAccount,
    BankGrantFence,
    BankIntakeOperation,
    BankMovement,
    BankMovementSource,
    BankSourceAccountMap,
    Payment,
)
from src.erp.modules import MODULES
from src.erp.user_preferences.integrations import LOCAL_TOKEN_HEADER
from src.erp.user_preferences.service import Service as Settings
from src.erp.user_preferences.store import configured_store

FIN = "/api/finance/v1"
BINDING = "banking.finance.bank-reconciliation"


@pytest.fixture
def peer(business, monkeypatch, request):
    from types import SimpleNamespace

    finance = business["service"]
    source_uid = finance.store.data_source_uid
    scope, installation, release, source, connection = (uuid4() for _ in range(5))
    token = "local-fixture-" + uuid4().hex
    monkeypatch.setenv("ERP_USER_PREFERENCES_DATA_SOURCE_UID", source_uid)
    monkeypatch.setenv("ERP_USER_PREFERENCES_LOCAL_SCOPE_UID", str(scope))
    active = getattr(request, "param", ("finance",))
    monkeypatch.setenv("ERP_USER_PREFERENCES_PROVISIONED_MODULES", ",".join(("base", *active)))
    monkeypatch.setenv(
        "ERP_CONNECTOR_LOCAL_TARGETS",
        json.dumps({str(release): {"origin": "http://127.0.0.1:29381", "token": token}}),
    )
    settings = Settings(configured_store(local=True), scope, finance.actor_uid, can_manage=True)
    version = settings.seed(active, MODULES.keys())["version"]
    binding = SimpleNamespace(
        key=BINDING,
        workflow_key="finance.bank-reconciliation",
        installation_uid=installation,
        generation=1,
        release_uid=release,
        admin_only=False,
    )
    policy = {"version": version, "connector_binding": binding}
    # Keep real HTTP identity, token checks and active module transaction fences.
    # The fixture supplies the approved Banking release instead of registering
    # a separate build and site for every accounting case.
    monkeypatch.setattr(banking_routes, "require_integration", lambda *_args, **_kw: policy)
    bank = Banking(finance, scope, local=True)
    company = business["company"]
    mapping = bank.save_source_mapping(
        SourceAccount(
            uid=source,
            company_uid=company["uid"],
            adapter_key="fixture",
            masked_label="Fixture EUR •1234",
            currency_code="EUR",
            account_fingerprint="a" * 64,
        ),
        installation,
        None,
    )
    fence = FenceChange(
        binding=BINDING,
        action="open",
        actor_uid=finance.actor_uid,
        connection_uid=connection,
        installation_uid=installation,
        source_account_uid=source,
        generation=1,
        binding_generation=1,
        operation_uid=uuid4(),
    )
    change_fence(finance.store, scope, fence, guards=(), local=True)
    charge_scope = BankChargeScope(
        binding=BINDING,
        installation_uid=installation,
        connection_uid=connection,
        source_account_uid=source,
        binding_generation=1,
        grant_generation=1,
    )
    try:
        with TestClient(
            create_app(),
            base_url="http://localhost",
            client=("127.0.0.1", 49092),
        ) as erp:
            yield erp, {LOCAL_TOKEN_HEADER: token}, bank, policy, mapping, fence, charge_scope
    finally:
        from src.erp.user_preferences.metatables import MODELS as POLICY_MODELS

        account = UUID(str(mapping["bank_account_uid"]))
        finance.store.write(
            [
                delete(AuditEvent).where(
                    AuditEvent.resource == "bank-movements",
                    (AuditEvent.record_uid == mapping["mapping_uid"])
                    | AuditEvent.record_uid.in_(
                        select(BankMovement.uid).where(BankMovement.bank_account_uid == account)
                    ),
                ),
                delete(AuditEvent).where(
                    AuditEvent.resource == "bank-accounts", AuditEvent.record_uid == account,
                ),
                delete(BankIntakeOperation).where(BankIntakeOperation.environment_uid == scope),
                delete(BankMovementSource).where(BankMovementSource.environment_uid == scope),
                delete(BankMovement).where(BankMovement.bank_account_uid == account),
                delete(BankGrantFence).where(BankGrantFence.environment_uid == scope),
                delete(BankSourceAccountMap).where(BankSourceAccountMap.environment_uid == scope),
                delete(BankAccount).where(BankAccount.uid == account),
            ]
        )
        settings.store.write([
            delete(model.__table__).where(model.environment_uid == scope)
            for model in reversed(POLICY_MODELS)
        ])


def request_body(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


def booked(peer, *, identity=None, amount="-24.00", day="2026-11-20"):
    _, _, bank, _, mapping, fence, _ = peer
    transaction = Transaction(
        booking_status="booked",
        booking_date=day,
        signed_amount=amount,
        currency_code="EUR",
        structured_reference="OA-123",
        counterparty_name="OPEN-AI",
    ).model_dump(mode="json")
    account = bank.account(mapping["bank_account_uid"])
    return {
        "request_uid": str(uuid4()),
        "binding": BINDING,
        "expected_mapping_version": mapping["version"],
        "evidence": {
            "connection_uid": str(fence.connection_uid),
            "installation_uid": str(fence.installation_uid),
            "generation": fence.generation,
            "binding_generation": fence.binding_generation,
            "actor_uid": str(fence.actor_uid),
            "source_account_uid": str(fence.source_account_uid),
            "operating_company_uid": account["company_uid"],
            "adapter_key": "fixture",
            "source_identity": {
                "kind": "provider_transaction",
                "digest": identity or digest(str(uuid4())),
            },
            "evidence_sha256": digest(transaction),
            "transaction": transaction,
        },
    }


def test_register_booked_credit_records_one_movement_without_a_party_or_payment(peer):
    erp, headers, bank, _, mapping, _, charge_scope = peer
    root = FIN + "/bank-movements/"
    command = booked(peer, amount="24.00")
    registered = request_body(erp.post(root + "register/", json=command, headers=headers))
    assert registered["outcome"] == "registered"
    assert request_body(erp.post(root + "register/", json=command, headers=headers)) == registered
    repeated = request_body(
        erp.post(
            root + "register/",
            json={**command, "request_uid": str(uuid4())},
            headers=headers,
        )
    )
    assert repeated == {**registered, "outcome": "already_registered"}
    [movement] = request_body(
        erp.get(root, params={"bank_account_uid": mapping["bank_account_uid"]})
    )["items"]
    assert movement["uid"] == registered["movement_uid"]
    assert Decimal(movement["signed_amount"]) == Decimal("24.00")
    assert movement["party_uid"] is None and movement["payment_uid"] is None
    assert (
        len(
            bank.store.read(
                select(BankMovementSource.uid).where(
                    BankMovementSource.movement_uid == UUID(movement["uid"])
                )
            )
        )
        == 1
    )
    route = root + movement["uid"] + "/reconciliation/candidates/"
    response = erp.post(
        route,
        headers=headers,
        json={
            "scope": charge_scope.model_dump(mode="json"),
            "expected_movement_version": movement["version"],
        },
    )
    assert request_body(response, 422)["error"]["code"] == "invalid_bank_charge"


def legacy_assignment(bank, movement_uid, party_uid):
    # Recreate an already assigned historical booking. New unverified
    # descriptors cannot create or assign a supplier through this peer.
    bank.store.write([update(BankMovement).where(BankMovement.uid == UUID(str(movement_uid)))
                      .values(party_uid=UUID(party_uid), version=2)])


@pytest.mark.parametrize("existing", [False, True])
def test_erp_person_can_settle_saved_vendor_debit_and_replay(peer, business, existing):
    erp, headers, bank, _, _, fence, charge_scope = peer
    root = FIN + "/bank-movements/"
    movement = request_body(erp.post(root + "register/", json=booked(peer), headers=headers))
    path = root + movement["movement_uid"] + "/reconciliation/"
    bill = business["new"](
        kind="vendor",
        lines=[{"description": "Fixture subscription", "quantity": "1", "unit_price": "24.00"}],
    )
    bill = bank.finance.transition("invoices", bill["uid"], "post", bill["version"])
    choice = {"mode": "create"}
    if existing:
        # A reviewed vendor can correct a connector assignment before linking a payment.
        legacy_assignment(bank, movement["movement_uid"], business["company"]["party_uid"])
        movement = request_body(erp.post(path + "vendor-assignment/", headers=headers, json={
            "scope": charge_scope.model_dump(mode="json"), "expected_movement_version": 2}))
        payment = business["new"]("payments", kind="vendor", amount="24.00")
        payment = bank.finance.transition("payments", payment["uid"], "post", payment["version"])
        choice = {
            "mode": "use_existing",
            "payment_uid": payment["uid"],
            "expected_payment_version": payment["version"],
        }
    query = {
        "expected_movement_version": movement["movement_version"],
        "party_uid": business["party"]["uid"],
    }

    # Saved Finance movements remain available after the Banking consent closes.
    change_fence(
        bank.store,
        bank.scope,
        fence.model_copy(update={"action": "close", "operation_uid": uuid4()}),
        guards=(),
        local=True,
    )
    candidates = request_body(erp.post(path + "vendor-candidates/", json=query))
    assert candidates["candidate_bills"][0]["invoice_uid"] == bill["uid"]
    if existing:
        assert candidates["candidate_payments"][0]["payment_uid"] == choice["payment_uid"]
    command = {
        **query,
        "request_uid": str(uuid4()),
        "payment_choice": choice,
        "allocations": [
            {"invoice_uid": bill["uid"], "expected_version": bill["version"], "amount": "24.00"}
        ],
    }
    settled = request_body(erp.post(path + "vendor-settlement/", json=command))
    if existing:
        assert settled["payment_uid"] == choice["payment_uid"]
    else:
        business["documents"].append(("payments", UUID(settled["payment_uid"])))
    assert settled["unallocated_amount"] == "0.00"
    assert request_body(erp.post(path + "vendor-settlement/", json=command)) == settled
    history = f"{FIN}/intake/operations/{command['request_uid']}/"
    assert request_body(erp.get(history)) == settled
    assert bank.finance.get("invoices", bill["uid"])["remaining"] == "0.00"
    assert bank.movement(UUID(movement["movement_uid"]))["state"] == "reconciled"


def test_banking_vendor_bridge_preserves_legacy_replay_and_rejects_unverified_creation(peer, business):
    from src.erp.base.service import Service as Directory
    from src.erp.finance.banking_contracts import BankChargeVendorDirectory
    from src.erp.finance.dependencies import Dependencies
    from src.erp.finance.service import Service as Finance

    erp, headers, bank, policy, _, fence, charge_scope = peer
    root = FIN + "/bank-movements/"
    movement = request_body(erp.post(root + "register/", json=booked(peer), headers=headers))
    path = root + movement["movement_uid"] + "/reconciliation/"
    query = {
        "scope": charge_scope.model_dump(mode="json"),
        "expected_movement_version": movement["movement_version"],
    }
    new_party = {
        **query,
        "action": "create",
        "name": "Fixture vendor " + uuid4().hex,
        "request_uid": str(uuid4()),
    }
    assert erp.post(path + "vendor-directory/", json=new_party).status_code == 403
    denied = erp.post(path + "vendor-directory/", headers=headers, json=new_party)
    assert request_body(denied, 409)["error"]["code"] == "supplier_unverified"
    directory = business["base"]
    historical = uuid5(bank.scope, f"banking-vendor:{new_party['request_uid']}")
    steps, key = directory.plan_save("parties", {"kind": "organization", "name": new_party["name"]},
                                     create_uid=historical)
    directory.record_result("parties", key, steps)
    party = request_body(erp.post(path + "vendor-directory/", headers=headers, json=new_party))
    business["import_parties"].append(UUID(party["uid"]))
    assert (
        request_body(erp.post(path + "vendor-directory/", headers=headers, json=new_party)) == party
    )
    second_actor, second_connection = uuid4(), uuid4()
    change_fence(
        bank.store,
        bank.scope,
        fence.model_copy(
            update={
                "actor_uid": second_actor,
                "connection_uid": second_connection,
                "operation_uid": uuid4(),
            }
        ),
        guards=(),
        local=True,
    )
    directory = Directory(business["base"].store, second_actor, {"base.read", "base.write"})
    finance = Finance(
        bank.store, second_actor, {"finance.read", "finance.write"}, Dependencies(directory)
    )
    second_owner = BankCharges(finance, bank.scope, policy, local=True)
    second_scope = charge_scope.model_copy(update={"connection_uid": second_connection})
    replay = BankChargeVendorDirectory.model_validate({**new_party, "scope": second_scope})
    assert (
        second_owner.vendor_directory(UUID(movement["movement_uid"]), replay)["uid"] == party["uid"]
    )
    search = request_body(
        erp.post(
            path + "vendor-directory/",
            headers=headers,
            json={**query, "action": "search", "name": party["name"]},
        )
    )
    assert [row["uid"] for row in search["items"]] == [party["uid"]]
    denied = erp.post(path + "vendor-assignment/", headers=headers, json={**query, "party_uid": party["uid"]})
    assert request_body(denied, 409)["error"]["code"] == "supplier_unverified"
    legacy_assignment(bank, movement["movement_uid"], party["uid"])
    assigned = request_body(
        erp.post(
            path + "vendor-assignment/", headers=headers, json={**query, "party_uid": party["uid"]}
        )
    )
    assert assigned["party_uid"] == party["uid"] and assigned["movement_version"] == 2
    assert (
        request_body(
            erp.post(
                path + "vendor-assignment/",
                headers=headers,
                json={**query, "party_uid": business["party"]["uid"]},
            )
        )
        == assigned
    )
    assert (
        request_body(erp.post(path + "vendor-assignment/", headers=headers, json=query)) == assigned
    )


@pytest.mark.parametrize("merge_supplier", [False, True])
def test_booked_charge_recovery_and_vendor_allocation(peer, business, merge_supplier):
    erp, headers, bank, policy, mapping, fence, charge_scope = peer
    scope = charge_scope.model_dump(mode="json")
    assert "bank_charge_contract" not in request_body(erp.get(FIN + "/intake/"))
    discovery = request_body(
        erp.get(
            FIN + "/intake/",
            headers=headers,
            params={
                "binding": BINDING,
                "source_account_uid": scope["source_account_uid"],
            },
        )
    )
    assert discovery["bank_charge_contract"] == "erp.finance.bank-charges@v1"
    assert discovery["bank_account_uid"] == str(mapping["bank_account_uid"])
    assert discovery["mapping_version"] == mapping["version"]
    registration = booked(peer)
    root = FIN + "/bank-movements/"
    assert erp.post(root + "register/", json=registration).status_code == 403
    registered = request_body(erp.post(root + "register/", json=registration, headers=headers))
    movement = UUID(registered["movement_uid"])
    assert registered["outcome"] == "registered"
    assert bank.movement(movement)["payment_uid"] is None
    history = FIN + f"/intake/operations/{registration['request_uid']}/?binding={BINDING}"
    assert request_body(erp.get(history, headers=headers)) == registered
    assert (
        request_body(erp.post(root + "register/", json=registration, headers=headers)) == registered
    )
    repeated = request_body(
        erp.post(
            root + "register/",
            json={**registration, "request_uid": str(uuid4())},
            headers=headers,
        )
    )
    assert repeated == {**registered, "outcome": "already_registered"}
    assert (
        len(
            bank.store.read(
                select(BankMovementSource.uid).where(BankMovementSource.movement_uid == movement)
            )
        )
        == 1
    )
    posting = root + str(movement) + "/reconciliation/"
    party = business["party"]["uid"]
    query = {"scope": scope, "expected_movement_version": 1, "party_uid": party}
    assert (
        request_body(erp.post(posting + "candidates/", json=query, headers=headers))[
            "candidate_bills"
        ]
        == []
    )

    bill = business["new"](
        kind="vendor",
        name="OA-123",
        due_date=None,
        lines=[
            {"description": "Fixture subscription", "quantity": "1", "unit_price": "24.00"},
        ],
    )
    bill = bank.finance.transition("invoices", bill["uid"], "post", bill["version"])
    if merge_supplier:
        party = business["merge_supplier"]()["uid"]
        query["party_uid"] = party
    [candidate] = request_body(erp.post(posting + "candidates/", json=query, headers=headers))[
        "candidate_bills"
    ]
    assert candidate["supplier_reference"] == "OA-123" and candidate["remaining"] == "24.00"
    assert candidate["due_date"] is None
    settlement = {
        **query,
        "request_uid": str(uuid4()),
        "payment_choice": {"mode": "create"},
        "allocations": [
            {
                "invoice_uid": candidate["invoice_uid"],
                "expected_version": candidate["version"],
                "amount": "24.00",
            }
        ],
    }
    for invalid in (
        {**settlement["allocations"][0], "expected_version": 1},
        {**settlement["allocations"][0], "amount": "25.00"},
    ):
        stale = request_body(
            erp.post(
                posting + "vendor-payment/",
                json={**settlement, "allocations": [invalid]},
                headers=headers,
            ),
            409,
        )
        assert stale["error"]["code"] == "stale_review"
        assert stale["error"]["movement_uid"] == str(movement)
        assert bank.movement(movement)["payment_uid"] is None
        assert bank.finance.get("invoices", bill["uid"])["remaining"] == "24.00"
        assert not bank.store.read(select(Payment.uid).where(Payment.party_uid == UUID(party)))
    settled = request_body(erp.post(posting + "vendor-payment/", json=settlement, headers=headers))
    payment = UUID(settled["payment_uid"])
    business["documents"].append(("payments", payment))
    assert settled["unallocated_amount"] == "0.00"
    assert bank.finance.get("invoices", bill["uid"])["remaining"] == "0.00"
    assert bank.finance.get("invoices", bill["uid"])["party_name"] == bill["party_name"]
    assert bank.finance.get("payments", payment)["kind"] == "vendor"
    assert (
        request_body(
            erp.get(
                FIN + f"/intake/operations/{settlement['request_uid']}/?binding={BINDING}",
                headers=headers,
            )
        )
        == settled
    )
    assert (
        request_body(erp.post(posting + "vendor-payment/", json=settlement, headers=headers))
        == settled
    )
    mismatch = request_body(
        erp.post(
            posting + "vendor-payment/",
            json={
                **settlement,
                "allocations": [{**settlement["allocations"][0], "amount": "23.00"}],
            },
            headers=headers,
        ),
        409,
    )
    assert mismatch["error"]["code"] == "request_conflict"
    latest = request_body(
        erp.post(
            posting + "candidates/",
            json={**query, "expected_movement_version": 2},
            headers=headers,
        )
    )
    [linked] = latest["candidate_payments"]
    assert linked["remaining"] == "0.00"
    assert linked["applied_allocations"][0]["allocation_uid"] == settled["allocation_uids"][0]
    assert (
        len(bank.store.read(select(Allocation.uid).where(Allocation.payment_uid == payment))) == 1
    )

    start = policy["connector_binding"].installation_uid
    policy["connector_binding"].installation_uid = uuid4()
    assert erp.get(history, headers=headers).status_code == 404
    policy["connector_binding"].installation_uid = start
    change_fence(
        bank.store, bank.scope, fence.model_copy(update={"action": "close"}), guards=(), local=True
    )
    assert erp.post(root + "register/", json=registration, headers=headers).status_code == 403
    assert (
        erp.post(posting + "vendor-payment/", json=settlement, headers=headers).status_code == 403
    )


def test_duplicate_correction_and_schedule_enrollment(peer):
    from src.erp.finance.banking_contracts import RegisterBankCharge

    erp, headers, bank, policy, mapping, _, charge_scope = peer
    path = FIN + "/bank-movements/register/"
    first = booked(peer)
    command = RegisterBankCharge.model_validate(first)
    scheduled = BankCharges(bank.finance, bank.scope, policy, local=True, scheduled=True)
    with pytest.raises(FinanceError, match="scheduled reconciliation authority"):
        scheduled.register(command)
    request_body(
        erp.put(
            FIN + "/intake/reconciliation-enrollment/",
            headers=headers,
            json={
                "scope": charge_scope.model_dump(mode="json"),
                "mode": "register",
            },
        )
    )
    result = scheduled.register(command)
    movement = result["movement_uid"]
    assert str(result["bank_account_uid"]) == str(mapping["bank_account_uid"])
    identity = first["evidence"]["source_identity"]["digest"]
    corrected = request_body(
        erp.post(path, headers=headers, json=booked(peer, identity=identity, amount="-25")), 409
    )
    assert corrected["error"]["code"] == "correction_review"
    assert corrected["error"]["movement_uid"] == movement
    repeat = booked(peer)
    duplicate = request_body(erp.post(path, json=repeat, headers=headers), 409)
    assert duplicate["error"]["code"] == "duplicate_candidate"
    assert duplicate["error"]["candidates"] == [{"movement_uid": movement, "movement_version": 1}]
    resolution = {"mode": "link_existing", "movement_uid": movement, "expected_movement_version": 1}
    with pytest.raises(FinanceError, match="person must confirm"):
        scheduled.register(
            RegisterBankCharge.model_validate({**repeat, "duplicate_resolution": resolution})
        )
    linked = request_body(
        erp.post(path, headers=headers, json={**repeat, "duplicate_resolution": resolution})
    )
    assert linked["movement_uid"] == movement
    assert list(
        bank.store.read(
            select(BankMovement.uid).where(
                BankMovement.bank_account_uid == mapping["bank_account_uid"]
            )
        )
    ) == [{"uid": movement}]
    request_body(
        erp.put(
            FIN + "/intake/reconciliation-enrollment/",
            headers=headers,
            json={
                "scope": charge_scope.model_dump(mode="json"),
                "mode": "disabled",
            },
        )
    )
    with pytest.raises(FinanceError, match="scheduled reconciliation authority"):
        scheduled.register(command)


def test_candidates_cursor_and_reuse_posted_payment(peer, business):
    erp, headers, bank, _, _, _, charge_scope = peer
    scope = charge_scope.model_dump(mode="json")
    root = FIN + "/bank-movements/"
    movement = request_body(erp.post(root + "register/", json=booked(peer), headers=headers))
    path = root + movement["movement_uid"] + "/reconciliation/"
    party = business["party"]["uid"]
    bills = [
        business["new"](
            kind="vendor",
            lines=[
                {"description": "Fixture subscription", "quantity": "1", "unit_price": "24"},
            ],
        )
        for _ in range(3)
    ]
    bills = [
        bank.finance.transition("invoices", bill["uid"], "post", bill["version"]) for bill in bills
    ]
    params = {"scope": scope, "expected_movement_version": 1, "party_uid": party, "limit": 1}
    first = request_body(erp.post(path + "candidates/", json=params, headers=headers))
    cursor = first["next_cursor"]
    assert cursor and len(first["candidate_bills"]) == 1
    assert (
        erp.post(
            path + "candidates/", json={**params, "limit": 2, "cursor": cursor}, headers=headers
        ).status_code
        == 422
    )
    second = request_body(
        erp.post(path + "candidates/", json={**params, "cursor": cursor}, headers=headers)
    )
    assert first["candidate_bills"][0]["invoice_uid"] != second["candidate_bills"][0]["invoice_uid"]

    payment = business["new"]("payments", kind="vendor", amount="24", external_reference="OA-123")
    payment = bank.finance.transition("payments", payment["uid"], "post", payment["version"])
    allocation = bank.finance.allocate(
        {
            "invoice_uid": bills[0]["uid"],
            "payment_uid": payment["uid"],
            "expected_invoice_version": bills[0]["version"],
            "expected_payment_version": payment["version"],
            "request_uid": uuid4(),
            "amount": "24",
        }
    )
    choice = {
        "mode": "use_existing",
        "payment_uid": payment["uid"],
        "expected_payment_version": allocation["payment"]["version"],
    }
    result = request_body(
        erp.post(
            path + "vendor-payment/",
            headers=headers,
            json={
                "scope": scope,
                "expected_movement_version": 1,
                "party_uid": party,
                "request_uid": str(uuid4()),
                "payment_choice": choice,
                "allocations": [],
            },
        )
    )
    assert result["payment_uid"] == payment["uid"]
    assert result["payment_version"] == choice["expected_payment_version"]
    assert result["allocation_uids"] == []
    assert result["unallocated_amount"] == "0.00"
    linked = request_body(
        erp.post(
            path + "candidates/",
            headers=headers,
            json={**params, "expected_movement_version": result["movement_version"]},
        )
    )["candidate_payments"][0]
    assert linked["payment_uid"] == payment["uid"]
    assert linked["applied_allocations"][0]["allocation_uid"] == str(allocation["allocation_uid"])


def test_scheduled_settlement_requires_enrollment_and_exact_bill(peer, business):
    from src.erp.finance.banking_contracts import (
        BankChargeVendorAssignment,
        BankChargeVendorDirectory,
        RegisterBankCharge,
        SettleBankCharge,
    )

    erp, headers, bank, policy, _, _, charge_scope = peer
    scope = charge_scope.model_dump(mode="json")
    enrollment = FIN + "/intake/reconciliation-enrollment/"
    request_body(erp.put(enrollment, headers=headers, json={"scope": scope, "mode": "register"}))
    scheduled = BankCharges(bank.finance, bank.scope, policy, local=True, scheduled=True)
    movement = UUID(
        scheduled.register(RegisterBankCharge.model_validate(booked(peer)))["movement_uid"]
    )
    common = {
        "scope": scope,
        "expected_movement_version": 1,
        "party_uid": business["party"]["uid"],
        "request_uid": str(uuid4()),
        "payment_choice": {"mode": "create"},
    }

    def settlement(name):
        bill = business["new"](
            kind="vendor",
            name=name,
            lines=[
                {"description": "Fixture subscription", "quantity": "1", "unit_price": "24"},
            ],
        )
        bill = bank.finance.transition("invoices", bill["uid"], "post", bill["version"])
        return SettleBankCharge.model_validate(
            {
                **common,
                "allocations": [
                    {
                        "invoice_uid": bill["uid"],
                        "expected_version": bill["version"],
                        "amount": "24",
                    }
                ],
            }
        )

    command = settlement("OA-123")
    with pytest.raises(FinanceError, match="scheduled reconciliation authority"):
        scheduled.settle(movement, command)
    assignment = BankChargeVendorAssignment(
        scope=charge_scope, expected_movement_version=1, party_uid=business["party"]["uid"]
    )
    lookup = BankChargeVendorDirectory(
        scope=charge_scope,
        expected_movement_version=1,
        action="get",
        party_uid=business["party"]["uid"],
    )
    with pytest.raises(FinanceError, match="scheduled reconciliation authority"):
        scheduled.vendor_assignment(movement, assignment)
    with pytest.raises(FinanceError, match="scheduled reconciliation authority"):
        scheduled.vendor_directory(movement, lookup)
    request_body(erp.put(enrollment, headers=headers, json={"scope": scope, "mode": "automatic"}))
    assert scheduled.vendor_directory(movement, lookup)["uid"] == business["party"]["uid"]
    with pytest.raises(FinanceError) as denied:
        scheduled.settle(movement, command)
    assert denied.value.code == "review_required" and denied.value.details["reason"] == "unassigned"
    legacy_assignment(bank, movement, business["party"]["uid"])
    interactive = BankCharges(bank.finance, bank.scope, policy, local=True)
    for client, name in [(scheduled, "UNRELATED"), (interactive, "ALSO-UNRELATED")]:
        with pytest.raises(FinanceError) as mismatch:
            client.settle(movement, settlement(name).model_copy(update={
                "automatic": True, "expected_movement_version": 2}))
        assert mismatch.value.code == "stale_review"
    assert bank.movement(movement)["payment_uid"] is None
    assigned = scheduled.vendor_assignment(movement, assignment)
    command = command.model_copy(update={"expected_movement_version": assigned["movement_version"]})
    result = scheduled.settle(movement, command)
    business["documents"].append(("payments", UUID(result["payment_uid"])))
    assert result["unallocated_amount"] == "0.00"
    assert scheduled.settle(movement, command) == result
    request_body(erp.put(enrollment, headers=headers, json={"scope": scope, "mode": "disabled"}))
    with pytest.raises(FinanceError, match="scheduled reconciliation authority"):
        scheduled.vendor_directory(movement, lookup)
    with pytest.raises(FinanceError, match="scheduled reconciliation authority"):
        scheduled.vendor_assignment(movement, assignment)
    with pytest.raises(FinanceError, match="scheduled reconciliation authority"):
        scheduled.settle(movement, command)
