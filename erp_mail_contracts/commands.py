"""Explicitly admitted ERP workflows, separate from the subject-classification catalogue."""

from typing import Annotated, Literal, Union
from uuid import UUID

from pydantic import Field, model_validator

from . import FINANCE_MAIL, VERSION, Strict, verify_evidence
from .registry import binding_for

PURCHASING_MAIL = "google-workspace.purchasing.mail-import"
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

    @model_validator(mode="after")
    def check_evidence(self):
        verify_evidence(self.assertion)
        return self
