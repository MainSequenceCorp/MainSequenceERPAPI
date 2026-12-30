"""One private original per revision, one durable extraction operation per original."""

import json
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from math import ceil
from uuid import UUID, uuid4, uuid5

from sqlalchemy import and_, func, insert, or_, select, update

from metatables.compiled_sql.v1 import GuardedStatement
from src.erp.base.metatables import Document, DocumentOutbox, DocumentRevision, OperatingCompany
from src.erp.base.service import BaseError
from src.erp.module_access import admitted_guards

from .contracts import Capabilities, Company, History, Revision, Snapshot
from .intelligence import Intelligence, Rejected, Retry
from .originals import Vault, read_artifact, verify

D = Document.__table__
R = DocumentRevision.__table__
O = DocumentOutbox.__table__
C = OperatingCompany.__table__
PENDING = {"queued", "processing", "retry"}
LEASE_SECONDS = 120


def fingerprint(values):
    return sha256(json.dumps(values, sort_keys=True, default=str).encode()).hexdigest()


def conflict():
    return BaseError(409, "document_changed", "Refresh the document and check its current version")


def missing():
    return BaseError(404, "document_unavailable", "This document is unavailable")


def now():
    return datetime.now(UTC)


def utc(value):
    dt = datetime.fromisoformat(value) if isinstance(value, str) else value
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def guard(query, expected=1):
    return GuardedStatement(query.with_for_update(), expect_rows=expected, label="direct_document")


class Duplicate(Exception):
    pass


class Intake:
    def __init__(self, base, scope, grant, confirmed, *, intelligence=None, guards=None):
        self.base = base
        self.store = base.store
        self.scope = scope
        self.grant = grant
        self.confirmed = confirmed
        self.guards = guards or (lambda: admitted_guards("base", self.store.data_source_uid))
        self.intelligence = intelligence or Intelligence(grant)
        base.require("base.read")
        if (
            not self.store.local_only
            or grant.actor_uid != base.actor_uid
            or grant.environment_uid != scope
        ):
            raise BaseError(403, "document_denied", "Check access to direct documents")
        self.writable = grant.writable and "base.write" in base.capabilities
        self.binding = fingerprint(
            [scope, base.actor_uid, grant.installation_uid, grant.extraction]
        )

    def capabilities(self):
        rows = self.store.read(
            select(C.c.uid, C.c.name)
            .where(C.c.uid.in_(self.grant.companies), C.c.archived_at.is_(None))
            .order_by(C.c.name, C.c.uid)
        )
        return Capabilities(
            enabled=bool(rows),
            companies=[Company(uid=r["uid"], display_name=r["name"]) for r in rows],
            can_upload=self.writable and bool(rows),
        )

    def company(self, company, *, write=False):
        if write and not self.writable:
            raise BaseError(403, "document_denied", "Check write access to direct documents")
        if company not in self.grant.companies:
            raise missing()
        query = select(C.c.uid).where(C.c.uid == company, C.c.archived_at.is_(None))
        if not self.store.read(query):
            raise missing()
        return query

    def scope_filter(self, company):
        return (
            D.c.environment_uid == self.scope,
            D.c.operating_company_uid == company,
            D.c.actor_uid == self.base.actor_uid,
        )

    def query(self, company):
        return (
            select(D.c.operating_company_uid, D.c.head_revision, D.c.number, R, O)
            .select_from(D.join(R).join(O))
            .where(*self.scope_filter(company))
        )

    def row(self, company, document, revision):
        rows = self.store.read(
            self.query(company).where(R.c.document_uid == document, R.c.revision == revision)
        )
        if not rows:
            raise missing()
        return rows[0]

    def project(self, row):
        head = row["head_revision"] == row["revision"]
        seconds = None
        if row["retry_at"]:
            seconds = max(0, ceil((utc(row["retry_at"]) - now()).total_seconds())) or None
        writable = self.writable and head
        return Revision(
            operating_company_uid=row["operating_company_uid"],
            document_uid=row["document_uid"],
            display_name=f"Document {row['number']}",
            revision=row["revision"],
            version=row["version"],
            is_head=head,
            source=row["source"],
            media_type=row["media_type"],
            byte_length=row["byte_length"],
            created_at=utc(row["created_at"]),
            status=row["status"],
            can_replace=writable,
            can_sync=writable
            and row["status"] in PENDING
            and seconds is None
            and row["binding_digest"] == self.binding,
            retry_after=seconds if head else None,
        )

    def history(self, company, document=None, page_index=0, page_size=25):
        self.company(company)
        query = self.query(company)
        if document:
            query = query.where(D.c.uid == document)
        else:
            query = query.where(R.c.revision == D.c.head_revision)
        total = self.store.read(select(func.count().label("n")).select_from(query.subquery()))[0][
            "n"
        ]
        if document and not total:
            raise missing()
        rows = self.store.read(
            query.order_by(R.c.created_at.desc(), R.c.revision.desc(), D.c.uid)
            .offset(page_index * page_size)
            .limit(page_size)
        )
        return History(
            items=[self.project(row) for row in rows],
            total=total,
            page_index=page_index,
            page_size=page_size,
        )

    def steps(self, company):
        return [*self.guards(), guard(self.company(company, write=True))]

    def register(self, command):
        company = command.operating_company_uid
        self.company(company, write=True)
        request = uuid5(self.scope, f"base-document/{self.base.actor_uid}/{command.request_uid}")
        request_digest = fingerprint(command.model_dump(mode="json"))

        def replay():
            rows = self.store.read(self.query(company).where(R.c.uid == request))
            if rows:
                if rows[0]["request_digest"] != request_digest:
                    raise conflict()
                return self.project(rows[0])

        if receipt := replay():
            if isinstance(command, Snapshot):
                read_artifact(
                    self.grant, company, command.artifact_uid, command.artifact_revision[7:]
                )
            return receipt
        document = command.document_uid or uuid4()
        revision = command.expected_head_revision + 1
        steps = self.steps(company)
        if command.document_uid:
            head = select(D.c.uid).where(
                *self.scope_filter(company),
                D.c.uid == document,
                D.c.head_revision == command.expected_head_revision,
            )
            if not self.store.read(head):
                raise conflict()
            steps.extend(
                [guard(head), update(D).where(D.c.uid == document).values(head_revision=revision)]
            )
        else:
            number = self.store.read(
                select(func.max(D.c.number).label("n")).where(
                    D.c.environment_uid == self.scope, D.c.operating_company_uid == company
                )
            )[0]["n"]
            steps.append(
                insert(D).values(
                    uid=document,
                    environment_uid=self.scope,
                    actor_uid=self.base.actor_uid,
                    operating_company_uid=company,
                    number=(number or 0) + 1,
                    head_revision=revision,
                )
            )
        raw, digest, pages = verify(self.grant, command)
        # A queued head is the only way to send those bytes. Never supersede it
        # with an identical, inert duplicate. An abandoned, unsent revision or a
        # failed verification cannot permanently block a later submission.
        originals = (
            select(R.c.uid)
            .select_from(D.join(R).join(O))
            .where(
                D.c.environment_uid == self.scope,
                D.c.operating_company_uid == company,
                R.c.content_sha256 == digest,
            )
        )
        pending = and_(D.c.head_revision == R.c.revision, O.c.status.in_(sorted(PENDING)))
        confirmed = self.confirmed(company, digest)
        if (
            not confirmed
            and command.document_uid
            and self.store.read(originals.where(R.c.document_uid == document, pending).limit(1))
        ):
            raise BaseError(
                409,
                "document_pending",
                "Check the current revision before replacing it with identical bytes",
            )
        existing = originals.where(
            or_(
                pending,
                O.c.status.in_(["succeeded", "review"]),
                and_(O.c.status.in_(["processing", "retry"]), O.c.remote_version_uid.is_not(None)),
            )
        ).limit(1)
        duplicate = confirmed or bool(self.store.read(existing))
        if not duplicate:
            steps.append(guard(existing, 0))
        snapshot = isinstance(command, Snapshot)
        original = command.artifact_uid if snapshot else uuid5(request, digest)
        Vault(self.grant, company).store(uuid5(request, digest), raw, digest)
        steps.extend(
            [
                insert(R).values(
                    uid=request,
                    document_uid=document,
                    revision=revision,
                    request_uid=command.request_uid,
                    request_digest=request_digest,
                    source="artifact" if snapshot else "upload",
                    original_uid=original,
                    content_sha256=digest,
                    media_type=command.media_type,
                    byte_length=len(raw),
                    page_count=pages,
                    created_at=now(),
                ),
                insert(O).values(
                    revision_uid=request,
                    version=1,
                    status="duplicate" if duplicate else "queued",
                    installation_uid=self.grant.installation_uid,
                    binding_digest=self.binding,
                ),
            ]
        )
        try:
            self.base.transact(steps)
        except BaseError as exc:
            if exc.status == 409 and (receipt := replay()):
                return receipt
            raise
        return self.project(self.row(company, document, revision))

    def transition(self, company, document, row, version, *, current, **values):
        key = UUID(str(row["uid"]))
        access = select(D.c.uid).where(*self.scope_filter(company), D.c.uid == document)
        if current:
            access = access.where(D.c.head_revision == row["revision"])
        operation = select(O.c.revision_uid).where(
            O.c.revision_uid == key,
            O.c.version == version,
            O.c.binding_digest == self.binding,
            O.c.installation_uid == self.grant.installation_uid,
        )
        self.base.transact(
            [
                *self.steps(company),
                guard(access),
                guard(operation),
                update(O).where(O.c.revision_uid == key).values(version=version + 1, **values),
            ]
        )

    def sync(self, document, revision, command):
        company = command.operating_company_uid
        self.company(company, write=True)
        row = self.row(company, document, revision)
        if row["version"] != command.expected_version or not self.project(row).can_sync:
            raise conflict()
        # Persist an expiring lease before any remote work. A lost worker can be
        # reclaimed with the same source revision, never an explicit extraction.
        self.transition(
            company,
            document,
            row,
            row["version"],
            current=True,
            status="processing",
            retry_at=now() + timedelta(seconds=LEASE_SECONDS),
        )
        lease = row["version"] + 1
        digest = row["content_sha256"]
        refs = {
            k: row[k] for k in ("remote_document_uid", "remote_version_uid", "batch_uid", "run_uid")
        }

        def before_submit():
            self.company(company, write=True)
            selected = self.row(company, document, revision)
            if selected["head_revision"] != revision or selected["version"] != lease:
                raise conflict()
            if self.confirmed(company, digest):
                raise Duplicate()

        try:
            before_submit()
            key = uuid5(UUID(str(row["uid"])), digest)
            raw = Vault(self.grant, company).read(key, digest)
            if row["source"] == "artifact":
                read_artifact(self.grant, company, UUID(str(row["original_uid"])), digest)
            status, delay = self.intelligence.advance(row, raw, refs, before_submit)
        except Duplicate:
            status, delay = "duplicate", None
        except Retry as retry:
            status, delay = "retry", retry.seconds
        except (Rejected, OSError):
            status, delay = "failed", None
        except BaseError as exc:
            if exc.code not in ("artifact_denied", "invalid_original"):
                raise
            status, delay = "failed", None

        # A late result belongs to this historical operation only. The document
        # head and every other revision are untouched, including on lease loss.
        self.transition(
            company,
            document,
            row,
            lease,
            current=False,
            status=status,
            retry_at=now() + timedelta(seconds=delay) if delay else None,
            **refs,
        )
        return self.project(self.row(company, document, revision))
