"""Store draft employee expenses and their import receipts."""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

EXPENSE = "erp_finance__employee_expense"
SOURCE = "erp_finance__employee_expense_source"


def upgrade():
    op.create_table(
        EXPENSE,
        sa.Column("uid", sa.Uuid(), primary_key=True),
        sa.Column("operating_company_uid", sa.Uuid(), nullable=False),
        sa.Column("company_name", sa.String(200), nullable=False),
        sa.Column("supplier_name", sa.String(511)),
        sa.Column("supplier_uid", sa.Uuid()),
        sa.Column("supplier_reference", sa.String(255)),
        sa.Column("printed_buyer", sa.String(511)),
        sa.Column("person_uid", sa.Uuid()),
        sa.Column("employee_uid", sa.Uuid()),
        sa.Column("person_name", sa.String(511)),
        sa.Column("document_date", sa.Date()),
        sa.Column("currency_code", sa.String(3)),
        sa.Column("total", sa.String(64)),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("original_document", sa.JSON(), nullable=False),
        sa.Column("document_key", sa.String(64), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("state = 'draft'", name="ck_finance_expense_draft"),
        sa.CheckConstraint("version > 0", name="ck_finance_expense_version"),
        sa.CheckConstraint(
            "employee_uid IS NULL OR person_uid IS NOT NULL", name="ck_finance_expense_employee"
        ),
        sa.UniqueConstraint(
            "operating_company_uid", "document_key", name="uq_finance_expense_document"
        ),
    )
    op.create_table(
        SOURCE,
        sa.Column("uid", sa.Uuid(), primary_key=True),
        sa.Column("expense_uid", sa.Uuid(), nullable=False),
        sa.Column("actor_uid", sa.Uuid(), nullable=False),
        sa.Column("source_key", sa.String(64), nullable=False),
        sa.ForeignKeyConstraint(["expense_uid"], [f"{EXPENSE}.uid"], ondelete="RESTRICT"),
    )
    op.create_index("ix_erp_finance__employee_expense_source_expense_uid", SOURCE, ["expense_uid"])


def downgrade():
    if op.get_bind().execute(sa.text(f"SELECT 1 FROM {EXPENSE} LIMIT 1")).first():
        raise RuntimeError("Retain employee expenses and their source receipts before downgrading")
    op.drop_table(SOURCE)
    op.drop_table(EXPENSE)
