"""Initialize manufacturing in its MetaTables namespace."""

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
        sa.Column("action", sa.String(length=40), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("actor_uid", sa.Uuid(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("fields", sa.JSON(), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.PrimaryKeyConstraint("uid"),
        schema="erp_manufacturing",
    )
    with op.batch_alter_table("audit_event", schema="erp_manufacturing") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_manufacturing_audit_event_record_uid"), ["record_uid"], unique=False
        )

    op.create_table(
        "bill_of_materials",
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("item_uid", sa.Uuid(), nullable=False),
        sa.Column("quantity", sa.String(length=32), nullable=False),
        sa.Column("operations", sa.JSON(), nullable=False),
        sa.Column("snapshot", sa.JSON(), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=False),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "state IN ('draft','active','archived')", name="ck_manufacturing_bom_state"
        ),
        sa.CheckConstraint("version > 0", name="ck_manufacturing_bom_version"),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("name"),
        schema="erp_manufacturing",
    )
    with op.batch_alter_table("bill_of_materials", schema="erp_manufacturing") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_manufacturing_bill_of_materials_item_uid"),
            ["item_uid"],
            unique=False,
        )
        batch_op.create_index(
            batch_op.f("ix_erp_manufacturing_bill_of_materials_state"), ["state"], unique=False
        )

    op.create_table(
        "bill_of_materials_line",
        sa.Column("bom_uid", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("item_uid", sa.Uuid(), nullable=False),
        sa.Column("quantity", sa.String(length=32), nullable=False),
        sa.Column("snapshot", sa.JSON(), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["bom_uid"], ["erp_manufacturing.bill_of_materials.uid"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("bom_uid", "item_uid", name="uq_manufacturing_bom_component"),
        sa.UniqueConstraint("bom_uid", "position", name="uq_manufacturing_bom_position"),
        schema="erp_manufacturing",
    )
    with op.batch_alter_table("bill_of_materials_line", schema="erp_manufacturing") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_manufacturing_bill_of_materials_line_bom_uid"),
            ["bom_uid"],
            unique=False,
        )

    op.create_table(
        "production",
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("bom_uid", sa.Uuid(), nullable=False),
        sa.Column("operating_company_uid", sa.Uuid(), nullable=False),
        sa.Column("quantity", sa.String(length=32), nullable=False),
        sa.Column("source_uid", sa.Uuid(), nullable=False),
        sa.Column("destination_uid", sa.Uuid(), nullable=False),
        sa.Column("production_location_uid", sa.Uuid(), nullable=False),
        sa.Column("snapshot", sa.JSON(), nullable=False),
        sa.Column("movement_uids", sa.JSON(), nullable=False),
        sa.Column("finance_posted", sa.Boolean(), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=False),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "state IN ('draft','ready','progress','done','cancelled')",
            name="ck_manufacturing_production_state",
        ),
        sa.CheckConstraint("version > 0", name="ck_manufacturing_production_version"),
        sa.ForeignKeyConstraint(
            ["bom_uid"], ["erp_manufacturing.bill_of_materials.uid"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("name"),
        schema="erp_manufacturing",
    )
    with op.batch_alter_table("production", schema="erp_manufacturing") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_manufacturing_production_bom_uid"), ["bom_uid"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_erp_manufacturing_production_state"), ["state"], unique=False
        )

    op.create_table(
        "work_step",
        sa.Column("production_uid", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("minutes", sa.Integer(), nullable=False),
        sa.Column("evidence", sa.String(length=2000), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=False),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "state IN ('pending','progress','done','cancelled')", name="ck_manufacturing_step_state"
        ),
        sa.CheckConstraint(
            "minutes >= 0 AND minutes <= 600000", name="ck_manufacturing_step_minutes"
        ),
        sa.ForeignKeyConstraint(
            ["production_uid"], ["erp_manufacturing.production.uid"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("production_uid", "position", name="uq_manufacturing_work_position"),
        schema="erp_manufacturing",
    )
    with op.batch_alter_table("work_step", schema="erp_manufacturing") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_manufacturing_work_step_production_uid"),
            ["production_uid"],
            unique=False,
        )


def downgrade() -> None:
    """Downgrade schema."""

    with op.batch_alter_table("work_step", schema="erp_manufacturing") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_manufacturing_work_step_production_uid"))

    op.drop_table("work_step", schema="erp_manufacturing")
    with op.batch_alter_table("production", schema="erp_manufacturing") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_manufacturing_production_state"))
        batch_op.drop_index(batch_op.f("ix_erp_manufacturing_production_bom_uid"))

    op.drop_table("production", schema="erp_manufacturing")
    with op.batch_alter_table("bill_of_materials_line", schema="erp_manufacturing") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_manufacturing_bill_of_materials_line_bom_uid"))

    op.drop_table("bill_of_materials_line", schema="erp_manufacturing")
    with op.batch_alter_table("bill_of_materials", schema="erp_manufacturing") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_manufacturing_bill_of_materials_state"))
        batch_op.drop_index(batch_op.f("ix_erp_manufacturing_bill_of_materials_item_uid"))

    op.drop_table("bill_of_materials", schema="erp_manufacturing")
    with op.batch_alter_table("audit_event", schema="erp_manufacturing") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_manufacturing_audit_event_record_uid"))

    op.drop_table("audit_event", schema="erp_manufacturing")
