"""Private, synthetic HTTP v1 peer. No service imports, credentials or provider calls."""

import json
from hashlib import sha256
from uuid import uuid4

import httpx

from src.erp.base.documents.contracts import MEDIA
from src.erp.base.documents.intelligence import Intelligence


class Peer:
    def __init__(self, grant):
        self.grant = grant
        self.documents = {}
        self.history = {}
        self.runs = {}
        self.results = {}
        self.keys = []
        self.calls = []
        self.fail = False
        self.submissions = []
        self.retry_after = None
        self.before_result = None
        self.warning = False

    def install(self, monkeypatch):
        monkeypatch.setattr(
            "src.erp.base.documents.service.Intelligence",
            lambda grant: Intelligence(grant, transport=httpx.MockTransport(self)),
        )

    def __call__(self, r):
        assert r.headers["X-DI-Installation-UID"] == str(self.grant.installation_uid)
        assert not {"authorization", "cookie"} & set(r.headers)
        assert r.url.host == "127.0.0.1" and r.url.port == 8001
        path = r.url.path.removeprefix("/api/document-intelligence/v1/")
        assert path != r.url.path
        self.calls.append(path)
        if r.method == "POST":
            self.keys.append(r.headers["Idempotency-Key"])
        if path == "capabilities/":
            return httpx.Response(
                200,
                json=dict(
                    api_version=1,
                    roles=["submit", "read"],
                    profiles={
                        self.grant.profile: dict(
                            template="purchase", fields=self.grant.extraction["fields"]
                        )
                    },
                    policies=[
                        dict(
                            ref=self.grant.policy,
                            profiles=[self.grant.profile],
                            purposes=[self.grant.purpose],
                            media=MEDIA,
                            max_bytes=2000000,
                            max_pages=100,
                            mode="page_images",
                        )
                    ],
                    inputs=["artifact", "upload"],
                    result_versions=["document-result@v1"],
                    max_bytes=2000000,
                    max_pdf_pages=100,
                    max_images=8,
                ),
            )
        if path == "documents/":
            key = json.loads(r.content)["external_key"]
            assert key == self.keys[-1]
            return httpx.Response(
                200,
                json=self.documents.setdefault(
                    key, dict(document_uid=str(uuid4()), head_revision=0, head_version_uid=None)
                ),
            )
        if path.startswith("documents/"):
            if path.count("/") == 2:
                return httpx.Response(
                    200,
                    json=next(
                        v
                        for v in self.documents.values()
                        if v["document_uid"] == path.split("/")[1]
                    ),
                )
            _, document, suffix, _ = path.split("/")
            assert suffix == "versions"
            if r.method == "GET":
                item = self.history.get((document, r.url.params["source_revision"]))
                return httpx.Response(
                    200, json=dict(items=[item] if item else [], next_cursor=None, last_cursor=None)
                )
            if r.headers["content-type"] == "application/json":
                meta = json.loads(r.content)
                assert meta["input"]["kind"] == "artifact"
            else:
                meta = json.loads(r.content.split(b"\r\n\r\n", 1)[1].split(b"\r\n", 1)[0])
                raw = r.content.split(b"\r\n\r\n", 2)[2][: meta["byte_length"]]
                assert (
                    meta["input"]["kind"] == "upload"
                    and sha256(raw).hexdigest() == meta["content_sha256"]
                )
            assert meta["advance_head"] is False and meta["expected_head_revision"] == 0
            assert meta["extraction"] == self.grant.extraction
            self.submissions.append(meta)
            run, version = str(uuid4()), str(uuid4())
            key = (document, meta["source_revision"])
            assert key not in self.history
            self.history[key] = dict(
                document_uid=document,
                version_uid=version,
                implicit_run_uid=run,
                page_count=1,
                **{
                    k: meta[k]
                    for k in ("content_sha256", "byte_length", "media_type", "source_revision")
                },
            )
            status = dict(
                run_uid=run,
                version_uid=version,
                batch_uid=str(uuid4()),
                **self.grant.extraction,
                status="completed",
                result_available=True,
                retry_after=None,
                error_code=None,
                warning_codes=[],
                preview=False,
                stage="completed",
                attempt_count=1,
                created=0,
            )
            self.runs[run] = status
            digest = meta["content_sha256"]
            citation = dict(
                citation_uid=str(uuid4()), page=1, start=None, end=None, bbox=[0.1, 0.2, 0.7, 0.8]
            )
            self.results[run] = dict(
                schema_version="document-result@v1",
                document_uid=document,
                version_uid=version,
                run_uid=run,
                content_sha256=digest,
                page_count=1,
                warning_codes=["verify"] if self.warning else [],
                provenance=dict(
                    policy=self.grant.policy,
                    profile=self.grant.profile,
                    pages=[
                        dict(
                            page=1,
                            method="page_images",
                            text_sha256=None,
                            image_sha256=digest,
                            render=None,
                        )
                    ],
                    request_uid=str(uuid4()),
                    conversation_uid=str(uuid4()),
                    provider="synthetic",
                    model="fixture",
                    sdk_version="test",
                    settings_digest="0" * 64,
                    task_version="document@1",
                    usage={},
                    decoder="test",
                ),
                segments=[
                    dict(
                        pages=[1],
                        segment_id=sha256(f"segment-v1/{digest}/1/1".encode()).hexdigest(),
                        warning_codes=[],
                        classification="purchase_receipt",
                        confidence=None,
                        citations=[citation],
                        line_items=[],
                        fields={
                            "supplier_name": {
                                "value": "PRIVATE TEST MERCHANT",
                                "confidence": None,
                                "citations": [citation],
                            }
                        },
                    )
                ],
            )
            if self.fail:
                raise httpx.ReadTimeout("Lost version receipt")
            accepted = dict(
                status,
                head_revision=0,
                head_version_uid=None,
                document_uid=document,
                status_url="https://invalid.invalid",
                results_url="https://invalid.invalid",
                job_uid=None,
                job_run_uid=None,
            )
            if self.retry_after:
                accepted.update(
                    status="queued", result_available=False, retry_after=self.retry_after
                )
            return httpx.Response(202, json=accepted)
        assert path.startswith("extractions/")
        run = path.split("/")[1]
        if path.endswith("/result/"):
            if self.before_result:
                self.before_result(self.results[run])
            return httpx.Response(200, json=self.results[run])
        return httpx.Response(200, json=self.runs[run])
