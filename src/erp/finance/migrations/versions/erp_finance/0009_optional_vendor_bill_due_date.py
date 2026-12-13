"""Allow a vendor bill to retain an unknown due date."""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

INVOICE = "erp_finance__invoice"
CUSTOMER_DUE_DATE = "ck_finance_invoice_customer_due_date"


def upgrade():
    with op.batch_alter_table(INVOICE) as batch:
        batch.alter_column("due_date", existing_type=sa.Date(), nullable=True)
        batch.create_check_constraint(CUSTOMER_DUE_DATE, "kind = 'vendor' OR due_date IS NOT NULL")


def downgrade():
    invoices = sa.table(INVOICE, sa.column("due_date", sa.Date()))
    if op.get_bind().execute(
        sa.select(sa.literal(1)).select_from(invoices).where(invoices.c.due_date.is_(None)).limit(1)
    ).first():
        raise RuntimeError("Vendor bills with no due date must keep their original terms")
    with op.batch_alter_table(INVOICE) as batch:
        batch.drop_constraint(CUSTOMER_DUE_DATE, type_="check")
        batch.alter_column("due_date", existing_type=sa.Date(), nullable=False)
