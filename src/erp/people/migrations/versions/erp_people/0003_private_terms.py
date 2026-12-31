"""Add restricted history without backfilling Employee data."""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None
TABLE = "erp_people__private_revision"


def upgrade():
    op.create_table(
        TABLE,
        sa.Column("environment_uid", sa.Uuid(), nullable=False),
        sa.Column("company_uid", sa.Uuid(), nullable=False),
        sa.Column(
            "employee_uid", sa.Uuid(), sa.ForeignKey("erp_people__employee.uid"), nullable=False
        ),
        sa.Column("subject_uid", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("actor_uid", sa.Uuid(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("request_digest", sa.String(64), nullable=False),
        sa.Column("decision", sa.JSON(), nullable=False),
        sa.Column("uid", sa.Uuid(), primary_key=True),
        sa.UniqueConstraint(
            "environment_uid", "kind", "subject_uid", "version", name="uq_people_private_version"
        ),
        sa.CheckConstraint("version > 0", name="ck_people_private_version"),
    )
    op.create_index("ix_erp_people__private_revision_employee_uid", TABLE, ["employee_uid"])


def downgrade():
    if (
        op.get_bind()
        .execute(sa.select(sa.literal(1)).select_from(sa.table(TABLE)).limit(1))
        .first()
    ):
        raise RuntimeError("Preserve private employment history before downgrade")
    op.drop_table(TABLE)
