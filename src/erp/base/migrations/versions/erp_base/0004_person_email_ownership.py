"""Backfill normalized email ownership across People, including archived People."""

from itertools import islice

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

TABLE = "erp_base__person_email"


def upgrade():
    connection = op.get_bind()
    if connection.dialect.name == "postgresql":
        op.execute("LOCK TABLE erp_base__party IN SHARE ROW EXCLUSIVE MODE")
    party = sa.table(
        "erp_base__party",
        sa.column("uid", sa.Uuid()),
        sa.column("kind", sa.String()),
        sa.column("emails", sa.JSON()),
    )
    owners = {}
    collisions = set()
    with connection.execute(
        sa.select(party.c.uid, party.c.emails).where(party.c.kind == "person")
    ) as people:
        for uid, emails in people:
            for address in emails:
                # Preserve revision 0004's backfill semantics in the migration history.
                key = address.strip().casefold()
                if owners.setdefault(key, uid) != uid:
                    collisions.add(key)
    if collisions:
        raise RuntimeError(
            f"{len(collisions)} normalized Person email address(es) have multiple owners. "
            "Run the Base person_emails report and resolve each collision before retrying."
        )

    claims = op.create_table(
        TABLE,
        sa.Column("email_key", sa.String(1024), primary_key=True),
        sa.Column(
            "party_uid",
            sa.Uuid(),
            sa.ForeignKey("erp_base__party.uid", ondelete="CASCADE"),
            nullable=False,
        ),
    )
    op.create_index("ix_base_person_email_party", TABLE, ["party_uid"])
    owner_rows = iter(owners.items())
    while batch := list(islice(owner_rows, 500)):
        connection.execute(
            claims.insert(),
            [{"email_key": key, "party_uid": uid} for key, uid in batch],
        )


def downgrade():
    op.drop_table(TABLE)
