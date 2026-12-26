"""Reviewed statement input. No connection or provider grant is accepted."""

import re
from datetime import date
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import Field, model_validator

from .banking_contracts import DIGEST, SourceAccount, Transaction
from .schemas import Input, Version

CONTRACT = "finance.statement-intake@v1"
AccountKind = Literal["bank", "credit_card"]
EntryKind = Literal["purchase", "refund", "repayment", "debit", "credit", "reversal"]


class StatementScope(Input):
    contract: Literal["finance.statement-intake@v1"]
    actor_uid: UUID
    installation_uid: UUID
    binding_generation: Version
    request_uid: UUID


class StatementAccount(StatementScope):
    account_kind: AccountKind
    source: SourceAccount
    bank_account_uid: UUID | None = None

    @model_validator(mode="after")
    def masked(self):
        if (
            self.source.adapter_key != "user_upload"
            or not self.source.masked_label
            or len(re.findall(r"\d", self.source.masked_label)) > 4
        ):
            raise ValueError("A statement requires a masked upload source")
        return self


class StatementMapping(Input):
    contract: Literal["finance.statement-intake@v1"] = CONTRACT
    account_kind: AccountKind
    mapping_uid: UUID
    bank_account_uid: UUID
    version: Version


class ReviewedRow(StatementScope):
    origin: Literal["user_upload"]
    source_account_uid: UUID
    bank_account_uid: UUID
    operating_company_uid: UUID
    expected_mapping_version: Version
    batch_uid: UUID
    evidence_uid: UUID
    statement_sha256: DIGEST
    row_locator: Version
    entry_kind: EntryKind
    booking_digest: DIGEST | None = None
    transaction: Transaction
    confirmed: bool = Field(strict=True)

    @model_validator(mode="after")
    def reviewed_booking(self):
        tx = self.transaction
        if not self.confirmed or tx.booking_status != "booked":
            raise ValueError("Only confirmed booked rows are admissible")
        if self.entry_kind == "reversal":
            if tx.correction != "reversal":
                raise ValueError("Mark the reversing transaction explicitly")
        elif tx.correction or (
            (Decimal(tx.signed_amount) < 0) != (self.entry_kind in {"purchase", "debit"})
        ):
            raise ValueError("Check the transaction direction and classification")
        return self


class StatementRow(ReviewedRow):
    page: Version


class StatementDecision(Input):
    request_uid: UUID
    expected_version: Version
    action: Literal["link", "separate"]
    reason: str = Field(min_length=1, max_length=500)
    movement_uid: UUID | None = None
    expected_movement_version: Version | None = None

    @model_validator(mode="after")
    def link(self):
        if bool(self.movement_uid) != bool(self.expected_movement_version) or (
            (self.action == "link") != bool(self.movement_uid)
        ):
            raise ValueError("Only linking requires a movement and version")
        return self


class StatementCandidate(Input):
    display_name: str
    origin: Literal["user_upload", "other"]
    page: Version | None = None
    row_locator: Version | None = None
    movement_uid: UUID
    version: Version
    booking_date: date
    signed_amount: str
    currency_code: str


class UploadReceipt(Input):
    contract: str
    origin: Literal["user_upload"] = "user_upload"
    receipt_uid: UUID
    version: Version
    bank_account_uid: UUID
    account_kind: AccountKind
    outcome: Literal["recorded", "linked", "review", "separate"]
    movement_uid: UUID | None = None
    movement_version: Version | None = None
    entry_kind: EntryKind
    booking_date: date
    signed_amount: str
    currency_code: str
    row_locator: Version
    evidence_uid: UUID | None = None
    reason: str | None = None
    actions: list[Literal["link", "separate"]] = Field(default_factory=list)
    candidates: list[StatementCandidate] = Field(default_factory=list)


class StatementReceipt(UploadReceipt):
    contract: Literal["finance.statement-intake@v1"] = CONTRACT
    page: Version


class StatementPage(Input):
    contract: Literal["finance.statement-intake@v1"] = CONTRACT
    items: list[StatementReceipt]
    page_index: int
    has_next: bool
