"""Invoice collection instructions. Only the Finance decision journal is writable here."""

import os
import subprocess
from typing import Literal
from uuid import UUID, uuid5

from erp_mail_contracts.collection_terms import collection_method, normalize_terms
from pydantic import Field, model_validator
from sqlalchemy import String, cast, func, select

from metatables.compiled_sql.v1 import GuardedStatement
from src.erp.module_access import admission
from src.erp.module_access.collections import collection_admission
from src.erp.user_preferences.scope import LOCAL_SCOPE_SETTING, configured_scope

from .decisions import Journal, fingerprint, require, uid
from .invoice_files import InvoiceFiles
from .metatables import FinanceDecision, Invoice, InvoiceDocumentChange
from .schemas import CollectionMethod, Input, Version

KIND = "collection_method"


class CollectionChange(Input):
    request_uid: UUID
    operating_company_uid: UUID
    expected_invoice_version: Version
    expected_version: int = Field(strict=True, ge=0)
    action: Literal["backfill", "correct"]
    collection_method: CollectionMethod | None = None
    execute: bool = Field(default=False, strict=True)

    @model_validator(mode="after")
    def explicit_method(self):
        if (self.action == "correct") != ("collection_method" in self.model_fields_set):
            raise ValueError("Provide the method or explicit null only for a correction")
        return self


def scope_for_store(store):
    current = admission.get() or collection_admission.get()
    if current:
        return current.scope
    if store.local_only:
        # Standalone local Finance has no ERP policy, like its invoice artifact store.
        return uid(os.environ.get(LOCAL_SCOPE_SETTING, str(store.data_source_uid)))
    return configured_scope()


def invoice_projection(store):
    """Include the latest term and detect replaced originals in the existing page query."""
    event = FinanceDecision
    change = InvoiceDocumentChange
    current = (
        select(event.decision)
        .where(
            event.environment_uid == scope_for_store(store),
            event.kind == KIND,
            event.subject_uid == Invoice.uid,
        )
        .order_by(event.version.desc())
        .limit(1)
        .correlate(Invoice)
        .scalar_subquery()
    )
    # Project document changes once. Supporting documents do not supersede the
    # original, whose UUID is derived deterministically from the bill UUID.
    original_changed = (
        select(change.uid)
        .where(
            change.invoice_uid == Invoice.uid,
            change.invoice_version <= Invoice.version,
            func.replace(cast(change.document_uid, String), "-", "")
            == current["original_uid"].as_string(),
        )
        .correlate(Invoice)
        .exists()
    )
    return (*Invoice.__table__.c, current.label("_method"), original_changed.label("_changed"))


def expose_method(row, *, detail=False):
    data = row.pop("_method", None) or {}
    changed = row.pop("_changed", False)
    row["collection_method_version"] = data.get("version", 0)
    if (
        changed
        or row["kind"] != "vendor"
        or data.get("company_uid") != str(row["operating_company_uid"])
        or data.get("party_uid") != str(row["party_uid"])
    ):
        data = {}
    row["collection_method"] = data.get("method")
    row["collection_method_source"] = data.get("source")
    if detail:
        row["collection_method_evidence"] = (
            {key: data.get(key) for key in ("original_sha256", "citation_digest", "event_uid")}
            if data and data["source"] != "manual"
            else None
        )


def pdf_text(content):
    """Read only the supplied original. Unreadable PDFs cannot supply instructions."""
    try:
        result = subprocess.run(
            ["pdftotext", "-layout", "-", "-"],
            input=content,
            env={"PATH": "/usr/bin:/bin"},
            capture_output=True,
            timeout=8,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return result.stdout.decode("utf-8", errors="replace")


def decision(journal, company, supplier, source, method, *, original_sha256=None, **evidence):
    return {
        "source": source,
        "method": method,
        "version": journal.version + 1,
        "company_uid": str(company),
        "party_uid": str(supplier),
        "original_sha256": original_sha256,
        "original_uid": InvoiceFiles.original_uid(journal.subject).hex if original_sha256 else None,
        **evidence,
    }


def imported_bill_name(scope, company, supplier, number):
    key = uuid5(uid(scope), f"vendor-bill/{company}/{supplier}/{number.casefold()}")
    return "MAIL-" + key.hex.upper()


def plan_import_method(owner, command, original, invoice_uid, company, supplier):
    """A missing or inconsistent instruction cannot block the independent bill."""
    method = command.assertion.record.collection_method
    if not method:
        return []
    citations = [c for c in command.assertion.evidence if c.path == "/record/collection_method"]
    if not citations or any(collection_method(c.quote) != method for c in citations):
        return []
    if original:
        if original.media_type != "application/pdf":
            return []
        text = pdf_text(original.content)
        if collection_method(text) != method or any(
            normalize_terms(c.quote) not in normalize_terms(text) for c in citations
        ):
            return []
    journal = Journal(owner.finance, owner.scope, KIND, invoice_uid)
    require(not journal.version, "collection_conflict")
    data = decision(
        journal,
        company,
        supplier,
        "mail",
        method,
        event_uid=str(command.event_uid),
        installation_uid=str(command.installation_uid),
        binding_generation=command.binding_generation,
        original_sha256=original.digest if original else None,
        citation_digest=fingerprint([c.model_dump(mode="json") for c in citations]),
    )
    operation = uuid5(uid(invoice_uid), KIND)
    return [journal.guard(), journal.append(operation, fingerprint(data), data)]


def change_method(finance, invoice_uid, command):
    finance.require("finance.write")
    row = finance.get("invoices", invoice_uid)
    require(
        row["kind"] == "vendor"
        and row["operating_company_uid"] == str(command.operating_company_uid),
        "vendor_required",
    )
    scope = scope_for_store(finance.store)
    journal = Journal(finance, scope, KIND, invoice_uid)

    def result(status, proposed=None):
        return {
            "status": status,
            "invoice_uid": row["uid"],
            "invoice_version": row["version"],
            "collection_method_version": row["collection_method_version"],
            "collection_method": row["collection_method"],
            "collection_method_source": row["collection_method_source"],
            "proposed_method": proposed,
        }

    digest = fingerprint(command.model_dump(mode="json"))
    if command.execute and journal.replay(command.request_uid, digest) is not None:
        return result("recorded")
    require(row["state"] != "void", "void_invoice")
    require(row["version"] == command.expected_invoice_version, "stale_invoice")
    require(journal.version == command.expected_version, "stale_version")
    original_sha256 = None
    if command.action == "backfill":
        number = row["snapshot"].get("supplier_reference")
        require(
            number
            and row["name"]
            == imported_bill_name(scope, row["operating_company_uid"], row["party_uid"], number),
            "import_required",
        )
        if journal.version:
            return result("preserved")
        files = InvoiceFiles(finance, scope=scope)
        original = files.active_document(row, files.original_uid(invoice_uid))
        require(original == row["invoice_file"], "original_changed")
        if not original or original["media_type"] != "application/pdf":
            return result("unknown")
        original_sha256 = original["sha256"]
        proof = row["snapshot"].get("mail_proof")
        if proof:
            require(
                proof.get("event_uid") == row["uid"]
                and proof.get("original_sha256") == original_sha256,
                "source_conflict",
            )
        method = collection_method(pdf_text(files.read_bytes(original)[1]))
        if not method:
            return result("unknown")
        source = "original"
    else:
        source, method = "manual", command.collection_method
    if not command.execute:
        return result("ready", proposed=method)
    data = decision(
        journal,
        command.operating_company_uid,
        row["party_uid"],
        source,
        method,
        original_sha256=original_sha256,
    )
    guard = GuardedStatement(
        select(Invoice.uid)
        .where(
            Invoice.uid == uid(invoice_uid),
            Invoice.version == command.expected_invoice_version,
            Invoice.operating_company_uid == command.operating_company_uid,
            Invoice.kind == "vendor",
            Invoice.state != "void",
        )
        .with_for_update(),
        expect_rows=1,
        label="collection_invoice",
    )
    journal.save(command, data, [guard])
    row = finance.get("invoices", invoice_uid)
    return result("recorded")
