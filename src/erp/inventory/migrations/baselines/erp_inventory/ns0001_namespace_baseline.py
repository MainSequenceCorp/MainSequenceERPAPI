"""Initialize inventory in its MetaTables namespace."""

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
        schema="erp_inventory",
    )
    with op.batch_alter_table("audit_event", schema="erp_inventory") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_inventory_audit_event_actor_uid"), ["actor_uid"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_erp_inventory_audit_event_record_uid"), ["record_uid"], unique=False
        )

    op.create_table(
        "location",
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("operating_company_uid", sa.Uuid(), nullable=False),
        sa.Column("usage", sa.String(length=16), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=False),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "usage IN ('internal','supplier','customer','adjustment','production')",
            name="ck_inventory_location_usage",
        ),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("operating_company_uid", "code", name="uq_inventory_location_code"),
        schema="erp_inventory",
    )
    with op.batch_alter_table("location", schema="erp_inventory") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_inventory_location_operating_company_uid"),
            ["operating_company_uid"],
            unique=False,
        )

    op.create_table(
        "stock_item",
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("item_uid", sa.Uuid(), nullable=False),
        sa.Column("operating_company_uid", sa.Uuid(), nullable=False),
        sa.Column("currency_uid", sa.Uuid(), nullable=False),
        sa.Column("unit_uid", sa.Uuid(), nullable=False),
        sa.Column("increment", sa.String(length=32), nullable=False),
        sa.Column("unit_cost", sa.String(length=32), nullable=False),
        sa.Column("snapshot", sa.JSON(), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=False),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("operating_company_uid", "item_uid", name="uq_inventory_stock_policy"),
        schema="erp_inventory",
    )
    with op.batch_alter_table("stock_item", schema="erp_inventory") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_inventory_stock_item_item_uid"), ["item_uid"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_erp_inventory_stock_item_operating_company_uid"),
            ["operating_company_uid"],
            unique=False,
        )

    op.create_table(
        "balance",
        sa.Column("stock_item_uid", sa.Uuid(), nullable=False),
        sa.Column("location_uid", sa.Uuid(), nullable=False),
        sa.Column("on_hand_ticks", sa.BigInteger(), nullable=False),
        sa.Column("reserved_ticks", sa.BigInteger(), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=False),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "on_hand_ticks >= 0 AND on_hand_ticks <= 1000000000000 AND reserved_ticks >= 0 AND reserved_ticks <= on_hand_ticks",
            name="ck_inventory_balance_quantities",
        ),
        sa.ForeignKeyConstraint(
            ["location_uid"], ["erp_inventory.location.uid"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["stock_item_uid"], ["erp_inventory.stock_item.uid"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("stock_item_uid", "location_uid", name="uq_inventory_balance"),
        schema="erp_inventory",
    )
    with op.batch_alter_table("balance", schema="erp_inventory") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_inventory_balance_location_uid"), ["location_uid"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_erp_inventory_balance_stock_item_uid"), ["stock_item_uid"], unique=False
        )

    op.create_table(
        "move",
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("stock_item_uid", sa.Uuid(), nullable=False),
        sa.Column("source_uid", sa.Uuid(), nullable=False),
        sa.Column("destination_uid", sa.Uuid(), nullable=False),
        sa.Column("quantity_ticks", sa.BigInteger(), nullable=False),
        sa.Column("quantity", sa.String(length=48), nullable=False),
        sa.Column("kind", sa.String(length=24), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("reason", sa.String(length=2000), nullable=False),
        sa.Column("snapshot", sa.JSON(), nullable=False),
        sa.Column("net_value", sa.String(length=64), nullable=False),
        sa.Column("manufacturing_order_uid", sa.Uuid(), nullable=True),
        sa.Column("sales_order_uid", sa.Uuid(), nullable=True),
        sa.Column("sales_line_uid", sa.Uuid(), nullable=True),
        sa.Column("reversal_uid", sa.Uuid(), nullable=True),
        sa.Column("reverses_uid", sa.Uuid(), nullable=True),
        sa.Column("finance_posted", sa.Boolean(), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=False),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "state IN ('draft','ready','done','cancelled')", name="ck_inventory_move_state"
        ),
        sa.CheckConstraint(
            "quantity_ticks > 0 AND quantity_ticks <= 1000000000000",
            name="ck_inventory_move_quantity",
        ),
        sa.ForeignKeyConstraint(
            ["destination_uid"], ["erp_inventory.location.uid"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["source_uid"], ["erp_inventory.location.uid"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["stock_item_uid"], ["erp_inventory.stock_item.uid"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint(
            "manufacturing_order_uid", "stock_item_uid", name="uq_inventory_production_product"
        ),
        sa.UniqueConstraint("reverses_uid", name="uq_inventory_return"),
        sa.UniqueConstraint("sales_line_uid", name="uq_inventory_sales_line"),
        schema="erp_inventory",
    )
    with op.batch_alter_table("move", schema="erp_inventory") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_inventory_move_destination_uid"), ["destination_uid"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_erp_inventory_move_manufacturing_order_uid"),
            ["manufacturing_order_uid"],
            unique=False,
        )
        batch_op.create_index(
            batch_op.f("ix_erp_inventory_move_sales_order_uid"), ["sales_order_uid"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_erp_inventory_move_source_uid"), ["source_uid"], unique=False
        )
        batch_op.create_index(batch_op.f("ix_erp_inventory_move_state"), ["state"], unique=False)
        batch_op.create_index(
            batch_op.f("ix_erp_inventory_move_stock_item_uid"), ["stock_item_uid"], unique=False
        )

    op.create_table(
        "entry",
        sa.Column("move_uid", sa.Uuid(), nullable=False),
        sa.Column("stock_item_uid", sa.Uuid(), nullable=False),
        sa.Column("location_uid", sa.Uuid(), nullable=False),
        sa.Column("quantity_ticks", sa.BigInteger(), nullable=False),
        sa.Column("value", sa.String(length=64), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["location_uid"], ["erp_inventory.location.uid"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["move_uid"], ["erp_inventory.move.uid"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["stock_item_uid"], ["erp_inventory.stock_item.uid"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("move_uid", "location_uid", name="uq_inventory_entry"),
        schema="erp_inventory",
    )
    with op.batch_alter_table("entry", schema="erp_inventory") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_inventory_entry_location_uid"), ["location_uid"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_erp_inventory_entry_move_uid"), ["move_uid"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_erp_inventory_entry_stock_item_uid"), ["stock_item_uid"], unique=False
        )


def downgrade() -> None:
    """Downgrade schema."""

    with op.batch_alter_table("entry", schema="erp_inventory") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_inventory_entry_stock_item_uid"))
        batch_op.drop_index(batch_op.f("ix_erp_inventory_entry_move_uid"))
        batch_op.drop_index(batch_op.f("ix_erp_inventory_entry_location_uid"))

    op.drop_table("entry", schema="erp_inventory")
    with op.batch_alter_table("move", schema="erp_inventory") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_inventory_move_stock_item_uid"))
        batch_op.drop_index(batch_op.f("ix_erp_inventory_move_state"))
        batch_op.drop_index(batch_op.f("ix_erp_inventory_move_source_uid"))
        batch_op.drop_index(batch_op.f("ix_erp_inventory_move_sales_order_uid"))
        batch_op.drop_index(batch_op.f("ix_erp_inventory_move_manufacturing_order_uid"))
        batch_op.drop_index(batch_op.f("ix_erp_inventory_move_destination_uid"))

    op.drop_table("move", schema="erp_inventory")
    with op.batch_alter_table("balance", schema="erp_inventory") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_inventory_balance_stock_item_uid"))
        batch_op.drop_index(batch_op.f("ix_erp_inventory_balance_location_uid"))

    op.drop_table("balance", schema="erp_inventory")
    with op.batch_alter_table("stock_item", schema="erp_inventory") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_inventory_stock_item_operating_company_uid"))
        batch_op.drop_index(batch_op.f("ix_erp_inventory_stock_item_item_uid"))

    op.drop_table("stock_item", schema="erp_inventory")
    with op.batch_alter_table("location", schema="erp_inventory") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_inventory_location_operating_company_uid"))

    op.drop_table("location", schema="erp_inventory")
    with op.batch_alter_table("audit_event", schema="erp_inventory") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_inventory_audit_event_record_uid"))
        batch_op.drop_index(batch_op.f("ix_erp_inventory_audit_event_actor_uid"))

    op.drop_table("audit_event", schema="erp_inventory")
