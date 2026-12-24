"""Faster ways of counting must count exactly the same: every quick path here is checked against the slow, plain one,
on a random but realistic history (currencies, transfers, refunds, deleted rows, rows before an account's first day)."""
import random
from datetime import date, timedelta

import pytest

from app import transactions as T
from app import wallets as W

from .conftest import account
from .test_inout import dollars, fixed_rates  # noqa: F401  (a fixture)


def plain_balance(me, account_id, day):
    """The original definition, through the `movement` view: the opening balance, if it's started, plus every move since."""
    return me.value("""SELECT a.opening_balance * (a.opening_date <= :day) + coalesce((SELECT sum(m.delta) FROM movement m
                         WHERE m.account_id = a.id AND m.date >= a.opening_date AND m.date <= :day), 0)
                       FROM account a WHERE a.user_id = :me AND a.id = :id""", {"id": account_id, "day": day.isoformat()})


@pytest.fixture
def history(me, fixed_rates):  # noqa: F811
    rnd = random.Random(11)
    usd = dollars(me, "300")
    cash = account(me, "cash", "cash", "50")
    card = account(me, "card", "credit_card")
    late = W.create(me, {"name": "late", "kind": "savings", "opening_balance": "500", "opening_date": "2026-02-10", "in_net_worth": "1"})
    every = [me.bank, usd, cash, card, late]
    ids = []
    for k in range(400):
        day = (date(2025, 12, 20) + timedelta(days=rnd.randint(0, 110))).isoformat()  # some before the accounts start
        a = rnd.choice(every)
        kind = rnd.choice(["expense"] * 5 + ["income", "transfer"])
        form = {"kind": kind, "amount": f"{rnd.randint(1, 30000) / 100:.2f}".replace(".", ","), "date": day, "account_id": a}
        if kind == "transfer":
            form["to_account_id"] = rnd.choice([x for x in every if x != a])
            if form["to_account_id"] == usd or a == usd:
                form["to_amount"] = f"{rnd.randint(1, 30000) / 100:.2f}".replace(".", ",")
        if kind == "expense" and rnd.random() < .1:
            form["refund"] = "1"
        ids.append(T.save(me, form))
    for i in rnd.sample(ids, 40):
        T.trash(me, i)
    W.check_balance(me, cash, "123,45")  # an adjustment
    W.check_balance(me, usd, "77")
    me.accounts = every
    return me


def test_balances_count_like_the_plain_definition(history):
    me = history
    days = [date(2025, 12, 1), date(2026, 1, 1), date(2026, 2, 9), date(2026, 2, 10), date(2026, 3, 1), date(2026, 3, 15), date(2026, 4, 30)]
    for day in days:
        shown = {a["id"]: a for a in W.list_accounts(me, archived=True, day=day)}
        for i in me.accounts:
            assert W.own_balance(me, i, day) == plain_balance(me, i, day), (i, day)
            assert shown[i]["own"] == plain_balance(me, i, day), (i, day)
    assert {a["id"]: a["balance"] for a in W.list_accounts(me)} == {a["id"]: a["balance"] for a in W.list_accounts(me, day=me.today)}


def test_many_days_at_once_match_one_day_at_a_time(history):
    me = history
    days = [date(2025, 11, 30)] + [date(2026, m, 1) - timedelta(days=1) for m in range(1, 5)] + [me.today, date(2026, 2, 10)]
    together = W.on_days(me, days)
    for day in days:
        assert together[day] == W.list_accounts(me, archived=True, day=day), day


def test_remembered_balances_notice_every_change(history):
    me = history
    before = W.list_accounts(me)
    before[0]["balance"] = 1  # changing what was handed out changes nothing for the next one
    assert W.list_accounts(me)[0]["balance"] != 1
    bank = lambda: next(a for a in W.list_accounts(me) if a["id"] == me.bank)["balance"]  # noqa: E731
    was = bank()
    t = T.save(me, {"kind": "expense", "amount": "12,34", "date": "2026-03-14", "account_id": me.bank})
    assert bank() == was - 1234
    T.trash(me, t)
    assert bank() == was
    me.conn.execute("UPDATE account SET opening_balance = opening_balance + 100 WHERE id = ?", (me.bank,))
    assert bank() == was + 100


def test_a_name_from_long_ago_still_guesses_its_category(me):
    """The guess used to look only at the 400 most recently used names."""
    from app import categories as C
    from app import quickadd
    from .conftest import spend
    food = C.save(me, None, {"name": "food", "kind": "expense"})
    rent = C.save(me, None, {"name": "home", "kind": "expense"})
    spend(me, "10", day="2026-01-02", category=food, payee="Old Bakery")
    for i in range(420):
        spend(me, "1", day="2026-02-01", category=rent, payee=f"shop {i}")
    assert quickadd.guess_category(me, "old bakery", "expense") == food
    assert quickadd.guess_category(me, "OLD BAKERY", "income") is None  # it was spending
    assert quickadd.guess_category(me, "shop 7", "expense") == rent
    spend(me, "3", day="2026-03-01", payee="Old Bakery")  # the last time, with no category: no guess
    assert quickadd.guess_category(me, "old bakery", "expense") is None
