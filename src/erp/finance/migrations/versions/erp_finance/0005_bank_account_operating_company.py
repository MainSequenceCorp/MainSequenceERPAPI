"""Enforce the Finance bank account's existing operating company reference."""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

TABLE = "erp_finance__bank_account"
CONSTRAINT = "fk_finance_bank_account_company"


def upgrade():
    with op.batch_alter_table(TABLE) as batch:
        batch.create_foreign_key(
            CONSTRAINT, "erp_base__operatingcompany", ["company_uid"], ["uid"], ondelete="RESTRICT"
        )


def downgrade():
    with op.batch_alter_table(TABLE) as batch:
        batch.drop_constraint(CONSTRAINT, type_="foreignkey")
