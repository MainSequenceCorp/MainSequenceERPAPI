"""Finance document v2 examples. Synthetic evidence and originals only."""

from base64 import b64encode
from hashlib import sha256
from uuid import uuid4

import pytest
from sqlalchemy import select
from tests.erp.base.conftest import base_service as base_service
from tests.erp.base.conftest import records as records
from tests.erp.finance.test_deliveries import counts, document
from tests.erp.finance.test_deliveries import owner as owner
from tests.erp.mail_fixtures import invoice_pdf
from tests.erp.user_preferences.test_integrations import (
    integration_environment as integration_environment,
)

from src.erp.finance.document_admission import Documents
from src.erp.finance.document_contracts import CONTRACT, DecisionV2, DocumentAdmissionV2
from src.erp.finance.errors import FinanceError
from src.erp.finance.metatables import FinanceDecision
from src.erp.user_preferences.integrations import FINANCE_DRIVE

ORIGIN = dict(binding=FINANCE_DRIVE, label="Google Drive")


def command(business, *, reference="A-104", content=None, media="application/pdf", **changes):
    content = content or invoice_pdf(reference or "receipt")
    digest = sha256(content).hexdigest()
    cited = dict(confidence=None, citations=[{"page": 1, "start": 0, "end": 5}])

    def fields(**values):
        return {k: dict(value=v, **cited) for k, v in values.items() if v is not None}

    data = dict(
        contract=CONTRACT,
        actor_uid=business["service"].actor_uid,
        installation_uid=uuid4(),
        binding_generation=1,
        request_uid=uuid4(),
        source_channel="cloud_storage",
        event_uid=uuid4(),
        default_operating_company_uid=business["company"]["uid"],
        segment=1,
        original_sha256=digest,
        original=dict(media_type=media, content_base64=b64encode(content).decode()),
        execute=True,
        evidence=dict(
            **cited,
            page_count=1,
            pages=[1],
            segment_id=sha256(f"segment-v1/{digest}/1/1".encode()).hexdigest(),
            classification="supplier_invoice" if reference else "purchase_receipt",
            fields=fields(
                supplier_name=business["party"]["name"],
                buyer_name=business["company"]["name"],
                document_number=reference,
                currency="EUR",
                total="120.00",
                issue_date="2026-12-01",
            ),
            line_items=[
                fields(description="Service", quantity="1", unit_price="100", tax_rate="20")
            ],
        ),
    )
    return DocumentAdmissionV2(**{**data, **changes})


def test_delivery(owner, business):
    receiver = Documents(owner.finance, owner.scope)
    first = command(business)
    before = counts(owner.store)
    assert receiver.admit(first.model_copy(update={"execute": False}), **ORIGIN).status == "ready"
    assert counts(owner.store) == before
    result = receiver.admit(first, **ORIGIN)
    assert result.status == "created"
    assert receiver.admit(first, **ORIGIN) == result
    retry = first.model_copy(update={"request_uid": uuid4()})
    assert receiver.admit(retry, **ORIGIN) == result
    assert (
        receiver.operation(
            retry.request_uid, binding=FINANCE_DRIVE, installation=first.installation_uid
        )
        == result
    )
    with pytest.raises(FinanceError):
        receiver.operation(first.request_uid, binding=FINANCE_DRIVE, installation=uuid4())
    assert owner.admit(document(business)).target_uid == result.target_uid
    assert receiver.admit(command(business), **ORIGIN).status == "existing"
    scan = receiver.admit(command(business, content=invoice_pdf("scan")), **ORIGIN)
    assert scan.status == "review" and scan.actions == []
    detail = receiver.detail(scan.receipt_uid)
    assert detail.actions == ["defer", "link"]
    assert receiver.download(scan.receipt_uid, 1)[1] == invoice_pdf("scan")
    decision = DecisionV2(
        request_uid=uuid4(),
        expected_version=1,
        reason="Compared originals",
        action="link",
        target_kind="invoice",
        target_uid=result.target_uid,
        expected_target_version=result.target_version,
    )
    linked = receiver.decide(scan.receipt_uid, decision)
    assert linked.status == "linked" and receiver.decide(scan.receipt_uid, decision) == linked
    assert owner.files.download(result.target_uid)[1] == invoice_pdf("A-104")
    assert len(receiver.history(target_kind="invoice", target_uid=result.target_uid).items) == 4
    assert counts(owner.store) == [before[0] + 1, *before[1:]]


@pytest.mark.parametrize("reference", ["D-39", None])
def test_distinct_drive_events_same_digest_and_replay(owner, business, reference):
    receiver = Documents(owner.finance, owner.scope)
    before = counts(owner.store)
    one = command(business, reference=reference)
    two = one.model_copy(update={"event_uid": uuid4(), "request_uid": uuid4()})
    receipts = [receiver.admit(event, **ORIGIN) for event in (one, two)]
    assert receipts[0].receipt_uid != receipts[1].receipt_uid
    for event, result in zip((one, two), receipts, strict=True):
        assert receiver.admit(event, **ORIGIN) == result
        retry = event.model_copy(update={"request_uid": uuid4()})
        assert receiver.admit(retry, **ORIGIN) == result
        assert receiver.detail(result.receipt_uid).version == 1
    if reference:
        assert [row.status for row in receipts] == ["created", "existing"]
        target = receipts[0].target_uid
        assert target is not None and receipts[1].target_uid == target
        assert owner.finance.get("invoices", target)["state"] == "draft"
        history = receiver.history(target_kind="invoice", target_uid=target)
    else:
        assert all(row.status == "review" and row.target_uid is None for row in receipts)
        history = receiver.history(review=True)
    assert {row.receipt_uid for row in history.items} == {row.receipt_uid for row in receipts}
    assert counts(owner.store) == [before[0] + int(bool(reference)), *before[1:]]


def test_private_receipt(owner, business):
    receiver = Documents(owner.finance, owner.scope)
    before = counts(owner.store)
    cmd = command(business, reference=None)
    pending = receiver.admit(cmd.model_copy(update={"original": None}), **ORIGIN)
    assert pending.status == "pending_original"
    restored = receiver.admit(cmd.model_copy(update={"request_uid": uuid4()}), **ORIGIN)
    assert restored.status == "review" and restored.reference is None
    assert restored.version == 2 and restored.receipt_uid == pending.receipt_uid
    assert receiver.admit(command(business, reference=None), **ORIGIN).status == "review"
    decision = DecisionV2(
        request_uid=uuid4(), expected_version=2, reason="Keep private", action="defer"
    )
    assert receiver.decide(restored.receipt_uid, decision).status == "deferred"
    assert receiver.operation(decision.request_uid).version == 3
    assert len(receiver.history(review=True).items) == 2
    assert counts(owner.store) == before
    saved = str(
        owner.store.read(
            select(FinanceDecision.decision).where(FinanceDecision.environment_uid == owner.scope)
        )
    )
    for secret in (
        "Keep private",
        "Service",
        "120.00",
        "citations",
        "line_items",
        business["party"]["name"],
        "2026-12-01",
    ):
        assert secret not in saved


@pytest.mark.parametrize("integration_environment", [("finance",)], indirect=True)
def test_drive_company_admission(business, integration_environment, records, monkeypatch):
    from unittest.mock import Mock

    from fastapi.testclient import TestClient
    from tests.erp.user_preferences.test_integrations import (
        GOOGLE_ACTIVATION,
        SETTINGS,
        publish,
        register_local,
    )

    from api.erp.user_preferences import main
    from api.erp.user_preferences.local import create_app
    from src.erp.user_preferences.integrations import LOCAL_TOKEN_HEADER

    _, scope, actor, installation, token, release, _ = integration_environment
    company = records(
        "operating-companies",
        {
            "name": "Drive probe " + uuid4().hex[:8],
            "party_uid": business["party"]["uid"],
            "currency_uid": business["currency"]["uid"],
        },
    )
    before = counts(business["service"].store)
    root = SETTINGS + FINANCE_DRIVE + "/"
    url = root + "admission/"
    body = {"actor_uid": str(actor), "operation": "read"}
    peer = {LOCAL_TOKEN_HEADER: token, "X-ERP-Document-Contracts": "1"}
    header = "X-ERP-Operating-Company-Uid"
    selected = {**peer, header: company["uid"]}
    with TestClient(
        create_app(), base_url="http://localhost", client=("127.0.0.1", 49092)
    ) as client:
        register_local(client, monkeypatch, "google-workspace")
        publish(client, "google-workspace", release, ["finance.drive-import"], 0)
        assert (
            client.put(
                GOOGLE_ACTIVATION,
                json=dict(enabled=True, expected_version=1, request_uid=str(uuid4())),
            ).status_code
            == 200
        )
        grant = client.post(url, json=body, headers=peer).json()
        assert "operating_company_uid" not in grant and CONTRACT in grant["document_contracts"]
        assert grant["environment_uid"] == str(scope)
        assert grant["installation_uid"] == str(installation) and grant["binding_generation"] == 1
        with monkeypatch.context() as checks:
            person = Mock(wraps=main._person)
            binding = Mock(wraps=main.require_integration)
            checks.setattr(main, "_person", person)
            checks.setattr(main, "require_integration", binding)
            admitted = client.post(url, json=body, headers=selected)
            assert admitted.json() == {**grant, "operating_company_uid": company["uid"]}
            person.assert_called_once_with(local=True)
            binding.assert_called_once_with(scope, FINANCE_DRIVE, local=True)
            query = dict(
                actor_uid=str(actor), installation_uid=str(installation), binding_generation=1
            )
            assert (
                client.post(root + "operating-companies/", headers=peer, json=query).status_code
                == 200
            )
            assert person.call_count == binding.call_count == 2
        assert client.post(url, json=body, headers={header: company["uid"]}).status_code == 403
        assert (
            client.post(url, json={**body, "actor_uid": str(uuid4())}, headers=selected).status_code
            == 403
        )
        assert (
            client.post(url, json={**body, "operation": "configure"}, headers=selected).status_code
            == 422
        )
        assert (
            client.post(url, json=body, headers={**peer, header: str(uuid4())}).status_code == 404
        )
        duplicate = [*selected.items(), (header, business["company"]["uid"])]
        assert client.post(url, json=body, headers=duplicate).status_code == 422
        business["base"].archive("operating-companies", company["uid"], company["version"])
        assert client.post(url, json=body, headers=selected).status_code == 403
        active = {**peer, header: business["company"]["uid"]}
        assert client.post(url, json=body, headers=active).status_code == 200
        assert (
            client.put(
                GOOGLE_ACTIVATION,
                json=dict(enabled=False, expected_version=2, request_uid=str(uuid4())),
            ).status_code
            == 200
        )
        assert client.post(url, json=body, headers=active).status_code == 403
        assert counts(business["service"].store) == before


@pytest.mark.parametrize("integration_environment", [("finance",)], indirect=True)
def test_http(owner, business, integration_environment, monkeypatch):
    from fastapi.testclient import TestClient
    from tests.erp.user_preferences.test_integrations import (
        GOOGLE_ACTIVATION,
        SETTINGS,
        publish,
        register_local,
    )

    from api.erp.finance.local import create_app as finance_app
    from api.erp.user_preferences.local import create_app as settings_app
    from src.erp.user_preferences.integrations import LOCAL_TOKEN_HEADER

    _, scope, actor, installation, token, release, _ = integration_environment
    owner.scope = scope
    options = {"base_url": "http://localhost", "client": ("127.0.0.1", 49092)}
    headers = {LOCAL_TOKEN_HEADER: token}
    root = SETTINGS + FINANCE_DRIVE + "/"
    direct = "/api/finance/v2/document-deliveries/"
    with (
        TestClient(settings_app(), **options) as receiver,
        TestClient(finance_app(), **options) as reviewer,
    ):
        register_local(receiver, monkeypatch, "google-workspace")
        publish(
            receiver,
            "google-workspace",
            release,
            ["finance.drive-import", "finance.mail-import"],
            0,
        )
        assert (
            receiver.put(
                GOOGLE_ACTIVATION,
                json=dict(enabled=True, expected_version=1, request_uid=str(uuid4())),
            ).status_code
            == 200
        )
        assert CONTRACT in reviewer.get("/api/finance/v1/ready/").json()["contracts"]
        check = dict(actor_uid=str(actor), operation="read")
        normal = receiver.post(root + "admission/", json=check, headers=headers)
        assert normal.status_code == 200 and "document_contracts" not in normal.json()
        negotiated = receiver.post(
            root + "admission/", json=check, headers={**headers, "X-ERP-Document-Contracts": "1"}
        )
        assert CONTRACT in negotiated.json()["document_contracts"]
        payload = command(business, reference=None, installation_uid=installation).model_dump(
            mode="json"
        )
        url = root + "document-admission/"
        assert receiver.post(url, json=payload).status_code == 403
        assert (
            receiver.post(
                url, json={**payload, "binding_generation": 5}, headers=headers
            ).status_code
            == 409
        )
        assert (
            receiver.post(
                url, json={**payload, "source_channel": "email"}, headers=headers
            ).status_code
            == 403
        )
        invalid = receiver.post(url, json={**payload, "raw": "private"}, headers=headers)
        assert invalid.status_code == 422 and "private" not in invalid.text
        result = receiver.post(url, json=payload, headers=headers)
        assert result.status_code == 200, result.text
        receipt = result.json()
        query = {
            k: payload[k]
            for k in (
                "actor_uid",
                "request_uid",
                "contract",
                "binding_generation",
                "installation_uid",
            )
        }
        assert (
            receiver.post(root + "document-receipts/", headers=headers, json=query).json()
            == receipt
        )
        assert receipt["status"] == "review" and receipt["original_confirmed"]
        one = direct + receipt["receipt_uid"] + "/"
        assert reviewer.get(one, headers=headers).status_code == 403
        detail = reviewer.get(one)
        assert detail.status_code == 200, detail.text
        assert detail.json()["can_download_original"] and "original_sha256" not in detail.json()
        assert reviewer.get(direct + "?review=true").json()["items"] == [detail.json()]
        file = reviewer.get(one + "original/?expected_version=1")
        assert (
            file.content == invoice_pdf("receipt")
            and file.headers["cache-control"] == "private, no-store"
        )
        decision = dict(
            request_uid=str(uuid4()), expected_version=1, reason="Pending", action="defer"
        )
        assert reviewer.post(one + "decision/", json=decision, headers=headers).status_code == 403
        outcome = reviewer.post(one + "decision/", json=decision)
        assert outcome.status_code == 200, outcome.text
        assert (
            reviewer.get(direct + "operations/" + decision["request_uid"] + "/").json()
            == outcome.json()
        )
        assert reviewer.get(one + "original/?expected_version=1").status_code == 409
        assert (
            receiver.post(root + "document-receipts/", headers=headers, json=query).json()["status"]
            == "deferred"
        )
        assert (
            reviewer.get(direct + "operations/" + payload["request_uid"] + "/").status_code == 404
        )


def test_three_deliveries_race_and_v1_review(owner, business):
    from concurrent.futures import ThreadPoolExecutor

    from src.erp.finance.deliveries import Deliveries
    from src.erp.finance.service import Service

    v2 = Documents(owner.finance, owner.scope)
    other = Deliveries(
        Service(owner.store, uuid4(), owner.finance.capabilities, owner.finance.dependencies),
        owner.scope,
    )
    first, second, drive = (
        document(business),
        document(business, actor=other.finance.actor_uid),
        command(business),
    )
    before = counts(owner.store)
    with ThreadPoolExecutor(max_workers=3) as pool:
        calls = [
            pool.submit(owner.admit, first),
            pool.submit(other.admit, second),
            pool.submit(v2.admit, drive, **ORIGIN),
        ]
        results = [call.result() for call in calls]
    assert sorted(result.status for result in results) == ["created", "existing", "existing"]
    assert (
        len({result.target_uid for result in results}) == 1
        and len({result.receipt_uid for result in results}) == 3
    )
    assert counts(owner.store) == [before[0] + 1, *before[1:]]
    scan = owner.admit(document(business, content=invoice_pdf("changed")))
    detail = v2.detail(scan.receipt_uid)
    assert detail.actions == ["defer", "link"] and detail.can_download_original
    defer = DecisionV2(
        request_uid=uuid4(), expected_version=1, reason="Seek confirmation", action="defer"
    )
    assert v2.decide(scan.receipt_uid, defer).status == "deferred"
    assert owner.history(review=True).items[0].reference == "A-104"
    current = v2.detail(scan.receipt_uid)
    candidate = current.candidates[0]
    link = DecisionV2(
        request_uid=uuid4(),
        expected_version=2,
        reason="Compared originals",
        action="link",
        target_kind=candidate.target_kind,
        target_uid=candidate.target_uid,
        expected_target_version=candidate.version,
    )
    linked = v2.decide(scan.receipt_uid, link)
    assert linked.status == "linked" and linked == v2.operation(link.request_uid) == v2.decide(
        scan.receipt_uid, link
    )
    assert owner.operation(link.request_uid).status == "linked"
    assert not v2.history(review=True).items


def test_google_fixture_and_media(owner, business):
    from io import BytesIO
    from pathlib import Path

    from PIL import Image

    from src.erp.finance.document_media import verified_original

    cmd = DocumentAdmissionV2.model_validate_json(
        (Path(__file__).parent / "contracts" / "drive-admission-v2.json").read_bytes()
    )
    assert verified_original(cmd).digest == cmd.original_sha256
    v2 = Documents(owner.finance, owner.scope)
    local = cmd.model_copy(
        update={
            "actor_uid": owner.finance.actor_uid,
            "default_operating_company_uid": command(business).default_operating_company_uid,
        }
    )
    preview = v2.admit(local, **ORIGIN)
    assert preview.status == "ready" and preview.version == 0 and not preview.original_confirmed
    saved = v2.admit(local.model_copy(update={"execute": True}), **ORIGIN)
    assert saved.status == "review" and saved.receipt_uid == preview.receipt_uid
    for fmt in ("PNG", "JPEG"):
        output = BytesIO()
        Image.new("RGB", (4, 3), "red").save(output, format=fmt)
        content = output.getvalue()
        photo = command(business, reference=None, content=content, media="image/" + fmt.lower())
        receipt = v2.admit(photo, **ORIGIN)
        assert v2.download(receipt.receipt_uid, 1)[1] == content


def test_errors_and_integrity(owner, business):
    from pydantic import ValidationError

    v2 = Documents(owner.finance, owner.scope)
    for content, code in [(b"%PDF-1.6 fake", 422), (b"x" * 2_000_001, 413)]:
        with pytest.raises(FinanceError) as err:
            v2.admit(command(business, content=content), **ORIGIN)
        assert err.value.status == code
    cmd = command(business)
    invalid = cmd.model_dump(mode="json")
    invalid["evidence"]["citations"][0]["page"] = 2
    with pytest.raises(ValidationError):
        DocumentAdmissionV2.model_validate(invalid)
    result = v2.admit(cmd, **ORIGIN)
    for conflict in (
        command(business, request_uid=cmd.request_uid),
        command(
            business,
            event_uid=cmd.event_uid,
            installation_uid=cmd.installation_uid,
            reference="B-104",
        ),
    ):
        with pytest.raises(FinanceError) as err:
            v2.admit(conflict, **ORIGIN)
        assert err.value.status == 409
    row = v2.current(result.receipt_uid)
    ref = row["decision"]["evidence_ref"]
    (v2.files.artifacts().directory / ref["artifact_uid"]).write_bytes(b"bad")
    with pytest.raises(FinanceError) as err:
        v2.detail(result.receipt_uid)
    assert err.value.status == 503


def test_other_writers_and_separation(owner, business, monkeypatch):
    from src.erp.finance.document_media import verified_original
    from src.erp.finance.employee_expenses import EmployeeExpenses
    from src.erp.user_preferences.scope import LOCAL_SCOPE_SETTING

    monkeypatch.setenv(LOCAL_SCOPE_SETTING, str(owner.scope))
    v2 = Documents(owner.finance, owner.scope)
    first = command(business)
    target = v2.admit(first, **ORIGIN)
    assert target.status == "created"
    before = counts(owner.store)
    same_bytes = document(business, reference="Other", content=invoice_pdf("A-104"))
    assert owner.admit(same_bytes).status == "review"
    with pytest.raises(FinanceError):
        business["new"](name="A-104", kind="vendor")
    with pytest.raises(FinanceError):
        EmployeeExpenses(owner.finance, scope=owner.scope).register(
            event_uid=uuid4(),
            company=business["company"],
            original=verified_original(first),
        )
    assert counts(owner.store) == before
    weak = v2.admit(command(business, reference="A-105"), **ORIGIN)
    assert weak.status == "review" and "possible_duplicate" in weak.differences
    assert "separate" in v2.detail(weak.receipt_uid).actions
    decision = DecisionV2(
        request_uid=uuid4(), expected_version=1, reason="Distinct invoice", action="separate"
    )
    second = v2.decide(weak.receipt_uid, decision)
    assert second.target_uid != target.target_uid and second.status == "separate"
    assert v2.operation(decision.request_uid) == second
    with pytest.raises(FinanceError):
        v2.decide(weak.receipt_uid, decision.model_copy(update={"request_uid": uuid4()}))


def test_legacy_first_and_changed_reference(owner, business):
    legacy = owner.admit(document(business))
    v2 = Documents(owner.finance, owner.scope)
    existing = v2.admit(command(business), **ORIGIN)
    assert existing.status == "existing" and existing.target_uid == legacy.target_uid
    duplicate = v2.admit(
        command(business, reference="Other", content=invoice_pdf("A-104")), **ORIGIN
    )
    assert duplicate.status == "review" and "reference" in duplicate.differences
    assert "separate" not in v2.detail(duplicate.receipt_uid).actions


def test_migrating_event(owner, business):
    old = document(business, source="drive")
    admitted = owner.admit(old)
    v2 = Documents(owner.finance, owner.scope)
    new = command(business, event_uid=old.event_uid, installation_uid=old.installation_uid)
    recovered = v2.admit(new, legacy_source="drive", **ORIGIN)
    assert recovered.receipt_uid == admitted.receipt_uid
    assert recovered.target_uid == admitted.target_uid
    assert len(v2.history(target_kind="invoice", target_uid=admitted.target_uid).items) == 1
    with pytest.raises(FinanceError):
        v2.admit(
            command(
                business,
                event_uid=old.event_uid,
                installation_uid=old.installation_uid,
                content=invoice_pdf("changed"),
            ),
            legacy_source="drive",
            **ORIGIN,
        )


def test_permission_scope_and_preflight_replay(owner, business):
    from src.erp.finance.service import Service

    writer = Documents(owner.finance, owner.scope)
    command1 = command(business, reference=None)
    saved = writer.admit(command1, **ORIGIN)
    replay = writer.admit(
        command1.model_copy(update={"request_uid": uuid4(), "execute": False}), **ORIGIN
    )
    assert replay.status == "ready" and not replay.original_confirmed
    reader = Documents(
        Service(owner.store, uuid4(), {"finance.read"}, owner.finance.dependencies), owner.scope
    )
    projection = reader.detail(saved.receipt_uid)
    assert not projection.can_download_original and not projection.actions
    with pytest.raises(FinanceError) as error:
        reader.download(saved.receipt_uid, 1)
    assert error.value.status == 403
    other = Documents(
        Service(owner.store, uuid4(), owner.finance.capabilities, owner.finance.dependencies),
        owner.scope,
    )
    with pytest.raises(FinanceError) as error:
        other.operation(
            command1.request_uid, binding=FINANCE_DRIVE, installation=command1.installation_uid
        )
    assert error.value.status == 404
    assert not Documents(owner.finance, uuid4()).history(review=True).items


def test_company_isolation_and_stale_candidate(owner, business, records):
    other = records(
        "operating-companies",
        {
            "name": "Other buyer " + uuid4().hex[:8],
            "party_uid": business["party"]["uid"],
            "currency_uid": business["currency"]["uid"],
        },
    )
    receiver = Documents(owner.finance, owner.scope)
    accepted = receiver.admit(command(business), **ORIGIN)
    before = counts(owner.store)
    wrong = receiver.admit(command(business, default_operating_company_uid=other["uid"]), **ORIGIN)
    assert wrong.status == "review" and "buyer" in wrong.differences
    assert not wrong.candidates and wrong.target_uid is None
    assert not receiver.history(review=True, company=business["company"]["uid"]).items
    with pytest.raises(FinanceError) as error:
        receiver.history(
            target_kind="invoice", target_uid=accepted.target_uid, company=other["uid"]
        )
    assert error.value.status == 404

    rescan = receiver.admit(command(business, content=invoice_pdf("second scan")), **ORIGIN)
    candidate = receiver.detail(rescan.receipt_uid).candidates[0]
    decision = DecisionV2(
        action="link",
        request_uid=uuid4(),
        reason="Compared both originals",
        expected_version=rescan.version,
        target_kind=candidate.target_kind,
        target_uid=candidate.target_uid,
        expected_target_version=candidate.version,
    )
    with pytest.raises(FinanceError) as error:
        receiver.decide(wrong.receipt_uid, decision)
    assert error.value.status == 409
    with pytest.raises(FinanceError) as error:
        receiver.decide(
            rescan.receipt_uid,
            decision.model_copy(
                update={
                    "request_uid": uuid4(),
                    "expected_target_version": candidate.version + 1,
                }
            ),
        )
    assert error.value.status == 409
    assert receiver.detail(rescan.receipt_uid).version == rescan.version
    assert owner.files.download(accepted.target_uid)[1] == invoice_pdf("A-104")
    assert counts(owner.store) == before


def test_direct_intake_never_reprocesses_drive(owner, business, monkeypatch, tmp_path):
    """Both legacy and v2 originals veto a second dispatch, including on a late delivery."""
    from uuid import UUID

    import httpx
    from sqlalchemy import delete
    from tests.erp.base.document_fixture import Peer

    from src.erp.base.documents.contracts import Grant, Sync, Upload
    from src.erp.base.documents.intelligence import Intelligence
    from src.erp.base.documents.service import Intake
    from src.erp.base.metatables import Document, DocumentOutbox, DocumentRevision
    from src.erp.finance.direct_originals import confirmed_original

    monkeypatch.setenv("ERP_BASE_ORIGINALS_DIR", str(tmp_path / "direct"))
    company = UUID(business["company"]["uid"])
    grant = Grant(
        environment_uid=owner.scope,
        actor_uid=owner.finance.actor_uid,
        installation_uid=uuid4(),
        companies=[company],
        writable=True,
        purpose="purchase-review",
        profile="purchase-documents@v1",
        policy="office-purchases-visual@1",
    )
    peer = Peer(grant)
    intake = Intake(
        owner.base,
        owner.scope,
        grant,
        lambda key, digest: confirmed_original(owner.store, owner.scope, key, digest),
        intelligence=Intelligence(grant, transport=httpx.MockTransport(peer)),
    )

    def upload(line):
        return intake.register(
            Upload(
                request_uid=uuid4(),
                operating_company_uid=company,
                expected_head_revision=0,
                media_type="application/pdf",
                content_base64=b64encode(invoice_pdf(line)).decode(),
            )
        )

    try:
        # A different company and Environment must not see the original.
        legacy = document(business, source="drive")
        receipt = owner.admit(legacy)
        assert receipt.original_confirmed and receipt.target_uid
        assert not confirmed_original(owner.store, uuid4(), company, legacy.original_sha256)
        assert not confirmed_original(owner.store, owner.scope, uuid4(), legacy.original_sha256)
        before = counts(owner.store)
        assert upload("A-104").status == "duplicate"
        pending = upload("receipt")
        assert pending.status == "queued"
        v2 = Documents(owner.finance, owner.scope).admit(
            command(business, reference=None), **ORIGIN
        )
        assert v2.status == "review" and v2.original_confirmed
        assert upload("receipt").status == "duplicate"
        result = intake.sync(
            pending.document_uid, 1, Sync(operating_company_uid=company, expected_version=1)
        )
        assert result.status == "duplicate" and not peer.calls
        assert owner.files.download(receipt.target_uid)[1] == invoice_pdf("A-104")
        assert counts(owner.store) == before
    finally:
        docs = select(Document.uid).where(Document.operating_company_uid == company)
        revisions = select(DocumentRevision.uid).where(DocumentRevision.document_uid.in_(docs))
        owner.base.store.write(
            [
                delete(DocumentOutbox).where(DocumentOutbox.revision_uid.in_(revisions)),
                delete(DocumentRevision).where(DocumentRevision.document_uid.in_(docs)),
                delete(Document).where(Document.operating_company_uid == company),
            ]
        )
