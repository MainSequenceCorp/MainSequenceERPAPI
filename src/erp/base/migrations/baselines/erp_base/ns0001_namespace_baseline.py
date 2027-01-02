"""Initialize base in its MetaTables namespace."""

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
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("resource", sa.String(length=40), nullable=False),
        sa.Column("record_uid", sa.Uuid(), nullable=False),
        sa.Column("action", sa.String(length=16), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("actor_uid", sa.Uuid(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("fields", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("uid"),
        schema="erp_base",
    )
    op.create_table(
        "country",
        sa.Column("code", sa.String(length=2), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=False),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("length(code) = 2 AND code = upper(code)", name="ck_base_country_code"),
        sa.CheckConstraint("length(trim(name)) > 0", name="ck_country_name"),
        sa.CheckConstraint("version > 0", name="ck_country_version"),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("code"),
        schema="erp_base",
    )
    op.create_table(
        "currency",
        sa.Column("code", sa.String(length=3), nullable=False),
        sa.Column("symbol", sa.String(length=12), nullable=False),
        sa.Column("minor_units", sa.BigInteger(), nullable=False),
        sa.Column("rounding", sa.String(length=12), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=False),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "rounding IN ('half_even', 'half_up')", name="ck_base_currency_rounding"
        ),
        sa.CheckConstraint("length(code) = 3 AND code = upper(code)", name="ck_base_currency_code"),
        sa.CheckConstraint("length(trim(name)) > 0", name="ck_currency_name"),
        sa.CheckConstraint("minor_units BETWEEN 0 AND 6", name="ck_base_currency_precision"),
        sa.CheckConstraint("version > 0", name="ck_currency_version"),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("code"),
        schema="erp_base",
    )
    op.create_table(
        "language",
        sa.Column("code", sa.String(length=35), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=False),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("length(trim(name)) > 0", name="ck_language_name"),
        sa.CheckConstraint("version > 0", name="ck_language_version"),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("code"),
        schema="erp_base",
    )
    op.create_table(
        "supplier_resolution",
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("environment_uid", sa.Uuid(), nullable=False),
        sa.Column("subject_uid", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("actor_uid", sa.Uuid(), nullable=False),
        sa.Column("request_digest", sa.String(length=64), nullable=False),
        sa.Column("decision", sa.JSON(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("version > 0", name="ck_base_decision_version"),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint(
            "environment_uid", "kind", "subject_uid", "version", name="uq_base_decision_version"
        ),
        schema="erp_base",
    )
    op.create_table(
        "party",
        sa.Column("name", sa.String(length=511), nullable=False),
        sa.Column("identity", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("consumers", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("provenance", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("emails", sa.JSON(), nullable=False),
        sa.Column("phones", sa.JSON(), nullable=False),
        sa.Column("language_uid", sa.Uuid(), nullable=True),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=False),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("kind IN ('person', 'organization')", name="ck_base_party_kind"),
        sa.CheckConstraint("length(trim(name)) > 0", name="ck_party_name"),
        sa.CheckConstraint("version > 0", name="ck_party_version"),
        sa.ForeignKeyConstraint(["language_uid"], ["erp_base.language.uid"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("uid"),
        schema="erp_base",
    )
    op.create_table(
        "preference",
        sa.Column("actor_uid", sa.Uuid(), nullable=False),
        sa.Column("language_uid", sa.Uuid(), nullable=True),
        sa.Column("timezone", sa.String(length=100), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=False),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("length(trim(name)) > 0", name="ck_preference_name"),
        sa.CheckConstraint("version > 0", name="ck_preference_version"),
        sa.ForeignKeyConstraint(["language_uid"], ["erp_base.language.uid"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("actor_uid"),
        schema="erp_base",
    )
    op.create_table(
        "subdivision",
        sa.Column("country_uid", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=12), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=False),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("length(trim(name)) > 0", name="ck_subdivision_name"),
        sa.CheckConstraint("version > 0", name="ck_subdivision_version"),
        sa.ForeignKeyConstraint(["country_uid"], ["erp_base.country.uid"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("code"),
        schema="erp_base",
    )
    op.create_table(
        "address",
        sa.Column("party_uid", sa.Uuid(), nullable=False),
        sa.Column("country_uid", sa.Uuid(), nullable=False),
        sa.Column("subdivision_uid", sa.Uuid(), nullable=True),
        sa.Column("street", sa.String(length=500), nullable=False),
        sa.Column("city", sa.String(length=150), nullable=False),
        sa.Column("postal_code", sa.String(length=30), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=False),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("length(trim(name)) > 0", name="ck_address_name"),
        sa.CheckConstraint("version > 0", name="ck_address_version"),
        sa.ForeignKeyConstraint(["country_uid"], ["erp_base.country.uid"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["party_uid"], ["erp_base.party.uid"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["subdivision_uid"], ["erp_base.subdivision.uid"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("uid"),
        schema="erp_base",
    )
    op.create_table(
        "affiliation",
        sa.Column("status", sa.String(length=10), nullable=False, server_default="unknown"),
        sa.Column("started_period", sa.String(length=10), nullable=True),
        sa.Column("ended_period", sa.String(length=10), nullable=True),
        sa.Column("job_title", sa.String(length=255), nullable=True),
        sa.Column("consumers", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("provenance", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("person_uid", sa.Uuid(), nullable=False),
        sa.Column("organization_uid", sa.Uuid(), nullable=False),
        sa.Column("role", sa.String(length=150), nullable=False),
        sa.Column("starts_on", sa.Date(), nullable=True),
        sa.Column("ends_on", sa.Date(), nullable=True),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=False),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "ends_on IS NULL OR starts_on IS NULL OR ends_on >= starts_on",
            name="ck_base_affiliation_dates",
        ),
        sa.CheckConstraint("length(trim(name)) > 0", name="ck_affiliation_name"),
        sa.CheckConstraint("person_uid != organization_uid", name="ck_base_affiliation_distinct"),
        sa.CheckConstraint("version > 0", name="ck_affiliation_version"),
        sa.ForeignKeyConstraint(["organization_uid"], ["erp_base.party.uid"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["person_uid"], ["erp_base.party.uid"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("uid"),
        schema="erp_base",
    )
    op.create_table(
        "operating_company",
        sa.Column("party_uid", sa.Uuid(), nullable=False),
        sa.Column("currency_uid", sa.Uuid(), nullable=False),
        sa.Column("parent_uid", sa.Uuid(), nullable=True),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=False),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("length(trim(name)) > 0", name="ck_operating_company_name"),
        sa.CheckConstraint("version > 0", name="ck_operating_company_version"),
        sa.ForeignKeyConstraint(["currency_uid"], ["erp_base.currency.uid"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["parent_uid"], ["erp_base.operating_company.uid"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["party_uid"], ["erp_base.party.uid"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("party_uid"),
        schema="erp_base",
    )
    op.create_table(
        "party_merge",
        sa.Column("source_uid", sa.Uuid(), nullable=False),
        sa.Column("target_uid", sa.Uuid(), nullable=False),
        sa.Column("canonical_uid", sa.Uuid(), nullable=False),
        sa.Column("previous_name", sa.String(length=511), nullable=False),
        sa.CheckConstraint(
            "source_uid != target_uid AND source_uid != canonical_uid",
            name="ck_base_party_merge_distinct",
        ),
        sa.ForeignKeyConstraint(["canonical_uid"], ["erp_base.party.uid"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["source_uid"], ["erp_base.party.uid"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["target_uid"], ["erp_base.party.uid"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("source_uid"),
        schema="erp_base",
    )
    with op.batch_alter_table("party_merge", schema="erp_base") as batch_op:
        batch_op.create_index("ix_base_party_merge_canonical", ["canonical_uid"], unique=False)
    op.create_table(
        "person_email",
        sa.Column("email_key", sa.String(length=1024), nullable=False),
        sa.Column("party_uid", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(["party_uid"], ["erp_base.party.uid"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("email_key"),
        schema="erp_base",
    )
    with op.batch_alter_table("person_email", schema="erp_base") as batch_op:
        batch_op.create_index("ix_base_person_email_party", ["party_uid"], unique=False)
    op.create_table(
        "workspace_directory_user",
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("environment_uid", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.String(length=128), nullable=False),
        sa.Column("user_id", sa.String(length=128), nullable=False),
        sa.Column("person_uid", sa.Uuid(), nullable=True),
        sa.Column("source_state", sa.String(length=8), nullable=False),
        sa.Column("org_unit_path", sa.String(length=1024), nullable=True),
        sa.Column("observation_revision", sa.BigInteger(), nullable=False),
        sa.CheckConstraint(
            "source_state <> 'active' OR person_uid IS NOT NULL",
            name="ck_base_workspace_active_person",
        ),
        sa.CheckConstraint(
            "source_state IN ('active', 'inactive')", name="ck_base_workspace_user_state"
        ),
        sa.CheckConstraint(
            "observation_revision > 0", name="ck_base_workspace_observation_revision"
        ),
        sa.ForeignKeyConstraint(["person_uid"], ["erp_base.party.uid"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint(
            "environment_uid", "customer_id", "user_id", name="uq_base_workspace_directory_user"
        ),
        schema="erp_base",
    )
    op.create_table(
        "document",
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("environment_uid", sa.Uuid(), nullable=False),
        sa.Column("operating_company_uid", sa.Uuid(), nullable=False),
        sa.Column("actor_uid", sa.Uuid(), nullable=False),
        sa.Column("number", sa.BigInteger(), nullable=False),
        sa.Column("head_revision", sa.BigInteger(), nullable=False),
        sa.CheckConstraint("number > 0 AND head_revision > 0", name="ck_base_document_head"),
        sa.ForeignKeyConstraint(
            ["operating_company_uid"], ["erp_base.operating_company.uid"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint(
            "environment_uid", "operating_company_uid", "number", name="uq_base_document_number"
        ),
        schema="erp_base",
    )
    op.create_table(
        "number_sequence",
        sa.Column("code", sa.String(length=60), nullable=False),
        sa.Column("operating_company_uid", sa.Uuid(), nullable=True),
        sa.Column("prefix", sa.String(length=30), nullable=False),
        sa.Column("padding", sa.BigInteger(), nullable=False),
        sa.Column("next_number", sa.BigInteger(), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=False),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("length(trim(name)) > 0", name="ck_number_sequence_name"),
        sa.CheckConstraint(
            "next_number > 0 AND next_number <= 999999999999999", name="ck_base_sequence_counter"
        ),
        sa.CheckConstraint("padding BETWEEN 1 AND 12", name="ck_base_sequence_padding"),
        sa.CheckConstraint("version > 0", name="ck_number_sequence_version"),
        sa.ForeignKeyConstraint(
            ["operating_company_uid"], ["erp_base.operating_company.uid"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("code"),
        schema="erp_base",
    )
    op.create_table(
        "settings",
        sa.Column("key", sa.String(length=12), nullable=False),
        sa.Column("language_uid", sa.Uuid(), nullable=True),
        sa.Column("currency_uid", sa.Uuid(), nullable=True),
        sa.Column("operating_company_uid", sa.Uuid(), nullable=True),
        sa.Column("timezone", sa.String(length=100), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=False),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("key = 'default'", name="ck_base_settings_singleton"),
        sa.CheckConstraint("length(trim(name)) > 0", name="ck_settings_name"),
        sa.CheckConstraint("version > 0", name="ck_settings_version"),
        sa.ForeignKeyConstraint(["currency_uid"], ["erp_base.currency.uid"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["language_uid"], ["erp_base.language.uid"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["operating_company_uid"], ["erp_base.operating_company.uid"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("key"),
        schema="erp_base",
    )
    op.create_table(
        "workspace_directory_enrollment",
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("environment_uid", sa.Uuid(), nullable=False),
        sa.Column("installation_uid", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.String(length=128), nullable=False),
        sa.Column("actor_uid", sa.Uuid(), nullable=False),
        sa.Column("binding_generation", sa.BigInteger(), nullable=False),
        sa.Column("enrollment_revision", sa.Uuid(), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("operating_company_uid", sa.Uuid(), nullable=True),
        sa.Column("org_unit_path", sa.String(length=1024), nullable=True),
        sa.CheckConstraint("version > 0", name="ck_base_workspace_enrollment_version"),
        sa.ForeignKeyConstraint(
            ["operating_company_uid"], ["erp_base.operating_company.uid"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint(
            "environment_uid",
            "installation_uid",
            "customer_id",
            name="uq_base_workspace_enrollment",
        ),
        schema="erp_base",
    )
    op.create_table(
        "allocation",
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("sequence_uid", sa.Uuid(), nullable=False),
        sa.Column("number", sa.BigInteger(), nullable=False),
        sa.Column("value", sa.String(length=60), nullable=False),
        sa.Column("actor_uid", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["sequence_uid"], ["erp_base.number_sequence.uid"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("sequence_uid", "number", name="uq_base_allocation_number"),
        schema="erp_base",
    )
    op.create_table(
        "document_revision",
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("document_uid", sa.Uuid(), nullable=False),
        sa.Column("revision", sa.BigInteger(), nullable=False),
        sa.Column("request_uid", sa.Uuid(), nullable=False),
        sa.Column("request_digest", sa.String(length=64), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("original_uid", sa.Uuid(), nullable=False),
        sa.Column("content_sha256", sa.String(length=64), nullable=False),
        sa.Column("media_type", sa.String(length=32), nullable=False),
        sa.Column("byte_length", sa.BigInteger(), nullable=False),
        sa.Column("page_count", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("source IN ('upload','artifact')", name="ck_base_document_source"),
        sa.CheckConstraint(
            "revision > 0 AND byte_length > 0 AND page_count > 0", name="ck_base_document_original"
        ),
        sa.ForeignKeyConstraint(["document_uid"], ["erp_base.document.uid"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("document_uid", "revision", name="uq_base_document_revision"),
        schema="erp_base",
    )
    op.create_table(
        "workspace_directory_operation",
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("enrollment_uid", sa.Uuid(), nullable=False),
        sa.Column("source_link_uid", sa.Uuid(), nullable=False),
        sa.Column("request_digest", sa.String(length=64), nullable=False),
        sa.Column("result", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(
            ["enrollment_uid"], ["erp_base.workspace_directory_enrollment.uid"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["source_link_uid"], ["erp_base.workspace_directory_user.uid"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("uid"),
        schema="erp_base",
    )
    op.create_table(
        "document_outbox",
        sa.Column("revision_uid", sa.Uuid(), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("installation_uid", sa.Uuid(), nullable=False),
        sa.Column("binding_digest", sa.String(length=64), nullable=False),
        sa.Column("retry_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("remote_document_uid", sa.Uuid(), nullable=True),
        sa.Column("remote_version_uid", sa.Uuid(), nullable=True),
        sa.Column("batch_uid", sa.Uuid(), nullable=True),
        sa.Column("run_uid", sa.Uuid(), nullable=True),
        sa.Column("result_uid", sa.Uuid(), nullable=True),
        sa.CheckConstraint(
            "status IN ('queued','processing','retry','succeeded','review','duplicate','failed')",
            name="ck_base_document_status",
        ),
        sa.CheckConstraint("version > 0", name="ck_base_document_fence"),
        sa.ForeignKeyConstraint(
            ["revision_uid"], ["erp_base.document_revision.uid"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("revision_uid"),
        schema="erp_base",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("document_outbox", schema="erp_base")
    op.drop_table("workspace_directory_operation", schema="erp_base")
    op.drop_table("document_revision", schema="erp_base")
    op.drop_table("allocation", schema="erp_base")
    op.drop_table("workspace_directory_enrollment", schema="erp_base")
    op.drop_table("settings", schema="erp_base")
    op.drop_table("number_sequence", schema="erp_base")
    op.drop_table("document", schema="erp_base")
    op.drop_table("workspace_directory_user", schema="erp_base")
    with op.batch_alter_table("person_email", schema="erp_base") as batch_op:
        batch_op.drop_index("ix_base_person_email_party")
    op.drop_table("person_email", schema="erp_base")
    with op.batch_alter_table("party_merge", schema="erp_base") as batch_op:
        batch_op.drop_index("ix_base_party_merge_canonical")
    op.drop_table("party_merge", schema="erp_base")
    op.drop_table("operating_company", schema="erp_base")
    op.drop_table("affiliation", schema="erp_base")
    op.drop_table("address", schema="erp_base")
    op.drop_table("subdivision", schema="erp_base")
    op.drop_table("preference", schema="erp_base")
    op.drop_table("party", schema="erp_base")
    op.drop_table("supplier_resolution", schema="erp_base")
    op.drop_table("language", schema="erp_base")
    op.drop_table("currency", schema="erp_base")
    op.drop_table("country", schema="erp_base")
    op.drop_table("audit_event", schema="erp_base")
