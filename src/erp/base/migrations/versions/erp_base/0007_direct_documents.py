"""Private direct original references and durable extraction coordination."""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "erp_base__document",
        sa.Column("uid", sa.Uuid(), primary_key=True),
        sa.Column("environment_uid", sa.Uuid(), nullable=False),
        sa.Column(
            "operating_company_uid",
            sa.Uuid(),
            sa.ForeignKey("erp_base__operatingcompany.uid", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("actor_uid", sa.Uuid(), nullable=False),
        sa.Column("number", sa.BigInteger(), nullable=False),
        sa.Column("head_revision", sa.BigInteger(), nullable=False),
        sa.UniqueConstraint(
            "environment_uid", "operating_company_uid", "number", name="uq_base_document_number"
        ),
        sa.CheckConstraint("number > 0 AND head_revision > 0", name="ck_base_document_head"),
    )
    op.create_table(
        "erp_base__document_revision",
        sa.Column("uid", sa.Uuid(), primary_key=True),
        sa.Column(
            "document_uid",
            sa.Uuid(),
            sa.ForeignKey("erp_base__document.uid", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("revision", sa.BigInteger(), nullable=False),
        sa.Column("request_uid", sa.Uuid(), nullable=False),
        sa.Column("request_digest", sa.String(64), nullable=False),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("original_uid", sa.Uuid(), nullable=False),
        sa.Column("content_sha256", sa.String(64), nullable=False),
        sa.Column("media_type", sa.String(32), nullable=False),
        sa.Column("byte_length", sa.BigInteger(), nullable=False),
        sa.Column("page_count", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("document_uid", "revision", name="uq_base_document_revision"),
        sa.CheckConstraint(
            "revision > 0 AND byte_length > 0 AND page_count > 0", name="ck_base_document_original"
        ),
        sa.CheckConstraint("source IN ('upload','artifact')", name="ck_base_document_source"),
    )
    op.create_table(
        "erp_base__document_outbox",
        sa.Column(
            "revision_uid",
            sa.Uuid(),
            sa.ForeignKey("erp_base__document_revision.uid", ondelete="RESTRICT"),
            primary_key=True,
        ),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("installation_uid", sa.Uuid(), nullable=False),
        sa.Column("binding_digest", sa.String(64), nullable=False),
        sa.Column("retry_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("remote_document_uid", sa.Uuid(), nullable=True),
        sa.Column("remote_version_uid", sa.Uuid(), nullable=True),
        sa.Column("batch_uid", sa.Uuid(), nullable=True),
        sa.Column("run_uid", sa.Uuid(), nullable=True),
        sa.Column("result_uid", sa.Uuid(), nullable=True),
        sa.CheckConstraint("version > 0", name="ck_base_document_fence"),
        sa.CheckConstraint(
            "status IN ('queued','processing','retry','succeeded','review','duplicate','failed')",
            name="ck_base_document_status",
        ),
    )


def downgrade():
    raise RuntimeError("Preserve private document references and pending operations")
