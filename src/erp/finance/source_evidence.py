"""Side-specific, versioned observations. A receipt alone grants no authority."""

import hashlib
import hmac
import re
import subprocess
from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, model_validator
from sqlalchemy import select

from .banking import one_guard
from .banking_contracts import BankChargeScope
from .decisions import Journal, fingerprint, require
from .errors import FinanceError
from .invoice_files import InvoiceFiles
from .metatables import BankMovement, BankMovementSource, Invoice
from .schemas import Input, Version
from .service import now

Scheme = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")]
Kind = Literal["mandate", "billing_account"]


class ObservationReceipt(Input):
    side: Literal["bank", "invoice"]
    status: Literal["missing", "ready", "recorded", "expired", "revoked", "conflict", "unsupported"]
    reason: Literal[
        "missing",
        "recorded",
        "expired",
        "revoked",
        "conflict",
        "unsupported_document",
        "missing_citation",
        "citation_conflict",
    ]
    version: int
    proof_kind: Kind | None
    scheme: Scheme | None
    valid_from: date | None
    expires_at: date | None
    grants_authority: Literal[False]


class InvoiceReceipt(ObservationReceipt):
    side: Literal["invoice"]
    invoice_uid: UUID
    invoice_version: Version


class BankReceipt(ObservationReceipt):
    side: Literal["bank"]
    movement_uid: UUID
    movement_version: Version


class Observation(Input):
    proof_kind: Kind
    scheme: Scheme
    reference: str = Field(min_length=1, max_length=255, repr=False)
    source_field: Literal["mandate_id", "billing_account_id"]
    original_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    valid_from: date | None = None
    expires_at: date | None = None
    citation: str | None = Field(default=None, min_length=1, max_length=500, repr=False)

    @model_validator(mode="after")
    def check_fields(self):
        if self.source_field != self.proof_kind + "_id":
            raise ValueError("Source field must identify the asserted proof kind")
        if self.valid_from and self.expires_at and self.valid_from > self.expires_at:
            raise ValueError("Invalid source validity")
        return self


class ObservationRequest(Input):
    request_uid: UUID
    expected_version: int | None = Field(default=None, ge=0, strict=True)
    execute: bool = Field(default=False, strict=True)
    revoke: bool = Field(default=False, strict=True)
    observation: Observation | None = None
    attestation: str | None = Field(default=None, min_length=1, max_length=16384, repr=False)

    @model_validator(mode="after")
    def controls(self):
        if self.execute and self.expected_version is None:
            raise ValueError("Refresh the observation version")
        if (
            (self.revoke and self.observation)
            or (self.execute and not (self.observation or self.revoke))
            or (self.attestation and not self.observation)
        ):
            raise ValueError("Choose observation or revocation")
        return self


class InvoiceObservation(ObservationRequest):
    actor_uid: UUID
    installation_uid: UUID
    binding_generation: Version
    event_uid: UUID
    operating_company_uid: UUID
    invoice_uid: UUID
    expected_invoice_version: Version | None = None

    @model_validator(mode="after")
    def current_bill(self):
        if self.execute and self.expected_invoice_version is None:
            raise ValueError("Refresh the invoice version")
        return self


class BankObservation(ObservationRequest):
    scope: BankChargeScope
    expected_movement_version: Version


def stream(finance, scope, side, subject):
    return Journal(finance, scope, side + "_observation", subject)


def summary(journal, side):
    data = journal.current
    status = data.get("status", "missing")
    today = now().date().isoformat()
    if status == "recorded" and data.get("expires_at") and data["expires_at"] < today:
        status = "expired"
    return dict(
        status=status,
        reason=status,
        version=journal.version,
        side=side,
        proof_kind=data.get("proof_kind"),
        scheme=data.get("scheme"),
        expires_at=data.get("expires_at"),
        valid_from=data.get("valid_from"),
        grants_authority=False,
    )


def reference_digest(scope, company, kind, scheme, reference):
    key = hashlib.sha256(f"{scope}/{company}/finance-recurring-v1".encode()).digest()
    return hmac.digest(key, f"{kind}/{scheme}/{reference}".encode(), "sha256").hex()


def verify_citation(obs, content):
    if not obs.citation:
        return "missing_citation"
    try:
        converted = subprocess.run(
            ["pdftotext", "-layout", "-", "-"],
            input=content,
            env={"PATH": "/usr/bin:/bin"},
            capture_output=True,
            timeout=8,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return "unsupported_document"
    normalize = lambda text: " ".join(text.split())
    quote = normalize(obs.citation)
    label = r"mandate" if obs.proof_kind == "mandate" else r"billing[ -]+account"
    pattern = rf"(?i:\b{label}\b)(?:\s+(?i:id|identifier|number|no)\.?)?\s*[:#-]?\s*{re.escape(obs.reference)}(?![\w./-])"
    if quote not in normalize(converted.stdout.decode("utf8", errors="replace")) or not re.search(
        pattern, quote
    ):
        return "citation_conflict"
    return None


def receive(journal, side, cmd, context, guards, *, content=None):
    old = journal.current
    view = summary(journal, side)
    event_key = fingerprint(cmd.model_dump(mode="json"))
    if cmd.execute and journal.replay(cmd.request_uid, event_key) is not None:
        return view
    if cmd.expected_version is not None:
        require(cmd.expected_version == journal.version, "stale_evidence")
    if not cmd.observation and not cmd.revoke:
        return view
    if old:
        require(
            all(
                old.get(k) == context[k]
                for k in (
                    "actor_uid",
                    "installation_uid",
                    "company_uid",
                    "original_sha256",
                    "subject_uid",
                )
            ),
            "source_conflict",
        )
    if cmd.revoke:
        require(journal.version, "evidence_missing")
        data = {**context, "status": "revoked"}
    else:
        o = cmd.observation
        require(context["original_sha256"] == o.original_sha256, "original_changed")
        if cmd.attestation:
            from src.erp.base.authorities import signed_claim

            claims = signed_claim(
                cmd.attestation, "recurring-" + side, journal.scope, context["company_uid"]
            )
            require(
                claims.get("subject_uid") == context["subject_uid"]
                and claims.get("observation_digest") == fingerprint(o.model_dump(mode="json")),
                "attestation_conflict",
            )
            context = {
                **context,
                "attestation_key": claims["kid"],
                "attestation_pin": claims["pin"],
                "attestation_expiry": claims["exp"],
            }
        if side == "invoice":
            reason = verify_citation(o, content)
            if reason:
                return {
                    **view,
                    "status": "unsupported" if reason == "unsupported_document" else "conflict",
                    "reason": reason,
                }
        elif o.citation is not None:
            raise FinanceError(
                422, "unsupported_source", "Bank observations require structured fields"
            )
        data = {
            **context,
            "status": "recorded",
            "proof_kind": o.proof_kind,
            "scheme": o.scheme,
            "source_field": o.source_field,
            "valid_from": o.valid_from.isoformat() if o.valid_from else None,
            "expires_at": o.expires_at.isoformat() if o.expires_at else None,
            "reference_digest": reference_digest(
                journal.scope, context["company_uid"], o.proof_kind, o.scheme, o.reference
            ),
        }
        if (
            old.get("status") == "recorded"
            and old.get("reference_digest") != data["reference_digest"]
        ):
            data["status"] = "conflict"
        if old.get("status") == "conflict":
            require(False, "revoke_conflict_first")
    if data == old:
        return view
    if not cmd.execute:
        return {
            **view,
            "status": "ready" if data["status"] != "conflict" else "conflict",
            "reason": data["status"],
            "proof_kind": data.get("proof_kind"),
            "scheme": data.get("scheme"),
            "expires_at": data.get("expires_at"),
            "valid_from": data.get("valid_from"),
        }
    journal.save(cmd, data, guards)
    return summary(stream(journal.finance, journal.scope, side, journal.subject), side)


def invoice_observation(finance, scope, cmd, guards):
    finance.require("finance.write")
    row = finance.get("invoices", cmd.invoice_uid)
    require(
        cmd.invoice_uid == cmd.event_uid
        and row["created_by_uid"] == str(cmd.actor_uid) == str(finance.actor_uid)
        and row["operating_company_uid"] == str(cmd.operating_company_uid)
        and row["kind"] == "vendor"
        and row["name"].startswith("MAIL-")
        and row["state"] != "void"
        and row["invoice_file"],
        "receipt_conflict",
    )
    if cmd.expected_invoice_version is not None:
        require(row["version"] == cmd.expected_invoice_version, "stale_version")
    files = InvoiceFiles(finance, scope=scope)
    descriptor = files.active_document(row, files.original_uid(cmd.invoice_uid))
    require(descriptor == row["invoice_file"], "original_changed")
    proof = Journal(finance, scope, "proof", cmd.invoice_uid)
    source = proof.current or row["snapshot"].get("mail_proof", {})
    if source and not cmd.revoke:
        require(
            source.get("installation_uid") == str(cmd.installation_uid)
            and source.get("binding_generation") == cmd.binding_generation
            and source.get("original_sha256") == descriptor["sha256"],
            "source_conflict",
        )
    if cmd.observation:
        require(
            source.get("complete") and source.get("origin") != "human_correction",
            "source_proof_required",
        )
    context = dict(
        company_uid=row["operating_company_uid"],
        actor_uid=str(finance.actor_uid),
        installation_uid=str(cmd.installation_uid),
        binding_generation=cmd.binding_generation,
        original_sha256=descriptor["sha256"],
        subject_uid=row["uid"],
        party_uid=row["party_uid"],
        document_date=str(row["document_date"]),
        proof_version=proof.version,
    )
    journal = stream(finance, scope, "invoice", cmd.invoice_uid)
    steps = [
        *guards,
        proof.guard(),
        one_guard(
            select(Invoice.uid)
            .where(Invoice.uid == cmd.invoice_uid, Invoice.version == row["version"])
            .with_for_update(),
            "observation_invoice",
        ),
    ]
    result = receive(
        journal,
        "invoice",
        cmd,
        context,
        steps,
        content=files.read_bytes(descriptor)[1] if cmd.observation else None,
    )
    return {**result, "invoice_uid": row["uid"], "invoice_version": row["version"]}


def bank_observation(bank, movement_uid, cmd):
    bank.finance.require("finance.read")
    if cmd.execute:
        bank.finance.require("finance.write")
    mapping, account, movement = bank.scoped_movement(movement_uid, cmd.scope)
    require(movement["version"] == cmd.expected_movement_version, "stale_review")
    if cmd.observation:
        bank.validate_movement(movement, account, movement["version"])
    source = select(BankMovementSource.uid).where(
        BankMovementSource.environment_uid == bank.scope,
        BankMovementSource.movement_uid == movement_uid,
        BankMovementSource.installation_uid == cmd.scope.installation_uid,
        BankMovementSource.source_account_uid == cmd.scope.source_account_uid,
        BankMovementSource.evidence_sha256 == movement["evidence_sha256"],
    )
    require(bank.one(source), "source_conflict")
    context = dict(
        company_uid=account["company_uid"],
        actor_uid=str(bank.actor),
        installation_uid=str(cmd.scope.installation_uid),
        original_sha256=movement["evidence_sha256"],
        subject_uid=movement["uid"],
        grant=fingerprint(cmd.scope.model_dump(mode="json")),
        bank_account_uid=account["uid"],
        booking_date=str(movement["booking_date"]),
    )
    steps = (
        []
        if not cmd.execute
        else [
            *bank.policy_steps(cmd.scope, mapping),
            one_guard(source.limit(1).with_for_update(), "bank_observation_source"),
            one_guard(
                select(BankMovement.uid)
                .where(
                    BankMovement.uid == movement_uid, BankMovement.version == movement["version"]
                )
                .with_for_update(),
                "observation_movement",
            ),
        ]
    )
    result = receive(
        stream(bank.finance, bank.scope, "bank", movement_uid), "bank", cmd, context, steps
    )
    return {**result, "movement_uid": movement["uid"], "movement_version": movement["version"]}


def compare_sources(bank, account, movement, selected, policy, command, guards):
    from src.erp.base.supplier_resolutions import record_key, resolution

    from .import_posting import enrollment

    debit = stream(bank.finance, bank.scope, "bank", movement["uid"])
    invoice = stream(bank.finance, bank.scope, "invoice", selected["uid"]) if selected else None
    status = {
        "bank": summary(debit, "bank"),
        "invoice": summary(invoice, "invoice") if invoice else None,
        "verified": False,
    }

    def answer(reason):
        return {**status, "reason": reason, "verified": reason == "independent_match"}

    if not invoice:
        return answer("no_posted_match")
    left, right = debit.current, invoice.current
    if guards is not None:
        guards.extend([debit.guard(), invoice.guard()])
    for side in ("bank", "invoice"):
        if status[side]["status"] in ("expired", "revoked", "conflict"):
            return answer("source_" + status[side]["status"])
    if (
        left
        and right
        and (
            left["reference_digest"] != right["reference_digest"]
            or left["installation_uid"] == right["installation_uid"]
        )
    ):
        return answer("source_conflict")
    if not policy.get("enabled") or not policy.get("accept_source_evidence"):
        return answer("source_approval_required")
    if not left or not right:
        return answer("source_missing")
    if not command or not bank.binding:
        return answer("grant_required")
    if (
        left["grant"] != fingerprint(command.scope.model_dump(mode="json"))
        or left["bank_account_uid"] != account["uid"]
        or left["actor_uid"] != str(bank.actor)
    ):
        return answer("source_conflict")
    binding = enrollment(bank.finance, bank.scope)
    if not binding or any(
        right[k] != v or policy.get("mail_" + k) != v for k, v in binding.items()
    ):
        return answer("source_inactive")
    if left["original_sha256"] != movement["evidence_sha256"] or right["original_sha256"] != (
        selected["invoice_file"] or {}
    ).get("sha256"):
        return answer("original_changed")
    if (
        selected["party_uid"] != right["party_uid"]
        or str(selected["document_date"]) != right["document_date"]
    ):
        return answer("source_conflict")
    if not selected.get("snapshot", {}).get("supplier_reference"):
        return answer("source_conflict")
    proof = Journal(bank.finance, bank.scope, "proof", selected["uid"])
    if right["proof_version"] != proof.version:
        return answer("stale_evidence")
    if guards is not None:
        guards.append(proof.guard())
    for source in (left, right):
        if (
            source["company_uid"] != account["company_uid"]
            or source["proof_kind"] != policy["proof_kind"]
            or source["scheme"] != policy["scheme"]
        ):
            return answer("source_conflict")
        if source.get("valid_from") and source["valid_from"] > str(movement["booking_date"])[:10]:
            return answer("source_not_yet_valid")
        if source.get("attestation_key"):
            from src.erp.base.authorities import keys

            trusted = keys().get(source["attestation_key"])
            if (
                not trusted
                or trusted["pin"] != source["attestation_pin"]
                or source["attestation_expiry"] <= now().timestamp()
            ):
                return answer("source_expired")
    issuer = resolution(
        bank.finance.dependencies.base,
        bank.scope,
        record_key(account["company_uid"], "finance.mail-import", selected["party_uid"]),
        history=False,
        guards=guards,
    )
    if issuer["decision"] != "verified" or issuer["canonical_party_uid"] != selected["party_uid"]:
        return answer("issuer_unverified")
    try:
        files = InvoiceFiles(bank.finance, scope=bank.scope)
        if (
            files.active_document(selected, files.original_uid(selected["uid"]))
            != selected["invoice_file"]
        ):
            return answer("original_changed")
        files.read_bytes(selected["invoice_file"])
    except FinanceError:
        return answer("original_changed")
    return answer("independent_match")
