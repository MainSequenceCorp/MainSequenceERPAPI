"""CRM Calendar review and independently authorized Interaction writes."""

from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID, uuid4

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy import insert, select, update

from metatables.compiled_sql.v1 import GuardedStatement
from src.erp.crm.base_adoption.reads import table
from src.erp.crm.base_adoption.resources import Resources, common, typed_values
from src.erp.crm.models.interactions import InteractionCreate, InteractionParticipant
from src.erp.crm.repositories.errors import ResourceConflict, ResourceNotFound

from .connector import AccountKey, BindingKey, ClaimToken, ConnectorBinding, Generation
from .connector_intake import IntakeStore, grant_fence_query
from .connector_provenance import source_account_for_write, source_account_uid




class CalendarEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    external_id: str = Field(max_length=2048, pattern=r"^calendar:.+:.+$")
    source: Literal["calendar"]
    subject: str = Field(min_length=1, max_length=255)
    scheduled_at: AwareDatetime
    end_at: AwareDatetime | None = None
    time_zone: str | None = Field(default=None, max_length=255)
    organizer: str | None = Field(default=None, max_length=320)
    attendees: list[Annotated[str, Field(max_length=320)] | None] = Field(
        default_factory=list, max_length=99
    )
    attendees_omitted: bool = False
    status: Literal["planned", "cancelled"]


class RedeemedCalendarEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    adapter_id: str = Field(min_length=1, max_length=128)
    installation_uid: UUID
    connection_uid: UUID
    account_key: AccountKey
    external_id: str = Field(max_length=2048, pattern=r"^calendar:.+:.+$")
    payload_hash: AccountKey
    generation: Generation
    email: None = None
    candidate: CalendarEvent | None = None


class CalendarRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    binding: BindingKey


class ResolveCalendar(CalendarRequest):
    claim_tokens: list[ClaimToken] = Field(min_length=1, max_length=50)


class CalendarDecision(CalendarRequest):
    action: Literal["create", "link", "update", "skip"]
    target_uid: UUID | None = None
    expected_version: Annotated[int, Field(strict=True, ge=1)] | None = None
    company_uid: UUID | None = None
    participants: list[InteractionParticipant] | None = Field(default=None, max_length=100)
    deal_uid: UUID | None = None
    subject: str | None = Field(default=None, min_length=1, max_length=255)
    status: Literal["planned", "completed", "cancelled"] | None = None


class CommitCalendar(CalendarDecision):
    claim_token: ClaimToken


def interaction_source(source_uid: UUID, external_id: str):
    identity = table("source_identity")
    return (
        identity.c.source_connection_uid == source_uid,
        identity.c.entity_type == "interaction",
        identity.c.external_id == external_id,
    )


class CalendarIntake:
    def __init__(self, binding: ConnectorBinding, scope_uid: UUID, registry):
        self.binding = binding
        self.scope_uid = scope_uid
        self.store = IntakeStore(registry)

    def _redeem(self, actor: UUID, token: str, purpose: Literal["resolve", "commit"]):
        return self.binding.redeem_as(
            actor, token, purpose, binding=self.binding.registration.key, result_model=RedeemedCalendarEvent
        )

    def _fence(self, actor: UUID, item: RedeemedCalendarEvent):
        return grant_fence_query(
            self.scope_uid,
            self.binding.registration.key,
            item.installation_uid,
            item.connection_uid,
            actor,
            item.account_key,
            item.generation,
        )

    def resolve(self, actor: UUID, request: ResolveCalendar):
        return {"items": [self.inspect(actor, self._redeem(actor, token, "resolve")) for token in request.claim_tokens]}

    def inspect(self, actor, claim):
        target = table("interaction")
        identity = table("source_identity")
        if not self.store.read(self._fence(actor, claim)):
            raise ResourceConflict(
                "The Calendar grant has closed. Review it again after connecting."
            )
        source_uid = source_account_uid(self.store, claim.account_key, self.binding.registration)
        rows = self.store.read(
            select(
                identity.c.target_uid, identity.c.source_payload_hash, identity.c.last_import_job_uid,
                target.c.version,
                target.c.company_uid,
                target.c.archived_at,
            )
            .select_from(identity.outerjoin(target, identity.c.target_uid == target.c.uid))
            .where(*interaction_source(source_uid, claim.external_id))
        )
        existing = rows[0] if rows else {}
        return {
                "external_id": claim.external_id,
                "existing_target_uid": existing.get("target_uid"),
                "source_hash": existing.get("source_payload_hash"),
                "operation_uid": existing.get("last_import_job_uid"),
                "existing_target_version": existing.get("version"),
                "existing_company_uid": existing.get("company_uid"),
                "existing_target_archived": bool(
                    rows and (not existing["version"] or existing["archived_at"])
                ),
                "matches": [],
            }

    def commit(self, actor: UUID, request: CommitCalendar):
        return self.apply(actor, request, self._redeem(actor, request.claim_token, "commit"))

    def apply(self, actor, request, claim, operation_uid=None, *, participant_version=None):
        fence = self._fence(actor, claim)
        if request.action == "skip":
            if not self.store.read(fence):
                raise ResourceConflict(
                    "The Calendar grant has closed. Review it again after connecting."
                )
            return {"status": "skipped"}

        source_uid, source_statements = source_account_for_write(
            self.store, actor, claim.account_key, self.binding.registration
        )
        steps = [
            GuardedStatement(fence.with_for_update(), expect_rows=1, label="connector_grant_open")
        ]
        steps.extend(source_statements)
        if participant_version is not None:
            person = request.participants[0]
            steps.append(Resources(self.store).guard("contact", person.contact_uid, participant_version, active=True))
        now = datetime.now(UTC)
        uid, version, change = self._interaction_plan(actor, request, claim, source_uid, now)
        steps.extend(change)

        source = table("source_identity")
        command_uid = operation_uid or uuid4()
        source_values = dict(
            source_payload_hash=claim.payload_hash,
            last_imported_target_version=version,
            last_import_job_uid=command_uid,
            updated_at=now,
        )
        if request.action == "update":
            steps.append(
                GuardedStatement(
                    update(source)
                    .where(
                        *interaction_source(source_uid, claim.external_id),
                        source.c.target_uid == uid,
                    )
                    .values(**source_values)
                    .returning(source.c.uid),
                    expect_rows=1,
                    label="connector_calendar_source_link",
                )
            )
        else:
            steps.append(
                insert(source).values(
                    uid=uuid4(),
                    source_connection_uid=source_uid,
                    entity_type="interaction",
                    external_id=claim.external_id,
                    target_uid=uid,
                    created_at=now,
                    **source_values,
                )
            )
        steps.append(
            insert(table("activity_event")).values(
                uid=uuid4(),
                entity_type="interaction",
                entity_uid=uid,
                kind="imported",
                occurred_at=now,
                recorded_at=now,
                actor_uid=actor,
                origin="import",
                command_uid=command_uid,
                summary="Reviewed calendar import",
                changes={},
                source_attribution={"source": self.binding.registration.connector_key},
            )
        )
        self.store.write(steps)
        return {"status": "imported", "entity_type": "interaction", "target_uid": str(uid)}

    def _interaction_plan(
        self,
        actor: UUID,
        request: CommitCalendar,
        claim: RedeemedCalendarEvent,
        source_uid: UUID,
        now: datetime,
    ):
        target = table("interaction")
        source = table("source_identity")
        link = select(source.c.target_uid).where(*interaction_source(source_uid, claim.external_id))
        resources = Resources(self.store)
        if request.action in {"create", "link"}:
            steps = [GuardedStatement(link, expect_rows=0, label="connector_source_unlinked")]
            if request.action == "link":
                if request.target_uid is None:
                    raise ValueError("Link requires a CRM Interaction")
                existing = self.store.read(
                    select(target.c.version).where(target.c.uid == request.target_uid)
                )
                if not existing:
                    raise ResourceNotFound("Interaction not found")
                version = existing[0]["version"]
                if request.expected_version is not None and request.expected_version != version:
                    raise ResourceConflict("The reviewed Interaction changed")
                steps.append(
                    resources.guard("interaction", request.target_uid, version, active=True)
                )
                return request.target_uid, version, steps
            if request.target_uid is not None or request.expected_version is not None:
                raise ValueError("Create cannot specify a target")
            values = self._reviewed_fields(request, claim)
            if request.company_uid is not None:
                steps.append(resources.guard("company", request.company_uid, active=True))
            if request.deal_uid is not None:
                deal = table("deal")
                steps.append(
                    GuardedStatement(
                        select(deal.c.uid)
                        .where(
                            deal.c.uid == request.deal_uid,
                            deal.c.company_uid == request.company_uid,
                            deal.c.archived_at.is_(None),
                        )
                        .with_for_update(),
                        expect_rows=1,
                        label="connector_calendar_active_deal",
                    )
                )
            steps.extend(self._participant_guards(request))
            uid = uuid4()
            steps.append(
                insert(target).values(
                    **common(uid, actor),
                    **typed_values(target, values),
                )
            )
            return uid, 1, steps

        if request.target_uid is None or request.expected_version is None:
            raise ValueError("Update requires an Interaction target and expected version")
        if request.deal_uid is not None:
            raise ValueError("An Interaction's Deal context is edited in CRM")
        values = self._reviewed_fields(request, claim)
        uid = request.target_uid
        version = request.expected_version + 1
        eligible = (
            target.c.uid == uid,
            target.c.version == request.expected_version,
            target.c.company_uid == request.company_uid,
            target.c.archived_at.is_(None),
        )
        updates = {
            key: values[key] for key in ("participants", "subject", "status", "scheduled_at")
        }
        steps = [
            GuardedStatement(
                link.where(source.c.target_uid == uid).with_for_update(),
                expect_rows=1,
                label="connector_calendar_source_link",
            ),
            GuardedStatement(
                select(target.c.uid).where(*eligible).with_for_update(),
                expect_rows=1,
                label="connector_calendar_target_version",
            ),
            *self._participant_guards(request, interaction_uid=uid),
            GuardedStatement(
                update(target)
                .where(*eligible)
                .values(
                    **typed_values(target, updates),
                    updated_at=now,
                    updated_by_uid=actor,
                    version=version,
                )
                .returning(target.c.uid),
                expect_rows=1,
                label="connector_calendar_target_version",
            ),
        ]
        return uid, version, steps

    @staticmethod
    def _reviewed_fields(request: CommitCalendar, claim: RedeemedCalendarEvent):
        event = claim.candidate
        if event is None or event.external_id != claim.external_id:
            raise ResourceConflict("The Calendar review has no matching event")
        return InteractionCreate.model_validate(
            {
                "company_uid": request.company_uid,
                "participants": request.participants or [],
                "deal_uid": request.deal_uid,
                "subject": request.subject or event.subject,
                "kind": "meeting",
                "status": request.status or event.status,
                "scheduled_at": event.scheduled_at,
            }
        ).model_dump(mode="json")

    @staticmethod
    def _participant_guards(request: CommitCalendar, *, interaction_uid: UUID | None = None):
        contacts = {
            person.contact_uid for person in request.participants if person.contact_uid is not None
        }
        guards = []
        if contacts:
            contact = table("contact")
            guards.append(
                GuardedStatement(
                    select(contact.c.uid)
                    .where(contact.c.uid.in_(contacts), contact.c.archived_at.is_(None))
                    .order_by(contact.c.uid)
                    .with_for_update(),
                    expect_rows=len(contacts),
                    label="connector_calendar_active_participants",
                )
            )
        if interaction_uid is not None:
            # A published thread requires its Contact to remain among the Interaction participants.
            threads = table("email_thread")
            conflicting = select(threads.c.uid).where(threads.c.interaction_uid == interaction_uid)
            if contacts:
                conflicting = conflicting.where(threads.c.contact_uid.not_in(contacts))
            guards.append(
                GuardedStatement(
                    conflicting.limit(1), expect_rows=0, label="connector_calendar_email_context"
                )
            )
        return guards
