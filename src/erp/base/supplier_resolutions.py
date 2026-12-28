"""Directory-owned, scoped and reversible supplier decisions."""

import hashlib
import json
import re
from datetime import datetime, timezone
from typing import Literal
from uuid import UUID, uuid5

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import insert, select

from metatables.compiled_sql.v1 import GuardedStatement
from src.erp.base.metatables import OperatingCompany, Party
from src.erp.base.metatables import SupplierResolution as Event
from src.erp.base.service import BaseError

Source = Literal["banking", "finance.mail-import"]


class ResolutionChange(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    operating_company_uid: UUID
    source: Source
    observed_party_uid: UUID
    bank_account_uid: UUID | None = None
    request_uid: UUID
    expected_version: int = Field(ge=0, strict=True)
    canonical_party_uid: UUID | None = None
    basis: Literal["scoped_mapping", "tax_identifier", "verified_alias", "revoked"]
    evidence_reference: str = Field(min_length=1, max_length=255)
    jurisdiction: str | None = Field(default=None, pattern=r"^[A-Z]{2}$")

    @model_validator(mode="after")
    def check_scope(self):
        if (self.source == "banking") != bool(self.bank_account_uid):
            raise ValueError("A bank account is required only for a bank observation")
        if (self.basis == "revoked") != (self.canonical_party_uid is None):
            raise ValueError("Choose a canonical party unless revoking a previous decision")
        if self.basis == "tax_identifier" and not self.jurisdiction:
            raise ValueError("Confirm the identifier jurisdiction")
        return self


def as_uid(value):
    return UUID(str(value))


def record_key(company, source, party, account=None):
    if (source == "banking") != bool(account):
        raise BaseError(422, "invalid_scope", "Use an account only for bank observations")
    return dict(
        operating_company_uid=str(company),
        source=source,
        observed_party_uid=str(party),
        bank_account_uid=str(account) if account else None,
    )


def key_uid(scope, key):
    return uuid5(as_uid(scope), json.dumps(key, sort_keys=True))


def tax(row):
    return re.sub(
        r"[^A-Z0-9]", "", ((row.get("identity") or {}).get("tax_identifier") or "").upper()
    )


def conflict():
    raise BaseError(409, "supplier_conflict", "Verify current supplier identity and evidence")


def active(model, row):
    return GuardedStatement(
        select(model.uid)
        .where(
            model.uid == as_uid(row["uid"]),
            model.version == row["version"],
            model.archived_at.is_(None),
        )
        .with_for_update(),
        expect_rows=1,
        label="supplier_identity",
    )


def stream(scope, key):
    return (
        Event.environment_uid == as_uid(scope),
        Event.subject_uid == key_uid(scope, key),
        Event.kind == "supplier",
    )


def resolution(directory, scope, key, *, history=True, guards=None):
    directory.require("base.read")
    company = directory.get("operating-companies", key["operating_company_uid"])
    observed = directory.get("parties", key["observed_party_uid"])
    if (
        company.get("archived_at")
        or observed["kind"] != "organization"
        or observed.get("archived_at")
    ):
        conflict()
    rows = directory.store.read(
        select(Event.__table__)
        .where(*stream(scope, key))
        .order_by(Event.version.desc())
        .limit(100 if history else 1)
    )
    # A fallback issuer attestation has its own stream. Never use its version
    # to authorize concurrent changes to the (possibly empty) supplier stream.
    supplier_version = rows[0]["version"] if rows else 0
    version = supplier_version
    data = rows[0]["decision"] if rows else {}
    target = data.get("canonical_party_uid")
    canonical = directory.get("parties", target) if target else None
    reason, decision = ("revoked" if rows else "unverified_supplier"), "provisional"
    if canonical:
        if (
            canonical["kind"] != "organization"
            or canonical.get("archived_at")
            or canonical["uid"] != target
            or canonical["version"] != data["canonical_version"]
            or observed["version"] != data["observed_version"]
            or observed["uid"] != data["observed_party_uid"]
            or (tax(observed) and tax(observed) != tax(canonical))
        ):
            decision, reason = "conflict", "identity_changed"
        else:
            decision, reason = "verified", "verified_supplier"
    from .authorities import issuer

    legal = issuer(directory, scope, company["uid"], canonical or observed, guards)
    if not rows and key["source"] == "finance.mail-import" and legal:
        reason = legal["reason"]
        if reason == "verified_supplier" and observed["uid"] == key["observed_party_uid"]:
            canonical = observed
            target = observed["uid"]
            decision = "verified"
            data = {"basis": "tax_identifier"}
            version = legal["version"]
    if data.get("basis") == "tax_identifier" and (
        not legal or legal["reason"] != "verified_supplier"
    ):
        decision, reason = "conflict", legal["reason"] if legal else "authority_unavailable"
    if legal and legal["reason"] in {"identity_conflict", "issuer_revoked", "identity_changed"}:
        decision, reason = "conflict", legal["reason"]
    if guards is not None:
        guards.append(active(OperatingCompany, company))
        guards.append(active(Party, observed))
        if canonical and decision == "verified" and observed["uid"] != canonical["uid"]:
            guards.append(active(Party, canonical))
        guards.append(
            GuardedStatement(
                select(Event.uid)
                .where(*stream(scope, key), Event.version > supplier_version)
                .with_for_update(),
                expect_rows=0,
                label="supplier_version",
            )
        )
    return {
        **key,
        "operating_company_display_name": company["display_name"],
        "observed_party_display_name": observed["display_name"],
        "observed_party_version": observed["version"],
        "canonical_party_uid": target if decision == "verified" else None,
        "canonical_party_display_name": canonical["display_name"] if canonical else None,
        "canonical_party_version": canonical["version"] if canonical else None,
        "decision": decision,
        "reason": reason,
        "basis": data.get("basis", "unverified"),
        "issuer_version": legal["version"] if legal else 0,
        "issuer_reason": legal["reason"] if legal else "independent_evidence_missing",
        "issuer_expires_at": legal["expires_at"] if legal else None,
        "issuer_jurisdiction": legal["jurisdiction"] if legal else None,
        "version": version,
        "can_configure": "base.configure" in directory.capabilities,
        "history": [
            {
                "version": r["version"],
                "actor_uid": r["actor_uid"],
                "request_uid": r["uid"],
                "occurred_at": r["occurred_at"],
                **r["decision"],
            }
            for r in rows
        ]
        if history
        else [],
    }


def change(directory, scope, command, *, guards):
    directory.require("base.configure")
    key = record_key(
        command.operating_company_uid,
        command.source,
        command.observed_party_uid,
        command.bank_account_uid,
    )
    digest = hashlib.sha256(command.model_dump_json().encode()).hexdigest()

    def replay():
        rows = directory.store.read(
            select(Event.__table__).where(
                Event.uid == command.request_uid, Event.environment_uid == scope
            )
        )
        if rows and (
            rows[0]["actor_uid"] != str(directory.actor_uid) or rows[0]["request_digest"] != digest
        ):
            conflict()
        return bool(rows)

    if replay():
        return resolution(directory, scope, key)
    current = resolution(directory, scope, key, guards=guards)
    if current["version"] != command.expected_version:
        conflict()
    canonical = None
    if command.canonical_party_uid:
        observed = directory.get("parties", command.observed_party_uid)
        canonical = directory.get("parties", command.canonical_party_uid)
        if (
            observed["uid"] != key["observed_party_uid"]
            or canonical["kind"] != "organization"
            or canonical["uid"] != str(command.canonical_party_uid)
            or canonical.get("archived_at")
            or (tax(observed) and tax(observed) != tax(canonical))
        ):
            conflict()
        if command.basis == "tax_identifier":
            from .authorities import issuer

            proof = issuer(directory, scope, command.operating_company_uid, canonical, guards)
            if (
                not proof
                or proof["reason"] != "verified_supplier"
                or proof["jurisdiction"] != command.jurisdiction
            ):
                conflict()
        if tax(canonical):
            identifier = (canonical["identity"] or {}).get("tax_identifier")
            from sqlalchemy import func

            other = select(Party.uid).where(
                Party.kind == "organization",
                Party.archived_at.is_(None),
                Party.uid != command.canonical_party_uid,
                func.lower(Party.identity["tax_identifier"].as_string()) == identifier.lower(),
            )
            if directory.store.read(other.limit(1)):
                conflict()
            guards.append(
                GuardedStatement(other.with_for_update(), expect_rows=0, label="supplier_tax")
            )
        guards.append(active(Party, canonical))
    elif not current["version"]:
        conflict()
    version = current["version"] + 1
    data = {
        **key,
        "basis": command.basis,
        "evidence_reference": command.evidence_reference,
        "jurisdiction": command.jurisdiction,
        "observed_version": current["observed_party_version"],
        "canonical_party_uid": canonical["uid"] if canonical else None,
        "canonical_version": canonical["version"] if canonical else None,
    }
    try:
        directory.transact(
            [
                *guards,
                insert(Event).values(
                    uid=command.request_uid,
                    environment_uid=scope,
                    kind="supplier",
                    subject_uid=key_uid(scope, key),
                    actor_uid=directory.actor_uid,
                    version=version,
                    decision=data,
                    request_digest=digest,
                    occurred_at=datetime.now(timezone.utc),
                ),
                directory.audit("suppliers", key_uid(scope, key), "resolve", version, data.keys()),
            ]
        )
    except BaseError as error:
        if error.status != 409 or not replay():
            raise
    return resolution(directory, scope, key)
