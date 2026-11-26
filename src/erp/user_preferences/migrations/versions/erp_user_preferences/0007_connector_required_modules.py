"""Record the ERP modules required by each connector deployment."""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

DEPLOYMENTS = "erp_user_preferences__connectordeployment"


def upgrade():
    op.add_column(DEPLOYMENTS, sa.Column("required_module_keys", sa.JSON(none_as_null=True)))


def downgrade():
    raise RuntimeError("ERP preserves published connector module requirements")
