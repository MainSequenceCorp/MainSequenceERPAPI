"""Upgrade signed postings in place. Never duplicate a financial effect."""

from collections import defaultdict
from decimal import Decimal, localcontext
from uuid import uuid5

import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None

# Frozen conversion policy for 0012 roles. Do not import current application logic.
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
P = "erp_finance__posting"
A = "erp_finance__account"
J = "erp_finance__journal_entry"
S = "erp_finance__accounting_settings"


def columns(*spec):
    return [
        sa.Column(name.removesuffix("?"), kind, nullable=name.endswith("?")) for name, kind in spec
    ]


def upgrade():
    u = sa.Uuid()
    stamp = sa.DateTime(timezone=True)
    acct = op.create_table(
        A,
        sa.Column("uid", u, primary_key=True),
        *columns(
            ("company_uid", u),
            ("code", sa.String(40)),
            ("name", sa.String(160)),
            ("description", sa.String(1000)),
            ("category", sa.String(16)),
            ("parent_uid?", u),
            ("posting", sa.Boolean()),
            ("archived_at?", stamp),
            ("version", sa.BigInteger()),
        ),
        sa.ForeignKeyConstraint(["parent_uid"], [A + ".uid"]),
        sa.UniqueConstraint("company_uid", "code", name="uq_finance_account_code"),
        sa.CheckConstraint(
            "category IN ('Asset','Liability','Equity','Revenue','Expense')",
            name="ck_finance_category",
        ),
        sa.CheckConstraint("version > 0", name="ck_finance_account_version"),
    )
    settings = op.create_table(
        S,
        sa.Column("uid", u, primary_key=True),
        *columns(
            ("currency_uid", u),
            ("version", sa.BigInteger()),
            ("defaults", sa.JSON()),
            ("funding", sa.JSON()),
            ("locked_through?", sa.Date()),
        ),
    )
    entry = op.create_table(
        J,
        sa.Column("uid", u, primary_key=True),
        *columns(
            ("company_uid", u),
            ("currency_uid", u),
            ("accounting_date", sa.Date()),
            ("reference", sa.String(300)),
            ("description", sa.String(2000)),
            ("resource", sa.String(16)),
            ("record_uid", u),
            ("source_uid", u),
            ("source_version", sa.BigInteger()),
            ("phase", sa.String(8)),
            ("original_uid?", u),
            ("actor_uid?", u),
            ("operation_uid", u),
            ("occurred_at", stamp),
        ),
        sa.ForeignKeyConstraint(["original_uid"], [J + ".uid"]),
        sa.UniqueConstraint("resource", "record_uid", "phase", name="uq_finance_journal_origin"),
        sa.UniqueConstraint("original_uid", name="uq_finance_journal_original"),
    )
    op.create_index("ix_finance_journal_period", J, ["company_uid", "accounting_date"])
    for kind in ("invoice", "payment", "employee_expense"):
        op.add_column("erp_finance__" + kind, sa.Column("accounting", sa.JSON(none_as_null=True)))
    additions = columns(
        ("entry_uid", u),
        ("ordinal", sa.Integer()),
        ("account_uid", u),
        ("account_label", sa.String(220)),
        ("description", sa.String(4000)),
        ("party_uid?", u),
        ("source_line_uid?", u),
    )
    for col in additions:
        op.add_column(P, sa.Column(col.name, col.type, nullable=True))
    with localcontext() as context:
        context.prec = 80
        backfill(op.get_bind(), acct, settings, entry)
    with op.batch_alter_table(P) as batch:
        batch.drop_constraint("uq_finance_posting_role", type_="unique")
        for col in additions:
            if not col.nullable:
                batch.alter_column(col.name, existing_type=col.type, nullable=False)
        batch.create_unique_constraint("uq_finance_entry_ordinal", ["entry_uid", "ordinal"])
        batch.create_foreign_key("fk_finance_line_entry", J, ["entry_uid"], ["uid"])
        batch.create_foreign_key("fk_finance_line_account", A, ["account_uid"], ["uid"])


def backfill(db, acct, settings, entry):
    # Explicit UUID typing is needed when reflecting a SQLite CHAR(32).
    posting = sa.table(
        P,
        *(
            sa.column(k, sa.Uuid())
            for k in (
                "uid",
                "record_uid",
                "operating_company_uid",
                "currency_uid",
                "entry_uid",
                "account_uid",
                "party_uid",
            )
        ),
        *(
            sa.column(k)
            for k in (
                "account_role",
                "amount",
                "phase",
                "resource",
                "description",
                "ordinal",
                "account_label",
            )
        ),
        sa.column("occurred_at", sa.DateTime(timezone=True)),
    )
    groups = defaultdict(list)
    books = {}
    for line in db.execute(sa.select(posting).order_by(posting.c.phase, posting.c.uid)).mappings():
        groups[line.resource, line.record_uid, line.phase].append(line)
    origins = {}
    for (resource, key, phase), rows in groups.items():
        first = rows[0]
        company = first.operating_company_uid
        currency = first.currency_uid
        if any(
            (r.operating_company_uid, r.currency_uid) != (company, currency) for r in rows
        ) or sum(Decimal(r.amount) for r in rows):
            raise RuntimeError("Resolve inconsistent legacy journal before upgrade")
        if company not in books:
            defaults = {role: str(uuid5(company, "account:" + role)) for role in ROLES}
            db.execute(
                acct.insert(),
                [
                    dict(
                        uid=uuid5(company, "account:" + role),
                        company_uid=company,
                        code=role.upper(),
                        category=category,
                        name=name,
                        description="",
                        posting=True,
                        version=1,
                    )
                    for role, (category, name) in ROLES.items()
                ],
            )
            db.execute(
                settings.insert().values(
                    uid=company, currency_uid=currency, defaults=defaults, funding={}, version=1
                )
            )
            books[company] = currency
        if currency != books[company]:
            raise RuntimeError("Resolve mixed company currencies before upgrade")
        original = origins.get((resource, key))
        if phase == "void" and not original:
            raise RuntimeError("Reversal has no original")
        identity = uuid5(key, resource + ":" + phase)
        origins[resource, key] = identity
        stamp = first.occurred_at
        day = stamp.date()
        party = None
        label = "Historical " + resource
        if resource in ("invoices", "payments"):
            doc = sa.table(
                "erp_finance__" + resource[:-1],
                sa.column("uid", sa.Uuid()),
                sa.column("document_date", sa.Date()),
                sa.column("party_uid", sa.Uuid()),
                sa.column("name"),
            )
            found = db.execute(sa.select(doc).where(doc.c.uid == key)).first()
            if found:
                party = found.party_uid
                label = found.name
                if phase == "post":
                    day = found.document_date
        db.execute(
            entry.insert().values(
                uid=identity,
                company_uid=company,
                currency_uid=currency,
                accounting_date=day,
                reference=label,
                description="Converted " + phase,
                resource=resource,
                record_uid=key,
                source_uid=key,
                source_version=0,
                phase=phase,
                original_uid=original,
                operation_uid=key,
                occurred_at=stamp,
            )
        )
        for index, row in enumerate(rows, 1):
            role = row.account_role
            db.execute(
                posting.update()
                .where(posting.c.uid == row.uid)
                .values(
                    entry_uid=identity,
                    ordinal=index,
                    account_uid=uuid5(company, "account:" + role),
                    account_label=role.upper() + " · " + ROLES[role][1],
                    description=label,
                    party_uid=party,
                )
            )


def downgrade():
    raise RuntimeError("Restore a verified pre-upgrade backup to avoid erasing journal history.")
