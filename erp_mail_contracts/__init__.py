"""Versioned contracts shared by email extraction and the ERP receiver."""

import re
import unicodedata
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, create_model, model_validator

from .owners.base.schemas import PartyInput
from .owners.finance.schemas import CollectionMethod, InvoiceInput, LineInput

VERSION = "1"
FINANCE_MAIL = "google-workspace.finance.mail-import"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


def optional_fields(owner, names):
    """Retain the owner's constrained type/metadata without applying business defaults."""
    fields = {}
    for name in names:
        field = owner.model_fields[name]
        fields[name] = (field.rebuild_annotation() | None, None)
    return fields


class LineExtract(
    create_model(
        "ObservedLine",
        __base__=Strict,
        **optional_fields(
            LineInput, ("description", "quantity", "unit_price", "line_amount", "amount_basis", "discount", "tax_rate")
        ),
    )
):
    @model_validator(mode="after")
    def observed_values(self):
        if not self.model_dump(exclude_none=True):
            raise ValueError("An extracted line needs at least one observation")
        if self.quantity is not None:
            LineInput.positive(self.quantity)
        for percentage in (self.discount, self.tax_rate):
            if percentage is not None:
                LineInput.percentage(percentage)
        return self


class InvoiceExtract(
    create_model(
        "ObservedInvoice",
        __base__=Strict,
        **optional_fields(InvoiceInput, ("document_date", "due_date")),
    )
):
    lines: list[LineExtract] | None = Field(default=None, max_length=100)

    @model_validator(mode="after")
    def ordered(self):
        if self.document_date and self.due_date:
            InvoiceInput.dates(self)
        return self


class VendorBillExtract(InvoiceExtract):
    # Legacy wire 1 receipt digests must not acquire an extra null field.
    collection_method: CollectionMethod | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class PartyExtract(
    create_model("ObservedParty", __base__=Strict, **optional_fields(PartyInput, ("name", "kind")))
):
    tax_identifier: str | None = Field(default=None, max_length=255)


class InvoiceFacts(Strict):
    supplier: PartyExtract | None = None
    buyer_name: str | None = Field(default=None, max_length=511)
    buyer_email: EmailStr | None = Field(default=None, max_length=320)
    currency_code: str | None = Field(default=None, pattern="^[A-Z]{3}$")
    invoice_number: str | None = Field(default=None, max_length=160)
    purchase_order: str | None = Field(default=None, max_length=160)
    printed_total: str | None = Field(default=None, pattern=r"^[0-9]{1,18}(\.[0-9]{1,12})?$")


class Citation(Strict):
    path: str = Field(min_length=1, max_length=250)
    part: str = Field(min_length=1, max_length=128)
    quote: str = Field(min_length=1, max_length=500)


class BillAssertion(Strict):
    classification: Literal["finance.vendor_bill"]
    record: VendorBillExtract
    source_facts: InvoiceFacts
    evidence: list[Citation] = Field(max_length=800)

    def verify(self, passages):
        verify_evidence(self, passages)


class CustomerFacts(Strict):
    issuer_name: str | None = Field(default=None, max_length=511)
    customer_name: str | None = Field(default=None, max_length=511)
    invoice_number: str | None = Field(default=None, max_length=160)
    currency_code: str | None = Field(default=None, pattern="^[A-Z]{3}$")
    printed_total: str | None = Field(default=None, pattern=r"^[0-9]{1,18}(\.[0-9]{1,12})?$")


class SentInvoice(Strict):
    classification: Literal["finance.customer_invoice"]
    record: InvoiceExtract
    source_facts: CustomerFacts
    evidence: list[Citation] = Field(max_length=800)


def verify_evidence(assertion, passages=None):
    observed = {}

    def visit(value, path):
        if isinstance(value, dict):
            for key, child in value.items():
                visit(child, f"{path}/{key}")
        elif isinstance(value, list):
            for index, child in enumerate(value):
                visit(child, f"{path}/{index}")
        elif value is not None:
            observed[path] = value

    values = assertion.model_dump(mode="json", exclude_none=True)
    for key in ("classification", "record", "source_facts"):
        visit(values[key], "/" + key)
    cited = set()
    for citation in assertion.evidence:
        if citation.path not in observed or (
            passages is not None and citation.quote not in passages.get(citation.part, "")
        ):
            raise ValueError("Unverified email evidence")
        field = citation.path.rsplit("/", 1)[-1]
        value = observed[citation.path]
        if field == "collection_method":
            from .collection_terms import collection_method

            if collection_method(citation.quote) != value:
                raise ValueError("An explicit collection instruction is required")
        elif field in {
            "quantity",
            "unit_price",
            "discount",
            "tax_rate",
            "printed_total",
            "line_amount",
            "amount",
            "factor",
            "rounding_increment",
        }:
            # Match a complete number, allowing common invoice grouping and decimal separators.
            tokens = re.findall(
                r"(?<![\d.,])[-+]?\d+(?:[.,ʼ’\u00a0 ]\d{3})*(?:[.,]\d+)?", citation.quote
            )
            amounts = set()
            for token in tokens:
                cleaned = re.sub(r"[ʼ’\s]", "", token)
                alternatives = {cleaned, cleaned.replace(",", ".")}
                if re.fullmatch(r"[-+]?\d{1,3}(,\d{3})+(\.\d+)?", cleaned):
                    alternatives.add(cleaned.replace(",", ""))
                if re.fullmatch(r"[-+]?\d{1,3}(\.\d{3})+(,\d+)?", cleaned):
                    alternatives.add(cleaned.replace(".", "").replace(",", "."))
                for alternative in alternatives:
                    try:
                        amounts.add(Decimal(alternative))
                    except ArithmeticError:
                        pass
            if Decimal(str(value)) not in amounts:
                raise ValueError("Extracted amount differs from the cited text")
        elif field.endswith(("_date", "_on", "_until")):
            # Detect a contradictory explicit date even when the quoted words also describe terms.
            explicit = re.findall(r"(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)", citation.quote)
            if explicit and str(value) not in explicit:
                raise ValueError("Extracted date differs from the cited text")
        elif field == "buyer_email":
            address = re.escape(str(value))
            if not re.search(rf"(?<![\w.!#$%&'*+/=?^_\x60{{|}}~-]){address}(?![\w@-]|\.[\w-])", citation.quote, re.IGNORECASE):
                raise ValueError("The cited text does not identify the complete buyer email")
        elif field in {
            "invoice_number",
            "code",
            "supplier_reference",
            "tax_identifier",
            "customer_name",
            "issuer_name",
            "buyer_name",
            "name",
        }:

            def normalized(v):
                return " ".join(unicodedata.normalize("NFKC", v).casefold().split())

            if normalized(str(value)) not in normalized(citation.quote):
                raise ValueError("The cited text does not identify the extracted value")
        cited.add(citation.path)
    if cited != observed.keys():
        raise ValueError("An extracted field lacks evidence")


class Choice(Strict):
    value: UUID
    label: str


class Issue(Strict):
    path: str = Field(min_length=1, max_length=250)
    question: str
    choices: list[Choice] = Field(default_factory=list)


class ObjectDecision(Strict):
    label: str
    candidate_path: str
    action: Literal["match", "create"] | None = None
    uid: UUID | None = None
    depends_on: list[str] = Field(default_factory=list)


class ExpenseOriginal(Strict):
    uid: UUID
    filename: str = Field(min_length=1, max_length=255)
    media_type: Literal["application/pdf", "image/png", "image/jpeg"]
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class ImportResult(Strict):
    status: Literal[
        "ready",
        "needs_review",
        "already_exists",
        "automatically_classified",
        "created_after_review",
    ]
    issues: list[Issue] = Field(default_factory=list)
    objects: dict[str, ObjectDecision] = Field(default_factory=dict)
    party_uid: UUID | None = None
    invoice_uid: UUID | None = None
    record_uid: UUID | None = None
    expense_uid: UUID | None = None
    expense_original: ExpenseOriginal | None = None

    @model_validator(mode="after")
    def outcome(self):
        if bool(self.issues) != (self.status == "needs_review"):
            raise ValueError("Review requires an open issue")
        if self.status in {
            "already_exists",
            "automatically_classified",
            "created_after_review",
        } and not (self.invoice_uid or self.record_uid or self.expense_uid):
            raise ValueError("A confirmed ERP record UID is required")
        if self.expense_uid or self.expense_original:
            if (
                not self.expense_uid or not self.expense_original or self.invoice_uid
                or self.record_uid not in (None, self.expense_uid)
                or self.status not in {"already_exists", "automatically_classified", "created_after_review"}
            ):
                raise ValueError("A confirmed expense requires the identity and digest of its original")
        return self


from .commands import ImportCommand as ImportCommand
