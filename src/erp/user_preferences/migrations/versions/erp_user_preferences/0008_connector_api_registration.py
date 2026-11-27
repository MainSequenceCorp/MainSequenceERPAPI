"""Record the verified connector API alongside its configuration site."""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

DEPLOYMENTS = "erp_user_preferences__connectordeployment"


def upgrade():
    op.add_column(DEPLOYMENTS, sa.Column("api_release_uid", sa.Uuid()))
    op.add_column(DEPLOYMENTS, sa.Column("api_workload_uid", sa.Uuid()))
    op.add_column(DEPLOYMENTS, sa.Column("api_generation", sa.BigInteger()))


def downgrade():
    raise RuntimeError("ERP preserves the registered connector API identity")
