"""Exercise the actual Finance provider and guarded transactions on verified local SQLite."""

from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, insert, select

from src.erp.finance.accounting import Accounting, companies
from src.erp.finance.accounting_contracts import ReportQuery, Source, Submission, parse_intent
from src.erp.finance.accounting_reports import Reports
from src.erp.finance.errors import FinanceError
from src.erp.finance.metatables import BankAccount, JournalEntry
from src.erp.finance.service import Service


@pytest.fixture
def books(business):
    s = business["service"]
    scope = UUID(s.store.data_source_uid)
    company = business["company"]["uid"]

    def open_book():
        return Accounting(s, scope, company)

    return open_book


def send(books, op=None, **command):
    return books().submit(
        Submission.model_validate({"operation": op or uuid4(), "command": command})
    )


def report(books, kind, **filters):
    return Reports(books().book).run(ReportQuery(kind=kind, through=date.today(), **filters))


def post(books, **intent):
    view = books().preview(parse_intent.validate_python(intent))
    op = uuid4()
    receipt = send(books, op, kind="post", token=view["token"])
    assert books().receipt(op) == receipt
    assert send(books, op, kind="post", token=view["token"]) == receipt
    with pytest.raises(FinanceError):
        send(books, kind="post", token=view["token"])
    return books().detail(receipt["entry"]["uid"])


def test_controlled_setup_manual_reversal_and_reports(books, business):
    b = books()
    assert any(item["uid"] == str(b.company) for item in companies(b.finance))
    config = b.configuration()
    accounts = b.book.settings["defaults"]
    values = dict(
        name="Equipment", code="0042", description="test", type="Asset", parent=None, posting=True
    )
    op = uuid4()
    first = send(books, op, kind="account", values=values)
    assert send(books, op, kind="account", values=values) == first
    with pytest.raises(FinanceError):
        send(books, kind="account", values=values)
    new = books().configuration()
    row = next(a for a in new["accounts"] if a["code"] == "0042")
    with pytest.raises(FinanceError):
        send(
            books,
            kind="settings",
            version=config["version"],
            lockedThrough=None,
            defaults=accounts,
            funding={},
        )
    with pytest.raises(FinanceError):
        send(
            books,
            kind="account",
            previous=dict(uid=row["uid"], version=1),
            values={**values, "parent": row["uid"]},
        )
    send(books, kind="archive", uid=row["uid"], version=1)
    with pytest.raises(FinanceError):
        send(books, kind="restore", uid=row["uid"], version=1)
    send(books, kind="restore", uid=row["uid"], version=2)
    intent = dict(
        kind="manual",
        date=str(date.today()),
        description="Equipment entry",
        lines=[
            dict(account=key, amount=amount, description="test")
            for key, amount in [
                (row["uid"], "10.01"),
                (row["uid"], "12.39"),
                (accounts["payable"], "-22.40"),
            ]
        ],
    )
    entry = post(books, **intent)
    assert len(entry["lines"]) == 3 and entry["canReverse"]
    assert "22.40" in report(books, "exceptions")["rows"][0]["cells"][0]
    with pytest.raises(FinanceError, match="precede"):
        books().preview(
            parse_intent.validate_python(
                dict(
                    kind="reverse",
                    original=entry["uid"],
                    date=date.today() - timedelta(days=1),
                    reason="Earlier day",
                )
            )
        )
    assert Decimal(report(books, "trial")["totals"][0]["cells"][-1]) == 0
    assert Decimal(report(books, "balance")["totals"][0]["cells"][0]) == Decimal("22.40")
    old = report(books, "ledger")
    reverse = post(
        books,
        kind="reverse",
        original=entry["uid"],
        date=str(date.today()),
        reason="Incorrect posting",
    )
    assert reverse["original"]["uid"] == entry["uid"]
    assert books().detail(entry["uid"])["reversal"]["uid"] == reverse["uid"]
    assert not report(books, "exceptions")["rows"]
    with pytest.raises(FinanceError):
        report(books, "trial", snapshot=old["snapshot"])
    preview = books().preview(parse_intent.validate_python(intent))
    send(
        books,
        kind="settings",
        version=books().book.version,
        lockedThrough=str(date.today()),
        defaults=accounts,
        funding={},
    )
    with pytest.raises(FinanceError):
        send(books, kind="post", token=preview["token"])
    with pytest.raises(FinanceError, match="locked"):
        books().preview(parse_intent.validate_python(intent))
    assert len(books().journals()["entries"]) == 2


def test_bill_partial_tax_and_assignment_lifecycle(books, business):
    bill = business["new"](kind="vendor")
    source = Source(kind="invoice", uid=bill["uid"])
    b = books()
    roles = b.book.settings["defaults"]
    review = b.review(source)
    line = review["rows"][0]
    assignment = dict(
        kind="assign",
        version=1,
        source=source,
        rows=[
            dict(
                uid=line["uid"],
                account=roles["inventory"],
                tax=dict(assigned="15", account=roles["tax_recoverable"]),
            )
        ],
        funding=None,
    )
    send(books, **assignment)
    with pytest.raises(FinanceError):
        send(books, **assignment)
    s = b.finance
    latest = s.get("invoices", bill["uid"])
    draft = s.draft_payload("invoices", latest)
    saved = s.save(
        "invoices", {**draft, "notes": "unchanged terms"}, uid=bill["uid"], expected_version=2
    )
    assert saved["lines"][0]["uid"] == line["uid"]
    entry = post(books, kind="source", source=source, version=3)
    assert {part["account"]: Decimal(part["amount"]) for part in entry["lines"]} == {
        roles["inventory"]: 105,
        roles["tax_recoverable"]: 15,
        roles["payable"]: -120,
    }
    assert entry["source"]["uid"] == bill["uid"]
    assert all(line["party"] == bill["party_name"] for line in entry["lines"])
    assert sum(line.get("sourceLine") == "Line 1" for line in entry["lines"]) == 2
    assert books().review(source)["rows"] == []
    with pytest.raises(FinanceError):
        books().preview(
            parse_intent.validate_python(
                dict(kind="reverse", date=str(date.today()), original=entry["uid"], reason="No")
            )
        )
    assert Decimal(report(books, "payables")["totals"][0]["cells"][-1]) == 120
    payment = business["new"]("payments", kind="vendor", amount="40")
    post(books, kind="source", source=Source(kind="payment", uid=payment["uid"]), version=1)
    assert Decimal(report(books, "payables")["totals"][0]["cells"][-1]) == 80
    assert not report(books, "exceptions")["rows"]
    applied = s.allocate(
        dict(
            request_uid=uuid4(),
            invoice_uid=bill["uid"],
            payment_uid=payment["uid"],
            expected_invoice_version=4,
            expected_payment_version=2,
            amount="40",
        )
    )
    assert len(report(books, "payables")["rows"]) == 1
    before = s.reverse_allocation(
        applied["allocation_uid"], applied["invoice"]["version"], applied["payment"]["version"]
    )
    assert len(report(books, "payables")["rows"]) == 2 and len(books().journals()["entries"]) == 2
    s.transition("invoices", bill["uid"], "void", before["invoice"]["version"], "Incorrect bill")
    assert len(books().review(source)["entries"]) == 2
    assert Decimal(report(books, "balance")["totals"][0]["cells"][0]) == -40


def test_no_partial_mutations_scope_roles_and_period(books, business):
    b = books()
    s = b.finance
    limited = Service(s.store, s.actor_uid, {"finance.read"}, s.dependencies)
    viewer = Accounting(limited, b.scope, b.company)
    with pytest.raises(FinanceError) as forbidden:
        viewer.submit(
            Submission(operation=uuid4(), command={"kind": "archive", "uid": uuid4(), "version": 1})
        )
    assert forbidden.value.status == 403
    today = date.today()
    roles = b.book.settings["defaults"]
    for key, amount in [(uuid4(), "-1"), (roles["bank"], "-1.001"), (roles["bank"], "-2")]:
        with pytest.raises(FinanceError):
            books().preview(
                parse_intent.validate_python(
                    dict(
                        kind="manual",
                        date=today,
                        description="Invalid",
                        lines=[
                            dict(account=roles["expense"], description="", amount="1"),
                            dict(account=key, description="", amount=amount),
                        ],
                    )
                )
            )
    assert not s.store.read(select(JournalEntry.uid).where(JournalEntry.company_uid == b.company))
    with pytest.raises(FinanceError):
        report(books, "income", **{"from": today + timedelta(days=1)})
    assert books().receipt(uuid4())["state"] == "pending"


def test_funding_scope_mapping_and_void(books, business):
    b = books()
    s = b.finance
    bank, foreign = uuid4(), uuid4()
    s.store.write(
        [
            insert(BankAccount).values(
                [
                    dict(
                        uid=key,
                        environment_uid=scope,
                        company_uid=b.company,
                        currency_uid=b.book.currency,
                        masked_label="Card",
                        fingerprint=key.hex * 2,
                        intake_version=1,
                    )
                    for key, scope in [(bank, b.scope), (foreign, uuid4())]
                ]
            )
        ]
    )
    try:
        cfg = books().configuration()
        assert [x["uid"] for x in cfg["funding"]] == [str(bank)]
        payment = business["new"]("payments", kind="vendor", amount="42")
        src = Source(kind="payment", uid=payment["uid"])

        def assign(key):
            send(books, kind="assign", version=1, source=src, rows=[], funding=key)

        def mapping(account):
            send(
                books,
                kind="settings",
                version=books().book.version,
                defaults=b.book.settings["defaults"],
                lockedThrough=None,
                funding={bank: account},
            )

        with pytest.raises(FinanceError, match="unavailable"):
            assign(foreign)
        mapping(None)
        with pytest.raises(FinanceError, match="active posting account"):
            assign(bank)
        send(
            books,
            kind="account",
            values=dict(
                name="Corporate card",
                code="CARD",
                description="",
                type="Liability",
                parent=None,
                posting=True,
            ),
        )
        account = next(a["uid"] for a in books().configuration()["accounts"] if a["code"] == "CARD")
        mapping(account)
        assign(bank)
        entry = post(books, kind="source", source=src, version=2)
        assert [
            (line["account"], Decimal(line["amount"]))
            for line in entry["lines"]
            if line["account"] == account
        ] == [(account, -42)]
        mapping(None)
        s.transition("payments", payment["uid"], "void", 3, "Wrong card")
        assert all(Decimal(item["cells"][-1]) == 0 for item in report(books, "trial")["rows"])
    finally:
        s.store.write([delete(BankAccount).where(BankAccount.uid.in_([bank, foreign]))])


def test_opening_and_comparison(books):
    roles = books().book.settings["defaults"]
    today = date.today()
    post(
        books,
        kind="opening",
        date=today,
        description="Brought forward",
        lines=[
            dict(account=roles["bank"], amount="300", description="Cash"),
            dict(account=roles["equity"], amount="-300", description="Capital"),
        ],
    )
    result = report(books, "trial", **{"from": today})
    assert all(
        Decimal(item["cells"][1]) == 0 and Decimal(item["cells"][2]) == 0 for item in result["rows"]
    )
    balances = report(books, "balance", comparison={"through": str(today - timedelta(days=1))})
    assert list(map(Decimal, balances["totals"][0]["cells"])) == [300, 0]


@pytest.mark.parametrize("receive_first", [False, True])
def test_purchase_clears_and_return_reverses_variance(books, business, receive_first):
    b = books()
    s = b.finance
    move = uuid4()
    key = uuid4()
    roles = b.book.settings["defaults"]

    def receive():
        s.transact(
            s.plan_inventory_valuation(move, b.company, b.book.currency, "92.50", purchase="100")
        )

    def bill():
        order = dict(
            uid=str(uuid4()),
            name="Purchase",
            state="confirmed",
            bill_uid=None,
            supplier_uid=business["party"]["uid"],
            operating_company_uid=str(b.company),
            currency_uid=str(b.book.currency),
            notes="",
            lines=[
                dict(
                    uid=str(uuid4()),
                    item_uid=str(uuid4()),
                    unit_uid=str(uuid4()),
                    description="Stock",
                    quantity="1",
                    unit_price="100",
                    net_total="100.00",
                    discount="0",
                    snapshot=dict(kind="product", item_name="Stock"),
                )
            ],
        )
        _, steps = s.plan_from_purchase(
            order, dict(request_uid=key, name="BILL-" + key.hex.upper(), document_date=date.today())
        )
        s.transact(steps)
        business["documents"].append(("invoices", key))
        s.transition("invoices", key, "post", 1)

    for action in [receive, bill] if receive_first else [bill, receive]:
        action()
    amounts = {r["uid"]: Decimal(r["cells"][-1]) for r in report(books, "trial")["rows"]}
    assert amounts[roles["stock_clearing"]] == 0
    assert amounts[roles["variance"]] == Decimal("7.50")
    assert amounts[roles["inventory"]] == Decimal("92.50")
    reverse = uuid4()
    s.transact(
        s.plan_inventory_valuation(reverse, b.company, b.book.currency, "-92.50", reverse=move)
    )
    amounts = {
        r["account_role"]: Decimal(r["amount"]) for r in s.inventory_valuation(reverse)["items"]
    }
    assert amounts == {
        "inventory": Decimal("-92.50"),
        "variance": Decimal("-7.50"),
        "stock_clearing": 100,
    }
    with pytest.raises(FinanceError):
        s.plan_inventory_valuation(uuid4(), b.company, b.book.currency, "-92.50", reverse=move)


def test_changed_terms_invalidate_assignment_and_preview(books, business):
    b = books()
    s = b.finance
    bill = business["new"](kind="vendor")
    source = Source(kind="invoice", uid=bill["uid"])
    roles = b.book.settings["defaults"]
    item = b.review(source)["rows"][0]
    send(
        books,
        kind="assign",
        version=1,
        source=source,
        rows=[
            dict(
                uid=item["uid"],
                account=roles["inventory"],
                tax=dict(assigned="15", account=roles["tax_recoverable"]),
            )
        ],
        funding=None,
    )
    preview = b.preview(parse_intent.validate_python(dict(kind="source", source=source, version=2)))
    draft = s.draft_payload("invoices", s.get("invoices", bill["uid"]))
    draft["lines"][0]["unit_price"] = "75"
    saved = s.save("invoices", draft, uid=bill["uid"], expected_version=2)
    assert saved["lines"][0]["uid"] != item["uid"]
    assert books().review(source)["rows"][0]["account"] == roles["expense"]
    with pytest.raises(FinanceError):
        send(books, kind="post", token=preview["token"])
    assert not books().journals()["entries"]
