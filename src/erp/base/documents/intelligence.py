"""Small consumer of released HTTP v1. Never follow links or return private payloads."""

import json
from hashlib import sha256
from uuid import UUID

import httpx

BASE = "http://127.0.0.1:8001/api/document-intelligence/v1/"
PENDING = {"queued", "running", "retry_wait", "waiting_provider"}
RESULT = "document-result@v1"


class Rejected(Exception):
    """Terminal protocol or integrity failure."""


class Retry(Exception):
    def __init__(self, seconds=5):
        self.seconds = seconds


def check(ok):
    if not ok:
        raise Rejected()


def uid(value):
    canonical = str(UUID(value))
    check(value == canonical)
    return canonical


def bounded_delay(value):
    if isinstance(value, str) and value.isdecimal() and len(value) <= 8:
        value = int(value)
    check(type(value) is int and 0 <= value <= 86400)
    return max(1, value)


def accepted_policy(caps, grant, row):
    spec = grant.extraction
    profile = caps["profiles"][grant.profile]
    check(type(caps["api_version"]) is int and caps["api_version"] == 1)
    check({"submit", "read"} <= set(caps["roles"]) and RESULT in caps["result_versions"])
    check(row["source"] in caps["inputs"] and profile["template"] == "purchase")
    check(set(spec["fields"]) <= set(profile["fields"]))
    (policy,) = [p for p in caps["policies"] if p["ref"] == grant.policy]
    check(grant.profile in policy["profiles"] and grant.purpose in policy["purposes"])
    check(row["media_type"] in policy["media"])
    check(row["byte_length"] <= min(caps["max_bytes"], policy["max_bytes"]))
    pages = caps["max_pdf_pages"] if row["media_type"] == "application/pdf" else caps["max_images"]
    check(row["page_count"] <= min(pages, policy["max_pages"]))


def verified_result(result, grant, row, refs):
    """Check selection and complete ordered page coverage before retaining a run link."""
    provenance = result["provenance"]
    check(
        result["schema_version"] == RESULT and result["document_uid"] == refs["remote_document_uid"]
    )
    check(
        result["version_uid"] == refs["remote_version_uid"] and result["run_uid"] == refs["run_uid"]
    )
    check(result["content_sha256"] == row["content_sha256"])
    check(type(result["page_count"]) is int and result["page_count"] == row["page_count"])
    check(provenance["policy"] == grant.policy and provenance["profile"] == grant.profile)
    pages = list(range(1, row["page_count"] + 1))
    check([page["page"] for page in provenance["pages"]] == pages)
    check(isinstance(result["warning_codes"], list))
    review = bool(result["warning_codes"])
    covered = []
    for segment in result["segments"]:
        span = segment["pages"]
        check(span and all(type(p) is int for p in span))
        key = f"segment-v1/{row['content_sha256']}/{span[0]}/{span[-1]}"
        check(segment["segment_id"] == sha256(key.encode()).hexdigest())
        check(
            segment["classification"]
            in {
                "supplier_invoice",
                "credit_note",
                "purchase_receipt",
                "inspection",
                "unrelated",
                "uncertain",
            }
        )
        check(isinstance(segment["warning_codes"], list))
        check(isinstance(segment["fields"], dict) and isinstance(segment["line_items"], list))
        check(set(segment["fields"]) <= set(grant.extraction["fields"]))
        check(not segment["line_items"])
        review |= bool(segment["warning_codes"] or segment["classification"] == "uncertain")
        covered.extend(span)
    check(covered == pages)
    return review


class Intelligence:
    def __init__(self, grant, *, transport=None):
        self.grant = grant
        self.transport = transport

    def request(self, client, path, *, key=None, expected=200, **kwargs):
        headers = {"X-DI-Installation-UID": str(self.grant.installation_uid)}
        if key:
            headers["Idempotency-Key"] = key
        with client.stream("POST" if key else "GET", path, headers=headers, **kwargs) as response:
            if (
                response.status_code in {408, 429}
                or response.status_code >= 500
                or (not key and response.status_code == 202)
            ):
                raise Retry(bounded_delay(response.headers.get("Retry-After", "5")))
            check(response.status_code == expected)
            check(response.headers.get("content-type", "").split(";")[0] == "application/json")
            check(response.headers.get("content-encoding", "identity") == "identity")
            raw = bytearray()
            for chunk in response.iter_bytes():
                check(len(raw) + len(chunk) <= 4_000_000)
                raw.extend(chunk)
            obj = json.loads(raw)
            check(isinstance(obj, dict))
            delay = response.headers.get("Retry-After")
            if delay is not None:
                obj["retry_after"] = max(
                    bounded_delay(delay), bounded_delay(obj.get("retry_after") or 0)
                )
            return obj

    def check_run(self, run, refs):
        check(
            run["version_uid"] == refs["remote_version_uid"] and run["run_uid"] == refs["run_uid"]
        )
        batch = uid(run["batch_uid"])
        check(refs.get("batch_uid") in (None, batch))
        check(
            run["preview"] is False and all(run[k] == v for k, v in self.grant.extraction.items())
        )
        check(isinstance(run["warning_codes"], list) and type(run["result_available"]) is bool)
        refs["batch_uid"] = batch

    def advance(self, row, content, refs, before_submit):
        """One bounded attempt. Recover by source revision even after key expiry."""
        try:
            with httpx.Client(
                base_url=BASE,
                timeout=10,
                trust_env=False,
                follow_redirects=False,
                headers={"Accept-Encoding": "identity"},
                transport=self.transport,
            ) as client:
                accepted_policy(self.request(client, "capabilities/"), self.grant, row)
                if not refs.get("remote_document_uid"):
                    document = "erp-" + str(row["document_uid"])
                    head = self.request(
                        client, "documents/", key=document, json={"external_key": document}
                    )
                else:
                    head = self.request(client, f"documents/{refs['remote_document_uid']}/")
                    check(head["document_uid"] == refs["remote_document_uid"])
                check(
                    type(head["head_revision"]) is int
                    and head["head_revision"] == 0
                    and head["head_version_uid"] is None
                )
                refs["remote_document_uid"] = uid(head["document_uid"])
                return self.version(client, row, content, refs, before_submit)
        except (httpx.TransportError, TimeoutError):
            raise Retry() from None
        except (KeyError, ValueError, TypeError, AttributeError, IndexError):
            raise Rejected() from None

    def version(self, client, row, content, refs, before_submit):
        document = refs["remote_document_uid"]
        versions = f"documents/{document}/versions/"
        source = "revision-" + str(row["revision"])
        metadata = dict(
            source_revision=source,
            content_sha256=row["content_sha256"],
            byte_length=row["byte_length"],
            media_type=row["media_type"],
        )

        def lookup():
            page = self.request(client, versions, params={"source_revision": source})
            check(page["next_cursor"] is None and isinstance(page["items"], list))
            return page["items"]

        items = lookup()
        accepted = None
        if not items:
            check(not refs.get("remote_version_uid") and not refs.get("run_uid"))
            before_submit()
            meta = dict(
                **metadata,
                expected_head_revision=0,
                advance_head=False,
                extraction=self.grant.extraction,
                input={"kind": row["source"]},
            )
            if row["source"] == "artifact":
                meta["input"].update(
                    artifact_uid=str(row["original_uid"]),
                    artifact_revision="sha256:" + row["content_sha256"],
                )
                kwargs = {"json": meta}
            else:
                kwargs = dict(
                    data={"metadata": json.dumps(meta)},
                    files={"file": ("original", content, row["media_type"])},
                )
            accepted = self.request(
                client, versions, key="version-" + str(row["uid"]), expected=202, **kwargs
            )
            check(
                accepted["document_uid"] == document
                and accepted["head_revision"] == 0
                and accepted["head_version_uid"] is None
            )
            items = lookup()
            if not items:
                raise Retry()
        (item,) = items
        check(type(item["page_count"]) is int and type(item["byte_length"]) is int)
        check(item["document_uid"] == document and item["page_count"] == row["page_count"])
        check(all(item[k] == v for k, v in metadata.items()))
        version = uid(item["version_uid"])
        run = uid(item["implicit_run_uid"])
        check(
            refs.get("remote_version_uid") in (None, version) and refs.get("run_uid") in (None, run)
        )
        refs.update(remote_version_uid=version, run_uid=run)
        path = f"extractions/{run}/"
        status = accepted if accepted else self.request(client, path)
        self.check_run(status, refs)
        if status["status"] in PENDING:
            check(not status["result_available"])
            return "processing", bounded_delay(status["retry_after"] or 5)
        if status["status"] == "needs_review" and not status["result_available"]:
            return "review", None
        check(status["status"] in ("completed", "needs_review") and status["result_available"])
        result = self.request(client, path + "result/")
        review = verified_result(result, self.grant, row, refs)
        refs["result_uid"] = run
        if (
            review
            or status["status"] == "needs_review"
            or status["warning_codes"]
            or status["error_code"]
        ):
            return "review", None
        return "succeeded", None
