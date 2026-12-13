"""Append-only approvals and operation receipts, scoped by verified Environment."""

import hashlib
import json
from uuid import UUID, uuid5

from sqlalchemy import insert, select

from metatables.compiled_sql.v1 import GuardedStatement

from .errors import FinanceError
from .metatables import FinanceDecision as Event
from .service import now


def fingerprint(data):
    return hashlib.sha256(
        json.dumps(data, default=str, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def require(condition, reason, message="The decision changed. Refresh and review before retrying."):
    if not condition:
        raise FinanceError(409, reason, message)


def uid(value):
    return UUID(str(value))


class Journal:
    def __init__(self, finance, scope, kind, subject):
        self.finance = finance
        self.scope = uid(scope)
        self.kind = kind
        self.subject = uid(subject)
        self.filters = (
            Event.environment_uid == self.scope,
            Event.kind == kind,
            Event.subject_uid == self.subject,
        )
        self.rows = finance.store.read(
            select(Event.__table__).where(*self.filters).order_by(Event.version.desc()).limit(100)
        )
        self.version = self.rows[0]["version"] if self.rows else 0
        self.current = self.rows[0]["decision"] if self.rows else {}

    def history(self):
        return [
            {
                **row["decision"],
                "version": row["version"],
                "request_uid": row["uid"],
                "approved_by_uid": row["actor_uid"],
                "occurred_at": row["occurred_at"],
            }
            for row in self.rows
        ]

    def guard(self):
        return GuardedStatement(
            select(Event.uid).where(*self.filters, Event.version > self.version).with_for_update(),
            expect_rows=0,
            label="decision_version",
        )

    def replay(self, request, digest):
        rows = self.finance.store.read(select(Event.__table__).where(Event.uid == uid(request)))
        if not rows:
            return None
        row = rows[0]
        require(
            row["request_digest"] == digest
            and row["actor_uid"] == str(self.finance.actor_uid)
            and row["subject_uid"] == str(self.subject)
            and row["kind"] == self.kind
            and row["environment_uid"] == str(self.scope),
            "request_conflict",
        )
        return row["decision"]

    def append(self, request, digest, decision):
        return insert(Event).values(
            uid=uid(request),
            environment_uid=self.scope,
            kind=self.kind,
            subject_uid=self.subject,
            version=self.version + 1,
            request_digest=digest,
            actor_uid=self.finance.actor_uid,
            occurred_at=now(),
            decision=json.loads(json.dumps(decision, default=str)),
        )

    def save(self, command, decision, guards=()):
        digest = fingerprint(command.model_dump(mode="json"))
        if self.replay(command.request_uid, digest) is not None:
            return
        require(self.version == command.expected_version, "stale_version")
        try:
            self.finance.transact(
                [*guards, self.guard(), self.append(command.request_uid, digest, decision)]
            )
        except FinanceError as exc:
            if exc.status != 409 or self.replay(command.request_uid, digest) is None:
                raise


def policy_key(scope, *subjects):
    return uuid5(uid(scope), "/".join(map(str, subjects)))
