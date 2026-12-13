"""Keep employee expense funding, movement claims and reversal history."""

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("erp_finance__employee_expense") as batch:
        batch.drop_constraint("ck_finance_expense_draft", type_="check")
        batch.add_column(sa.Column("settlement", sa.JSON()))
        batch.create_check_constraint(
            "ck_finance_expense_state",
            "state IN ('draft','reimbursable','partial','settled')",
        )


def downgrade():
    raise RuntimeError("Preserve expense settlement receipts and reversal history")
