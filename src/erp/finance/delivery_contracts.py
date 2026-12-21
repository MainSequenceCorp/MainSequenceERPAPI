"""Wire types shared by the admitted connector and the Finance review surface."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from erp_mail_contracts import BillAssertion, verify_evidence
from erp_mail_contracts.commands import InvoiceFileUpload
from pydantic import Field, model_validator

from .banking_contracts import DIGEST
from .schemas import Input, Version

CONTRACT = "finance.document-admission@v1"
Source = Literal["inbox", "drive"]
Target = Literal["invoice", "expense"]


class ReceiptQuery(Input):
    contract: Literal["finance.document-admission@v1"]
    actor_uid: UUID
    installation_uid: UUID
    binding_generation: Version
    request_uid: UUID


class DocumentAdmission(ReceiptQuery):
    source: Source
    event_uid: UUID
    default_operating_company_uid: UUID
    segment: Version
    original_sha256: DIGEST
    assertion: BillAssertion
    invoice_file: InvoiceFileUpload | None = None
    execute: bool = Field(default=False, strict=True)

    @model_validator(mode="after")
    def cited(self):
        verify_evidence(self.assertion)
        return self


class DeliveryDecision(Input):
    request_uid: UUID
    expected_version: Version
    action: Literal["link", "separate", "defer"]
    reason: str = Field(min_length=1, max_length=500)
    target_kind: Target | None = None
    target_uid: UUID | None = None
    expected_target_version: Version | None = None
    distinct_reference: str | None = Field(default=None, min_length=1, max_length=160)

    @model_validator(mode="after")
    def choice(self):
        target = (self.target_kind, self.target_uid, self.expected_target_version)
        if (self.action == "link" and not all(target)) or (self.action != "link" and any(target)):
            raise ValueError("A link requires a complete candidate and version")
        if (self.action == "separate") != bool(self.distinct_reference):
            raise ValueError("A separate draft requires a distinct reference")
        return self


class Candidate(Input):
    target_kind: Target
    target_uid: UUID
    version: Version
    display_name: str


class DeliveryReceipt(Input):
    contract: Literal["finance.document-admission@v1"] = CONTRACT
    receipt_uid: UUID
    version: int
    source: Source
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
    operating_company_uid: UUID
    operating_company_display_name: str
    reference: str | None
    target_kind: Target | None = None
    target_uid: UUID | None = None
    target_version: Version | None = None
    original_confirmed: bool
    original_sha256: DIGEST | None = None
    differences: list[str] = Field(default_factory=list)
    candidates: list[Candidate] = Field(default_factory=list)
    actions: list[Literal["link", "separate", "defer"]] = Field(default_factory=list)
    occurred_at: datetime | None = None


class DeliveryPage(Input):
    contract: Literal["finance.document-admission@v1"] = CONTRACT
    items: list[DeliveryReceipt]
    page_index: int
    has_next: bool
