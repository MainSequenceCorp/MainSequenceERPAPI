"""Bound the parser independently from the authenticated API and reject partial media."""

import base64
import subprocess
import sys
from hashlib import sha256
from pathlib import Path

from .errors import FinanceError
from .invoice_files import INVOICE_FILE_MAX_BYTES, OriginalInvoice, storage_unavailable

MEDIA = {"application/pdf": "pdf", "image/png": "png", "image/jpeg": "jpg"}


def verified_original(command):
    if not command.original:
        return None
    media = command.original.media_type
    encoded = command.original.content_base64
    too_large = FinanceError(413, "original_too_large", "Use an original of at most 2 MB")
    if len(encoded) > ((INVOICE_FILE_MAX_BYTES + 2) // 3) * 4:
        raise too_large
    try:
        content = base64.b64decode(encoded, validate=True)
        if len(content) > INVOICE_FILE_MAX_BYTES:
            raise too_large
        if not content or base64.b64encode(content).decode() != encoded:
            raise ValueError
        digest = sha256(content).hexdigest()
        if digest != command.original_sha256:
            raise ValueError
        result = subprocess.run(
            [sys.executable, "-I", str(Path(__file__).with_name("document_parser.py")), media],
            input=content,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env={},
            timeout=8,
            check=True,
        )
        if int(result.stdout) != command.evidence.page_count:
            raise ValueError
    except (ValueError, subprocess.SubprocessError):
        raise FinanceError(
            422, "invalid_original", "Verify the original, digest and pages"
        ) from None
    return OriginalInvoice(f"document.{MEDIA[media]}", media, content, digest)


def store_private(files, key, content):
    digest = sha256(content).hexdigest()
    blob = OriginalInvoice("evidence.json", "application/json", content, digest)
    artifact = files.artifacts().store(f"document-private-{key}-{digest}", blob)
    ref = {"artifact_uid": str(artifact), "sha256": digest}
    if files.read_bytes(ref)[1] != content:
        raise storage_unavailable()
    return ref
