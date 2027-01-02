"""Initialize sales in its MetaTables namespace."""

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
        sa.Column("record_uid", sa.Uuid(), nullable=False),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("actor_uid", sa.Uuid(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("fields", sa.JSON(), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.PrimaryKeyConstraint("uid"),
        schema="erp_sales",
    )
    with op.batch_alter_table("audit_event", schema="erp_sales") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_sales_audit_event_record_uid"), ["record_uid"], unique=False
        )

    op.create_table(
        "sales_order",
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("customer_uid", sa.Uuid(), nullable=False),
        sa.Column("operating_company_uid", sa.Uuid(), nullable=False),
        sa.Column("currency_uid", sa.Uuid(), nullable=False),
        sa.Column("customer_name", sa.String(length=511), nullable=False),
        sa.Column("currency_code", sa.String(length=3), nullable=False),
        sa.Column("company_name", sa.String(length=200), nullable=False),
        sa.Column("customer_reference", sa.String(length=200), nullable=False),
        sa.Column("valid_until", sa.Date(), nullable=True),
        sa.Column("notes", sa.String(length=4000), nullable=False),
        sa.Column("net_total", sa.String(length=64), nullable=False),
        sa.Column("snapshot", sa.JSON(), nullable=False),
        sa.Column("crm_deal_uid", sa.Uuid(), nullable=True),
        sa.Column("crm_deal_name", sa.String(length=511), nullable=True),
        sa.Column("downstream", sa.JSON(), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by_uid", sa.Uuid(), nullable=False),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "state IN ('draft','quoted','confirmed','cancelled')", name="ck_sales_order_state"
        ),
        sa.CheckConstraint("version > 0", name="ck_sales_order_version"),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("name"),
        schema="erp_sales",
    )
    with op.batch_alter_table("sales_order", schema="erp_sales") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_sales_sales_order_crm_deal_uid"), ["crm_deal_uid"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_erp_sales_sales_order_customer_uid"), ["customer_uid"], unique=False
        )
        batch_op.create_index(batch_op.f("ix_erp_sales_sales_order_state"), ["state"], unique=False)

    op.create_table(
        "sales_order_line",
        sa.Column("order_uid", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("item_uid", sa.Uuid(), nullable=False),
        sa.Column("unit_uid", sa.Uuid(), nullable=False),
        sa.Column("description", sa.String(length=4000), nullable=False),
        sa.Column("quantity", sa.String(length=32), nullable=False),
        sa.Column("unit_price", sa.String(length=32), nullable=False),
        sa.Column("discount", sa.String(length=32), nullable=False),
        sa.Column("net_total", sa.String(length=64), nullable=False),
        sa.Column("snapshot", sa.JSON(), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.CheckConstraint("position >= 1", name="ck_sales_line_position"),
        sa.ForeignKeyConstraint(["order_uid"], ["erp_sales.sales_order.uid"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("order_uid", "position", name="uq_sales_line_position"),
        schema="erp_sales",
    )
    with op.batch_alter_table("sales_order_line", schema="erp_sales") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_sales_sales_order_line_order_uid"), ["order_uid"], unique=False
        )


def downgrade() -> None:
    """Downgrade schema."""

    with op.batch_alter_table("sales_order_line", schema="erp_sales") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_sales_sales_order_line_order_uid"))

    op.drop_table("sales_order_line", schema="erp_sales")
    with op.batch_alter_table("sales_order", schema="erp_sales") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_sales_sales_order_state"))
        batch_op.drop_index(batch_op.f("ix_erp_sales_sales_order_customer_uid"))
        batch_op.drop_index(batch_op.f("ix_erp_sales_sales_order_crm_deal_uid"))

    op.drop_table("sales_order", schema="erp_sales")
    with op.batch_alter_table("audit_event", schema="erp_sales") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_sales_audit_event_record_uid"))

    op.drop_table("audit_event", schema="erp_sales")
