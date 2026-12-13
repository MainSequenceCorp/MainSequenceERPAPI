"""An existing booking is itself the stable scope for a weak descriptor."""

from uuid import UUID

from pydantic import Field
from sqlalchemy import select

from src.erp.base.supplier_resolutions import record_key, resolution

from .banking import one_guard
from .banking_contracts import BankChargeScope, BankChargeVendorAssignment
from .decisions import Journal, require, uid
from .metatables import BankMovement
from .schemas import Input, Version


class SupplierQuery(Input):
    scope: BankChargeScope
    expected_movement_version: Version
    descriptor: str | None = Field(default=None, min_length=1, max_length=250)


class AcceptedAssignment(BankChargeVendorAssignment):
    expected_resolution_version: Version | None = None


class MerchantAssignment(Input):
    request_uid: UUID
    expected_version: int = Field(strict=True, ge=0)
    expected_movement_version: Version
    canonical_party_uid: UUID | None = None
    expected_issuer_version: Version | None = None
    evidence_reference: str = Field(min_length=1, max_length=255)


def assignment_log(bank, movement):
    return Journal(bank.finance, bank.scope, "movement_supplier", movement["uid"])


def approved_invoice_identity(bank, account, party, guards):
    return resolution(
        bank.finance.dependencies.base,
        bank.scope,
        record_key(account["company_uid"], "finance.mail-import", party),
        history=False,
        guards=guards,
    )


def movement_identity(bank, account, movement, guards=None):
    from .recurring import identity

    party = movement["party_uid"]
    journal = assignment_log(bank, movement)
    data = journal.current
    if guards is not None:
        guards.append(journal.guard())
    current = identity(bank, account, party, guards)
    if journal.version:
        target = data.get("canonical_party_uid")
        result = {
            **(current or {}),
            "version": journal.version,
            "observed_party_uid": party,
            "assignment_version": journal.version,
            "decision": "provisional",
            "canonical_party_uid": None,
            "reason": "revoked",
            "basis": "movement_assignment",
            "unassigned_merchant": True,
        }
        if not target:
            return result
        legal = approved_invoice_identity(bank, account, target, guards)
        if (
            legal["decision"] != "verified"
            or legal["canonical_party_uid"] != target
            or legal["version"] != data["expected_issuer_version"]
            or data["movement_digest"] != movement["evidence_sha256"]
            or data["bank_account_uid"] != account["uid"]
            or data["observed_version"] != (current or {}).get("version", 0)
        ):
            return {**result, "decision": "conflict", "reason": "stale_assignment"}
        return {
            **result,
            "decision": "verified",
            "canonical_party_uid": target,
            "canonical_party_display_name": legal["canonical_party_display_name"],
            "reason": "verified_supplier",
            "identity_version": legal["version"],
            "unassigned_merchant": False,
        }
    from .merchant_aliases import resolve_alias

    if not movement["payment_uid"] and movement["state"] in ("unmatched", "needs_review"):
        current = resolve_alias(bank, account, movement, current, guards)
    if current:
        return current
    token = bank.transaction(movement).counterparty_fingerprint
    if not token:
        return None
    # Reuse only independently approved observations of the same stable bank key on this account.
    q = select(BankMovement.party_uid).where(
        BankMovement.bank_account_uid == uid(account["uid"]),
        BankMovement.party_uid.is_not(None),
        BankMovement.evidence["counterparty_fingerprint"].as_string() == token,
    )
    rows = bank.store.read(q.distinct().limit(2))
    if len(rows) != 1:
        return None
    mapped = identity(bank, account, rows[0]["party_uid"], guards)
    if mapped["decision"] != "verified":
        return None
    if guards is not None:
        from .recurring import deny_if_found

        guards.extend(
            [
                one_guard(
                    q.where(BankMovement.party_uid == uid(rows[0]["party_uid"]))
                    .limit(1)
                    .with_for_update(),
                    "merchant_binding",
                ),
                deny_if_found(
                    q.where(BankMovement.party_uid != uid(rows[0]["party_uid"])),
                    "conflicting_binding",
                ),
            ]
        )
    return mapped


def supplier_read(bank, movement_uid, cmd):
    bank.finance.require("finance.read")
    _, account, movement = bank.scoped_movement(movement_uid, cmd.scope)
    require(movement["version"] == cmd.expected_movement_version, "stale_review")
    t = bank.transaction(movement)
    raw = t.counterparty_name or t.remittance_text or ""
    if cmd.descriptor:
        require(
            " ".join(cmd.descriptor.casefold().split()) in " ".join(raw.casefold().split()),
            "descriptor_conflict",
        )
    current = movement_identity(bank, account, movement) or {}
    alias = current.get("merchant_alias")
    if cmd.descriptor and alias:
        require(cmd.descriptor.casefold() == alias["descriptor"].casefold(), "descriptor_conflict")
    return {
        "movement_uid": movement["uid"],
        "movement_version": movement["version"],
        "observed_party_uid": movement["party_uid"],
        "observed_name": (alias or {}).get("descriptor") or cmd.descriptor or t.counterparty_name,
        "merchant_alias": alias,
        "canonical_party_display_name": current.get("canonical_party_display_name"),
        "descriptor_source": "counterparty_name"
        if t.counterparty_name
        else "remittance_text"
        if raw
        else "missing",
        "canonical_party_uid": current.get("canonical_party_uid"),
        "version": current.get("version", 0),
        "decision": current.get("decision", "provisional"),
        "basis": current.get("basis", "unverified"),
        "reason": current.get("reason", "unassigned"),
        "can_create": False,
        "can_assign": bool(
            not movement["party_uid"]
            and not alias
            and current.get("decision") == "verified"
            and "finance.write" in bank.finance.capabilities
        ),
        "unassigned_merchant": bool(current.get("unassigned_merchant", not movement["party_uid"])),
        "bank_account_uid": account["uid"],
        "operating_company_uid": account["company_uid"],
    }


def assign(bank, movement_uid, cmd):
    from .recurring import check_account, evaluate, identity

    bank.finance.require("finance.configure")
    bank.finance.dependencies.base.require("base.configure")
    movement = bank.movement(movement_uid)
    account = bank.account(movement["bank_account_uid"])
    bank.validate_movement(movement, account, cmd.expected_movement_version)
    require(
        not movement["payment_uid"] and movement["state"] in ("unmatched", "needs_review"),
        "already_settled",
    )
    guards = [
        check_account(bank, account),
        one_guard(
            select(BankMovement.uid)
            .where(BankMovement.uid == movement_uid, BankMovement.version == movement["version"])
            .with_for_update(),
            "assignment_movement",
        ),
    ]
    current = identity(bank, account, movement["party_uid"], guards) or {}
    journal = assignment_log(bank, movement)
    if cmd.canonical_party_uid:
        require(
            not movement["party_uid"] or current.get("unassigned_merchant"),
            "scoped_mapping_required",
        )
        legal = approved_invoice_identity(bank, account, cmd.canonical_party_uid, guards)
        require(
            legal["decision"] == "verified"
            and legal["canonical_party_uid"] == str(cmd.canonical_party_uid)
            and legal["version"] == cmd.expected_issuer_version,
            "issuer_unverified",
        )
    else:
        require(journal.version, "assignment_missing")
    data = cmd.model_dump(mode="json", exclude={"request_uid", "expected_version"})
    data.update(
        bank_account_uid=account["uid"],
        movement_digest=movement["evidence_sha256"],
        observed_version=current.get("version", 0),
    )
    journal.save(cmd, data, guards)
    return evaluate(bank, movement_uid)
