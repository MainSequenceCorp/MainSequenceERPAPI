"""Source-bound decisions. Only Accounting.submit commits a supplemental journal."""

from datetime import date
from typing import Literal
from uuid import UUID, uuid5

from pydantic import Field
from sqlalchemy import select

from metatables.compiled_sql.v1 import GuardedStatement
from src.erp.user_preferences.review_access import Command

from .accounting_contracts import Input, ManualLine, Text, Version
from .decisions import Journal, fingerprint, policy_key, uid
from .ledger import check, current, day, scan
from .metatables import FinanceDecision as Event
from .metatables import Invoice, InvoiceLine, JournalEntry, Posting
from .service import exact


class Origin(Input):
    invoice_uid: UUID
    line_uid: UUID
    source_version: Version
    version: Version


class Proposal(Command):
    kind: Literal["propose"]
    origin: Origin
    grant_uid: UUID | None = None
    obligation: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,95}$")
    date: date
    currency: str
    reason: Text
    translations: dict[str, Text] = Field(default_factory=dict, max_length=24)
    evidence: Text
    rule: Text
    lines: list[ManualLine] = Field(min_length=2, max_length=100)


class Reject(Command):
    kind: Literal["reject"]
    uid: UUID
    reason: Text


def source(book, origin):
    query = select(Invoice.uid).where(
        Invoice.uid == origin.invoice_uid,
        Invoice.operating_company_uid == book.company,
        Invoice.kind == "vendor",
        Invoice.currency_uid == book.currency,
        Invoice.version == origin.version,
        Invoice.state == "posted",
    )
    current(book.store.read(query))
    entry = book.origin("invoices", origin.invoice_uid)
    current(
        len(entry) == 1
        and origin.source_version
        and entry[0]["source_version"] == origin.source_version
    )
    lines = book.store.read(
        select(InvoiceLine.__table__).where(
            InvoiceLine.invoice_uid == origin.invoice_uid, InvoiceLine.uid == origin.line_uid
        )
    )
    current(
        lines
        and any(
            p["source_line_uid"] == str(origin.line_uid)
            for p in book.original_lines(entry[0]["uid"])
        )
    )
    return (
        lines[0],
        entry[0],
        GuardedStatement(query.with_for_update(), expect_rows=1, label="posted_source"),
    )


def sources(book):
    """Offer only posted vendor lines with confirmed original posting attribution."""
    rows = scan(
        book.store,
        select(Invoice.uid, Invoice.name, Invoice.version)
        .where(
            Invoice.operating_company_uid == book.company,
            Invoice.kind == "vendor",
            Invoice.state == "posted",
            Invoice.currency_uid == book.currency,
        )
        .order_by(Invoice.name, Invoice.uid),
    )
    items = []
    for row in rows:
        entries = book.origin("invoices", row["uid"])
        if not entries or not entries[0]["source_version"]:
            continue
        posted = {p["source_line_uid"] for p in book.original_lines(entries[0]["uid"])}
        for line in book.store.read(
            select(InvoiceLine.__table__)
            .where(InvoiceLine.invoice_uid == uid(row["uid"]))
            .order_by(InvoiceLine.position)
        ):
            if line["uid"] in posted:
                items.append(
                    dict(
                        uid=line["uid"],
                        display_name=f"{row['name']} · Line {line['position']} · {line['description']}",
                        origin=dict(
                            invoice_uid=row["uid"],
                            line_uid=line["uid"],
                            version=row["version"],
                            source_version=entries[0]["source_version"],
                        ),
                        entry=entries[0]["uid"],
                        net=line["net_total"],
                        tax=line["tax_total"],
                    )
                )
    return items


def history(a):
    rows = scan(
        a.store,
        select(Event.__table__)
        .where(
            Event.environment_uid == a.scope,
            Event.kind == "adjustment",
            Event.decision["company"].as_string() == str(a.company),
        )
        .order_by(Event.occurred_at.desc(), Event.version.desc(), Event.uid),
    )
    return [
        dict(
            **r["decision"],
            uid=r["subject_uid"],
            version=r["version"],
            request_uid=r["uid"],
            actor_uid=r["actor_uid"],
            recorded=r["occurred_at"],
        )
        for r in rows
    ]


def journal(a, key):
    return Journal(a.finance, a.scope, "adjustment", key)


@exact
def prepare(a, cmd, subject, operation, request=None):
    book = a.book
    guards = []
    if cmd.grant_uid:
        check(a.grants is not None, "Missing submission authority.", "forbidden", 403)
        grant, guard = a.grants.check(cmd.grant_uid, "finance.adjustment-submit", request)
        guards.append(guard)
    else:
        grant = None
    check(cmd.currency == book.code, "Use the company currency.")
    _, entry, guard = source(book, cmd.origin)
    guards.append(guard)
    check(
        cmd.date >= day(entry["accounting_date"]), "Choose a date on or after the original entry."
    )
    controls = {
        str(book.settings["defaults"].get(key))
        for key in ("payable", "receivable", "employee_payable")
    }
    controls.update(
        str(p["account_uid"])
        for p in scan(
            book.store,
            select(Posting.account_uid)
            .where(
                Posting.operating_company_uid == a.company,
                Posting.account_role.in_(("payable", "receivable", "employee_payable")),
            )
            .distinct()
            .order_by(Posting.account_uid),
        )
    )
    check(
        all(str(line.account) not in controls for line in cmd.lines),
        "Keep control balances on the original document.",
    )
    check(len({line.account for line in cmd.lines}) >= 2, "Use distinct posting accounts.")
    parts = [
        book.part(
            "manual",
            item.amount,
            account=item.account,
            memo=item.description,
            line=cmd.origin.line_uid,
        )
        for item in cmd.lines
    ]
    header = book.add(
        "adjustment",
        subject,
        parts,
        reference=cmd.obligation,
        description=cmd.reason,
        date_value=cmd.date,
        source=cmd.origin.invoice_uid,
        version=cmd.origin.source_version,
        operation=operation,
    )
    return guards, header, grant


def decide(a, cmd, request=None):
    reject = isinstance(cmd, Reject)
    a.finance.require("finance.post" if reject else "finance.write")
    key = (
        cmd.uid
        if reject
        else policy_key(
            a.company, cmd.origin.invoice_uid, cmd.origin.line_uid, cmd.obligation.casefold()
        )
    )
    log = journal(a, key)
    checksum = fingerprint(cmd.model_dump(mode="json"))
    if not reject and cmd.grant_uid:
        a.grants.check(cmd.grant_uid, "finance.adjustment-submit", request)
    if log.replay(cmd.request_uid, checksum) is None:
        current(
            log.version == cmd.expected_version
            and (not log.version or log.current["company"] == str(a.company))
        )
        if reject:
            current(log.current.get("status") == "pending")
            log.save(
                cmd,
                dict(
                    company=str(a.company),
                    status="rejected",
                    reason=cmd.reason,
                    previous=log.rows[0]["uid"],
                ),
            )
        else:
            current(log.current.get("status") not in ("posted", "reversed"))
            if cmd.grant_uid and log.version:
                current(str(cmd.grant_uid) == log.current.get("proposal", {}).get("grant_uid"))
            guards, _, grant = prepare(a, cmd, key, cmd.request_uid, request)
            log.save(
                cmd,
                dict(
                    company=str(a.company),
                    status="pending",
                    proposal=cmd.model_dump(mode="json"),
                    previous=log.rows[0]["uid"] if log.version else None,
                    producer=grant["pin"] if grant else None,
                    chart=a.book.version,
                ),
                guards,
            )
    return dict(uid=str(key), request_uid=str(cmd.request_uid), version=cmd.expected_version + 1)


def confirm(a, intent, operation):
    log = journal(a, intent.uid)
    current(
        log.version == intent.version
        and log.current.get("status") == "pending"
        and log.current["company"] == str(a.company)
        and log.current["chart"] == a.book.version
    )
    cmd = Proposal.model_validate(log.current["proposal"])
    guards, header, _ = prepare(a, cmd, intent.uid, operation)
    return [*guards, *a.book.steps(), *effect(a, log, operation, header, "posted")]


def effect(a, log, operation, header, status):
    current(log.current.get("company") == str(a.company))
    current(
        status == "posted"
        or (
            log.current.get("status") == "posted"
            and log.current["entry"] == str(header["original_uid"])
        )
    )
    data = dict(
        company=str(a.company),
        status=status,
        operation=str(operation),
        entry=str(header["uid"]),
        previous=log.rows[0]["uid"],
        reason=header["description"],
    )
    return [log.guard(), log.append(uuid5(operation, "adjustment"), fingerprint(data), data)]


def void_guard(invoice):
    e = JournalEntry
    reversed_entries = select(e.original_uid).where(
        e.original_uid.is_not(None), e.resource == "adjustment"
    )
    return GuardedStatement(
        select(e.uid)
        .where(
            e.resource == "adjustment",
            e.source_uid == uid(invoice),
            e.phase == "post",
            e.uid.not_in(reversed_entries),
        )
        .with_for_update(),
        expect_rows=0,
        label="active_adjustment",
    )
