"""Add CRM-owned admission fences for external Connector grants."""

import sqlalchemy as sa
from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "mainsequence_crm__connector_grant_fence",
        sa.Column("uid", sa.Uuid(), primary_key=True),
        sa.Column("scope_uid", sa.Uuid(), nullable=False),
        sa.Column("installation_uid", sa.Uuid(), nullable=False),
        sa.Column("binding", sa.String(128), nullable=False),
        sa.Column("connection_uid", sa.Uuid(), nullable=False),
        sa.Column("actor_uid", sa.Uuid(), nullable=False),
        sa.Column("account_key", sa.String(64), nullable=False),
        sa.Column("generation", sa.BigInteger(), nullable=False),
        sa.Column("state", sa.String(6), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "scope_uid", "installation_uid", "binding", "connection_uid",
            name="uq_crm_connector_grant_scope",
        ),
        sa.CheckConstraint("generation > 0", name="ck_crm_connector_grant_generation"),
        sa.CheckConstraint("state IN ('open', 'closed')", name="ck_crm_connector_grant_state"),
    )


def downgrade():
    if op.get_bind().execute(
        sa.text("SELECT count(*) FROM mainsequence_crm__connector_grant_fence")
    ).scalar():
        raise RuntimeError("Keep the closed-generation history for established connector grants")
    op.drop_table("mainsequence_crm__connector_grant_fence")
