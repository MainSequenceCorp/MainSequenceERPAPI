"""Retain the verified active API revision separately from the configuration site."""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "erp_user_preferences__connectordeployment",
        sa.Column("api_revision_uid", sa.Uuid()),
    )


def downgrade():
    raise RuntimeError("Preserve verified connector API revisions and admission history")
