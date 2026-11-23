"""Contact candidate accepted for CRM review."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from src.erp.crm.models.common import Email, Phone


class ContactProposal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    first_name: str | None = Field(default=None, max_length=255)
    last_name: str | None = Field(default=None, max_length=255)
    title: str | None = Field(default=None, max_length=255)
    emails: list[Email] = Field(default_factory=list, max_length=20)
    phones: list[Phone] = Field(default_factory=list, max_length=20)



class ContactCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    external_id: str = Field(min_length=1, max_length=1024)
    source: str = Field(default="contacts", max_length=64)
    first_name: str | None = Field(default=None, max_length=255)
    last_name: str | None = Field(default=None, max_length=255)
    email: str | None = Field(default=None, max_length=320)
    emails: list[Annotated[str, Field(max_length=320)]] = Field(default_factory=list, max_length=20)
    phones: list[Annotated[str, Field(max_length=100)]] = Field(default_factory=list, max_length=20)
