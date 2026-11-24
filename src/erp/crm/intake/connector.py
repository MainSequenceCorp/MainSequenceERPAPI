"""Read immutable review evidence under the active ERP registration."""

import ipaddress
from dataclasses import dataclass, field
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from src.erp.crm.repositories.errors import ResourceConflict
from src.erp.crm.services.operations import ServiceUnavailable
from src.erp.user_preferences.connector_registry import local_target
from src.erp.user_preferences.evidence import received
from src.erp.user_preferences.scope import configured_scope
from src.erp.user_preferences.errors import UserPreferencesError
from src.erp.user_preferences.integrations import LOCAL_TOKEN_HEADER

from .contacts_source import ContactCandidate, ContactProposal

FENCE_PATH = "/api/crm/v1/intake/grants/"
BindingKey = Annotated[str, StringConstraints(min_length=1, max_length=128)]

ClaimToken = Annotated[str, StringConstraints(min_length=32, max_length=40000)]
AccountKey = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
Generation = Annotated[int, Field(strict=True, ge=1, le=2**63 - 1)]


class BindingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    binding: BindingKey


class ResolveContacts(BindingRequest):
    claim_tokens: list[ClaimToken] = Field(min_length=1, max_length=50)


class ContactDecision(BindingRequest):
    action: Literal["create", "link", "skip"]
    target_uid: UUID | None = None
    expected_version: Annotated[int, Field(strict=True, ge=1)] | None = None
    values: ContactProposal | None = None


class CommitContact(ContactDecision):
    claim_token: ClaimToken


class FenceTransition(BindingRequest):
    installation_uid: UUID
    connection_uid: UUID
    actor_uid: UUID
    account_key: AccountKey
    generation: Generation
    action: Literal["open", "close"]


class RedeemedContact(BaseModel):
    model_config = ConfigDict(extra="forbid")

    adapter_id: str = Field(min_length=1, max_length=128)
    installation_uid: UUID
    connection_uid: UUID
    account_key: AccountKey
    external_id: str = Field(min_length=1, max_length=1024)
    email: str | None = Field(max_length=320)
    payload_hash: AccountKey
    generation: Generation
    candidate: ContactCandidate | None = None


def is_loopback(host: str | None) -> bool:
    if host is None:
        return False
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


@dataclass(frozen=True)
class ConnectorBinding:
    installation_uid: UUID
    release_uid: UUID | None = None
    workload_uid: UUID | None = None
    local_origin: str | None = None
    local_token: str | None = field(default=None, repr=False)
    binding_generation: int | None = None
    registration: object | None = None
    local: bool = False

    @classmethod
    def from_registration(cls, binding, *, local):
        try:
            target = local_target(binding.release_uid) if local else None
            if local and not target.token:
                raise ValueError("Missing local connector credential")
            return cls(
                binding.installation_uid,
                release_uid=binding.release_uid,
                workload_uid=binding.workload_uid,
                local_origin=target.origin if target else None,
                local_token=target.token if target else None,
                binding_generation=binding.generation, registration=binding, local=local,
            )
        except (UserPreferencesError, ValueError) as exc:
            raise ServiceUnavailable("The registered source is unavailable") from exc

    def redeem_as(self, actor_uid, token, purpose, *, binding, result_model):
        try:
            if not self.registration or self.registration.key != binding:
                raise ResourceConflict("Review workflow changed")
            payload = received(configured_scope(local=self.local), self.registration, actor_uid,
                               purpose, token, local=self.local)
            claim = result_model.model_validate(payload)
            if claim.installation_uid != self.installation_uid:
                raise ValueError("Incorrect connector installation")
            if purpose == "commit" and (
                claim.candidate is None or claim.candidate.external_id != claim.external_id
            ):
                raise ValueError("Missing reviewed candidate")
            return claim
        except (UserPreferencesError, ValueError) as exc:
            raise ResourceConflict("The accepted review is unavailable or expired") from exc
