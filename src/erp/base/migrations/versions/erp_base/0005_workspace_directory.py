"""Persist Workspace directory enrollment, source links, and operation results."""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

ENROLLMENT = "erp_base__workspace_directory_enrollment"
USER = "erp_base__workspace_directory_user"
OPERATION = "erp_base__workspace_directory_operation"


def upgrade():
    op.create_table(
        ENROLLMENT,
        sa.Column("uid", sa.Uuid(), primary_key=True),
        sa.Column("environment_uid", sa.Uuid(), nullable=False),
        sa.Column("installation_uid", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.String(128), nullable=False),
        sa.Column("actor_uid", sa.Uuid(), nullable=False),
        sa.Column("binding_generation", sa.BigInteger(), nullable=False),
        sa.Column("enrollment_revision", sa.Uuid(), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column(
            "operating_company_uid",
            sa.Uuid(),
            sa.ForeignKey("erp_base__operatingcompany.uid", ondelete="RESTRICT"),
        ),
        sa.Column("org_unit_path", sa.String(1024)),
        sa.UniqueConstraint(
            "environment_uid",
            "installation_uid",
            "customer_id",
            name="uq_base_workspace_enrollment",
        ),
        sa.CheckConstraint("version > 0", name="ck_base_workspace_enrollment_version"),
    )
    op.create_table(
        USER,
        sa.Column("uid", sa.Uuid(), primary_key=True),
        sa.Column("environment_uid", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.String(128), nullable=False),
        sa.Column("user_id", sa.String(128), nullable=False),
        sa.Column(
            "person_uid", sa.Uuid(), sa.ForeignKey("erp_base__party.uid", ondelete="RESTRICT")
        ),
        sa.Column("source_state", sa.String(8), nullable=False),
        sa.Column("org_unit_path", sa.String(1024)),
        sa.Column("observation_revision", sa.BigInteger(), nullable=False),
        sa.UniqueConstraint(
            "environment_uid", "customer_id", "user_id", name="uq_base_workspace_directory_user"
        ),
        sa.CheckConstraint(
            "observation_revision > 0", name="ck_base_workspace_observation_revision"
        ),
        sa.CheckConstraint(
            "source_state IN ('active', 'inactive')", name="ck_base_workspace_user_state"
        ),
        sa.CheckConstraint(
            "source_state <> 'active' OR person_uid IS NOT NULL",
            name="ck_base_workspace_active_person",
        ),
    )
    op.create_table(
        OPERATION,
        sa.Column("uid", sa.Uuid(), primary_key=True),
        sa.Column(
            "enrollment_uid",
            sa.Uuid(),
            sa.ForeignKey(f"{ENROLLMENT}.uid", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "source_link_uid",
            sa.Uuid(),
            sa.ForeignKey(f"{USER}.uid", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("request_digest", sa.String(64), nullable=False),
        sa.Column("result", sa.JSON(), nullable=False),
    )


def downgrade():
    op.drop_table(OPERATION)
    op.drop_table(USER)
    op.drop_table(ENROLLMENT)
