from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from api.erp.base.local import create_app
from api.erp.base.main import PREFIX
from src.erp.base.metatables import AuditEvent, Party
from src.erp.base.person_emails import EMAIL_CONFLICT
from src.erp.base.schemas import PersonEmailReassignmentInput
from src.erp.base.service import BaseError, Service


def person(name, *emails):
    return {"name": name, "kind": "person", "emails": list(emails)}


def test_exact_casefold_lookup_and_save_conflict_through_local_api(base_service, records):
    token = uuid4().hex
    address = f"Straße-{token}@example.org"
    variant = f" STRASSE-{token.upper()}@EXAMPLE.ORG "
    other = f"another-{token}@example.org"
    owner = records("parties", person("Email owner", address, other))
    neighbor = records("parties", person("Different person"))
    records("parties", {**person("Company using a shared inbox", address), "kind": "organization"})
    with TestClient(
        create_app(), base_url="http://127.0.0.1", client=("127.0.0.1", 49000)
    ) as client:
        lookup = client.get(f"{PREFIX}/people/by-email/", params={"email": variant})
        assert lookup.status_code == 200 and lookup.json()["uid"] == owner["uid"]
        second = client.get(f"{PREFIX}/people/by-email/", params={"email": other})
        assert second.json()["uid"] == owner["uid"]
        search = client.get(
            f"{PREFIX}/parties/", params={"kind": "person", "search": variant}
        ).json()
        assert [row["uid"] for row in search["items"]] == [owner["uid"]]
        assert (
            client.get(
                f"{PREFIX}/people/by-email/", params={"email": f"strass-{token}@example.org"}
            ).status_code
            == 404
        )
        duplicate = client.post(f"{PREFIX}/parties/", json=person("Second owner", variant))
        assert duplicate.status_code == 409 and duplicate.json()["error"]["code"] == EMAIL_CONFLICT
        assert "Use the existing person" in duplicate.json()["error"]["message"]
        assert owner["uid"] not in str(duplicate.json())
        update = client.put(
            f"{PREFIX}/parties/{neighbor['uid']}/",
            json={**person("Discard this change", variant), "expected_version": 1},
        )
        assert update.status_code == 409 and update.json()["error"]["code"] == EMAIL_CONFLICT
        saved = base_service.get("parties", neighbor["uid"])
        assert (saved["name"], saved["version"], saved["emails"]) == ("Different person", 1, [])
        edit = client.put(
            f"{PREFIX}/parties/{owner['uid']}/",
            json={**person("Same owner", variant, other), "expected_version": 1},
        )
        assert edit.status_code == 200
        assert edit.json()["version"] == 2
        clear = client.put(
            f"{PREFIX}/parties/{owner['uid']}/",
            json={**person("Same owner", other), "expected_version": 2},
        )
        assert clear.status_code == 200
        accept = client.put(
            f"{PREFIX}/parties/{neighbor['uid']}/",
            json={**person("Different person", variant), "expected_version": 1},
        )
        assert accept.status_code == 200
        assert base_service.person_by_email(address)["uid"] == neighbor["uid"]


def test_simultaneous_email_claims_have_one_winner(base_service):
    token = uuid4().hex
    address = f"race-{token}@example.org"
    ids = [uuid4(), uuid4()]
    barrier = Barrier(2, timeout=15)
    store = base_service.store

    def claim(uid):
        separate = f"{uid}@example.org"
        steps, _ = base_service.plan_save(
            "parties", person("Race", address, separate), create_uid=uid
        )
        barrier.wait()
        try:
            row = base_service.record_result("parties", uid, steps)
        except BaseError as error:
            return error.code
        return row["uid"]

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(claim, ids))
        assert results.count(EMAIL_CONFLICT) == 1
        winner = next(result for result in results if result != EMAIL_CONFLICT)
        loser = next(uid for uid in ids if str(uid) != winner)
        assert base_service.person_by_email(address)["uid"] == winner
        with pytest.raises(BaseError) as missing:
            base_service.person_by_email(f"{loser}@example.org")
        assert missing.value.status == 404
        assert store.read(select(Party.uid).where(Party.uid.in_(ids))) == [{"uid": winner}]
        assert store.read(select(AuditEvent.record_uid).where(AuditEvent.record_uid.in_(ids))) == [
            {"record_uid": winner}
        ]
    finally:
        store.write(
            [
                delete(AuditEvent).where(AuditEvent.record_uid.in_(ids)),
                delete(Party).where(Party.uid.in_(ids)),
            ]
        )


def test_archive_reserves_email_until_authorized_reassignment(base_service, records):
    address = f"archived-{uuid4().hex}@example.org"
    second = f"retained-{uuid4().hex}@example.org"
    source = records(
        "parties",
        {
            **person("Archived owner", address, second),
            "identity": {"email_labels": {address: "work", second: "home"}},
        },
    )
    target = records("parties", person("New owner"))
    source_uid, target_uid = UUID(source["uid"]), UUID(target["uid"])
    archived = base_service.archive("parties", source_uid, 1)
    with pytest.raises(BaseError) as missing:
        base_service.person_by_email(address)
    assert missing.value.status == 404
    with pytest.raises(BaseError) as conflict:
        base_service.save(
            "parties", person("New owner", address.upper()), uid=target_uid, expected_version=1
        )
    assert (
        conflict.value.code == EMAIL_CONFLICT
        and base_service.get("parties", target_uid)["version"] == 1
    )
    assert base_service.archive("parties", source_uid, archived["version"], restore=True)[
        "emails"
    ] == [address, second]
    archived = base_service.archive("parties", source_uid, 3)
    command = PersonEmailReassignmentInput(
        email=address.upper(),
        target_uid=target_uid,
        expected_version=archived["version"],
        expected_target_version=1,
    )
    writer = Service(base_service.store, base_service.actor_uid, {"base.read", "base.write"})
    with pytest.raises(BaseError) as denied:
        writer.reassign_archived_email(source_uid, command)
    assert denied.value.status == 403
    with TestClient(
        create_app(), base_url="http://127.0.0.1", client=("127.0.0.1", 49000)
    ) as client:
        endpoint = f"{PREFIX}/parties/{source_uid}/email-reassignment/"
        stale = client.post(
            endpoint, json={**command.model_dump(mode="json"), "expected_target_version": 2}
        )
        assert stale.status_code == 409 and stale.json()["error"]["code"] == "stale_version"
        assert base_service.get("parties", source_uid)["emails"] == [address, second]
        transfer = client.post(endpoint, json=command.model_dump(mode="json"))
        assert transfer.status_code == 200
        assert transfer.json()["emails"] == [address]
        assert transfer.json()["identity"]["email_labels"] == {address: "work"}
    assert base_service.person_by_email(address)["uid"] == str(target_uid)
    restored = base_service.archive("parties", source_uid, 5, restore=True)
    assert restored["emails"] == [second]
    assert restored["identity"]["email_labels"] == {second: "home"}
    audits = base_service.store.read(
        select(AuditEvent.record_uid).where(
            AuditEvent.action == "email-reassign",
            AuditEvent.record_uid.in_([source_uid, target_uid]),
        )
    )
    assert {row["record_uid"] for row in audits} == {source["uid"], target["uid"]}
