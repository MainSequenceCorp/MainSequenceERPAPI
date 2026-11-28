"""Finance owns original bill evidence and its authorization boundary."""

import base64
import os
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, build_opener
from uuid import UUID, uuid5

from erp_mail_contracts.commands import INVOICE_FILE_MAX_BYTES, InvoiceFileUpload

from mainsequence.client import Artifact
from mainsequence.client.exceptions import ApiError, DoesNotExist
from src.erp.module_access import admission
from src.erp.user_preferences.scope import configured_scope

from .errors import FinanceError

BUCKET_NAME = "erp-finance-invoice-files"
FILE_SIGNATURES = {
    "application/pdf": b"%PDF-",
    "image/png": b"\x89PNG\r\n\x1a\n",
    "image/jpeg": b"\xff\xd8\xff",
}


def missing_file():
    return FinanceError(404, "invoice_file_missing", "The original invoice file is unavailable")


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
        values = {"invoice_file": descriptor}
        version = bill["version"]
        return [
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
        descriptor = bill["invoice_file"]
        if bill["kind"] != "vendor" or not descriptor:
            raise missing_file()
        data = self.artifacts().read(descriptor["artifact_uid"])
        if sha256(data).hexdigest() != descriptor["sha256"]:
            raise storage_unavailable()
        return descriptor, data
