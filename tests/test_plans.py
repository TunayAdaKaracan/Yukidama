"""Installments, loans, card statements, goals, charts and the forecast."""
from datetime import date

import pytest

from app import budgets as B
from app import cards, forecast, goals, insights, reports, safe
from app import categories as C
from app import installments as I
from app import schedules as S
from app import transactions as T
from app import wallets as W
from app.errors import Problem
from app.money import split_evenly
from app.periods import Period

from .conftest import account, spend
from .test_planning import due, rule


def phone(me, **more):
    return I.create(me, {"name": "phone", "mode": "total", "amount": "1000", "count": "6", "next_date": "2026-03-31", "account_id": me.bank, **more})


def worth(me):
    return W.net_worth(W.list_accounts(me), I.debt(I.list_plans(me)))


# ---------------------------------------------------------------- installments and loans
def test_shares_add_up_exactly():
    for total in (1, 99, 100000, 100001, 12345):
        for n in (2, 3, 6, 7, 12):
            got = split_evenly(total, n)
            assert sum(got) == total and len(got) == n and got == sorted(got, reverse=True) and got[0] - got[-1] <= 1


def test_an_installment_plan(me, today):
    id_ = phone(me)
    d = I.describe(me, I.one(me, id_))
    assert [x["due_on"] for x in d["payments"]] == ["2026-03-31", "2026-04-30", "2026-05-31", "2026-06-30", "2026-07-31", "2026-08-31"]
    assert sum(x["amount"] for x in d["payments"]) == 100000 == d["left"] and [x["amount"] for x in d["payments"]] == [16667] * 4 + [16666] * 2
    assert worth(me) == 0  # 1.000 in the bank, 1.000 still to pay
    o = due(me, id_)[0]
    assert o["number"] == 1
    S.pay(me, o["id"])
    d = I.describe(me, I.one(me, id_))
    assert (d["left"], d["done"], d["n_left"]) == (83333, 1, 5) and worth(me) == 0
    assert T.month_totals(me, me.period())["spent"] == 16667  # one month pays one part, not the whole phone
    today("2026-12-01")
    S.sync(me)
    assert len(due(me, id_)) == 5  # ends after six, however long the server was off
    assert S.month(me, me.period("2027-03"))["all"] == []


def test_starting_halfway(me):
    id_ = phone(me, number="4", next_date="2026-03-20")
    d = I.describe(me, I.one(me, id_))
    assert [x["n"] for x in d["payments"]] == [4, 5, 6] and d["left"] == 16667 + 2 * 16666 and d["done"] == 3
    assert T.month_totals(me, me.period())["spent"] == 0  # nothing invented for the first three
    with pytest.raises(Problem):
        phone(me, next_date="2026-01-31")


def test_leftover_cents_go_one_each_to_the_first_payments(me):
    """Like PayPal: 369,29 € in three is 123,10 + 123,10 + 123,09, so the smaller payment comes last."""
    form = {"name": "paypal", "mode": "total", "amount": "369,29", "count": "3", "number": "2", "next_date": "2026-03-31", "account_id": me.bank}
    assert [(x["n"], x["amount"]) for x in I.preview(me, form)["payments"]] == [(2, 12310), (3, 12309)]
    d = I.describe(me, I.one(me, I.create(me, form)))
    assert [(x["n"], x["amount"]) for x in d["payments"] if x["n"] >= 2] == [(2, 12310), (3, 12309)] and d["left"] == 24619
    form = {"name": "laptop", "mode": "total", "amount": "100,03", "count": "5", "next_date": "2026-03-31", "account_id": me.bank}
    d = I.describe(me, I.one(me, I.create(me, form)))
    assert [x["amount"] for x in d["payments"]] == [2001, 2001, 2001, 2000, 2000] and d["left"] == 10003
    S.pay(me, due(me, d["id"])[0]["id"])
    assert I.describe(me, I.one(me, d["id"]))["left"] == 8002


def test_the_preview_is_what_gets_saved(me):
    rule(me, amount="500", day="2026-03-20")
    form = {"name": "phone", "mode": "total", "amount": "1000", "price": "940", "count": "6", "next_date": "2026-03-31", "account_id": me.bank}
    p = I.preview(me, form)
    assert (p["extra"], p["months"][0]["before"], p["months"][0]["add"], len(p["months"]), p["more"]) == (6000, 50000, 16667, 6, 0)
    before = me.value("SELECT count(*) FROM schedule WHERE user_id = :me")
    assert before == 1
    d = I.describe(me, I.one(me, I.create(me, form)))
    assert [(x["n"], x["amount"]) for x in d["payments"]] == [(x["n"], x["amount"]) for x in p["payments"]] and d["extra"] == 6000


@pytest.mark.parametrize("bad", [{"count": "1"}, {"count": "x"}, {"amount": "0"}, {"amount": "0,02"}, {"number": "7"}, {"name": ""}, {"next_date": "nope"}, {"count": "99999"}])
def test_odd_plans_are_refused(me, bad):
    with pytest.raises(Problem):
        phone(me, **bad)


def test_paying_off_early_and_giving_back(me):
    a, b = phone(me), phone(me)
    tx = I.close(me, a, 98000)
    assert T.get(me, tx)["amount"] == 98000 and not due(me, a) and I.describe(me, I.one(me, a))["left"] == 0
    S.pay(me, due(me, b)[0]["id"])
    I.close(me, b, 16667, refund=True)
    assert I.debt(I.list_plans(me)) == 0 and T.month_totals(me, me.period())["spent"] == 98000
    with pytest.raises(Problem):
        I.close(me, a, 100)


def test_a_loan_owes_less_than_its_payments(me):
    id_ = I.create(me, {"kind": "loan", "mode": "each", "name": "car", "amount": "100", "count": "24", "rate": "6", "next_date": "2026-04-01", "account_id": me.bank})
    d = I.describe(me, I.one(me, id_))
    assert d["left"] == 240000 and 225000 < d["owed"] < 226000  # 100 × (1 − 1.005^−24) / 0.005 = 2.256,29
    assert forecast.pay_off([{"name": "car", "owed": d["owed"], "bp": 600, "minimum": 10000}], 0, "snowball")["months"] == 24


def test_installments_on_a_card(me):
    card = account(me, "card", "credit_card")
    me.update("account", card, credit_limit=200000)
    id_ = phone(me, account_id=card, next_date="2026-03-10", autopay="1")
    plans, a = I.list_plans(me), next(a for a in W.list_accounts(me) if a["id"] == card)
    v = cards.view(me, a, plans)
    assert (v["owed"], v["coming"], v["free"]) == (16667, 83333, 100000)  # the whole phone takes room from day one
    assert worth(me) == 0
    B.save(me, None, 50000, 0, me.period())
    assert B.overview(me, me.period())[0]["spent"] == 16667
    assert safe.safe_to_spend(me)["owed"] == 16667
    assert I.describe(me, I.one(me, id_))["done"] == 1


def test_already_spoken_for(me):
    phone(me)
    rule(me, amount="500")
    got = I.spoken_for(me, I.list_plans(me), 8)
    assert [x["plans"] for x in got][:2] == [16667, 16667] and got[6]["plans"] == 0 and {x["other"] for x in got} == {50000}
    assert got[5]["ends"] == ["phone"]


# ---------------------------------------------------------------- card statements
@pytest.fixture
def card(me):
    id_ = account(me, "blue", "credit_card")
    spend(me, "100", "2026-03-01", account=id_)
    spend(me, "30", "2026-03-12", account=id_)
    cards.configure(me, id_, {"statement_day": "10", "due_day": "5", "pay_from": str(me.bank)})
    return id_


def bill(me, status="due"):
    return [o for o in S.due_between(me, None, date(2030, 1, 1), status) if o["kind"] == "card"]


def test_days_of_a_statement():
    assert cards.last_close(10, date(2026, 3, 10)) == date(2026, 2, 10) and cards.last_close(10, date(2026, 3, 11)) == date(2026, 3, 10)
    assert cards.last_close(31, date(2026, 3, 1)) == date(2026, 2, 28)
    assert cards.due_after(date(2026, 3, 10), 5) == date(2026, 4, 5) and cards.due_after(date(2026, 3, 1), 20) == date(2026, 3, 20)
    assert cards.next_close(10, date(2026, 3, 10)) == date(2026, 3, 10) and cards.next_close(10, date(2026, 12, 11)) == date(2027, 1, 10)


def test_a_statement_is_paid_with_a_transfer(me, card):
    o, = bill(me)
    assert (o["amount"], o["due_on"], o["original_due"]) == (10000, "2026-04-05", "2026-03-10")
    spent = T.month_totals(me, me.period())["spent"]
    before = safe.safe_to_spend(me)["amount"]
    S.pay(me, o["id"])
    assert W.balance(me, card) == -3000 and W.balance(me, me.bank) == 90000
    assert T.month_totals(me, me.period())["spent"] == spent and safe.safe_to_spend(me)["amount"] == before
    S.unpay(me, o["id"])
    assert len(bill(me)) == 1 and W.balance(me, card) == -13000


def test_a_part_carries_over(me, card, today):
    S.pay(me, bill(me)[0]["id"], 4000, part=True)
    assert bill(me)[0]["left"] == 6000
    today("2026-04-11")
    S.sync(me)
    o, = bill(me)
    assert (o["original_due"], o["amount"]) == ("2026-04-10", 9000)  # 60 left over and the 30 from after the first one closed
    assert len(bill(me, "paid")) == 1


def test_late_entries_and_payments_by_hand(me, card):
    spend(me, "5", "2026-03-09", account=card)
    S.sync(me)
    assert bill(me)[0]["amount"] == 10500
    tx = T.save(me, {"kind": "transfer", "amount": "105", "date": "2026-03-14", "account_id": me.bank, "to_account_id": card})
    S.sync(me)
    assert not bill(me)
    T.trash(me, tx)
    S.sync(me)
    assert bill(me)[0]["left"] == 10500


def test_after_weeks_offline_there_is_one_bill(me, card, today):
    today("2026-07-01")
    S.sync(me)
    assert [(o["original_due"], o["amount"]) for o in bill(me)] == [("2026-06-10", 13000)]


def test_switching_statements_off_and_on(me, card):
    cards.configure(me, card, {"statement_day": "", "due_day": ""})
    assert not bill(me)
    for bad in ({"statement_day": "10"}, {"statement_day": "40", "due_day": "5"}, {"statement_day": "10", "due_day": "5", "pay_from": str(card)}, {"statement_day": "5", "due_day": "5", "pay_from": str(me.bank)}):
        with pytest.raises(Problem):
            cards.configure(me, card, bad)
    cards.configure(me, card, {"statement_day": "12", "due_day": "20", "pay_from": str(me.bank)})
    assert [(o["original_due"], o["due_on"], o["amount"]) for o in bill(me)] == [("2026-03-12", "2026-03-20", 13000)]
    T.save(me, {"kind": "transfer", "amount": "130", "date": "2026-03-15", "account_id": me.bank, "to_account_id": card})  # paid off: only an empty card can be put away
    W.archive(me, card, True)
    assert not bill(me)


# ---------------------------------------------------------------- goals
def goal(me, **more):
    return goals.save(me, {"name": "trip", "target": "600", "account_id": me.bank, **more})


def test_setting_aside_isnt_spending(me):
    before = safe.safe_to_spend(me)["amount"]
    id_ = goal(me, target_date="2026-08-20")
    assert goals.put(me, id_, 10000) is False
    g = goals.one(me, id_)
    assert (g["saved"], g["left"], g["months_left"], g["needed"]) == (10000, 50000, 6, 8334)
    assert T.month_totals(me, me.period())["spent"] == 0 and W.balance(me, me.bank) == 100000 and safe.safe_to_spend(me)["amount"] == before - 10000
    assert goals.put(me, id_, 50000) is True and goals.one(me, id_)["done"]
    with pytest.raises(Problem):
        goals.put(me, id_, -70000)
    assert not goals.overdrawn(me, W.list_accounts(me))
    spend(me, "500")
    assert goals.overdrawn(me, W.list_accounts(me))[0]["short"] == 10000


def test_buying_it_and_changing_your_mind(me):
    id_ = goal(me)
    goals.put(me, id_, 60000)
    tx = goals.use(me, id_, 58000)
    assert goals.one(me, id_)["status"] == "used" and goals.set_aside(me) == {} and W.balance(me, me.bank) == 42000
    T.trash(me, tx)
    assert goals.one(me, id_)["status"] == "active" and goals.set_aside(me) == {me.bank: 60000}


def test_money_that_moves_along(me):
    jar = account(me, "jar", "savings")
    id_ = goal(me, account_id=jar)
    goals.put(me, id_, 20000, me.bank)
    assert W.balance(me, jar) == 20000 and W.balance(me, me.bank) == 80000
    T.trash(me, me.value("SELECT max(id) FROM tx WHERE user_id = :me"))
    assert goals.one(me, id_)["saved"] == 0


def test_a_share_of_every_payday(me):
    pay = rule(me, "income", "salary", "2000", "2026-03-20")
    id_ = goal(me, auto_amount="50", auto_schedule_id=str(pay))
    o = due(me, pay)[0]
    S.pay(me, o["id"])
    S.sync(me, force=True)
    assert goals.one(me, id_)["saved"] == 5000 and goals.one(me, id_)["arrives"] == date(2027, 2, 15)
    S.unpay(me, o["id"])
    assert goals.one(me, id_)["saved"] == 0


def test_monthly_amounts_catch_up_once(me, today):
    id_ = goal(me, auto_amount="50")
    today("2026-06-02")
    S.sync(me)
    S.sync(me, force=True)
    assert [e["date"] for e in goals.one(me, id_)["entries"]] == ["2026-06-01", "2026-05-01", "2026-04-01"]


def test_round_ups(me, today):
    id_ = goal(me, round_to="1000")
    today("2026-03-16")
    spend(me, "3,50", "2026-03-15")
    spend(me, "20", "2026-03-15")
    spend(me, "9,99", "2026-03-14")  # from before it was switched on
    S.sync(me, force=True)
    S.sync(me, force=True)
    assert goals.one(me, id_)["saved"] == 650
    other = goal(me, round_to="100")
    assert goals.one(me, id_)["round_to"] is None and goals.one(me, other)["round_to"] == 100


def test_emergency_fund_and_yearly_costs(me):
    food = C.save(me, None, {"name": "food", "kind": "expense", "type": "need"})
    with pytest.raises(Problem):
        goal(me, kind="emergency", months="3", target="")
    for m, n in (("2025-12", "300"), ("2026-01", "400"), ("2026-02", "500")):
        spend(me, n, f"{m}-10", food)
    fund = goal(me, kind="emergency", months="3", target="")
    assert goals.one(me, fund)["target"] == 120000
    ins = goal(me, kind="yearly", name="insurance", target="240", target_date="2026-06-20")
    goals.put(me, ins, 24000)
    goals.use(me, ins, 24000)
    g = goals.one(me, ins)
    assert (g["status"], g["saved"], g["target_date"]) == ("active", 0, "2027-06-20")


# ---------------------------------------------------------------- charts
def test_reports_agree_with_the_months(me):
    food, fun = (C.save(me, None, {"name": n, "kind": "expense"}) for n in ("food", "fun"))
    out = C.save(me, None, {"name": "out", "kind": "expense", "parent_id": str(food)})
    for m, n in (("2026-01", "100"), ("2026-02", "150"), ("2026-03", "80")):
        T.save(me, {"kind": "income", "amount": "1000", "date": f"{m}-02", "account_id": me.bank, "payee": "job"})
        spend(me, n, f"{m}-10", food)
        spend(me, "20", f"{m}-11", out)
    spend(me, "10", "2026-03-12", fun, refund="1")
    spend(me, "999", "2026-03-25", fun)  # not yet
    r = reports.pick_range(me, {"range": "3"})
    f = reports.flow(me, r.periods)
    assert [(x["in"], x["out"]) for x in f] == [(100000, 12000), (100000, 17000), (100000, 9000)] and f[0]["rate"] == 88
    cats = {(c["cat"] or {}).get("name"): c for c in reports.categories(me, r)}
    assert cats["food"]["amount"] == 39000 and [p["amount"] for p in cats["food"]["parts"]] == [33000, 6000]
    assert sum(c["amount"] for c in cats.values()) == sum(x["out"] for x in f)
    run = reports.running(me, me.period())
    assert run["this"][-1] == 9000 and len(run["this"]) == 15 and run["last"][-1] == 17000 and len(run["last"]) == 31
    assert reports.over_time(me, r.periods, food) == [12000, 17000, 10000]
    flow = reports.rivers(reports.sources(me, r), reports.categories(me, r))
    assert sum(x["amount"] for x in flow["left"]) == sum(x["amount"] for x in flow["right"])
    assert reports.worth(me, r.periods)[-1]["net"] == worth(me)
    assert reports.top(me, r, "payee") == []


def test_months_that_start_on_payday_in_reports(conn, today):
    from .conftest import new_user, with_bank
    today("2026-03-20")
    m = with_bank(conn, new_user(conn, month_start_day=15)[0])
    spend(m, "10", "2026-03-14")
    spend(m, "20", "2026-03-15")
    assert [x["out"] for x in reports.flow(m, reports.pick_range(m, {"range": "3"}).periods)] == [0, 1000, 2000]


def test_insights_can_be_dismissed(me):
    food = C.save(me, None, {"name": "food", "kind": "expense"})
    for m in ("2025-12", "2026-01", "2026-02"):
        spend(me, "100", f"{m}-10", food)
    spend(me, "150", "2026-03-10", food)
    got = insights.list_insights(me)
    assert "50% above" in got[0]["text"]
    insights.dismiss(me, got[0]["key"])
    assert not insights.list_insights(me)


def test_reviews(me):
    spend(me, "50", "2026-02-10", payee="shop")
    r = reports.review(me, me.period("2026-02"))
    assert r["month"]["out"] == 5000 and r["quiet"] == 27 and r["biggest"]["amount"] == 5000 and r["tip"]
    assert reports.year(me, 2026)["out"] == 5000
    with pytest.raises(Problem):
        reports.year(me, 2027)


# ---------------------------------------------------------------- look ahead
def at(f, day):
    return next(x for x in f["days"] if x["date"].isoformat() == day)


def test_the_line_ahead(me):
    rule(me, "income", "salary", "2000", "2026-03-27")
    rule(me, amount="300", day="2026-03-20")
    f = forecast.look(me, 3)
    assert f["learning"] and [at(f, d)["known"] for d in ("2026-03-19", "2026-03-20", "2026-03-27", "2026-04-20", "2026-05-27")] == [100000, 70000, 270000, 240000, 610000]
    assert not f["warnings"]
    before = me.value("SELECT count(*) FROM occurrence WHERE user_id = :me")
    forecast.look(me, 12)
    assert me.value("SELECT count(*) FROM occurrence WHERE user_id = :me") == before


def test_everyday_spending_is_an_estimate(me):
    for m, n in (("2025-12", "200"), ("2026-01", "300"), ("2026-02", "600")):
        spend(me, n, f"{m}-01")
    f = forecast.look(me, 1)
    last = f["days"][-1]
    assert f["flex"] == {"months": 3, "typical": 30000, "low": 20000, "high": 60000}
    assert last["known"] > last["high"] > last["mid"] > last["low"]


def test_card_purchases_leave_with_the_bill(me, card):
    rule(me, "subscription", "music", "10", "2026-03-20", account_id=card)
    f = forecast.look(me, 3)
    # the closed bill on 5 April; what came after it, and the music, on 5 May
    assert [at(f, d)["known"] for d in ("2026-04-04", "2026-04-05", "2026-05-04", "2026-05-05")] == [100000, 90000, 90000, 86000]


def test_warnings_name_the_reason(me):
    rule(me, amount="900", name="rent", day="2026-03-20")
    rule(me, amount="50", name="phone", day="2026-03-19")
    f = forecast.look(me, 3)
    w = f["warnings"][0]
    assert w["from"] == date(2026, 4, 19) or w["from"] == date(2026, 4, 20)
    assert w["because"][0]["name"] in ("rent", "phone") and w["sure"] and f["lowest"]["mid"] < 0


def test_can_i_afford_it(me):
    rule(me, "income", "salary", "500", "2026-03-27")
    rule(me, amount="450", day="2026-03-28")
    n = me.value("SELECT count(*) FROM tx WHERE user_id = :me")
    assert forecast.afford(me, {"price": "50"})["verdict"] == "yes"
    assert forecast.afford(me, {"price": "2000"})["verdict"] == "no"
    parts = forecast.afford(me, {"price": "2000", "count": "10"})
    assert sum(p[1] for p in parts["payments"]) == 200000 and parts["safe_after"] == parts["safe"] - 20000
    assert me.value("SELECT count(*) FROM tx WHERE user_id = :me") == n


def test_paying_off_several_debts():
    debts = [{"name": "big", "owed": 300000, "bp": 2000, "minimum": 10000}, {"name": "small", "owed": 50000, "bp": 0, "minimum": 5000}]
    ball, dear = forecast.pay_off(debts, 10000, "snowball"), forecast.pay_off(debts, 10000, "avalanche")
    assert ball["order"][0]["name"] == "small" and dear["interest"] <= ball["interest"] and dear["months"] <= ball["months"]
    assert forecast.pay_off([{"name": "x", "owed": 100000, "bp": 5000, "minimum": 100}], 0, "snowball")["months"] is None


def test_a_golden_month(me):
    """One month with everything in it, checked by hand, on every number that shows it."""
    food = C.save(me, None, {"name": "food", "kind": "expense", "type": "need"})
    card = account(me, "card", "credit_card")
    jar = account(me, "jar", "savings", "500")
    cards.configure(me, card, {"statement_day": "28", "due_day": "10", "pay_from": str(me.bank)})
    pay, rent = rule(me, "income", "salary", "2000", "2026-03-02"), rule(me, amount="700", day="2026-03-05")
    S.pay(me, due(me, pay)[0]["id"])                                  # +2000 bank
    S.pay(me, due(me, rent)[0]["id"])                                 # −700 bank
    tv = phone(me, account_id=card, amount="600", next_date="2026-03-08")
    S.pay(me, due(me, tv)[0]["id"])                                   # −100 card
    spend(me, "60", "2026-03-09", food)                               # −60 bank
    spend(me, "40", "2026-03-10", food, account=card)                 # −40 card
    spend(me, "10", "2026-03-11", food, account=card, refund="1")     # +10 card
    trip = goal(me)
    goals.put(me, trip, 10000, None)                                  # marked, still in the bank
    T.save(me, {"kind": "transfer", "amount": "200", "date": "2026-03-12", "account_id": me.bank, "to_account_id": jar})
    B.save(me, food, 20000, 0, me.period())
    assert T.month_totals(me, me.period()) == {"spent": 89000, "received": 200000, "saved": 111000}
    assert (W.balance(me, me.bank), W.balance(me, card), W.balance(me, jar)) == (204000, -13000, 70000)
    assert worth(me) == 204000 - 13000 + 70000 - 50000
    assert B.overview(me, me.period())[0]["spent"] == 9000
    s = safe.safe_to_spend(me)
    assert (s["have"], s["owed"], s["goals"], s["until"]) == (204000, 13000, 10000, date(2026, 4, 1)) and s["amount"] == 181000 and s["due"] == 0
    f = reports.flow(me, [me.period()])[0]
    assert (f["in"], f["out"], f["fixed"], f["free"]) == (200000, 89000, 80000, 9000)
    assert reports.worth(me, [me.period()])[0]["net"] == worth(me)
    line = forecast.look(me, 2)
    # on 10 April the card's bill (130) leaves; the April part of the tv is on the bill after that
    assert at(line, "2026-04-02")["known"] == 404000 and at(line, "2026-04-05")["known"] == 334000 and at(line, "2026-04-10")["known"] == 321000


def test_the_new_tables_on_an_old_database(tmp_path):
    """A database from milestone 4, with data in it, gets the new columns without losing anything."""
    import shutil

    from app import db
    old = tmp_path / "old"
    old.mkdir()
    shutil.copy(db.MIGRATIONS_DIR / "001_init.sql", old)
    conn = db.connect(tmp_path / "x.db")
    real = db.MIGRATIONS_DIR
    try:
        db.MIGRATIONS_DIR = old
        db.migrate(conn)
        conn.executescript("""INSERT INTO user(id, username, password_hash) VALUES (1, 'a', 'x');
          INSERT INTO account(id, user_id, name, kind, currency, opening_date) VALUES (1, 1, 'b', 'bank', 'EUR', '2026-01-01');
          INSERT INTO schedule(id, user_id, kind, name, account_id, unit, anchor_date, from_date) VALUES (7, 1, 'bill', 'rent', 1, 'month', '2026-01-01', '2026-01-01');
          INSERT INTO schedule_price VALUES (7, '2026-01-01', 500);
          INSERT INTO occurrence(id, user_id, schedule_id, original_due, due_on, amount) VALUES (9, 1, 7, '2026-01-01', '2026-01-01', 500);""")
        db.MIGRATIONS_DIR = real
        db.migrate(conn)
        assert conn.execute("SELECT name FROM schedule WHERE id = 7").fetchone()[0] == "rent"
        assert conn.execute("SELECT count(*) FROM occurrence").fetchone()[0] == conn.execute("SELECT count(*) FROM schedule_price").fetchone()[0] == 1
        conn.execute("DELETE FROM schedule WHERE id = 7")
        assert conn.execute("SELECT count(*) FROM occurrence").fetchone()[0] == 0  # the link still works
    finally:
        db.MIGRATIONS_DIR = real
        conn.close()


def test_period_names():
    assert Period("2026-03").name == "March 2026"


def test_a_loan_added_halfway_was_owed_before_too(me):
    """Net worth doesn't fall off a cliff on the day an old loan is written down."""
    I.create(me, {"kind": "loan", "mode": "each", "name": "car", "amount": "100", "count": "10", "number": "4", "next_date": "2026-03-20", "account_id": me.bank})
    got = reports.worth(me, [me.period().shift(-k) for k in (2, 1, 0)])
    assert [w["owe"] for w in got] == [80000, 70000, 70000]


def test_the_what_if_slider_reaches_everything_thats_missing():
    from app.goals import slider
    assert slider(35000, 100) == (35000, 200) and slider(12345, 100) == (12400, 100) and slider(1, 100) == (100, 100)
    for left in (0, 99, 23456, 150000, 1234567, 90000000):
        for unit in (1, 100):
            end, step = slider(left, unit)
            assert end % step == 0 and end >= left and end - left <= max(step, unit)


def test_payments_from_before_the_planned_mark_get_it(tmp_path):
    """An installment paid off early (and a ticked bill) in an older database are planned payments after the update;
    a purchase that happens to have the same note isn't."""
    import shutil

    from app import db
    old = tmp_path / "old"
    old.mkdir()
    for f in sorted(db.MIGRATIONS_DIR.glob("*.sql")):
        if f.stem < "010":
            shutil.copy(f, old)
    conn = db.connect(tmp_path / "x.db")
    real = db.MIGRATIONS_DIR
    try:
        db.MIGRATIONS_DIR = old
        db.migrate(conn)
        conn.executescript("""INSERT INTO user(id, username, password_hash) VALUES (1, 'a', 'x');
          INSERT INTO account(id, user_id, name, kind, currency, opening_date) VALUES (1, 1, 'b', 'bank', 'EUR', '2026-01-01');
          INSERT INTO schedule(id, user_id, kind, name, account_id, unit, anchor_date, from_date, cancelled_at) VALUES (7, 1, 'installment', 'Keyboard', 1, 'month', '2026-01-01', '2026-01-01', '2026-12-23');
          INSERT INTO schedule(id, user_id, kind, name, account_id, unit, anchor_date, from_date) VALUES (8, 1, 'bill', 'rent', 1, 'month', '2026-01-01', '2026-01-01');
          INSERT INTO occurrence(id, user_id, schedule_id, original_due, due_on, amount, status) VALUES (9, 1, 8, '2026-12-01', '2026-12-01', 500, 'paid');
          INSERT INTO payee(id, user_id, name, key) VALUES (1, 1, 'Keyboard', 'keyboard'), (2, 1, 'shop', 'shop');
          INSERT INTO tx(id, user_id, kind, date, account_id, amount, payee_id, note) VALUES (1, 1, 'expense', '2026-12-23', 1, 6163, 1, 'paid off early');
          INSERT INTO tx(id, user_id, kind, date, account_id, amount, payee_id, note) VALUES (2, 1, 'expense', '2026-12-23', 1, 900, 2, 'paid off early');
          INSERT INTO tx(id, user_id, kind, date, account_id, amount, occurrence_id) VALUES (3, 1, 'expense', '2026-12-01', 1, 500, 9);""")
        db.MIGRATIONS_DIR = real
        db.migrate(conn)
        assert [r[0] for r in conn.execute("SELECT planned FROM tx ORDER BY id")] == [1, 0, 1]
    finally:
        db.MIGRATIONS_DIR = real
        conn.close()


def test_goal_purchases_from_before_get_the_planned_mark(tmp_path):
    """Things bought with a goal's money in an older database stop counting as that day's everyday spending."""
    import shutil

    from app import db
    old = tmp_path / "old"
    old.mkdir()
    for f in sorted(db.MIGRATIONS_DIR.glob("*.sql")):
        if f.stem < "011":
            shutil.copy(f, old)
    conn = db.connect(tmp_path / "x.db")
    real = db.MIGRATIONS_DIR
    try:
        db.MIGRATIONS_DIR = old
        db.migrate(conn)
        conn.executescript("""INSERT INTO user(id, username, password_hash) VALUES (1, 'a', 'x');
          INSERT INTO account(id, user_id, name, kind, currency, opening_date) VALUES (1, 1, 'b', 'bank', 'EUR', '2026-01-01'), (2, 1, 's', 'savings', 'EUR', '2026-01-01');
          INSERT INTO tx(id, user_id, kind, date, account_id, amount) VALUES (1, 1, 'expense', '2026-12-20', 1, 50000);
          INSERT INTO tx(id, user_id, kind, date, account_id, amount) VALUES (2, 1, 'expense', '2026-12-21', 1, 30000);
          INSERT INTO tx(id, user_id, kind, date, account_id, amount) VALUES (3, 1, 'expense', '2026-12-22', 1, 900);
          INSERT INTO tx(id, user_id, kind, date, account_id, to_account_id, amount) VALUES (4, 1, 'transfer', '2026-12-01', 1, 2, 10000);
          INSERT INTO goal(id, user_id, name, account_id, target_amount, status, used_tx_id) VALUES (1, 1, 'bike', 1, 50000, 'used', 1);
          INSERT INTO goal(id, user_id, name, kind, account_id, target_amount, target_date) VALUES (2, 1, 'insurance', 'yearly', 2, 30000, '2027-12-21');
          INSERT INTO goal_entry(goal_id, date, amount, tx_id) VALUES (2, '2026-12-01', 10000, 4), (2, '2026-12-21', -30000, 2);""")
        db.MIGRATIONS_DIR = real
        db.migrate(conn)
        assert [r[0] for r in conn.execute("SELECT planned FROM tx ORDER BY id")] == [1, 1, 0, 0]
    finally:
        db.MIGRATIONS_DIR = real
        conn.close()
