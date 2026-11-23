"""Persisted mailbox grant identities and normalized email evidence."""

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from .models import MessageFields


class MailboxGrant(BaseModel):
    model_config = ConfigDict(extra="forbid")

    binding: str = Field(min_length=1, max_length=128)
    installation_uid: UUID
    connection_uid: UUID
    account_key: str = Field(pattern=r"^[0-9a-f]{64}$")
    generation: int = Field(ge=1, le=2**63 - 1, strict=True)


class ProviderMessage(MessageFields):
    provider_message_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,256}$")
    provider_thread_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,256}$")
    internal_date_ms: int = Field(ge=0, le=2**63 - 1, strict=True)
    rfc_message_id: str | None = Field(default=None, max_length=1000)
