"""Initialize crm in its MetaTables namespace."""

import uuid
from datetime import datetime, timezone
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "ns0001"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "activity_event",
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("entity_type", sa.String(length=100), nullable=False),
        sa.Column("entity_uid", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=100), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actor_uid", sa.Uuid(), nullable=True),
        sa.Column("origin", sa.String(length=20), nullable=False),
        sa.Column("command_uid", sa.Uuid(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("changes", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("source_attribution", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.CheckConstraint(
            "origin IN ('live','import','system')", name="ck_mainsequence_crm__activity_event_1"
        ),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint(
            "command_uid",
            "entity_type",
            "entity_uid",
            "kind",
            name="uq_mainsequence_crm__activity_event_command_uid_e",
        ),
        schema="mainsequence_crm",
    )
    with op.batch_alter_table("activity_event", schema="mainsequence_crm") as batch_op:
        batch_op.create_index(
            "ix_mainsequence_crm__activity_event_1", ["occurred_at", "uid"], unique=False
        )
        batch_op.create_index(
            "ix_mainsequence_crm__activity_event_2",
            ["entity_type", "entity_uid", "occurred_at", "uid"],
            unique=False,
        )
    op.create_table(
        "base_identity_link",
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("resource", sa.String(length=40), nullable=False),
        sa.Column("record_uid", sa.Uuid(), nullable=False),
        sa.Column("base_uid", sa.Uuid(), nullable=False),
        sa.Column("source_version", sa.BigInteger(), nullable=False),
        sa.Column("source_digest", sa.String(length=64), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=False),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("resource", "record_uid", name="uq_crm_base_identity_record"),
        schema="mainsequence_crm",
    )
    op.create_table(
        "campaign",
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("objective", sa.Text(), nullable=False),
        sa.Column("owner_uid", sa.Uuid(), nullable=False),
        sa.Column(
            "context",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text(
                "('{}')" if op.get_context().dialect.name == "sqlite" else "('{}'::jsonb)"
            ),
            nullable=False,
        ),
        sa.Column(
            "status", sa.String(length=20), server_default=sa.text("'draft'"), nullable=False
        ),
        sa.Column("entry_step_uid", sa.Uuid(), nullable=True),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=True),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=True),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('draft','active','paused','completed')",
            name="ck_mainsequence_crm__campaign_status",
        ),
        sa.CheckConstraint("length(trim(name)) > 0", name="ck_mainsequence_crm__campaign_name"),
        sa.CheckConstraint("version > 0", name="ck_mainsequence_crm__campaign_version"),
        sa.PrimaryKeyConstraint("uid"),
        schema="mainsequence_crm",
    )
    with op.batch_alter_table("campaign", schema="mainsequence_crm") as batch_op:
        batch_op.create_index(
            "ix_mainsequence_crm__campaign_status",
            ["archived_at", "status", "updated_at"],
            unique=False,
        )
    op.create_table(
        "company",
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=True),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=True),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("owner_uid", sa.Uuid(), nullable=True),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("sector_key", sa.String(length=100), nullable=True),
        sa.Column("size_category", sa.SmallInteger(), nullable=True),
        sa.Column("linkedin_url", sa.Text(), nullable=True),
        sa.Column("website", sa.Text(), nullable=True),
        sa.Column("normalized_domain", sa.String(length=255), nullable=True),
        sa.Column("phone_number", sa.String(length=100), nullable=True),
        sa.Column("address", sa.Text(), nullable=True),
        sa.Column("zipcode", sa.String(length=40), nullable=True),
        sa.Column("city", sa.String(length=255), nullable=True),
        sa.Column("state_abbr", sa.String(length=100), nullable=True),
        sa.Column("country", sa.String(length=255), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("revenue_text", sa.Text(), nullable=True),
        sa.Column("tax_identifier", sa.String(length=255), nullable=True),
        sa.Column("context_links", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("logo_ref", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("source_created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("source_updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("length(trim(name)) > 0", name="ck_mainsequence_crm__company_1"),
        sa.CheckConstraint(
            "size_category IS NULL OR size_category IN (1,10,50,250,500)",
            name="ck_mainsequence_crm__company_2",
        ),
        sa.PrimaryKeyConstraint("uid"),
        schema="mainsequence_crm",
    )
    with op.batch_alter_table("company", schema="mainsequence_crm") as batch_op:
        batch_op.create_index(
            "ix_mainsequence_crm__company_1", ["archived_at", "name", "uid"], unique=False
        )
        batch_op.create_index("ix_mainsequence_crm__company_2", ["owner_uid"], unique=False)
        batch_op.create_index("ix_mainsequence_crm__company_3", ["normalized_domain"], unique=False)
    op.create_table(
        "connector_grant_fence",
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("scope_uid", sa.Uuid(), nullable=False),
        sa.Column("installation_uid", sa.Uuid(), nullable=False),
        sa.Column("binding", sa.String(length=128), nullable=False),
        sa.Column("connection_uid", sa.Uuid(), nullable=False),
        sa.Column("actor_uid", sa.Uuid(), nullable=False),
        sa.Column("account_key", sa.String(length=64), nullable=False),
        sa.Column("generation", sa.BigInteger(), nullable=False),
        sa.Column("state", sa.String(length=6), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("state IN ('open', 'closed')", name="ck_crm_connector_grant_state"),
        sa.CheckConstraint("generation > 0", name="ck_crm_connector_grant_generation"),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint(
            "scope_uid",
            "installation_uid",
            "binding",
            "connection_uid",
            name="uq_crm_connector_grant_scope",
        ),
        schema="mainsequence_crm",
    )
    op.create_table(
        "entity_redirect",
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("entity_type", sa.String(length=30), nullable=False),
        sa.Column("from_uid", sa.Uuid(), nullable=False),
        sa.Column("to_uid", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("command_uid", sa.Uuid(), nullable=False),
        sa.CheckConstraint("from_uid <> to_uid", name="ck_mainsequence_crm__entity_redirect_1"),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint(
            "entity_type", "from_uid", name="uq_mainsequence_crm__entity_redirect_entity_type_"
        ),
        schema="mainsequence_crm",
    )
    with op.batch_alter_table("entity_redirect", schema="mainsequence_crm") as batch_op:
        batch_op.create_index(
            "ix_mainsequence_crm__entity_redirect_1", ["entity_type", "to_uid"], unique=False
        )
    op.create_table(
        "google_oauth_attempt",
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("state_hash", sa.String(length=64), nullable=False),
        sa.Column("actor_uid", sa.Uuid(), nullable=False),
        sa.Column("connection_uid", sa.Uuid(), nullable=False),
        sa.Column("source", sa.String(length=20), nullable=False),
        sa.Column("verifier_ciphertext", sa.Text(), nullable=False),
        sa.Column("nonce", sa.String(length=128), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("completion_hash", sa.String(length=64), nullable=True),
        sa.Column("pending_ciphertext", sa.Text(), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("uid"),
        sa.CheckConstraint(
            "status IN ('started','redeeming','exchanged','completed')",
            name="ck_mainsequence_crm__google_attempt_status",
        ),
        schema="mainsequence_crm",
    )
    with op.batch_alter_table("google_oauth_attempt", schema="mainsequence_crm") as batch_op:
        batch_op.create_index(
            "ix_mainsequence_crm__google_oauth_attempt_expiry", ["expires_at"], unique=False
        )
        batch_op.create_index(
            "ix_mainsequence_crm__google_oauth_attempt_handle", ["completion_hash"], unique=True
        )
        batch_op.create_index(
            "ix_mainsequence_crm__google_oauth_attempt_state", ["state_hash"], unique=True
        )
    op.create_table(
        "google_oauth_connection",
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("actor_uid", sa.Uuid(), nullable=False),
        sa.Column("source_connection_uid", sa.Uuid(), nullable=False),
        sa.Column("google_sub", sa.String(length=255), nullable=False),
        sa.Column("display_email", sa.String(length=320), nullable=False),
        sa.Column("granted_scopes", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("refresh_ciphertext", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=30), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("uid"),
        sa.CheckConstraint(
            "status IN ('connected','reauthorization_required','disconnected')",
            name="ck_mainsequence_crm__google_connection_status",
        ),
        sa.CheckConstraint("version > 0", name="ck_mainsequence_crm__google_connection_version"),
        schema="mainsequence_crm",
    )
    with op.batch_alter_table("google_oauth_connection", schema="mainsequence_crm") as batch_op:
        batch_op.create_index(
            "uq_mainsequence_crm__google_connection_actor", ["actor_uid"], unique=True
        )
        batch_op.create_index(
            "uq_mainsequence_crm__google_connection_sub_active",
            ["google_sub"],
            unique=True,
            postgresql_where=sa.text("status <> 'disconnected'"),
            sqlite_where=sa.text("status <> 'disconnected'"),
        )
    op.create_table(
        "pipeline",
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=True),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=True),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("is_default", sa.Boolean(), nullable=False),
        sa.Column("board_version", sa.BigInteger(), nullable=False),
        sa.CheckConstraint("board_version > 0", name="ck_mainsequence_crm__pipeline_1"),
        sa.CheckConstraint("version > 0", name="ck_mainsequence_crm__pipeline_2"),
        sa.PrimaryKeyConstraint("uid"),
        schema="mainsequence_crm",
    )
    with op.batch_alter_table("pipeline", schema="mainsequence_crm") as batch_op:
        batch_op.create_index(
            "ix_mainsequence_crm__pipeline_default",
            ["is_default"],
            unique=True,
            postgresql_where=sa.text("is_default = true"),
            sqlite_where=sa.text("is_default = true"),
        )
    op.create_table(
        "prompt",
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("content_markdown", sa.Text(), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=True),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=True),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "description IS NULL OR length(description) <= 2000",
            name="ck_mainsequence_crm__prompt_description",
        ),
        sa.CheckConstraint(
            "length(trim(name)) BETWEEN 1 AND 255", name="ck_mainsequence_crm__prompt_name"
        ),
        sa.CheckConstraint(
            "length(CAST(content_markdown AS BLOB)) BETWEEN 1 AND 65536"
            if op.get_context().dialect.name == "sqlite"
            else "octet_length(content_markdown) BETWEEN 1 AND 65536",
            name="ck_mainsequence_crm__prompt_content",
        ),
        sa.CheckConstraint("version > 0", name="ck_mainsequence_crm__prompt_version"),
        sa.PrimaryKeyConstraint("uid"),
        schema="mainsequence_crm",
    )
    with op.batch_alter_table("prompt", schema="mainsequence_crm") as batch_op:
        batch_op.create_index(
            "ix_mainsequence_crm__prompt_updated",
            ["archived_at", "updated_at", "uid"],
            unique=False,
        )
    op.create_table(
        "settings",
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("key", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("default_currency", sa.CHAR(length=3), nullable=False),
        sa.Column("timezone", sa.String(length=100), nullable=False),
        sa.Column("configuration", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("configuration_version", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "default_currency GLOB '[A-Z][A-Z][A-Z]'"
            if op.get_context().dialect.name == "sqlite"
            else "default_currency ~ '^[A-Z]{3}$'",
            name="ck_mainsequence_crm__settings_currency",
        ),
        sa.CheckConstraint("key = 'default'", name="ck_mainsequence_crm__settings_key"),
        sa.CheckConstraint(
            "configuration_version > 0", name="ck_mainsequence_crm__settings_version"
        ),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("key", name="uq_mainsequence_crm__settings_key"),
        schema="mainsequence_crm",
    )
    op.create_table(
        "solution_selling_prompter",
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("kind", sa.String(length=100), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("template", sa.Text(), nullable=False),
        sa.Column("subject_template", sa.Text(), nullable=True),
        sa.Column(
            "constraints",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=True),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=True),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("length(template) > 0"),
        sa.CheckConstraint("length(trim(name)) > 0"),
        sa.CheckConstraint("version > 0"),
        sa.PrimaryKeyConstraint("uid"),
        schema="mainsequence_crm",
    )
    with op.batch_alter_table("solution_selling_prompter", schema="mainsequence_crm") as batch_op:
        batch_op.create_index("ix_mainsequence_crm__ss_prompter_kind", ["kind"], unique=False)
    op.create_table(
        "solution_selling_prospecting_profile",
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("market_context", sa.String(length=255), nullable=False),
        sa.Column("role", sa.String(length=255), nullable=False),
        sa.Column("potential_pain", sa.Text(), nullable=False),
        sa.Column(
            "likely_reasons",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text(
                "('[]')" if op.get_context().dialect.name == "sqlite" else "('[]'::jsonb)"
            ),
            nullable=False,
        ),
        sa.Column(
            "likely_impacts",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text(
                "('[]')" if op.get_context().dialect.name == "sqlite" else "('[]'::jsonb)"
            ),
            nullable=False,
        ),
        sa.Column("research_guidance", sa.Text(), nullable=True),
        sa.Column("opening_message", sa.Text(), nullable=True),
        sa.Column("suggested_next_commitment", sa.Text(), nullable=True),
        sa.Column("diagnosis_template", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=True),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=True),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "diagnosis_template IS NULL OR json_type(diagnosis_template) = 'object'"
            if op.get_context().dialect.name == "sqlite"
            else "diagnosis_template IS NULL OR jsonb_typeof(diagnosis_template) = 'object'"
        ),
        sa.CheckConstraint(
            "json_type(likely_impacts) = 'array'"
            if op.get_context().dialect.name == "sqlite"
            else "jsonb_typeof(likely_impacts) = 'array'"
        ),
        sa.CheckConstraint(
            "json_type(likely_reasons) = 'array'"
            if op.get_context().dialect.name == "sqlite"
            else "jsonb_typeof(likely_reasons) = 'array'"
        ),
        sa.CheckConstraint("length(trim(name)) > 0"),
        sa.CheckConstraint("version > 0"),
        sa.PrimaryKeyConstraint("uid"),
        schema="mainsequence_crm",
    )
    with op.batch_alter_table(
        "solution_selling_prospecting_profile", schema="mainsequence_crm"
    ) as batch_op:
        batch_op.create_index(
            "ix_mainsequence_crm__ss_profile_context", ["market_context", "role"], unique=False
        )
    op.create_table(
        "source_connection",
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=True),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=True),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("adapter_id", sa.String(length=100), nullable=False),
        sa.Column("source_account_key", sa.String(length=255), nullable=False),
        sa.Column("configuration", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint(
            "adapter_id",
            "source_account_key",
            name="uq_mainsequence_crm__source_connection_adapter_id",
        ),
        schema="mainsequence_crm",
    )
    op.create_table(
        "tag",
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=True),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=True),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("normalized_name", sa.String(length=100), nullable=False),
        sa.Column("tone", sa.String(length=20), nullable=False),
        sa.Column("legacy_color", sa.String(length=100), nullable=True),
        sa.CheckConstraint("length(trim(name)) > 0", name="ck_mainsequence_crm__tag_1"),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("normalized_name", name="uq_mainsequence_crm__tag_normalized_name"),
        schema="mainsequence_crm",
    )
    op.create_table(
        "campaign_step",
        sa.Column("campaign_uid", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("task_text", sa.Text(), nullable=False),
        sa.Column("prompt_variants", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("prompt_comparison", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "completion_mode",
            sa.String(length=10),
            server_default=sa.text("'human'"),
            nullable=False,
        ),
        sa.Column("owner_uid", sa.Uuid(), nullable=True),
        sa.Column("task_type_key", sa.String(length=100), nullable=True),
        sa.Column("due_after_seconds", sa.BigInteger(), nullable=True),
        sa.Column(
            "input_bindings",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text(
                "('{}')" if op.get_context().dialect.name == "sqlite" else "('{}'::jsonb)"
            ),
            nullable=False,
        ),
        sa.Column("completion_criteria", sa.Text(), nullable=False),
        sa.Column("outcomes", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("position", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=True),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=True),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "completion_mode IN ('human','agent')", name="ck_mainsequence_crm__campaign_step_mode"
        ),
        sa.CheckConstraint(
            "json_type(outcomes) = 'array'"
            if op.get_context().dialect.name == "sqlite"
            else "jsonb_typeof(outcomes) = 'array'",
            name="ck_mainsequence_crm__campaign_step_outcomes",
        ),
        sa.CheckConstraint(
            "json_type(prompt_variants) = 'array'"
            if op.get_context().dialect.name == "sqlite"
            else "jsonb_typeof(prompt_variants) = 'array'",
            name="ck_mainsequence_crm__campaign_step_variants",
        ),
        sa.CheckConstraint(
            "length(trim(title)) > 0", name="ck_mainsequence_crm__campaign_step_title"
        ),
        sa.CheckConstraint("version > 0", name="ck_mainsequence_crm__campaign_step_version"),
        sa.ForeignKeyConstraint(
            ["campaign_uid"],
            ["mainsequence_crm.campaign.uid"],
            name="fk_mainsequence_crm__campaign_step_campaign",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("uid"),
        schema="mainsequence_crm",
    )
    with op.batch_alter_table("campaign_step", schema="mainsequence_crm") as batch_op:
        batch_op.create_index(
            "ix_mainsequence_crm__campaign_step_campaign",
            ["campaign_uid", "archived_at"],
            unique=False,
        )
    op.create_table(
        "campaign_step_prompt",
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column(
            "inputs",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text(
                "('[]')" if op.get_context().dialect.name == "sqlite" else "('[]'::jsonb)"
            ),
            nullable=False,
        ),
        sa.Column(
            "result_fields",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text(
                "('[]')" if op.get_context().dialect.name == "sqlite" else "('[]'::jsonb)"
            ),
            nullable=False,
        ),
        sa.CheckConstraint(
            "json_type(inputs) = 'array' AND json_type(result_fields) = 'array'"
            if op.get_context().dialect.name == "sqlite"
            else "jsonb_typeof(inputs) = 'array' AND jsonb_typeof(result_fields) = 'array'",
            name="ck_mainsequence_crm__campaign_step_prompt_fields",
        ),
        sa.ForeignKeyConstraint(
            ["uid"],
            ["mainsequence_crm.prompt.uid"],
            name="fk_mainsequence_crm__campaign_step_prompt_prompt",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("uid"),
        schema="mainsequence_crm",
    )
    op.create_table(
        "contact",
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=True),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=True),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("owner_uid", sa.Uuid(), nullable=True),
        sa.Column("company_uid", sa.Uuid(), nullable=True),
        sa.Column("first_name", sa.String(length=255), nullable=True),
        sa.Column("last_name", sa.String(length=255), nullable=True),
        sa.Column("title", sa.String(length=255), nullable=True),
        sa.Column("gender", sa.String(length=100), nullable=True),
        sa.Column("background", sa.Text(), nullable=True),
        sa.Column("avatar_ref", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "socials",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text(
                "('{}')" if op.get_context().dialect.name == "sqlite" else "('{}'::jsonb)"
            ),
            nullable=False,
        ),
        sa.Column("emails", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("phones", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("first_seen", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_seen", sa.DateTime(timezone=True), nullable=True),
        sa.Column("has_newsletter", sa.Boolean(), nullable=True),
        sa.Column("status_key", sa.String(length=100), nullable=True),
        sa.Column("source_created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("source_updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "json_type(emails) = 'array'"
            if op.get_context().dialect.name == "sqlite"
            else "jsonb_typeof(emails) = 'array'",
            name="ck_mainsequence_crm__contact_2",
        ),
        sa.CheckConstraint(
            "json_type(phones) = 'array'"
            if op.get_context().dialect.name == "sqlite"
            else "jsonb_typeof(phones) = 'array'",
            name="ck_mainsequence_crm__contact_3",
        ),
        sa.CheckConstraint(
            "json_type(socials) = 'object'"
            if op.get_context().dialect.name == "sqlite"
            else "jsonb_typeof(socials) = 'object'",
            name="ck_mainsequence_crm__contact_socials",
        ),
        sa.CheckConstraint(
            "nullif(trim(coalesce(first_name,'')), '') IS NOT NULL OR nullif(trim(coalesce(last_name,'')), '') IS NOT NULL OR json_array_length(emails) > 0"
            if op.get_context().dialect.name == "sqlite"
            else "nullif(trim(coalesce(first_name,'')), '') IS NOT NULL OR nullif(trim(coalesce(last_name,'')), '') IS NOT NULL OR jsonb_array_length(emails) > 0",
            name="ck_mainsequence_crm__contact_4",
        ),
        sa.CheckConstraint("version > 0", name="ck_mainsequence_crm__contact_1"),
        sa.ForeignKeyConstraint(
            ["company_uid"],
            ["mainsequence_crm.company.uid"],
            name="fk_mainsequence_crm__contact_company_uid",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("uid"),
        schema="mainsequence_crm",
    )
    with op.batch_alter_table("contact", schema="mainsequence_crm") as batch_op:
        batch_op.create_index(
            "ix_mainsequence_crm__contact_1", ["archived_at", "last_seen", "uid"], unique=False
        )
        batch_op.create_index("ix_mainsequence_crm__contact_2", ["company_uid"], unique=False)
        batch_op.create_index("ix_mainsequence_crm__contact_3", ["owner_uid"], unique=False)
    op.create_table(
        "source_identity",
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("source_connection_uid", sa.Uuid(), nullable=False),
        sa.Column("entity_type", sa.String(length=30), nullable=False),
        sa.Column("external_id", sa.Text(), nullable=False),
        sa.Column("target_uid", sa.Uuid(), nullable=False),
        sa.Column("source_payload_hash", sa.CHAR(length=64), nullable=False),
        sa.Column("source_updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_imported_target_version", sa.BigInteger(), nullable=True),
        sa.Column("last_import_job_uid", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["source_connection_uid"],
            ["mainsequence_crm.source_connection.uid"],
            name="fk_mainsequence_crm__source_identity_source_conne",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint(
            "source_connection_uid",
            "entity_type",
            "external_id",
            name="uq_mainsequence_crm__source_identity_source_conne",
        ),
        schema="mainsequence_crm",
    )
    with op.batch_alter_table("source_identity", schema="mainsequence_crm") as batch_op:
        batch_op.create_index(
            "ix_mainsequence_crm__source_identity_1", ["entity_type", "target_uid"], unique=False
        )
    op.create_table(
        "stage",
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=True),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=True),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("pipeline_uid", sa.Uuid(), nullable=False),
        sa.Column("key", sa.String(length=100), nullable=False),
        sa.Column("label", sa.String(length=255), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("outcome", sa.String(length=10), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.CheckConstraint("outcome IN ('open','won','lost')", name="ck_mainsequence_crm__stage_1"),
        sa.CheckConstraint("position >= 0", name="ck_mainsequence_crm__stage_2"),
        sa.ForeignKeyConstraint(
            ["pipeline_uid"],
            ["mainsequence_crm.pipeline.uid"],
            name="fk_mainsequence_crm__stage_pipeline_uid",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint(
            "pipeline_uid", "key", name="uq_mainsequence_crm__stage_pipeline_uid_key"
        ),
        sa.UniqueConstraint(
            "pipeline_uid", "uid", name="uq_mainsequence_crm__stage_pipeline_uid_uid"
        ),
        schema="mainsequence_crm",
    )
    with op.batch_alter_table("stage", schema="mainsequence_crm") as batch_op:
        batch_op.create_index(
            "ix_mainsequence_crm__stage_1", ["pipeline_uid", "position", "uid"], unique=False
        )
    op.create_table(
        "transfer_job",
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=True),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=True),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("direction", sa.String(length=10), nullable=False),
        sa.Column("adapter_id", sa.String(length=100), nullable=False),
        sa.Column("source_connection_uid", sa.Uuid(), nullable=True),
        sa.Column("initiator_uid", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False),
        sa.Column("input_manifest", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("mapping", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("mapping_revision", sa.Integer(), nullable=False),
        sa.Column("plan_hash", sa.CHAR(length=64), nullable=True),
        sa.Column("validation_report", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("cancel_requested", sa.Boolean(), nullable=False),
        sa.Column("lease_holder", sa.String(length=255), nullable=True),
        sa.Column("lease_epoch", sa.BigInteger(), nullable=False),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_summary", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("output_manifest", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.CheckConstraint(
            "direction IN ('import','export')", name="ck_mainsequence_crm__transfer_job_1"
        ),
        sa.ForeignKeyConstraint(
            ["source_connection_uid"],
            ["mainsequence_crm.source_connection.uid"],
            name="fk_mainsequence_crm__transfer_job_source_connecti",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("uid"),
        schema="mainsequence_crm",
    )
    with op.batch_alter_table("transfer_job", schema="mainsequence_crm") as batch_op:
        batch_op.create_index(
            "ix_mainsequence_crm__transfer_job_1", ["status", "created_at", "uid"], unique=False
        )
    op.create_table(
        "campaign_participant",
        sa.Column("campaign_uid", sa.Uuid(), nullable=False),
        sa.Column("contact_uid", sa.Uuid(), nullable=False),
        sa.Column(
            "status", sa.String(length=20), server_default=sa.text("'active'"), nullable=False
        ),
        sa.Column(
            "context",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text(
                "('{}')" if op.get_context().dialect.name == "sqlite" else "('{}'::jsonb)"
            ),
            nullable=False,
        ),
        sa.Column("next_step_uid", sa.Uuid(), nullable=True),
        sa.Column("eligible_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=True),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=True),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('active','paused','completed','withdrawn')",
            name="ck_mainsequence_crm__campaign_participant_status",
        ),
        sa.CheckConstraint("version > 0", name="ck_mainsequence_crm__campaign_participant_version"),
        sa.ForeignKeyConstraint(
            ["campaign_uid"],
            ["mainsequence_crm.campaign.uid"],
            name="fk_mainsequence_crm__campaign_participant_campaign",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["contact_uid"],
            ["mainsequence_crm.contact.uid"],
            name="fk_mainsequence_crm__campaign_participant_contact",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["next_step_uid"],
            ["mainsequence_crm.campaign_step.uid"],
            name="fk_mainsequence_crm__campaign_participant_next_step",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint(
            "campaign_uid", "contact_uid", name="uq_mainsequence_crm__campaign_participant_contact"
        ),
        schema="mainsequence_crm",
    )
    with op.batch_alter_table("campaign_participant", schema="mainsequence_crm") as batch_op:
        batch_op.create_index(
            "ix_mainsequence_crm__campaign_participant_contact", ["contact_uid"], unique=False
        )
        batch_op.create_index(
            "ix_mainsequence_crm__campaign_participant_eligible",
            ["campaign_uid", "status", "eligible_at"],
            unique=False,
        )
    op.create_table(
        "campaign_transition",
        sa.Column("campaign_uid", sa.Uuid(), nullable=False),
        sa.Column("from_step_uid", sa.Uuid(), nullable=False),
        sa.Column("outcome_key", sa.String(length=64), nullable=False),
        sa.Column("to_step_uid", sa.Uuid(), nullable=True),
        sa.Column("delay_seconds", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=True),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=True),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "delay_seconds >= 0 AND (to_step_uid IS NOT NULL OR delay_seconds = 0)",
            name="ck_mainsequence_crm__campaign_transition_delay",
        ),
        sa.CheckConstraint("version > 0", name="ck_mainsequence_crm__campaign_transition_version"),
        sa.ForeignKeyConstraint(
            ["campaign_uid"],
            ["mainsequence_crm.campaign.uid"],
            name="fk_mainsequence_crm__campaign_transition_campaign",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["from_step_uid"],
            ["mainsequence_crm.campaign_step.uid"],
            name="fk_mainsequence_crm__campaign_transition_from",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["to_step_uid"],
            ["mainsequence_crm.campaign_step.uid"],
            name="fk_mainsequence_crm__campaign_transition_to",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint(
            "from_step_uid", "outcome_key", name="uq_mainsequence_crm__campaign_transition_route"
        ),
        schema="mainsequence_crm",
    )
    with op.batch_alter_table("campaign_transition", schema="mainsequence_crm") as batch_op:
        batch_op.create_index(
            "ix_mainsequence_crm__campaign_transition_campaign", ["campaign_uid"], unique=False
        )
    op.create_table(
        "contact_company_affiliation",
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("contact_uid", sa.Uuid(), nullable=False),
        sa.Column("company_uid", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=True),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=True),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("is_primary", sa.Boolean(), nullable=False),
        sa.Column("started_period", sa.String(length=10), nullable=True),
        sa.Column("ended_period", sa.String(length=10), nullable=True),
        sa.Column("job_title", sa.String(length=255), nullable=True),
        sa.CheckConstraint(
            "NOT is_primary OR (status='current' AND archived_at IS NULL)",
            name="ck_mainsequence_crm__affiliation_primary",
        ),
        sa.CheckConstraint(
            "ended_period IS NULL OR ended_period GLOB '[0-9][0-9][0-9][0-9]' OR ended_period GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]' OR ended_period GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'"
            if op.get_context().dialect.name == "sqlite"
            else "ended_period IS NULL OR ended_period ~ '^[0-9]{4}(-[0-9]{2}(-[0-9]{2})?)?$'",
            name="ck_mainsequence_crm__affiliation_end_shape",
        ),
        sa.CheckConstraint(
            "ended_period IS NULL OR status='former'",
            name="ck_mainsequence_crm__affiliation_end_status",
        ),
        sa.CheckConstraint(
            "started_period IS NULL OR started_period GLOB '[0-9][0-9][0-9][0-9]' OR started_period GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]' OR started_period GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'"
            if op.get_context().dialect.name == "sqlite"
            else "started_period IS NULL OR started_period ~ '^[0-9]{4}(-[0-9]{2}(-[0-9]{2})?)?$'",
            name="ck_mainsequence_crm__affiliation_start_shape",
        ),
        sa.CheckConstraint(
            "status IN ('current','former','unknown')",
            name="ck_mainsequence_crm__affiliation_status",
        ),
        sa.CheckConstraint("version > 0", name="ck_mainsequence_crm__affiliation_version"),
        sa.ForeignKeyConstraint(
            ["company_uid"],
            ["mainsequence_crm.company.uid"],
            name="fk_mainsequence_crm__affiliation_company",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["contact_uid"],
            ["mainsequence_crm.contact.uid"],
            name="fk_mainsequence_crm__affiliation_contact",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("uid"),
        schema="mainsequence_crm",
    )
    with op.batch_alter_table("contact_company_affiliation", schema="mainsequence_crm") as batch_op:
        batch_op.create_index(
            "ix_mainsequence_crm__affiliation_company_status",
            ["company_uid", "status", "contact_uid"],
            unique=False,
        )
        batch_op.create_index(
            "ix_mainsequence_crm__affiliation_contact_timeline",
            ["contact_uid", "started_period", "uid"],
            unique=False,
        )
        batch_op.create_index(
            "uq_mainsequence_crm__affiliation_primary_current",
            ["contact_uid"],
            unique=True,
            postgresql_where=sa.text("is_primary AND archived_at IS NULL"),
            sqlite_where=sa.text("is_primary AND archived_at IS NULL"),
        )
    op.create_table(
        "contact_tag",
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("contact_uid", sa.Uuid(), nullable=False),
        sa.Column("tag_uid", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["contact_uid"],
            ["mainsequence_crm.contact.uid"],
            name="fk_mainsequence_crm__contact_tag_contact_uid",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tag_uid"],
            ["mainsequence_crm.tag.uid"],
            name="fk_mainsequence_crm__contact_tag_tag_uid",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint(
            "contact_uid", "tag_uid", name="uq_mainsequence_crm__contact_tag_contact_uid_tag_"
        ),
        schema="mainsequence_crm",
    )
    with op.batch_alter_table("contact_tag", schema="mainsequence_crm") as batch_op:
        batch_op.create_index(
            "ix_mainsequence_crm__contact_tag_1", ["tag_uid", "contact_uid"], unique=False
        )
    op.create_table(
        "deal",
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=True),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=True),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("owner_uid", sa.Uuid(), nullable=True),
        sa.Column("company_uid", sa.Uuid(), nullable=True),
        sa.Column("pipeline_uid", sa.Uuid(), nullable=False),
        sa.Column("stage_uid", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("category_key", sa.String(length=100), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("amount", sa.Numeric(precision=20, scale=4), nullable=True),
        sa.Column("currency", sa.CHAR(length=3), nullable=False),
        sa.Column("expected_closing_date", sa.Date(), nullable=True),
        sa.Column("position", sa.BigInteger(), nullable=False),
        sa.Column("source_created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("source_updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "currency GLOB '[A-Z][A-Z][A-Z]'"
            if op.get_context().dialect.name == "sqlite"
            else "currency ~ '^[A-Z]{3}$'",
            name="ck_mainsequence_crm__deal_3",
        ),
        sa.CheckConstraint("amount IS NULL OR amount >= 0", name="ck_mainsequence_crm__deal_2"),
        sa.CheckConstraint("length(trim(name)) > 0", name="ck_mainsequence_crm__deal_1"),
        sa.CheckConstraint("position >= 0", name="ck_mainsequence_crm__deal_4"),
        sa.ForeignKeyConstraint(
            ["company_uid"],
            ["mainsequence_crm.company.uid"],
            name="fk_mainsequence_crm__deal_company_uid",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["pipeline_uid", "stage_uid"],
            ["mainsequence_crm.stage.pipeline_uid", "mainsequence_crm.stage.uid"],
            name="fk_mainsequence_crm__deal_pipeline_uid_stage_uid",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["pipeline_uid"],
            ["mainsequence_crm.pipeline.uid"],
            name="fk_mainsequence_crm__deal_pipeline_uid",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("uid", "company_uid", name="uq_mainsequence_crm__deal_uid_company_uid"),
        schema="mainsequence_crm",
    )
    with op.batch_alter_table("deal", schema="mainsequence_crm") as batch_op:
        batch_op.create_index(
            "ix_mainsequence_crm__deal_1",
            ["pipeline_uid", "stage_uid", "archived_at", "position", "uid"],
            unique=False,
        )
        batch_op.create_index("ix_mainsequence_crm__deal_2", ["company_uid"], unique=False)
        batch_op.create_index(
            "ix_mainsequence_crm__deal_3", ["owner_uid", "expected_closing_date"], unique=False
        )
    op.create_table(
        "transfer_row",
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("job_uid", sa.Uuid(), nullable=False),
        sa.Column("entity_type", sa.String(length=30), nullable=False),
        sa.Column("ordinal", sa.BigInteger(), nullable=False),
        sa.Column("external_id", sa.Text(), nullable=True),
        sa.Column("raw_payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("raw_hash", sa.CHAR(length=64), nullable=False),
        sa.Column("normalized_payload", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("normalized_hash", sa.CHAR(length=64), nullable=True),
        sa.Column("target_uid", sa.Uuid(), nullable=True),
        sa.Column("state", sa.String(length=20), nullable=False),
        sa.Column("decision", sa.String(length=20), nullable=True),
        sa.Column("errors", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("warnings", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("committed_command_uid", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "state IN ('staged','valid','blocked','committed','skipped','failed')",
            name="ck_mainsequence_crm__transfer_row_2",
        ),
        sa.CheckConstraint("ordinal >= 0", name="ck_mainsequence_crm__transfer_row_1"),
        sa.ForeignKeyConstraint(
            ["job_uid"],
            ["mainsequence_crm.transfer_job.uid"],
            name="fk_mainsequence_crm__transfer_row_job_uid",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint(
            "job_uid",
            "entity_type",
            "ordinal",
            name="uq_mainsequence_crm__transfer_row_job_uid_entity_",
        ),
        schema="mainsequence_crm",
    )
    with op.batch_alter_table("transfer_row", schema="mainsequence_crm") as batch_op:
        batch_op.create_index(
            "ix_mainsequence_crm__transfer_row_1",
            ["job_uid", "state", "ordinal", "uid"],
            unique=False,
        )
    op.create_table(
        "deal_contact",
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("deal_uid", sa.Uuid(), nullable=False),
        sa.Column("contact_uid", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["contact_uid"],
            ["mainsequence_crm.contact.uid"],
            name="fk_mainsequence_crm__deal_contact_contact_uid",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["deal_uid"],
            ["mainsequence_crm.deal.uid"],
            name="fk_mainsequence_crm__deal_contact_deal_uid",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint(
            "deal_uid", "contact_uid", name="uq_mainsequence_crm__deal_contact_deal_uid_contac"
        ),
        schema="mainsequence_crm",
    )
    with op.batch_alter_table("deal_contact", schema="mainsequence_crm") as batch_op:
        batch_op.create_index(
            "ix_mainsequence_crm__deal_contact_1", ["contact_uid", "deal_uid"], unique=False
        )
    op.create_table(
        "interaction",
        sa.Column("company_uid", sa.Uuid(), nullable=True),
        sa.Column(
            "participants",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text(
                "('[]')" if op.get_context().dialect.name == "sqlite" else "('[]'::jsonb)"
            ),
            nullable=False,
        ),
        sa.Column("deal_uid", sa.Uuid(), nullable=True),
        sa.Column("subject", sa.String(length=255), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("objective", sa.Text(), nullable=True),
        sa.Column("research_notes", sa.Text(), nullable=True),
        sa.Column("discussion_plan", sa.Text(), nullable=True),
        sa.Column("outcome_notes", sa.Text(), nullable=True),
        sa.Column("next_steps", sa.Text(), nullable=True),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=True),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=True),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "json_type(participants) = 'array'"
            if op.get_context().dialect.name == "sqlite"
            else "jsonb_typeof(participants) = 'array'"
        ),
        sa.CheckConstraint("kind IN ('call','meeting','workshop','email')"),
        sa.CheckConstraint("status IN ('planned','completed','cancelled')"),
        sa.CheckConstraint("deal_uid IS NULL OR company_uid IS NOT NULL"),
        sa.CheckConstraint("length(trim(subject)) > 0"),
        sa.CheckConstraint("version > 0"),
        sa.ForeignKeyConstraint(
            ["company_uid"], ["mainsequence_crm.company.uid"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["deal_uid", "company_uid"],
            ["mainsequence_crm.deal.uid", "mainsequence_crm.deal.company_uid"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("uid"),
        schema="mainsequence_crm",
    )
    with op.batch_alter_table("interaction", schema="mainsequence_crm") as batch_op:
        batch_op.create_index(
            "ix_mainsequence_crm__interaction_company",
            ["company_uid", "scheduled_at"],
            unique=False,
        )
        batch_op.create_index("ix_mainsequence_crm__interaction_deal", ["deal_uid"], unique=False)
    op.create_table(
        "note",
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=True),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=True),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("contact_uid", sa.Uuid(), nullable=True),
        sa.Column("deal_uid", sa.Uuid(), nullable=True),
        sa.Column("author_uid", sa.Uuid(), nullable=True),
        sa.Column("source_author_label", sa.String(length=255), nullable=True),
        sa.Column("title", sa.String(length=255), nullable=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status_key", sa.String(length=100), nullable=True),
        sa.Column("legacy_type", sa.String(length=100), nullable=True),
        sa.Column("attachment_refs", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.CheckConstraint(
            "json_type(attachment_refs) = 'array'"
            if op.get_context().dialect.name == "sqlite"
            else "jsonb_typeof(attachment_refs) = 'array'",
            name="ck_mainsequence_crm__note_3",
        ),
        sa.CheckConstraint(
            "(contact_uid IS NULL) <> (deal_uid IS NULL)", name="ck_mainsequence_crm__note_1"
        ),
        sa.CheckConstraint("length(trim(text)) > 0", name="ck_mainsequence_crm__note_2"),
        sa.CheckConstraint(
            "title IS NULL OR (length(trim(title)) > 0 AND length(title) <= 255)",
            name="ck_mainsequence_crm__note_title",
        ),
        sa.ForeignKeyConstraint(
            ["contact_uid"],
            ["mainsequence_crm.contact.uid"],
            name="fk_mainsequence_crm__note_contact_uid",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["deal_uid"],
            ["mainsequence_crm.deal.uid"],
            name="fk_mainsequence_crm__note_deal_uid",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("uid"),
        schema="mainsequence_crm",
    )
    with op.batch_alter_table("note", schema="mainsequence_crm") as batch_op:
        batch_op.create_index(
            "ix_mainsequence_crm__note_1", ["contact_uid", "occurred_at", "uid"], unique=False
        )
        batch_op.create_index(
            "ix_mainsequence_crm__note_2", ["deal_uid", "occurred_at", "uid"], unique=False
        )
    op.create_table(
        "solution_selling",
        sa.Column("deal_uid", sa.Uuid(), nullable=False),
        sa.Column("company_uid", sa.Uuid(), nullable=False),
        sa.Column("pain_summary", sa.Text(), nullable=True),
        sa.Column("pain_contact_uid", sa.Uuid(), nullable=True),
        sa.Column("power_summary", sa.Text(), nullable=True),
        sa.Column("power_contact_uid", sa.Uuid(), nullable=True),
        sa.Column("sponsor_contact_uid", sa.Uuid(), nullable=True),
        sa.Column("vision_summary", sa.Text(), nullable=True),
        sa.Column("value_summary", sa.Text(), nullable=True),
        sa.Column("control_summary", sa.Text(), nullable=True),
        sa.Column(
            "key_players",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text(
                "('[]')" if op.get_context().dialect.name == "sqlite" else "('[]'::jsonb)"
            ),
            nullable=False,
        ),
        sa.Column(
            "pain_chain",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text(
                "('[]')" if op.get_context().dialect.name == "sqlite" else "('[]'::jsonb)"
            ),
            nullable=False,
        ),
        sa.Column("evaluation_plan", sa.Text(), nullable=True),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=True),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=True),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "json_type(key_players) = 'array'"
            if op.get_context().dialect.name == "sqlite"
            else "jsonb_typeof(key_players) = 'array'"
        ),
        sa.CheckConstraint(
            "json_type(pain_chain) = 'array'"
            if op.get_context().dialect.name == "sqlite"
            else "jsonb_typeof(pain_chain) = 'array'"
        ),
        sa.CheckConstraint("version > 0"),
        sa.ForeignKeyConstraint(
            ["company_uid"], ["mainsequence_crm.company.uid"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["deal_uid", "company_uid"],
            ["mainsequence_crm.deal.uid", "mainsequence_crm.deal.company_uid"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["pain_contact_uid"], ["mainsequence_crm.contact.uid"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["power_contact_uid"], ["mainsequence_crm.contact.uid"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["sponsor_contact_uid"], ["mainsequence_crm.contact.uid"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("deal_uid"),
        schema="mainsequence_crm",
    )
    with op.batch_alter_table("solution_selling", schema="mainsequence_crm") as batch_op:
        batch_op.create_index(
            "ix_mainsequence_crm__solution_selling_company", ["company_uid"], unique=False
        )
    op.create_table(
        "email_thread",
        sa.Column("contact_uid", sa.Uuid(), nullable=False),
        sa.Column("interaction_uid", sa.Uuid(), nullable=False),
        sa.Column("actor_uid", sa.Uuid(), nullable=False),
        sa.Column("source_key", sa.String(length=64), nullable=False),
        sa.Column("provider_thread_id", sa.String(length=256), nullable=True),
        sa.Column("sync_enabled", sa.Boolean(), nullable=False),
        sa.Column("sync_after_ms", sa.BigInteger(), nullable=True),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=True),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=True),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "NOT sync_enabled OR (provider_thread_id IS NOT NULL AND sync_after_ms IS NOT NULL)",
            name="ck_crm_email_thread_selection",
        ),
        sa.CheckConstraint("version > 0", name="ck_crm_email_thread_version"),
        sa.ForeignKeyConstraint(["contact_uid"], ["mainsequence_crm.contact.uid"]),
        sa.ForeignKeyConstraint(["interaction_uid"], ["mainsequence_crm.interaction.uid"]),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("source_key", "provider_thread_id", name="uq_crm_email_thread_source"),
        schema="mainsequence_crm",
    )
    with op.batch_alter_table("email_thread", schema="mainsequence_crm") as batch_op:
        batch_op.create_index(
            "ix_crm_email_thread_sync",
            ["actor_uid", "sync_enabled", "last_synced_at"],
            unique=False,
        )
    op.create_table(
        "solution_selling_diagnosis",
        sa.Column("interaction_uid", sa.Uuid(), nullable=False),
        sa.Column("contact_uid", sa.Uuid(), nullable=False),
        sa.Column("solution_selling_uid", sa.Uuid(), nullable=True),
        sa.Column("business_issue", sa.Text(), nullable=False),
        sa.Column("matrix", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("conclusion", sa.Text(), nullable=True),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=True),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=True),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "json_type(matrix) = 'object'"
            if op.get_context().dialect.name == "sqlite"
            else "jsonb_typeof(matrix) = 'object'"
        ),
        sa.CheckConstraint("length(trim(business_issue)) > 0"),
        sa.CheckConstraint("version > 0"),
        sa.ForeignKeyConstraint(
            ["contact_uid"], ["mainsequence_crm.contact.uid"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["interaction_uid"], ["mainsequence_crm.interaction.uid"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["solution_selling_uid"], ["mainsequence_crm.solution_selling.uid"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("uid"),
        schema="mainsequence_crm",
    )
    with op.batch_alter_table("solution_selling_diagnosis", schema="mainsequence_crm") as batch_op:
        batch_op.create_index(
            "ix_mainsequence_crm__ss_diagnosis_assessment", ["solution_selling_uid"], unique=False
        )
        batch_op.create_index(
            "ix_mainsequence_crm__ss_diagnosis_interaction", ["interaction_uid"], unique=False
        )
    op.create_table(
        "email_message",
        sa.Column("thread_uid", sa.Uuid(), nullable=False),
        sa.Column("source_key", sa.String(length=64), nullable=False),
        sa.Column("source", sa.String(length=10), nullable=False),
        sa.Column("provider_message_id", sa.String(length=256), nullable=True),
        sa.Column("rfc_message_id", sa.String(length=1000), nullable=True),
        sa.Column("sender", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("to", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("cc", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("subject", sa.String(length=2000), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("internal_date_ms", sa.BigInteger(), nullable=True),
        sa.Column("body_text", sa.Text(), nullable=False),
        sa.Column("body_state", sa.String(length=20), nullable=False),
        sa.Column("original_url", sa.String(length=2048), nullable=True),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=True),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=True),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "body_state IN ('complete','unavailable')", name="ck_crm_email_message_body"
        ),
        sa.CheckConstraint("source IN ('manual','gmail')", name="ck_crm_email_message_source"),
        sa.CheckConstraint("version > 0", name="ck_crm_email_message_version"),
        sa.ForeignKeyConstraint(["thread_uid"], ["mainsequence_crm.email_thread.uid"]),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint(
            "source_key", "provider_message_id", name="uq_crm_email_message_source"
        ),
        schema="mainsequence_crm",
    )
    with op.batch_alter_table("email_message", schema="mainsequence_crm") as batch_op:
        batch_op.create_index("ix_crm_email_message_date", ["sent_at", "uid"], unique=False)
        batch_op.create_index(
            "ix_crm_email_message_thread", ["thread_uid", "internal_date_ms", "uid"], unique=False
        )
    op.create_table(
        "task",
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=True),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=True),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("contact_uid", sa.Uuid(), nullable=False),
        sa.Column("source_email_message_uid", sa.Uuid(), nullable=True),
        sa.Column("owner_uid", sa.Uuid(), nullable=True),
        sa.Column("type_key", sa.String(length=100), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_by_uid", sa.Uuid(), nullable=True),
        sa.Column("source_created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("source_updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("length(trim(text)) > 0", name="ck_mainsequence_crm__task_1"),
        sa.ForeignKeyConstraint(
            ["contact_uid"],
            ["mainsequence_crm.contact.uid"],
            name="fk_mainsequence_crm__task_contact_uid",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["source_email_message_uid"], ["mainsequence_crm.email_message.uid"]
        ),
        sa.PrimaryKeyConstraint("uid"),
        schema="mainsequence_crm",
    )
    with op.batch_alter_table("task", schema="mainsequence_crm") as batch_op:
        batch_op.create_index("ix_mainsequence_crm__task_1", ["contact_uid"], unique=False)
        batch_op.create_index(
            "ix_mainsequence_crm__task_open_due",
            ["owner_uid", "due_at", "uid"],
            unique=False,
            postgresql_where=sa.text("completed_at IS NULL AND archived_at IS NULL"),
            sqlite_where=sa.text("completed_at IS NULL AND archived_at IS NULL"),
        )
        batch_op.create_index(
            "uq_crm_task_open_email",
            ["source_email_message_uid"],
            unique=True,
            postgresql_where=sa.text(
                "source_email_message_uid IS NOT NULL AND completed_at IS NULL AND archived_at IS NULL"
            ),
            sqlite_where=sa.text(
                "source_email_message_uid IS NOT NULL AND completed_at IS NULL AND archived_at IS NULL"
            ),
        )
    op.create_table(
        "campaign_progress",
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("participant_uid", sa.Uuid(), nullable=False),
        sa.Column("step_uid", sa.Uuid(), nullable=False),
        sa.Column("task_uid", sa.Uuid(), nullable=False),
        sa.Column("prompt_assignment", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("state", sa.String(length=20), server_default=sa.text("'open'"), nullable=False),
        sa.Column("outcome_key", sa.String(length=64), nullable=True),
        sa.Column(
            "result",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text(
                "('{}')" if op.get_context().dialect.name == "sqlite" else "('{}'::jsonb)"
            ),
            nullable=False,
        ),
        sa.Column(
            "evidence",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text(
                "('[]')" if op.get_context().dialect.name == "sqlite" else "('[]'::jsonb)"
            ),
            nullable=False,
        ),
        sa.Column("wake_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("blocked_reason", sa.String(length=500), nullable=True),
        sa.Column("prepared_with", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "state IN ('open','waiting','blocked','completed','cancelled')",
            name="ck_mainsequence_crm__campaign_progress_state",
        ),
        sa.ForeignKeyConstraint(
            ["participant_uid"],
            ["mainsequence_crm.campaign_participant.uid"],
            name="fk_mainsequence_crm__campaign_progress_participant",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["step_uid"],
            ["mainsequence_crm.campaign_step.uid"],
            name="fk_mainsequence_crm__campaign_progress_step",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["task_uid"],
            ["mainsequence_crm.task.uid"],
            name="fk_mainsequence_crm__campaign_progress_task",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint(
            "participant_uid", "step_uid", name="uq_mainsequence_crm__campaign_progress_step"
        ),
        sa.UniqueConstraint("task_uid", name="uq_mainsequence_crm__campaign_progress_task"),
        schema="mainsequence_crm",
    )
    with op.batch_alter_table("campaign_progress", schema="mainsequence_crm") as batch_op:
        batch_op.create_index(
            "ix_mainsequence_crm__campaign_progress_wake", ["state", "wake_at"], unique=False
        )
    op.create_table(
        "solution_selling_lead",
        sa.Column("contact_uid", sa.Uuid(), nullable=False),
        sa.Column("profile_uid", sa.Uuid(), nullable=True),
        sa.Column("owner_uid", sa.Uuid(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("next_task_uid", sa.Uuid(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=True),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=True),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('to_contact','contacted','qualified','nurture','disqualified')"
        ),
        sa.CheckConstraint("version > 0"),
        sa.ForeignKeyConstraint(
            ["contact_uid"], ["mainsequence_crm.contact.uid"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["next_task_uid"], ["mainsequence_crm.task.uid"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["profile_uid"],
            ["mainsequence_crm.solution_selling_prospecting_profile.uid"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("contact_uid"),
        schema="mainsequence_crm",
    )
    with op.batch_alter_table("solution_selling_lead", schema="mainsequence_crm") as batch_op:
        batch_op.create_index(
            "ix_mainsequence_crm__ss_lead_status", ["status", "owner_uid"], unique=False
        )
    op.create_table(
        "email_lead_link",
        sa.Column("interaction_uid", sa.Uuid(), nullable=False),
        sa.Column("lead_uid", sa.Uuid(), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=True),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=True),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("version > 0", name="ck_crm_email_lead_link_version"),
        sa.ForeignKeyConstraint(["interaction_uid"], ["mainsequence_crm.interaction.uid"]),
        sa.ForeignKeyConstraint(["lead_uid"], ["mainsequence_crm.solution_selling_lead.uid"]),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("interaction_uid", "lead_uid", name="uq_crm_email_lead_link"),
        schema="mainsequence_crm",
    )
    with op.batch_alter_table("email_lead_link", schema="mainsequence_crm") as batch_op:
        batch_op.create_index(
            "ix_crm_email_lead_link_lead", ["lead_uid", "interaction_uid"], unique=False
        )
    if op.get_context().dialect.name != "sqlite":
        op.create_foreign_key(
            "fk_mainsequence_crm__campaign_entry_step",
            "campaign",
            "campaign_step",
            ["entry_step_uid"],
            ["uid"],
            source_schema="mainsequence_crm",
            referent_schema="mainsequence_crm",
            ondelete="RESTRICT",
        )
    if op.get_context().dialect.name == "sqlite":
        _seed_settings_on_sqlite(op.get_bind())
        _seed_pipeline_on_sqlite(op.get_bind())
    else:
        op.execute(
            "INSERT INTO mainsequence_crm.settings (uid,key,name,default_currency,timezone,configuration,configuration_version,created_at,updated_at)\n    VALUES (gen_random_uuid(),'default','Main Sequence CRM','USD','UTC','{\"company_sectors\":[],\"contact_statuses\":[],\"deal_categories\":[],\"task_types\":[]}'::jsonb,1,NOW(),NOW())"
        )
        op.execute(
            "WITH p AS (\n      INSERT INTO mainsequence_crm.pipeline (uid,created_at,updated_at,version,name,is_default,board_version)\n      VALUES (gen_random_uuid(),NOW(),NOW(),1,'Sales',TRUE,1) RETURNING uid\n    ) INSERT INTO mainsequence_crm.stage (uid,created_at,updated_at,version,pipeline_uid,key,label,position,outcome,is_active)\n    SELECT gen_random_uuid(),NOW(),NOW(),1,p.uid,s.key,s.label,s.position,s.outcome,TRUE FROM p CROSS JOIN\n    (VALUES ('new','New',0,'open'),('qualified','Qualified',1,'open'),('proposal','Proposal',2,'open'),\n    ('negotiation','Negotiation',3,'open'),('won','Won',4,'won'),('lost','Lost',5,'lost')) AS s(key,label,position,outcome)"
        )


def downgrade() -> None:
    if op.get_context().dialect.name != "sqlite":
        op.drop_constraint(
            "fk_mainsequence_crm__campaign_entry_step",
            "campaign",
            schema="mainsequence_crm",
            type_="foreignkey",
        )
    "Downgrade schema."
    with op.batch_alter_table("email_lead_link", schema="mainsequence_crm") as batch_op:
        batch_op.drop_index("ix_crm_email_lead_link_lead")
    op.drop_table("email_lead_link", schema="mainsequence_crm")
    with op.batch_alter_table("solution_selling_lead", schema="mainsequence_crm") as batch_op:
        batch_op.drop_index("ix_mainsequence_crm__ss_lead_status")
    op.drop_table("solution_selling_lead", schema="mainsequence_crm")
    with op.batch_alter_table("campaign_progress", schema="mainsequence_crm") as batch_op:
        batch_op.drop_index("ix_mainsequence_crm__campaign_progress_wake")
    op.drop_table("campaign_progress", schema="mainsequence_crm")
    with op.batch_alter_table("task", schema="mainsequence_crm") as batch_op:
        batch_op.drop_index(
            "uq_crm_task_open_email",
            postgresql_where=sa.text(
                "source_email_message_uid IS NOT NULL AND completed_at IS NULL AND archived_at IS NULL"
            ),
            sqlite_where=sa.text(
                "source_email_message_uid IS NOT NULL AND completed_at IS NULL AND archived_at IS NULL"
            ),
        )
        batch_op.drop_index(
            "ix_mainsequence_crm__task_open_due",
            postgresql_where=sa.text("completed_at IS NULL AND archived_at IS NULL"),
        )
        batch_op.drop_index("ix_mainsequence_crm__task_1")
    op.drop_table("task", schema="mainsequence_crm")
    with op.batch_alter_table("email_message", schema="mainsequence_crm") as batch_op:
        batch_op.drop_index("ix_crm_email_message_thread")
        batch_op.drop_index("ix_crm_email_message_date")
    op.drop_table("email_message", schema="mainsequence_crm")
    with op.batch_alter_table("solution_selling_diagnosis", schema="mainsequence_crm") as batch_op:
        batch_op.drop_index("ix_mainsequence_crm__ss_diagnosis_interaction")
        batch_op.drop_index("ix_mainsequence_crm__ss_diagnosis_assessment")
    op.drop_table("solution_selling_diagnosis", schema="mainsequence_crm")
    with op.batch_alter_table("email_thread", schema="mainsequence_crm") as batch_op:
        batch_op.drop_index("ix_crm_email_thread_sync")
    op.drop_table("email_thread", schema="mainsequence_crm")
    with op.batch_alter_table("solution_selling", schema="mainsequence_crm") as batch_op:
        batch_op.drop_index("ix_mainsequence_crm__solution_selling_company")
    op.drop_table("solution_selling", schema="mainsequence_crm")
    with op.batch_alter_table("note", schema="mainsequence_crm") as batch_op:
        batch_op.drop_index("ix_mainsequence_crm__note_2")
        batch_op.drop_index("ix_mainsequence_crm__note_1")
    op.drop_table("note", schema="mainsequence_crm")
    with op.batch_alter_table("interaction", schema="mainsequence_crm") as batch_op:
        batch_op.drop_index("ix_mainsequence_crm__interaction_deal")
        batch_op.drop_index("ix_mainsequence_crm__interaction_company")
    op.drop_table("interaction", schema="mainsequence_crm")
    with op.batch_alter_table("deal_contact", schema="mainsequence_crm") as batch_op:
        batch_op.drop_index("ix_mainsequence_crm__deal_contact_1")
    op.drop_table("deal_contact", schema="mainsequence_crm")
    with op.batch_alter_table("transfer_row", schema="mainsequence_crm") as batch_op:
        batch_op.drop_index("ix_mainsequence_crm__transfer_row_1")
    op.drop_table("transfer_row", schema="mainsequence_crm")
    with op.batch_alter_table("deal", schema="mainsequence_crm") as batch_op:
        batch_op.drop_index("ix_mainsequence_crm__deal_3")
        batch_op.drop_index("ix_mainsequence_crm__deal_2")
        batch_op.drop_index("ix_mainsequence_crm__deal_1")
    op.drop_table("deal", schema="mainsequence_crm")
    with op.batch_alter_table("contact_tag", schema="mainsequence_crm") as batch_op:
        batch_op.drop_index("ix_mainsequence_crm__contact_tag_1")
    op.drop_table("contact_tag", schema="mainsequence_crm")
    with op.batch_alter_table("contact_company_affiliation", schema="mainsequence_crm") as batch_op:
        batch_op.drop_index(
            "uq_mainsequence_crm__affiliation_primary_current",
            postgresql_where=sa.text("is_primary AND archived_at IS NULL"),
        )
        batch_op.drop_index("ix_mainsequence_crm__affiliation_contact_timeline")
        batch_op.drop_index("ix_mainsequence_crm__affiliation_company_status")
    op.drop_table("contact_company_affiliation", schema="mainsequence_crm")
    with op.batch_alter_table("campaign_transition", schema="mainsequence_crm") as batch_op:
        batch_op.drop_index("ix_mainsequence_crm__campaign_transition_campaign")
    op.drop_table("campaign_transition", schema="mainsequence_crm")
    with op.batch_alter_table("campaign_participant", schema="mainsequence_crm") as batch_op:
        batch_op.drop_index("ix_mainsequence_crm__campaign_participant_eligible")
        batch_op.drop_index("ix_mainsequence_crm__campaign_participant_contact")
    op.drop_table("campaign_participant", schema="mainsequence_crm")
    with op.batch_alter_table("transfer_job", schema="mainsequence_crm") as batch_op:
        batch_op.drop_index("ix_mainsequence_crm__transfer_job_1")
    op.drop_table("transfer_job", schema="mainsequence_crm")
    with op.batch_alter_table("stage", schema="mainsequence_crm") as batch_op:
        batch_op.drop_index("ix_mainsequence_crm__stage_1")
    op.drop_table("stage", schema="mainsequence_crm")
    with op.batch_alter_table("source_identity", schema="mainsequence_crm") as batch_op:
        batch_op.drop_index("ix_mainsequence_crm__source_identity_1")
    op.drop_table("source_identity", schema="mainsequence_crm")
    with op.batch_alter_table("contact", schema="mainsequence_crm") as batch_op:
        batch_op.drop_index("ix_mainsequence_crm__contact_3")
        batch_op.drop_index("ix_mainsequence_crm__contact_2")
        batch_op.drop_index("ix_mainsequence_crm__contact_1")
    op.drop_table("contact", schema="mainsequence_crm")
    op.drop_table("campaign_step_prompt", schema="mainsequence_crm")
    with op.batch_alter_table("campaign_step", schema="mainsequence_crm") as batch_op:
        batch_op.drop_index("ix_mainsequence_crm__campaign_step_campaign")
    op.drop_table("campaign_step", schema="mainsequence_crm")
    op.drop_table("tag", schema="mainsequence_crm")
    op.drop_table("source_connection", schema="mainsequence_crm")
    with op.batch_alter_table(
        "solution_selling_prospecting_profile", schema="mainsequence_crm"
    ) as batch_op:
        batch_op.drop_index("ix_mainsequence_crm__ss_profile_context")
    op.drop_table("solution_selling_prospecting_profile", schema="mainsequence_crm")
    with op.batch_alter_table("solution_selling_prompter", schema="mainsequence_crm") as batch_op:
        batch_op.drop_index("ix_mainsequence_crm__ss_prompter_kind")
    op.drop_table("solution_selling_prompter", schema="mainsequence_crm")
    op.drop_table("settings", schema="mainsequence_crm")
    with op.batch_alter_table("prompt", schema="mainsequence_crm") as batch_op:
        batch_op.drop_index("ix_mainsequence_crm__prompt_updated")
    op.drop_table("prompt", schema="mainsequence_crm")
    with op.batch_alter_table("pipeline", schema="mainsequence_crm") as batch_op:
        batch_op.drop_index(
            "ix_mainsequence_crm__pipeline_default", postgresql_where=sa.text("is_default = true")
        )
    op.drop_table("pipeline", schema="mainsequence_crm")
    with op.batch_alter_table("google_oauth_connection", schema="mainsequence_crm") as batch_op:
        batch_op.drop_index(
            "uq_mainsequence_crm__google_connection_sub_active",
            postgresql_where=sa.text("status <> 'disconnected'"),
        )
        batch_op.drop_index("uq_mainsequence_crm__google_connection_actor")
    op.drop_table("google_oauth_connection", schema="mainsequence_crm")
    with op.batch_alter_table("google_oauth_attempt", schema="mainsequence_crm") as batch_op:
        batch_op.drop_index("ix_mainsequence_crm__google_oauth_attempt_state")
        batch_op.drop_index("ix_mainsequence_crm__google_oauth_attempt_handle")
        batch_op.drop_index("ix_mainsequence_crm__google_oauth_attempt_expiry")
    op.drop_table("google_oauth_attempt", schema="mainsequence_crm")
    with op.batch_alter_table("entity_redirect", schema="mainsequence_crm") as batch_op:
        batch_op.drop_index("ix_mainsequence_crm__entity_redirect_1")
    op.drop_table("entity_redirect", schema="mainsequence_crm")
    op.drop_table("connector_grant_fence", schema="mainsequence_crm")
    with op.batch_alter_table("company", schema="mainsequence_crm") as batch_op:
        batch_op.drop_index("ix_mainsequence_crm__company_3")
        batch_op.drop_index("ix_mainsequence_crm__company_2")
        batch_op.drop_index("ix_mainsequence_crm__company_1")
    op.drop_table("company", schema="mainsequence_crm")
    with op.batch_alter_table("campaign", schema="mainsequence_crm") as batch_op:
        batch_op.drop_index("ix_mainsequence_crm__campaign_status")
    op.drop_table("campaign", schema="mainsequence_crm")
    op.drop_table("base_identity_link", schema="mainsequence_crm")
    with op.batch_alter_table("activity_event", schema="mainsequence_crm") as batch_op:
        batch_op.drop_index("ix_mainsequence_crm__activity_event_2")
        batch_op.drop_index("ix_mainsequence_crm__activity_event_1")
    op.drop_table("activity_event", schema="mainsequence_crm")


PREFIX = "mainsequence_crm__"


def _seed_settings_on_sqlite(bind) -> None:
    """The settings statements above, for local SQLite, with typed binds."""
    uid = sa.bindparam("uid", uuid.uuid4(), type_=sa.Uuid())
    columns = "uid,key,name,default_currency,timezone,configuration,configuration_version,created_at,updated_at"
    statement = sa.text(
        f'''INSERT INTO "{PREFIX}settings" ({columns}) VALUES (:uid,'default','Main Sequence CRM','USD','UTC',:configuration,1,:now,:now)'''
    ).bindparams(
        uid,
        sa.bindparam("now", datetime.now(timezone.utc), type_=sa.DateTime(timezone=True)),
        configuration='{"company_sectors":[],"contact_statuses":[],"deal_categories":[],"task_types":[]}',
    )
    bind.execute(statement)


def _seed_pipeline_on_sqlite(bind) -> None:
    """The default pipeline and stage statements above, for local SQLite."""
    now = sa.bindparam("now", datetime.now(timezone.utc), type_=sa.DateTime(timezone=True))
    pipeline_uid = uuid.uuid4()
    bind.execute(
        sa.text(
            f'''INSERT INTO "{PREFIX}pipeline" (uid,created_at,updated_at,created_by_uid,updated_by_uid,version,name,is_default,board_version) VALUES (:uid,:now,:now,NULL,NULL,1,'Sales',TRUE,1)'''
        ).bindparams(sa.bindparam("uid", pipeline_uid, type_=sa.Uuid()), now)
    )
    for position, (key, label, outcome) in enumerate(
        (
            ("new", "New", "open"),
            ("qualified", "Qualified", "open"),
            ("proposal", "Proposal", "open"),
            ("negotiation", "Negotiation", "open"),
            ("won", "Won", "won"),
            ("lost", "Lost", "lost"),
        )
    ):
        bind.execute(
            sa.text(
                f'INSERT INTO "{PREFIX}stage" (uid,created_at,updated_at,created_by_uid,updated_by_uid,version,pipeline_uid,key,label,position,outcome,is_active) VALUES (:uid,:now,:now,NULL,NULL,1,:pipeline_uid,:key,:label,:position,:outcome,TRUE)'
            ).bindparams(
                sa.bindparam("uid", uuid.uuid4(), type_=sa.Uuid()),
                sa.bindparam("pipeline_uid", pipeline_uid, type_=sa.Uuid()),
                now,
                key=key,
                label=label,
                position=position,
                outcome=outcome,
            )
        )
