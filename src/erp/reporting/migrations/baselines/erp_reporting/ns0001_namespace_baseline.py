"""Initialize reporting in its MetaTables namespace."""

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
        sa.Column("resource", sa.String(length=20), nullable=False),
        sa.Column("record_uid", sa.Uuid(), nullable=False),
        sa.Column("actor_uid", sa.Uuid(), nullable=False),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("fields", sa.JSON(), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.PrimaryKeyConstraint("uid"),
        schema="erp_reporting",
    )
    with op.batch_alter_table("audit_event", schema="erp_reporting") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_reporting_audit_event_record_uid"), ["record_uid"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_erp_reporting_audit_event_resource"), ["resource"], unique=False
        )

    op.create_table(
        "definition",
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("search", sa.String(length=120), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=False),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "kind IN ('commercial','operations')", name="ck_reporting_definition_kind"
        ),
        sa.CheckConstraint("state IN ('active','archived')", name="ck_reporting_definition_state"),
        sa.CheckConstraint("version > 0", name="ck_reporting_definition_version"),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("created_by_uid", "name", name="uq_reporting_definition_name"),
        schema="erp_reporting",
    )
    with op.batch_alter_table("definition", schema="erp_reporting") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_reporting_definition_created_by_uid"),
            ["created_by_uid"],
            unique=False,
        )
        batch_op.create_index(
            batch_op.f("ix_erp_reporting_definition_state"), ["state"], unique=False
        )

    op.create_table(
        "schedule",
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("definition_uid", sa.Uuid(), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("interval_minutes", sa.Integer(), nullable=False),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_run_uid", sa.Uuid(), nullable=True),
        sa.Column("last_error", sa.String(length=500), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=False),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=False),
        sa.CheckConstraint("state IN ('active','paused')", name="ck_reporting_schedule_state"),
        sa.CheckConstraint(
            "interval_minutes BETWEEN 1 AND 1440", name="ck_reporting_schedule_interval"
        ),
        sa.CheckConstraint("version > 0", name="ck_reporting_schedule_version"),
        sa.ForeignKeyConstraint(
            ["definition_uid"], ["erp_reporting.definition.uid"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("created_by_uid", "name", name="uq_reporting_schedule_name"),
        schema="erp_reporting",
    )
    with op.batch_alter_table("schedule", schema="erp_reporting") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_reporting_schedule_created_by_uid"), ["created_by_uid"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_erp_reporting_schedule_definition_uid"), ["definition_uid"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_erp_reporting_schedule_next_run_at"), ["next_run_at"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_erp_reporting_schedule_state"), ["state"], unique=False
        )

    op.create_table(
        "run",
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("definition_uid", sa.Uuid(), nullable=False),
        sa.Column("schedule_uid", sa.Uuid(), nullable=True),
        sa.Column("scheduled_for", sa.DateTime(timezone=True), nullable=True),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.Column("progress", sa.Integer(), nullable=False),
        sa.Column("lease_uid", sa.Uuid(), nullable=True),
        sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("summary", sa.JSON(), nullable=False),
        sa.Column("error", sa.String(length=500), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=False),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "state IN ('queued','running','failed','succeeded','cancelled')",
            name="ck_reporting_run_state",
        ),
        sa.CheckConstraint("version > 0 AND progress >= 0", name="ck_reporting_run_version"),
        sa.ForeignKeyConstraint(
            ["definition_uid"], ["erp_reporting.definition.uid"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["schedule_uid"], ["erp_reporting.schedule.uid"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint(
            "schedule_uid", "scheduled_for", name="uq_reporting_schedule_occurrence"
        ),
        schema="erp_reporting",
    )
    with op.batch_alter_table("run", schema="erp_reporting") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_reporting_run_created_by_uid"), ["created_by_uid"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_erp_reporting_run_definition_uid"), ["definition_uid"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_erp_reporting_run_schedule_uid"), ["schedule_uid"], unique=False
        )
        batch_op.create_index(batch_op.f("ix_erp_reporting_run_state"), ["state"], unique=False)

    op.create_table(
        "run_step",
        sa.Column("run_uid", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("source", sa.String(length=24), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("records", sa.JSON(), nullable=False),
        sa.Column("error", sa.String(length=500), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=False),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "state IN ('pending','running','done','failed','cancelled')",
            name="ck_reporting_step_state",
        ),
        sa.CheckConstraint("version > 0 AND attempts >= 0", name="ck_reporting_step_version"),
        sa.ForeignKeyConstraint(["run_uid"], ["erp_reporting.run.uid"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("run_uid", "position", name="uq_reporting_step_position"),
        sa.UniqueConstraint("run_uid", "source", name="uq_reporting_step_source"),
        schema="erp_reporting",
    )
    with op.batch_alter_table("run_step", schema="erp_reporting") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_reporting_run_step_created_by_uid"), ["created_by_uid"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_erp_reporting_run_step_run_uid"), ["run_uid"], unique=False
        )


def downgrade() -> None:
    """Downgrade schema."""

    with op.batch_alter_table("run_step", schema="erp_reporting") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_reporting_run_step_run_uid"))
        batch_op.drop_index(batch_op.f("ix_erp_reporting_run_step_created_by_uid"))

    op.drop_table("run_step", schema="erp_reporting")
    with op.batch_alter_table("run", schema="erp_reporting") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_reporting_run_state"))
        batch_op.drop_index(batch_op.f("ix_erp_reporting_run_schedule_uid"))
        batch_op.drop_index(batch_op.f("ix_erp_reporting_run_definition_uid"))
        batch_op.drop_index(batch_op.f("ix_erp_reporting_run_created_by_uid"))

    op.drop_table("run", schema="erp_reporting")
    with op.batch_alter_table("schedule", schema="erp_reporting") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_reporting_schedule_state"))
        batch_op.drop_index(batch_op.f("ix_erp_reporting_schedule_next_run_at"))
        batch_op.drop_index(batch_op.f("ix_erp_reporting_schedule_definition_uid"))
        batch_op.drop_index(batch_op.f("ix_erp_reporting_schedule_created_by_uid"))

    op.drop_table("schedule", schema="erp_reporting")
    with op.batch_alter_table("definition", schema="erp_reporting") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_reporting_definition_state"))
        batch_op.drop_index(batch_op.f("ix_erp_reporting_definition_created_by_uid"))

    op.drop_table("definition", schema="erp_reporting")
    with op.batch_alter_table("audit_event", schema="erp_reporting") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_reporting_audit_event_resource"))
        batch_op.drop_index(batch_op.f("ix_erp_reporting_audit_event_record_uid"))

    op.drop_table("audit_event", schema="erp_reporting")
