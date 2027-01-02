"""Initialize commerce in its MetaTables namespace."""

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
        sa.Column("resource", sa.String(length=32), nullable=False),
        sa.Column("record_uid", sa.Uuid(), nullable=False),
        sa.Column("actor_uid", sa.Uuid(), nullable=False),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("fields", sa.JSON(), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.PrimaryKeyConstraint("uid"),
        schema="erp_commerce",
    )
    with op.batch_alter_table("audit_event", schema="erp_commerce") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_commerce_audit_event_record_uid"), ["record_uid"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_erp_commerce_audit_event_resource"), ["resource"], unique=False
        )

    op.create_table(
        "site",
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("slug", sa.String(length=80), nullable=False),
        sa.Column("body", sa.String(length=5000), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("operating_company_uid", sa.Uuid(), nullable=False),
        sa.Column("currency_uid", sa.Uuid(), nullable=False),
        sa.Column("snapshot", sa.JSON(), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=False),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=False),
        sa.CheckConstraint("state IN ('draft','published')", name="ck_commerce_site_state"),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("slug"),
        schema="erp_commerce",
    )
    with op.batch_alter_table("site", schema="erp_commerce") as batch_op:
        batch_op.create_index(batch_op.f("ix_erp_commerce_site_state"), ["state"], unique=False)

    op.create_table(
        "offer",
        sa.Column("site_uid", sa.Uuid(), nullable=False),
        sa.Column("item_uid", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("description", sa.String(length=2000), nullable=False),
        sa.Column("unit_price", sa.String(length=32), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("snapshot", sa.JSON(), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=False),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=False),
        sa.CheckConstraint("state IN ('draft','published')", name="ck_commerce_offer_state"),
        sa.ForeignKeyConstraint(["site_uid"], ["erp_commerce.site.uid"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("site_uid", "item_uid", name="uq_commerce_site_service"),
        schema="erp_commerce",
    )
    with op.batch_alter_table("offer", schema="erp_commerce") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_commerce_offer_site_uid"), ["site_uid"], unique=False
        )
        batch_op.create_index(batch_op.f("ix_erp_commerce_offer_state"), ["state"], unique=False)

    op.create_table(
        "portal_grant",
        sa.Column("site_uid", sa.Uuid(), nullable=False),
        sa.Column("customer_uid", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=511), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("secret_digest", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=False),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=False),
        sa.CheckConstraint("state IN ('active','revoked')", name="ck_commerce_grant_state"),
        sa.ForeignKeyConstraint(["site_uid"], ["erp_commerce.site.uid"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("uid"),
        schema="erp_commerce",
    )
    with op.batch_alter_table("portal_grant", schema="erp_commerce") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_commerce_portal_grant_site_uid"), ["site_uid"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_erp_commerce_portal_grant_state"), ["state"], unique=False
        )

    op.create_table(
        "checkout",
        sa.Column("site_uid", sa.Uuid(), nullable=False),
        sa.Column("grant_uid", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("sales_order_uid", sa.Uuid(), nullable=False),
        sa.Column("invoice_uid", sa.Uuid(), nullable=True),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("net_total", sa.String(length=64), nullable=False),
        sa.Column("snapshot", sa.JSON(), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=False),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["grant_uid"], ["erp_commerce.portal_grant.uid"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["site_uid"], ["erp_commerce.site.uid"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("invoice_uid"),
        sa.UniqueConstraint("name"),
        sa.UniqueConstraint("sales_order_uid"),
        schema="erp_commerce",
    )
    with op.batch_alter_table("checkout", schema="erp_commerce") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_commerce_checkout_grant_uid"), ["grant_uid"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_erp_commerce_checkout_site_uid"), ["site_uid"], unique=False
        )


def downgrade() -> None:
    """Downgrade schema."""

    with op.batch_alter_table("checkout", schema="erp_commerce") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_commerce_checkout_site_uid"))
        batch_op.drop_index(batch_op.f("ix_erp_commerce_checkout_grant_uid"))

    op.drop_table("checkout", schema="erp_commerce")
    with op.batch_alter_table("portal_grant", schema="erp_commerce") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_commerce_portal_grant_state"))
        batch_op.drop_index(batch_op.f("ix_erp_commerce_portal_grant_site_uid"))

    op.drop_table("portal_grant", schema="erp_commerce")
    with op.batch_alter_table("offer", schema="erp_commerce") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_commerce_offer_state"))
        batch_op.drop_index(batch_op.f("ix_erp_commerce_offer_site_uid"))

    op.drop_table("offer", schema="erp_commerce")
    with op.batch_alter_table("site", schema="erp_commerce") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_commerce_site_state"))

    op.drop_table("site", schema="erp_commerce")
    with op.batch_alter_table("audit_event", schema="erp_commerce") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_commerce_audit_event_resource"))
        batch_op.drop_index(batch_op.f("ix_erp_commerce_audit_event_record_uid"))

    op.drop_table("audit_event", schema="erp_commerce")
