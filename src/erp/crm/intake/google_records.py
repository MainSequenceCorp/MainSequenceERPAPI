"""Read-only Google matching and insert-only CRM commands for the registered connector."""

import hashlib
import json
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from src.erp.crm.emails.evidence import MailboxGrant, ProviderMessage
from src.erp.crm.emails.models import EmailContext
from src.erp.crm.intake.calendar_intake import (
    CalendarDecision,
    CalendarEvent,
    CalendarIntake,
    RedeemedCalendarEvent,
)
from src.erp.crm.intake.connector import (
    AccountKey,
    ConnectorBinding,
    ContactDecision,
    RedeemedContact,
)
from src.erp.crm.intake.connector_intake import ContactsIntake, IntakeStore, grant_fence_query
from src.erp.crm.intake.contacts_source import ContactCandidate, ContactProposal
from src.erp.crm.models.queries import QueryScope
from src.erp.crm.platform.catalog import configured_registry
from src.erp.crm.repositories.errors import ResourceConflict
from src.erp.crm.services.operations import CRMOperations

BINDINGS = {
    "contact": "crm.google-contacts",
    "correspondent": "crm.google-gmail",
    "event": "crm.google-calendar",
    "message": "crm.google-gmail",
}


class Publication(EmailContext):
    contact_version: int = Field(gt=0)
    company_version: int | None = Field(default=None, gt=0)
    deal_version: int | None = Field(default=None, gt=0)
    audience: Literal["shared_crm_readers"]

    @model_validator(mode="after")
    def selected_context(self):
        if (
            self.interaction_uid
            or self.lead_uid
            or any(
                bool(getattr(self, key + "_uid")) != bool(getattr(self, key + "_version"))
                for key in ("company", "deal")
            )
        ):
            raise ValueError("Each selected destination requires a current version")
        return self


def message_hash(message):
    data = {key: message[key] for key in ProviderMessage.model_fields}
    if data["sent_at"]:
        stamp = datetime.fromisoformat(data["sent_at"])
        data["sent_at"] = stamp.replace(tzinfo=stamp.tzinfo or UTC).astimezone(UTC)
    data = ProviderMessage.model_validate(data).model_dump(mode="json")
    return hashlib.sha256(
        json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    ).hexdigest()


class GoogleRecordCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")
    actor_uid: UUID
    binding_generation: int = Field(gt=0)
    grant: MailboxGrant
    kind: Literal["contact", "correspondent", "event", "message"]
    phase: Literal["options", "inspect", "insert", "reconcile"]
    operation_uid: UUID
    external_id: str = Field(min_length=1, max_length=2048)
    fingerprint: AccountKey
    email: str | None = Field(default=None, max_length=320)
    resource: Literal["contacts", "interactions", "companies", "deals"] = "contacts"
    search: str = Field(default="", max_length=250)
    company_uid: UUID | None = None
    page: int = Field(default=0, ge=0)
    action: Literal["create", "link"] = "create"
    target_uid: UUID | None = None
    target_version: int | None = Field(default=None, gt=0)
    participant_uid: UUID | None = None
    participant_version: int | None = Field(default=None, gt=0)
    subject: str | None = Field(default=None, min_length=1, max_length=255)
    values: ContactProposal | None = None
    candidate: CalendarEvent | ContactCandidate | None = None
    publication: Publication | None = None
    message: ProviderMessage | None = None

    @model_validator(mode="after")
    def selected(self):
        if self.grant.binding != BINDINGS[self.kind]:
            raise ValueError("Source does not belong to this binding")
        if self.message and (self.kind != "message" or self.phase != "insert"):
            raise ValueError("Only a confirmed email publication accepts a message")
        if self.candidate and (
            self.phase != "insert" or self.candidate.external_id != self.external_id
        ):
            raise ValueError("The candidate must match the selected insert")
        if self.phase == "insert":
            if bool(self.participant_uid) != bool(self.participant_version):
                raise ValueError("A selected participant requires its current version")
            if self.kind == "message":
                if (
                    not self.message
                    or not self.publication
                    or self.message.provider_message_id != self.external_id
                    or message_hash(self.message.model_dump(mode="json")) != self.fingerprint
                ):
                    raise ValueError("The exact message and shared destination are required")
            elif (
                not self.candidate
                or self.candidate.source
                != {"contact": "contacts", "correspondent": "gmail", "event": "calendar"}[self.kind]
            ):
                raise ValueError("The reviewed source is required")
            elif (
                hashlib.sha256(
                    json.dumps(
                        self.candidate.model_dump(mode="json"),
                        sort_keys=True,
                        separators=(",", ":"),
                    ).encode()
                ).hexdigest()
                != self.fingerprint
            ):
                raise ValueError("The source does not match the reviewed fingerprint")
            elif self.action == "link" and not (self.target_uid and self.target_version):
                raise ValueError("Link requires a versioned target")
        return self


def run(command, registration, scope, context, *, local):
    actor, grant = command.actor_uid, command.grant
    context.require("crm.read")
    context.require("crm.transfer.import")
    registry = configured_registry()
    store = IntakeStore(registry)
    if not store.read(
        grant_fence_query(
            scope,
            registration.key,
            grant.installation_uid,
            grant.connection_uid,
            actor,
            grant.account_key,
            grant.generation,
        )
    ):
        raise ResourceConflict("This Google connection is closed")
    crm = CRMOperations(context)
    if command.phase == "options":
        return destination_options(command, crm)
    if command.kind == "message":
        return publish_email(command, crm)
    binding = ConnectorBinding.from_registration(registration, local=local)
    details = {
        **grant.model_dump(exclude={"binding"}),
        "adapter_id": "google-workspace-v1",
        "external_id": command.external_id,
        "payload_hash": command.fingerprint,
        "email": command.email,
        "candidate": command.candidate,
    }
    if command.kind == "event":
        intake = CalendarIntake(binding, scope, registry)
        claim = RedeemedCalendarEvent.model_validate(details)
    else:
        intake = ContactsIntake(binding, scope, registry=registry, workflow=registration.key)
        claim = RedeemedContact.model_validate(details)
    found = intake.inspect(actor, claim)
    if found["existing_target_uid"]:
        if (
            found["existing_target_archived"]
            or found["source_hash"] != command.fingerprint
            or (command.target_uid and str(command.target_uid) != str(found["existing_target_uid"]))
        ):
            return {
                "status": "conflict",
                "reason": "This source is associated with an archived or different record, or its contents have changed.",
            }
        return {
            "status": "confirmed"
            if str(found["operation_uid"]) == str(command.operation_uid)
            else "already_exists",
            "target_uid": found["existing_target_uid"],
        }
    matches = found.get("matched_contacts", [])
    if command.phase != "insert":
        return {"status": "ready", "matches": matches}
    if command.action == "create":
        context.require("crm.create")
    decision = {
        "binding": registration.key,
        "action": command.action,
        "target_uid": command.target_uid,
        "expected_version": command.target_version,
    }
    if command.kind == "event":
        participants = []
        if command.action == "create":
            if command.participant_uid:
                person = crm.get_resource("contacts", command.participant_uid)
                if person.get("archived_at") or person["version"] != command.participant_version:
                    raise ResourceConflict("The selected meeting participant changed")
                participants.append({"contact_uid": command.participant_uid, "role": "attendee"})
            elif claim.candidate.organizer:
                participants.append({"email": claim.candidate.organizer, "role": "organizer"})
            else:
                raise ValueError("Choose a meeting participant")
        action = CalendarDecision(**decision, subject=command.subject, participants=participants)
        result = intake.apply(
            actor,
            action,
            claim,
            operation_uid=command.operation_uid,
            participant_version=command.participant_version if participants else None,
        )
    else:
        action = ContactDecision(**decision, values=command.values)
        result = intake.apply(actor, action, claim, operation_uid=command.operation_uid)
    return {"status": "confirmed", "target_uid": result["target_uid"]}


def destination_options(command, crm):
    permitted = {
        "contact": {"contacts"},
        "correspondent": {"contacts"},
        "event": {"contacts", "interactions"},
        "message": {"contacts", "companies", "deals"},
    }
    if command.resource not in permitted[command.kind]:
        raise ValueError("Choose a destination supported by this source")
    filters = {}
    if command.resource == "deals":
        if not command.company_uid:
            raise ValueError("Choose a Company before searching for a Deal")
        filters["company_uid"] = str(command.company_uid)
    query = QueryScope(
        search=command.search or None, page_index=command.page, page_size=25, filters=filters
    )
    page = (
        crm.list_records(
            "interactions",
            page_index=query.page_index,
            page_size=query.page_size,
            search=query.search,
            filters={},
        )
        if command.resource == "interactions"
        else crm.list_resources(command.resource, query)
    )
    return {
        "items": [
            {
                "uid": row["uid"],
                "version": row["version"],
                "display_name": row.get("display_name")
                or row.get("subject")
                or row.get("name")
                or "Unnamed record",
            }
            for row in page["items"]
            if not row.get("archived_at")
        ],
        "more": len(page["items"]) == query.page_size,
    }


def publish_email(command, crm):
    grant = command.grant
    ops = crm.emails
    existing = ops.store.source_message(grant.account_key, command.external_id)
    if existing:
        saved = ops.get(existing)
        thread = ops.store.thread(saved["thread_uid"])
        stored_hash = message_hash({**saved, "provider_thread_id": thread["provider_thread_id"]})
        if stored_hash != command.fingerprint:
            return {
                "status": "conflict",
                "reason": "The previously published email differs from this selection.",
            }
        if (
            saved.get("archived_at")
            or thread.get("archived_at")
            or (
                command.publication
                and any(
                    str(saved.get(key) or "") != str(getattr(command.publication, key) or "")
                    for key in ("contact_uid", "company_uid", "deal_uid")
                )
            )
        ):
            return {
                "status": "conflict",
                "reason": "This email already has a different or archived CRM destination.",
            }
        return {
            "status": "confirmed"
            if str(existing) == str(command.operation_uid)
            else "already_exists",
            "target_uid": str(existing),
        }
    if command.phase != "insert":
        return {"status": "ready"}
    crm.context.require("crm.create")
    destination = ops._context(command.publication)
    for name in ("contact", "company", "deal"):
        if destination.get(name + "_version") != getattr(command.publication, name + "_version"):
            raise ResourceConflict(f"The selected {name} changed")
    saved = ops.publish(
        command.publication,
        destination,
        grant,
        command.message.model_dump(mode="json"),
        operation_uid=command.operation_uid,
    )
    return {"status": "confirmed", "target_uid": saved["uid"]}
