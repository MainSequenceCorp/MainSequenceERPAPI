"""Finance's read-only projection of supplier observations for Business Directory."""

from decimal import Decimal

from sqlalchemy import func, select

from src.erp.base.service import BaseError
from src.erp.base.supplier_resolutions import record_key

from .banking import digest, one_guard, uid
from .metatables import BankAccount, BankIntakeOperation, BankMovement, Invoice


def merchant_flags(bank, account_uid, party):
    """Quarantine legacy anonymous bookings without relying on a display label."""
    unmarked = {"unassigned_merchant": False}
    anonymous = bank.one(
        select(BankMovement.uid).where(
            BankMovement.bank_account_uid == uid(account_uid),
            BankMovement.party_uid == uid(party),
            BankMovement.signed_amount.like("-%"),
            func.trim(func.coalesce(BankMovement.evidence["counterparty_name"].as_string(), ""))
            == "",
            func.trim(
                func.coalesce(BankMovement.evidence["counterparty_fingerprint"].as_string(), "")
            )
            == "",
        )
    )
    if not anonymous:
        return unmarked
    observed = bank.finance.dependencies.base.get("parties", party)
    if (observed.get("identity") or {}).get("tax_identifier"):
        return unmarked
    receipt = bank.one(
        select(BankIntakeOperation.uid).where(
            BankIntakeOperation.environment_uid == bank.scope,
            BankIntakeOperation.result["party_uid"].as_string() == str(party),
            BankIntakeOperation.request_sha256
            == digest(["create-banking-vendor", observed["name"]]),
            BankIntakeOperation.request_sha256
            != digest(["create-banking-vendor", "Unassigned merchant"]),
        )
    )
    if receipt:
        return unmarked
    return {
        "unassigned_merchant": True,
        "can_configure": False,
        "decision": "provisional",
        "reason": "unassigned_merchant",
        "canonical_party_uid": None,
        "canonical_party_display_name": None,
        "canonical_party_version": None,
    }


def checked_account(bank, key, *, target=None):
    account = bank.one(
        select(BankAccount.__table__).where(
            BankAccount.environment_uid == bank.scope,
            BankAccount.uid == uid(key["bank_account_uid"]),
            BankAccount.company_uid == uid(key["operating_company_uid"]),
        )
    )
    if not account:
        raise BaseError(409, "account_scope", "Verify the company and account")
    observation = (
        select(BankMovement.uid)
        .where(
            BankMovement.bank_account_uid == uid(account["uid"]),
            BankMovement.party_uid == uid(key["observed_party_uid"]),
        )
        .limit(1)
    )
    if not bank.one(observation):
        raise BaseError(409, "merchant_scope", "No account observation for that party")
    if target and merchant_flags(bank, account["uid"], target)["unassigned_merchant"]:
        raise BaseError(409, "unassigned_merchant", "Select an independently identified merchant")
    return {
        **merchant_flags(bank, account["uid"], key["observed_party_uid"]),
        "bank_account_display_name": account["masked_label"],
        "bank_account_version": account["intake_version"],
    }, [
        one_guard(
            select(BankAccount.uid)
            .where(
                BankAccount.uid == uid(account["uid"]),
                BankAccount.environment_uid == bank.scope,
                BankAccount.company_uid == uid(key["operating_company_uid"]),
                BankAccount.intake_version == account["intake_version"],
            )
            .with_for_update(),
            "merchant_account",
        ),
        one_guard(observation.with_for_update(), "observed_merchant"),
    ]


def observations(bank, party):
    bank.finance.require("finance.read")
    bills = bank.store.read(
        select(Invoice.operating_company_uid)
        .where(
            Invoice.party_uid == party,
            Invoice.kind == "vendor",
            Invoice.snapshot["supplier_reference"].as_string().is_not(None),
        )
        .distinct()
        .limit(100)
    )
    for bill in bills:
        yield record_key(bill["operating_company_uid"], "finance.mail-import", party), {}
    accounts = bank.store.read(
        select(BankAccount.__table__)
        .where(
            BankAccount.environment_uid == bank.scope,
            select(BankMovement.uid)
            .where(
                BankMovement.bank_account_uid == BankAccount.uid, BankMovement.party_uid == party
            )
            .exists(),
        )
        .limit(100)
    )
    for account in accounts:
        amounts = bank.store.read(
            select(BankMovement.signed_amount)
            .where(
                BankMovement.bank_account_uid == uid(account["uid"]),
                BankMovement.party_uid == party,
                BankMovement.payment_uid.is_(None),
                BankMovement.state.in_(["unmatched", "needs_review"]),
            )
            .limit(100)
        )
        debits = {
            -Decimal(item["signed_amount"])
            for item in amounts
            if Decimal(item["signed_amount"]) < 0
        }
        possible = bank.store.read(
            select(
                Invoice.party_uid,
                Invoice.party_name,
                Invoice.total,
                Invoice.allocated,
                Invoice.uid,
                Invoice.state,
            )
            .where(
                Invoice.operating_company_uid == uid(account["company_uid"]),
                Invoice.currency_uid == uid(account["currency_uid"]),
                Invoice.kind == "vendor",
                Invoice.state.in_(["posted", "draft"]),
            )
            .order_by(Invoice.document_date.desc())
            .limit(100)
        )
        yield (
            record_key(account["company_uid"], "banking", party, account["uid"]),
            {
                **merchant_flags(bank, account["uid"], party),
                "bank_account_display_name": account["masked_label"],
                "bank_account_version": account["intake_version"],
                "suggestions": [
                    {
                        "party_uid": row["party_uid"],
                        "display_name": row["party_name"],
                        "invoice_uid": row["uid"],
                        "state": row["state"],
                        "reason": "amount_only",
                    }
                    for row in possible
                    if Decimal(row["total"]) - Decimal(row["allocated"]) in debits
                ],
            },
        )
