"""Receive upstream snapshots under ERP admission and read them under the receiving person's identity."""

import hashlib
import json
from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import UUID, uuid5

from pydantic import Field
from metatables import MetaTableTransactionGuardError
from metatables.compiled_sql.v1 import GuardedStatement
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from .admission import guard_active
from .errors import UserPreferencesError
from .metatables import IntakeReceipt
from .schemas import Input
from .store import configured_store


class EvidenceItem(Input):
    purpose: Literal["source", "resolve", "commit"]
    reference: UUID
    evidence: dict


class Delivery(Input):
    actor_uid: UUID
    installation_uid: UUID
    binding_generation: int = Field(ge=1, strict=True)
    items: list[EvidenceItem] = Field(min_length=1, max_length=100)


def receipt_id(scope, binding, actor, kind, reference):
    parts = (scope, binding.key, binding.installation_uid, binding.generation, actor, kind, reference)
    return hashlib.sha256(json.dumps(list(map(str, parts))).encode()).hexdigest()


def accept(scope, policy, delivery, *, local):
    binding = policy["connector_binding"]
    if (binding.installation_uid, binding.generation) != (delivery.installation_uid, delivery.binding_generation):
        raise UserPreferencesError(409, "binding_changed", "The receiving workflow has changed")
    store = configured_store(local=local)
    guards = guard_active(scope, [binding.workflow.module], store.data_source_uid, local=local, policy_version=policy["version"])
    table = IntakeReceipt.__table__
    now = datetime.now(timezone.utc)
    statements = [*guards, delete(table).where(table.c.environment_uid == scope, table.c.expires_at <= now)]
    for item in delivery.items:
        canonical = json.dumps(item.evidence, sort_keys=True, separators=(",", ":"))
        if len(canonical.encode()) > 131072:
            raise UserPreferencesError(422, "invalid_evidence", "Evidence exceeds the maximum review size")
        reference = uuid5(item.reference, "commit") if item.purpose == "commit" else item.reference
        uid = receipt_id(scope, binding, delivery.actor_uid, item.purpose, reference)
        insert = sqlite_insert if local else pg_insert
        statement = insert(table).values(
            uid=uid, environment_uid=scope, installation_uid=binding.installation_uid, binding_key=binding.key,
            generation=binding.generation, actor_uid=delivery.actor_uid, kind=item.purpose, reference=reference,
            evidence=json.loads(canonical), expires_at=now + timedelta(minutes=10),
        )
        existing = table.c.evidence
        incoming = statement.excluded.evidence
        same = existing == incoming if local else existing.cast(JSONB) == incoming.cast(JSONB)
        retry = statement.on_conflict_do_update(
            index_elements=[table.c.uid], set_={"uid": table.c.uid}, where=same,
        ).returning(table.c.uid)
        statements.append(GuardedStatement(retry, expect_rows=1, label="erp_intake_immutable"))
    try:
        store.write(statements)
    except MetaTableTransactionGuardError as exc:
        if exc.label == "erp_intake_immutable":
            raise UserPreferencesError(409, "reference_conflict", "This reference already identifies different evidence") from exc
        raise UserPreferencesError(409, "binding_changed", "The receiving workflow changed during delivery") from exc
    return {"accepted": len(delivery.items), "receipts": {item.purpose: str(uuid5(item.reference, "commit") if item.purpose == "commit" else item.reference) for item in delivery.items}}


def received(scope, binding, actor, purpose, reference, *, local):
    table = IntakeReceipt.__table__
    uid = receipt_id(scope, binding, actor, purpose, reference)
    row = configured_store(local=local).one(select(table.c.evidence).where(
        table.c.uid == uid, table.c.environment_uid == scope, table.c.actor_uid == actor,
        table.c.expires_at > datetime.now(timezone.utc),
    ))
    if not row:
        raise UserPreferencesError(409, "review_expired", "Select the source again to submit current evidence")
    return row["evidence"]


def pending(scope, binding, actor, *, local):
    table = IntakeReceipt.__table__
    rows = configured_store(local=local).rows(select(table.c.reference, table.c.kind, table.c.evidence).where(
        table.c.environment_uid == scope, table.c.actor_uid == actor, table.c.binding_key == binding.key,
        table.c.installation_uid == binding.installation_uid, table.c.generation == binding.generation,
        table.c.kind.in_(["resolve", "source"]), table.c.expires_at > datetime.now(timezone.utc),
    ).order_by(table.c.expires_at.desc()), limit=100)
    return [{**row, "commit_reference": str(uuid5(UUID(str(row["reference"])), "commit"))} for row in rows]
