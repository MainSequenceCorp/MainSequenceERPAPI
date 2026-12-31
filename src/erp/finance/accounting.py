"""Finance accounting application service. Business validation remains authoritative on commit."""

from datetime import datetime, timedelta
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import insert, select, update

from metatables.compiled_sql.v1 import GuardedStatement

from . import accounting_contracts as schema
from . import adjustments
from .decisions import fingerprint, uid
from .errors import FinanceError
from .ledger import FUNDING, KINDS, ROLES, Book, check, current, label, role_types, scan
from .metatables import (
    RESOURCES,
    Account,
    BankAccount,
    EmployeeExpense,
    FinanceDecision,
    InvoiceLine,
)
from .metatables import JournalEntry as Entry
from .service import exact, now

SOURCES = {value: key for key, value in KINDS.items()}
PAGE_SIZE = 25


def choice(row):
    return {"uid": str(row["uid"]), "display_name": row["reference"]}


def companies(finance):
    finance.require("finance.read")
    items = []
    currencies = {}
    index = 0
    today = now().date()
    while True:
        page = finance.dependencies.collection("companies", page_index=index, page_size=100)
        for row in page["items"]:
            if row.get("archived_at"):
                continue
            currency = row["currency_uid"]
            if currency not in currencies:
                currencies[currency] = finance.dependencies.base.get("currencies", currency)["code"]
            items.append(
                dict(
                    uid=row["uid"],
                    display_name=row.get("display_name") or row["name"],
                    currency=currencies[currency],
                    today=today.isoformat(),
                    periodStart=today.replace(day=1).isoformat(),
                )
            )
        if not page["pageInfo"]["hasNextPage"]:
            return items
        index += 1


def line_view(row):
    return dict(
        uid=str(row["uid"]),
        ordinal=row["ordinal"],
        label=row["account_label"],
        amount=row["amount"],
        description=row["description"],
        account=str(row["account_uid"]),
    )


class Accounting:
    def __init__(self, finance, scope, company):
        finance.require("finance.read")
        self.finance = finance
        self.store = finance.store
        self.scope = uid(scope)
        self.book = Book(finance, company)
        self.company = self.book.company
        self.actor = finance.actor_uid
        self.grants = None

    def banks(self):
        return scan(
            self.store,
            select(BankAccount.__table__)
            .where(
                BankAccount.company_uid == self.company,
                BankAccount.environment_uid == self.scope,
                BankAccount.currency_uid == self.book.currency,
            )
            .order_by(BankAccount.uid),
        )

    def configuration(self):
        b = self.book
        settings = b.settings
        return dict(
            company=str(self.company),
            version=b.version,
            lockedThrough=settings["locked_through"],
            accounts=[
                dict(
                    uid=str(a["uid"]),
                    display_name=label(a),
                    code=a["code"],
                    name=a["name"],
                    description=a["description"],
                    type=a["category"],
                    parent=a["parent_uid"],
                    posting=a["posting"],
                    archivedAt=a["archived_at"],
                    version=a["version"],
                )
                for a in b.accounts.values()
            ],
            defaults=[
                dict(
                    uid=role,
                    display_name=name,
                    account=settings["defaults"].get(role),
                    types=role_types(role),
                    help="Choose the posting account for " + name.lower() + ".",
                )
                for role, (_, name) in ROLES.items()
            ],
            funding=[
                dict(
                    uid=a["uid"],
                    display_name=a["masked_label"],
                    account=settings["funding"].get(
                        str(a["uid"]), settings["defaults"].get("bank")
                    ),
                    types=FUNDING,
                    help="Map this bank or card to the company's chart.",
                )
                for a in self.banks()
            ],
        )

    def change_chart(self, command):
        b = self.book
        if isinstance(command, schema.Settings):
            current(command.version == b.version)
            check(
                set(command.defaults) == set(ROLES),
                "Supply all default roles, including unassigned roles.",
            )
            current(set(command.funding) == {uid(a["uid"]) for a in self.banks()})
            for role, key in command.defaults.items():
                if key:
                    b.account(key, role_types(role))
            for key in command.funding.values():
                if key:
                    b.account(key, FUNDING)
            data = command.model_dump(mode="json")
            return b.config_steps(
                dict(
                    defaults=data["defaults"],
                    funding=data["funding"],
                    locked_through=command.lockedThrough,
                )
            )
        previous = command.previous if isinstance(command, schema.Change) else command
        key = previous.uid if previous else uuid4()
        old = b.accounts.get(str(key))
        if previous:
            current(old and previous.version == old["version"])
        children = [a for a in b.accounts.values() if str(a["parent_uid"]) == str(key)]
        if isinstance(command, schema.Archive):
            archive = command.kind == "archive"
            current(bool(old["archived_at"]) != archive)
            check(
                not archive or not any(not a["archived_at"] for a in children),
                "Move or archive child accounts first.",
            )
            linked = list(b.settings["defaults"].values()) + list(b.settings["funding"].values())
            check(
                not archive or str(key) not in linked,
                "Replace the account in settings before archiving it.",
            )
            if not archive and old["parent_uid"]:
                check(
                    not b.accounts[str(old["parent_uid"])]["archived_at"],
                    "Restore the parent first.",
                )
            patch = dict(archived_at=now() if archive else None)
        else:
            v = command.values
            check(not old or not old["archived_at"], "Restore the account before editing.")
            check(
                not any(a["code"] == v.code and k != str(key) for k, a in b.accounts.items()),
                "Account code already exists.",
            )
            if old:
                check(
                    old["category"] == v.type and old["posting"] == v.posting,
                    "Create a replacement account to change its category or use.",
                )
            cursor = v.parent
            visited = {str(key)}
            while cursor:
                row = b.accounts.get(str(cursor))
                check(
                    row
                    and str(cursor) not in visited
                    and not row["archived_at"]
                    and not row["posting"]
                    and row["category"] == v.type,
                    "Choose a non-circular parent group of the same type.",
                )
                visited.add(str(cursor))
                cursor = row["parent_uid"]
            patch = dict(
                code=v.code,
                name=v.name,
                description=v.description,
                category=v.type,
                posting=v.posting,
                parent_uid=v.parent,
            )
        if old:
            write = GuardedStatement(
                update(Account)
                .where(
                    Account.company_uid == self.company,
                    Account.uid == key,
                    Account.version == previous.version,
                )
                .values(**patch, version=previous.version + 1)
                .returning(Account.uid),
                expect_rows=1,
                label="account_version",
            )
        else:
            write = insert(Account).values(uid=key, company_uid=self.company, version=1, **patch)
        return [*b.config_steps({}), write]

    def source(self, source):
        resource = SOURCES[source.kind]
        if resource in RESOURCES:
            row = self.finance.get(resource, source.uid)
        elif resource == "expenses":
            from .employee_expenses import EmployeeExpenses

            row = EmployeeExpenses(self.finance, scope=self.scope)._row(source.uid)
        else:
            return None
        check(
            uid(row["operating_company_uid"]) == self.company,
            "Source unavailable.",
            "not_found",
            404,
        )
        return row

    def review(self, source):
        row = self.source(source)
        resource = SOURCES[source.kind]
        entries = scan(
            self.store,
            select(Entry.__table__)
            .where(
                Entry.company_uid == self.company,
                Entry.resource.in_(
                    [resource, "adjustment"] if resource == "invoices" else [resource]
                ),
                Entry.source_uid == source.uid,
            )
            .order_by(Entry.occurred_at, Entry.uid),
        )
        check(row or entries, "Source unavailable.", "not_found", 404)
        b = self.book
        name = (
            row.get("name") or row.get("supplier_reference") or "Employee expense"
            if row
            else "Stock movement"
        )
        draft = bool(row and row["state"] == "draft")
        result = dict(
            company=str(self.company),
            currency=b.code,
            source=dict(
                kind=source.kind,
                uid=str(source.uid),
                display_name=name,
                version=row["version"] if row else entries[0]["source_version"],
            ),
            entries=[choice(e) for e in entries],
            rows=[],
            editable=draft,
            canPost=False,
            blockers=[],
            funding=None,
        )
        # Posted amounts and saved account labels come from the journal.
        # Today's defaults cannot describe a historical posting.
        if not draft:
            return result
        assigned = row.get("accounting") or {}
        saved = {item["uid"]: item for item in assigned.get("rows", [])}

        def default(role):
            return b.settings["defaults"].get(role)

        if resource == "payments":
            options = [dict(uid=a["uid"], display_name=a["masked_label"]) for a in self.banks()]
            result["funding"] = dict(selected=assigned.get("funding"), options=options)
        else:
            customer = row.get("kind") == "customer"
            rows = row["lines"] if resource == "invoices" else [row]
            for item in rows:
                prior = saved.get(str(item["uid"]), {})
                role = (
                    "income"
                    if customer
                    else "stock_clearing"
                    if (item.get("source") or {}).get("stock_purchase")
                    else "expense"
                )
                selected = prior.get("account") or default(role)
                tax = None
                if Decimal(item.get("tax_total") or "0"):
                    tax_role = "tax_payable" if customer else "tax_recoverable"
                    share = prior.get("tax") or {}
                    tax = dict(
                        amount=item["tax_total"],
                        fullAmountRequired=customer,
                        assigned=share.get("assigned", item["tax_total"]),
                        account=share.get("account") or default(tax_role),
                        types=role_types(tax_role),
                    )
                result["rows"].append(
                    dict(
                        uid=str(item["uid"]),
                        display_name=item.get("description") or name,
                        gross=item.get("total") or "Unconfirmed",
                        types=role_types(role),
                        account=selected,
                        tax=tax,
                    )
                )
        if draft and resource == "expenses":
            result["blockers"].append(
                "Approve or settle this expense in the employee expense workflow."
            )
        elif draft:
            try:
                check(uid(row["currency_uid"]) == b.currency, "Review the company currency.")
                b.document(resource, row)
                result["canPost"] = "finance.post" in self.finance.capabilities
            except FinanceError as exc:
                result["blockers"].append(exc.message)
        return result

    def assign(self, command):
        source = command.source
        review = self.review(source)
        current(review["editable"] and review["source"]["version"] == command.version)
        rows = review["rows"]
        current([r["uid"] for r in rows] == [str(r.uid) for r in command.rows])
        if command.funding:
            check(
                review["funding"]
                and str(command.funding) in {str(a["uid"]) for a in review["funding"]["options"]},
                "Funding account is unavailable.",
            )
            self.book.choose("bank", bank=command.funding)
        for saved, item in zip(rows, command.rows, strict=True):
            if item.account:
                self.book.account(item.account, saved["types"])
            current(bool(saved["tax"]) == bool(item.tax))
            if item.tax:
                value = self.finance.quantize(item.tax.assigned, self.book.money, strict=True)
                maximum = Decimal(saved["tax"]["amount"])
                check(
                    0 <= value <= maximum and (not value or item.tax.account),
                    "Check the approved tax amount and account.",
                )
                if "Revenue" in saved["types"]:
                    check(value == maximum, "The full tax on a customer invoice must be assigned.")
                if item.tax.account:
                    self.book.account(item.tax.account, saved["tax"]["types"])
        data = command.model_dump(mode="json", include={"rows", "funding"})
        resource = SOURCES[source.kind]
        model = EmployeeExpense if source.kind == "expense" else RESOURCES[resource]
        patch = dict(accounting=data, version=command.version + 1)
        if source.kind != "expense":
            patch.update(updated_by_uid=self.actor, updated_at=now())
        guard = GuardedStatement(
            update(model)
            .where(
                model.uid == source.uid,
                model.operating_company_uid == self.company,
                model.version == command.version,
                model.state == "draft",
            )
            .values(**patch)
            .returning(model.uid),
            expect_rows=1,
            label="assignment_source",
        )
        return [
            *self.book.config_steps(),
            guard,
            self.finance.audit(resource, source.uid, "assign", command.version + 1, ["accounting"]),
        ]

    def journal(self, key):
        rows = self.store.read(
            select(Entry.__table__).where(Entry.company_uid == self.company, Entry.uid == uid(key))
        )
        check(rows, "Journal entry unavailable.", "not_found", 404)
        return rows[0]

    def journals(self, cursor=0):
        rows = self.store.read(
            select(Entry.__table__)
            .where(Entry.company_uid == self.company)
            .order_by(Entry.accounting_date.desc(), Entry.occurred_at.desc(), Entry.uid)
            .limit(PAGE_SIZE + 1)
            .offset(cursor)
        )
        return dict(
            company=str(self.company),
            entries=[
                dict(**choice(row), date=row["accounting_date"], description=row["description"])
                for row in rows[:PAGE_SIZE]
            ],
            next=str(cursor + PAGE_SIZE) if len(rows) > PAGE_SIZE else None,
        )

    def display_lines(self, header, lines):
        resource = header["resource"]
        model = RESOURCES.get("invoices" if resource == "adjustment" else resource)
        if resource == "expenses":
            model = EmployeeExpense
        party = None
        positions = {}
        if model is not None:
            name = model.person_name if resource == "expenses" else model.party_name
            labels = self.store.read(
                select(name.label("display_name")).where(
                    model.uid == uid(header["source_uid"]),
                    model.operating_company_uid == self.company,
                )
            )
            if labels:
                party = labels[0]["display_name"]
                if resource in ("invoices", "adjustment"):
                    positions = {
                        r["uid"]: r["position"]
                        for r in self.store.read(
                            select(InvoiceLine.uid, InvoiceLine.position).where(
                                InvoiceLine.invoice_uid == uid(header["source_uid"])
                            )
                        )
                    }
        result = []
        for line in lines:
            view = line_view(line)
            if line["source_line_uid"]:
                view["sourceLineUid"] = str(line["source_line_uid"])
            if line["party_uid"] and party:
                view["party"] = party
            position = positions.get(str(line["source_line_uid"]))
            if position:
                view["sourceLine"] = f"Line {position}"
            result.append(view)
        return result

    def detail(self, key):
        row = self.journal(key)
        reversal = self.store.read(
            select(Entry.__table__).where(
                Entry.company_uid == self.company, Entry.original_uid == uid(key)
            )
        )
        result = dict(
            **choice(row),
            company=str(self.company),
            currency=self.book.code,
            date=row["accounting_date"],
            timestamp=row["occurred_at"],
            description=row["description"],
            operation=row["operation_uid"],
            actor="Current user"
            if str(row["actor_uid"]) == str(self.actor)
            else "Finance user"
            if row["actor_uid"]
            else "Historical posting",
            lines=self.display_lines(row, self.book.original_lines(key)),
            canReverse=row["resource"] in ("manual", "opening", "adjustment")
            and not reversal
            and not row["original_uid"],
        )
        if reversal:
            result["reversal"] = choice(reversal[0])
        if row["original_uid"]:
            result["original"] = choice(self.journal(row["original_uid"]))
        if row["resource"] == "adjustment":
            result["adjustment"] = row["record_uid"]
            result["source"] = dict(
                kind="invoice",
                uid=row["source_uid"],
                version=row["source_version"],
                display_name=row["reference"],
            )
        if row["resource"] in KINDS and (row["resource"] != "expenses" or row["source_version"]):
            result["source"] = dict(
                kind=KINDS[row["resource"]],
                uid=row["source_uid"],
                version=row["source_version"],
                display_name=row["reference"],
            )
        return result

    def plan(self, intent, token, operation):
        b = self.book
        if isinstance(intent, schema.Adjustment):
            return adjustments.confirm(self, intent, operation)
        if isinstance(intent, schema.Manual):
            parts = [
                b.part("manual", item.amount, account=item.account, memo=item.description)
                for item in intent.lines
            ]
            b.add(
                intent.kind,
                token,
                parts,
                reference=intent.description,
                description=intent.description,
                date_value=intent.date,
                operation=operation,
            )
        elif isinstance(intent, schema.Reverse):
            origin = self.journal(intent.original)
            check(
                origin["resource"] in ("manual", "opening", "adjustment"),
                "Reverse this entry from the original transaction.",
            )
            header = b.reverse(origin, intent.reason, intent.date, operation)
            if origin["resource"] == "adjustment":
                log = adjustments.journal(self, origin["record_uid"])
                return [*b.steps(), *adjustments.effect(self, log, operation, header, "reversed")]
        else:
            check(
                intent.source.kind in ("invoice", "payment"),
                "Use the source workflow to post this record.",
            )
            self.source(intent.source)
            return self.finance.plan_transition(
                SOURCES[intent.source.kind],
                intent.source.uid,
                "post",
                intent.version,
                book=b,
                operation=operation,
            )
        return b.steps()

    def preview_data(self):
        header = self.book.headers[0]
        return dict(
            company=str(self.company),
            currency=self.book.code,
            date=str(header["accounting_date"]),
            description=header["description"],
            **(
                {"adjustment": str(header["record_uid"])}
                if header["resource"] == "adjustment"
                else {}
            ),
            lines=[
                {**line, "uid": str(index)}
                for index, line in enumerate(self.display_lines(header, self.book.lines), 1)
            ],
        )

    def event(self, key, kind, subject, digest, data):
        return insert(FinanceDecision).values(
            uid=uid(key),
            environment_uid=self.scope,
            kind=kind,
            subject_uid=uid(subject),
            version=1,
            actor_uid=self.actor,
            request_digest=digest,
            decision=data,
            occurred_at=now(),
        )

    def lookup(self, key, kind):
        rows = self.store.read(
            select(FinanceDecision.__table__).where(
                FinanceDecision.uid == uid(key),
                FinanceDecision.kind == kind,
                FinanceDecision.environment_uid == self.scope,
                FinanceDecision.actor_uid == self.actor,
            )
        )
        if rows and rows[0]["decision"].get("company") == str(self.company):
            return rows[0]
        return None

    @exact
    def preview(self, intent):
        self.finance.require("finance.post")
        self.book = Book(self.finance, self.company)
        token = uuid4()
        self.plan(intent, token, token)
        data = self.preview_data()
        expires = (now() + timedelta(minutes=15)).isoformat()
        proof = dict(
            company=str(self.company),
            version=self.book.version,
            intent=intent.model_dump(mode="json"),
            expires=expires,
        )
        self.finance.transact(
            [self.event(token, "accounts.preview", token, fingerprint(data), proof)]
        )
        return dict(**data, token=str(token), expires=expires)

    def receipt(self, operation):
        row = self.lookup(operation, "accounts.receipt")
        if row:
            return row["decision"]
        return dict(company=str(self.company), operation=str(operation), state="pending")

    @exact
    def submit(self, request):
        op = request.operation
        cmd = request.command
        self.finance.require(
            "finance.post"
            if cmd.kind == "post"
            else "finance.write"
            if cmd.kind == "assign"
            else "finance.configure"
        )
        digest = fingerprint(request.model_dump(mode="json"))
        prior = self.lookup(op, "accounts.receipt")
        if prior:
            current(prior["request_digest"] == digest)
            return prior["decision"]
        self.book = Book(self.finance, self.company)
        result = dict(company=str(self.company), operation=str(op), state="committed")
        subject = op
        if cmd.kind == "post":
            subject = cmd.token
            proof = self.lookup(cmd.token, "accounts.preview")
            current(
                proof
                and proof["decision"]["version"] == self.book.version
                and datetime.fromisoformat(proof["decision"]["expires"]) > now()
            )
            steps = self.plan(
                schema.parse_intent.validate_python(proof["decision"]["intent"]), cmd.token, op
            )
            current(fingerprint(self.preview_data()) == proof["request_digest"])
            result["entry"] = choice(self.book.headers[0])
        elif cmd.kind == "assign":
            steps = self.assign(cmd)
        else:
            steps = self.change_chart(cmd)
        steps.append(self.event(op, "accounts.receipt", subject, digest, result))
        try:
            self.finance.transact(steps)
        except FinanceError as exc:
            if exc.status == 409:
                prior = self.lookup(op, "accounts.receipt")
                if prior and prior["request_digest"] == digest:
                    return prior["decision"]
            raise
        return result
