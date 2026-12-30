"""Public metadata only. The ERP process owns the caller and extraction binding."""

import os
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

CONTRACT = "base.document-intake@v1"
SETTING = "ERP_BASE_DOCUMENT_INTAKE"
MAX_BYTES = 2_000_000
MEDIA = ["application/pdf", "image/png", "image/jpeg"]
Media = Literal["application/pdf", "image/png", "image/jpeg"]
Status = Literal["queued", "processing", "retry", "succeeded", "review", "duplicate", "failed"]
Ref = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,62}@v?[1-9][0-9]{0,7}$")]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class Submission(Strict):
    request_uid: UUID
    operating_company_uid: UUID
    document_uid: UUID | None = None
    expected_head_revision: int = Field(strict=True, ge=0, le=2_147_483_647)
    media_type: Media

    @model_validator(mode="after")
    def against_head(self):
        if bool(self.document_uid) != bool(self.expected_head_revision):
            raise ValueError("Check the document and its current revision")
        return self


class Upload(Submission):
    content_base64: str = Field(
        strict=True, min_length=1, max_length=((MAX_BYTES + 2) // 3) * 4, repr=False
    )


class Snapshot(Submission):
    artifact_uid: UUID
    artifact_revision: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")


class Sync(Strict):
    operating_company_uid: UUID
    expected_version: int = Field(strict=True, ge=1)


class Company(Strict):
    uid: UUID
    display_name: str


class Capabilities(Strict):
    contract: Literal["base.document-intake@v1"] = CONTRACT
    enabled: bool = False
    companies: list[Company] = Field(default_factory=list)
    media_types: list[Media] = Field(default_factory=lambda: list(MEDIA))
    max_bytes: int = MAX_BYTES
    can_upload: bool = False


class Revision(Strict):
    contract: Literal["base.document-intake@v1"] = CONTRACT
    operating_company_uid: UUID
    document_uid: UUID
    display_name: str
    revision: int
    version: int
    is_head: bool
    source: Literal["upload", "artifact"]
    media_type: Media
    byte_length: int
    created_at: datetime
    status: Status
    can_sync: bool
    can_replace: bool
    retry_after: int | None


class History(Strict):
    contract: Literal["base.document-intake@v1"] = CONTRACT
    items: list[Revision]
    total: int
    page_index: int
    page_size: int


class Grant(Strict):
    environment_uid: UUID
    actor_uid: UUID
    installation_uid: UUID
    companies: list[UUID] = Field(min_length=1, max_length=100)
    writable: bool = Field(default=False, strict=True)
    policy: Ref
    profile: Ref
    purpose: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,62}$")
    artifacts: dict[UUID, dict[UUID, Digest]] = Field(default_factory=dict)
    artifact_hosts: list[str] = Field(default_factory=list)

    @property
    def extraction(self):
        return dict(
            policy=self.policy,
            profile=self.profile,
            purpose=self.purpose,
            fields=["supplier_name", "document_number", "issue_date", "currency", "total"],
        )


def configured(*, local):
    # The published single-user local API resolves the SDK identity itself.
    # No workload credential or arbitrary target may be used for a hosted release.
    raw = os.environ.get(SETTING)
    if local and raw:
        try:
            return Grant.model_validate_json(raw)
        except ValidationError:
            # A broken optional integration must leave ordinary ERP readiness intact.
            return None
    return None
