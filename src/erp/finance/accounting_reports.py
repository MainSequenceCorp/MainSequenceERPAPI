"""Exact, company-scoped financial reports over immutable journal lines."""

from collections import Counter, defaultdict
from decimal import Decimal

from sqlalchemy import select

from .decisions import fingerprint, uid
from .ledger import check, current, day, label, scan
from .metatables import AccountingSettings, Allocation, Invoice, Payment, Posting
from .metatables import JournalEntry as Entry
from .service import exact, now

ZERO = Decimal(0)
PAGE = 50


def journal_target(entry):
    return dict(kind="journal", uid=str(entry["uid"]))


def ledger_target(account):
    return dict(kind="ledger", account=str(account))


def row(key, name, *values, target=None):
    return dict(
        uid=str(key),
        label=name,
        cells=[format(v, "f") if isinstance(v, Decimal) else str(v) for v in values],
        target=target,
    )


def in_range(when, period):
    return (not period.start or when >= period.start) and when <= period.through


class Reports:
    def __init__(self, book):
        self.b = book
        self.store = book.store
        self.company = book.company
        self.accounts = book.accounts
        self.warnings = []

    def state(self):
        return scan(
            self.store,
            select(Entry.uid).where(Entry.company_uid == self.company).order_by(Entry.uid),
        )

    def links(self):
        return scan(
            self.store,
            select(Allocation.__table__)
            .select_from(
                Allocation.__table__.join(Invoice.__table__, Invoice.uid == Allocation.invoice_uid)
            )
            .where(Invoice.operating_company_uid == self.company)
            .order_by(Allocation.uid),
        )

    def read(self):
        entries = scan(
            self.store,
            select(Entry.__table__)
            .where(Entry.company_uid == self.company)
            .order_by(Entry.accounting_date, Entry.occurred_at, Entry.uid),
        )
        self.entries = {r["uid"]: r for r in entries}
        self.lines = defaultdict(list)
        for part in scan(
            self.store,
            select(Posting.__table__)
            .where(Posting.operating_company_uid == self.company)
            .order_by(Posting.entry_uid, Posting.ordinal),
        ):
            current(
                part["entry_uid"] in self.entries
                and part["account_uid"] in self.accounts
                and uid(part["currency_uid"]) == self.b.currency
            )
            self.lines[part["entry_uid"]].append(part)
        self.allocations = self.links()
        self.snapshot = fingerprint(
            [self.company, self.b.version, sorted(self.entries), self.allocations]
        )
        for entry in entries:
            current(uid(entry["currency_uid"]) == self.b.currency)
            parts = self.lines[entry["uid"]]
            if len(parts) < 2 or sum(Decimal(p["amount"]) for p in parts):
                self.warnings.append(
                    "A journal entry needs a balance check. Review integrity before using these figures."
                )

    def movements(self, through):
        for entry in self.entries.values():
            when = day(entry["accounting_date"])
            if when <= through:
                for part in self.lines[entry["uid"]]:
                    yield entry, when, part, Decimal(part["amount"])

    def ordered(self):
        return sorted(
            ((key, item) for key, item in self.accounts.items() if item["posting"]),
            key=lambda pair: pair[1]["code"],
        )

    def trial(self, q):
        amounts = defaultdict(lambda: [ZERO, ZERO, ZERO])
        for entry, when, part, value in self.movements(q.through):
            values = amounts[part["account_uid"]]
            if (q.start and when < q.start) or (entry["resource"] == "opening" and when == q.start):
                values[0] += value
            elif value > 0:
                values[1] += value
            else:
                values[2] -= value
        rows = []
        totals = [ZERO] * 4
        for key, a in self.ordered():
            if key not in amounts:
                continue
            opening, debit, credit = amounts[key]
            values = [opening, debit, credit, opening + debit - credit]
            rows.append(row(key, label(a), *values, target=ledger_target(key)))
            totals = [v + t for v, t in zip(values, totals, strict=True)]
        if totals[3]:
            self.warnings.append("The closing trial balance is out of balance.")
        return (
            ["Opening", "Debit", "Credit", "Closing"],
            rows,
            [row("all", "All accounts", *totals)],
        )

    def ledger(self, q):
        selected = str(q.account) if q.account else None
        check(not selected or selected in self.accounts, "Account is unavailable.")
        balances = defaultdict(Decimal)
        rows = []
        debit = credit = opening = ZERO
        for entry, when, part, value in self.movements(q.through):
            key = part["account_uid"]
            if selected and selected != key:
                continue
            balances[key] += value
            if (q.start and when < q.start) or (entry["resource"] == "opening" and when == q.start):
                opening += value
                continue
            debit += max(ZERO, value)
            credit += max(ZERO, -value)
            rows.append(
                row(
                    part["uid"],
                    entry["reference"],
                    when,
                    part["account_label"],
                    part["description"],
                    value if value > 0 else "",
                    -value if value < 0 else "",
                    balances[key],
                    target=journal_target(entry),
                )
            )
        return (
            ["Date", "Account", "Description", "Debit", "Credit", "Account balance"],
            rows,
            [
                row("opening", "Opening", "", "", "", "", "", opening),
                row("total", "Period total", "", "", "", debit, credit, opening + debit - credit),
            ],
        )

    def statement(self, q):
        balance = q.kind == "balance"
        categories = ("Asset", "Liability", "Equity") if balance else ("Revenue", "Expense")
        periods = [q] + ([q.comparison] if q.comparison else [])
        amounts = []
        for period in periods:
            bucket = defaultdict(Decimal)
            for entry, when, part, value in self.movements(period.through):
                if not balance and not in_range(when, period):
                    continue
                key = part["account_uid"]
                category = self.accounts[key]["category"]
                sign = -1 if category in ("Liability", "Equity", "Revenue") else 1
                bucket[key] += value * sign
                bucket[category] += value * sign
            bucket["result"] = bucket["Revenue"] - bucket["Expense"]
            bucket["net"] = bucket["Liability"] + bucket["Equity"] + bucket["result"]
            amounts.append(bucket)
        rows = []
        totals = []
        for category in categories:
            for key, account in self.ordered():
                if account["category"] == category and any(key in period for period in amounts):
                    rows.append(
                        row(
                            key,
                            category + " · " + label(account),
                            *(a[key] for a in amounts),
                            target=ledger_target(key),
                        )
                    )
            totals.append(row(category, category, *(a[category] for a in amounts)))
        totals.append(
            row(
                "result",
                "Accumulated result" if balance else "Net result",
                *(a["result"] for a in amounts),
            )
        )
        if balance:
            totals.append(
                row("net", "Liabilities and equity including result", *(a["net"] for a in amounts))
            )
            if any(a["Asset"] != a["net"] for a in amounts):
                self.warnings.append("Assets differ from liabilities and equity.")
        return ["Current"] + (["Comparison"] if q.comparison else []), rows, totals

    def aging(self, q, customer):
        cutoff = q.through
        active = {}
        for entry in self.entries.values():
            if (
                entry["resource"] not in ("invoices", "payments")
                or day(entry["accounting_date"]) > cutoff
            ):
                continue
            key = (entry["resource"], entry["record_uid"])
            if entry["phase"] == "post":
                active[key] = entry
            else:
                active.pop(key, None)
        allocated = defaultdict(Decimal)
        for a in self.allocations:
            if day(a["created_at"]) > cutoff or (
                a["reversed_at"] and day(a["reversed_at"]) <= cutoff
            ):
                continue
            keys = [("invoices", a["invoice_uid"]), ("payments", a["payment_uid"])]
            if all(key in active for key in keys):
                for key in keys:
                    allocated[key] += Decimal(a["amount"])
        totals = [ZERO] * 6
        rows = []
        for resource, model in (("invoices", Invoice), ("payments", Payment)):
            query = select(
                model.uid,
                model.name,
                model.total,
                model.party_name,
                model.document_date,
                *([model.due_date] if resource == "invoices" else []),
            ).where(
                model.operating_company_uid == self.company,
                model.kind == ("customer" if customer else "vendor"),
            )
            for doc in scan(self.store, query.order_by(model.document_date, model.uid)):
                key = (resource, doc["uid"])
                if key not in active:
                    continue
                amount = Decimal(doc["total"]) - allocated[key]
                if not amount:
                    continue
                values = [ZERO] * 6
                if resource == "payments":
                    values[5] = -amount
                elif not doc["due_date"]:
                    values[4] = amount
                else:
                    days = (cutoff - day(doc["due_date"])).days
                    values[0 if days <= 0 else 1 if days <= 30 else 2 if days <= 60 else 3] = amount
                totals = [a + b for a, b in zip(values, totals, strict=True)]
                rows.append(
                    row(
                        doc["uid"],
                        doc["party_name"] + " · " + doc["name"],
                        *values,
                        sum(values),
                        target=dict(
                            kind="document",
                            source=dict(
                                kind="invoice" if resource == "invoices" else "payment",
                                uid=doc["uid"],
                            ),
                        ),
                    )
                )
        return (
            ["Current", "1–30 days", "31–60 days", "61+ days", "No due date", "Unallocated", "Net"],
            rows,
            [row("all", "Open items", *totals, sum(totals))],
        )

    def exceptions(self, q):
        rows = []
        for entry in self.entries.values():
            if day(entry["accounting_date"]) > q.through:
                continue
            parts = self.lines[entry["uid"]]
            if len(parts) < 2 or sum(Decimal(p["amount"]) for p in parts):
                rows.append(
                    row(
                        entry["uid"],
                        entry["reference"],
                        "Unbalanced journal",
                        target=journal_target(entry),
                    )
                )
            if entry["original_uid"]:
                before = self.lines[entry["original_uid"]]

                # Legacy rows did not have ordinals. Check multiplicities
                # and attribution without relying on migration row order.
                def effects(lines, sign):
                    return Counter(
                        (
                            line["account_uid"],
                            line["party_uid"],
                            line["source_line_uid"],
                            Decimal(line["amount"]) * sign,
                        )
                        for line in lines
                    )

                if effects(parts, 1) != effects(before, -1):
                    rows.append(
                        row(
                            entry["uid"] + "-reversal",
                            entry["reference"],
                            "Reversal differs from original",
                            target=journal_target(entry),
                        )
                    )
        for customer, role in ((True, "receivable"), (False, "payable")):
            _, _, totals = self.aging(q, customer)
            # Include direct adjustments to the current or historical control
            # accounts. Counting only tagged document lines would hide them.
            accounts = {self.b.settings["defaults"].get(role)}
            accounts.update(
                p["account_uid"]
                for _, _, p, _ in self.movements(q.through)
                if p["account_role"] == role
            )
            control = sum(
                (v for _, _, p, v in self.movements(q.through) if p["account_uid"] in accounts),
                ZERO,
            )
            difference = control * (1 if customer else -1) - Decimal(totals[0]["cells"][-1])
            if difference:
                rows.append(
                    row(
                        role,
                        ROLES_LABELS[role],
                        "Control and open items differ by " + format(difference, "f"),
                    )
                )
        return ["Finding"], rows, []

    @exact
    def run(self, q):
        check(
            (not q.start or q.start <= q.through) and (not q.account or q.kind == "ledger"),
            "Check the dates and account filter.",
        )
        if q.comparison:
            check(
                q.kind in ("income", "balance")
                and (not q.comparison.start or q.comparison.start <= q.comparison.through),
                "Invalid comparison.",
            )
        self.read()
        if q.snapshot:
            current(q.snapshot == self.snapshot)
        if q.kind in ("income", "balance"):
            headings, rows, totals = self.statement(q)
        elif q.kind in ("receivables", "payables"):
            headings, rows, totals = self.aging(q, q.kind == "receivables")
        elif q.kind == "exceptions":
            headings, rows, totals = self.exceptions(q)
        elif q.kind == "trial":
            headings, rows, totals = self.trial(q)
        else:
            headings, rows, totals = self.ledger(q)
        # Recheck the immutable entry set, allocation state and chart after
        # reading across pages. A concurrent change invalidates the snapshot.
        configs = self.store.read(
            select(AccountingSettings.version).where(AccountingSettings.uid == self.company)
        )
        current(
            (configs[0]["version"] if configs else 0) == self.b.version
            and [r["uid"] for r in self.state()] == sorted(self.entries)
            and self.links() == self.allocations
        )
        start = int(q.cursor or 0)
        check(not start or q.snapshot and start < len(rows), "Use the current report snapshot.")
        return dict(
            company=str(self.company),
            currency=self.b.code,
            kind=q.kind,
            snapshot=self.snapshot,
            generated=now().isoformat(),
            headings=headings,
            rows=rows[start : start + PAGE],
            totals=totals,
            next=str(start + PAGE) if start + PAGE < len(rows) else None,
            warnings=self.warnings,
        )


ROLES_LABELS = {"receivable": "Customer receivables", "payable": "Supplier balances"}
