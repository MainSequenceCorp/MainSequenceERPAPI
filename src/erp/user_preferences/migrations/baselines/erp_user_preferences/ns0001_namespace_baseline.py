"""Initialize user preferences in its MetaTables namespace."""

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
        "module_admission_lock",
        sa.Column("environment_uid", sa.Uuid(), nullable=False),
        sa.Column("lock_marker", sa.BigInteger(), nullable=False),
        sa.PrimaryKeyConstraint("environment_uid"),
        schema="erp_module_admission",
    )
    op.create_table(
        "connector_registry_revision",
        sa.Column("environment_uid", sa.Uuid(), nullable=False),
        sa.Column("revision", sa.BigInteger(), nullable=False),
        sa.Column("published_by_uid", sa.Uuid(), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("document_yaml", sa.Text(), nullable=False),
        sa.Column("bindings", sa.JSON(), nullable=False),
        sa.CheckConstraint("revision > 0", name="ck_erp_registry_revision"),
        sa.PrimaryKeyConstraint("environment_uid", "revision"),
        schema="erp_module_policy",
    )
    op.create_table(
        "environment_module_activation",
        sa.Column("environment_uid", sa.Uuid(), nullable=False),
        sa.Column("active_module_keys", sa.JSON(), nullable=False),
        sa.Column(
            "active_integration_keys", sa.JSON(), server_default=sa.text("'[]'"), nullable=False
        ),
        sa.Column(
            "connector_registry_revision",
            sa.BigInteger(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("actor_uid", sa.Uuid(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.CheckConstraint("version > 0", name="ck_erp_activation_version"),
        sa.PrimaryKeyConstraint("environment_uid"),
        schema="erp_module_policy",
    )
    op.create_table(
        "connector_installation",
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("connector_key", sa.String(length=48), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("(false)"), nullable=False),
        sa.Column("repository_branch_uid", sa.Uuid(), nullable=True),
        sa.Column("publisher_workload_uids", sa.JSON(), nullable=False),
        sa.Column("site_resource_name", sa.String(length=160), nullable=True),
        sa.Column("approved_site_release_uid", sa.Uuid(), nullable=True),
        sa.Column("approved_mcp_resource_release_uid", sa.Uuid(), nullable=True),
        sa.Column("approved_agent_uid", sa.Uuid(), nullable=True),
        sa.Column("environment_uid", sa.Uuid(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.CheckConstraint("version > 0", name="ck_erp_connector_installation_version"),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint(
            "environment_uid", "connector_key", name="uq_erp_connector_installation"
        ),
        schema="erp_user_preferences",
    )
    op.create_table(
        "intake_receipt",
        sa.Column("uid", sa.String(length=64), nullable=False),
        sa.Column("installation_uid", sa.Uuid(), nullable=False),
        sa.Column("binding_key", sa.String(length=128), nullable=False),
        sa.Column("generation", sa.BigInteger(), nullable=False),
        sa.Column("actor_uid", sa.Uuid(), nullable=False),
        sa.Column("reference", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("evidence", sa.JSON(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("environment_uid", sa.Uuid(), nullable=False),
        sa.PrimaryKeyConstraint("uid"),
        schema="erp_user_preferences",
    )
    op.create_table(
        "integration_activation_change",
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("request_uid", sa.Uuid(), nullable=False),
        sa.Column("actor_uid", sa.Uuid(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("integration_key", sa.String(length=128), nullable=False),
        sa.Column("previous_active", sa.Boolean(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("environment_uid", sa.Uuid(), nullable=False),
        sa.CheckConstraint("version > 0", name="ck_erp_integration_activation_change_version"),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint(
            "environment_uid", "request_uid", name="uq_erp_integration_activation_scope_request"
        ),
        schema="erp_user_preferences",
    )
    op.create_table(
        "module_activation_change",
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("request_uid", sa.Uuid(), nullable=False),
        sa.Column("actor_uid", sa.Uuid(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("previous_module_keys", sa.JSON(), nullable=False),
        sa.Column("active_module_keys", sa.JSON(), nullable=False),
        sa.Column("environment_uid", sa.Uuid(), nullable=False),
        sa.CheckConstraint("version > 0", name="ck_erp_activation_change_version"),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint(
            "environment_uid", "request_uid", name="uq_erp_activation_scope_request"
        ),
        schema="erp_user_preferences",
    )
    op.create_table(
        "user_preference",
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("person_uid", sa.Uuid(), nullable=False),
        sa.Column("hidden_module_keys", sa.JSON(), nullable=False),
        sa.Column("environment_uid", sa.Uuid(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.CheckConstraint("version > 0", name="ck_erp_preferences_version"),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint(
            "environment_uid", "person_uid", name="uq_erp_preferences_scope_person"
        ),
        schema="erp_user_preferences",
    )
    op.create_table(
        "connector_catalog_change",
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("installation_uid", sa.Uuid(), nullable=False),
        sa.Column("actor_uid", sa.Uuid(), nullable=False),
        sa.Column("request_uid", sa.Uuid(), nullable=True),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("kind", sa.String(length=24), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("environment_uid", sa.Uuid(), nullable=False),
        sa.CheckConstraint("version > 0", name="ck_erp_connector_change_version"),
        sa.ForeignKeyConstraint(
            ["installation_uid"],
            ["erp_user_preferences.connector_installation.uid"],
        ),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("installation_uid", "version", name="uq_erp_connector_change_version"),
        schema="erp_user_preferences",
    )
    with op.batch_alter_table(
        "connector_catalog_change", schema="erp_user_preferences"
    ) as batch_op:
        batch_op.create_index(
            "uq_erp_connector_activation_request", ["environment_uid", "request_uid"], unique=True
        )

    op.create_table(
        "connector_deployment",
        sa.Column("installation_uid", sa.Uuid(), nullable=False),
        sa.Column("site_release_uid", sa.Uuid(), nullable=False),
        sa.Column("site_revision_uid", sa.Uuid(), nullable=False),
        sa.Column("site_origin", sa.String(length=2048), nullable=False),
        sa.Column("api_release_uid", sa.Uuid(), nullable=True),
        sa.Column("api_workload_uid", sa.Uuid(), nullable=True),
        sa.Column("api_revision_uid", sa.Uuid(), nullable=True),
        sa.Column("api_generation", sa.BigInteger(), nullable=True),
        sa.Column("required_module_keys", sa.JSON(none_as_null=True), nullable=True),
        sa.Column("mcp_resource_release_uid", sa.Uuid(), nullable=True),
        sa.Column("agent_uid", sa.Uuid(), nullable=True),
        sa.Column("registered_by_workload_uid", sa.Uuid(), nullable=False),
        sa.Column("registered_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("environment_uid", sa.Uuid(), nullable=False),
        sa.CheckConstraint("version > 0", name="ck_erp_connector_deployment_version"),
        sa.ForeignKeyConstraint(
            ["installation_uid"],
            ["erp_user_preferences.connector_installation.uid"],
        ),
        sa.PrimaryKeyConstraint("installation_uid"),
        schema="erp_user_preferences",
    )


def downgrade() -> None:
    """Downgrade schema."""

    op.drop_table("connector_deployment", schema="erp_user_preferences")
    with op.batch_alter_table(
        "connector_catalog_change", schema="erp_user_preferences"
    ) as batch_op:
        batch_op.drop_index("uq_erp_connector_activation_request")

    op.drop_table("connector_catalog_change", schema="erp_user_preferences")
    op.drop_table("user_preference", schema="erp_user_preferences")
    op.drop_table("module_activation_change", schema="erp_user_preferences")
    op.drop_table("integration_activation_change", schema="erp_user_preferences")
    op.drop_table("intake_receipt", schema="erp_user_preferences")
    op.drop_table("connector_installation", schema="erp_user_preferences")
    op.drop_table("environment_module_activation", schema="erp_module_policy")
    op.drop_table("connector_registry_revision", schema="erp_module_policy")
    op.drop_table("module_admission_lock", schema="erp_module_admission")
