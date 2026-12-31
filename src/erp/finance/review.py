"""One revision across all delegated accounting projections."""

from typing import Literal
from uuid import UUID

from pydantic import Field
from sqlalchemy import select

from .accounting_contracts import Input, ReportQuery
from .accounting_reports import Reports
from .decisions import fingerprint, uid
from .ledger import Book, check, current, scan
from .metatables import EmployeeExpense, Invoice, InvoiceLine, Payment


class Review(Input):
    grant_uid: UUID
    kind: Literal["chart", "sources", "journals", "detail", "report"]
    entry: UUID | None = None
    report: ReportQuery | None = None
    snapshot: str | None = Field(default=None, max_length=64)
    cursor: int = Field(default=0, strict=True, ge=0)


def documents(book):
    rows = []
    for resource, model in [
        ("invoices", Invoice),
        ("payments", Payment),
        ("expenses", EmployeeExpense),
    ]:
        fields = [model.uid, model.version, model.state]
        if model != EmployeeExpense:
            fields.extend([model.total, model.allocated, model.document_date, model.kind])
        rows.extend(
            dict(resource=resource, **row)
            for row in scan(
                book.store,
                select(*fields)
                .where(model.operating_company_uid == book.company)
                .order_by(model.uid),
            )
        )
    return rows


def revision(book, grant):
    r = Reports(book)
    r.read()
    docs = documents(book)
    return (
        fingerprint(
            [
                grant,
                book.currency,
                book.code,
                book.money["minor_units"],
                book.money["rounding"],
                r.snapshot,
                docs,
            ]
        ),
        r,
        docs,
    )


def subset(row, *keys):
    return {k: row[k] for k in keys}


def review(a, q):
    b = a.book
    snapshot, r, docs = revision(b, q.grant_uid)
    current((not q.cursor or q.snapshot) and (not q.snapshot or q.snapshot == snapshot))
    check(
        (q.kind == "detail") == bool(q.entry) and (q.kind == "report") == bool(q.report),
        "Check the review projection.",
    )
    result = dict(company=str(a.company), currency=b.code, snapshot=snapshot)
    if q.report:
        check(
            not q.report.snapshot and not q.report.cursor,
            "Use the outer review cursor and snapshot.",
        )
        report = Reports(b).run(
            q.report.model_copy(update={"snapshot": r.snapshot, "cursor": str(q.cursor)})
        )
        for row in report["rows"]:
            if q.report.kind in ("ledger", "exceptions", "receivables", "payables"):
                row["label"] = q.report.kind
            if q.report.kind == "ledger":
                row["cells"][2] = ""
        result.update(
            report, snapshot=snapshot, next=int(report["next"]) if report["next"] else None
        )
    else:
        start, stop = q.cursor, q.cursor + 50
        if q.kind == "chart":
            items = [
                subset(
                    v,
                    "uid",
                    "code",
                    "name",
                    "category",
                    "parent_uid",
                    "posting",
                    "archived_at",
                    "version",
                )
                for v in b.accounts.values()
            ]
            result.update(
                version=b.version,
                lockedThrough=b.settings["locked_through"],
                defaults=b.settings["defaults"],
            )
        elif q.kind == "sources":
            items = docs
            origins = {
                (e["resource"], e["source_uid"]): e
                for e in r.entries.values()
                if e["phase"] == "post"
            }
            for doc in items[start:stop]:
                original = origins.get((doc["resource"], doc["uid"]))
                doc["source_version"] = (original or {}).get("source_version") or None
                doc["entry"] = (original or {}).get("uid")
                if doc["resource"] == "invoices":
                    posted = {
                        p["source_line_uid"]
                        for p in r.lines.get(doc["entry"], [])
                        if p["source_line_uid"]
                    }
                    doc["lines"] = [
                        dict(**line, attributed=line["uid"] in posted)
                        for line in scan(
                            b.store,
                            select(
                                InvoiceLine.uid,
                                InvoiceLine.position,
                                InvoiceLine.net_total,
                                InvoiceLine.tax_total,
                                InvoiceLine.total,
                            )
                            .where(InvoiceLine.invoice_uid == uid(doc["uid"]))
                            .order_by(InvoiceLine.position),
                        )
                    ]
        else:
            items = []
            for e in r.entries.values():
                if q.entry and str(q.entry) != e["uid"]:
                    continue
                item = subset(
                    e,
                    "uid",
                    "resource",
                    "source_uid",
                    "source_version",
                    "accounting_date",
                    "phase",
                    "original_uid",
                )
                if q.entry:
                    item["lines"] = [
                        subset(p, "uid", "ordinal", "account_uid", "amount", "source_line_uid")
                        for p in r.lines[e["uid"]]
                    ]
                items.append(item)
            check(not q.entry or items, "Entry unavailable.", "not_found", 404)
        current(not start or start < len(items))
        result.update(items=items[start:stop], next=stop if stop < len(items) else None)
    current(revision(Book(a.finance, a.company), q.grant_uid)[0] == snapshot)
    return result
