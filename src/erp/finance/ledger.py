"""The single journal writer. Plans are joined to the source owner's guarded transaction."""

from datetime import date
from decimal import Decimal
from uuid import uuid4, uuid5

from sqlalchemy import insert, select, update

from metatables.compiled_sql.v1 import GuardedStatement

from .decisions import uid
from .errors import FinanceError
from .metatables import Account, Posting
from .metatables import AccountingSettings as Settings
from .metatables import JournalEntry as Entry
from .service import exact, now

ROLES = {
    "receivable": ("Asset", "Receivables"),
    "bank": ("Asset", "Cash and bank"),
    "tax_recoverable": ("Asset", "Recoverable tax"),
    "inventory": ("Asset", "Inventory"),
    "payable": ("Liability", "Supplier balances"),
    "employee_payable": ("Liability", "Employee balances"),
    "tax_payable": ("Liability", "Tax payable"),
    "stock_clearing": ("Liability", "Stock clearing"),
    "equity": ("Equity", "Opening equity"),
    "income": ("Revenue", "Revenue"),
    "expense": ("Expense", "Purchases and expenses"),
    "variance": ("Expense", "Purchase price variance"),
}
KINDS = {
    "invoices": "invoice",
    "payments": "payment",
    "expenses": "expense",
    "inventory": "movement",
}
COST = ("Expense", "Asset")
FUNDING = ("Asset", "Liability")


def check(ok, message, code="invalid_accounting", status=422):
    if not ok:
        raise FinanceError(status, code, message)


def current(ok):
    check(ok, "Reload the latest version and review the change.", "stale_accounting", 409)


def day(value):
    return date.fromisoformat(str(value)[:10])


def scan(store, query):
    """Stable order is mandatory. Never return partial totals when a page limit is reached."""
    rows = []
    while True:
        page = store.read(query.limit(100).offset(len(rows)), max_rows=100)
        rows.extend(page)
        if len(page) < 100:
            return rows


def label(row):
    return row["code"] + " · " + row["name"]


def role_types(role):
    return COST if role == "expense" else FUNDING if role == "bank" else (ROLES[role][0],)


def initial(company, role):
    category, name = ROLES[role]
    return dict(
        uid=uuid5(company, "account:" + role),
        company_uid=company,
        code=role.upper(),
        name=name,
        description="",
        category=category,
        parent_uid=None,
        posting=True,
        archived_at=None,
        version=1,
    )


def preserve_assignments(resource, old, values, lines):
    terms = ("kind", "party_uid", "operating_company_uid", "currency_uid", "document_date", "total")
    if any(str(old[k]) != str(values[k]) for k in terms):
        values["accounting"] = None
        return
    if resource == "payments":
        return

    # Equal duplicates retain order. An altered or removed line cannot
    # inherit an assignment from an adjacent row after reordering.
    def signature(row):
        return tuple(
            str(row.get(k))
            for k in (
                "description",
                "quantity",
                "unit_price",
                "discount",
                "tax_rate",
                "line_amount",
                "amount_basis",
                "net_total",
                "tax_total",
            )
        )

    pool = {}
    for row in old["lines"]:
        pool.setdefault(signature(row), []).append(row["uid"])
    for line in lines:
        identities = pool.get(signature(line))
        if identities:
            line["uid"] = uid(identities.pop(0))
        else:
            values["accounting"] = None
    if any(pool.values()):
        values["accounting"] = None


class Book:
    def __init__(self, finance, company, currency=None):
        self.finance = finance
        self.store = finance.store
        self.company = uid(company)
        owner = finance.dependencies.get("operating-companies", self.company)
        self.currency = uid(owner["currency_uid"])
        check(currency is None or uid(currency) == self.currency, "Company currency mismatch.")
        self.money = finance.dependencies.get("currencies", self.currency)
        self.code = self.money["code"]
        configs = self.store.read(select(Settings.__table__).where(Settings.uid == self.company))
        if configs:
            self.settings = configs[0]
            current(uid(self.settings["currency_uid"]) == self.currency)
            accounts = scan(
                self.store,
                select(Account.__table__)
                .where(Account.company_uid == self.company)
                .order_by(Account.uid),
            )
            self.version = self.settings["version"]
        else:
            accounts = [initial(self.company, role) for role in ROLES]
            self.settings = dict(
                uid=self.company,
                currency_uid=self.currency,
                locked_through=None,
                version=1,
                defaults={k: str(row["uid"]) for k, row in zip(ROLES, accounts, strict=True)},
                funding={},
            )
            self.version = 0
        self.accounts = {str(row["uid"]): row for row in accounts}
        self.headers = []
        self.lines = []

    def config_steps(self, changes=None):
        if not self.version:
            return [
                insert(Account).values(list(self.accounts.values())),
                insert(Settings).values(**{**self.settings, **(changes or {})}),
            ]
        where = (
            Settings.uid == self.company,
            Settings.version == self.version,
            Settings.currency_uid == self.currency,
        )
        if changes is None:
            statement = select(Settings.uid).where(*where).with_for_update()
        else:
            statement = (
                update(Settings)
                .where(*where)
                .values(**changes, version=self.version + 1)
                .returning(Settings.uid)
            )
        return [GuardedStatement(statement, expect_rows=1, label="accounting_configuration")]

    def account(self, key, categories=None):
        row = self.accounts.get(str(key))
        check(
            row and row["posting"] and not row["archived_at"],
            "Choose an active posting account in this company.",
            "account_required",
        )
        check(not categories or row["category"] in categories, "Account category is not eligible.")
        return row

    def choose(self, role, key=None, bank=None):
        if bank is not None:
            key = self.settings["funding"].get(str(bank), self.settings["defaults"].get("bank"))
        if key is None and bank is None:
            key = self.settings["defaults"].get(role)
        return self.account(key, role_types(role))

    def part(self, role, amount, *, account=None, bank=None, memo="", party=None, line=None):
        target = self.choose(role, account, bank) if role != "manual" else self.account(account)
        value = self.finance.quantize(amount, self.money, strict=True)
        return dict(
            account_uid=uid(target["uid"]),
            account_label=label(target),
            account_role=role,
            amount=format(value, "f"),
            description=memo[:4000],
            party_uid=uid(party) if party else None,
            source_line_uid=uid(line) if line else None,
        )

    def origin(self, resource, record):
        return self.store.read(
            select(Entry.__table__).where(
                Entry.company_uid == self.company,
                Entry.resource == resource,
                Entry.record_uid == uid(record),
                Entry.phase == "post",
            )
        )

    def original_lines(self, entry):
        return scan(
            self.store,
            select(Posting.__table__)
            .where(Posting.entry_uid == uid(entry))
            .order_by(Posting.ordinal),
        )

    @exact
    def add(
        self,
        resource,
        record,
        parts,
        *,
        reference,
        description,
        date_value,
        version=0,
        source=None,
        operation=None,
        original=None,
        identity=None,
    ):
        when = day(date_value)
        locked = self.settings["locked_through"]
        check(
            not locked or when > day(locked),
            "This accounting period is locked.",
            "locked_period",
            409,
        )
        check(when <= now().date(), "Future-dated entries cannot post.", "future_date")
        check(
            len(parts) >= 2 and sum(Decimal(p["amount"]) for p in parts) == 0,
            "Journal debits and credits must balance.",
            "unbalanced",
        )
        zero_valuation = resource == "inventory" and not any(Decimal(p["amount"]) for p in parts)
        check(
            zero_valuation or all(Decimal(p["amount"]) for p in parts),
            "Zero journal amounts are not allowed.",
        )
        identity = identity or uuid4()
        stamp = now()
        phase = "void" if original else "post"
        header = dict(
            uid=identity,
            company_uid=self.company,
            currency_uid=self.currency,
            accounting_date=when,
            reference=reference[:300],
            description=description[:2000],
            resource=resource,
            record_uid=uid(record),
            source_uid=uid(source or record),
            source_version=version,
            phase=phase,
            original_uid=uid(original) if original else None,
            actor_uid=self.finance.actor_uid,
            operation_uid=uid(operation or record),
            occurred_at=stamp,
        )
        self.headers.append(header)
        for index, part in enumerate(parts, 1):
            self.lines.append(
                dict(
                    **part,
                    uid=uuid4(),
                    entry_uid=identity,
                    ordinal=index,
                    resource=resource,
                    record_uid=uid(record),
                    operating_company_uid=self.company,
                    currency_uid=self.currency,
                    phase=phase,
                    occurred_at=stamp,
                )
            )
        return header

    @exact
    def reverse(self, original, reason, date_value, operation=None):
        key = uid(original["uid"])
        current(uid(original["company_uid"]) == self.company and original["phase"] == "post")
        check(
            day(date_value) >= day(original["accounting_date"]),
            "A reversal cannot precede the original entry.",
        )
        current(not self.store.read(select(Entry.uid).where(Entry.original_uid == key)))
        parts = []
        for row in self.original_lines(key):
            part = {k: row[k] for k in ("account_label", "account_role", "description")}
            for k in ("account_uid", "party_uid", "source_line_uid"):
                part[k] = uid(row[k]) if row[k] else None
            part["amount"] = format(-Decimal(row["amount"]), "f")
            parts.append(part)
        return self.add(
            original["resource"],
            original["record_uid"],
            parts,
            reference="Reversal · " + original["reference"],
            description=reason,
            date_value=date_value,
            version=original["source_version"],
            source=original["source_uid"],
            original=key,
            operation=operation or uuid4(),
        )

    @exact
    def document(self, resource, row, phase="post", *, operation=None, bank=None, reason=""):
        if phase == "void":
            origin = self.origin(resource, row["uid"])
            current(len(origin) == 1)
            return self.reverse(origin[0], reason, now().date(), operation)
        customer = row["kind"] == "customer"
        party = row.get("party_uid")
        total = Decimal(row["total"])
        parts = []
        assigned = row.get("accounting") or {}
        choices = {x["uid"]: x for x in assigned.get("rows", [])}
        control = "receivable" if customer else "payable"
        if resource == "payments":
            value = total if customer else -total
            parts = [
                self.part("bank", value, bank=bank or assigned.get("funding"), party=party),
                self.part(control, -value, party=party),
            ]
        else:
            parts.append(self.part(control, total if customer else -total, party=party))
            tax_role = "tax_payable" if customer else "tax_recoverable"
            for item in row["lines"]:
                key = item["uid"]
                choice = choices.get(str(key), {})
                source = item.get("source") or {}
                product = source.get("stock_purchase", False)
                role = "income" if customer else "stock_clearing" if product else "expense"
                gross = Decimal(item["total"])
                tax = Decimal(item["tax_total"])
                split = choice.get("tax") or {}
                share = Decimal(split.get("assigned", str(tax)))
                check(
                    0 <= share <= tax and (not customer or share == tax),
                    "Review the document tax split.",
                )
                factor = -1 if customer else 1
                memo = item["description"]
                if gross - share:
                    parts.append(
                        self.part(
                            role,
                            (gross - share) * factor,
                            account=choice.get("account"),
                            memo=memo,
                            party=party,
                            line=key,
                        )
                    )
                if share:
                    parts.append(
                        self.part(
                            tax_role,
                            share * factor,
                            account=split.get("account"),
                            memo=memo,
                            party=party,
                            line=key,
                        )
                    )
        return self.add(
            resource,
            row["uid"],
            parts,
            reference=row["name"],
            description=row["name"],
            date_value=row["document_date"],
            version=row.get("version", 1),
            operation=operation,
        )

    def steps(self):
        if not self.headers:
            return []
        return [
            *self.config_steps(),
            insert(Entry).values(self.headers),
            insert(Posting).values(self.lines),
        ]
