"""An internal pair is an explicit classification of two existing bookings."""

from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field

from .banking_contracts import BankChargeScope
from .schemas import Input, Version
from .statement_contracts import AccountKind

CONTRACT = "finance.card-repayment@v1"
Contract = Literal["finance.card-repayment@v1"]
Reason = Annotated[str, Field(min_length=1, max_length=500)]


class TransferLeg(Input):
    movement_uid: UUID
    version: Version
    bank_account_uid: UUID
    display_name: str
    account_kind: AccountKind | None
    entry_kind: str | None
    booking_date: date
    signed_amount: str
    currency_code: str
    state: str
    source_label: str


class Transfer(Input):
    contract: Contract = CONTRACT
    transfer_uid: UUID
    version: Version
    status: Literal["confirmed", "undone"]
    debit: TransferLeg
    repayment: TransferLeg
    reason: Reason


class TransferView(Input):
    contract: Contract = CONTRACT
    movement: TransferLeg
    candidates: list[TransferLeg]
    page_index: int
    has_next: bool
    actions: list[Literal["confirm", "undo"]]
    reason: Literal["ineligible", "no_candidates"] | None
    transfer: Transfer | None


class TransferDecision(Input):
    request_uid: UUID
    expected_debit_version: Version
    expected_repayment_version: Version
    reason: Reason


class ConfirmTransfer(TransferDecision):
    debit_uid: UUID
    repayment_uid: UUID


class UndoTransfer(TransferDecision):
    expected_version: Version


class TransferStatusQuery(Input):
    scope: BankChargeScope


class TransferStatus(Input):
    contract: Contract = CONTRACT
    movement_uid: UUID
    movement_version: Version
    state: str
    excluded: bool
    reason: Literal["internal_transfer", "repayment"] | None
