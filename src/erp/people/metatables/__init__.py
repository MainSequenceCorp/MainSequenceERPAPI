"""People owns workforce records; Base retains shared person/company identity."""

from datetime import date, datetime
from uuid import UUID

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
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


class Owned:
    __metatable_namespace__ = "erp_people"
    __metatable_labels__ = ["erp", "workforce", "work-records"]
    uid: Mapped[UUID] = field(
        "UID", "Permanent workforce record identifier.", Uuid(), primary_key=True
    )


class Tracked:
    version: Mapped[int] = field("Version", "Positive concurrency version.", BigInteger())
    created_at: Mapped[datetime] = field(
        "Created at", "UTC creation time.", DateTime(timezone=True)
    )
    updated_at: Mapped[datetime] = field(
        "Updated at", "UTC last change time.", DateTime(timezone=True)
    )
    created_by_uid: Mapped[UUID] = field("Created by", "Verified creator identity.", Uuid())
    updated_by_uid: Mapped[UUID] = field("Updated by", "Verified last actor identity.", Uuid())


class Department(Owned, Tracked, PlatformManagedMetaTable, Base):
    __tablename__ = "department"
    __metatable_namespace__ = "erp_people"
    __metatable_identifier__ = "erp_people.department"
    __metatable_description__ = "One row per workforce department in an operating company. The people team maintains the department name and whether it is active."
    __metatable_concept_name__ = "Department"
    __metatable_labels__ = ["workforce", "organizations"]
    __table_args__ = (
        UniqueConstraint("operating_company_uid", "name", name="uq_people_department_name"),
        CheckConstraint("state IN ('active','archived')", name="ck_people_department_state"),
        CheckConstraint("version >= 1", name="ck_people_department_version"),
    )
    name: Mapped[str] = field("Name", "Department name unique within its company.", String(200))
    description: Mapped[str] = field(
        "Description", "Department purpose; no private employee information.", String(2000)
    )
    operating_company_uid: Mapped[UUID] = field(
        "Company", "Base operating company identifier.", Uuid(), index=True
    )
    company_name: Mapped[str] = field(
        "Company name", "Operating company name captured at save.", String(200)
    )
    state: Mapped[str] = field("Status", "Active or archived department.", String(16))

    @property
    def display_name(self) -> str:
        return display_label(self.name, self.company_name)


class Employee(Owned, Tracked, PlatformManagedMetaTable, Base):
    __tablename__ = "employee"
    __metatable_namespace__ = "erp_people"
    __metatable_identifier__ = "erp_people.employee"
    __metatable_description__ = "One row per employment relationship between a person and an operating company. The people team maintains job details, department and dates of employment."
    __metatable_concept_name__ = "Employment"
    __metatable_labels__ = ["workforce", "employment"]
    __table_args__ = (
        UniqueConstraint(
            "person_uid", "operating_company_uid", name="uq_people_employee_person_company"
        ),
        CheckConstraint("state IN ('active','archived')", name="ck_people_employee_state"),
        CheckConstraint(
            "end_date IS NULL OR (start_date IS NOT NULL AND end_date >= start_date)",
            name="ck_people_employee_dates",
        ),
        CheckConstraint("version >= 1", name="ck_people_employee_version"),
    )
    name: Mapped[str] = field("Name", "Shared person's name captured at save.", String(511))
    person_uid: Mapped[UUID] = field(
        "Person",
        "Permanent Base person identifier, separate from login identity.",
        Uuid(),
        index=True,
    )
    operating_company_uid: Mapped[UUID] = field(
        "Company", "Employing Base company identifier.", Uuid(), index=True
    )
    company_name: Mapped[str] = field(
        "Company name", "Employing company name captured at save.", String(200)
    )
    department_uid: Mapped[UUID | None] = field(
        "Department",
        "Same-company department identifier; null when unassigned.",
        Uuid(),
        ForeignKey("erp_people.department.uid", ondelete="RESTRICT"),
        index=True,
    )
    department_name: Mapped[str] = field(
        "Department name", "Department name captured at save; empty when unassigned.", String(200)
    )
    job_title: Mapped[str] = field("Job title", "Employee's current work role.", String(200))
    start_date: Mapped[date | None] = field(
        "Start date",
        "First inclusive employment day, null until verified for imported staff.",
        Date(),
    )
    end_date: Mapped[date | None] = field(
        "End date", "Last inclusive employment day; null for an open employment period.", Date()
    )
    state: Mapped[str] = field(
        "Status", "Active or archived employment record.", String(16), index=True
    )

    @property
    def display_name(self) -> str:
        return display_label(self.name, self.department_name or self.job_title, self.company_name)


class AbsenceRequest(Owned, Tracked, PlatformManagedMetaTable, Base):
    __tablename__ = "absence_request"
    __metatable_namespace__ = "erp_people"
    __metatable_identifier__ = "erp_people.absence_request"
    __metatable_description__ = "One row per request for whole days away from work. The people team records the inclusive date range and any approval decision."
    __metatable_concept_name__ = "Absence Request"
    __metatable_labels__ = ["workforce", "absences"]
    __table_args__ = (
        CheckConstraint(
            "state IN ('draft','submitted','approved','rejected','cancelled')",
            name="ck_people_absence_state",
        ),
        CheckConstraint("end_date >= start_date", name="ck_people_absence_dates"),
        CheckConstraint("version >= 1", name="ck_people_absence_version"),
    )
    name: Mapped[str] = field(
        "Description",
        "Short absence request description; avoid medical or private details.",
        String(200),
    )
    employee_uid: Mapped[UUID] = field(
        "Employee",
        "Owning employment record identifier.",
        Uuid(),
        ForeignKey("erp_people.employee.uid", ondelete="RESTRICT"),
        index=True,
    )
    employee_name: Mapped[str] = field(
        "Employee name", "Employee name captured at save.", String(511)
    )
    start_date: Mapped[date] = field("Start date", "First inclusive absence day.", Date())
    end_date: Mapped[date] = field("End date", "Last inclusive absence day.", Date())
    state: Mapped[str] = field(
        "Status", "Draft, submitted, approved, rejected or cancelled.", String(16), index=True
    )
    decision_by_uid: Mapped[UUID | None] = field(
        "Decision by", "Verified approver or rejecting actor; null before a decision.", Uuid()
    )
    decision_at: Mapped[datetime | None] = field(
        "Decision at",
        "UTC approval or rejection time; null before a decision.",
        DateTime(timezone=True),
    )
    cancellation_reason: Mapped[str] = field(
        "Cancellation reason", "Reason recorded on cancellation; empty otherwise.", String(1000)
    )
    decision_note: Mapped[str] = field(
        "Decision note",
        "Approval, rejection or cancellation context; empty before a decision.",
        String(1000),
    )


class AuditEvent(Owned, PlatformManagedMetaTable, Base):
    __tablename__ = "audit_event"
    __metatable_namespace__ = "erp_people"
    __metatable_identifier__ = "erp_people.audit_event"
    __metatable_description__ = "One row per recorded change to workforce records. The history preserves the action, record version and affected fields."
    __metatable_concept_name__ = "Workforce Record Change"
    __metatable_labels__ = ["workforce", "audit"]
    context: Mapped[dict] = field(
        "Context", "Optional public operation lineage identifiers; empty when absent.", JSON()
    )
    resource: Mapped[str] = field("Resource", "Departments, employees or absences.", String(24))
    record_uid: Mapped[UUID] = field(
        "Record", "Affected workforce record identifier.", Uuid(), index=True
    )
    action: Mapped[str] = field("Action", "Business operation recorded.", String(32))
    version: Mapped[int] = field("Version", "Version produced by the operation.", BigInteger())
    actor_uid: Mapped[UUID] = field("Actor", "Verified mutation actor identifier.", Uuid())
    occurred_at: Mapped[datetime] = field(
        "Occurred at", "UTC operation time.", DateTime(timezone=True)
    )
    fields: Mapped[list] = field(
        "Fields", "Names of changed fields without sensitive values.", JSON()
    )


class PrivateRevision(Owned, PlatformManagedMetaTable, Base):
    __tablename__ = "private_revision"
    __metatable_namespace__ = "erp_people"
    __metatable_identifier__ = "erp_people.private_revision"
    __metatable_description__ = "One row per restricted decision about employment terms, compensation or payroll access. The people team retains the decision history for authorized review."
    __metatable_concept_name__ = "Restricted Workforce Decision"
    __metatable_labels__ = ["workforce", "restricted"]
    __table_args__ = (
        UniqueConstraint(
            "environment_uid", "kind", "subject_uid", "version", name="uq_people_private_version"
        ),
        CheckConstraint("version > 0", name="ck_people_private_version"),
    )
    environment_uid: Mapped[UUID] = field("Environment", "Verified ERP scope.", Uuid())
    company_uid: Mapped[UUID] = field("Company", "Immutable employing company.", Uuid())
    employee_uid: Mapped[UUID] = field(
        "Employee",
        "Employment in this company.",
        Uuid(),
        ForeignKey("erp_people.employee.uid"),
        index=True,
    )
    subject_uid: Mapped[UUID] = field(
        "Subject", "Agreement, pay component or grant identity.", Uuid()
    )
    kind: Mapped[str] = field("Kind", "Restricted event type.", String(32))
    version: Mapped[int] = field("Revision", "Sequential revision of this subject.", BigInteger())
    actor_uid: Mapped[UUID] = field("Actor", "Verified author or requester.", Uuid())
    occurred_at: Mapped[datetime] = field(
        "Recorded", "UTC recording time.", DateTime(timezone=True)
    )
    request_digest: Mapped[str] = field(
        "Request digest", "Replay comparison for one command.", String(64)
    )
    decision: Mapped[dict] = field(
        "Terms", "Effective schedule or restricted access decision.", JSON()
    )


RESOURCES = {"departments": Department, "employees": Employee, "absences": AbsenceRequest}
MODELS = (Department, Employee, AbsenceRequest, AuditEvent, PrivateRevision)


def metatable_provider_models():
    return MODELS
