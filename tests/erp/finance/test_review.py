from datetime import timedelta
from uuid import UUID, uuid4

import pytest

from src.erp.finance import adjustments, assets
from src.erp.finance.accounting import Accounting
from src.erp.finance.accounting_contracts import Adjustment, Reverse, Submission
from src.erp.finance.errors import FinanceError
from src.erp.finance.metatables import FinanceDecision
from src.erp.finance.review import Review, review
from src.erp.user_preferences.errors import UserPreferencesError
from src.erp.user_preferences.review_access import Grant, Grants, now


@pytest.fixture
def case(business):
    s = business["service"]
    scope, company = UUID(s.store.data_source_uid), UUID(business["company"]["uid"])

    def book():
        return Accounting(s, scope, company)

    draft = business["new"](
        kind="vendor",
        document_date=now().date(),
        due_date=now().date(),
        lines=[dict(description="identical", quantity="1", unit_price="100", tax_rate="0")] * 2,
    )
    invoice = s.transition("invoices", draft["uid"], "post", draft["version"])
    return book, invoice


def proposal(a, **changes):
    defaults = a.book.settings["defaults"]
    data = dict(
        kind="propose",
        request_uid=uuid4(),
        expected_version=0,
        origin=adjustments.sources(a.book)[0]["origin"],
        currency=a.book.code,
        obligation="assessment",
        reason="separate review",
        rule="rule-v1",
        evidence="private reference",
        date=now().date(),
        lines=[
            dict(account=defaults[role], amount=amount, description="test")
            for role, amount in [("expense", "20"), ("tax_payable", "-20")]
        ],
    )
    return adjustments.Proposal(**{**data, **changes})


def post(book, intent):
    token = book().preview(intent)["token"]
    cmd = Submission(operation=uuid4(), command=dict(kind="post", token=token))
    result = book().submit(cmd)
    assert book().submit(cmd) == result == book().receipt(cmd.operation)
    with pytest.raises(FinanceError):
        book().submit(cmd.model_copy(update={"operation": uuid4()}))
    return book().detail(result["entry"]["uid"])


def test_decision_review_and_reversal(case):
    book, invoice = case
    cmd = proposal(book())
    result = adjustments.decide(book(), cmd)
    assert adjustments.decide(book(), cmd) == result
    with pytest.raises(FinanceError):
        adjustments.decide(book(), proposal(book(), obligation="ASSESSMENT"))
    key = result["uid"]
    intent = Adjustment(kind="adjustment", uid=key, version=1)
    token = book().preview(intent)["token"]
    adjustments.decide(book(), proposal(book(), expected_version=1))
    with pytest.raises(FinanceError):
        book().submit(Submission(operation=uuid4(), command=dict(kind="post", token=token)))
    intent.version = 2
    entry = post(book, intent)
    assert entry["canReverse"] and all(
        p["sourceLineUid"] == str(cmd.origin.line_uid) for p in entry["lines"]
    )
    assert entry["source"]["version"] == cmd.origin.source_version
    assert book().finance.get("invoices", invoice["uid"]) == invoice

    def void():
        return book().finance.transition(
            "invoices", invoice["uid"], "void", invoice["version"], "Cancelled"
        )

    with pytest.raises(FinanceError):
        void()
    rev = post(
        book, Reverse(kind="reverse", original=entry["uid"], date=now().date(), reason="withdrawn")
    )
    assert rev["original"]["uid"] == entry["uid"]
    assert [r["status"] for r in adjustments.history(book())] == [
        "reversed",
        "posted",
        "pending",
        "pending",
    ]
    other = adjustments.decide(book(), proposal(book(), obligation="other"))
    void()
    with pytest.raises(FinanceError):
        book().preview(Adjustment(kind="adjustment", uid=other["uid"], version=1))


def test_review_and_grant(case, monkeypatch):
    book, invoice = case
    a = book()
    grant = Grant(
        request_uid=uuid4(),
        binding="connector",
        enabled=True,
        expected_version=0,
        expires=now() + timedelta(days=1),
    )
    grants = Grants(a.finance, a.scope, a.company, FinanceDecision, FinanceError, lambda *_: True)
    pin = dict(workflow="finance.accounting-review", generation=1)
    monkeypatch.setattr(grants, "pin", lambda *_: dict(pin))
    grants.save(grant)
    grants.check(grant.request_uid, pin["workflow"], object())
    q = Review(kind="sources", grant_uid=grant.request_uid)
    first = review(book(), q)
    doc = first["items"][0]
    assert len({line["uid"] for line in doc["lines"] if line["attributed"]}) == 2
    assert doc["source_version"] == 1 and doc["version"] == 2
    q.snapshot = first["snapshot"]
    q.kind = "detail"
    q.entry = doc["entry"]
    assert "identical" not in str(review(book(), q))
    q.entry = None
    q.kind = "report"
    for kind in ("trial", "ledger", "payables", "exceptions"):
        from src.erp.finance.accounting_contracts import ReportQuery

        q.report = ReportQuery(kind=kind, through=now().date())
        assert invoice["party_name"] not in str(review(book(), q))
    a.grants = grants
    with pytest.raises(UserPreferencesError):
        adjustments.decide(a, proposal(a, grant_uid=grant.request_uid), object())
    grant = grant.model_copy(update=dict(request_uid=uuid4(), expected_version=1))
    pin.update(workflow="finance.adjustment-submit")
    grants.save(grant)
    submitted = adjustments.decide(a, proposal(a, grant_uid=grant.request_uid), object())
    b = book()
    b.grants = grants
    token = b.preview(Adjustment(kind="adjustment", uid=submitted["uid"], version=1))["token"]
    pin["generation"] = 2
    with pytest.raises(UserPreferencesError):
        b.submit(Submission(operation=uuid4(), command=dict(kind="post", token=token)))
    pin["generation"] = 1
    grants.save(
        grant.model_copy(update=dict(request_uid=uuid4(), expected_version=2, enabled=False))
    )
    with pytest.raises(UserPreferencesError):
        b.submit(Submission(operation=uuid4(), command=dict(kind="post", token=token)))
    adjustments.decide(
        book(),
        adjustments.Reject(
            kind="reject",
            uid=submitted["uid"],
            reason="withdrawn",
            request_uid=uuid4(),
            expected_version=1,
        ),
    )
    a.finance.transition("invoices", invoice["uid"], "void", invoice["version"], "invalid")
    with pytest.raises(FinanceError):
        review(book(), q)


def test_asset_split_and_lifecycle(case):
    book, invoice = case
    a = book()
    lines = adjustments.sources(a.book)
    one, two = uuid4(), uuid4()

    def event(key, version, cost, kind="purchase", allocations=(), **extra):
        return assets.AssetEvent(
            asset_uid=key,
            name="Device",
            kind=kind,
            currency=a.book.code,
            cost=cost,
            effective=now().date(),
            request_uid=uuid4(),
            expected_version=version,
            evidence="private",
            allocations=[dict(**lines[i]["origin"], amount=value) for i, value in allocations],
            **extra,
        )

    cmd = event(one, 0, "60", allocations=[(0, "60")])
    result = assets.record(a, cmd)
    assert assets.record(a, cmd) == result
    with pytest.raises(FinanceError):
        assets.record(a, event(two, 0, "40", allocations=[(0, "40")]))
    with pytest.raises(FinanceError):
        assets.record(a, event(two, 1, "41", allocations=[(0, "41")]))
    second = event(two, 1, "50", allocations=[(0, "40"), (1, "10")])
    assets.record(a, second)
    upgrade = event(one, 2, "90", "improvement", [(1, "90")])
    assets.record(a, upgrade)
    assets.record(a, event(one, 3, "0", "service"))
    assets.record(a, event(one, 4, "5", "disposal"))
    assert assets.register(a)["assets"][0]["remaining"] == "145"
    with pytest.raises(FinanceError):
        assets.record(a, event(one, 5, "146", "disposal"))
    assets.record(a, event(one, 5, "145", "disposal"))
    with pytest.raises(FinanceError):
        assets.record(a, event(one, 6, "12", "improvement"))
    with pytest.raises(FinanceError):
        a.finance.transition("invoices", invoice["uid"], "void", invoice["version"], "cancelled")
    for v, original in enumerate([cmd, second, upgrade], 6):
        assets.record(
            a,
            event(
                original.asset_uid, v, original.cost, original.kind, corrects=original.request_uid
            ),
        )
    assets.record(a, event(uuid4(), 9, "80", "opening"))
    assert "private" not in str(assets.register(a, delegated=True))
    assert len(a.journals()["entries"]) == 1
    a.finance.transition("invoices", invoice["uid"], "void", invoice["version"], "cancelled")


def test_competing_approvals_and_allocations(case):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    book, _ = case
    draft = proposal(book())
    pending = adjustments.decide(book(), draft)
    intent = Adjustment(kind="adjustment", uid=pending["uid"], version=1)
    commands = [
        Submission(
            operation=uuid4(), command=dict(kind="post", token=book().preview(intent)["token"])
        )
        for _ in range(2)
    ]

    def compete(action):
        start = Barrier(2)

        def run(index):
            start.wait(timeout=10)
            try:
                return action(index)
            except FinanceError as exc:
                assert exc.status == 409
                return None

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(run, range(2)))
        assert sum(o is not None for o in outcomes) == 1

    compete(lambda i: book().submit(commands[i]))
    assert len(book().journals()["entries"]) == 2
    second = adjustments.decide(book(), proposal(book(), obligation="separate"))
    post(book, Adjustment(kind="adjustment", uid=second["uid"], version=1))
    assert len(book().journals()["entries"]) == 3

    def allocate(_):
        return assets.record(
            book(),
            assets.AssetEvent(
                asset_uid=uuid4(),
                request_uid=uuid4(),
                expected_version=0,
                kind="purchase",
                name="Asset",
                effective=now().date(),
                cost="70",
                currency="EUR",
                evidence="Receipt",
                allocations=[dict(**draft.origin.model_dump(), amount="70")],
            ),
        )

    compete(allocate)
    assert len(assets.register(book())["assets"]) == 1


def test_reject_invalid_effects_and_stale_review(case, business):
    book, invoice = case
    cmd = proposal(book())
    defaults = book().book.settings["defaults"]
    for field, value in (
        ("amount", "20.001"),
        ("amount", "21"),
        ("account", UUID(defaults["payable"])),
        ("account", uuid4()),
    ):
        bad = cmd.model_copy(deep=True)
        setattr(bad.lines[0], field, value)
        with pytest.raises(FinanceError):
            adjustments.decide(book(), bad)
    assert not adjustments.history(book())
    pending = adjustments.decide(book(), cmd)
    intent = Adjustment(kind="adjustment", uid=pending["uid"], version=1)
    token = book().preview(intent)["token"]
    payment = business["new"]("payments", kind="vendor", document_date=now().date())
    svc = business["service"]
    payment = svc.transition("payments", payment["uid"], "post", payment["version"])
    query = Review(grant_uid=uuid4(), kind="chart")
    query.snapshot = review(book(), query)["snapshot"]
    svc.allocate(
        dict(
            request_uid=uuid4(),
            amount="10",
            invoice_uid=invoice["uid"],
            payment_uid=payment["uid"],
            expected_invoice_version=invoice["version"],
            expected_payment_version=payment["version"],
        )
    )
    with pytest.raises(FinanceError):
        review(book(), query)
    with pytest.raises(FinanceError):
        book().submit(Submission(operation=uuid4(), command=dict(kind="post", token=token)))
    assert adjustments.history(book())[0]["status"] == "pending"
