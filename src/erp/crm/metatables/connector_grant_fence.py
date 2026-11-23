"""Credential-free admission state for Connector-owned grants."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, DateTime, String, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from metatables import PlatformManagedMetaTable, schema_table_name

from .base import Base, column_info


def field(type_, label, description, **kwargs):
    return mapped_column(type_, info=column_info(label, description), **kwargs)


class ConnectorGrantFence(PlatformManagedMetaTable, Base):
    __tablename__ = schema_table_name("mainsequence_crm", "connector_grant_fence")
    __metatable_namespace__ = "mainsequence-crm"
    __metatable_identifier__ = "mainsequence_crm__connector_grant_fence"
    __metatable_description__ = (
        "Latest admission generation for one approved connector connection. Closed generations "
        "remain recorded so delayed messages cannot restore the authority to import."
    )
    __metatable_labels__ = ["connectors", "contacts", "source-admission"]
    __table_args__ = (
        UniqueConstraint(
            "scope_uid", "installation_uid", "binding", "connection_uid",
            name="uq_crm_connector_grant_scope",
        ),
        CheckConstraint("generation > 0", name="ck_crm_connector_grant_generation"),
        CheckConstraint("state IN ('open', 'closed')", name="ck_crm_connector_grant_state"),
    )

    uid: Mapped[UUID] = field(Uuid(), "UID", "Stable scoped fence identifier.", primary_key=True)
    scope_uid: Mapped[UUID] = field(Uuid(), "ERP scope", "Verified Environment or local ERP scope.")
    installation_uid: Mapped[UUID] = field(
        Uuid(), "Installation", "Approved connector installation identifier."
    )
    binding: Mapped[str] = field(
        String(128), "Binding", "Exact connector binding authorized for this intake."
    )
    connection_uid: Mapped[UUID] = field(Uuid(), "Connection", "Connector-owned grant identifier.")
    actor_uid: Mapped[UUID] = field(Uuid(), "Owner", "Verified platform person who owns the grant.")
    account_key: Mapped[str] = field(
        String(64), "Account key", "Nonsecret digest used to identify the external source account."
    )
    generation: Mapped[int] = field(
        BigInteger(), "Generation", "Highest connector generation observed for this connection."
    )
    state: Mapped[str] = field(
        String(6), "State", "Whether the stored generation permits CRM imports."
    )
    updated_at: Mapped[datetime] = field(
        DateTime(timezone=True), "Updated at", "Last lifecycle acknowledgement."
    )
