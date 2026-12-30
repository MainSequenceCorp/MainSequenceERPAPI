"""Direct originals, version recovery and privacy on verified local-only SQLite."""

from base64 import b64encode
from datetime import timedelta
from hashlib import sha256
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from tests.erp.base.document_fixture import Peer
from tests.erp.mail_fixtures import invoice_pdf
from tests.erp.user_preferences.test_integrations import (
    integration_environment as integration_environment,
)

from api.erp.base.local import create_app
from api.erp.finance.local import create_app as finance_app
from src.erp.base.documents.contracts import CONTRACT, SETTING, Grant, Sync, Upload
from src.erp.base.metatables import Document, DocumentOutbox, DocumentRevision
from src.erp.base.service import BaseError

ROOT = "/api/base/v1/documents/"


@pytest.fixture
def direct(base_service, records, monkeypatch, tmp_path, integration_environment):
    store, scope, actor, installation, *_ = integration_environment
    party = records("parties", dict(kind="organization", name="Demo " + uuid4().hex[:8]))
    currency = base_service.collection("currencies", search="EUR")["items"][0]
    company = records(
        "operating-companies",
        dict(
            name="Direct test " + uuid4().hex[:8],
            party_uid=party["uid"],
            currency_uid=currency["uid"],
        ),
    )
    key = UUID(company["uid"])
    grant = Grant(
        environment_uid=scope,
        actor_uid=actor,
        installation_uid=installation,
        companies=[key],
        writable=True,
        purpose="purchase-review",
        profile="purchase-documents@v1",
        policy="office-purchases-visual@1",
    )
    monkeypatch.setenv(SETTING, grant.model_dump_json())
    monkeypatch.setenv("ERP_BASE_ORIGINALS_DIR", str(tmp_path))
    peer = Peer(grant)
    peer.install(monkeypatch)
    options = dict(base_url="http://localhost", client=("127.0.0.1", 49092))
    try:
        with (
            TestClient(create_app(), **options) as client,
            TestClient(finance_app(), **options) as reviewer,
        ):
            yield base_service, client, reviewer, grant, peer
    finally:
        docs = select(Document.uid).where(Document.operating_company_uid == key)
        revisions = select(DocumentRevision.uid).where(DocumentRevision.document_uid.in_(docs))
        base_service.store.write(
            [
                delete(DocumentOutbox).where(DocumentOutbox.revision_uid.in_(revisions)),
                delete(DocumentRevision).where(DocumentRevision.document_uid.in_(docs)),
                delete(Document).where(Document.operating_company_uid == key),
            ]
        )


def payload(grant, line="sample"):
    return dict(
        request_uid=str(uuid4()),
        operating_company_uid=str(grant.companies[0]),
        expected_head_revision=0,
        media_type="application/pdf",
        content_base64=b64encode(invoice_pdf(line)).decode(),
    )


@pytest.mark.parametrize("integration_environment", [("finance",)], indirect=True)
def test_upload_http(direct, monkeypatch):
    _, client, finance, grant, peer = direct
    assert CONTRACT in finance.get("/api/finance/v1/ready/").json()["contracts"]
    cap = client.get(ROOT + "capabilities/")
    assert cap.status_code == 200 and cap.json()["can_upload"], cap.text
    data = payload(grant)
    first = client.post(ROOT, json=data)
    assert first.status_code == 200, first.text
    one = first.json()
    assert one["status"] == "queued" and one["can_sync"]
    assert client.post(ROOT, json=data).json() == one
    query = dict(operating_company_uid=data["operating_company_uid"])
    items = client.get(ROOT, params=query)
    assert items.status_code == 200, items.text
    assert items.json()["items"] == [one]
    sync = ROOT + one["document_uid"] + "/revisions/1/sync/"
    done = client.post(sync, json=dict(**query, expected_version=1))
    assert done.status_code == 200 and done.json()["status"] == "succeeded", done.text
    assert len(peer.submissions) == 1
    assert client.post(sync, json=dict(**query, expected_version=1)).status_code == 409
    repeat = client.post(
        ROOT,
        json={
            **data,
            "request_uid": str(uuid4()),
            "document_uid": one["document_uid"],
            "expected_head_revision": 1,
        },
    )
    assert repeat.json()["status"] == "duplicate", repeat.text
    assert len(peer.submissions) == 1
    assert not client.post(ROOT, json=data).json()["is_head"]
    assert (
        client.get(ROOT, params=dict(**query, document_uid=one["document_uid"])).json()["total"]
        == 2
    )


def engine(parts, **overrides):
    import httpx

    from src.erp.base.documents.intelligence import Intelligence
    from src.erp.base.documents.service import Intake
    from src.erp.finance.direct_originals import confirmed_original
    from src.erp.finance.store import Store

    base, _, _, grant, peer = parts
    grant = grant.model_copy(update=overrides)
    store = Store(local_only=True)
    return Intake(
        base,
        grant.environment_uid,
        grant,
        lambda company, digest: confirmed_original(store, grant.environment_uid, company, digest),
        intelligence=Intelligence(grant, transport=httpx.MockTransport(peer)),
    )


def submit(intake, line="sample", previous=None):
    data = payload(intake.grant, line)
    if previous:
        data.update(document_uid=previous.document_uid, expected_head_revision=previous.revision)
    return intake.register(Upload(**data))


def advance(intake, item):
    return intake.sync(
        item.document_uid,
        item.revision,
        Sync(operating_company_uid=item.operating_company_uid, expected_version=item.version),
    )


@pytest.mark.parametrize("integration_environment", [("finance",)], indirect=True)
def test_late_revision_seven_cannot_replace_eight(direct):
    _, _, _, grant, peer = direct
    intake = engine(direct)
    previous = None
    for i in range(7):
        previous = submit(intake, str(i), previous)
    assert previous.revision == 7
    replaced = []

    def late(result):
        peer.before_result = None
        newest = submit(intake, "eight", previous)
        replaced.append(advance(intake, newest))

    peer.before_result = late
    seven = advance(intake, previous)
    assert not seven.is_head and not seven.can_sync and not seven.can_replace
    assert seven.status == "succeeded"
    company = grant.companies[0]
    assert intake.history(company).items == replaced
    assert replaced[0].revision == 8 and replaced[0].status == "succeeded"
    assert len(peer.submissions) == 2
    with pytest.raises(BaseError, match="Refresh"):
        submit(intake, "stale", previous)
    with pytest.raises(BaseError, match="Refresh"):
        advance(intake, previous)
    assert intake.history(company, seven.document_uid).total == 8


@pytest.mark.parametrize("integration_environment", [("finance",)], indirect=True)
def test_recover_lost_receipt_then_restart_and_retry(direct, monkeypatch):
    from src.erp.base.documents import service

    _, _, _, grant, peer = direct
    intake = engine(direct)
    peer.fail = True
    first = submit(intake)
    pending = advance(intake, first)
    assert pending.status == "retry" and pending.retry_after
    assert not pending.can_sync
    with pytest.raises(BaseError, match="Refresh"):
        advance(intake, pending)
    future = service.now() + timedelta(days=8)
    monkeypatch.setattr(service, "now", lambda: future)
    resumed = engine(direct)
    result = advance(resumed, pending)
    assert result.status == "succeeded" and len(peer.keys) == 2 and len(peer.submissions) == 1
    row = resumed.row(grant.companies[0], result.document_uid, 1)
    assert row["result_uid"] == row["run_uid"] == next(iter(peer.runs))
    for value in (
        "PRIVATE TEST MERCHANT",
        "citations",
        "line_items",
        "supplier_name",
        "http",
        "%PDF-",
    ):
        assert value not in str(row) and value not in result.model_dump_json()


@pytest.mark.parametrize("integration_environment", [("finance",)], indirect=True)
def test_reconcile_pending_wrong_run_and_orphan_lease(direct, monkeypatch):
    from src.erp.base.documents import service

    intake = engine(direct)
    _, _, _, grant, peer = direct
    company = grant.companies[0]
    peer.retry_after = 10
    waiting = advance(intake, submit(intake))
    assert waiting.status == "processing" and 0 < waiting.retry_after <= 10
    item = next(iter(peer.history.values()))
    item["implicit_run_uid"] = str(uuid4())
    future = service.now() + timedelta(seconds=30)
    monkeypatch.setattr(service, "now", lambda: future)
    failed = advance(intake, waiting)
    assert failed.status == "failed" and not failed.can_sync
    assert intake.row(company, waiting.document_uid, 1)["result_uid"] is None
    peer.retry_after = None
    second = submit(intake, "orphan")
    row = intake.row(company, second.document_uid, 1)
    intake.transition(
        company,
        second.document_uid,
        row,
        1,
        current=True,
        status="processing",
        retry_at=future + timedelta(seconds=120),
    )
    assert not intake.history(company, second.document_uid).items[0].can_sync
    future += timedelta(seconds=121)
    completed = advance(intake, intake.history(company, second.document_uid).items[0])
    assert completed.status == "succeeded"
    with pytest.raises(BaseError):
        intake.transition(company, second.document_uid, row, 2, current=False, status="failed")
    assert intake.history(company, second.document_uid).items == [completed]


@pytest.mark.parametrize("integration_environment", [("finance",)], indirect=True)
def test_scope_privacy_and_fail_closed(direct, monkeypatch):
    _, client, finance, grant, peer = direct
    data = payload(grant)
    for invalid in (
        {"actor_uid": str(uuid4())},
        {"external_url": "https://unexpected.invalid"},
        {"content_base64": "private-value"},
    ):
        response = client.post(ROOT, json={**data, **invalid})
        assert response.status_code == 422 and "private-value" not in response.text
    first = client.post(ROOT, json=data).json()
    assert (
        client.post(
            ROOT, json={**data, "content_base64": payload(grant, "changed")["content_base64"]}
        ).status_code
        == 409
    )
    assert (
        client.post(ROOT, json={**data, "operating_company_uid": str(uuid4())}).status_code == 404
    )
    assert client.get(ROOT, params={"operating_company_uid": str(uuid4())}).status_code == 404
    for patch in (dict(writable=False), dict(actor_uid=uuid4()), dict(environment_uid=uuid4())):
        monkeypatch.setenv(SETTING, grant.model_copy(update=patch).model_dump_json())
        assert client.post(ROOT, json=data).status_code == 403
    monkeypatch.delenv(SETTING)
    assert not client.get(ROOT + "capabilities/").json()["enabled"]
    assert CONTRACT not in finance.get("/api/finance/v1/ready/").json()["contracts"]
    assert client.post(ROOT, json=data).status_code == 403
    assert not peer.calls and first["revision"] == 1


@pytest.mark.parametrize("integration_environment", [("finance",)], indirect=True)
def test_verified_artifact_drift_and_retry(direct, monkeypatch):
    from io import BytesIO
    from types import SimpleNamespace

    from src.erp.base.documents import originals

    _, client, _, grant, peer = direct
    content = invoice_pdf("snapshot")
    digest = sha256(content).hexdigest()
    artifact = uuid4()
    data = payload(grant)
    data.pop("content_base64")
    data.update(artifact_uid=str(artifact), artifact_revision="sha256:" + digest)
    assert client.post(ROOT + "artifacts/", json=data).status_code == 403
    reads = []

    def describe(uid, timeout):
        reads.append(uid)
        return SimpleNamespace(
            uid=uid,
            organization_environment_uid=str(grant.environment_uid),
            content="https://synthetic.invalid/opaque?private",
        )

    monkeypatch.setattr(originals.Artifact, "get_by_uid", describe)
    monkeypatch.setattr(
        originals,
        "build_opener",
        lambda *a: SimpleNamespace(open=lambda url, timeout: BytesIO(content)),
    )
    grant.artifacts = {grant.companies[0]: {artifact: digest}}
    grant.artifact_hosts = ["synthetic.invalid"]
    monkeypatch.setenv(SETTING, grant.model_dump_json())
    first = client.post(ROOT + "artifacts/", json=data)
    assert first.status_code == 200 and first.json()["source"] == "artifact", first.text
    url = ROOT + first.json()["document_uid"] + "/revisions/1/sync/"
    done = client.post(
        url, json=dict(operating_company_uid=data["operating_company_uid"], expected_version=1)
    )
    assert done.json()["status"] == "succeeded", done.text
    assert peer.submissions[0]["input"] == dict(
        kind="artifact", artifact_uid=str(artifact), artifact_revision="sha256:" + digest
    )
    content = invoice_pdf("changed")
    assert client.post(ROOT + "artifacts/", json=data).status_code == 403
    assert len(reads) == 3
    assert (
        client.post(ROOT + "artifacts/", json={**data, "artifact_revision": "latest"}).status_code
        == 422
    )
    assert (
        client.post(ROOT + "artifacts/", json={**data, "artifact_uid": str(uuid4())}).status_code
        == 409
    )
    assert (
        client.post(
            ROOT + "artifacts/",
            json={**data, "request_uid": str(uuid4()), "artifact_uid": str(uuid4())},
        ).status_code
        == 403
    )
    assert len(reads) == 3


@pytest.mark.parametrize("integration_environment", [("finance",)], indirect=True)
def test_result_binding_warnings_and_automated_recovery(direct):
    from scripts.erp.base.drain_documents import drain

    _, client, _, grant, peer = direct
    client.base_url = "http://localhost/api/base/v1/"
    intake = engine(direct)
    item = submit(intake, "warn")
    peer.warning = True
    assert drain(client, grant.companies[0]) == {"review": 1}
    assert not drain(client, grant.companies[0])
    assert len(peer.submissions) == 1
    peer.warning = False
    for name, value in [
        ("run_uid", str(uuid4())),
        ("content_sha256", "0" * 64),
        ("page_count", 2),
        ("schema_version", "document-result@v2"),
    ]:
        peer.before_result = lambda result: result.update({name: value})
        failed = advance(intake, submit(intake, name))
        assert failed.status == "failed"
        assert intake.row(grant.companies[0], failed.document_uid, 1)["result_uid"] is None
    changed = engine(direct, policy="revoked@1")
    assert not changed.history(grant.companies[0], item.document_uid).items[0].can_sync


@pytest.mark.parametrize("integration_environment", [("finance",)], indirect=True)
def test_corrupt_storage_and_binding_changes(direct, tmp_path):
    _, _, _, grant, peer = direct
    intake = engine(direct)
    item = submit(intake)
    changed = engine(direct, installation_uid=uuid4())
    assert not changed.history(grant.companies[0], item.document_uid).items[0].can_sync
    with pytest.raises(BaseError, match="Refresh"):
        advance(changed, item)
    (raw,) = [path for path in tmp_path.rglob("*") if path.is_file()]
    raw.write_bytes(b"corrupt")
    assert advance(intake, item).status == "failed"
    assert not peer.calls


@pytest.mark.parametrize("integration_environment", [("finance",)], indirect=True)
def test_pending_failed_and_superseded_originals(direct):
    _, _, _, grant, peer = direct
    intake = engine(direct)
    first = submit(intake, "unchanged")
    with pytest.raises(BaseError) as pending:
        submit(intake, "unchanged", first)
    assert pending.value.status == 409 and pending.value.code == "document_pending"
    assert intake.history(grant.companies[0]).items == [first] and first.can_sync
    second = submit(intake, "replacement", first)
    third = submit(intake, "unchanged", second)
    assert third.status == "queued" and not peer.calls
    peer.before_result = lambda data: data.update(content_sha256="0" * 64)
    failed = advance(intake, third)
    assert failed.status == "failed"
    peer.before_result = None
    fourth = submit(intake, "unchanged", failed)
    assert fourth.status == "queued"
    assert advance(intake, fourth).status == "succeeded"
    assert submit(intake, "unchanged", fourth).status == "duplicate"
    assert len(peer.submissions) == 2
