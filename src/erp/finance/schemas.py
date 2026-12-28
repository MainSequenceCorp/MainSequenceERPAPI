"""Strict Finance API inputs; decimal strings and explicit version fences."""

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

DecimalText = Annotated[
    str, Field(pattern=r"^(?:0|[1-9][0-9]{0,17})(?:\.[0-9]{1,12})?$", max_length=32, strict=True)
]
Version = Annotated[int, Field(ge=1, strict=True)]
Reference = Annotated[str, Field(pattern=r"^[A-Z0-9][A-Z0-9._/-]{0,63}$")]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class LineInput(Input):
    description: str = Field(min_length=1, max_length=4000)
    quantity: DecimalText | None = None
    unit_price: DecimalText | None = None
    line_amount: DecimalText | None = None
    amount_basis: Literal["net", "gross"] | None = None
    discount: DecimalText = "0"
    tax_rate: DecimalText = "0"

    @model_validator(mode="before")
    @classmethod
    def priced_defaults(cls, values):
        if isinstance(values, dict) and values.get("line_amount") is None:
            return {"quantity": "1", "unit_price": "0", **values}
        return values

    @model_validator(mode="after")
    def amount_or_rate(self):
        if self.line_amount is not None:
            if self.amount_basis is None or self.unit_price is not None:
                raise ValueError("A printed amount requires net or gross basis and no unit price")
            if "tax_rate" not in self.model_fields_set:
                raise ValueError("Confirm the tax rate for the printed amount, including zero")
        elif self.amount_basis is not None or self.unit_price is None or self.quantity is None:
            raise ValueError("Provide quantity and unit price or a printed amount with its basis")
        return self

    @field_validator("quantity")
    @classmethod
    def positive(cls, value):
        if value is not None and Decimal(value) <= 0:
            raise ValueError("Quantity must be positive")
        return value

    @field_validator("discount", "tax_rate")
    @classmethod
    def percentage(cls, value):
        if Decimal(value) > 100:
            raise ValueError("Percentage must be between 0 and 100")
        return value


class DocumentInput(Input):
    name: Reference
    kind: Literal["customer", "vendor"] = "customer"
    party_uid: UUID
    operating_company_uid: UUID
    currency_uid: UUID
    document_date: date
    notes: str = Field(default="", max_length=4000)


class InvoiceInput(DocumentInput):
    due_date: date | None = None
    lines: list[LineInput] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def line_basis(self):
        if self.kind != "vendor" and any(line.line_amount is not None for line in self.lines):
            raise ValueError("Only vendor bills accept printed line amounts")
        return self

    @model_validator(mode="after")
    def dates(self):
        if self.due_date is None:
            if self.kind == "customer":
                raise ValueError("A customer invoice requires a due date")
        elif self.due_date < self.document_date:
            raise ValueError("Due date cannot precede invoice date")
        return self


CollectionMethod = Literal["automatic_charge", "direct_debit", "bank_transfer", "card", "cash"]


class VendorBillInput(InvoiceInput):
    """Mail projection only. Direct corrections use the versioned Finance command."""

    kind: Literal["vendor"] = "vendor"
    collection_method: CollectionMethod | None = None


class PaymentInput(DocumentInput):
    amount: DecimalText
    external_reference: str = Field(default="", max_length=200)

    @field_validator("amount")
    @classmethod
    def positive(cls, value):
        if Decimal(value) <= 0:
            raise ValueError("Payment amount must be positive")
        return value


class InvoiceCreate(InvoiceInput):
    request_uid: UUID


class InvoiceUpdate(InvoiceInput):
    expected_version: Version


class PaymentCreate(PaymentInput):
    request_uid: UUID


class PaymentUpdate(PaymentInput):
    expected_version: Version


class VersionInput(Input):
    expected_version: Version


class ExpensePersonLink(VersionInput):
    person_uid: UUID


class VoidInput(VersionInput):
    reason: str = Field(min_length=1, max_length=1000)


class AllocationInput(Input):
    request_uid: UUID
    invoice_uid: UUID
    payment_uid: UUID
    amount: DecimalText
    expected_invoice_version: Version
    expected_payment_version: Version

    @field_validator("amount")
    @classmethod
    def positive(cls, value):
        if Decimal(value) <= 0:
            raise ValueError("Allocation amount must be positive")
        return value


class ReverseAllocation(Input):
    expected_invoice_version: Version
    expected_payment_version: Version


class FromSalesInput(Input):
    request_uid: UUID
    order_uid: UUID
    expected_order_version: Version
    name: Reference
    document_date: date
    due_date: date
    tax_rate: DecimalText = "0"

    @field_validator("tax_rate")
    @classmethod
    def percentage(cls, value):
        if Decimal(value) > 100:
            raise ValueError("Tax percentage must be between 0 and 100")
        return value

    @model_validator(mode="after")
    def dates(self):
        if self.due_date < self.document_date:
            raise ValueError("Due date cannot precede invoice date")
        return self


class PurchaseBillInput(Input):
    request_uid: UUID
    name: Reference
    document_date: date
    due_date: date | None = None
    tax_rate: DecimalText = "0"


class ExpenseSettlement(VersionInput):
    request_uid: UUID
    action: Literal["company_paid", "personal_outlay", "reimburse", "reverse"]
    evidence_reference: str = Field(min_length=1, max_length=250)
    movement_uid: UUID | None = None
    expected_movement_version: Version | None = None
    payee_uid: UUID | None = None

    @model_validator(mode="after")
    def movement_required(self):
        needs_debit = self.action in {"company_paid", "reimburse"}
        for field in (self.movement_uid, self.expected_movement_version, self.payee_uid):
            if (field is not None) != needs_debit:
                raise ValueError("Supply the movement, its version and payee only for a booked debit")
        return self
