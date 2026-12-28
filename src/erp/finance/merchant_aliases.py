"""Bind Directory aliases to immutable, single-source bank observations."""

import re
from typing import Literal
from uuid import UUID

from sqlalchemy import select

from src.erp.base.merchant_aliases import (
    KIND,
    append_alias,
    compatible_supplier,
    current_alias,
    replay,
)
from src.erp.base.metatables import OperatingCompany
from src.erp.base.metatables import SupplierResolution as Event
from src.erp.base.supplier_resolutions import active, key_uid
from src.erp.module_access import admitted_guards

from .banking import one_guard
from .decisions import fingerprint, require, uid
from .metatables import BankAccount, BankMovement, BankMovementSource
from .schemas import Input
from .supplier_links import merchant_flags

# The E-COMM merchant ends before the asterisk. Never search a payment narrative.
TOKEN = r"[A-Za-z][A-Za-z0-9.-]{2,39}"
CARD = re.compile(
    r"E-COMM +[0-9]+,[0-9]{2} +[A-Z]{2} +[A-Z][0-9] +[0-9]{2}\.[0-9]{2}\. +"
    r"[0-9]{2}:[0-9]{2} +(" + TOKEN + r") +\*[^*\r\n]+"
)
GENERIC = {
    "unknown",
    "unassigned",
    "merchant",
    "payment",
    "transfer",
    "card",
    "none",
    "other",
    "cash",
    "debit",
    "purchase",
    "pos",
    "anonymous",
    "refund",
    "e-comm",
}


class MerchantAlias(Input):
    alias_uid: UUID
    version: int
    descriptor: str
    descriptor_source: Literal["card_merchant", "remittance_text"]
    movement_uid: UUID
    movement_version: int
    bank_account_uid: UUID
    bank_account_display_name: str
    account_version: int
    source: str
    operating_company_uid: UUID
    operating_company_display_name: str
    decision: Literal["verified", "conflict", "revoked", "unconfirmed"]
    canonical_party_uid: UUID | None
    canonical_party_display_name: str | None
    can_configure: bool
    can_revoke: bool


class MerchantAliases(Input):
    items: list[MerchantAlias]


def descriptor(transaction):
    if (
        transaction.counterparty_fingerprint
        or transaction.counterparty_name
        or transaction.correction
    ):
        return None
    raw = (transaction.remittance_text or "").strip()
    card = CARD.fullmatch(raw)
    name = card[1] if card else raw
    if not re.fullmatch(TOKEN, name) or name.casefold() in GENERIC:
        return None
    return name, "card_merchant" if card else "remittance_text"


def observation(bank, account, movement, guards=None):
    tx = bank.transaction(movement)
    parsed = descriptor(tx)
    if (
        not parsed
        or tx.booking_status != "booked"
        or not movement["signed_amount"].startswith("-")
        or movement["reverses_movement_uid"]
        or movement["bank_account_uid"] != account["uid"]
    ):
        return None
    name, origin = parsed
    source = BankMovementSource
    where = (source.movement_uid == uid(movement["uid"]), source.environment_uid == bank.scope)
    rows = bank.store.read(select(source.__table__).where(*where).limit(2))
    if len(rows) != 1 or rows[0]["evidence_sha256"] != movement["evidence_sha256"]:
        return None
    row = rows[0]
    if guards is not None:
        guards.append(one_guard(select(source.uid).where(*where).with_for_update(), "alias_source"))
    key = dict(
        source="banking",
        operating_company_uid=account["company_uid"],
        bank_account_uid=account["uid"],
        installation_uid=row["installation_uid"],
        source_account_uid=row["source_account_uid"],
        adapter=row["adapter_key"],
        merchant=name.casefold(),
    )
    return key_uid(bank.scope, key), key, name, origin


def resolve_alias(bank, account, movement, current, guards=None):
    """The original party is evidence, never the reuse key or a write target."""
    if (current or {}).get("unassigned_merchant"):
        return current
    found = observation(bank, account, movement, guards)
    if not found:
        return current
    subject, key, name, origin = found
    directory = bank.finance.dependencies.base
    version, saved = current_alias(directory, bank.scope, subject, guards)
    company = directory.get("operating-companies", account["company_uid"])
    if company.get("archived_at"):
        return current
    if guards is not None:
        guards.append(active(OperatingCompany, company))
    target = saved.get("canonical_party_uid")
    conflict = (current or {}).get("decision") == "conflict"
    supplier = None
    if target:
        supplier = compatible_supplier(
            directory,
            bank.scope,
            company["uid"],
            movement["party_uid"],
            target,
            saved["party_version"],
            guards,
        )
        conflict |= (
            not supplier
            or (current or {}).get("canonical_party_uid") not in (None, target)
            or merchant_flags(bank, account["uid"], target)["unassigned_merchant"]
        )
    status = (
        "conflict"
        if conflict
        else "verified"
        if supplier
        else "revoked"
        if version
        else "unconfirmed"
    )
    alias = dict(
        alias_uid=str(subject),
        version=version,
        descriptor=name,
        descriptor_source=origin,
        movement_uid=movement["uid"],
        movement_version=movement["version"],
        bank_account_uid=account["uid"],
        bank_account_display_name=account["masked_label"],
        account_version=account["intake_version"],
        source=key["adapter"],
        operating_company_uid=company["uid"],
        operating_company_display_name=company["display_name"],
        decision=status,
        canonical_party_uid=target if status == "verified" else None,
        canonical_party_display_name=supplier["display_name"] if status == "verified" else None,
        can_configure="base.configure" in directory.capabilities
        and "finance.configure" in bank.finance.capabilities,
        can_revoke=bool(target),
    )
    result = dict(
        operating_company_uid=company["uid"],
        bank_account_uid=account["uid"],
        observed_party_uid=movement["party_uid"],
        observed_party_display_name=name,
        unassigned_merchant=False,
        decision="provisional",
        canonical_party_uid=None,
        version=0,
        basis="unverified",
        reason="unassigned",
    )
    result.update(current or {})
    result["merchant_alias"] = alias
    if target or conflict:
        result.update(
            canonical_party_uid=alias["canonical_party_uid"],
            canonical_party_display_name=alias["canonical_party_display_name"],
            canonical_party_version=saved.get("party_version") if not conflict else None,
            basis="merchant_alias",
            version=version,
            decision=status,
            reason="supplier_conflict" if conflict else "verified_supplier",
        )
    return result


def view(bank, movement_uid):
    from .merchant_resolution import movement_identity

    bank.finance.require("finance.read")
    movement = bank.movement(movement_uid)
    account = bank.account(movement["bank_account_uid"])
    if movement["payment_uid"] or movement["state"] not in ("unmatched", "needs_review"):
        # Keep the alias manageable after settlement without changing payment history.
        from .recurring import identity

        current = identity(bank, account, movement["party_uid"])
        return (resolve_alias(bank, account, movement, current) or {}).get("merchant_alias")
    return (movement_identity(bank, account, movement) or {}).get("merchant_alias")


def change_alias(bank, movement_uid, command):
    from .merchant_resolution import assignment_log
    from .recurring import check_account, deny_if_found, identity

    directory = bank.finance.dependencies.base
    bank.finance.require("finance.read")
    bank.finance.require("finance.configure")
    directory.require("base.configure")
    require(
        str(directory.store.data_source_uid) == str(bank.store.data_source_uid), "source_mismatch"
    )
    movement = bank.movement(movement_uid)
    account = bank.account(movement["bank_account_uid"])
    digest = fingerprint([movement_uid, command.model_dump(mode="json")])
    if replay(directory, bank.scope, command, digest):
        return view(bank, movement_uid)
    bank.validate_movement(movement, account, command.expected_movement_version)
    require(account["intake_version"] == command.expected_account_version, "stale_account")
    assignment = assignment_log(bank, movement)
    guards = [
        *admitted_guards("finance", bank.store.data_source_uid),
        *admitted_guards("base", directory.store.data_source_uid),
        bank.movement_guard(movement),
        check_account(bank, account),
        assignment.guard(),
    ]
    found = observation(bank, account, movement, guards)
    require(found and found[0] == command.alias_uid, "alias_scope")
    subject, key, name, origin = found
    version, previous = current_alias(directory, bank.scope, subject, guards)
    require(version == command.expected_version, "stale_alias")
    target = command.canonical_party_uid
    if target:
        reversals = select(BankMovement.uid).where(BankMovement.reverses_movement_uid == movement_uid)
        require(not bank.one(reversals), "reversal")
        guards.append(deny_if_found(reversals, "alias_reversal"))
        company = directory.get("operating-companies", account["company_uid"])
        require(not company.get("archived_at"), "inactive_company")
        guards.append(active(OperatingCompany, company))
        current = identity(bank, account, movement["party_uid"], guards) or {}
        require(
            not assignment.version
            and not current.get("unassigned_merchant")
            and current.get("decision") != "conflict"
            and current.get("canonical_party_uid") in (None, str(target)),
            "supplier_conflict",
        )
        require(
            not merchant_flags(bank, account["uid"], target)["unassigned_merchant"]
            and compatible_supplier(
                directory,
                bank.scope,
                account["company_uid"],
                movement["party_uid"],
                target,
                command.expected_party_version,
                guards,
            ),
            "supplier_conflict",
        )
    else:
        require(previous.get("canonical_party_uid"), "alias_missing")
    data = dict(
        **key,
        descriptor=name,
        descriptor_source=origin,
        movement_uid=str(movement_uid),
        observed_party_uid=movement["party_uid"],
        movement_digest=movement["evidence_sha256"],
        canonical_party_uid=str(target) if target else None,
        party_version=command.expected_party_version,
        evidence_reference=command.evidence_reference,
    )
    append_alias(directory, bank.scope, command, digest, data, guards)
    return view(bank, movement_uid)


def party_aliases(bank, party):
    bank.finance.require("finance.read")
    directory = bank.finance.dependencies.base
    directory.get("parties", party)
    # Include the originating debit when the supplier has no movements of its own.
    origins = directory.store.read(
        select(Event.decision)
        .where(
            Event.environment_uid == bank.scope,
            Event.kind == KIND,
            Event.decision["canonical_party_uid"].as_string() == str(party),
        )
        .order_by(Event.occurred_at.desc())
        .limit(100)
    )
    movements = bank.store.read(
        select(BankMovement.uid)
        .join(BankAccount)
        .where(
            BankAccount.environment_uid == bank.scope,
            BankMovement.party_uid == party,
            BankMovement.signed_amount.like("-%"),
            BankMovement.payment_uid.is_(None),
            BankMovement.evidence["counterparty_fingerprint"].as_string().is_(None),
            BankMovement.evidence["counterparty_name"].as_string().is_(None),
        )
        .order_by(BankMovement.booking_date.desc(), BankMovement.uid)
        .limit(100)
    )
    observed = {row["uid"] for row in movements}
    items = {}
    for mid in dict.fromkeys(
        [row["decision"]["movement_uid"] for row in origins] + [r["uid"] for r in movements]
    ):
        alias = view(bank, uid(mid))
        if alias and (mid in observed or alias["canonical_party_uid"] == str(party)):
            items.setdefault(alias["alias_uid"], alias)
    return {"items": list(items.values())}
