"""Reviewed contact creation joins Base and source attribution atomically."""

from datetime import datetime, timezone
from uuid import UUID, uuid4

from sqlalchemy import insert

from src.erp.crm.contracts import normalized_create
from src.erp.crm.repositories.errors import ResourceConflict
from src.erp.crm.repositories.resources.writes import ResourceMutations

from .reads import table
from .resources import Resources, common, typed_values


def plan_contact_import(
    store,
    *,
    actor_uid,
    source_connection_uid,
    source_name,
    external_id,
    payload_hash,
    action,
    target_uid,
    expected_version,
    values,
    adopted,
    operation_uid=None,
):
    actor, source = UUID(str(actor_uid)), UUID(str(source_connection_uid))
    steps = []
    resources = Resources(store)
    if action == "create":
        if target_uid is not None:
            raise ValueError("Create cannot specify a target")
        payload = normalized_create("contact", values)
        if adopted:
            creation, uid = resources.plan_create("contacts", actor, payload)
            steps.extend(creation[:-1])  # The import activity below records this command.
        else:
            uid = uuid4()
            target = table("contact")
            row = ResourceMutations._create_values("contacts", payload, actor)
            steps.append(insert(target).values(**common(uid, actor), **typed_values(target, row)))
        version = 1
    elif action == "link":
        if target_uid is None:
            raise ValueError("Link requires a CRM target")
        uid = UUID(str(target_uid))
        existing = resources.reads.raw("contacts", uid)
        version = existing["version"]
        if expected_version is not None and version != expected_version:
            raise ResourceConflict("The reviewed contact changed")
        steps.append(resources.guard("contact", uid, version, active=True))
    else:
        raise ValueError("Contact updates require the CRM contact editor")
    now, command = datetime.now(timezone.utc), operation_uid or uuid4()
    steps.extend(
        [
            insert(table("source_identity")).values(
                uid=uuid4(),
                source_connection_uid=source,
                entity_type="contact",
                external_id=external_id,
                target_uid=uid,
                source_payload_hash=payload_hash,
                source_updated_at=None,
                last_imported_target_version=version,
                last_import_job_uid=command,
                created_at=now,
                updated_at=now,
            ),
            insert(table("activity_event")).values(
                uid=uuid4(),
                entity_type="contact",
                entity_uid=uid,
                kind="imported",
                occurred_at=now,
                recorded_at=now,
                actor_uid=actor,
                origin="import",
                command_uid=command,
                summary="Reviewed contact import",
                changes={},
                source_attribution={"source": source_name},
            ),
        ]
    )
    return steps, uid
