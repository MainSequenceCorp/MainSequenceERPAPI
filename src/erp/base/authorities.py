"""Verify independent signed authority responses with explicitly approved public keys."""

import hashlib
import json
import os
from datetime import datetime, timezone
from uuid import UUID, uuid5

import jwt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import load_pem_public_key
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, insert, select

from metatables.compiled_sql.v1 import GuardedStatement

from .metatables import OperatingCompany, Party
from .metatables import SupplierResolution as Event
from .service import BaseError
from .supplier_resolutions import active, as_uid, conflict, tax


class IssuerVerification(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_uid: UUID
    operating_company_uid: UUID
    expected_version: int = Field(ge=0, strict=True)
    attestation: str = Field(min_length=1, max_length=16384, repr=False)
    execute: bool = Field(default=False, strict=True)


def keys():
    try:
        raw = json.loads(os.environ.get("ERP_ISSUER_AUTHORITY_KEYS", "{}"))
        if not isinstance(raw, dict):
            return {}
        result = {}
        for kid, data in raw.items():
            public = load_pem_public_key(data["public_key"].encode("ascii"))
            if not isinstance(public, Ed25519PublicKey) or not data["issuer"]:
                return {}
            result[kid] = {
                **data,
                "public": public,
                "pin": hashlib.sha256(public.public_bytes_raw()).hexdigest(),
            }
        return result
    except (TypeError, KeyError, AttributeError, ValueError):
        return {}


def support():
    valid = [
        dict(jurisdiction=v["jurisdiction"], identifier_type="vat")
        for v in keys().values()
        if v.get("purpose") == "issuer"
        and v.get("jurisdiction")
        and v.get("identifier_type") == "vat"
    ]
    return dict(
        available=bool(valid),
        supported=valid,
        reason="configured" if valid else "authority_unavailable",
    )


def signed_claim(token, purpose, scope, company):
    try:
        kid = jwt.get_unverified_header(token)["kid"]
        entry = keys().get(kid)
        if not entry or entry["purpose"] != purpose:
            raise BaseError(409, "authority_unavailable", "No approved authority is available")
        claim = jwt.decode(
            token,
            entry["public"],
            algorithms=["EdDSA"],
            audience="erp." + purpose + ".v1",
            issuer=entry["issuer"],
            options={"require": ["exp", "nbf", "iat", "jti", "iss", "aud"]},
        )
        if any(type(claim[name]) is not int for name in ("iat", "nbf", "exp")):
            conflict()
        if (claim["environment_uid"], claim["operating_company_uid"]) != (str(scope), str(company)):
            conflict()
        if purpose == "issuer" and (
            entry["jurisdiction"] != claim["jurisdiction"]
            or claim["identifier_type"] != entry["identifier_type"]
            or claim["identifier_type"] != "vat"
        ):
            conflict()
        return {**claim, "kid": kid, "pin": entry["pin"]}
    except (jwt.PyJWTError, ValueError, TypeError, KeyError, OverflowError) as exc:
        raise BaseError(
            409, "attestation_invalid", "Verify independent authority and scope"
        ) from exc


def identity_key(scope, company, identifier):
    return uuid5(as_uid(scope), f"legal-issuer/{company}/{identifier}")


def current(directory, scope, subject, guards=None):
    filters = (
        Event.environment_uid == as_uid(scope),
        Event.kind == "issuer",
        Event.subject_uid == subject,
    )
    rows = directory.store.read(
        select(Event.__table__).where(*filters).order_by(Event.version.desc()).limit(1)
    )
    row = rows[0] if rows else {}
    if guards is not None:
        guards.append(
            GuardedStatement(
                select(Event.uid)
                .where(*filters, Event.version > row.get("version", 0))
                .with_for_update(),
                expect_rows=0,
                label="issuer_version",
            )
        )
    return row


def candidates(identifier):
    normalized = func.upper(Party.identity["tax_identifier"].as_string())
    for sep in (" ", ".", "-", "/", "_"):
        normalized = func.replace(normalized, sep, "")
    return select(Party.uid, Party.name, Party.version).where(
        Party.kind == "organization", Party.archived_at.is_(None), normalized == identifier
    )


def issuer(directory, scope, company, party, guards=None):
    number = tax(party)
    if not number:
        return None
    row = current(directory, scope, identity_key(scope, company, number), guards)
    if not row:
        return None
    info = row["decision"]
    entry = keys().get(info["kid"], {})
    reason = "verified_supplier"
    if info["revoked"]:
        reason = "issuer_revoked"
    elif (
        entry.get("pin") != info["pin"]
        or entry.get("purpose") != "issuer"
        or entry.get("jurisdiction") != info["jurisdiction"]
        or entry.get("issuer") != info["issuer"]
    ):
        reason = "authority_unavailable"
    elif info["expires_at"] <= datetime.now(timezone.utc).timestamp():
        reason = "issuer_expired"
    elif (
        party["uid"] != info["canonical_party_uid"] or party["version"] != info["canonical_version"]
    ):
        reason = "identity_changed"
    else:
        query = candidates(number)
        if len(directory.store.read(query.limit(2))) != 1:
            reason = "identity_conflict"
        elif guards is not None:
            guards.append(
                GuardedStatement(query.with_for_update(), expect_rows=1, label="unique_issuer")
            )
    return {**info, "reason": reason, "version": row["version"]}


def verify(directory, scope, cmd, guards):
    directory.require("base.configure")
    company = directory.get("operating-companies", cmd.operating_company_uid)
    if company.get("archived_at"):
        conflict()
    guards.append(active(OperatingCompany, company))
    claim = signed_claim(cmd.attestation, "issuer", scope, cmd.operating_company_uid)
    number = claim.get("identifier")
    jurisdiction = claim["jurisdiction"]
    if (
        not isinstance(number, str)
        or not number.isascii()
        or not number.isalnum()
        or not 5 <= len(number) <= 40
        or not isinstance(jurisdiction, str)
        or len(jurisdiction) != 2
        or not number.startswith(jurisdiction)
        or number.upper() != number
        or claim.get("role") != "seller"
        or claim.get("status") not in {"active", "revoked"}
        or not isinstance(claim.get("legal_name"), str)
        or not claim["legal_name"].strip()
        or len(claim["legal_name"]) > 511
    ):
        conflict()
    subject = identity_key(scope, company["uid"], number)
    row = current(directory, scope, subject, guards)
    version = row.get("version", 0)
    digest = hashlib.sha256(cmd.attestation.encode()).hexdigest()
    prior = row.get("decision", {})
    request = uuid5(as_uid(scope), f"issuer/{claim['iss']}/{claim['jti']}")
    recorded = directory.store.read(select(Event.__table__).where(Event.uid == request).limit(1))
    if recorded:
        if recorded[0]["request_digest"] != digest or recorded[0]["subject_uid"] != str(subject):
            conflict()
        return {
            "version": version,
            "status": "already_exists",
            "canonical_party_uid": prior.get("canonical_party_uid"),
            "changed": False,
        }
    if version != cmd.expected_version or prior.get("issued_at", 0) >= claim["iat"]:
        conflict()
    revoked = claim["status"] == "revoked"
    if revoked and (not prior or prior["issuer"] != claim["iss"]):
        conflict()
    query = candidates(number)
    rows = directory.store.read(query.limit(2))
    if not revoked and (
        len(rows) > 1 or (rows and rows[0]["name"].casefold() != claim["legal_name"].casefold())
    ):
        conflict()
    guards.append(
        GuardedStatement(query.with_for_update(), expect_rows=len(rows), label="issuer_unique")
    )
    if revoked:
        target = prior["canonical_party_uid"]
        revision = prior["canonical_version"]
    elif rows:
        target = rows[0]["uid"]
        revision = rows[0]["version"]
        guards.append(active(Party, rows[0]))
    else:
        directory.require("base.write")
        target = str(uuid5(as_uid(scope), f"legal-vendor/{number}"))
        revision = 1
        steps, _ = directory.plan_save(
            "parties",
            {
                "name": claim["legal_name"],
                "kind": "organization",
                "identity": {"tax_identifier": number},
            },
            create_uid=as_uid(target),
        )
        guards.extend(steps)
    if target == company["party_uid"]:
        conflict()
    data = {
        "canonical_party_uid": target,
        "canonical_version": revision,
        "issuer": claim["iss"],
        "issued_at": claim["iat"],
        "expires_at": claim["exp"],
        "revoked": revoked,
        "kid": claim["kid"],
        "pin": claim["pin"],
        "jurisdiction": jurisdiction,
        "identifier_type": "vat",
        "operating_company_uid": company["uid"],
        "request_uid": str(cmd.request_uid),
    }
    if cmd.execute:
        directory.transact(
            [
                *guards,
                insert(Event).values(
                    uid=request,
                    subject_uid=subject,
                    environment_uid=scope,
                    actor_uid=directory.actor_uid,
                    kind="issuer",
                    version=version + 1,
                    decision=data,
                    request_digest=digest,
                    occurred_at=datetime.now(timezone.utc),
                ),
            ]
        )
    return {
        "version": version + int(cmd.execute),
        "status": "ready" if not cmd.execute else "revoked" if revoked else "verified",
        "canonical_party_uid": target,
        "changed": cmd.execute,
    }
