"""The numbers people act on ("safe to spend", budgets, totals), checked against sums worked out by hand or a second,
plain way. Everyone in these tests lives on 15 March 2026 with a bank account of 1.000 € (see conftest.me)."""
from datetime import date

from app import safe
from app import transactions as T

from .conftest import account, spend
from .test_inout import fixed_rates  # noqa: F401  (a fixture)
from .test_planning import rule


def move(me, amount, day, to, frm=None):
    return T.save(me, {"kind": "transfer", "amount": amount, "date": day, "account_id": frm or me.bank, "to_account_id": to})


def test_money_written_down_to_leave_later_isnt_safe_to_spend(me):
    """No income is planned, so safe to spend counts until the end of March."""
    jar, card = account(me, "jar", "savings"), account(me, "card", "credit_card")
    assert safe.safe_to_spend(me)["amount"] == 100000
    move(me, "200", "2026-03-20", jar)  # to savings next week: that money won't be there to spend
    assert safe.safe_to_spend(me)["amount"] == 80000
    move(me, "50", "2026-04-20", jar)  # after the end of the month: not yet
    assert safe.safe_to_spend(me)["amount"] == 80000
    spend(me, "30", "2026-03-18", account=card)
    move(me, "30", "2026-03-25", card)  # paying the card: its debt is already taken off, not twice
    assert safe.safe_to_spend(me)["amount"] == 77000
    move(me, "40", "2026-03-22", me.bank, frm=jar)  # coming back from savings later: on its way, so it doesn't count yet
    assert safe.safe_to_spend(me)["amount"] == 77000


def test_a_refund_on_its_way_isnt_safe_to_spend_yet(me):
    T.save(me, {"kind": "expense", "refund": "1", "amount": "25", "date": "2026-03-20", "account_id": me.bank})
    assert safe.safe_to_spend(me)["amount"] == 100000
    T.save(me, {"kind": "expense", "refund": "1", "amount": "25", "date": "2026-03-14", "account_id": me.bank})  # it's here
    assert safe.safe_to_spend(me)["amount"] == 102500


def test_safe_to_spend_adds_up(me):
    """Every line shown under the number adds up to it."""
    card = account(me, "card", "credit_card")
    rule(me, amount="300", day="2026-03-20")
    spend(me, "45", "2026-03-10", account=card)
    spend(me, "12", "2026-03-21")
    s = safe.safe_to_spend(me)
    assert s["amount"] == s["have"] - s["owed"] - s["due"] - s["later"] - s["goals"] == 100000 - 4500 - 30000 - 1200
    assert (s["until"], s["days"]) == (date(2026, 3, 31), 17)


def test_every_page_counts_a_month_the_same(me, fixed_rates):  # noqa: F811
    """A random history with categories, subcategories, split purchases, refunds and dollars. For each finished month,
    everything that says what was spent agrees to the cent, and every purchase's parts add up to it exactly."""
    import random

    from app import budgets as B
    from app import categories as C
    from app import reports as R
    from .test_inout import dollars
    rnd = random.Random(5)
    usd = dollars(me, "500")
    food = C.save(me, None, {"name": "food", "kind": "expense"})
    snacks = C.save(me, None, {"name": "snacks", "kind": "expense", "parent_id": food})
    fun = C.save(me, None, {"name": "fun", "kind": "expense"})
    pay = C.save(me, None, {"name": "pay", "kind": "income"})
    spending = [food, snacks, fun, None]
    for k in range(300):
        day = f"2026-0{rnd.randint(1, 3)}-{rnd.randint(1, 28):02d}"
        if day > "2026-03-15":
            continue
        acc = rnd.choice([me.bank, me.bank, usd])
        cents = rnd.randint(100, 20000)
        form = {"kind": "expense", "amount": f"{cents / 100:.2f}".replace(".", ","), "date": day, "account_id": acc, "payee": f"shop {k % 9}"}
        r = rnd.random()
        if r < .1:
            form.update(kind="income", category_id=pay)
        elif r < .25:  # split in three
            a, b = rnd.randint(1, cents - 2), None
            b = rnd.randint(1, cents - a - 1)
            form.update(split_amount=[f"{x / 100:.2f}".replace(".", ",") for x in (a, b, cents - a - b)], split_category=[str(rnd.choice(spending) or "") for _ in range(3)])
        else:
            form.update(category_id=rnd.choice(spending), refund="1" if r > .95 else "")
        T.save(me, form)
    B.save(me, None, 150000, 0, me.period("2026-01"))
    B.save(me, food, 30000, 0, me.period("2026-01"))
    for t in me.rows("SELECT t.id, t.amount, t.from_amount, (SELECT sum(amount) FROM tx_split WHERE tx_id = t.id) AS parts, "
                     "(SELECT sum(from_amount) FROM tx_split WHERE tx_id = t.id) AS own FROM tx t WHERE t.user_id = :me AND t.kind IN ('expense','income')"):
        assert t["parts"] == t["amount"] and t["own"] == t["from_amount"], dict(t)
    kinds = me.row("""SELECT count(*) AS n, sum(from_amount IS NOT NULL) AS usd, sum(amount < 0) AS refunds,
                       sum((SELECT count(*) FROM tx_split WHERE tx_id = tx.id) = 3) AS split FROM tx WHERE user_id = :me""")
    assert kinds["n"] > 150 and kinds["usd"] > 20 and kinds["refunds"] > 3 and kinds["split"] > 10, dict(kinds)  # (it isn't an empty test)
    for key in ("2026-01", "2026-02"):
        p = me.period(key)
        spent = T.month_totals(me, p)["spent"]
        by_hand = me.value("SELECT sum(amount) FROM tx WHERE user_id = :me AND deleted_at IS NULL AND kind = 'expense' AND date BETWEEN :a AND :b",
                           {"a": p.start.isoformat(), "b": p.end.isoformat()})
        rng = R.Range("1", [p], [p.shift(-1)])
        budgets = {b["category_id"]: b["spent"] for b in B.overview(me, p)}
        charts = {(x["cat"] or {}).get("id"): x["amount"] for x in R.categories(me, rng)}
        listed = T.totals(me, T.Filter.read(me, {"m": key}))
        assert spent == by_hand == R.flow(me, [p])[0]["out"] == sum(charts.values()) == budgets[None] == listed["spent"], key
        assert budgets[food] == charts[food] == T.totals(me, T.Filter.read(me, {"m": key, "category": str(food)}))["spent"], key
        assert R.over_time(me, [p], food) == [charts[food]]


def test_save_and_add_another_keeps_the_way_back(me, conn):
    """From a filtered list: after "save and add another", the next save still returns to that same filtered list."""
    from .conftest import Browser
    name = conn.execute("SELECT username FROM user WHERE id = ?", (me.uid,)).fetchone()[0]
    b = Browser(name)
    back = "/transactions?m=2026-02&q=bakery&kind=expense"
    r = b.act("/add", kind="expense", amount="3", date="2026-03-10", account_id=str(me.bank), back=back, more="1")
    from urllib.parse import parse_qs, urlparse
    assert r.status_code == 303 and parse_qs(urlparse(r.headers["location"]).query)["back"] == [back]
