"""Allow unverified employment starts without inferring employment dates."""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

TABLE = "erp_people__employee"
DATES = "ck_people_employee_dates"


def upgrade():
    with op.batch_alter_table(TABLE) as batch:
        batch.drop_constraint(DATES, type_="check")
        batch.alter_column("start_date", existing_type=sa.Date(), nullable=True)
        batch.create_check_constraint(
            DATES, "end_date IS NULL OR (start_date IS NOT NULL AND end_date >= start_date)"
        )


def downgrade():
    employees = sa.table(TABLE, sa.column("start_date", sa.Date()))
    unknown = sa.select(employees.c.start_date).where(employees.c.start_date.is_(None)).limit(1)
    if op.get_bind().execute(unknown).first() is not None:
        raise RuntimeError("Verify all unknown employment start dates before downgrading People.")
    with op.batch_alter_table(TABLE) as batch:
        batch.drop_constraint(DATES, type_="check")
        batch.alter_column("start_date", existing_type=sa.Date(), nullable=False)
        batch.create_check_constraint(DATES, "end_date IS NULL OR end_date >= start_date")
