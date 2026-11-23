"""Store a single connector activation decision and preserve existing enablement."""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

INSTALLATIONS = "erp_user_preferences__connectorinstallation"
CHANGES = "erp_user_preferences__connectorcatalogchange"
REGISTRIES = "erp_user_preferences__connectorregistryrevision"
POLICY = "erp_user_preferences__environmentmoduleactivation"


def upgrade():
    op.add_column(INSTALLATIONS, sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column(CHANGES, sa.Column("request_uid", sa.Uuid()))
    op.create_index("uq_erp_connector_activation_request", CHANGES, ["environment_uid", "request_uid"], unique=True)

    installations = sa.table(
        INSTALLATIONS,
        sa.column("uid", sa.Uuid()), sa.column("environment_uid", sa.Uuid()),
        sa.column("connector_key", sa.String()), sa.column("approved_site_release_uid", sa.Uuid()),
        sa.column("enabled", sa.Boolean()),
    )
    registry = sa.table(
        REGISTRIES, sa.column("environment_uid", sa.Uuid()), sa.column("revision", sa.BigInteger()),
        sa.column("bindings", sa.JSON()),
    )
    policy = sa.table(
        POLICY, sa.column("environment_uid", sa.Uuid()), sa.column("connector_registry_revision", sa.BigInteger()),
        sa.column("active_integration_keys", sa.JSON()),
    )
    connection = op.get_bind()
    snapshots = {
        row.environment_uid: (row.bindings or [], frozenset(row.active_integration_keys))
        for row in connection.execute(
            sa.select(policy.c.environment_uid, policy.c.active_integration_keys, registry.c.bindings)
            .outerjoin(registry, sa.and_(
                registry.c.environment_uid == policy.c.environment_uid,
                registry.c.revision == policy.c.connector_registry_revision,
            ))
        )
    }
    for installation in connection.execute(sa.select(installations)):
        bindings, active = snapshots.get(installation.environment_uid, ([], frozenset()))
        keys = {binding["key"] for binding in bindings if binding["connector_key"] == installation.connector_key}
        enabled = bool(keys & active) if keys else installation.approved_site_release_uid is not None
        if enabled:
            connection.execute(installations.update().where(installations.c.uid == installation.uid).values(enabled=True))


def downgrade():
    raise RuntimeError("ERP preserves connector activation and its audit")
