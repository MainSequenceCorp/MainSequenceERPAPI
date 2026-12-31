"""Effective schedules and recorded-time history private to People."""

from datetime import date, timedelta
from typing import Annotated, Literal
from uuid import UUID, uuid4

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import insert, select

from metatables.compiled_sql.v1 import GuardedStatement
from src.erp.user_preferences.review_access import Command, digest, now, pages, timestamp

from .errors import PeopleError
from .metatables import Employee
from .metatables import PrivateRevision as Event

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=240)]
Number = Annotated[str, Field(pattern=r"^(0|[1-9][0-9]{0,20})(\.[0-9]{1,12})?$")]
RIGHTS = frozenset(
    f"{kind}.{action}"
    for kind in ("agreement", "compensation", "payroll")
    for action in ("read", "write")
)


class Interval(BaseModel):
    model_config = ConfigDict(extra="forbid")
    start: date
    end: date | None = None
    evidence: Text


class WorkingTime(Interval):
    hours: Number
    unit: Text


class Remuneration(Interval):
    amount: Number
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    basis: Text
    recurrence: Literal["recurring", "once"]
    condition: str = Field(default="", max_length=500)


class Revision(Command):
    subject_uid: UUID
    name: Text
    reason: Text


class Agreement(Revision):
    kind: Literal["agreement"]
    segments: list[WorkingTime] = Field(min_length=1, max_length=100)


class Compensation(Revision):
    kind: Literal["compensation"]
    agreement_uid: UUID
    segments: list[Remuneration] = Field(min_length=1, max_length=100)


Change = Annotated[Agreement | Compensation, Field(discriminator="kind")]


class Payroll(BaseModel):
    model_config = ConfigDict(extra="forbid")
    grant_uid: UUID
    purpose: Literal["payroll"]
    start: date
    through: date
    cutoff: AwareDatetime | None = None
    cursor: int = Field(0, strict=True, ge=0)
    snapshot: str | None = Field(default=None, max_length=64)


def require(ok):
    if not ok:
        raise PeopleError(403, "restricted", "Private employment access is required.")


def valid(ok):
    if not ok:
        raise PeopleError(422, "invalid_schedule", "Check dates, agreement and working intervals.")


def current(ok):
    if not ok:
        raise PeopleError(409, "terms_changed", "Reload the authorized history before retrying.")


def fits(segments, start, end):
    return all(
        (not start or s["start"] >= str(start)) and (not end or (s["end"] and s["end"] <= str(end)))
        for s in segments
    )


def covered(segment, intervals):
    """A component can continue across adjacent changes in contractual hours."""
    start = date.fromisoformat(segment["start"])
    for interval in intervals:
        if date.fromisoformat(interval["start"]) > start:
            return False
        if not interval["end"] or interval["end"] >= (segment["end"] or "9999-12-31"):
            return True
        start = max(start, date.fromisoformat(interval["end"]) + timedelta(days=1))
    return False


def schedules(store, employee, scope=None):
    query = select(Event.__table__).where(
        Event.employee_uid == employee, Event.kind.in_(("agreement", "compensation"))
    )
    if scope:
        query = query.where(Event.environment_uid == scope)
    return pages(store, query.order_by(Event.occurred_at, Event.version, Event.uid))


def latest(rows):
    return {(r["kind"], r["subject_uid"]): r["decision"] for r in rows}


def fence(store, employee, scope=None):
    query = select(Event.uid, Event.version).where(
        Event.employee_uid == employee, Event.kind == "terms.clock"
    )
    if scope:
        query = query.where(Event.environment_uid == scope)
    rows = store.read(query.order_by(Event.version.desc()).limit(1))
    version = rows[0]["version"] if rows else 0
    return version, GuardedStatement(
        query.where(Event.version > version).with_for_update(),
        expect_rows=0,
        label="employee_terms",
    )


def date_guard(store, employee, start, end):
    _, guard = fence(store, employee)
    rows = schedules(store, employee)
    if any(
        not fits(d["segments"], start, end)
        for d in latest(rows).values()
        if d["kind"] == "agreement"
    ):
        raise PeopleError(
            409, "employment_dates", "Review employment dates with People before saving."
        )
    return guard


class Terms:
    def __init__(self, service, scope, company, employee, rights):
        self.service, self.scope, self.company, self.employee = service, scope, company, employee
        self.store, self.rights = service.store, rights

    def employee_guard(self, *, active=True):
        self.service.require("people.read")
        q = select(Employee.__table__).where(
            Employee.uid == self.employee, Employee.operating_company_uid == self.company
        )
        rows = self.store.read(q)
        require(rows and (not active or rows[0]["state"] == "active"))
        row = rows[0]
        return row, GuardedStatement(
            select(Employee.uid)
            .where(Employee.uid == self.employee, Employee.version == row["version"])
            .with_for_update(),
            expect_rows=1,
            label="employment",
        )

    def history(self, kind, cutoff=None):
        require(kind + ".read" in self.rights)
        self.employee_guard(active=False)
        cutoff = cutoff or now()
        valid(cutoff <= now())
        q = select(Event.__table__).where(
            Event.employee_uid == self.employee,
            Event.company_uid == self.company,
            Event.environment_uid == self.scope,
            Event.kind == kind,
        )
        rows = pages(self.store, q.order_by(Event.occurred_at, Event.version, Event.uid))
        return {
            "cutoff": cutoff,
            "items": [
                dict(
                    **r["decision"],
                    version=r["version"],
                    recorded=timestamp(r["occurred_at"]),
                    actor_uid=r["actor_uid"],
                )
                for r in rows
                if timestamp(r["occurred_at"]) <= cutoff
            ],
        }

    def event(self, request, kind, subject, version, fingerprint, data, recorded):
        return insert(Event).values(
            uid=request,
            employee_uid=self.employee,
            environment_uid=self.scope,
            company_uid=self.company,
            kind=kind,
            actor_uid=self.service.actor_uid,
            occurred_at=recorded,
            subject_uid=subject,
            version=version,
            request_digest=fingerprint,
            decision=data,
        )

    def save(self, cmd):
        require({cmd.kind + ".write", cmd.kind + ".read", "agreement.read"} <= self.rights)
        data = cmd.model_dump(mode="json")
        checksum = digest([self.scope, self.company, self.employee, self.service.actor_uid, data])

        def replay():
            return self.store.read(
                select(Event.uid).where(
                    Event.uid == cmd.request_uid, Event.request_digest == checksum
                )
            )

        if replay():
            return self.history(cmd.kind)
        employee, employee_guard = self.employee_guard()
        clock, guard = fence(self.store, self.employee, self.scope)
        rows = schedules(self.store, self.employee, self.scope)
        state = latest(rows)
        key = (cmd.kind, str(cmd.subject_uid))
        before = state.get(key)
        current((before["expected_version"] + 1 if before else 0) == cmd.expected_version)
        if before:
            valid(before.get("agreement_uid") == data.get("agreement_uid"))
        valid(fits(data["segments"], employee["start_date"], employee["end_date"]))
        for index, seg in enumerate(cmd.segments):
            valid(not seg.end or seg.start <= seg.end)
            if index:
                previous = cmd.segments[index - 1]
                valid(previous.end and previous.end < seg.start)
            if isinstance(seg, Remuneration) and seg.recurrence == "once":
                valid(seg.start == seg.end)
        state[key] = data
        for (kind, _), component in state.items():
            if kind == "compensation":
                agreement = state.get(("agreement", component["agreement_uid"]))
                valid(
                    agreement
                    and all(covered(seg, agreement["segments"]) for seg in component["segments"])
                )
        recorded = now()
        try:
            self.service.transact(
                [
                    employee_guard,
                    guard,
                    self.event(
                        uuid4(), "terms.clock", self.employee, clock + 1, checksum, {}, recorded
                    ),
                    self.event(
                        cmd.request_uid,
                        cmd.kind,
                        cmd.subject_uid,
                        cmd.expected_version + 1,
                        checksum,
                        data,
                        recorded,
                    ),
                ]
            )
        except PeopleError as exc:
            if exc.status != 409 or not replay():
                raise
        return self.history(cmd.kind)

    def payroll(self, query, grants, request):
        require({"payroll.read", "agreement.read", "compensation.read"} <= self.rights)
        access, guard = grants.check(query.grant_uid, "people.payroll-read", request)
        require(access["start"] <= str(query.start) <= str(query.through) <= access["through"])
        _, employee_guard = self.employee_guard(active=False)
        cutoff = query.cutoff or now()
        valid(cutoff <= now())
        current(not query.cursor or (query.cutoff and query.snapshot))
        rows = schedules(self.store, self.employee, self.scope)
        records = {
            (r["kind"], r["subject_uid"]): r for r in rows if timestamp(r["occurred_at"]) <= cutoff
        }
        items = []
        for key in sorted(records):
            row = records[key]
            data = row["decision"]
            for seg in data["segments"]:
                start, end = (
                    max(str(query.start), seg["start"]),
                    min(str(query.through), seg["end"] or str(query.through)),
                )
                if start <= end:
                    segment = {k: v for k, v in seg.items() if k != "evidence"}
                    segment.update(start=start, end=end)
                    items.append(
                        dict(
                            kind=key[0],
                            subject_uid=key[1],
                            agreement_uid=data.get("agreement_uid"),
                            revision_uid=row["uid"],
                            version=row["version"],
                            segment=segment,
                        )
                    )
        snapshot = digest(
            [
                self.scope,
                self.company,
                self.employee,
                query.grant_uid,
                query.start,
                query.through,
                cutoff,
                items,
            ]
        )
        current(not query.snapshot or query.snapshot == snapshot)
        current(not query.cursor or query.cursor < len(items))
        grants.check(query.grant_uid, "people.payroll-read", request)
        audit_uid = uuid4()
        self.service.transact(
            [
                employee_guard,
                guard,
                self.event(
                    audit_uid,
                    "payroll.access",
                    audit_uid,
                    1,
                    digest(query.grant_uid),
                    {"grant_uid": str(query.grant_uid), "result": "allowed"},
                    now(),
                ),
            ]
        )
        stop = query.cursor + 50
        return dict(
            cutoff=cutoff,
            snapshot=snapshot,
            items=items[query.cursor : stop],
            next=stop if stop < len(items) else None,
        )
