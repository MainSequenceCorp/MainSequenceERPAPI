"""Shared REST/MCP email operations under the effective human's CRM authority."""

import uuid

from pydantic import TypeAdapter

from src.erp.crm.repositories.errors import ResourceConflict, ResourceNotFound
from src.erp.crm.services.operations import AccessDenied, validated_model
from src.erp.module_access import admission, require_integration
from src.erp.module_access.collections import collection_admission

from .evidence import MailboxGrant, ProviderMessage
from src.erp.user_preferences.evidence import received
from src.erp.user_preferences.errors import UserPreferencesError
from .models import (
    EmailQuery,
    FollowUp,
    ManualEmailCreate,
    ReceivedEmailImport,
)
from .store import INTERACTION, LEAD

wire = TypeAdapter(dict).dump_python


class EmailOperations:
    def __init__(self, context, *, resources, store=None):
        self.context, self.resources = context, resources
        backend = store if store is not None else resources.emails
        current = collection_admission.get() or admission.get()
        if store is None and current is not None and current.local:
            from .sqlite_store import SQLiteEmailStore
            backend = SQLiteEmailStore(backend.registry)
        self.store = backend

    def _require(self, *capabilities):
        for cap in capabilities:
            self.context.require(cap)

    def _context(self, command):
        contact = self.resources.detail("contacts", command.contact_uid)
        if contact.get("archived_at"):
            raise ResourceConflict("Select an active Contact")
        result = {"contact_uid": str(command.contact_uid), "contact_version": contact["version"],
                  "company_uid": str(command.company_uid) if command.company_uid else None,
                  "deal_uid": str(command.deal_uid) if command.deal_uid else None}
        if command.lead_uid:
            from src.erp.crm.solution_selling.config import solution_selling_enabled
            if not solution_selling_enabled():
                raise ResourceNotFound("Leads are unavailable")
            rows = self.store.context_rows(LEAD, command.lead_uid)
            if not rows or rows[0].get("archived_at") or str(rows[0]["contact_uid"]) != str(command.contact_uid):
                raise ResourceConflict("Select an active Lead for this Contact")
            if rows[0]["version"] != command.expected_lead_version:
                raise ResourceConflict("Lead changed; review the current version")
            result.update(lead_uid=str(command.lead_uid), expected_lead_version=command.expected_lead_version)
        if command.company_uid:
            company = self.resources.detail("companies", command.company_uid)
            if company.get("archived_at"):
                raise ResourceConflict("Select an active Company")
            result["company_version"] = company["version"]
        if command.deal_uid:
            deal = self.resources.detail("deals", command.deal_uid)
            if deal.get("archived_at") or not command.company_uid or str(deal["company_uid"]) != str(command.company_uid):
                raise ValueError("Select the Deal's Company")
            result["deal_version"] = deal["version"]
        if command.interaction_uid:
            rows = self.store.context_rows(INTERACTION, command.interaction_uid)
            if not rows:
                raise ResourceNotFound("Interaction not found")
            interaction = rows[0]
            people = self.store._json(interaction["participants"], expected=list, label="participants")
            if (interaction.get("archived_at") or interaction["kind"] != "email" or
                str(command.contact_uid) not in {str(p.get("contact_uid")) for p in people} or
                any(str(interaction.get(k) or "") != str(result.get(k) or "") for k in ("company_uid", "deal_uid"))):
                raise ResourceConflict("Select an active email Interaction with the same people and context")
            result.update(interaction_uid=str(command.interaction_uid), interaction_version=interaction["version"])
        return result

    def list(self, payload):
        self._require("crm.read")
        return self.store.collection(validated_model(EmailQuery, payload))

    def get(self, uid):
        self._require("crm.read")
        item = self.store.detail(uid)
        thread = self.store.thread(item["thread_uid"])
        item["thread"] = {key: thread[key] for key in ("uid", "version", "actor_uid", "sync_enabled", "sync_after_ms", "last_synced_at")}
        item["audience"] = "shared_crm_readers"
        item["thread"]["can_manage_sync"] = str(thread["actor_uid"]) == str(self.context.actor_uid) and bool(thread["provider_thread_id"])
        item["follow_up"] = self.store.open_task(uid)
        return wire(item, mode="json")

    def create(self, payload):
        self._require("crm.read", "crm.create")
        command = validated_model(ManualEmailCreate, payload)
        context = self._context(command)
        message = command.model_dump(mode="json", exclude={"contact_uid", "company_uid", "deal_uid", "interaction_uid", "lead_uid", "expected_lead_version"})
        message["uid"] = str(uuid.uuid4())
        self.store.persist(self.context.actor_uid, context, [message], source_key=uuid.uuid4().hex, source="manual")
        return self.get(message["uid"])

    def import_message(self, payload):
        self._require("crm.read", "crm.transfer.import", "crm.create")
        command = validated_model(ReceivedEmailImport, payload)
        context = self._context(command)
        actor = self.context.actor_uid
        binding = require_integration(command.binding)["connector_binding"]
        if binding.workflow_key != "crm.gmail-review-and-sync":
            raise AccessDenied("A CRM receipt is required")
        current = admission.get()
        try:
            snapshot = received(current.scope, binding, actor, "commit", command.reference, local=current.local)
            if snapshot.get("record_type") != "email":
                raise ValueError
            grant = MailboxGrant.model_validate({**snapshot["grant"], "binding": binding.key})
            if grant.installation_uid != binding.installation_uid:
                raise ValueError
            message = ProviderMessage.model_validate(snapshot["message"]).model_dump(mode="json")
        except (UserPreferencesError, KeyError, ValueError) as exc:
            raise ResourceConflict("This submitted email is unavailable. Select it again.") from exc
        return self.publish(command, context, grant, message)

    def publish(self, command, context, grant, message, *, operation_uid=None):
        actor = self.context.actor_uid
        key = grant.account_key
        existing = self.store.source_message(key, message["provider_message_id"])
        if existing:
            item = self.get(existing)
            if item.get("archived_at") or (command.interaction_uid and str(item["interaction_uid"]) != str(command.interaction_uid)) or any(str(item.get(k) or "") != str(context.get(k) or "") for k in ("contact_uid", "company_uid", "deal_uid")):
                raise ResourceConflict("This message is already captured with different or archived CRM context")
            if command.lead_uid and str(command.lead_uid) not in item["lead_uids"]:
                thread = self.store.thread(item["thread_uid"])
                self.store.persist(actor, context, [], source_key=key, source="gmail", thread=thread, grant=grant)
                return self.get(existing)
            return wire(item, mode="json")
        thread = self.store.source_thread(key, message["provider_thread_id"])
        if thread:
            original = self.store.context_rows(INTERACTION, thread["interaction_uid"])[0]
            if str(thread["contact_uid"]) != context["contact_uid"] or (command.interaction_uid and str(thread["interaction_uid"]) != str(command.interaction_uid)) or any(str(original.get(k) or "") != str(context.get(k) or "") for k in ("company_uid", "deal_uid")):
                raise ResourceConflict("This conversation is already linked to different CRM context")
            context["interaction_version"] = original["version"]
        message["uid"] = str(operation_uid or uuid.uuid4())
        self._require("crm.read", "crm.transfer.import", "crm.create")
        self.store.persist(actor, context, [message], source_key=key, source="gmail", provider_thread_id=message["provider_thread_id"], thread=thread, grant=grant)
        return self.get(message["uid"])

    def follow_up(self, uid, payload):
        command = validated_model(FollowUp, payload)
        self._require("crm.read", "crm.edit")
        email = self.store.detail(uid)
        existing = self.store.open_task(uid)
        if existing and not command.existing_task_uid:
            command = command.model_copy(update={"existing_task_uid": existing["uid"], "expected_task_version": existing["version"]})
        if not command.existing_task_uid:
            self._require("crm.create")
        if command.owner_uid and not self.context.directory.is_selectable(command.owner_uid):
            raise ValueError("Select an available owner")
        task_uid = self.store.follow_up(self.context.actor_uid, email, command)
        return self.resources.detail("tasks", task_uid)
