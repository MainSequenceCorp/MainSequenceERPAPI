"""Finance's own, versioned evidence contract. No extraction service or mail DTOs."""

from datetime import date, datetime
from decimal import Decimal
from hashlib import sha256
from typing import Annotated, Literal
from uuid import UUID

from pydantic import ConfigDict, Field, TypeAdapter, model_validator

from .banking_contracts import DIGEST
from .delivery_contracts import Candidate, Target
from .schemas import DecimalText, Input, Version

CONTRACT = "finance.document-admission@v2"
Channel = Literal["cloud_storage", "email"]
Kind = Literal["supplier_invoice", "purchase_receipt"]
Action = Literal["link", "separate", "defer"]
Unit = Annotated[float, Field(strict=True, ge=0, le=1, allow_inf_nan=False)]
Offset = Annotated[int, Field(strict=True, ge=0, le=10_000_000)]
Money = TypeAdapter(DecimalText)
Header = Literal[
    "supplier_name",
    "supplier_tax_id",
    "buyer_name",
    "buyer_tax_id",
    "document_number",
    "issue_date",
    "currency",
    "subtotal",
    "tax",
    "total",
]
Line = Literal["description", "quantity", "unit_price", "tax", "total", "tax_rate", "amount_basis"]


class Citation(Input):
    page: Version
    start: Offset | None = None
    end: Offset | None = None
    bbox: tuple[Unit, Unit, Unit, Unit] | None = None

    @model_validator(mode="after")
    def anchor(self):
        if self.start is None and self.end is None and self.bbox is None:
            raise ValueError("Missing citation anchor")
        if self.start is not None or self.end is not None:
            if self.start is None or self.end is None or self.start >= self.end:
                raise ValueError("Invalid text interval")
        if self.bbox:
            left, top, right, bottom = self.bbox
            if left >= right or top >= bottom:
                raise ValueError("Invalid citation region")
        return self


class Cited(Input):
    confidence: Unit | None
    citations: list[Citation] = Field(min_length=1, max_length=16)


class Observed(Cited):
    value: str = Field(min_length=1, max_length=4000, strict=True)


class DocumentEvidence(Cited):
    classification: Kind
    page_count: int = Field(strict=True, ge=1, le=100)
    pages: list[Version] = Field(min_length=1, max_length=100)
    segment_id: DIGEST
    fields: dict[Header, Observed]
    line_items: list[dict[Line, Observed]] = Field(max_length=100)

    @model_validator(mode="after")
    def check_fields(self):
        if self.pages != list(range(1, self.page_count + 1)):
            raise ValueError("A single whole document is required")
        if any(c.page > self.page_count for c in self.citations):
            raise ValueError("Invalid classification page")
        for group in (self.fields, *self.line_items):
            for name, fact in group.items():
                if any(c.page > self.page_count for c in fact.citations):
                    raise ValueError("Citation outside the document")
                value = fact.value
                if name in {"subtotal", "total", "tax", "quantity", "unit_price", "tax_rate"}:
                    Money.validate_python(value)
                    if name == "tax_rate" and Decimal(value) > 100:
                        raise ValueError("Invalid tax rate")
                elif name == "currency":
                    if len(value) != 3 or not (
                        value.isascii() and value.isalpha() and value.isupper()
                    ):
                        raise ValueError("Invalid currency code")
                elif name == "issue_date":
                    if date.fromisoformat(value).isoformat() != value:
                        raise ValueError("Invalid date")
                elif name == "amount_basis":
                    if value not in {"net", "gross"}:
                        raise ValueError("Invalid amount basis")
                elif name != "description" and (len(value) > 160 or not value.isprintable()):
                    raise ValueError("Invalid printed label")
        if len(self.model_dump_json().encode()) > 1_000_000:
            raise ValueError("Evidence exceeds the private document limit")
        return self

    def values_by_name(self):
        return {key: fact.value for key, fact in self.fields.items()}


class InlineOriginal(Input):
    model_config = ConfigDict(str_strip_whitespace=False)

    media_type: Literal["application/pdf", "image/png", "image/jpeg"]
    content_base64: str = Field(strict=True, min_length=1, repr=False)


class ReceiptQueryV2(Input):
    contract: Literal["finance.document-admission@v2"]
    actor_uid: UUID
    installation_uid: UUID
    binding_generation: Version
    request_uid: UUID


class DocumentAdmissionV2(ReceiptQueryV2):
    event_uid: UUID
    source_channel: Channel
    default_operating_company_uid: UUID
    segment: int = Field(strict=True, ge=1, le=1)
    original_sha256: DIGEST
    evidence: DocumentEvidence = Field(repr=False)
    original: InlineOriginal | None = None
    execute: bool = Field(strict=True, default=False)

    @model_validator(mode="after")
    def single_segment(self):
        marker = f"segment-v1/{self.original_sha256}/1/{self.evidence.page_count}"
        if self.evidence.segment_id != sha256(marker.encode("ascii")).hexdigest():
            raise ValueError("Invalid evidence segment")
        return self


class DecisionV2(Input):
    request_uid: UUID
    expected_version: Version
    action: Action
    reason: str = Field(min_length=1, max_length=500, repr=False)
    target_kind: Target | None = None
    target_uid: UUID | None = None
    expected_target_version: Version | None = None

    @model_validator(mode="after")
    def choice(self):
        targets = {"target_kind", "target_uid", "expected_target_version"}
        if self.action == "link":
            if not all(getattr(self, field) for field in targets):
                raise ValueError("Select a current candidate")
        elif targets & self.model_fields_set:
            raise ValueError("Only a link accepts a target")
        return self


class DocumentSummary(Input):
    supplier_display_name: str | None = None
    issue_date: str | None = None
    currency: str | None = None
    gross_total: str | None = None


class ReceiptV2(Input):
    contract: Literal["finance.document-admission@v2"] = CONTRACT
    receipt_uid: UUID
    version: int = Field(ge=0)
    source_channel: Channel
    source_display_name: str
    operating_company_uid: UUID
    operating_company_display_name: str
    segment: Version
    document_kind: Kind | None
    reference: str | None
    summary: DocumentSummary
    status: Literal[
        "ready",
        "created",
        "existing",
        "review",
        "pending_original",
        "deferred",
        "linked",
        "separate",
    ]
    original_confirmed: bool
    can_download_original: bool
    occurred_at: datetime | None
    target_kind: Target | None = None
    target_uid: UUID | None = None
    target_version: Version | None = None
    differences: list[str] = Field(default_factory=list)
    candidates: list[Candidate] = Field(default_factory=list)
    actions: list[Action] = Field(default_factory=list)

    @model_validator(mode="after")
    def target(self):
        target = (self.target_kind, self.target_uid, self.target_version)
        if any(target) and not all(target):
            raise ValueError("Incomplete target")
        return self


class ConnectorReceiptV2(ReceiptV2):
    original_sha256: DIGEST


class DeliveryPageV2(Input):
    contract: Literal["finance.document-admission@v2"] = CONTRACT
    items: list[ReceiptV2]
    page_index: int
    has_next: bool
