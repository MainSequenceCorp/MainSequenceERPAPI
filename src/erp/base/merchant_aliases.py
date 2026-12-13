"""Directory journal for an exact bank merchant, independent of party assignments."""

from datetime import datetime, timezone
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import insert, select

from metatables.compiled_sql.v1 import GuardedStatement

from .authorities import issuer
from .metatables import Party
from .metatables import SupplierResolution as Event
from .service import BaseError
from .supplier_resolutions import active, as_uid, conflict, tax

KIND = "merchant_alias"


class AliasChange(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    request_uid: UUID
    alias_uid: UUID
    expected_version: int = Field(strict=True, ge=0)
    expected_movement_version: int = Field(strict=True, ge=1)
    expected_account_version: int = Field(strict=True, ge=1)
    canonical_party_uid: UUID | None
    expected_party_version: int | None = Field(default=None, strict=True, ge=1)
    evidence_reference: str = Field(min_length=1, max_length=255)

    @model_validator(mode="after")
    def check_target(self):
        if bool(self.canonical_party_uid) != bool(self.expected_party_version):
            raise ValueError("Confirm the selected supplier version")
        return self


def current_alias(directory, scope, subject, guards=None):
    directory.require("base.read")
    key = (Event.environment_uid == scope, Event.kind == KIND, Event.subject_uid == subject)
    rows = directory.store.read(
        select(Event.__table__).where(*key).order_by(Event.version.desc()).limit(1)
    )
    version = rows[0]["version"] if rows else 0
    if guards is not None:
        guards.append(
            GuardedStatement(
                select(Event.uid).where(*key, Event.version > version).with_for_update(),
                expect_rows=0,
                label="alias_version",
            )
        )
    return version, rows[0]["decision"] if rows else {}


def compatible_supplier(directory, scope, company, observed, target, version, guards=None):
    party = directory.get("parties", target)
    if (
        party["uid"] != str(target)
        or party.get("archived_at")
        or party["kind"] != "organization"
        or party["version"] != version
    ):
        return None
    if observed:
        original = directory.get("parties", observed)
        if original["uid"] != str(observed) or (tax(original) and tax(original) != tax(party)):
            return None
    proof = issuer(directory, scope, company, party, guards)
    if proof and proof["reason"] != "verified_supplier":
        return None
    if guards is not None:
        guards.append(active(Party, party))
    return party


def replay(directory, scope, cmd, digest):
    rows = directory.store.read(select(Event.__table__).where(Event.uid == cmd.request_uid))
    if not rows:
        return False
    row = rows[0]
    if (
        row["kind"] != KIND
        or row["subject_uid"] != str(cmd.alias_uid)
        or row["environment_uid"] != str(scope)
        or row["actor_uid"] != str(directory.actor_uid)
        or row["request_digest"] != digest
    ):
        conflict()
    return True


def append_alias(directory, scope, cmd, digest, data, guards):
    directory.require("base.configure")
    version = cmd.expected_version + 1
    try:
        directory.transact(
            [
                *guards,
                insert(Event).values(
                    uid=cmd.request_uid,
                    environment_uid=as_uid(scope),
                    kind=KIND,
                    subject_uid=cmd.alias_uid,
                    version=version,
                    actor_uid=directory.actor_uid,
                    request_digest=digest,
                    decision=data,
                    occurred_at=datetime.now(timezone.utc),
                ),
                directory.audit("suppliers", cmd.alias_uid, "merchant-alias", version, data.keys()),
            ]
        )
    except BaseError as exc:
        if exc.status != 409 or not replay(directory, scope, cmd, digest):
            raise
