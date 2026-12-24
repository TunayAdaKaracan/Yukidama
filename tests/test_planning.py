"""Repeating payments, budgets, safe to spend."""
from datetime import date

import pytest

from app import budgets as B
from app import categories as C
from app import safe
from app import schedules as S
from app import transactions as T
from app import wallets as W
from app.errors import Problem

from .conftest import account, spend


def rule(me, kind="bill", name="rent", amount="500", day="2026-03-20", **more):
    return S.create(me, {"kind": kind, "name": name, "amount": amount, "next_date": day, "unit": "month", "account_id": me.bank, **more})


def due(me, id_, status="due"):
    return [o for o in S.due_between(me, None, date(2030, 1, 1), status) if o["schedule_id"] == id_]


def test_payments_are_made_once(me):
    id_ = rule(me)
    assert [o["due_on"] for o in due(me, id_)] == ["2026-03-20", "2026-04-20"]
    S.sync(me, force=True)
    S.sync(me, force=True)
    assert len(due(me, id_)) == 2


def test_catching_up_after_the_server_was_off(me, today):
    by_hand, auto = rule(me), rule(me, name="music", amount="10", autopay="1")
    today("2026-06-21")
    S.sync(me)
    assert [o["due_on"] for o in due(me, by_hand)] == ["2026-03-20", "2026-04-20", "2026-05-20", "2026-06-20", "2026-07-20"]
    assert [o["due_on"] for o in due(me, auto, "paid")] == ["2026-03-20", "2026-04-20", "2026-05-20", "2026-06-20"]
    dates = [r["date"] for r in me.rows("SELECT date FROM tx WHERE user_id = :me ORDER BY date")]
    assert dates == ["2026-03-20", "2026-04-20", "2026-05-20", "2026-06-20"]  # on the day it left, not today
    assert len(S.month(me, me.period())["groups"]["overdue"]) == 4


def test_tick_and_undo(me):
    o = due(me, rule(me, day="2026-03-10"))[0]
    tx = S.pay(me, o["id"])
    assert T.get(me, tx)["date"] == "2026-03-10" and T.month_totals(me, me.period())["spent"] == 50000
    with pytest.raises(Problem):
        S.pay(me, o["id"])
    S.unpay(me, o["id"])
    assert S.occurrence(me, o["id"])["status"] == "due" and T.month_totals(me, me.period())["spent"] == 0
    T.trash(me, tx, False)  # taking it out of the trash ticks it again
    assert S.occurrence(me, o["id"])["status"] == "paid"


def test_paying_in_parts(me):
    o = due(me, rule(me))[0]
    S.pay(me, o["id"], 20000, part=True)
    assert (S.occurrence(me, o["id"])["status"], S.occurrence(me, o["id"])["left"]) == ("due", 30000)
    S.pay(me, o["id"], 30000, part=True)
    assert S.occurrence(me, o["id"])["status"] == "paid"
    S.unpay(me, o["id"])
    assert S.occurrence(me, o["id"])["left"] == 30000


def test_an_estimate_can_be_paid_with_less(me):
    o = due(me, rule(me, is_estimate="1"))[0]
    S.pay(me, o["id"], 42000)
    assert S.occurrence(me, o["id"])["status"] == "paid" and S.occurrence(me, o["id"])["left"] == 0


def test_price_changes_count_from_the_next_payment(me, today):
    id_ = rule(me, "subscription", "music", "10", "2026-03-10")
    S.pay(me, due(me, id_)[0]["id"])
    s = S.describe(me, me.one("schedule", id_))
    assert s["next"] == date(2026, 4, 10)
    S.update(me, id_, {**s, "amount": "12", "next_date": "2026-04-10"})
    assert [o["amount"] for o in due(me, id_)] == [1200] and due(me, id_, "paid")[0]["amount"] == 1000
    s = S.describe(me, me.one("schedule", id_))
    assert (s["amount"], s["change"], s["yearly"]) == (1200, 20, 14400)


def test_moving_the_day_leaves_no_double(me):
    id_ = rule(me)
    first = due(me, id_)[0]
    S.change(me, first["id"], 55000, date(2026, 3, 21))  # changed by hand...
    s = S.describe(me, me.one("schedule", id_))
    S.update(me, id_, {**s, "amount": "500", "next_date": "2026-03-25"})  # ...then all of them move
    assert [o["due_on"] for o in due(me, id_)] == ["2026-03-25", "2026-04-25"]


def test_editing_only_the_name_keeps_a_change_by_hand(me):
    id_ = rule(me, day="2026-01-31")
    first = due(me, id_)[0]
    assert first["due_on"] == "2026-03-31"
    S.change(me, first["id"], 55000, date(2026, 4, 1))
    s = S.describe(me, me.one("schedule", id_))
    S.update(me, id_, {**s, "name": "the rent", "amount": "500", "next_date": s["next"].isoformat()})
    assert [(o["due_on"], o["amount"]) for o in due(me, id_)] == [("2026-04-01", 55000), ("2026-04-30", 50000)]


def test_pause_cancel_delete(me, today):
    id_ = rule(me)
    S.pause(me, id_, True)
    today("2026-05-02")
    S.sync(me)
    assert not due(me, id_)
    S.pause(me, id_, False)
    assert [o["due_on"] for o in due(me, id_)] == ["2026-05-20", "2026-06-20"]
    tx = S.pay(me, due(me, id_)[0]["id"])
    S.cancel(me, id_, True)
    assert not due(me, id_)
    S.delete(me, id_)
    assert T.get(me, tx)["amount"] == 50000


def test_last_date_and_weekends(me):
    id_ = rule(me, day="2026-03-28", ends_on="2026-04-28", shift="before")
    assert [o["due_on"] for o in due(me, id_)] == ["2026-03-27", "2026-04-28"]  # 28 March 2026 is a saturday


def test_far_months_are_only_looked_at(me):
    rule(me)
    before = me.value("SELECT count(*) FROM occurrence WHERE user_id = :me")
    got = S.month(me, me.period().shift(9))
    assert [o["due_on"] for o in got["all"]] == ["2026-12-20"] and got["all"][0]["id"] is None
    assert me.value("SELECT count(*) FROM occurrence WHERE user_id = :me") == before


def test_suspected_subscriptions(me):
    for m in ("2025-12", "2026-01", "2026-02", "2026-03"):
        spend(me, "9,99", f"{m}-05", payee="Paperino+")
        spend(me, "40", f"{m}-0{m[-1]}", payee="Lidl")
    got = {x["name"]: x for x in S.suspects(me)}
    assert got["Paperino+"]["next"].isoformat() == "2026-04-05"
    rule(me, "subscription", "paperino+", "9,99")
    assert "Paperino+" not in {x["name"] for x in S.suspects(me)}


# ---------------------------------------------------------------- budgets
def cats(me, *names, parent=None):
    return [C.save(me, None, {"name": n, "kind": "expense", "parent_id": parent}) for n in names]


def one(me, cat, p=None):
    return next(b for b in B.overview(me, p or me.period()) if b["category_id"] == cat)


def test_budget_counts_subcategories_refunds_and_coming_bills(me):
    food, = cats(me, "food")
    out, = cats(me, "out", parent=str(food))
    B.save(me, food, 30000, 0, me.period())
    spend(me, "100", category=food)
    spend(me, "50", category=out)
    spend(me, "10", category=out, refund="1")
    rule(me, amount="40", name="milk", category_id=out)
    b = one(me, food)
    assert (b["spent"], b["left"], b["soon"], b["state"]) == (14000, 16000, 4000, "fine")
    assert b["per_day"] == 12000 // 17


def test_rollover(me):
    food, fun = cats(me, "food", "fun")
    jan = me.period("2026-01")
    B.save(me, food, 10000, 1, jan)
    B.save(me, fun, 10000, 2, jan)
    for c in (food, fun):
        spend(me, "60", "2026-01-10", c)    # 40 left over
        spend(me, "160", "2026-02-10", c)   # 20 too much
    assert (one(me, food)["carry"], one(me, fun)["carry"]) == (0, -2000)
    assert one(me, food, me.period("2026-02"))["carry"] == 4000


def test_changing_a_budget_leaves_the_past_alone(me):
    food, = cats(me, "food")
    B.save(me, food, 10000, 0, me.period("2026-01"))
    B.save(me, food, 20000, 0, me.period())
    assert one(me, food, me.period("2026-02"))["limit"] == 10000 and one(me, food)["limit"] == 20000
    B.save(me, food, 25000, 0, me.period(), only_this=True)
    assert one(me, food)["limit"] == 25000 and one(me, food, me.period("2026-04"))["limit"] == 20000
    B.remove(me, one(me, food)["id"], me.period("2026-04"))
    assert not B.overview(me, me.period("2026-04")) and one(me, food)["limit"] == 25000


def test_moving_between_budgets(me):
    a, b = cats(me, "a", "b")
    for c in (a, b):
        B.save(me, c, 10000, 0, me.period())
    B.move(me, one(me, a)["id"], one(me, b)["id"], 3000, me.period())
    assert (one(me, a)["limit"], one(me, b)["limit"]) == (7000, 13000)
    with pytest.raises(Problem):
        B.move(me, one(me, a)["id"], one(me, b)["id"], 9000, me.period())


def test_suggestions(me):
    food, = cats(me, "food")
    for m, n in (("2025-12", "90"), ("2026-01", "102"), ("2026-02", "300")):
        spend(me, n, f"{m}-10", food)
    assert [x["amount"] for x in B.suggestions(me, me.period())] == [10500]


# ---------------------------------------------------------------- safe to spend
def test_safe_to_spend(me):
    card = account(me, "card", "credit_card", "100")
    jar = account(me, "jar", "savings", "5000")
    rule(me, "income", "salary", "2000", "2026-03-27")
    rule(me, amount="300", day="2026-03-20")
    rule(me, amount="50", name="after payday", day="2026-03-28")
    rule(me, "transfer", "save", "80", "2026-03-25", to_account_id=jar)
    rule(me, "transfer", "card bill", "100", "2026-03-22", to_account_id=card)
    s = safe.safe_to_spend(me)
    assert (s["have"], s["owed"], s["due"], s["amount"]) == (100000, 10000, 38000, 52000)
    assert (s["until"], s["days"], s["per_day"]) == (date(2026, 3, 26), 12, 52000 // 12)
    spend(me, "20", "2026-03-24", account=card)  # written down ahead
    assert safe.safe_to_spend(me)["amount"] == 50000


def test_buying_with_the_card_lowers_it_once(me):
    card = account(me, "card", "credit_card")
    before = safe.safe_to_spend(me)["amount"]
    spend(me, "60", account=card)
    assert safe.safe_to_spend(me)["amount"] == before - 6000
    T.save(me, {"kind": "transfer", "amount": "60", "date": "2026-03-15", "account_id": me.bank, "to_account_id": card})
    assert safe.safe_to_spend(me)["amount"] == before - 6000


def test_an_account_in_use_cant_be_put_away(me):
    rule(me)
    with pytest.raises(Problem):
        W.archive(me, me.bank, True)
