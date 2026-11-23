"""Local SQLite rendition of CRM's governed email reads and atomic commands."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import String, cast, func, insert, literal, or_, select, update

from metatables import MetaTable, MetaTableTransactionGuardError
from metatables.compiled_sql.v1 import (
    GuardedStatement,
    compile_sqlalchemy_statement,
    compile_sqlalchemy_statements,
    dialect_insert,
)
from src.erp.collections import read_page
from src.erp.crm.base_adoption.reads import table
from src.erp.crm.intake.connector_intake import grant_fence_query
from src.erp.crm.repositories.errors import ResourceConflict, ResourceNotFound
from src.erp.module_access import admission, execute_write, guard_write

from .store import INTERACTION, LEAD, EmailStore


def uuid_value(value):
    return uuid.UUID(str(value)) if value else None


def versioned(uid, actor, stamp):
    return {
        "uid": uid,
        "created_at": stamp,
        "updated_at": stamp,
        "created_by_uid": actor,
        "updated_by_uid": actor,
        "version": 1,
    }


def timestamp(value):
    return datetime.fromisoformat(value) if isinstance(value, str) else value


def active_row(relation, uid, *conditions):
    return select(relation.c.uid).where(
        relation.c.uid == uuid_value(uid),
        relation.c.archived_at.is_(None),
        *conditions,
    )


def audit_values(actor, uid, kind, summary, *, origin="live", entity_type="contact"):
    stamp = datetime.now(UTC)
    return {
        "uid": uuid.uuid4(),
        "entity_type": entity_type,
        "entity_uid": uid,
        "kind": kind,
        "occurred_at": stamp,
        "recorded_at": stamp,
        "actor_uid": actor,
        "origin": origin,
        "command_uid": uuid.uuid4(),
        "summary": summary,
    }


def email_fence(actor, grant, scope=None):
    return grant_fence_query(
        scope or admission.get().scope,
        grant.binding,
        grant.installation_uid,
        grant.connection_uid,
        actor,
        grant.account_key,
        grant.generation,
    )


class SQLiteEmailStore(EmailStore):
    def read(self, statement, *, max_rows=100):
        result = MetaTable.execute_operation(
            compile_sqlalchemy_statement(
                statement,
                operation="select",
                data_source_uid=self.registry.data_source_uid,
                limits={"max_rows": max_rows, "statement_timeout_ms": 15000},
            )
        )
        return result["rows"]

    def write(self, steps, conflict):
        source = self.registry.data_source_uid
        try:
            execute_write(
                compile_sqlalchemy_statements(
                    guard_write("crm", source, steps),
                    operation="update",
                    data_source_uid=source,
                    limits={"max_rows": 100, "statement_timeout_ms": 15000},
                )
            )
        except MetaTableTransactionGuardError as exc:
            raise ResourceConflict(conflict) from exc

    def context_rows(self, table_name, uid):
        relation = table({LEAD: "solution_selling_lead", INTERACTION: "interaction"}[table_name])
        return self.read(select(relation).where(relation.c.uid == uuid_value(uid)))

    def thread(self, uid):
        relation = table("email_thread")
        rows = self.read(select(relation).where(relation.c.uid == uuid_value(uid)))
        if not rows:
            raise ResourceNotFound("Email conversation not found")
        return rows[0]

    def source_thread(self, source_key, provider_thread_id):
        relation = table("email_thread")
        rows = self.read(
            select(relation).where(
                relation.c.source_key == source_key,
                relation.c.provider_thread_id == provider_thread_id,
            )
        )
        return rows[0] if rows else None

    def source_message(self, source_key, message_id):
        relation = table("email_message")
        rows = self.read(
            select(relation.c.uid).where(
                relation.c.source_key == source_key, relation.c.provider_message_id == message_id
            )
        )
        return rows[0]["uid"] if rows else None

    def detail(self, uid):
        msg, thread, interaction, links = (
            table(name)
            for name in ("email_message", "email_thread", "interaction", "email_lead_link")
        )
        rows = self.read(
            select(
                msg,
                thread.c.contact_uid,
                thread.c.interaction_uid,
                interaction.c.company_uid,
                interaction.c.deal_uid,
            )
            .select_from(
                msg.join(thread, thread.c.uid == msg.c.thread_uid).join(
                    interaction, interaction.c.uid == thread.c.interaction_uid
                )
            )
            .where(msg.c.uid == uuid_value(uid))
        )
        if not rows:
            raise ResourceNotFound("Email not found")
        item = rows[0]
        item["lead_uids"] = [
            str(row["lead_uid"])
            for row in self.read(
                select(links.c.lead_uid).where(
                    links.c.interaction_uid == uuid_value(item["interaction_uid"]),
                    links.c.archived_at.is_(None),
                )
            )
        ]
        item["possible_duplicate"] = bool(
            item.get("rfc_message_id")
            and self.read(
                select(msg.c.uid)
                .where(
                    msg.c.rfc_message_id == item["rfc_message_id"],
                    msg.c.source_key != item["source_key"],
                    msg.c.archived_at.is_(None),
                )
                .limit(1)
            )
        )
        return item

    def collection(self, query):
        msg, thread, interaction, links = (
            table(name)
            for name in ("email_message", "email_thread", "interaction", "email_lead_link")
        )
        predicate = [
            msg.c.archived_at.is_(None),
            thread.c.archived_at.is_(None),
            interaction.c.archived_at.is_(None),
        ]
        for name, value in query.filters.model_dump(exclude_none=True).items():
            if name == "lead_uid":
                predicate.append(
                    select(links.c.uid)
                    .where(
                        links.c.interaction_uid == thread.c.interaction_uid,
                        links.c.lead_uid == value,
                        links.c.archived_at.is_(None),
                    )
                    .exists()
                )
                continue
            relation = (
                interaction
                if name in {"company_uid", "deal_uid"}
                else msg
                if name == "thread_uid"
                else thread
            )
            predicate.append(relation.c[name] == value)
        if query.search:
            term = (
                query.search.casefold()
                .replace("\\", "\\\\")
                .replace("%", "\\%")
                .replace("_", "\\_")
            )
            predicate.append(
                or_(
                    *(
                        func.lower(cast(msg.c[name], String)).like(f"%{term}%", escape="\\")
                        for name in ("subject", "sender", "to", "cc", "body_text")
                    )
                )
            )
        joined = msg.join(thread, thread.c.uid == msg.c.thread_uid).join(
            interaction, interaction.c.uid == thread.c.interaction_uid
        )
        key = query.ordering.removeprefix("-")
        ordering = msg.c[key].desc() if query.ordering.startswith("-") else msg.c[key].asc()
        return read_page(
            self,
            msg,
            predicate,
            (ordering.nulls_last(), msg.c.uid),
            page_index=query.page_index,
            page_size=query.page_size,
            match_from=joined,
            from_clause=joined,
            projection=(
                msg.c.uid, msg.c.version, msg.c.thread_uid, msg.c.sender, msg.c.subject,
                msg.c.sent_at, msg.c.source, msg.c.body_state, msg.c.original_url,
                msg.c.created_by_uid, thread.c.actor_uid.label("mailbox_owner_uid"),
                thread.c.sync_enabled, thread.c.contact_uid, thread.c.interaction_uid,
                interaction.c.company_uid, interaction.c.deal_uid,
            ),
        )

    def persist(
        self,
        actor,
        context,
        messages,
        *,
        source_key,
        source,
        provider_thread_id=None,
        thread=None,
        grant=None,
        selected_only=False,
    ):
        actor, contact_uid = uuid_value(actor), uuid_value(context["contact_uid"])
        stamp = datetime.now(UTC)
        msg, threads, interaction, links, audit = (
            table(name)
            for name in (
                "email_message",
                "email_thread",
                "interaction",
                "email_lead_link",
                "activity_event",
            )
        )
        contact = table("contact")
        must_match = lambda statement: GuardedStatement(
            statement, expect_rows=1, label="email_capture_scope"
        )
        steps = [
            must_match(
                active_row(contact, contact_uid, contact.c.version == context["contact_version"])
            )
        ]
        if source == "gmail":
            if grant is None or grant.account_key != source_key:
                raise ResourceConflict("The Gmail connection does not own this history")
            steps.append(must_match(email_fence(actor, grant)))
        if context.get("lead_uid"):
            lead = table("solution_selling_lead")
            steps.append(
                must_match(
                    active_row(
                        lead,
                        context["lead_uid"],
                        lead.c.contact_uid == contact_uid,
                        lead.c.version == context["expected_lead_version"],
                    )
                )
            )
        if context.get("company_uid"):
            company = table("company")
            steps.append(
                must_match(
                    active_row(
                        company,
                        context["company_uid"],
                        company.c.version == context["company_version"],
                    )
                )
            )
        if context.get("deal_uid"):
            deal = table("deal")
            steps.append(
                must_match(
                    active_row(
                        deal,
                        context["deal_uid"],
                        deal.c.version == context["deal_version"],
                        deal.c.company_uid == uuid_value(context["company_uid"]),
                    )
                )
            )
        interaction_uid = uuid_value(
            thread["interaction_uid"] if thread else context.get("interaction_uid")
        )
        if interaction_uid:
            rows = self.context_rows(INTERACTION, interaction_uid)
            if (
                not rows
                or rows[0].get("archived_at")
                or rows[0]["kind"] != "email"
                or str(contact_uid)
                not in {
                    str(person.get("contact_uid"))
                    for person in self._json(
                        rows[0]["participants"], expected=list, label="participants"
                    )
                }
            ):
                raise ResourceConflict(
                    "Email Interaction or participants changed; review the current records"
                )
            expected = context.get("interaction_version", rows[0]["version"])
            steps.append(
                must_match(
                    active_row(interaction, interaction_uid, interaction.c.version == expected)
                )
            )
        else:
            interaction_uid = uuid.uuid4()
            subject = (messages[0]["subject"] if messages else "Email conversation")[:255]
            steps.append(
                insert(interaction).values(
                    **versioned(interaction_uid, actor, stamp),
                    company_uid=uuid_value(context.get("company_uid")),
                    deal_uid=uuid_value(context.get("deal_uid")),
                    participants=[{"contact_uid": str(contact_uid), "role": "attendee"}],
                    subject=subject or "Email conversation",
                    kind="email",
                    status="completed",
                    occurred_at=timestamp(messages[0]["sent_at"]) if messages else None,
                )
            )
        if thread:
            thread_uid = uuid_value(thread["uid"])
            predicates = [
                threads.c.uid == thread_uid,
                threads.c.version == thread["version"],
                threads.c.archived_at.is_(None),
            ]
            changes = {
                "version": threads.c.version + 1,
                "updated_at": stamp,
                "updated_by_uid": actor,
            }
            if selected_only:
                predicates.extend(self._selection(threads, actor, thread)[1:])
                changes["last_synced_at"] = stamp
            steps.append(
                must_match(
                    update(threads).where(*predicates).values(**changes).returning(threads.c.uid)
                )
            )
        else:
            thread_uid = uuid.uuid4()
            steps.append(
                insert(threads).values(
                    **versioned(thread_uid, actor, stamp),
                    interaction_uid=interaction_uid,
                    contact_uid=contact_uid,
                    source_key=source_key,
                    provider_thread_id=provider_thread_id,
                    actor_uid=actor,
                    sync_enabled=False,
                )
            )
        if context.get("lead_uid"):
            steps.append(
                dialect_insert(links)
                .values(
                    **versioned(uuid.uuid4(), actor, stamp),
                    interaction_uid=interaction_uid,
                    lead_uid=uuid_value(context["lead_uid"]),
                )
                .on_conflict_do_nothing(index_elements=[links.c.interaction_uid, links.c.lead_uid])
            )
        inserted = []
        for message in messages:
            if selected_only and message["internal_date_ms"] < thread["sync_after_ms"]:
                raise ResourceConflict("Message precedes the selected synchronization boundary")
            uid = uuid_value(message["uid"])
            inserted.append(uid)
            values = {
                name: message.get(name)
                for name in (
                    "provider_message_id",
                    "rfc_message_id",
                    "sender",
                    "to",
                    "cc",
                    "subject",
                    "internal_date_ms",
                    "body_text",
                    "body_state",
                    "original_url",
                )
            }
            steps.append(
                dialect_insert(msg)
                .values(
                    **versioned(uid, actor, stamp),
                    thread_uid=thread_uid,
                    source_key=source_key,
                    source=source,
                    sent_at=timestamp(message.get("sent_at")),
                    **values,
                )
                .on_conflict_do_nothing(
                    index_elements=[msg.c.source_key, msg.c.provider_message_id]
                )
            )
        event = audit_values(
            actor,
            contact_uid,
            "email_captured",
            "Saved email history",
            origin="import" if source == "gmail" else "live",
        )
        count = (
            select(func.count()).select_from(msg).where(msg.c.uid.in_(inserted)).scalar_subquery()
            if inserted
            else literal(0)
        )
        changes = func.json_object(
            "messages_added",
            count,
            "thread_uid",
            str(thread_uid),
            "lead_uid",
            context.get("lead_uid"),
            "audience",
            "shared_crm_readers",
        )
        steps.append(
            insert(audit).from_select(
                [*event, "changes"],
                select(
                    *(literal(value, type_=audit.c[key].type) for key, value in event.items()),
                    changes,
                ),
            )
        )
        self.write(steps, "Email context or selected sync changed; read the saved version")
        return str(thread_uid)

    def set_sync(self, actor, thread, enabled, grant=None):
        actor = uuid_value(actor)
        stamp = datetime.now(UTC)
        threads, audit = table("email_thread"), table("activity_event")
        uid = uuid_value(thread["uid"])
        steps = []
        if enabled:
            if grant is None or grant.account_key != thread["source_key"]:
                raise ResourceConflict("The Gmail connection does not own this thread")
            steps.append(
                GuardedStatement(email_fence(actor, grant), expect_rows=1, label="email_grant")
            )
        cutoff = (
            int(stamp.timestamp() * 1000)
            if enabled and not thread["sync_enabled"]
            else thread["sync_after_ms"]
        )
        changed = (
            update(threads)
            .where(
                threads.c.uid == uid,
                threads.c.version == thread["version"],
                threads.c.actor_uid == actor,
                threads.c.archived_at.is_(None),
                threads.c.provider_thread_id.is_not(None),
            )
            .values(
                sync_enabled=enabled,
                sync_after_ms=cutoff,
                version=threads.c.version + 1,
                updated_by_uid=actor,
                updated_at=stamp,
            )
            .returning(threads.c.uid)
        )
        steps.append(GuardedStatement(changed, expect_rows=1, label="email_selection"))
        steps.append(
            insert(audit).values(
                **audit_values(
                    actor,
                    uuid_value(thread["contact_uid"]),
                    "email_sync_selection",
                    "Changed selected email synchronization",
                ),
                changes={"thread_uid": str(uid), "enabled": enabled},
            )
        )
        self.write(steps, "Email sync selection changed; read the saved version")
        return self.thread(uid)

    @staticmethod
    def _selection(threads, actor, thread):
        return (
            threads.c.uid == uuid_value(thread["uid"]),
            threads.c.actor_uid == uuid_value(actor),
            threads.c.version == thread["version"],
            threads.c.sync_enabled,
            threads.c.archived_at.is_(None),
            threads.c.provider_thread_id == thread["provider_thread_id"],
            threads.c.sync_after_ms == thread["sync_after_ms"],
            threads.c.source_key == thread["source_key"],
        )

    def validate_selection(self, actor, thread, grant, *, scope=None):
        relation = table("email_thread")
        if grant.account_key != thread["source_key"] or not self.read(
            select(relation.c.uid).where(
                *self._selection(relation, actor, thread), email_fence(actor, grant, scope).exists()
            )
        ):
            raise ResourceConflict("Selected thread or Google connection changed")

    def selected(self, actor):
        relation = table("email_thread")
        return self.read(
            select(relation)
            .where(
                relation.c.actor_uid == uuid_value(actor),
                relation.c.sync_enabled,
                relation.c.archived_at.is_(None),
            )
            .order_by(relation.c.last_synced_at.nulls_first(), relation.c.uid)
            .limit(5)
        )

    def known_message_ids(self, thread_uid):
        relation = table("email_message")
        return {
            row["provider_message_id"]
            for row in self.read(
                select(relation.c.provider_message_id).where(
                    relation.c.thread_uid == uuid_value(thread_uid)
                ),
                max_rows=10000,
            )
        }

    def open_task(self, message_uid):
        task = table("task")
        rows = self.read(
            select(task.c.uid, task.c.version)
            .where(
                task.c.source_email_message_uid == uuid_value(message_uid),
                task.c.completed_at.is_(None),
                task.c.archived_at.is_(None),
            )
            .order_by(task.c.uid)
            .limit(1)
        )
        return rows[0] if rows else None

    def follow_up(self, actor, email, command):
        actor = uuid_value(actor)
        email_uid, contact_uid = uuid_value(email["uid"]), uuid_value(email["contact_uid"])
        message, thread, contact = (
            table(name) for name in ("email_message", "email_thread", "contact")
        )
        task, lead, audit = (
            table(name) for name in ("task", "solution_selling_lead", "activity_event")
        )
        eligible = (
            select(message.c.uid)
            .select_from(
                message.join(thread, thread.c.uid == message.c.thread_uid).join(
                    contact, contact.c.uid == thread.c.contact_uid
                )
            )
            .where(
                message.c.uid == email_uid,
                thread.c.contact_uid == contact_uid,
                message.c.archived_at.is_(None),
                thread.c.archived_at.is_(None),
                contact.c.archived_at.is_(None),
            )
        )
        steps = [GuardedStatement(eligible, expect_rows=1, label="follow_up_email")]
        uid = command.existing_task_uid or uuid.uuid4()
        stamp = datetime.now(UTC)
        if command.existing_task_uid:
            change = (
                update(task)
                .where(
                    task.c.uid == uid,
                    task.c.version == command.expected_task_version,
                    task.c.contact_uid == contact_uid,
                    task.c.archived_at.is_(None),
                    task.c.completed_at.is_(None),
                    or_(
                        task.c.source_email_message_uid.is_(None),
                        task.c.source_email_message_uid == email_uid,
                    ),
                )
                .values(
                    source_email_message_uid=email_uid,
                    version=task.c.version + 1,
                    updated_by_uid=actor,
                    updated_at=stamp,
                )
            )
        else:
            change = insert(task).values(
                **versioned(uid, actor, stamp),
                contact_uid=contact_uid,
                source_email_message_uid=email_uid,
                owner_uid=command.owner_uid,
                type_key="follow-up",
                text=command.text,
                due_at=command.due_at,
            )
        steps.append(
            GuardedStatement(change.returning(task.c.uid), expect_rows=1, label="follow_up_task")
        )
        if command.lead_uid:
            link = (
                update(lead)
                .where(
                    lead.c.uid == command.lead_uid,
                    lead.c.contact_uid == contact_uid,
                    lead.c.version == command.expected_lead_version,
                    lead.c.archived_at.is_(None),
                )
                .values(
                    next_task_uid=uid,
                    version=lead.c.version + 1,
                    updated_by_uid=actor,
                    updated_at=stamp,
                )
            )
            steps.append(
                GuardedStatement(link.returning(lead.c.uid), expect_rows=1, label="follow_up_lead")
            )
        steps.append(
            insert(audit).values(
                **audit_values(
                    actor, uid, "email_follow_up", "Linked email follow-up", entity_type="task"
                ),
                changes={"email_uid": str(email_uid)},
            )
        )
        self.write(steps, "Email, Task or Lead changed; read the saved records")
        return uid
