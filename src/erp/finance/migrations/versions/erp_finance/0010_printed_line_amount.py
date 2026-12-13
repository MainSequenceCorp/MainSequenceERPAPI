"""Retain printed line amounts without synthesizing prices or quantities."""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

TABLE = "erp_finance__invoice_line"
CHECK = "ck_finance_invoice_line_basis"


def upgrade():
    with op.batch_alter_table(TABLE) as batch:
        batch.add_column(sa.Column("line_amount", sa.String(32)))
        batch.add_column(sa.Column("amount_basis", sa.String(5)))
        batch.alter_column("quantity", existing_type=sa.String(32), nullable=True)
        batch.alter_column("unit_price", existing_type=sa.String(32), nullable=True)
        batch.create_check_constraint(CHECK, "(line_amount IS NULL AND amount_basis IS NULL AND quantity IS NOT NULL AND unit_price IS NOT NULL) OR (line_amount IS NOT NULL AND amount_basis IS NOT NULL AND amount_basis IN ('net', 'gross') AND unit_price IS NULL)")


def downgrade():
    lines = sa.table(TABLE, sa.column("line_amount"))
    if op.get_bind().execute(
        sa.select(lines.c.line_amount).where(lines.c.line_amount.is_not(None)).limit(1)
    ).first():
        raise RuntimeError("Cannot discard printed bill amounts")
    with op.batch_alter_table(TABLE) as batch:
        batch.drop_constraint(CHECK, type_="check")
        batch.alter_column("quantity", existing_type=sa.String(32), nullable=False)
        batch.alter_column("unit_price", existing_type=sa.String(32), nullable=False)
        batch.drop_column("line_amount")
        batch.drop_column("amount_basis")
