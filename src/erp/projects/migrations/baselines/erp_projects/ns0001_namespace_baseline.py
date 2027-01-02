"""Initialize projects in its MetaTables namespace."""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "ns0001"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""

    op.create_table(
        "audit_event",
        sa.Column("resource", sa.String(length=24), nullable=False),
        sa.Column("record_uid", sa.Uuid(), nullable=False),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("actor_uid", sa.Uuid(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("fields", sa.JSON(), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.PrimaryKeyConstraint("uid"),
        schema="erp_projects",
    )
    with op.batch_alter_table("audit_event", schema="erp_projects") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_projects_audit_event_record_uid"), ["record_uid"], unique=False
        )

    op.create_table(
        "project",
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("description", sa.String(length=4000), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("customer_uid", sa.Uuid(), nullable=False),
        sa.Column("customer_name", sa.String(length=511), nullable=False),
        sa.Column("operating_company_uid", sa.Uuid(), nullable=False),
        sa.Column("company_name", sa.String(length=200), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=True),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("source_order_uid", sa.Uuid(), nullable=True),
        sa.Column("source_order_name", sa.String(length=64), nullable=True),
        sa.Column("source_snapshot", sa.JSON(), nullable=False),
        sa.Column("invoice_uid", sa.Uuid(), nullable=True),
        sa.Column("invoice_name", sa.String(length=64), nullable=True),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=False),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "state IN ('planned','active','delivered','closed','cancelled')",
            name="ck_projects_project_state",
        ),
        sa.CheckConstraint("version >= 1", name="ck_projects_project_version"),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("invoice_uid"),
        sa.UniqueConstraint("name"),
        sa.UniqueConstraint("source_order_uid"),
        schema="erp_projects",
    )
    with op.batch_alter_table("project", schema="erp_projects") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_projects_project_customer_uid"), ["customer_uid"], unique=False
        )
        batch_op.create_index(batch_op.f("ix_erp_projects_project_state"), ["state"], unique=False)

    op.create_table(
        "task",
        sa.Column("project_uid", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("description", sa.String(length=4000), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("assignee_party_uid", sa.Uuid(), nullable=True),
        sa.Column("assignee_name", sa.String(length=511), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("estimate_minutes", sa.Integer(), nullable=False),
        sa.Column("source_line_uid", sa.Uuid(), nullable=True),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=False),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "state IN ('todo','in_progress','blocked','done','cancelled')",
            name="ck_projects_task_state",
        ),
        sa.CheckConstraint(
            "estimate_minutes >= 0 AND estimate_minutes <= 1000000",
            name="ck_projects_task_estimate",
        ),
        sa.CheckConstraint("version >= 1", name="ck_projects_task_version"),
        sa.ForeignKeyConstraint(["project_uid"], ["erp_projects.project.uid"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("source_line_uid"),
        schema="erp_projects",
    )
    with op.batch_alter_table("task", schema="erp_projects") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_projects_task_project_uid"), ["project_uid"], unique=False
        )
        batch_op.create_index(batch_op.f("ix_erp_projects_task_state"), ["state"], unique=False)

    op.create_table(
        "time_entry",
        sa.Column("task_uid", sa.Uuid(), nullable=False),
        sa.Column("work_date", sa.Date(), nullable=False),
        sa.Column("minutes", sa.Integer(), nullable=False),
        sa.Column("description", sa.String(length=2000), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("void_reason", sa.String(length=1000), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=False),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=False),
        sa.CheckConstraint("state IN ('recorded','voided')", name="ck_projects_time_state"),
        sa.CheckConstraint("minutes >= 1 AND minutes <= 1440", name="ck_projects_time_minutes"),
        sa.CheckConstraint("version >= 1", name="ck_projects_time_version"),
        sa.ForeignKeyConstraint(["task_uid"], ["erp_projects.task.uid"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("uid"),
        schema="erp_projects",
    )
    with op.batch_alter_table("time_entry", schema="erp_projects") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_projects_time_entry_task_uid"), ["task_uid"], unique=False
        )


def downgrade() -> None:
    """Downgrade schema."""

    with op.batch_alter_table("time_entry", schema="erp_projects") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_projects_time_entry_task_uid"))

    op.drop_table("time_entry", schema="erp_projects")
    with op.batch_alter_table("task", schema="erp_projects") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_projects_task_state"))
        batch_op.drop_index(batch_op.f("ix_erp_projects_task_project_uid"))

    op.drop_table("task", schema="erp_projects")
    with op.batch_alter_table("project", schema="erp_projects") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_projects_project_state"))
        batch_op.drop_index(batch_op.f("ix_erp_projects_project_customer_uid"))

    op.drop_table("project", schema="erp_projects")
    with op.batch_alter_table("audit_event", schema="erp_projects") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_projects_audit_event_record_uid"))

    op.drop_table("audit_event", schema="erp_projects")
