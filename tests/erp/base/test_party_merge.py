from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from api.erp.base.local import create_app
from src.erp.base.mail_import import plan_party
from src.erp.base.metatables import AuditEvent, PartyMerge
from src.erp.base.schemas import PartyMergeInput
from src.erp.base.service import BaseError, Service

ROOT = "/api/base/v1/parties/"


def business(records, name, **details):
    return records("parties", {"kind": "organization", "name": name, **details})


def command(source, target):
    return PartyMergeInput(
        target_uid=target["uid"],
        expected_version=source["version"],
        expected_target_version=target["version"],
    )


def test_merge_keeps_original_identity_and_transfers_old_names(base_service, records):
    token = uuid4().hex[:8]
    trading = business(records, f"Acme Research {token}")
    old = business(records, f"Acme Labs {token}", emails=["evidence@example.com"])
    survivor = business(records, f"Acme Labs Ltd {token}")
    address = records(
        "addresses",
        {
            "name": "Acme office",
            "party_uid": old["uid"],
            "country_uid": base_service.collection("countries")["items"][0]["uid"],
            "street": "Market 1",
            "city": "Vienna",
            "postal_code": "1010",
        },
    )
    with TestClient(
        create_app(), base_url="http://127.0.0.1", client=("127.0.0.1", 49000)
    ) as client:

        def merge(source, target):
            response = client.post(
                f"{ROOT}{source['uid']}/merge/",
                json=command(source, target).model_dump(mode="json"),
            )
            assert response.status_code == 200, response.text
            return response.json()

        assert client.get("/api/base/v1/catalog/").status_code == 200
        merged = merge(old, survivor)
        assert merged["alternate_names"] == [old["name"]]
        assert merged["uid"] == survivor["uid"]

        def search(name):
            return client.get(
                ROOT, params={"search": name, "kind": "organization", "page_size": 1}
            ).json()

        for name in (old["name"], survivor["name"]):
            page = search(name.upper())
            assert page["pageInfo"]["totalItems"] == 1
            assert [item["uid"] for item in page["items"]] == [survivor["uid"]]
        resolved = client.get(f"{ROOT}{old['uid']}/").json()
        assert resolved == {**merged, "resolved_from_uid": old["uid"]}
        assert client.get(ROOT, params={"search": token, "archived": True}).json()["items"] == []
        assert (
            client.post(f"{ROOT}{old['uid']}/restore/", json={"expected_version": 2}).status_code
            == 409
        )

        merged = merge(merged, trading)
        assert set(merged["alternate_names"]) == {old["name"], survivor["name"]}
        assert client.get(f"{ROOT}{old['uid']}/").json()["uid"] == trading["uid"]
        assert search(old["name"])["items"] == [merged]
        assert search(survivor["name"])["items"] == [merged]

    raw = base_service._get("parties", old["uid"])
    assert raw["name"] == old["name"] and raw["emails"] == old["emails"] and raw["archived_at"]
    link = base_service.store.read(
        select(PartyMerge.__table__).where(PartyMerge.source_uid == UUID(old["uid"]))
    )[0]
    assert link["target_uid"] == survivor["uid"] and link["canonical_uid"] == trading["uid"]
    saved_address = base_service.get("addresses", address["uid"])
    assert saved_address == {**address, "display_name": saved_address["display_name"]}
    assert base_service.get("parties", saved_address["party_uid"])["uid"] == trading["uid"]
    saved_address = base_service.save(
        "addresses",
        {
            k: address[k]
            for k in (
                "name",
                "party_uid",
                "country_uid",
                "subdivision_uid",
                "street",
                "city",
                "postal_code",
            )
        },
        uid=address["uid"],
        expected_version=address["version"],
    )
    assert saved_address["party_uid"] == old["uid"]
    with pytest.raises(BaseError) as error:
        base_service.archive("parties", trading["uid"], merged["version"])
    assert error.value.status == 409
    audits = base_service.store.read(
        select(AuditEvent.__table__).where(
            AuditEvent.record_uid == UUID(old["uid"]), AuditEvent.action == "merge"
        )
    )
    assert [(row["actor_uid"], row["version"]) for row in audits] == [
        (str(base_service.actor_uid), 2)
    ]
    plan = plan_party(
        base_service,
        uuid4(),
        "supplier",
        "supplier",
        {"name": old["name"], "kind": "organization"},
        {},
    )
    assert plan.decision.action == "match" and plan.decision.uid == UUID(trading["uid"])


def test_stale_forbidden_and_invalid_merges_leave_both_records_intact(base_service, records):
    source = business(records, "Merge stale source")
    target = business(records, "Merge stale target")
    reader = Service(base_service.store, base_service.actor_uid, {"base.read"})
    with pytest.raises(BaseError) as forbidden:
        reader.merge_party(UUID(source["uid"]), command(source, target))
    assert forbidden.value.status == 403
    with pytest.raises(BaseError) as self_merge:
        base_service.merge_party(UUID(source["uid"]), command(source, source))
    assert self_merge.value.status == 422
    person = records("parties", {"kind": "person", "name": "Merge person"})
    with pytest.raises(BaseError) as wrong_kind:
        base_service.merge_party(UUID(source["uid"]), command(source, person))
    assert wrong_kind.value.status == 422

    updated = base_service.save(
        "parties",
        {"name": target["name"] + " updated", "kind": "organization"},
        uid=target["uid"],
        expected_version=target["version"],
    )
    with pytest.raises(BaseError) as stale:
        base_service.merge_party(UUID(source["uid"]), command(source, target))
    assert stale.value.code == "stale_version"
    assert base_service._get("parties", source["uid"])["archived_at"] is None
    assert base_service.get("parties", source["uid"])["uid"] == source["uid"]
    assert base_service.get("parties", target["uid"])["version"] == updated["version"]
    assert not base_service.get("parties", target["uid"])["alternate_names"]


def test_opposing_merges_commit_at_most_once(base_service, records):
    first = business(records, "Merge fence first")
    second = business(records, "Merge fence second")

    def try_merge(pair):
        source, target = pair
        try:
            return base_service.merge_party(UUID(source["uid"]), command(source, target))["uid"]
        except BaseError as error:
            assert error.status == 409
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        winners = [uid for uid in pool.map(try_merge, [(first, second), (second, first)]) if uid]
    assert len(winners) == 1
    assert base_service.get("parties", first["uid"])["uid"] == winners[0]
    assert base_service.get("parties", second["uid"])["uid"] == winners[0]


def test_merge_keeps_one_operating_company_per_business(base_service, records):
    source = business(records, "Merge operating company source")
    target = business(records, "Merge operating company target")
    currency = base_service.collection("currencies")["items"][0]
    for row in (source, target):
        records(
            "operating-companies",
            {
                "name": row["name"],
                "party_uid": row["uid"],
                "currency_uid": currency["uid"],
            },
        )
    with pytest.raises(BaseError) as conflict:
        base_service.merge_party(UUID(source["uid"]), command(source, target))
    assert conflict.value.code == "operating_company_conflict"
    assert base_service.get("parties", source["uid"])["uid"] == source["uid"]


def test_retired_identity_preserves_profile_usage_and_original_values(base_service, records):
    source = business(records, "Directory record with profile")
    target = business(records, "Directory survivor with profile")
    source_uid = UUID(source["uid"])
    claim = {"uid": source["uid"], "logical": "company", "active": True}

    def profile_update(row, active):
        steps, _ = base_service.plan_save(
            "parties",
            {"kind": "organization", "name": "Profile-only edit"},
            uid=source_uid,
            expected_version=row["version"],
            skip_consumer="crm",
            claims={"crm": {**claim, "active": active}},
        )
        base_service.transact(steps)
        return base_service._get("parties", source_uid)

    source = profile_update(source, True)
    survivor = base_service.merge_party(source_uid, command(source, target))
    with pytest.raises(BaseError) as active:
        base_service.archive("parties", survivor["uid"], survivor["version"])
    assert active.value.code == "active_consumer"

    retired = profile_update(base_service._get("parties", source_uid), False)
    assert retired["name"] == source["name"]
    assert retired["consumers"]["crm"]["active"] is False
    survivor = base_service.get("parties", source_uid)
    assert survivor["uid"] == target["uid"] and survivor["alternate_names"] == [source["name"]]
    assert base_service.archive("parties", survivor["uid"], survivor["version"])["archived_at"]
