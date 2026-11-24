"""CRM-owned Contacts resolution, provenance and transactional grant admission."""

from datetime import UTC, datetime
from uuid import NAMESPACE_URL, UUID, uuid5

from sqlalchemy import and_, func, or_, select

from metatables import MetaTable, MetaTableTransactionGuardError
from metatables.compiled_sql.v1 import (
    GuardedStatement,
    compile_sqlalchemy_statement,
    compile_sqlalchemy_statements,
    dialect_insert,
)
from metatables.runtime_context import get_runtime_context
from src.erp.crm.base_adoption.contact_intake import plan_contact_import
from src.erp.crm.base_adoption.reads import table
from src.erp.crm.base_adoption.runtime import enabled as base_adoption_enabled
from src.erp.crm.base_adoption.store import Store as BaseAdoptionStore
from src.erp.crm.platform.catalog import CatalogRegistry, configured_registry
from src.erp.crm.repositories.errors import ResourceConflict
from src.erp.module_access import execute_write, guard_write

from .connector import (
    CommitContact,
    ConnectorBinding,
    FenceTransition,
    RedeemedContact,
    ResolveContacts,
)
from .connector_provenance import source_account_for_write, source_account_uid


class IntakeStore:
    """Portable writes for CRM-only records and the credential-free fence."""

    def __init__(self, registry):
        self.registry = registry

    @property
    def data_source_uid(self):
        return self.registry.data_source_uid

    def read(self, statement, *, max_rows=1):
        return MetaTable.execute_operation(
            compile_sqlalchemy_statement(
                statement,
                operation="select",
                data_source_uid=self.data_source_uid,
                limits={"max_rows": max_rows, "statement_timeout_ms": 15000},
            )
        )["rows"]

    def write(self, statements):
        source = self.data_source_uid
        try:
            return execute_write(
                compile_sqlalchemy_statements(
                    guard_write("crm", source, statements),
                    operation="update",
                    data_source_uid=source,
                    limits={"max_rows": 100, "statement_timeout_ms": 15000},
                )
            )["rows"]
        except MetaTableTransactionGuardError as exc:
            raise ResourceConflict("The Contacts grant or record changed. Review it again.") from exc


def fence_uid(scope_uid: UUID, installation_uid: UUID, connection_uid: UUID, binding) -> UUID:
    return uuid5(
        NAMESPACE_URL,
        f"crm-connector-fence:{scope_uid}:{installation_uid}:{binding}:{connection_uid}",
    )


def transition_fence(
    store: IntakeStore, scope_uid: UUID, change: FenceTransition, *, policy_guards=()
) -> dict:
    """A single conditional upsert prevents delayed messages from reopening a grant."""
    fence = table("connector_grant_fence")
    uid = fence_uid(scope_uid, change.installation_uid, change.connection_uid, change.binding)
    closed = change.action == "close"
    target = "closed" if closed else "open"
    newer = fence.c.generation < change.generation
    matching = and_(
        fence.c.generation == change.generation, fence.c.account_key == change.account_key
    )
    allowed = or_(
        newer if closed else and_(newer, fence.c.state == "closed"),
        matching if closed else and_(matching, fence.c.state == "open"),
    )
    values = {
        "uid": uid,
        "scope_uid": scope_uid,
        "installation_uid": change.installation_uid,
        "binding": change.binding,
        "connection_uid": change.connection_uid,
        "actor_uid": change.actor_uid,
        "generation": change.generation,
        "account_key": change.account_key,
        "state": target,
        "updated_at": datetime.now(UTC),
    }
    upsert = (
        dialect_insert(fence)
        .values(**values)
        .on_conflict_do_update(
            index_elements=[fence.c.uid],
            where=and_(allowed, fence.c.actor_uid == change.actor_uid),
            set_={key: values[key] for key in ("generation", "account_key", "state", "updated_at")},
        )
        .returning(fence.c.generation, fence.c.state)
    )
    result = store.write([*policy_guards, upsert])
    if result:
        return result[0]
    current, = store.read(select(fence).where(fence.c.uid == uid))
    if current["actor_uid"] != str(change.actor_uid):
        raise ResourceConflict("The Contacts grant owner changed")
    if current["generation"] > change.generation or (
        current["generation"] == change.generation
        and current["account_key"] == change.account_key
        and current["state"] == "closed"
    ):
        return {"generation": change.generation, "state": "closed"}
    raise ResourceConflict("The latest Contacts grant must close before a different grant opens")


def grant_fence_query(scope_uid, binding, installation_uid, connection_uid, actor_uid, account_key, generation):
    fence = table("connector_grant_fence")
    return select(fence.c.uid).where(
        fence.c.uid == fence_uid(scope_uid, installation_uid, connection_uid, binding),
        fence.c.actor_uid == actor_uid,
        fence.c.account_key == account_key,
        fence.c.generation == generation,
        fence.c.state == "open",
    )



class ContactsIntake:
    def __init__(
        self, binding: ConnectorBinding, scope_uid: UUID, *, registry: CatalogRegistry | None = None, workflow: str
    ):
        self.binding = binding
        self.scope_uid = scope_uid
        self.registry = registry or configured_registry()
        self.store = IntakeStore(self.registry)
        self.workflow = workflow

    def _fence_query(self, actor: UUID, claim: RedeemedContact):
        return grant_fence_query(
            self.scope_uid, self.workflow, self.binding.installation_uid, claim.connection_uid,
            actor, claim.account_key, claim.generation,
        )

    def _redeem(self, actor, token, purpose):
        return self.binding.redeem_as(actor, token, purpose, binding=self.workflow, result_model=RedeemedContact)

    @staticmethod
    def _source_identity(source_uid, external_id):
        identity = table("source_identity")
        return select(identity.c.target_uid, identity.c.source_payload_hash, identity.c.last_import_job_uid).where(
            identity.c.source_connection_uid == source_uid,
            identity.c.entity_type == "contact",
            identity.c.external_id == external_id,
        )

    def _matches(self, email):
        if not email:
            return []
        contact = table("contact")
        columns = (contact.c.uid, contact.c.version, contact.c.first_name, contact.c.last_name)
        # The Contact model bounds the email list to 20. Index access avoids
        # a virtual-table scan in the local SQLite authorizer.
        sqlite = get_runtime_context().dialect == "sqlite"
        matches = [
            func.lower(
                func.json_extract(contact.c.emails, f"$[{index}].email")
                if sqlite else contact.c.emails[index]["email"].as_string()
            ) == email.casefold()
            for index in range(20)
        ]
        return self.store.read(
            select(*columns)
            .where(contact.c.archived_at.is_(None), or_(*matches))
            .order_by(contact.c.uid)
            .limit(4),
            max_rows=4,
        )

    def resolve(self, actor: UUID, request: ResolveContacts):
        return {"items": [self.inspect(actor, self._redeem(actor, token, "resolve")) for token in request.claim_tokens]}

    def inspect(self, actor, claim):
        contact = table("contact")
        if not self.store.read(self._fence_query(actor, claim)):
            raise ResourceConflict("The Contacts grant has closed. Review it again after connecting.")
        link = self._source_identity(source_account_uid(self.store, claim.account_key, self.binding.registration), claim.external_id)
        linked = self.store.read(link)
        existing = self.store.read(
            select(contact.c.version, contact.c.archived_at)
            .where(contact.c.uid == UUID(linked[0]["target_uid"]))
        ) if linked else []
        return {
            "external_id": claim.external_id,
            "existing_target_uid": linked[0]["target_uid"] if linked else None,
            "source_hash": linked[0]["source_payload_hash"] if linked else None,
            "operation_uid": linked[0]["last_import_job_uid"] if linked else None,
            "existing_target_version": existing[0]["version"] if existing else None,
            "existing_target_archived": bool(linked and (not existing or existing[0]["archived_at"])),
            "matched_contacts": [
                {
                    "uid": row["uid"],
                    "version": row["version"],
                    "display_name": " ".join(
                        part for part in (row["first_name"], row["last_name"]) if part
                    ) or claim.email,
                }
                for row in (self._matches(claim.email) if not linked else [])
            ],
        }

    def commit(self, actor: UUID, request: CommitContact):
        return self.apply(actor, request, self._redeem(actor, request.claim_token, "commit"))

    def apply(self, actor, request, claim, operation_uid=None):
        if request.action == "skip":
            return {"status": "skipped"}
        if request.action == "link":
            if request.target_uid is None or request.expected_version is None or request.values:
                raise ValueError("Link requires a reviewed Contact and its version")
            proposed = {}
        else:
            if request.target_uid is not None or request.expected_version is not None:
                raise ValueError("Create cannot specify a target")
            candidate = claim.candidate
            if candidate is None:
                raise ResourceConflict("The Contacts claim has no reviewed candidate")
            proposed = request.values.model_dump(mode="json") if request.values else {
                "first_name": candidate.first_name,
                "last_name": candidate.last_name,
                "emails": [{"email": email, "type": "other"} for email in candidate.emails],
                "phones": [{"number": number, "type": "other"} for number in candidate.phones],
            }

        adopted = base_adoption_enabled()
        target = BaseAdoptionStore(self.registry, require_active=True) if adopted else self.store
        source_uid, source_guards = source_account_for_write(self.store, actor, claim.account_key, self.binding.registration)
        write_plan, uid = plan_contact_import(
            target,
            actor_uid=actor,
            source_connection_uid=source_uid,
            source_name=self.binding.registration.connector_key,
            external_id=claim.external_id,
            payload_hash=claim.payload_hash,
            action=request.action,
            operation_uid=operation_uid,
            target_uid=request.target_uid,
            expected_version=request.expected_version,
            values=proposed,
            adopted=adopted,
        )
        target.write([
            GuardedStatement(
                self._fence_query(actor, claim).with_for_update(),
                expect_rows=1,
                label="connector_grant_open",
            ),
            *source_guards,
            GuardedStatement(
                self._source_identity(source_uid, claim.external_id),
                expect_rows=0,
                label="connector_source_unlinked",
            ),
            *write_plan,
        ])
        return {"status": "imported", "target_uid": str(uid)}
