"""Initialize collaboration in its MetaTables namespace."""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "ns0001"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""

    op.create_table(
        "audit_event",
        sa.Column("context", sa.JSON(), nullable=False),
        sa.Column("resource", sa.String(length=24), nullable=False),
        sa.Column("record_uid", sa.Uuid(), nullable=False),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("actor_uid", sa.Uuid(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("fields", sa.JSON(), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.PrimaryKeyConstraint("uid"),
        schema="erp_collaboration",
    )
    with op.batch_alter_table("audit_event", schema="erp_collaboration") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_collaboration_audit_event_record_uid"), ["record_uid"], unique=False
        )

    op.create_table(
        "discussion",
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("description", sa.String(length=2000), nullable=False),
        sa.Column("scope", sa.String(length=16), nullable=False),
        sa.Column("project_uid", sa.Uuid(), nullable=True),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("message_sequence", sa.BigInteger(), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=False),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "(scope='shared' AND project_uid IS NULL) OR (scope='project' AND project_uid IS NOT NULL)",
            name="ck_collaboration_discussion_scope",
        ),
        sa.CheckConstraint(
            "state IN ('open','closed','archived')", name="ck_collaboration_discussion_state"
        ),
        sa.CheckConstraint(
            "version >= 1 AND message_sequence >= 0", name="ck_collaboration_discussion_counters"
        ),
        sa.PrimaryKeyConstraint("uid"),
        schema="erp_collaboration",
    )
    with op.batch_alter_table("discussion", schema="erp_collaboration") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_collaboration_discussion_project_uid"), ["project_uid"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_erp_collaboration_discussion_scope"), ["scope"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_erp_collaboration_discussion_state"), ["state"], unique=False
        )

    op.create_table(
        "message",
        sa.Column("author_name", sa.String(length=511), nullable=False),
        sa.Column("discussion_uid", sa.Uuid(), nullable=False),
        sa.Column("sequence", sa.BigInteger(), nullable=False),
        sa.Column("body", sa.String(length=8000), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("retraction_reason", sa.String(length=1000), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=False),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "state IN ('active','retracted')", name="ck_collaboration_message_state"
        ),
        sa.CheckConstraint(
            "version >= 1 AND sequence >= 1", name="ck_collaboration_message_counters"
        ),
        sa.ForeignKeyConstraint(
            ["discussion_uid"], ["erp_collaboration.discussion.uid"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("discussion_uid", "sequence", name="uq_collaboration_message_sequence"),
        schema="erp_collaboration",
    )
    with op.batch_alter_table("message", schema="erp_collaboration") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_collaboration_message_discussion_uid"),
            ["discussion_uid"],
            unique=False,
        )

    op.create_table(
        "message_revision",
        sa.Column("actor_name", sa.String(length=511), nullable=False),
        sa.Column("message_uid", sa.Uuid(), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("body", sa.String(length=8000), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("reason", sa.String(length=1000), nullable=False),
        sa.Column("actor_uid", sa.Uuid(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.CheckConstraint("version >= 1", name="ck_collaboration_revision_version"),
        sa.ForeignKeyConstraint(
            ["message_uid"], ["erp_collaboration.message.uid"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("message_uid", "version", name="uq_collaboration_message_revision"),
        schema="erp_collaboration",
    )
    with op.batch_alter_table("message_revision", schema="erp_collaboration") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_collaboration_message_revision_message_uid"),
            ["message_uid"],
            unique=False,
        )


def downgrade() -> None:
    """Downgrade schema."""

    with op.batch_alter_table("message_revision", schema="erp_collaboration") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_collaboration_message_revision_message_uid"))

    op.drop_table("message_revision", schema="erp_collaboration")
    with op.batch_alter_table("message", schema="erp_collaboration") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_collaboration_message_discussion_uid"))

    op.drop_table("message", schema="erp_collaboration")
    with op.batch_alter_table("discussion", schema="erp_collaboration") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_collaboration_discussion_state"))
        batch_op.drop_index(batch_op.f("ix_erp_collaboration_discussion_scope"))
        batch_op.drop_index(batch_op.f("ix_erp_collaboration_discussion_project_uid"))

    op.drop_table("discussion", schema="erp_collaboration")
    with op.batch_alter_table("audit_event", schema="erp_collaboration") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_collaboration_audit_event_record_uid"))

    op.drop_table("audit_event", schema="erp_collaboration")
