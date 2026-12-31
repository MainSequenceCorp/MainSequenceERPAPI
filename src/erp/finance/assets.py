"""A company register of dated cost events with append-only corrections."""

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import Field
from sqlalchemy import select

from metatables.compiled_sql.v1 import GuardedStatement
from src.erp.user_preferences.review_access import Command

from .accounting_contracts import Amount, Text
from .adjustments import Origin, source
from .decisions import Journal, fingerprint, uid
from .ledger import check, current, day, scan
from .metatables import FinanceDecision as Event
from .service import exact


class Allocation(Origin):
    amount: Amount


class AssetEvent(Command):
    asset_uid: UUID
    name: Text
    kind: Literal["purchase", "opening", "service", "improvement", "disposal"]
    effective: date
    currency: str
    cost: Amount
    evidence: Text
    useful_life: Text | None = None
    corrects: UUID | None = None
    allocations: list[Allocation] = Field(default_factory=list, max_length=100)


def projection(events):
    ordered = {}
    for event in events:
        key = event["request_uid"]
        if event["corrects"]:
            old = ordered.pop(event["corrects"], None)
            current(old and (event["asset_uid"], event["kind"]) == (old["asset_uid"], old["kind"]))
            event = {**event, "order": old.get("order", old["expected_version"])}
        ordered[key] = event
    return sorted(
        ordered.values(), key=lambda x: (x["effective"], x.get("order", x["expected_version"]))
    )


def balances(events, through=None):
    assets = {}
    reserved = defaultdict(Decimal)
    for event in projection(events):
        if through and day(event["effective"]) > through:
            continue
        key = event["asset_uid"]
        asset = assets.get(key)
        amount = Decimal(event["cost"])
        kind = event["kind"]
        check(
            amount == 0 if kind == "service" else amount > 0,
            "Enter a positive cost or zero for service.",
        )
        if kind in {"purchase", "opening"}:
            check(not asset, "This asset already has an acquisition.")
            asset = assets[key] = dict(
                uid=key, display_name=event["name"], remaining=Decimal(0), in_service=False
            )
        else:
            check(
                asset and asset["remaining"] > 0, "Choose an acquired asset with remaining basis."
            )
        if kind == "service":
            check(not asset["in_service"], "This asset is already in service.")
            asset["in_service"] = True
        asset["remaining"] += -amount if kind == "disposal" else amount
        check(asset["remaining"] >= 0, "Disposal exceeds the remaining cost.")
        asset["retired"] = asset["remaining"] == 0
        for portion in event["allocations"]:
            reserved[portion["line_uid"]] += Decimal(portion["amount"])
    return [{**a, "remaining": format(a["remaining"], "f")} for a in assets.values()], reserved


def events(a):
    rows = scan(
        a.store,
        select(Event.__table__)
        .where(
            Event.environment_uid == a.scope, Event.kind == "asset", Event.subject_uid == a.company
        )
        .order_by(Event.version),
    )
    return [
        dict(
            **row["decision"],
            version=row["version"],
            actor_uid=row["actor_uid"],
            recorded=row["occurred_at"],
        )
        for row in rows
    ]


@exact
def register(a, through=None, *, delegated=False):
    history = events(a)
    assets, _ = balances(history, through)
    if delegated:
        assets = [{k: v for k, v in item.items() if k != "display_name"} for item in assets]
        history = [
            {
                k: v
                for k, v in event.items()
                if k not in {"actor_uid", "name", "evidence", "useful_life"}
            }
            for event in history
            if not through or day(event["effective"]) <= through
        ]
    return dict(
        currency=a.book.code,
        assets=assets,
        events=history,
        version=history[-1]["version"] if history else 0,
    )


@exact
def record(a, cmd):
    a.finance.require("finance.configure" if cmd.corrects else "finance.write")
    log = Journal(a.finance, a.scope, "asset", a.company)
    event = cmd.model_dump(mode="json")
    if log.replay(cmd.request_uid, fingerprint(event)) is not None:
        return register(a)
    current(log.version == cmd.expected_version)
    check(cmd.currency == a.book.code, "Use the company currency.")
    cost = a.finance.quantize(cmd.cost, a.book.money, strict=True)
    check(
        not cmd.allocations or cmd.kind in ("purchase", "improvement"),
        "Only purchase and improvement can use invoice lines.",
    )
    event["company"] = str(a.company)
    history = events(a)
    if not cmd.corrects:
        existing, _ = balances(history)
        check(
            not any(item["uid"] == str(cmd.asset_uid) and item["retired"] for item in existing),
            "A retired asset can only be corrected.",
        )
    _, reserved = balances([*history, event])
    guards = []
    total = Decimal(0)
    seen = set()
    for part in sorted(cmd.allocations, key=lambda item: item.invoice_uid):
        line, entry, guard = source(a.book, part)
        value = a.finance.quantize(part.amount, a.book.money, strict=True)
        check(
            value > 0
            and part.line_uid not in seen
            and cmd.effective >= day(entry["accounting_date"]),
            "Check allocation amount, date and duplicate lines.",
        )
        check(
            reserved[str(part.line_uid)] <= Decimal(line["net_total"]),
            "This exceeds the available net line cost.",
        )
        seen.add(part.line_uid)
        total += value
        guards.append(guard)
    check(not seen or total == cost, "Allocated amounts must equal the event cost.")
    log.save(cmd, event, guards)
    return register(a)


def void_guard(store, company, invoice):
    # The caller locks the invoice first. Any new reservation must lock that same row.
    query = select(Event.__table__).where(Event.kind == "asset", Event.subject_uid == uid(company))
    rows = scan(store, query.order_by(Event.version))
    grouped = defaultdict(list)
    for row in rows:
        grouped[row["environment_uid"]].append(row["decision"])
    check(
        not any(
            p["invoice_uid"] == str(invoice)
            for group in grouped.values()
            for e in projection(group)
            for p in e["allocations"]
        ),
        "Correct linked asset costs before voiding this document.",
        "asset_allocated",
        409,
    )
    newer = select(Event.uid).where(Event.kind == "asset", Event.subject_uid == uid(company))
    for scope, group in grouped.items():
        newer = newer.where((Event.environment_uid != uid(scope)) | (Event.version > len(group)))
    return GuardedStatement(newer.with_for_update(), expect_rows=0, label="asset_reservations")
