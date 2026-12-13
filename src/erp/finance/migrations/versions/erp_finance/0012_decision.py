"""Retain versioned finance decisions without rewriting prior evidence."""

import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "erp_finance__decision",
        sa.Column("uid", sa.Uuid(), primary_key=True),
        sa.Column("environment_uid", sa.Uuid(), nullable=False),
        sa.Column("subject_uid", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("actor_uid", sa.Uuid(), nullable=False),
        sa.Column("request_digest", sa.String(64), nullable=False),
        sa.Column("decision", sa.JSON(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "environment_uid", "kind", "subject_uid", "version", name="uq_finance_decision_version"
        ),
        sa.CheckConstraint("version > 0", name="ck_finance_decision_version"),
    )


def downgrade():
    raise RuntimeError("Retain approval history and evidence on rollback")
