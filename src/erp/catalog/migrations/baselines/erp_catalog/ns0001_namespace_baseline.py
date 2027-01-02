"""Initialize catalog in its MetaTables namespace."""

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
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("resource", sa.String(length=40), nullable=False),
        sa.Column("record_uid", sa.Uuid(), nullable=False),
        sa.Column("action", sa.String(length=16), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("actor_uid", sa.Uuid(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("fields", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("uid"),
        schema="erp_catalog",
    )
    with op.batch_alter_table("audit_event", schema="erp_catalog") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_catalog_audit_event_record_uid"), ["record_uid"], unique=False
        )

    op.create_table(
        "category",
        sa.Column("parent_uid", sa.Uuid(), nullable=True),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("description", sa.String(length=4000), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=False),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("length(trim(name)) > 0", name="ck_category_name"),
        sa.CheckConstraint("version > 0", name="ck_category_version"),
        sa.ForeignKeyConstraint(["parent_uid"], ["erp_catalog.category.uid"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("code"),
        schema="erp_catalog",
    )
    with op.batch_alter_table("category", schema="erp_catalog") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_catalog_category_parent_uid"), ["parent_uid"], unique=False
        )

    op.create_table(
        "unit_group",
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("description", sa.String(length=4000), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=False),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("length(trim(name)) > 0", name="ck_unit_group_name"),
        sa.CheckConstraint("version > 0", name="ck_unit_group_version"),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("code"),
        schema="erp_catalog",
    )
    op.create_table(
        "unit",
        sa.Column("group_uid", sa.Uuid(), nullable=False),
        sa.Column("factor", sa.String(length=40), nullable=False),
        sa.Column("is_reference", sa.Boolean(), nullable=False),
        sa.Column("rounding_increment", sa.String(length=40), nullable=False),
        sa.Column("decimal_places", sa.BigInteger(), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("description", sa.String(length=4000), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=False),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("NOT is_reference OR factor = '1'", name="ck_catalog_reference_factor"),
        sa.CheckConstraint("decimal_places BETWEEN 0 AND 12", name="ck_catalog_unit_precision"),
        sa.CheckConstraint("length(trim(name)) > 0", name="ck_unit_name"),
        sa.CheckConstraint("version > 0", name="ck_unit_version"),
        sa.ForeignKeyConstraint(["group_uid"], ["erp_catalog.unit_group.uid"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("code"),
        schema="erp_catalog",
    )
    with op.batch_alter_table("unit", schema="erp_catalog") as batch_op:
        batch_op.create_index(
            "uq_catalog_active_reference",
            ["group_uid"],
            unique=True,
            sqlite_where=sa.text(
                "is_reference IS 1 AND archived_at IS NULL"
                if op.get_context().dialect.name == "sqlite"
                else "is_reference IS true AND archived_at IS NULL"
            ),
            postgresql_where=sa.text(
                "is_reference IS 1 AND archived_at IS NULL"
                if op.get_context().dialect.name == "sqlite"
                else "is_reference IS true AND archived_at IS NULL"
            ),
        )

    op.create_table(
        "item",
        sa.Column("kind", sa.String(length=12), nullable=False),
        sa.Column("unit_uid", sa.Uuid(), nullable=False),
        sa.Column("category_uid", sa.Uuid(), nullable=False),
        sa.Column("purchase_unit_uid", sa.Uuid(), nullable=False),
        sa.Column("sale_description", sa.String(length=4000), nullable=False),
        sa.Column("purchase_description", sa.String(length=4000), nullable=False),
        sa.Column("saleable", sa.Boolean(), nullable=False),
        sa.Column("purchasable", sa.Boolean(), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("description", sa.String(length=4000), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=False),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("kind IN ('product', 'service')", name="ck_catalog_item_kind"),
        sa.CheckConstraint("length(trim(name)) > 0", name="ck_item_name"),
        sa.CheckConstraint("version > 0", name="ck_item_version"),
        sa.ForeignKeyConstraint(
            ["category_uid"], ["erp_catalog.category.uid"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["purchase_unit_uid"], ["erp_catalog.unit.uid"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["unit_uid"], ["erp_catalog.unit.uid"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("code"),
        schema="erp_catalog",
    )
    with op.batch_alter_table("item", schema="erp_catalog") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_catalog_item_category_uid"), ["category_uid"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_erp_catalog_item_purchase_unit_uid"), ["purchase_unit_uid"], unique=False
        )


def downgrade() -> None:
    """Downgrade schema."""

    with op.batch_alter_table("item", schema="erp_catalog") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_catalog_item_purchase_unit_uid"))
        batch_op.drop_index(batch_op.f("ix_erp_catalog_item_category_uid"))

    op.drop_table("item", schema="erp_catalog")
    with op.batch_alter_table("unit", schema="erp_catalog") as batch_op:
        batch_op.drop_index(
            "uq_catalog_active_reference",
            sqlite_where=sa.text(
                "is_reference IS 1 AND archived_at IS NULL"
                if op.get_context().dialect.name == "sqlite"
                else "is_reference IS true AND archived_at IS NULL"
            ),
            postgresql_where=sa.text(
                "is_reference IS 1 AND archived_at IS NULL"
                if op.get_context().dialect.name == "sqlite"
                else "is_reference IS true AND archived_at IS NULL"
            ),
        )

    op.drop_table("unit", schema="erp_catalog")
    op.drop_table("unit_group", schema="erp_catalog")
    with op.batch_alter_table("category", schema="erp_catalog") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_catalog_category_parent_uid"))

    op.drop_table("category", schema="erp_catalog")
    with op.batch_alter_table("audit_event", schema="erp_catalog") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_catalog_audit_event_record_uid"))

    op.drop_table("audit_event", schema="erp_catalog")
