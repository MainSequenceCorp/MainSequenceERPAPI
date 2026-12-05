"""Normalized ownership shared by Directory commands and exact matching."""

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert

from metatables.compiled_sql.v1 import GuardedStatement
from src.erp.base.identity_contracts import email_key
from src.erp.base.metatables import PersonEmail

CLAIMS = PersonEmail.__table__
EMAIL_CONFLICT = "person_email_conflict"
EMAIL_CONFLICT_MESSAGE = (
    "An email address already belongs to another person. Use the existing person "
    "or remove the address. Ask a Directory administrator to reassign an archived address."
)


def matches_email(party_uid, keys):
    return (
        select(CLAIMS.c.email_key)
        .where(CLAIMS.c.party_uid == party_uid, CLAIMS.c.email_key.in_(sorted(keys)))
        .exists()
    )


def claim_emails(uid, keys, *, transfer_from=None):
    statement = insert(CLAIMS).values(
        [{"email_key": key, "party_uid": uid} for key in sorted(keys)]
    )
    if transfer_from is None:
        statement = statement.on_conflict_do_nothing(index_elements=[CLAIMS.c.email_key])
    else:
        statement = statement.on_conflict_do_update(
            index_elements=[CLAIMS.c.email_key],
            set_={"party_uid": statement.excluded.party_uid},
            where=CLAIMS.c.party_uid == transfer_from,
        )
    # A missed claim rolls back all other changes in the governed transaction.
    return GuardedStatement(
        statement.returning(CLAIMS.c.email_key),
        expect_rows=len(keys),
        label=EMAIL_CONFLICT,
    )


def release_emails(uid, keys):
    return GuardedStatement(
        delete(CLAIMS).where(CLAIMS.c.party_uid == uid, CLAIMS.c.email_key.in_(sorted(keys))),
        expect_rows=len(keys),
        label="person_email_ownership_changed",
    )


def without_emails(person, keys):
    identity = person["identity"]
    return {
        "emails": [email for email in person["emails"] if email_key(email) not in keys],
        "identity": {
            **identity,
            "email_labels": {
                email: label
                for email, label in identity.get("email_labels", {}).items()
                if email_key(email) not in keys
            },
        },
    }
