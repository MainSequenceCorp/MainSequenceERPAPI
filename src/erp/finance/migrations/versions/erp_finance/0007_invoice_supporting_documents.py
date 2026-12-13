"""Retain supporting document revisions for invoices and bills."""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

TABLE = "erp_finance__invoice_document_change"


def upgrade():
    op.create_table(
        TABLE,
        sa.Column("uid", sa.Uuid(), primary_key=True),
        sa.Column("invoice_uid", sa.Uuid(), nullable=False),
        sa.Column("document_uid", sa.Uuid(), nullable=False),
        sa.Column("invoice_version", sa.BigInteger(), nullable=False),
        sa.Column("action", sa.String(7), nullable=False),
        sa.Column("descriptor", sa.JSON(none_as_null=True), nullable=True),
        sa.Column("actor_uid", sa.Uuid(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["invoice_uid"], ["erp_finance__invoice.uid"], ondelete="RESTRICT"),
        sa.CheckConstraint(
            "action IN ('add', 'replace', 'remove')", name="ck_finance_invoice_document_action"
        ),
        sa.UniqueConstraint(
            "invoice_uid", "invoice_version", name="uq_finance_invoice_document_version"
        ),
    )
    op.create_index(
        "ix_finance_invoice_document_history",
        TABLE,
        ["invoice_uid", "document_uid", "invoice_version"],
    )


def downgrade():
    if op.get_bind().execute(sa.text(f"SELECT 1 FROM {TABLE} LIMIT 1")).first():
        raise RuntimeError("Retain invoice document history before downgrading Finance")
    op.drop_table(TABLE)
