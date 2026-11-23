"""Persist deployment-owned connector catalog entries and ERP approvals."""

from uuid import UUID

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

INSTALLATIONS = "erp_user_preferences__connectorinstallation"
DEPLOYMENTS = "erp_user_preferences__connectordeployment"
CHANGES = "erp_user_preferences__connectorcatalogchange"
REGISTRIES = "erp_user_preferences__connectorregistryrevision"
ACTIVATION = "erp_user_preferences__environmentmoduleactivation"


def upgrade():
    installations = op.create_table(
        INSTALLATIONS,
        sa.Column("uid", sa.Uuid(), primary_key=True),
        sa.Column("environment_uid", sa.Uuid(), nullable=False),
        sa.Column("connector_key", sa.String(48), nullable=False),
        sa.Column("repository_branch_uid", sa.Uuid()),
        sa.Column("publisher_workload_uids", sa.JSON(), nullable=False),
        sa.Column("site_resource_name", sa.String(160)),
        sa.Column("approved_site_release_uid", sa.Uuid()),
        sa.Column("approved_mcp_resource_release_uid", sa.Uuid()),
        sa.Column("approved_agent_uid", sa.Uuid()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.UniqueConstraint("environment_uid", "connector_key", name="uq_erp_connector_installation"),
        sa.CheckConstraint("version > 0", name="ck_erp_connector_installation_version"),
    )
    op.create_table(
        DEPLOYMENTS,
        sa.Column("installation_uid", sa.Uuid(), sa.ForeignKey(f"{INSTALLATIONS}.uid"), primary_key=True),
        sa.Column("environment_uid", sa.Uuid(), nullable=False),
        sa.Column("site_release_uid", sa.Uuid(), nullable=False),
        sa.Column("site_revision_uid", sa.Uuid(), nullable=False),
        sa.Column("site_origin", sa.String(2048), nullable=False),
        sa.Column("mcp_resource_release_uid", sa.Uuid()),
        sa.Column("agent_uid", sa.Uuid()),
        sa.Column("registered_by_workload_uid", sa.Uuid(), nullable=False),
        sa.Column("registered_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.CheckConstraint("version > 0", name="ck_erp_connector_deployment_version"),
    )
    op.create_table(
        CHANGES,
        sa.Column("uid", sa.Uuid(), primary_key=True),
        sa.Column("installation_uid", sa.Uuid(), sa.ForeignKey(f"{INSTALLATIONS}.uid"), nullable=False),
        sa.Column("environment_uid", sa.Uuid(), nullable=False),
        sa.Column("actor_uid", sa.Uuid(), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.UniqueConstraint("installation_uid", "version", name="uq_erp_connector_change_version"),
        sa.CheckConstraint("version > 0", name="ck_erp_connector_change_version"),
    )
    _import_active_installations(installations)


def _import_active_installations(installations):
    registry = sa.table(
        REGISTRIES,
        sa.column("environment_uid", sa.Uuid()),
        sa.column("revision", sa.BigInteger()),
        sa.column("published_at", sa.DateTime(timezone=True)),
        sa.column("bindings", sa.JSON()),
    )
    activation = sa.table(
        ACTIVATION,
        sa.column("environment_uid", sa.Uuid()),
        sa.column("connector_registry_revision", sa.BigInteger()),
    )
    connection = op.get_bind()
    active = connection.execute(
        sa.select(registry.c.environment_uid, registry.c.published_at, registry.c.bindings)
        .join(
            activation,
            (registry.c.environment_uid == activation.c.environment_uid)
            & (registry.c.revision == activation.c.connector_registry_revision),
        )
    ).mappings()
    for snapshot in active:
        by_key = {}
        for binding in snapshot["bindings"]:
            key = binding["connector_key"]
            site = binding.get("frontend_release_uid")
            values = {
                "uid": UUID(binding["installation_uid"]),
                "environment_uid": snapshot["environment_uid"],
                "connector_key": key,
                "publisher_workload_uids": [],
                "approved_site_release_uid": UUID(site) if site else None,
                "updated_at": snapshot["published_at"],
                "version": 1,
            }
            if key in by_key and by_key[key] != values:
                raise ValueError(f"Legacy connector {key!r} has inconsistent installation or site approval")
            by_key[key] = values
        if by_key:
            connection.execute(installations.insert(), list(by_key.values()))


def downgrade():
    raise RuntimeError("ERP preserves connector installation and approval audit")
