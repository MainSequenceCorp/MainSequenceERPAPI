"""User Preferences owns its settings and admission metadata."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    MetaData,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from metatables import PlatformManagedMetaTable

OWNER_NAMESPACE = "erp_user_preferences"
POLICY_NAMESPACE = "erp_module_policy"
ADMISSION_NAMESPACE = "erp_module_admission"


def field(label, description, column_type, **kwargs):
    return mapped_column(column_type, info={"label": label, "description": description}, **kwargs)


class Base(DeclarativeBase):
    metadata = MetaData()


class Owned:
    __metatable_namespace__ = OWNER_NAMESPACE
    __metatable_labels__ = ["erp", "user-preferences"]


class ScopeFields:
    environment_uid: Mapped[UUID] = field(
        "Environment", "Verified Organization Environment UID that owns this ERP data.", Uuid()
    )


class UpdatedFields:
    updated_at: Mapped[datetime] = field(
        "Updated at", "UTC time of the most recent committed update.", DateTime(timezone=True)
    )
    version: Mapped[int] = field(
        "Version", "Positive edit version used to reject concurrent changes.", BigInteger()
    )


class UserPreference(Owned, ScopeFields, UpdatedFields, PlatformManagedMetaTable, Base):
    __tablename__ = "user_preference"
    __metatable_namespace__ = OWNER_NAMESPACE
    __metatable_identifier__ = "erp_user_preferences.userpreference"
    __metatable_description__ = "One row per person's saved navigation choices in an ERP environment. The application uses these private choices to display the sidebar."
    __metatable_concept_name__ = "ERP Navigation Preference"
    __metatable_labels__ = ["navigation", "settings"]
    __table_args__ = (
        UniqueConstraint("environment_uid", "person_uid", name="uq_erp_preferences_scope_person"),
        CheckConstraint("version > 0", name="ck_erp_preferences_version"),
    )
    uid: Mapped[UUID] = field(
        "UID", "Stable identifier for the personal preference.", Uuid(), primary_key=True
    )
    person_uid: Mapped[UUID] = field(
        "Person", "Verified platform person who may view and change this preference.", Uuid()
    )
    hidden_module_keys: Mapped[list[str]] = field(
        "Hidden modules", "Optional ERP module keys this person hides from navigation.", JSON()
    )


class EnvironmentModuleActivation(Owned, UpdatedFields, PlatformManagedMetaTable, Base):
    __tablename__ = "environment_module_activation"
    __metatable_namespace__ = POLICY_NAMESPACE
    __metatable_identifier__ = "erp_user_preferences.environmentmoduleactivation"
    __metatable_description__ = "One row per environment's selection of optional ERP modules. Administrators control which modules are available."
    __metatable_concept_name__ = "ERP Module Selection"
    __metatable_labels__ = ["modules", "settings"]
    __table_args__ = (CheckConstraint("version > 0", name="ck_erp_activation_version"),)
    environment_uid: Mapped[UUID] = field(
        "Environment",
        "Verified Organization Environment UID governed by this policy.",
        Uuid(),
        primary_key=True,
    )
    active_module_keys: Mapped[list[str]] = field(
        "Active modules", "Optional modules selected by an authorized administrator.", JSON()
    )
    active_integration_keys: Mapped[list[str]] = field(
        "Active integrations",
        "Optional provider integrations enabled for this Environment.",
        JSON(),
        server_default=text("'[]'"),
    )
    connector_registry_revision: Mapped[int] = field(
        "Connector registry revision",
        "Active registry revision for this Environment, zero before publication.",
        BigInteger(),
        server_default=text("0"),
    )
    actor_uid: Mapped[UUID] = field(
        "Updated by", "Verified platform person responsible for the latest policy update.", Uuid()
    )


class ModuleActivationChange(Owned, ScopeFields, PlatformManagedMetaTable, Base):
    __tablename__ = "module_activation_change"
    __metatable_namespace__ = OWNER_NAMESPACE
    __metatable_identifier__ = "erp_user_preferences.moduleactivationchange"
    __metatable_description__ = "One row per change to the optional modules available in an environment. The administration history records both the previous and new selection."
    __metatable_concept_name__ = "ERP Module Selection Change"
    __metatable_labels__ = ["modules", "audit"]
    __table_args__ = (
        UniqueConstraint("environment_uid", "request_uid", name="uq_erp_activation_scope_request"),
        CheckConstraint("version > 0", name="ck_erp_activation_change_version"),
    )
    uid: Mapped[UUID] = field(
        "UID", "Identifier of a committed activation change.", Uuid(), primary_key=True
    )
    request_uid: Mapped[UUID] = field(
        "Request UID", "Request identifier used to reconcile a repeated activation save.", Uuid()
    )
    actor_uid: Mapped[UUID] = field(
        "Actor", "Verified platform person who made the policy change.", Uuid()
    )
    occurred_at: Mapped[datetime] = field(
        "Occurred at", "UTC time the activation change was recorded.", DateTime(timezone=True)
    )
    version: Mapped[int] = field(
        "Version", "Policy version committed by this audit entry.", BigInteger()
    )
    previous_module_keys: Mapped[list[str]] = field(
        "Previous modules", "Optional module keys active before this change.", JSON()
    )
    active_module_keys: Mapped[list[str]] = field(
        "Active modules", "Optional module keys active after this change.", JSON()
    )


class IntegrationActivationChange(Owned, ScopeFields, PlatformManagedMetaTable, Base):
    __tablename__ = "integration_activation_change"
    __metatable_namespace__ = OWNER_NAMESPACE
    __metatable_identifier__ = "erp_user_preferences.integrationactivationchange"
    __metatable_description__ = "One row per change to an optional integration made by an administrator. The history identifies the affected ERP environment and integration."
    __metatable_concept_name__ = "ERP Integration Change"
    __metatable_labels__ = ["integrations", "audit"]
    __table_args__ = (
        UniqueConstraint(
            "environment_uid", "request_uid", name="uq_erp_integration_activation_scope_request"
        ),
        CheckConstraint("version > 0", name="ck_erp_integration_activation_change_version"),
    )
    uid: Mapped[UUID] = field(
        "UID", "Stable identifier for this activation change.", Uuid(), primary_key=True
    )
    request_uid: Mapped[UUID] = field(
        "Request UID", "Request identity used to reconcile a repeated activation save.", Uuid()
    )
    actor_uid: Mapped[UUID] = field(
        "Actor", "Verified platform person who made the integration change.", Uuid()
    )
    occurred_at: Mapped[datetime] = field(
        "Occurred at", "UTC time of the committed activation change.", DateTime(timezone=True)
    )
    version: Mapped[int] = field(
        "Version", "Shared ERP policy version committed by this change.", BigInteger()
    )
    integration_key: Mapped[str] = field(
        "Integration key", "Stable key of the optional ERP workflow.", String(128)
    )
    previous_active: Mapped[bool] = field(
        "Previously active", "Whether the integration was selected before the change.", Boolean()
    )
    active: Mapped[bool] = field(
        "Active", "Whether the integration is selected after the change.", Boolean()
    )


class ModuleAdmissionLock(Owned, PlatformManagedMetaTable, Base):
    __tablename__ = "module_admission_lock"
    __metatable_namespace__ = ADMISSION_NAMESPACE
    __metatable_identifier__ = "erp_user_preferences.moduleadmissionlock"
    __metatable_description__ = "One row per environment controlling changes to available modules. ERP coordinates activation changes with work already in progress."
    __metatable_concept_name__ = "ERP Module Admission Lock"
    __metatable_labels__ = ["modules", "processing"]
    environment_uid: Mapped[UUID] = field(
        "Environment",
        "Organization Environment that shares this transaction lock.",
        Uuid(),
        primary_key=True,
    )
    lock_marker: Mapped[int] = field(
        "Lock marker", "Value retained by the guarded update that locks this row.", BigInteger()
    )


class ConnectorRegistryRevision(Owned, PlatformManagedMetaTable, Base):
    __tablename__ = "connector_registry_revision"
    __metatable_namespace__ = POLICY_NAMESPACE
    __metatable_identifier__ = "erp_user_preferences.connectorregistryrevision"
    __metatable_description__ = "One row per published version of the connector registry. ERP preserves the approved service locations for that release."
    __metatable_concept_name__ = "ERP Connector Registry Publication"
    __metatable_labels__ = ["integrations", "history"]
    __table_args__ = (CheckConstraint("revision > 0", name="ck_erp_registry_revision"),)
    environment_uid: Mapped[UUID] = field(
        "Environment", "Verified Environment that owns this publication.", Uuid(), primary_key=True
    )
    revision: Mapped[int] = field(
        "Revision", "Monotonically increasing Environment publication number.",
        BigInteger(), primary_key=True,
    )
    published_by_uid: Mapped[UUID] = field(
        "Publisher", "Verified ERP administrator who approved the registry.", Uuid()
    )
    published_at: Mapped[datetime] = field(
        "Published at", "UTC time the revision became active.", DateTime(timezone=True)
    )
    document_yaml: Mapped[str] = field(
        "YAML document", "Validated connector release and workflow configuration.", Text()
    )
    bindings: Mapped[list[dict]] = field(
        "Runtime bindings", "Resolved installation, workflow, release and workload identities.", JSON()
    )


class IntakeReceipt(Owned, ScopeFields, PlatformManagedMetaTable, Base):
    __tablename__ = "intake_receipt"
    __metatable_namespace__ = OWNER_NAMESPACE
    __metatable_identifier__ = "erp_user_preferences.intakereceipt"
    __metatable_description__ = "One row per item of source evidence accepted for an ERP workflow. The receipt is valid for a limited time for one person and installation."
    __metatable_concept_name__ = "Workflow Intake Receipt"
    __metatable_labels__ = ["imports", "access"]
    uid: Mapped[str] = field("Receipt", "Scoped content reference.", String(64), primary_key=True)
    installation_uid: Mapped[UUID] = field("Installation", "Approved connector installation.", Uuid())
    binding_key: Mapped[str] = field("Binding", "Authorized ERP workflow binding.", String(128))
    generation: Mapped[int] = field("Generation", "Binding generation at acceptance.", BigInteger())
    actor_uid: Mapped[UUID] = field("Person", "Person who selected this evidence.", Uuid())
    reference: Mapped[UUID] = field("Reference", "Source or selected review reference.", Uuid())
    kind: Mapped[str] = field("Purpose", "Purpose of this receipt.", String(16))
    evidence: Mapped[dict] = field("Evidence", "Accepted snapshot for ERP review.", JSON())
    expires_at: Mapped[datetime] = field("Expires at", "End of the review window.", DateTime(timezone=True))


class ConnectorInstallation(Owned, ScopeFields, UpdatedFields, PlatformManagedMetaTable, Base):
    __tablename__ = "connector_installation"
    __metatable_namespace__ = OWNER_NAMESPACE
    __metatable_identifier__ = "erp_user_preferences.connectorinstallation"
    __metatable_description__ = "One row per connector installed in ERP. Administrators control whether staff can configure it and use its business functions."
    __metatable_concept_name__ = "ERP Connector Installation"
    __metatable_labels__ = ["integrations", "settings"]
    __table_args__ = (
        UniqueConstraint("environment_uid", "connector_key", name="uq_erp_connector_installation"),
        CheckConstraint("version > 0", name="ck_erp_connector_installation_version"),
    )
    uid: Mapped[UUID] = field("Installation", "Stable ERP connector installation UID.", Uuid(), primary_key=True)
    connector_key: Mapped[str] = field("Connector key", "Connector slug in the Environment.", String(48))
    enabled: Mapped[bool] = field(
        "Enabled", "Whether the Environment has switched this connector on.", Boolean(),
        server_default=text("false"),
    )
    repository_branch_uid: Mapped[UUID | None] = field(
        "Repository branch", "Platform branch authorized to publish this installation.", Uuid()
    )
    publisher_workload_uids: Mapped[list[str]] = field(
        "Publishers", "Enrolled deployment job workload UIDs.", JSON()
    )
    site_resource_name: Mapped[str | None] = field(
        "Site resource name", "Name identifying the configuration Static Site on the enrolled branch.", String(160)
    )
    approved_site_release_uid: Mapped[UUID | None] = field(
        "Approved site release", "Static Site release approved for embedding by ERP.", Uuid()
    )
    approved_mcp_resource_release_uid: Mapped[UUID | None] = field(
        "Approved MCP release", "Release approved for discovery as an MCP server by ERP.", Uuid()
    )
    approved_agent_uid: Mapped[UUID | None] = field(
        "Approved Agent", "Main Sequence Agent approved for discovery by ERP.", Uuid()
    )


class ConnectorDeployment(Owned, ScopeFields, PlatformManagedMetaTable, Base):
    __tablename__ = "connector_deployment"
    __metatable_namespace__ = OWNER_NAMESPACE
    __metatable_identifier__ = "erp_user_preferences.connectordeployment"
    __metatable_description__ = "One row per registered connector installation with verified deployment details. ERP records the configuration site, required modules and available services."
    __metatable_concept_name__ = "ERP Connector Deployment"
    __metatable_labels__ = ["integrations", "deployment"]
    __table_args__ = (CheckConstraint("version > 0", name="ck_erp_connector_deployment_version"),)
    installation_uid: Mapped[UUID] = mapped_column(
        Uuid(), ForeignKey("erp_user_preferences.connector_installation.uid"),
        primary_key=True,
        info={"label": "Installation", "description": "ERP installation this deployment updates."},
    )
    site_release_uid: Mapped[UUID] = field(
        "Site release", "Stable platform release UID of the verified configuration Static Site.", Uuid()
    )
    site_revision_uid: Mapped[UUID] = field(
        "Site revision", "Active site revision UID verified at registration.", Uuid()
    )
    site_origin: Mapped[str] = field(
        "Site origin", "Verified platform origin for the registered configuration site.", String(2048)
    )
    api_release_uid: Mapped[UUID | None] = field(
        "API release", "Verified FastAPI release used by this connector for ERP operations.", Uuid()
    )
    api_workload_uid: Mapped[UUID | None] = field(
        "API workload", "Verified workload identity of the connector API release.", Uuid()
    )
    api_revision_uid: Mapped[UUID | None] = field(
        "API revision", "Active revision verified when the connector API was registered.", Uuid()
    )
    api_generation: Mapped[int | None] = field(
        "API generation", "Authority generation of the registered connector API.", BigInteger()
    )
    required_module_keys: Mapped[list[str] | None] = field(
        "Required ERP modules",
        "ERP module keys declared by the connector as prerequisites for enabling the installation.",
        JSON(none_as_null=True),
    )
    mcp_resource_release_uid: Mapped[UUID | None] = field(
        "MCP release", "Release UID exposing the connector's optional MCP server.", Uuid()
    )
    agent_uid: Mapped[UUID | None] = field(
        "Agent", "Main Sequence Agent UID offered by the connector.", Uuid()
    )
    registered_by_workload_uid: Mapped[UUID] = field(
        "Registered by", "Verified connector identity responsible for this registration.", Uuid()
    )
    registered_at: Mapped[datetime] = field(
        "Registered at", "UTC time ERP committed the registration change.", DateTime(timezone=True)
    )
    version: Mapped[int] = field(
        "Registration version", "Installation version at the last deployment change.", BigInteger()
    )


class ConnectorCatalogChange(Owned, ScopeFields, PlatformManagedMetaTable, Base):
    __tablename__ = "connector_catalog_change"
    __metatable_namespace__ = OWNER_NAMESPACE
    __metatable_identifier__ = "erp_user_preferences.connectorcatalogchange"
    __metatable_description__ = "One row per approved change to a connector deployment or its catalog settings. The administration history preserves which catalog state was affected."
    __metatable_concept_name__ = "ERP Connector Catalog Change"
    __metatable_labels__ = ["integrations", "audit"]
    __table_args__ = (
        UniqueConstraint("installation_uid", "version", name="uq_erp_connector_change_version"),
        Index("uq_erp_connector_activation_request", "environment_uid", "request_uid", unique=True),
        CheckConstraint("version > 0", name="ck_erp_connector_change_version"),
    )
    uid: Mapped[UUID] = field("Change", "Unique identity of this catalog audit change.", Uuid(), primary_key=True)
    installation_uid: Mapped[UUID] = mapped_column(
        Uuid(), ForeignKey("erp_user_preferences.connector_installation.uid"),
        info={"label": "Installation", "description": "ERP installation affected by this audit change."},
    )
    actor_uid: Mapped[UUID] = field(
        "Actor", "Verified ERP administrator or connector identity making the change.", Uuid()
    )
    request_uid: Mapped[UUID | None] = field(
        "Request UID", "Client request identifier for replaying an activation change.", Uuid()
    )
    version: Mapped[int] = field("Version", "Installation version committed by this change.", BigInteger())
    kind: Mapped[str] = field(
        "Change kind", "Deployment, activation or legacy catalog operation committed by ERP.", String(24)
    )
    occurred_at: Mapped[datetime] = field(
        "Occurred at", "UTC time ERP committed this audit change.", DateTime(timezone=True)
    )
    details: Mapped[dict] = field(
        "Change details", "Selected previous and new catalog metadata for the committed operation.", JSON()
    )


CATALOG_MODELS = (ConnectorInstallation, ConnectorDeployment, ConnectorCatalogChange)
MODELS = (
    IntakeReceipt,
    UserPreference,
    EnvironmentModuleActivation,
    ModuleActivationChange,
    ModuleAdmissionLock,
    IntegrationActivationChange,
    ConnectorRegistryRevision,
    *CATALOG_MODELS,
)
ADMISSION_MODELS = (EnvironmentModuleActivation, ModuleAdmissionLock)
