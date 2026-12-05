"""Copy a selected contact into Business Directory under the person's Base authority."""

from hashlib import sha256
from uuid import UUID, uuid5

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, or_, select

from api.erp.base.identity import capabilities_for_person
from metatables import get_runtime_context
from metatables.compiled_sql.v1 import GuardedStatement
from src.erp.base.identity_contracts import email_keys
from src.erp.base.person_emails import EMAIL_CONFLICT, EMAIL_CONFLICT_MESSAGE, matches_email
from src.erp.base.schemas import PartyInput
from src.erp.base.service import BaseError, Service
from src.erp.base.store import Store
from src.erp.user_preferences.admission import guard_active
from src.erp.user_preferences.errors import UserPreferencesError


class DirectoryContact(BaseModel):
    model_config = ConfigDict(extra="forbid")
    actor_uid: UUID
    installation_uid: UUID
    binding_generation: int = Field(gt=0)
    account_key: str = Field(pattern=r"^[0-9a-f]{64}$")
    external_id: str = Field(min_length=1, max_length=512)
    person: PartyInput
    saved_person_uid: UUID | None = None
    selected_uid: UUID | None = None
    matches_revision: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


def contact_matches(directory, person):
    table = directory.table("parties")
    conditions = [func.lower(func.trim(table.c.name)) == person.name.strip().lower()]
    sqlite = get_runtime_context().dialect == "sqlite"
    if person.emails:
        conditions.append(matches_email(table.c.uid, email_keys(person.emails)))
    # Indexed JSON reads avoid a SQLite virtual table for the bounded phone list.
    if person.phones:
        terms = sorted({item.strip().lower() for item in person.phones})
        for i in range(20):
            value = (
                func.json_extract(table.c.phones, f"$[{i}]")
                if sqlite else table.c.phones[i].as_string()
            )
            conditions.append(func.lower(func.trim(value)).in_(terms))
    return (
        select(
            table.c.uid,
            table.c.version,
            table.c.name,
            table.c.emails,
            table.c.phones,
            table.c.archived_at,
        )
        .where(table.c.kind == "person", or_(*conditions))
        .order_by(table.c.uid)
    )


def add_person(command, binding, person, scope, policy_version, *, local):
    if command.person.kind != "person":
        raise UserPreferencesError(422, "invalid_kind", "Choose a person")
    if (command.installation_uid, command.binding_generation) != (
        binding.installation_uid,
        binding.generation,
    ):
        raise UserPreferencesError(
            409, "binding_changed", "Reload your contacts before adding this person"
        )
    directory = Service(
        Store(local_only=local), command.actor_uid, capabilities_for_person(person, local=local)
    )
    uid = uuid5(
        binding.installation_uid, f"directory-person/{command.account_key}/{command.external_id}"
    )

    def existing(target):
        try:
            row = directory.get("parties", target)
        except BaseError as exc:
            if exc.status == 404 and not command.saved_person_uid:
                return None
            raise
        if row["kind"] != "person" or row["archived_at"]:
            raise BaseError(
                409, "person_archived", "The previously added person is archived. Check People."
            )
        return {"uid": str(target), "created": False}

    try:
        directory.require("base.write")
        result = existing(command.saved_person_uid or uid)
        if result:
            return result
        query = contact_matches(directory, command.person)
        matches = directory.store.read(query.limit(101), max_rows=101)
        revision = sha256(
            "|".join(f"{m['uid']}/{m['version']}" for m in matches).encode()
        ).hexdigest()
        if command.matches_revision is not None and command.matches_revision != revision:
            raise BaseError(409, "matches_changed", "The matching people changed. Check again.")
        if command.selected_uid:
            selected = next(
                (m for m in matches if str(m["uid"]) == str(command.selected_uid)), None
            )
            if not command.matches_revision or not selected or selected["archived_at"]:
                raise BaseError(409, "person_changed", "Check the matching people again.")
            return {"uid": str(selected["uid"]), "created": False}
        if len(matches) > 100:
            raise BaseError(
                409,
                "many_matches",
                "More than 100 people share these details. Check Business Directory.",
            )
        if matches and command.matches_revision is None:
            return {
                "matches_revision": revision,
                "matches": [
                    {
                        "uid": str(m["uid"]),
                        "name": m["name"],
                        "email": next(iter(m["emails"] or []), None),
                        "phone": next(iter(m["phones"] or []), None),
                        "archived": bool(m["archived_at"]),
                    }
                    for m in matches
                ],
            }
        steps, _ = directory.plan_save("parties", command.person, create_uid=uid)
        guards = guard_active(
            scope,
            ("base",),
            directory.store.data_source_uid,
            local=local,
            policy_version=policy_version,
        )
        table = directory.table("parties")
        # A match appearing or changing between the lookup and insert requires a new decision.
        if matches:
            seen = [UUID(str(m["uid"])) for m in matches]
            guards.append(
                GuardedStatement(
                    query.where(table.c.uid.not_in(seen)).limit(1),
                    expect_rows=0,
                    label="person_appeared",
                )
            )
            for m in matches:
                guards.append(
                    GuardedStatement(
                        select(table.c.uid).where(
                            table.c.uid == UUID(str(m["uid"])), table.c.version == m["version"]
                        ),
                        expect_rows=1,
                        label="person_changed",
                    )
                )
        else:
            guards.append(GuardedStatement(query.limit(1), expect_rows=0, label="person_appeared"))
        try:
            directory.transact([*guards, *steps])
        except BaseError as exc:
            if exc.status != 409:
                raise
            saved = existing(uid)
            if not saved:
                if exc.code == EMAIL_CONFLICT:
                    raise
                keys = email_keys(command.person.emails)
                if keys and directory.store.read(
                    select(table.c.uid).where(matches_email(table.c.uid, keys)).limit(1)
                ):
                    raise BaseError(409, EMAIL_CONFLICT, EMAIL_CONFLICT_MESSAGE) from exc
                raise BaseError(
                    409, "matches_changed", "The matching people changed. Check again."
                ) from exc
            return saved
        return {"uid": str(uid), "created": True}
    except BaseError as exc:
        raise UserPreferencesError(exc.status, exc.code, exc.message) from exc
