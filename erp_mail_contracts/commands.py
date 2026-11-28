"""Explicitly admitted ERP workflows, separate from the subject-classification catalogue."""

from typing import Annotated, Literal, Union
from uuid import UUID

from pydantic import ConfigDict, Field, model_validator

from . import FINANCE_MAIL, VERSION, Strict, verify_evidence
from .registry import binding_for

PURCHASING_MAIL = "google-workspace.purchasing.mail-import"
INVOICE_FILE_MAX_BYTES = 2_000_000
INVOICE_FILE_MAX_BASE64 = 4 * ((INVOICE_FILE_MAX_BYTES + 2) // 3)
InvoiceMediaType = Literal["application/pdf", "image/png", "image/jpeg"]


class InvoiceFileUpload(Strict):
    model_config = ConfigDict(str_strip_whitespace=False)

    filename: str = Field(min_length=1, max_length=255)
    media_type: InvoiceMediaType
    content_base64: str = Field(min_length=4, max_length=INVOICE_FILE_MAX_BASE64, repr=False)


WORKFLOW_CLASSES = {
    FINANCE_MAIL: {"inbox": ("finance.vendor_bill",), "sent": ("finance.customer_invoice",)},
    PURCHASING_MAIL: {
        "inbox": ("purchasing.supplier_quotation",),
        "sent": ("purchasing.purchase_order",),
    },
}

EVENT_TYPES = tuple(
    dict.fromkeys(
        binding_for(stream, key).assertion_type()
        for streams in WORKFLOW_CLASSES.values()
        for stream, keys in streams.items()
        for key in keys
    )
)
Event = Annotated[Union[EVENT_TYPES], Field(discriminator="classification")]


class ImportCommand(Strict):
    stream: Literal["inbox", "sent"] = "inbox"
    actor_uid: UUID
    installation_uid: UUID
    binding_generation: int = Field(gt=0)
    event_uid: UUID
    contract_version: Literal["1"] = VERSION
    assertion: Event
    answers: dict[str, str] = Field(default_factory=dict, max_length=800)
    reviewed: bool = False
    execute: bool = False
    invoice_file: InvoiceFileUpload | None = None

    @model_validator(mode="after")
    def check_evidence(self):
        if self.invoice_file is not None and (
            self.stream != "inbox" or self.assertion.classification != "finance.vendor_bill"
        ):
            raise ValueError("An original invoice file is only accepted for incoming vendor bills")
        verify_evidence(self.assertion)
        return self
