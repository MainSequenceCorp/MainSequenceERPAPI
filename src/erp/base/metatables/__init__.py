"""Base-owned storage contracts. No CRM metadata or model imports."""

from datetime import date, datetime
from uuid import UUID

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    MetaData,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from metatables import PlatformManagedMetaTable
from src.erp.display_names import display_label


def field(label, description, type_, *args, **kwargs):
    return mapped_column(type_, *args, info={"label": label, "description": description}, **kwargs)


class Base(DeclarativeBase):
    metadata = MetaData()


class Record:
    uid: Mapped[UUID] = field("UID", "Stable Base record UUID.", Uuid(), primary_key=True)
    name: Mapped[str] = field("Name", "Human-readable business name.", String(200))
    version: Mapped[int] = field("Version", "Positive optimistic edit version.", BigInteger())
    created_at: Mapped[datetime] = field(
        "Created at", "UTC creation instant.", DateTime(timezone=True)
    )
    updated_at: Mapped[datetime] = field(
        "Updated at", "UTC last successful edit instant.", DateTime(timezone=True)
    )
    created_by_uid: Mapped[UUID] = field("Created by", "Verified platform actor UUID.", Uuid())
    updated_by_uid: Mapped[UUID] = field("Updated by", "Verified last editor UUID.", Uuid())
    archived_at: Mapped[datetime | None] = field(
        "Archived at", "UTC archive instant; null for active records.", DateTime(timezone=True)
    )
    __metatable_namespace__ = "erp_base"
    __metatable_labels__ = ["erp", "reference-data"]

    @property
    def display_name(self) -> str:
        """Human-readable label. Models can override it using their own fields."""
        return self.name


class Country(Record, PlatformManagedMetaTable, Base):
    __tablename__ = "country"
    __metatable_namespace__ = "erp_base"
    __metatable_identifier__ = "erp_base.country"
    __metatable_description__ = "One row per country supported by the business directory. Administrators maintain the country name and two-letter code."
    __metatable_concept_name__ = "Country"
    __metatable_labels__ = ["geography", "reference-data"]
    __table_args__ = (
        CheckConstraint("length(code) = 2 AND code = upper(code)", name="ck_base_country_code"),
    )
    code: Mapped[str] = field(
        "Country code", "Uppercase ISO-style two-letter country code.", String(2), unique=True
    )

    @property
    def display_name(self) -> str:
        return display_label(self.name, self.code)


class Subdivision(Record, PlatformManagedMetaTable, Base):
    __tablename__ = "subdivision"
    __metatable_namespace__ = "erp_base"
    __metatable_identifier__ = "erp_base.subdivision"
    __metatable_description__ = "One row per state, province or other region within a country. The business directory maintains the regional name and code."
    __metatable_concept_name__ = "Country Subdivision"
    __metatable_labels__ = ["geography", "reference-data"]
    country_uid: Mapped[UUID] = field(
        "Country",
        "Country containing this subdivision.",
        Uuid(),
        ForeignKey("erp_base.country.uid", ondelete="RESTRICT"),
    )
    code: Mapped[str] = field(
        "Subdivision code",
        "Unique code prefixed with the parent country code and a hyphen.",
        String(12),
        unique=True,
    )

    @property
    def display_name(self) -> str:
        return display_label(self.name, self.code)


class Language(Record, PlatformManagedMetaTable, Base):
    __tablename__ = "language"
    __metatable_namespace__ = "erp_base"
    __metatable_identifier__ = "erp_base.language"
    __metatable_description__ = "One row per language or regional variant available for business communication. The directory defines the supported choices."
    __metatable_concept_name__ = "Language"
    __metatable_labels__ = ["localization", "reference-data"]
    code: Mapped[str] = field(
        "Language code",
        "Language tag such as en or de-AT; UI translation coverage is separate.",
        String(35),
        unique=True,
    )

    @property
    def display_name(self) -> str:
        return display_label(self.name, self.code)


class Currency(Record, PlatformManagedMetaTable, Base):
    __tablename__ = "currency"
    __metatable_namespace__ = "erp_base"
    __metatable_identifier__ = "erp_base.currency"
    __metatable_description__ = "One row per currency supported by the business directory. Administrators specify how to display and round monetary amounts in that currency."
    __metatable_concept_name__ = "Currency"
    __metatable_labels__ = ["currencies", "reference-data"]
    __table_args__ = (
        CheckConstraint("minor_units BETWEEN 0 AND 6", name="ck_base_currency_precision"),
        CheckConstraint("rounding IN ('half_even', 'half_up')", name="ck_base_currency_rounding"),
        CheckConstraint("length(code) = 3 AND code = upper(code)", name="ck_base_currency_code"),
    )
    code: Mapped[str] = field(
        "Currency code", "Uppercase three-letter currency code.", String(3), unique=True
    )
    symbol: Mapped[str] = field(
        "Symbol", "Display symbol; code remains the authoritative identity.", String(12)
    )
    minor_units: Mapped[int] = field(
        "Decimal places",
        "Number of fractional decimal places, from zero through six.",
        BigInteger(),
    )
    rounding: Mapped[str] = field(
        "Rounding", "Tie-breaking convention: half_even or half_up.", String(12)
    )

    @property
    def display_name(self) -> str:
        return display_label(self.name, self.code)


class Party(Record, PlatformManagedMetaTable, Base):
    __tablename__ = "party"
    __metatable_namespace__ = "erp_base"
    __metatable_identifier__ = "erp_base.party"
    __metatable_description__ = "One row per person or organization in the business directory. A single identity can participate in several business relationships."
    __metatable_concept_name__ = "Party"
    __metatable_labels__ = ["contacts", "organizations"]
    __table_args__ = (
        CheckConstraint("kind IN ('person', 'organization')", name="ck_base_party_kind"),
    )
    name: Mapped[str] = field("Name", "Full name of the person or business entity.", String(511))
    identity: Mapped[dict] = field(
        "Identity details", "Structured identity and contact details for a person or business entity.", JSON(), default=dict, server_default="{}"
    )
    consumers: Mapped[dict] = field(
        "Consumers", "Registered module profiles and their active usage claims; managed by adoption commands.", JSON(), default=dict, server_default="{}"
    )
    provenance: Mapped[dict] = field(
        "Provenance", "Original source timestamps and nullable actor identifiers preserved by controlled extraction.", JSON(), default=dict, server_default="{}"
    )
    kind: Mapped[str] = field(
        "Kind", "Person or business entity. The kind stays fixed after creation.", String(20)
    )
    emails: Mapped[list] = field(
        "Emails", "Validated email contact addresses; an empty list means none recorded.", JSON()
    )
    phones: Mapped[list] = field(
        "Phones", "Contact phone strings; an empty list means none recorded.", JSON()
    )
    language_uid: Mapped[UUID | None] = field(
        "Language",
        "Preferred communication language; null means unspecified.",
        Uuid(),
        ForeignKey("erp_base.language.uid", ondelete="RESTRICT"),
    )

    @property
    def display_name(self) -> str:
        city = (self.identity or {}).get("city") if self.kind == "organization" else None
        return display_label(self.name, city)


class PersonEmail(PlatformManagedMetaTable, Base):
    __tablename__ = "person_email"
    __metatable_namespace__ = "erp_base"
    __metatable_identifier__ = "erp_base.person_email"
    __metatable_description__ = "One row per normalized email address assigned to a person in the business directory. Addresses remain assigned when a person is archived."
    __metatable_concept_name__ = "Directory Email Address"
    __metatable_labels__ = ["contacts", "identity-resolution"]
    __table_args__ = (Index("ix_base_person_email_party", "party_uid"),)

    email_key: Mapped[str] = field(
        "Normalized email address",
        "Complete email address after trimming surrounding whitespace and case folding.",
        String(1024),
        primary_key=True,
    )
    party_uid: Mapped[UUID] = field(
        "Person",
        "Directory record that owns this address, whether active or archived.",
        Uuid(),
        ForeignKey("erp_base.party.uid", ondelete="CASCADE"),
    )


class PartyMerge(PlatformManagedMetaTable, Base):
    __tablename__ = "party_merge"
    __metatable_namespace__ = "erp_base"
    __metatable_identifier__ = "erp_base.party_merge"
    __metatable_description__ = "One row per organization retired through a directory merge. The directory preserves the former name and the surviving identity for later searches."
    __metatable_concept_name__ = "Party Merge"
    __metatable_labels__ = ["organizations", "identity-resolution"]
    __table_args__ = (
        CheckConstraint(
            "source_uid != target_uid AND source_uid != canonical_uid",
            name="ck_base_party_merge_distinct",
        ),
        Index("ix_base_party_merge_canonical", "canonical_uid"),
    )
    source_uid: Mapped[UUID] = field(
        "Merged business entity",
        "Retired Directory identity referenced by older records.",
        Uuid(),
        ForeignKey("erp_base.party.uid", ondelete="RESTRICT"),
        primary_key=True,
    )
    target_uid: Mapped[UUID] = field(
        "Selected business entity",
        "Survivor selected when the merge was confirmed.",
        Uuid(),
        ForeignKey("erp_base.party.uid", ondelete="RESTRICT"),
    )
    canonical_uid: Mapped[UUID] = field(
        "Canonical business entity",
        "Current survivor, including after any subsequent merge.",
        Uuid(),
        ForeignKey("erp_base.party.uid", ondelete="RESTRICT"),
    )
    previous_name: Mapped[str] = field(
        "Previous name",
        "Business name captured at the time of the merge.",
        String(511),
    )


class Affiliation(Record, PlatformManagedMetaTable, Base):
    __tablename__ = "affiliation"
    __metatable_namespace__ = "erp_base"
    __metatable_identifier__ = "erp_base.affiliation"
    __metatable_description__ = "One row per period in which a person holds a role at an organization. The business directory records when the relationship begins and ends."
    __metatable_concept_name__ = "Party Affiliation"
    __metatable_labels__ = ["contacts", "organizations", "roles"]
    __table_args__ = (
        CheckConstraint(
            "ends_on IS NULL OR starts_on IS NULL OR ends_on >= starts_on",
            name="ck_base_affiliation_dates",
        ),
        CheckConstraint("person_uid != organization_uid", name="ck_base_affiliation_distinct"),
    )
    status: Mapped[str] = field("Status", "Current, former or unknown relationship status.", String(10), default="unknown", server_default="unknown")
    started_period: Mapped[str | None] = field("Start period", "Original start date precision: year, month or day.", String(10))
    ended_period: Mapped[str | None] = field("End period", "Original end date precision: year, month or day.", String(10))
    job_title: Mapped[str | None] = field("Job title", "Recorded job title; null means not supplied.", String(255))
    consumers: Mapped[dict] = field("Consumers", "Registered module relationship projections.", JSON(), default=dict, server_default="{}")
    provenance: Mapped[dict] = field("Provenance", "Source timestamps and nullable actor identifiers.", JSON(), default=dict, server_default="{}")
    person_uid: Mapped[UUID] = field(
        "Person",
        "Person participating in the affiliation.",
        Uuid(),
        ForeignKey("erp_base.party.uid", ondelete="RESTRICT"),
    )
    organization_uid: Mapped[UUID] = field(
        "Business entity",
        "Business entity participating in the affiliation.",
        Uuid(),
        ForeignKey("erp_base.party.uid", ondelete="RESTRICT"),
    )
    role: Mapped[str] = field("Role", "Business relationship role or job title.", String(150))
    starts_on: Mapped[date | None] = field(
        "Starts on", "Inclusive start date; null means unknown.", Date()
    )
    ends_on: Mapped[date | None] = field(
        "Ends on", "Inclusive end date; null means open-ended.", Date()
    )

    @property
    def display_name(self) -> str:
        return display_label(self.name, self.role)


class Address(Record, PlatformManagedMetaTable, Base):
    __tablename__ = "address"
    __metatable_namespace__ = "erp_base"
    __metatable_identifier__ = "erp_base.address"
    __metatable_description__ = "One row per mailing address recorded for a person or organization. The business directory associates it with a country and, when available, a region."
    __metatable_concept_name__ = "Postal Address"
    __metatable_labels__ = ["contacts", "geography"]
    party_uid: Mapped[UUID] = field(
        "Party",
        "Person or business entity using this address.",
        Uuid(),
        ForeignKey("erp_base.party.uid", ondelete="RESTRICT"),
    )
    country_uid: Mapped[UUID] = field(
        "Country",
        "Country of the postal address.",
        Uuid(),
        ForeignKey("erp_base.country.uid", ondelete="RESTRICT"),
    )
    subdivision_uid: Mapped[UUID | None] = field(
        "Subdivision",
        "Subdivision within the address country; null when unspecified.",
        Uuid(),
        ForeignKey("erp_base.subdivision.uid", ondelete="RESTRICT"),
    )
    street: Mapped[str] = field("Street", "Postal street and building lines.", String(500))
    city: Mapped[str] = field("City", "Postal city or locality.", String(150))
    postal_code: Mapped[str] = field(
        "Postal code",
        "Postal code as text, including leading zeroes; empty where not used.",
        String(30),
    )

    @property
    def display_name(self) -> str:
        return display_label(self.name, self.city, self.postal_code)


class OperatingCompany(Record, PlatformManagedMetaTable, Base):
    __tablename__ = "operating_company"
    __metatable_namespace__ = "erp_base"
    __metatable_identifier__ = "erp_base.operatingcompany"
    __metatable_description__ = "One row per company that conducts business in ERP. The business directory identifies its legal entity, default currency and any parent company."
    __metatable_concept_name__ = "Operating Company"
    __metatable_labels__ = ["organizations", "reference-data"]
    party_uid: Mapped[UUID] = field(
        "Business entity",
        "Directory business entity representing this operating company.",
        Uuid(),
        ForeignKey("erp_base.party.uid", ondelete="RESTRICT"),
        unique=True,
    )
    currency_uid: Mapped[UUID] = field(
        "Currency",
        "Default transaction currency; accounting policies belong to Finance.",
        Uuid(),
        ForeignKey("erp_base.currency.uid", ondelete="RESTRICT"),
    )
    parent_uid: Mapped[UUID | None] = field(
        "Parent company",
        "Parent operating entity; null for a root entity.",
        Uuid(),
        ForeignKey("erp_base.operating_company.uid", ondelete="RESTRICT"),
    )


class Settings(Record, PlatformManagedMetaTable, Base):
    __tablename__ = "settings"
    __metatable_namespace__ = "erp_base"
    __metatable_identifier__ = "erp_base.settings"
    __metatable_description__ = "One row per set of shared defaults maintained in the business directory. These choices supply the fallback language, currency, company and time zone."
    __metatable_concept_name__ = "Directory Defaults"
    __metatable_labels__ = ["localization", "settings"]
    __table_args__ = (CheckConstraint("key = 'default'", name="ck_base_settings_singleton"),)
    key: Mapped[str] = field("Key", "Singleton key, always default.", String(12), unique=True)
    language_uid: Mapped[UUID | None] = field(
        "Language",
        "Fallback language; null when not configured.",
        Uuid(),
        ForeignKey("erp_base.language.uid", ondelete="RESTRICT"),
    )
    currency_uid: Mapped[UUID | None] = field(
        "Currency",
        "Fallback currency; null when not configured.",
        Uuid(),
        ForeignKey("erp_base.currency.uid", ondelete="RESTRICT"),
    )
    operating_company_uid: Mapped[UUID | None] = field(
        "Operating company",
        "Default operating entity; null when not configured.",
        Uuid(),
        ForeignKey("erp_base.operating_company.uid", ondelete="RESTRICT"),
    )
    timezone: Mapped[str] = field(
        "Timezone", "IANA timezone name used as a shared display default.", String(100)
    )


class Preference(Record, PlatformManagedMetaTable, Base):
    __tablename__ = "preference"
    __metatable_namespace__ = "erp_base"
    __metatable_identifier__ = "erp_base.preference"
    __metatable_description__ = "One row per person with saved language and time zone choices. ERP uses these private choices for localization."
    __metatable_concept_name__ = "Personal Language and Time Zone Preference"
    __metatable_labels__ = ["localization", "settings"]
    actor_uid: Mapped[UUID] = field(
        "Actor", "Verified platform person UUID owning these preferences.", Uuid(), unique=True
    )
    language_uid: Mapped[UUID | None] = field(
        "Language",
        "Preferred language; null uses shared defaults.",
        Uuid(),
        ForeignKey("erp_base.language.uid", ondelete="RESTRICT"),
    )
    timezone: Mapped[str] = field(
        "Timezone", "IANA timezone used for this person's display preferences.", String(100)
    )


class NumberSequence(Record, PlatformManagedMetaTable, Base):
    __tablename__ = "number_sequence"
    __metatable_namespace__ = "erp_base"
    __metatable_identifier__ = "erp_base.numbersequence"
    __metatable_description__ = "One row per numbering rule for business documents. The directory can apply a rule to a single operating company or share it across companies."
    __metatable_concept_name__ = "Document Number Sequence"
    __metatable_labels__ = ["documents", "numbering"]
    __table_args__ = (
        CheckConstraint(
            "next_number > 0 AND next_number <= 999999999999999", name="ck_base_sequence_counter"
        ),
        CheckConstraint("padding BETWEEN 1 AND 12", name="ck_base_sequence_padding"),
    )
    code: Mapped[str] = field(
        "Code", "Globally unique stable sequence code.", String(60), unique=True
    )
    operating_company_uid: Mapped[UUID | None] = field(
        "Operating company",
        "Owning operating entity; null for a shared sequence.",
        Uuid(),
        ForeignKey("erp_base.operating_company.uid", ondelete="RESTRICT"),
    )
    prefix: Mapped[str] = field(
        "Prefix", "Literal prefix captured in every issued allocation.", String(30)
    )
    padding: Mapped[int] = field(
        "Padding", "Minimum number of digits, from one through twelve.", BigInteger()
    )
    next_number: Mapped[int] = field(
        "Next number",
        "Next allocatable positive integer, changed only by allocation.",
        BigInteger(),
    )

    @property
    def display_name(self) -> str:
        return display_label(self.name, self.code)


class Allocation(PlatformManagedMetaTable, Base):
    __tablename__ = "allocation"
    __metatable_namespace__ = "erp_base"
    __metatable_identifier__ = "erp_base.allocation"
    __metatable_description__ = "One row per document number issued by the business directory. A repeated request returns the original number."
    __metatable_concept_name__ = "Document Number Assignment"
    __metatable_labels__ = ["documents", "numbering"]
    __table_args__ = (UniqueConstraint("sequence_uid", "number", name="uq_base_allocation_number"),)
    uid: Mapped[UUID] = field(
        "Request UID",
        "Caller-supplied UUID identifying this retryable allocation request.",
        Uuid(),
        primary_key=True,
    )
    sequence_uid: Mapped[UUID] = field(
        "Sequence",
        "Sequence that issued this number.",
        Uuid(),
        ForeignKey("erp_base.number_sequence.uid", ondelete="RESTRICT"),
    )
    number: Mapped[int] = field("Number", "Allocated positive integer.", BigInteger())
    value: Mapped[str] = field(
        "Value", "Immutable rendered prefix and padded number at allocation.", String(60)
    )
    actor_uid: Mapped[UUID] = field(
        "Actor", "Verified platform actor who allocated the number.", Uuid()
    )
    created_at: Mapped[datetime] = field(
        "Created at", "UTC allocation instant.", DateTime(timezone=True)
    )


class AuditEvent(PlatformManagedMetaTable, Base):
    __tablename__ = "audit_event"
    __metatable_namespace__ = "erp_base"
    __metatable_identifier__ = "erp_base.audit_event"
    __metatable_description__ = "One row per recorded change to a business directory record. The history identifies the action and the affected fields."
    __metatable_concept_name__ = "Directory Record Change"
    __metatable_labels__ = ["audit", "organizations"]
    uid: Mapped[UUID] = field("UID", "Stable audit event UUID.", Uuid(), primary_key=True)
    resource: Mapped[str] = field("Resource", "Base resource collection name.", String(40))
    record_uid: Mapped[UUID] = field(
        "Record", "Business record UUID; retained after archival.", Uuid()
    )
    action: Mapped[str] = field(
        "Action", "Create, update, archive, restore, merge or allocate command.", String(16)
    )
    version: Mapped[int] = field("Version", "Resulting record version.", BigInteger())
    actor_uid: Mapped[UUID] = field(
        "Actor", "Verified platform actor who performed the command.", Uuid()
    )
    occurred_at: Mapped[datetime] = field(
        "Occurred at", "UTC mutation instant.", DateTime(timezone=True)
    )
    fields: Mapped[list] = field(
        "Changed fields", "Changed field names; excludes business values and credentials.", JSON()
    )


class WorkspaceDirectoryEnrollment(PlatformManagedMetaTable, Base):
    __tablename__ = "workspace_directory_enrollment"
    __metatable_namespace__ = "erp_base"
    __metatable_identifier__ = "erp_base.workspace_directory_enrollment"
    __metatable_description__ = "One row per approved roster import for a Google Workspace customer and connector installation. The directory records which employees the import may cover."
    __metatable_concept_name__ = "Workspace Roster Enrollment"
    __metatable_labels__ = ["google-workspace", "imports"]
    __table_args__ = (
        UniqueConstraint(
            "environment_uid", "installation_uid", "customer_id", name="uq_base_workspace_enrollment"
        ),
        CheckConstraint("version > 0", name="ck_base_workspace_enrollment_version"),
    )

    uid: Mapped[UUID] = field("Enrollment UID", "Stable Workspace roster enrollment UUID.", Uuid(), primary_key=True)
    environment_uid: Mapped[UUID] = field("Environment", "ERP Environment with authority over this roster import.", Uuid())
    installation_uid: Mapped[UUID] = field("Connector installation", "Registered Google Workspace connector installation UUID.", Uuid())
    customer_id: Mapped[str] = field("Workspace customer", "Google customer ID returned by the managed directory.", String(128))
    actor_uid: Mapped[UUID] = field("Administrator", "Verified ERP administrator who approved the enrollment.", Uuid())
    binding_generation: Mapped[int] = field("Binding generation", "Approved generation of the ERP workflow binding.", BigInteger())
    enrollment_revision: Mapped[UUID] = field("Enrollment revision", "UUID identifying the approved enrollment configuration.", Uuid())
    version: Mapped[int] = field("Version", "Positive enrollment edit version.", BigInteger())
    enabled: Mapped[bool] = field("Enabled", "Whether the enrollment currently admits roster observations.", Boolean())
    operating_company_uid: Mapped[UUID | None] = field(
        "Operating company",
        "Selected ERP operating company, or null when the enrollment has no company context.",
        Uuid(),
        ForeignKey("erp_base.operating_company.uid", ondelete="RESTRICT"),
    )
    org_unit_path: Mapped[str | None] = field(
        "Organizational unit", "Approved Google organizational unit path, or null for the full roster.", String(1024)
    )


class WorkspaceDirectoryUser(PlatformManagedMetaTable, Base):
    __tablename__ = "workspace_directory_user"
    __metatable_namespace__ = "erp_base"
    __metatable_identifier__ = "erp_base.workspace_directory_user"
    __metatable_description__ = "One row per managed Google Workspace account in an ERP environment. The latest roster import links the account to a directory person and records its activity status."
    __metatable_concept_name__ = "Workspace Directory Account"
    __metatable_labels__ = ["google-workspace", "identity-resolution"]
    __table_args__ = (
        UniqueConstraint(
            "environment_uid", "customer_id", "user_id", name="uq_base_workspace_directory_user"
        ),
        CheckConstraint("observation_revision > 0", name="ck_base_workspace_observation_revision"),
        CheckConstraint("source_state IN ('active', 'inactive')", name="ck_base_workspace_user_state"),
        CheckConstraint("source_state <> 'active' OR person_uid IS NOT NULL", name="ck_base_workspace_active_person"),
    )

    uid: Mapped[UUID] = field("Source link UID", "Stable UUID of the Workspace user's Directory source link.", Uuid(), primary_key=True)
    environment_uid: Mapped[UUID] = field("Environment", "ERP Environment that owns the source link.", Uuid())
    customer_id: Mapped[str] = field("Workspace customer", "Google customer ID for the managed directory.", String(128))
    user_id: Mapped[str] = field("Workspace user", "Google user ID within the managed directory customer.", String(128))
    person_uid: Mapped[UUID | None] = field(
        "Person", "Person resolved by work email, or null for an inactive source without a prior match.",
        Uuid(), ForeignKey("erp_base.party.uid", ondelete="RESTRICT"),
    )
    source_state: Mapped[str] = field("Source state", "Current Workspace account state, active or inactive.", String(8))
    org_unit_path: Mapped[str | None] = field(
        "Organizational unit",
        "Workspace unit path when a roster filter requires it, or null without a recorded scoped observation.",
        String(1024),
    )
    observation_revision: Mapped[int] = field(
        "Observation revision", "Monotonic order of the latest accepted Workspace user observation.", BigInteger()
    )


class WorkspaceDirectoryOperation(PlatformManagedMetaTable, Base):
    __tablename__ = "workspace_directory_operation"
    __metatable_namespace__ = "erp_base"
    __metatable_identifier__ = "erp_base.workspace_directory_operation"
    __metatable_description__ = "One row per processed roster import action for a Google Workspace account. The directory retains the original result for repeated requests."
    __metatable_concept_name__ = "Workspace Roster Import Result"
    __metatable_labels__ = ["google-workspace", "imports"]

    uid: Mapped[UUID] = field("Operation UID", "Connector UUID identifying a retryable roster observation.", Uuid(), primary_key=True)
    enrollment_uid: Mapped[UUID] = field(
        "Enrollment", "Roster enrollment authorizing the operation.", Uuid(),
        ForeignKey("erp_base.workspace_directory_enrollment.uid", ondelete="RESTRICT"),
    )
    source_link_uid: Mapped[UUID] = field(
        "Source link", "Workspace user association addressed by the operation.", Uuid(),
        ForeignKey("erp_base.workspace_directory_user.uid", ondelete="RESTRICT"),
    )
    request_digest: Mapped[str] = field("Request digest", "SHA-256 digest binding the receipt to the exact authorized input.", String(64))
    result: Mapped[dict] = field("Result", "Original outcome, Person UUID when present, and source state returned for this operation.", JSON())


class SupplierResolution(PlatformManagedMetaTable, Base):
    __tablename__ = "supplier_resolution"
    __metatable_namespace__ = "erp_base"
    __metatable_identifier__ = "erp_base.supplier_resolution"
    __metatable_description__ = "One row per decision recorded during supplier identification. The directory preserves the evidence and the decision made at that time."
    __metatable_concept_name__ = "Supplier Resolution Decision"
    __metatable_labels__ = ["suppliers", "identity-resolution"]
    __table_args__ = (
        UniqueConstraint("environment_uid", "kind", "subject_uid", "version", name="uq_base_decision_version"),
        CheckConstraint("version > 0", name="ck_base_decision_version"),
    )
    uid: Mapped[UUID] = field("Immutable operation UID", "Immutable operation UID for this decision.", Uuid(), primary_key=True)
    environment_uid: Mapped[UUID] = field("Verified environment", "Verified environment for this decision.", Uuid())
    subject_uid: Mapped[UUID] = field("Identity of the versioned subject", "Identity of the versioned subject for this decision.", Uuid())
    kind: Mapped[str] = field("Kind of event", "Kind of event for this decision.", String(32))
    version: Mapped[int] = field("Monotonic version per subject", "Monotonic version per subject for this decision.", BigInteger())
    actor_uid: Mapped[UUID] = field("Authenticated actor", "Authenticated actor for this decision.", Uuid())
    request_digest: Mapped[str] = field("Digest of the authorized operation", "Digest of the authorized operation for this decision.", String(64))
    decision: Mapped[dict] = field("Decision and evidence references", "Decision and evidence references for this decision.", JSON())
    occurred_at: Mapped[datetime] = field("UTC approval time", "UTC approval time for this decision.", DateTime(timezone=True))


class Document(PlatformManagedMetaTable, Base):
    __tablename__ = "document"
    __metatable_namespace__ = "erp_base"
    __metatable_identifier__ = "erp_base.document"
    __metatable_description__ = "One row per private document registered by an operating company. The document register identifies the current original."
    __metatable_concept_name__ = "Company Document"
    __metatable_labels__ = ["documents", "records"]
    __table_args__ = (
        UniqueConstraint(
            "environment_uid", "operating_company_uid", "number", name="uq_base_document_number"
        ),
        CheckConstraint("number > 0 AND head_revision > 0", name="ck_base_document_head"),
    )
    uid: Mapped[UUID] = field("Document identity", "Document identity.", Uuid(), primary_key=True)
    environment_uid: Mapped[UUID] = field(
        "Verified ERP Environment",
        "Verified ERP Environment.",
        Uuid(),
    )
    operating_company_uid: Mapped[UUID] = field(
        "Owning operating company",
        "Owning operating company.",
        Uuid(),
        ForeignKey("erp_base.operating_company.uid", ondelete="RESTRICT"),
    )
    actor_uid: Mapped[UUID] = field(
        "Verified submitting person",
        "Verified submitting person.",
        Uuid(),
    )
    number: Mapped[int] = field(
        "Company document number",
        "Company document number.",
        BigInteger(),
    )
    head_revision: Mapped[int] = field(
        "Selected source revision",
        "Selected source revision.",
        BigInteger(),
    )


class DocumentRevision(PlatformManagedMetaTable, Base):
    __tablename__ = "document_revision"
    __metatable_namespace__ = "erp_base"
    __metatable_identifier__ = "erp_base.document_revision"
    __metatable_description__ = "One row per original file version accepted for a company document. The document register retains its history and a private reference to the original."
    __metatable_concept_name__ = "Company Document Revision"
    __metatable_labels__ = ["documents", "history"]
    __table_args__ = (
        UniqueConstraint("document_uid", "revision", name="uq_base_document_revision"),
        CheckConstraint(
            "revision > 0 AND byte_length > 0 AND page_count > 0", name="ck_base_document_original"
        ),
        CheckConstraint("source IN ('upload','artifact')", name="ck_base_document_source"),
    )
    uid: Mapped[UUID] = field(
        "Scoped operation identity", "Scoped operation identity.", Uuid(), primary_key=True
    )
    document_uid: Mapped[UUID] = field(
        "Parent document",
        "Parent document.",
        Uuid(),
        ForeignKey("erp_base.document.uid", ondelete="RESTRICT"),
    )
    revision: Mapped[int] = field(
        "Source revision",
        "Source revision.",
        BigInteger(),
    )
    request_uid: Mapped[UUID] = field(
        "Client operation key",
        "Client operation key.",
        Uuid(),
    )
    request_digest: Mapped[str] = field(
        "Canonical operation fingerprint",
        "Canonical operation fingerprint.",
        String(64),
    )
    source: Mapped[str] = field(
        "Original input kind",
        "Original input kind.",
        String(16),
    )
    original_uid: Mapped[UUID] = field(
        "Opaque private original identity",
        "Opaque private original identity.",
        Uuid(),
    )
    content_sha256: Mapped[str] = field(
        "Original digest",
        "Original digest.",
        String(64),
    )
    media_type: Mapped[str] = field(
        "Validated original media",
        "Validated original media.",
        String(32),
    )
    byte_length: Mapped[int] = field(
        "Verified byte length",
        "Verified byte length.",
        BigInteger(),
    )
    page_count: Mapped[int] = field(
        "Verified number of pages",
        "Verified number of pages.",
        BigInteger(),
    )
    created_at: Mapped[datetime] = field(
        "UTC admission time",
        "UTC admission time.",
        DateTime(timezone=True),
    )


class DocumentOutbox(PlatformManagedMetaTable, Base):
    __tablename__ = "document_outbox"
    __metatable_namespace__ = "erp_base"
    __metatable_identifier__ = "erp_base.document_outbox"
    __metatable_description__ = "One row per extraction request for an original document version. The document service tracks attempts and the outcome of processing."
    __metatable_concept_name__ = "Document Extraction Request"
    __metatable_labels__ = ["documents", "processing"]
    __table_args__ = (
        CheckConstraint("version > 0", name="ck_base_document_fence"),
        CheckConstraint(
            "status IN ('queued','processing','retry','succeeded','review','duplicate','failed')",
            name="ck_base_document_status",
        ),
    )
    revision_uid: Mapped[UUID] = field(
        "Immutable original identity",
        "Immutable original identity.",
        Uuid(),
        ForeignKey("erp_base.document_revision.uid", ondelete="RESTRICT"),
        primary_key=True,
    )
    version: Mapped[int] = field(
        "Execution fence",
        "Execution fence.",
        BigInteger(),
    )
    status: Mapped[str] = field(
        "Bounded processing state",
        "Bounded processing state.",
        String(16),
    )
    installation_uid: Mapped[UUID] = field(
        "Authorized DocumentIntelligence installation",
        "Authorized DocumentIntelligence installation.",
        Uuid(),
    )
    binding_digest: Mapped[str] = field(
        "Pinned extraction configuration digest",
        "Pinned extraction configuration digest.",
        String(64),
    )
    retry_at: Mapped[datetime | None] = field(
        "Earliest next attempt or lease expiry",
        "Earliest next attempt or lease expiry.",
        DateTime(timezone=True),
    )
    remote_document_uid: Mapped[UUID | None] = field(
        "Service document reference",
        "Service document reference.",
        Uuid(),
    )
    remote_version_uid: Mapped[UUID | None] = field(
        "Service version reference",
        "Service version reference.",
        Uuid(),
    )
    batch_uid: Mapped[UUID | None] = field(
        "Implicit batch reference",
        "Implicit batch reference.",
        Uuid(),
    )
    run_uid: Mapped[UUID | None] = field(
        "Selected private extraction reference",
        "Selected private extraction reference.",
        Uuid(),
    )
    result_uid: Mapped[UUID | None] = field(
        "Validated private result addressed by run",
        "Validated private result addressed by run.",
        Uuid(),
    )


RESOURCES = {
    "countries": Country,
    "subdivisions": Subdivision,
    "languages": Language,
    "currencies": Currency,
    "parties": Party,
    "affiliations": Affiliation,
    "addresses": Address,
    "operating-companies": OperatingCompany,
    "number-sequences": NumberSequence,
    "settings": Settings,
    "preferences": Preference,
}
MODELS = [
    Document, DocumentRevision, DocumentOutbox,
    SupplierResolution,
    *RESOURCES.values(), Allocation, AuditEvent, PartyMerge, PersonEmail,
    WorkspaceDirectoryEnrollment, WorkspaceDirectoryUser, WorkspaceDirectoryOperation,
]
for _model in RESOURCES.values():
    _model.__table__.append_constraint(
        CheckConstraint("version > 0", name=f"ck_{_model.__tablename__}_version")
    )
    _model.__table__.append_constraint(
        CheckConstraint("length(trim(name)) > 0", name=f"ck_{_model.__tablename__}_name")
    )
