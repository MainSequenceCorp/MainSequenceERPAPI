"""Reuse persisted CRM source identities across intake workflows."""

from datetime import UTC, datetime
from uuid import NAMESPACE_URL, UUID, uuid5

from sqlalchemy import select

from metatables.compiled_sql.v1 import GuardedStatement, dialect_insert
from src.erp.crm.base_adoption.reads import table

from src.erp.user_preferences.integrations import provenance_adapter


def source_account_uid(store, account_key: str, registration) -> UUID:
    adapter_id = provenance_adapter(registration.connector_key)
    source = table("source_connection")
    rows = store.read(
        select(source.c.uid).where(
            source.c.adapter_id == adapter_id,
            source.c.source_account_key == account_key,
        )
    )
    if rows:
        return UUID(str(rows[0]["uid"]))
    return uuid5(NAMESPACE_URL, f"mainsequence-crm:{adapter_id}:{account_key}")


def source_account_for_write(store, actor: UUID, account_key: str, registration):
    uid = source_account_uid(store, account_key, registration)
    adapter_id = provenance_adapter(registration.connector_key)
    source = table("source_connection")
    now = datetime.now(UTC)
    ensure = (
        dialect_insert(source)
        .values(
            uid=uid,
            created_at=now,
            updated_at=now,
            created_by_uid=actor,
            updated_by_uid=actor,
            version=1,
            name=registration.connector_key,
            adapter_id=adapter_id,
            source_account_key=account_key,
            configuration={},
        )
        .on_conflict_do_nothing(index_elements=[source.c.adapter_id, source.c.source_account_key])
    )
    lock = GuardedStatement(
        select(source.c.uid)
        .where(
            source.c.uid == uid,
            source.c.adapter_id == adapter_id,
            source.c.source_account_key == account_key,
        )
        .with_for_update(),
        expect_rows=1,
        label="connector_source_account",
    )
    return uid, [ensure, lock]
