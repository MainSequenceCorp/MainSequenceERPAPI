"""Projects owns delivery projects, tasks and effort; CRM follow-ups stay separate."""

from datetime import date, datetime
from typing import ClassVar
from uuid import UUID

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    MetaData,
    String,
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
    __metatable_namespace__ = "erp_projects"
    __metatable_labels__ = ["erp", "service-delivery", "work-records"]
    uid: Mapped[UUID] = field(
        "UID", "Permanent delivery record identifier.", Uuid(), primary_key=True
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


class Project(Owned, Tracked, PlatformManagedMetaTable, Base):
    __tablename__ = "project"
    __metatable_namespace__ = "erp_projects"
    __metatable_identifier__ = "erp_projects.project"
    __metatable_description__ = "One row per customer project undertaken by an operating company. The delivery team records dates, status and any related order or invoice."
    __metatable_concept_name__ = "Delivery Project"
    __metatable_labels__ = ["service-delivery", "projects"]
    __table_args__ = (
        CheckConstraint(
            "state IN ('planned','active','delivered','closed','cancelled')",
            name="ck_projects_project_state",
        ),
        CheckConstraint("version >= 1", name="ck_projects_project_version"),
    )
    name: Mapped[str] = field("Name", "Unique project reference or name.", String(200), unique=True)
    description: Mapped[str] = field("Description", "Agreed delivery context.", String(4000))
    state: Mapped[str] = field(
        "Status", "Planned, active, delivered, closed or cancelled.", String(16), index=True
    )
    customer_uid: Mapped[UUID] = field(
        "Customer", "Base party receiving this service.", Uuid(), index=True
    )
    customer_name: Mapped[str] = field(
        "Customer name", "Customer name captured at save.", String(511)
    )
    operating_company_uid: Mapped[UUID] = field(
        "Operating company", "Base company responsible for delivery.", Uuid()
    )
    company_name: Mapped[str] = field(
        "Company name", "Operating company name captured at save.", String(200)
    )
    start_date: Mapped[date | None] = field(
        "Start date", "Planned start day; null when unspecified.", Date()
    )
    due_date: Mapped[date | None] = field(
        "Due date", "Planned delivery day; null when unspecified.", Date()
    )
    source_order_uid: Mapped[UUID | None] = field(
        "Source order",
        "Confirmed service-order identifier; null for independent projects.",
        Uuid(),
        unique=True,
    )
    source_order_name: Mapped[str | None] = field(
        "Source order name",
        "Commercial reference captured on creation; null without an order.",
        String(64),
    )
    source_snapshot: Mapped[dict] = field(
        "Source snapshot",
        "Commercial source and stable line identities captured on creation.",
        JSON(),
    )
    invoice_uid: Mapped[UUID | None] = field(
        "Invoice",
        "Finance invoice identifier created by the billing handoff; null before billing.",
        Uuid(),
        unique=True,
    )
    invoice_name: Mapped[str | None] = field(
        "Invoice reference",
        "Financial reference recorded on handoff; null before billing.",
        String(64),
    )

    @property
    def display_name(self) -> str:
        return display_label(self.name, self.customer_name)


class DeliveryTask(Owned, Tracked, PlatformManagedMetaTable, Base):
    __tablename__ = "task"
    __metatable_namespace__ = "erp_projects"
    __metatable_identifier__ = "erp_projects.delivery_task"
    __metatable_description__ = "One row per work item in a customer delivery project. The project team tracks its deadline, planned minutes, status and any assigned person."
    __metatable_concept_name__ = "Project Task"
    __metatable_labels__ = ["service-delivery", "tasks"]
    __table_args__ = (
        CheckConstraint(
            "state IN ('todo','in_progress','blocked','done','cancelled')",
            name="ck_projects_task_state",
        ),
        CheckConstraint(
            "estimate_minutes >= 0 AND estimate_minutes <= 1000000",
            name="ck_projects_task_estimate",
        ),
        CheckConstraint("version >= 1", name="ck_projects_task_version"),
    )
    project_uid: Mapped[UUID] = field(
        "Project",
        "Owning delivery project identifier.",
        Uuid(),
        ForeignKey("erp_projects.project.uid", ondelete="RESTRICT"),
        index=True,
    )
    name: Mapped[str] = field("Title", "Delivery work item title.", String(200))
    description: Mapped[str] = field(
        "Description", "Work and acceptance expectations.", String(4000)
    )
    state: Mapped[str] = field(
        "Status", "Todo, in_progress, blocked, done or cancelled.", String(16), index=True
    )
    assignee_party_uid: Mapped[UUID | None] = field(
        "Assignee", "Base person identifier; null when unassigned.", Uuid()
    )
    assignee_name: Mapped[str] = field(
        "Assignee name",
        "Assigned person's name captured at save; empty when unassigned.",
        String(511),
    )
    due_date: Mapped[date | None] = field(
        "Due date", "Planned task completion day; null when unspecified.", Date()
    )
    estimate_minutes: Mapped[int] = field(
        "Estimate", "Planned whole minutes; zero when no estimate is entered.", Integer()
    )
    source_line_uid: Mapped[UUID | None] = field(
        "Source line",
        "Stable service-order line identifier; null for manually created tasks.",
        Uuid(),
        unique=True,
    )

    __display_context__ = ("project_name",)
    project_name: ClassVar[str | None] = None

    @property
    def display_name(self) -> str:
        return display_label(self.name, self.project_name)


class TimeEntry(Owned, Tracked, PlatformManagedMetaTable, Base):
    __tablename__ = "time_entry"
    __metatable_namespace__ = "erp_projects"
    __metatable_identifier__ = "erp_projects.time_entry"
    __metatable_description__ = "One row per record of time spent on a project task on a given date. The delivery team records whole minutes and retains voided entries."
    __metatable_concept_name__ = "Time Entry"
    __metatable_labels__ = ["service-delivery", "time-tracking"]
    __table_args__ = (
        CheckConstraint("state IN ('recorded','voided')", name="ck_projects_time_state"),
        CheckConstraint("minutes >= 1 AND minutes <= 1440", name="ck_projects_time_minutes"),
        CheckConstraint("version >= 1", name="ck_projects_time_version"),
    )
    task_uid: Mapped[UUID] = field(
        "Task",
        "Owning delivery work item identifier.",
        Uuid(),
        ForeignKey("erp_projects.task.uid", ondelete="RESTRICT"),
        index=True,
    )
    work_date: Mapped[date] = field(
        "Work date", "Day the effort occurred, no later than today.", Date()
    )
    minutes: Mapped[int] = field("Duration", "Recorded whole minutes from 1 to 1440.", Integer())
    description: Mapped[str] = field(
        "Description", "Work performed during this entry.", String(2000)
    )
    state: Mapped[str] = field("Status", "Recorded effort or retained voided history.", String(16))
    void_reason: Mapped[str] = field(
        "Void reason", "Explanation for voiding; empty while recorded.", String(1000)
    )


class AuditEvent(Owned, PlatformManagedMetaTable, Base):
    __tablename__ = "audit_event"
    __metatable_namespace__ = "erp_projects"
    __metatable_identifier__ = "erp_projects.audit_event"
    __metatable_description__ = "One row per recorded change to project delivery records. The history identifies the action and the affected fields."
    __metatable_concept_name__ = "Project Delivery Change"
    __metatable_labels__ = ["service-delivery", "audit"]
    resource: Mapped[str] = field("Resource", "Projects, tasks or time entries.", String(24))
    record_uid: Mapped[UUID] = field(
        "Record", "Affected delivery record identifier.", Uuid(), index=True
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


RESOURCES = {"projects": Project, "tasks": DeliveryTask, "time-entries": TimeEntry}
MODELS = (Project, DeliveryTask, TimeEntry, AuditEvent)


def metatable_provider_models():
    return MODELS
