"""Private, immutable snapshots. No client-provided filesystem paths or download URLs."""

import base64
import os
import subprocess
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener
from uuid import UUID

from mainsequence.client import Artifact
from src.erp.base.service import BaseError
from src.erp.document_parser import verified_pages

from .contracts import MAX_BYTES, Snapshot


def invalid():
    return BaseError(422, "invalid_original", "Check the document format, size and original bytes")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def read_artifact(grant, company, uid, digest):
    """Recheck an exact object grant before the SDK or storage is contacted."""
    if grant.artifacts.get(company, {}).get(uid) != digest or not grant.artifact_hosts:
        raise BaseError(403, "artifact_denied", "This original is unavailable")
    try:
        artifact = Artifact.get_by_uid(str(uid), timeout=10)
        if str(artifact.uid) != str(uid) or str(artifact.organization_environment_uid) != str(
            grant.environment_uid
        ):
            raise ValueError
        target = urlsplit(artifact.content)
        if (
            target.scheme != "https"
            or target.hostname not in grant.artifact_hosts
            or target.username is not None
            or target.password is not None
            or target.port not in (443, None)
        ):
            raise ValueError
        # The SDK enforces signed-in object access. Never forward its credentials.
        with build_opener(ProxyHandler({}), NoRedirect).open(
            artifact.content, timeout=10
        ) as response:
            content = response.read(MAX_BYTES + 1)
        if sha256(content).hexdigest() != digest:
            raise ValueError
        return content
    except Exception:
        raise BaseError(403, "artifact_denied", "This original is unavailable") from None


def verify(grant, command):
    try:
        if isinstance(command, Snapshot):
            raw = read_artifact(
                grant,
                command.operating_company_uid,
                command.artifact_uid,
                command.artifact_revision.removeprefix("sha256:"),
            )
        else:
            raw = base64.b64decode(command.content_base64, validate=True)
            if base64.b64encode(raw).decode() != command.content_base64:
                raise invalid()
        if not 0 < len(raw) <= MAX_BYTES:
            raise invalid()
        return raw, sha256(raw).hexdigest(), verified_pages(command.media_type, raw)
    except (ValueError, subprocess.SubprocessError):
        raise invalid() from None


class Vault:
    """Single-user, local-only storage. Untrusted identifiers are canonical UUIDs."""

    def __init__(self, grant, company):
        root = Path(os.environ.get("ERP_BASE_ORIGINALS_DIR", ".local/base-originals"))
        self.directory = root / str(grant.environment_uid) / str(grant.actor_uid) / str(company)

    def store(self, uid, raw, digest):
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=self.directory) as tmp:
            tmp.write(raw)
            tmp.flush()
            try:
                os.link(tmp.name, self.directory / str(uid))
            except FileExistsError:
                pass
        self.read(uid, digest)

    def read(self, uid, digest):
        path = self.directory / str(UUID(str(uid)))
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as file:
            content = file.read(MAX_BYTES + 1)
        if len(content) > MAX_BYTES or sha256(content).hexdigest() != digest:
            raise invalid()
        return content
