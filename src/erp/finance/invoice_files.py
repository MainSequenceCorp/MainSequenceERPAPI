"""Invoice document storage, history and invoice-scoped authorization."""

import base64
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, build_opener
from uuid import UUID, uuid5

from erp_mail_contracts.commands import INVOICE_FILE_MAX_BYTES, InvoiceFileUpload
from sqlalchemy import insert, select

from mainsequence.client import Artifact
from mainsequence.client.exceptions import ApiError, DoesNotExist
from metatables.compiled_sql.v1 import GuardedStatement
from src.erp.base.metatables import OperatingCompany
from src.erp.module_access import admission
from src.erp.user_preferences.scope import configured_scope

from .errors import FinanceError
from .metatables import EmployeeExpense, InvoiceDocumentChange


def expense_guards(bill, descriptor):
    """Serialize a posted original against expense claims in the same operating company."""
    if not descriptor or not bill.get("operating_company_uid"):
        return []
    company = UUID(str(bill["operating_company_uid"]))
    return [
        GuardedStatement(
            select(OperatingCompany.uid).where(OperatingCompany.uid == company).with_for_update(),
            expect_rows=1, label="invoice_company",
        ),
        GuardedStatement(
            select(EmployeeExpense.uid).where(
                EmployeeExpense.operating_company_uid == company,
                EmployeeExpense.state != "draft",
                EmployeeExpense.original_document["sha256"].as_string() == descriptor["sha256"],
            ).with_for_update(),
            expect_rows=0, label="invoice_original_already_claimed",
        ),
    ]

BUCKET_NAME = "erp-finance-invoice-files"
FILE_SIGNATURES = {
    "application/pdf": b"%PDF-",
    "image/png": b"\x89PNG\r\n\x1a\n",
    "image/jpeg": b"\xff\xd8\xff",
}


def missing_file():
    return FinanceError(404, "invoice_file_missing", "The original invoice file is unavailable")


def missing_document():
    return FinanceError(404, "invoice_document_missing", "The supporting document is unavailable")


def storage_unavailable():
    return FinanceError(
        503,
        "invoice_file_unavailable",
        "Original invoice file storage is unavailable. Retry to check the result.",
    )


def file_conflict():
    return FinanceError(
        409, "invoice_file_conflict", "This bill already has a different original invoice file"
    )


@dataclass(frozen=True)
class OriginalInvoice:
    filename: str
    media_type: str
    content: bytes = field(repr=False)
    digest: str

    @classmethod
    def from_upload(cls, upload: InvoiceFileUpload):
        filename = upload.filename
        if (
            not filename.strip()
            or filename in {".", ".."}
            or any(char in "/\\" or not char.isprintable() for char in filename)
        ):
            raise FinanceError(
                422,
                "invalid_invoice_file",
                "Use the original filename without a path or control characters",
            )
        try:
            content = base64.b64decode(upload.content_base64, validate=True)
        except ValueError:
            raise FinanceError(
                422, "invalid_invoice_file", "The original invoice file has invalid Base64"
            ) from None
        if len(content) > INVOICE_FILE_MAX_BYTES:
            raise FinanceError(
                413, "invoice_file_too_large", "The original invoice file must be 2 MB or smaller"
            )
        if not content.startswith(FILE_SIGNATURES[upload.media_type]):
            raise FinanceError(
                422,
                "invalid_invoice_file",
                "The file contents must match the selected PDF, PNG or JPEG media type",
            )
        return cls(filename, upload.media_type, content, sha256(content).hexdigest())

    def descriptor(self, artifact_uid):
        return {
            "artifact_uid": str(artifact_uid),
            "filename": self.filename,
            "media_type": self.media_type,
            "sha256": self.digest,
        }


class RejectArtifactRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class PlatformInvoiceArtifacts:
    def __init__(self, scope):
        self.scope = scope

    def check(self, artifact):
        if (
            str(artifact.organization_environment_uid) != str(self.scope)
            or artifact.bucket_name != BUCKET_NAME
            or not artifact.uid
        ):
            raise missing_file()
        return artifact

    def store(self, name, original):
        try:
            matches = [
                artifact
                for artifact in Artifact.filter(name=name, timeout=10)
                if artifact.bucket_name == BUCKET_NAME and artifact.name == name
            ]
            if len(matches) > 1:
                raise storage_unavailable()
            if matches:
                uid = self.check(matches[0]).uid
                if self.read(uid) != original.content:
                    raise storage_unavailable()
                return uid
            # The SDK can replace an Artifact by name. The name includes the
            # content digest, so concurrent writes to it carry identical bytes.
            with TemporaryDirectory(prefix="finance-invoice-") as directory:
                path = Path(directory) / "original"
                path.write_bytes(original.content)
                artifact = self.check(Artifact.upload_file(path, name, BUCKET_NAME))
                if artifact.name != name:
                    raise storage_unavailable()
                return artifact.uid
        except (ApiError, OSError, ValueError):
            raise storage_unavailable() from None

    def read(self, uid):
        try:
            artifact = self.check(Artifact.get_by_uid(str(uid), timeout=10))
            if artifact.uid != str(uid):
                raise missing_file()
            url = artifact.content
            if not isinstance(url, str):
                raise storage_unavailable()
            target = urlsplit(url)
            if (
                target.scheme != "https"
                or not target.hostname
                or target.username
                or target.password
            ):
                raise storage_unavailable()
            # Resolve the signed URL directly without the authenticated SDK
            # session or a client that logs request URLs.
            with build_opener(RejectArtifactRedirect).open(url, timeout=15) as response:
                data = response.read(INVOICE_FILE_MAX_BYTES + 1)
            if len(data) > INVOICE_FILE_MAX_BYTES:
                raise storage_unavailable()
            return data
        except DoesNotExist:
            raise missing_file() from None
        except (ApiError, OSError, ValueError):
            raise storage_unavailable() from None


class LocalInvoiceArtifacts:
    """Disk storage for verified MetaTables local runs, partitioned by local scope."""

    def __init__(self, scope):
        self.scope = UUID(str(scope))
        root = Path(os.environ.get("FINANCE_LOCAL_ARTIFACT_DIR", ".local/finance-invoice-files"))
        self.directory = root / str(self.scope)

    def store(self, name, original):
        uid = uuid5(self.scope, name)
        path = self.directory / str(uid)
        try:
            self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            # Readers see either the whole original or no file, even on concurrent retries.
            with NamedTemporaryFile(dir=self.directory) as temporary:
                temporary.write(original.content)
                temporary.flush()
                try:
                    os.link(temporary.name, path)
                except FileExistsError:
                    if self.read(uid) != original.content:
                        raise storage_unavailable()
        except OSError:
            raise storage_unavailable() from None
        return uid

    def read(self, uid):
        try:
            with (self.directory / str(UUID(str(uid)))).open("rb") as file:
                data = file.read(INVOICE_FILE_MAX_BYTES + 1)
        except FileNotFoundError:
            raise missing_file() from None
        except OSError:
            raise storage_unavailable() from None
        if len(data) > INVOICE_FILE_MAX_BYTES:
            raise storage_unavailable()
        return data


class InvoiceFiles:
    def __init__(self, finance, *, scope=None):
        self.finance = finance
        self.scope = scope

    def artifacts(self):
        local = self.finance.store.local_only
        current = admission.get()
        scope = (
            self.scope
            if self.scope is not None
            else (
                current.scope
                if current
                else self.finance.store.data_source_uid
                if local
                else configured_scope()
            )
        )
        return LocalInvoiceArtifacts(scope) if local else PlatformInvoiceArtifacts(scope)

    def stage(self, uid, original):
        name = f"invoice-{UUID(str(uid)).hex}-{original.digest}"
        return original.descriptor(self.artifacts().store(name, original))

    def link_steps(self, bill, descriptor):
        from .document_guards import delivery_guards

        values = {"invoice_file": descriptor}
        version = bill["version"]
        return [
            *delivery_guards(
                self.finance, bill.get("operating_company_uid"), scope=self.scope,
                digest=descriptor["sha256"], target=bill["uid"],
            ),
            *(expense_guards(bill, descriptor) if bill["state"] == "posted" else []),
            self.finance.guard("invoices", bill, version, values),
            self.finance.audit("invoices", bill["uid"], "attach-invoice-file", version + 1, values),
        ]

    @staticmethod
    def already_attached(bill, original):
        current = bill["invoice_file"]
        if current and current["sha256"] != original.digest:
            raise file_conflict()
        return bool(current)

    def attach(self, uid, original, *, expected_version=None, guards=lambda: ()):
        self.finance.require("finance.write")
        bill = self.finance.get("invoices", uid)
        if bill["kind"] != "vendor":
            raise missing_file()
        if self.already_attached(bill, original):
            return bill
        if expected_version is not None and expected_version != bill["version"]:
            raise FinanceError(
                409,
                "conflict",
                "The bill changed. Reload it before attaching the original invoice file",
            )
        steps = list(guards())
        descriptor = self.stage(uid, original)
        try:
            self.finance.transact([*steps, *self.link_steps(bill, descriptor)])
        except FinanceError as error:
            if error.code != "conflict":
                raise
            bill = self.finance.get("invoices", uid)
            if not self.already_attached(bill, original):
                raise
            return bill
        return self.finance.get("invoices", uid)

    def download(self, uid):
        bill = self.finance.get("invoices", uid)
        descriptor = self.active_document(bill, self.original_uid(uid))
        if bill["kind"] != "vendor" or descriptor is None:
            raise missing_file()
        return self.read_bytes(descriptor)

    @staticmethod
    def original_uid(uid):
        return uuid5(UUID(str(uid)), "original-invoice-file")

    def active_document(self, bill, document_uid):
        model = InvoiceDocumentChange
        rows = self.finance.store.read(
            select(model.descriptor)
            .where(
                model.invoice_uid == UUID(bill["uid"]),
                model.document_uid == document_uid,
                model.invoice_version <= bill["version"],
            )
            .order_by(model.invoice_version.desc())
            .limit(1)
        )
        if rows:
            return rows[0]["descriptor"]
        return bill["invoice_file"] if document_uid == self.original_uid(bill["uid"]) else None

    def list_documents(self, uid):
        uid = UUID(str(uid))
        bill = self.finance.get("invoices", uid)
        original_uid = str(self.original_uid(uid))
        documents = {original_uid: bill["invoice_file"]} if bill["invoice_file"] else {}
        table = InvoiceDocumentChange.__table__
        newer = table.alias("later_invoice_document_change")
        query = (
            select(table.c.document_uid, table.c.descriptor)
            .where(
                table.c.invoice_uid == uid,
                table.c.invoice_version <= bill["version"],
                ~select(newer.c.uid)
                .where(
                    newer.c.invoice_uid == table.c.invoice_uid,
                    newer.c.document_uid == table.c.document_uid,
                    newer.c.invoice_version > table.c.invoice_version,
                    newer.c.invoice_version <= bill["version"],
                )
                .exists(),
            )
            .order_by(table.c.document_uid)
            .limit(100)
        )
        after = None
        while True:
            rows = self.finance.store.read(
                query if after is None else query.where(table.c.document_uid > after)
            )
            for row in rows:
                if row["descriptor"] is None:
                    documents.pop(row["document_uid"], None)
                else:
                    documents[row["document_uid"]] = row["descriptor"]
            if len(rows) < 100:
                break
            after = UUID(rows[-1]["document_uid"])
        items = [
            {
                "uid": document_uid,
                "original": document_uid == original_uid,
                **{name: descriptor[name] for name in ("filename", "media_type", "sha256")},
            }
            for document_uid, descriptor in documents.items()
        ]
        return {"items": items, "invoice_version": bill["version"]}

    def download_document(self, uid, document_uid):
        descriptor = self.active_document(
            self.finance.get("invoices", uid), UUID(str(document_uid))
        )
        if descriptor is None:
            raise missing_document()
        return self.read_bytes(descriptor)

    def read_bytes(self, descriptor):
        data = self.artifacts().read(descriptor["artifact_uid"])
        if sha256(data).hexdigest() != descriptor["sha256"]:
            raise storage_unavailable()
        return descriptor, data

    def change_document(
        self, uid, document_uid, action, request_uid, expected_version, original=None
    ):
        self.finance.require("finance.write")
        uid, document_uid, request_uid = (
            UUID(str(value)) for value in (uid, document_uid, request_uid)
        )
        bill = self.finance.get("invoices", uid)
        if self.document_replay(uid, document_uid, action, request_uid, original):
            return self.finance.get("invoices", uid)
        if action == "add" and document_uid == self.original_uid(uid):
            raise FinanceError(409, "request_conflict", "This document request is already in use.")
        if expected_version != bill["version"]:
            raise FinanceError(
                409, "conflict", "The invoice changed. Reload it before changing documents."
            )
        if action != "add" and self.active_document(bill, document_uid) is None:
            raise missing_document()
        descriptor = self.stage(uid, original) if original else None
        from .document_guards import delivery_guards

        guards = delivery_guards(
            self.finance, bill.get("operating_company_uid"), scope=self.scope,
            digest=original.digest, target=uid,
        ) if original and bill["kind"] == "vendor" else []
        try:
            self.finance.transact(
                [
                    *guards,
                    self.finance.guard("invoices", bill, expected_version, {}),
                    insert(InvoiceDocumentChange).values(
                        uid=request_uid,
                        invoice_uid=uid,
                        document_uid=document_uid,
                        invoice_version=expected_version + 1,
                        action=action,
                        descriptor=descriptor,
                        actor_uid=self.finance.actor_uid,
                        occurred_at=datetime.now(timezone.utc),
                    ),
                    self.finance.audit(
                        "invoices",
                        uid,
                        f"{action}-invoice-document",
                        expected_version + 1,
                        ["supporting_documents"],
                    ),
                ]
            )
        except FinanceError as error:
            if error.code not in {"conflict", "constraint_conflict"} or not self.document_replay(
                uid, document_uid, action, request_uid, original
            ):
                raise
        return self.finance.get("invoices", uid)

    def document_replay(self, uid, document_uid, action, request_uid, original):
        model = InvoiceDocumentChange
        rows = self.finance.store.read(select(model.__table__).where(model.uid == request_uid))
        if not rows:
            return False
        row = rows[0]
        descriptor = row["descriptor"] or {}
        if (
            row["invoice_uid"] != str(uid)
            or row["document_uid"] != str(document_uid)
            or row["actor_uid"] != str(self.finance.actor_uid)
            or row["action"] != action
            or original is not None
            and (
                descriptor.get("sha256") != original.digest
                or descriptor.get("filename") != original.filename
                or descriptor.get("media_type") != original.media_type
            )
        ):
            raise FinanceError(409, "request_conflict", "This document request is already in use.")
        return True
