"""Strict application-owned write contracts for ERP settings."""

from typing import Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from src.erp.modules import MODULES, OPTIONAL_MODULES


def optional_keys(keys):
    if len(set(keys)) != len(keys):
        raise ValueError("Module keys must be unique")
    if set(keys) - OPTIONAL_MODULES:
        raise ValueError("Only registered optional ERP module keys are accepted")
    return sorted(keys)


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PreferenceInput(Input):
    expected_version: int = Field(ge=0, strict=True)
    hidden_module_keys: list[str] = Field(max_length=len(OPTIONAL_MODULES))

    @field_validator("hidden_module_keys")
    @classmethod
    def valid_keys(cls, keys):
        return optional_keys(keys)


class ActivationProposal(Input):
    expected_version: int = Field(ge=0, strict=True)
    active_module_keys: list[str] = Field(max_length=len(OPTIONAL_MODULES))

    @field_validator("active_module_keys")
    @classmethod
    def valid_keys(cls, keys):
        return optional_keys(keys)


class ActivationInput(ActivationProposal):
    request_uid: UUID


class IntegrationActivationInput(Input):
    active: bool = Field(strict=True)
    expected_version: int = Field(ge=1, strict=True)
    request_uid: UUID


class IntegrationAdmissionInput(Input):
    actor_uid: UUID
    operation: Literal["read", "configure"] = "read"


class BankingCompanyInput(Input):
    actor_uid: UUID
    operating_company_uid: UUID | None = None
    page_index: int = Field(default=0, ge=0, le=100000)


class WorkflowSettings(Input):
    admin_only: bool = Field(default=False, strict=True)
    placement: Literal["connector_menu", "module_menu", "settings"] | None = None

    @model_validator(mode="after")
    def settings_requires_admin(self):
        if self.placement == "settings" and not self.admin_only:
            raise ValueError("Settings placement requires admin_only: true")
        return self


class ConnectorDeploymentInput(Input):
    site_release_uid: UUID
    site_revision_uid: UUID
    site_origin: str | None = Field(default=None, max_length=2048)
    api_release_uid: UUID | None = None
    api_revision_uid: UUID | None = None
    api_workload_uid: UUID | None = None
    required_module_keys: list[str] | None = Field(default=None, max_length=len(MODULES))
    # Accepted from earlier connector releases.
    job_run_uid: UUID | None = None
    mcp_resource_release_uid: UUID | None = None
    agent_uid: UUID | None = None
    expected_version: int | None = Field(default=None, ge=1, strict=True)

    @field_validator("required_module_keys")
    @classmethod
    def valid_required_modules(cls, keys):
        if keys is None:
            raise ValueError("Declare required ERP modules as a list")
        if len(set(keys)) != len(keys) or set(keys) - MODULES.keys():
            raise ValueError("Required ERP module keys must be registered and unique")
        return sorted(keys)

    @field_validator("api_release_uid", "api_workload_uid", "api_revision_uid")
    @classmethod
    def valid_api_release(cls, uid):
        if uid is None:
            raise ValueError("API references must be UUIDs when provided")
        return uid

    @model_validator(mode="after")
    def api_workload_requires_release(self):
        if self.api_revision_uid is not None and self.api_release_uid is None:
            raise ValueError("The API revision requires an API release")
        if self.api_workload_uid is not None and self.api_release_uid is None:
            raise ValueError("The API workload requires an API release")
        return self


class ConnectorApprovalInput(Input):
    expected_version: int = Field(ge=1, strict=True)
    surface: Literal["site", "mcp", "agent"]
    resource_uid: UUID | None


class ConnectorActivationInput(Input):
    enabled: bool = Field(strict=True)
    expected_version: int = Field(ge=1, strict=True)
    request_uid: UUID


class ConnectorBindingInput(Input):
    expected_revision: int = Field(ge=0, strict=True)
    release_uid: UUID
    workflows: list[str] = Field(max_length=32)
    workflow_settings: dict[str, WorkflowSettings] = Field(default_factory=dict, max_length=32)

    @model_validator(mode="after")
    def selected_workflow_settings(self):
        if self.workflow_settings.keys() - set(self.workflows):
            raise ValueError("Workflow settings must refer to a listed workflow")
        if len(set(self.workflows)) != len(self.workflows):
            raise ValueError("Workflow keys must be unique")
        return self
