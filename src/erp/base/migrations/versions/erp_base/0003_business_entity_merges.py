"""Keep alternate names and resolve references after a Directory merge."""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

TABLE = "erp_base__party_merge"


def upgrade():
    op.create_table(
        TABLE,
        sa.Column("source_uid", sa.Uuid(), nullable=False),
        sa.Column("target_uid", sa.Uuid(), nullable=False),
        sa.Column("canonical_uid", sa.Uuid(), nullable=False),
        sa.Column("previous_name", sa.String(511), nullable=False),
        sa.PrimaryKeyConstraint("source_uid"),
        sa.ForeignKeyConstraint(["source_uid"], ["erp_base__party.uid"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["target_uid"], ["erp_base__party.uid"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["canonical_uid"], ["erp_base__party.uid"], ondelete="RESTRICT"),
        sa.CheckConstraint(
            "source_uid != target_uid AND source_uid != canonical_uid",
            name="ck_base_party_merge_distinct",
        ),
    )
    op.create_index("ix_base_party_merge_canonical", TABLE, ["canonical_uid"])


def downgrade():
    if op.get_bind().execute(sa.text("SELECT 1 FROM erp_base__party_merge LIMIT 1")).first():
        raise RuntimeError("Directory merges must remain available for existing references")
    op.drop_index("ix_base_party_merge_canonical", table_name=TABLE)
    op.drop_table(TABLE)
