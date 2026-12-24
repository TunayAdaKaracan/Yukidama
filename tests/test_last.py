"""Money that has to last until a date: the sums, the pocket inside a bank account, and the pages."""
import io
from datetime import date

import pytest

from app import exporter, forecast, importer, safe, schedules, stretch, transactions, wallets
from app.errors import Problem

from .conftest import Browser, new_user


def scope(conn, uid):
    from app.people import get_user
    from app.scope import Scope
    import json
    from types import SimpleNamespace
    return Scope(conn, SimpleNamespace(id=uid, prefs=json.loads(get_user(conn, uid)["prefs_json"] or "{}")))


def setup(conn, today, day="2027-01-01", money="3000"):
    today(day)
    uid, name = new_user(conn)
    me = scope(conn, uid)
    bank = wallets.create(me, {"name": "Revolut", "kind": "bank", "opening_balance": money, "opening_date": day, "is_everyday": "1", "in_net_worth": "1"})
    return me, name, bank


def every_month(me, kind, name, amount, first, account, **more):
    return schedules.create(me, {"kind": kind, "name": name, "amount": amount, "account_id": account, "every_n": "1", "unit": "month", "next_date": first, "shift": "none", **more})


def plan(me, until, monthly="365", **more):
    stretch.save(me, {"until_on": until, "monthly": monthly, "pace": "amount", "late_weeks": "0", "name": "scholarship", **more})
    return stretch.view(me)


def test_whats_left_over_is_free(conn, today):
    me, _, bank = setup(conn, today)
    v = plan(me, "2027-04-11")  # 1 January to 10 April: 100 days at 365 * 12 / 365 = 12 a day
    assert v["n_days"] == 100 and v["daily"] == 1200 and v["everyday"] == 120000
    assert v["free"] == v["extra"] == 300000 - 120000 and v["short"] == 0
    assert v["lasts"] == date(2027, 1, 1) + (date(2027, 9, 7) - date(2027, 1, 1))  # 3000 / 12 = 250 days, the last one 7 September
    every_month(me, "bill", "rent", "300", "2027-01-18", bank)  # 18 January, February, March
    v = stretch.view(me)
    assert v["bills"] == 90000 and v["free"] == 90000
    s = safe.safe_to_spend(me)
    assert s["amount"] == 90000 and s["per_day"] == 1200 and s["until"] == date(2027, 4, 10)


def test_when_it_doesnt_reach(conn, today):
    me, _, bank = setup(conn, today, money="600")
    v = plan(me, "2027-04-11")
    assert v["short"] == 60000 and v["extra"] == 0 and v["most"] == 600 and v["lasts"] == date(2027, 2, 19)  # 50 days
    assert safe.safe_to_spend(me)["amount"] == 0
    assert plan(me, "2027-04-11", late_weeks="2")["n_days"] == 114


def test_money_that_comes_later_cant_be_spent_before(conn, today):
    me, _, bank = setup(conn, today, money="500")
    every_month(me, "income", "dad", "1000", "2027-02-10", bank, ends_on="2027-02-20")
    v = plan(me, "2027-04-11")
    # at the end 500 + 1000 - 1200 = 300 is left, but on 9 February (day 40) there's only 500 - 480 = 20
    assert v["final"] == 30000 and v["free"] == 2000 and v["held"] == 28000 and v["lowest"]["date"] == date(2027, 2, 9)
    assert v["alone"] == date(2027, 2, 10) and v["lasts"] > date(2027, 4, 10)  # 500 / 12 = 41 days


def test_dad_for_living_and_brother_for_me(conn, today):
    me, name, bank = setup(conn, today)
    dad, brother = every_month(me, "income", "dad", "200", "2027-01-10", bank), every_month(me, "income", "brother", "150", "2027-01-10", bank)
    before = plan(me, "2027-04-11")
    assert before["coming"] == 4 * 35000
    pocket = stretch.pocket(me, {"name": "fun", "amount": "100"})
    assert wallets.balance(me, pocket) == 10000 and wallets.balance(me, bank) == 290000
    _, to = stretch.switch(me, brother)
    v, s = stretch.view(me), safe.safe_to_spend(me)
    assert to["id"] == pocket and v["coming"] == 4 * 20000 and v["free"] == before["free"] - 10000 - 45000  # the tightest day is 9 April, after three of the four
    assert s["own"]["amount"] == 10000 and s["amount"] == v["extra"] + 10000
    schedules.pay(me, schedules.next_due(me, brother)["id"])
    assert wallets.balance(me, pocket) == 25000
    # treats out of the pocket don't touch the living money
    transactions.save(me, {"kind": "expense", "amount": "90", "account_id": pocket, "payee": "games"})
    assert stretch.view(me)["free"] == v["free"] and stretch.view(me)["today_left"] == 1200
    stretch.switch(me, brother)
    assert me.one("schedule", brother)["account_id"] == bank and dad


def test_todays_share_isnt_counted_twice(conn, today):
    me, _, bank = setup(conn, today)
    free = plan(me, "2027-04-11")["free"]
    transactions.save(me, {"kind": "expense", "amount": "10", "account_id": bank})
    v = stretch.view(me)
    assert v["free"] == free and v["today_left"] == 200
    transactions.save(me, {"kind": "expense", "amount": "10", "account_id": bank})
    assert stretch.view(me)["free"] == free - 800 and stretch.view(me)["today_left"] == -800


def test_taking_the_extra(conn, today):
    me, _, _ = setup(conn, today)
    v = plan(me, "2027-04-11")
    with pytest.raises(Problem):
        stretch.take(me, {"amount": "10"})  # no pocket yet
    pocket = stretch.pocket(me, {})
    with pytest.raises(Problem):
        stretch.take(me, {"amount": "1800.01".replace(".", ",")})
    stretch.take(me, {"amount": "1800"})
    after = stretch.view(me)
    assert after["free"] == 0 and after["short"] == 0 and wallets.balance(me, pocket) == v["extra"] and safe.safe_to_spend(me)["amount"] == v["extra"]


def test_can_i_afford_it_with_a_plan(conn, today):
    me, _, _ = setup(conn, today)
    plan(me, "2027-04-11", late_weeks="4")  # 128 days: 1536 for living, 1464 free
    assert forecast.afford(me, {"price": "1464"})["verdict"] == "yes"
    assert forecast.afford(me, {"price": "1500"})["verdict"] == "tight"  # still reaches the date, not the extra weeks
    assert forecast.afford(me, {"price": "2500"})["verdict"] == "no"


def test_the_amount_can_come_from_budgets(conn, today):
    from app import budgets, categories
    me, _, bank = setup(conn, today)
    form = {"until_on": "2027-04-11", "pace": "budgets", "late_weeks": "0"}
    with pytest.raises(Problem):
        stretch.save(me, form)
    with pytest.raises(Problem):
        stretch.save(me, {**form, "pace": "usual"})
    home = categories.save(me, None, {"name": "home", "kind": "expense", "type": "need", "icon": "home", "color": "ice"}) or me.value("SELECT max(id) FROM category WHERE user_id = :me")
    every_month(me, "bill", "rent", "300", "2027-01-18", bank, category_id=home)
    budgets.save(me, home, 40000, 0, me.period())
    stretch.save(me, form)
    assert stretch.view(me)["monthly"] == 10000  # the rent inside the budget is counted on its own day already
    budgets.remove(me, me.value("SELECT id FROM budget WHERE user_id = :me"), me.period())
    v = stretch.view(me)
    assert v["unknown"] and v["extra"] == 0 and safe.safe_to_spend(me)["amount"] == 0


def test_old_rents_from_a_bank_file_arent_everyday_spending(conn, today):
    me, _, bank = setup(conn, today)
    today("2027-03-20")
    for m in ("01", "02"):
        transactions.save(me, {"kind": "expense", "amount": "300", "account_id": bank, "payee": "Mr Landlord", "date": f"2027-{m}-18"})
        transactions.save(me, {"kind": "expense", "amount": "80", "account_id": bank, "payee": "shop", "date": f"2027-{m}-10"})
        transactions.save(me, {"kind": "expense", "amount": "9", "account_id": bank, "payee": "Amazon Prime Video", "date": f"2027-{m}-02"})
    every_month(me, "bill", "rent", "300", "2027-04-18", bank)
    every_month(me, "subscription", "Amazon Prime", "9.99".replace(".", ","), "2027-04-13", bank)
    assert forecast.flexible(me)["typical"] == 8000


def test_a_pocket_is_part_of_the_bank_account(conn, today):
    me, _, bank = setup(conn, today)
    pocket = stretch.pocket(me, {"amount": "500"})
    assert wallets.check_balance(me, bank, "3000") == 0  # the bank still shows all of it
    assert wallets.check_balance(me, bank, "2990") == -1000 and wallets.balance(me, bank) == 249000 and wallets.balance(me, pocket) == 50000
    base = {"kind": "bank", "name": "x", "is_everyday": "1"}
    for wrong in ({"id": pocket, "part_of": pocket}, {"id": None, "part_of": pocket}, {"id": bank, "part_of": wallets.create(me, base)}):
        with pytest.raises(Problem):
            wallets.update(me, wrong["id"], {**base, "part_of": wrong["part_of"]}) if wrong["id"] else wallets.create(me, {**base, "part_of": wrong["part_of"]})
    # bought from the pocket and written down by hand: the bank's file knows it too, and it isn't added twice
    transactions.save(me, {"kind": "expense", "amount": "42", "account_id": pocket, "payee": "game", "date": "2027-01-01"})
    rows = [{"i": 0, "bad": "", "day": date(2027, 1, 1), "amount": -4200, "text": "STEAM", "note": ""}, {"i": 1, "bad": "", "day": date(2027, 1, 1), "amount": -50000, "text": "a real one", "note": ""}]
    assert [r["state"] for r in importer.plan(me, bank, rows)] == ["maybe", "new"]


def test_it_moves_house(conn, today):
    me, _, _ = setup(conn, today)
    stretch.pocket(me, {"amount": "500"})
    v = plan(me, "2027-04-11")
    raw = io.BytesIO()
    exporter.write_zip(me, raw)
    uid, _ = new_user(conn)
    there = scope(conn, uid)
    raw.seek(0)
    exporter.bring_in(there, raw)
    there = scope(conn, uid)
    assert stretch.view(there)["free"] == v["free"] and there.value("SELECT count(*) FROM account a JOIN account b ON b.id = a.part_of AND b.user_id = a.user_id WHERE a.user_id = :me") == 1


def test_looking_ahead_uses_the_plan(conn, today):
    me, _, _ = setup(conn, today)
    assert forecast.look(me, 3)["learning"]
    plan(me, "2027-04-11")
    f = forecast.look(me, 3)
    assert f["flex"]["typical"] == 36500 and not f["learning"] and not f["warnings"]


def test_wrong_plans_and_the_end(conn, today):
    me, _, _ = setup(conn, today)
    for wrong in ({"until_on": "2027-01-01"}, {"until_on": "2040-01-01"}, {"monthly": ""}, {"late_weeks": "3"}, {"pace": "luck"}, {"monthly": "-5"}):
        with pytest.raises(Problem):
            stretch.save(me, {"until_on": "2027-04-11", "monthly": "100", "pace": "amount", "late_weeks": "0", **wrong})
    plan(me, "2027-04-11", late_weeks="2")
    today("2027-04-12")
    assert stretch.view(me)["arrived"] and stretch.view(me)["active"]
    today("2027-04-25")
    s = safe.safe_to_spend(me)
    assert s["plan"] is None and s["over"]["title"] == "scholarship"


def test_the_pages(conn, today):
    me, name, bank = setup(conn, today)
    income = every_month(me, "income", "brother", "150", "2027-01-10", bank)
    a = Browser(name)
    assert "make the pocket" in a.get("/last").text and "so it lasts" in a.get("/").text
    r = a.act("/last", until_on="2027-04-11", monthly="", pace="amount", late_weeks="0")
    assert r.status_code == 422 and "spend on living in a month" in r.text and "2027-04-11" in r.text
    assert a.act("/last", until_on="2027-04-11", monthly="365", pace="amount", late_weeks="0", name="scholarship").status_code == 303
    assert "free to spend on whatever you like" in a.get("/").text and "2.262" in a.get("/").text
    a.act("/last/pocket", name="fun", amount="50")
    a.act(f"/last/switch/{income}")
    page = a.get("/last").text
    assert "brother belongs to “fun” now" in page and "move it" in page
    a.act("/last/take", amount="100")
    assert "150,00" in a.get("/last").text and "part of Revolut" in a.get("/accounts").text
    assert "you need it until" in a.get("/ahead/afford?price=5000").text and a.get("/api/v1/summary").status_code in (401, 404)
    a.act("/last/stop")
    assert "so it lasts" in a.get("/").text
    # someone else can't reach any of it
    _, other = new_user(conn)
    assert Browser(other).act(f"/last/switch/{income}").status_code == 404


def test_paying_an_installment_off_early_isnt_spending_today(conn, today):
    """The keyboard: €61.63 due in January, paid off now. The money only leaves earlier, so nothing else may move."""
    from app import installments
    me, _, bank = setup(conn, today, day="2026-12-23")
    keyboard = installments.create(me, {"name": "Keyboard", "mode": "each", "amount": "61,63", "count": "2", "next_date": "2026-12-20", "account_id": bank})
    schedules.sync(me, force=True)
    schedules.pay(me, schedules.due_between(me, None, date(2026, 12, 31), "due")[0]["id"])  # December's, paid on time
    phone = installments.create(me, {"name": "phone", "mode": "each", "amount": "50", "count": "4", "next_date": "2027-01-05", "account_id": bank})
    before = plan(me, "2027-07-03", monthly="240")
    assert before["daily"] == 789 and before["today_left"] == 789
    installments.close(me, keyboard, 6163)
    v = stretch.view(me)
    assert (v["free"], v["today_left"], v["spent_today"]) == (before["free"], 789, 0)
    installments.close(me, phone, 5000, refund=True)  # given back: 50 back, and the 200 still to pay are gone
    v = stretch.view(me)
    assert (v["free"], v["today_left"]) == (before["free"] + 5000 + 20000, 789)


def test_paying_a_bill_early_isnt_spending_today(conn, today):
    me, _, bank = setup(conn, today)
    every_month(me, "bill", "rent", "300", "2027-01-18", bank)
    schedules.sync(me, force=True)
    before = plan(me, "2027-04-11")
    rent = schedules.due_between(me, None, date(2027, 1, 31), "due")[0]
    schedules.pay(me, rent["id"])  # ticked today, due on the 18th
    v = stretch.view(me)
    assert (v["free"], v["today_left"]) == (before["free"], before["daily"])


def test_old_payments_stay_planned_when_their_rule_is_deleted(conn, today):
    from app import reports
    me, _, bank = setup(conn, today, day="2026-12-01")
    rent = every_month(me, "bill", "flat", "300", "2026-12-18", bank)
    today("2027-03-20")
    schedules.sync(me, force=True)
    for o in schedules.due_between(me, None, date(2027, 2, 28), "due"):
        schedules.pay(me, o["id"])
    for m in ("12", "01", "02"):
        transactions.save(me, {"kind": "expense", "amount": "80", "account_id": bank, "payee": "shop", "date": f"{'2026' if m == '12' else '2027'}-{m}-10"})
    r = reports.pick_range(me, {"range": "3"})
    before = (forecast.flexible(me)["typical"], [(x["fixed"], x["free"]) for x in reports.flow(me, r.periods)])
    assert before[0] == 8000
    schedules.delete(me, rent)
    assert (forecast.flexible(me)["typical"], [(x["fixed"], x["free"]) for x in reports.flow(me, r.periods)]) == before


def test_a_payment_typed_by_hand_ticks_off_the_one_that_is_due(conn, today):
    """Rent typed in with + instead of ticked: the money is gone once, not twice. A gift from dad on top of his monthly
    money, or a different shop, ticks nothing off."""
    from .conftest import Browser
    me, name, bank = setup(conn, today)
    every_month(me, "bill", "rent", "300", "2027-01-18", bank)
    every_month(me, "income", "dad", "300", "2027-01-20", bank)
    schedules.sync(me, force=True)
    before = plan(me, "2027-04-11")
    b = Browser(name)
    r = b.act("/add", kind="expense", amount="300", payee="Rent", account_id=str(bank), date="2027-01-01")
    assert r.status_code == 303 and "rent (18 january) is ticked off" in b.get("/").text.lower()
    me = scope(conn, me.uid)  # what the page changed, read afresh
    rent = schedules.due_between(me, None, date(2027, 1, 31))
    assert {o["name"]: o["status"] for o in rent} == {"rent": "paid", "dad": "due"}
    v = stretch.view(me)
    assert (v["free"], v["today_left"]) == (before["free"], before["daily"])
    for kind, amount, payee in (("income", "50", "dad"), ("expense", "300", "Rent Shop")):
        id_ = transactions.save(me, {"kind": kind, "amount": amount, "payee": payee, "account_id": bank})
        assert schedules.claim(me, id_) is None
    assert {o["name"]: o["status"] for o in schedules.due_between(me, None, date(2027, 1, 31))}["dad"] == "due"


def test_an_installment_paid_five_weeks_early_at_the_end_of_a_month(conn, today):
    """On 30 January the one of 3 March isn't on any list yet; typed in then, it's still that installment, and it's
    neither due again nor counted twice when March comes."""
    from app import installments
    me, _, bank = setup(conn, today, day="2027-01-30")
    phone = installments.create(me, {"name": "phone", "mode": "each", "amount": "50", "count": "3", "next_date": "2027-02-03", "account_id": bank})
    schedules.pay(me, schedules.due_between(me, None, date(2027, 2, 28), "due")[0]["id"])
    id_ = transactions.save(me, {"kind": "expense", "amount": "50", "payee": "phone", "account_id": bank})
    assert schedules.claim(me, id_)["due_on"] == "2027-03-03"
    assert installments.describe(me, installments.one(me, phone))["left"] == 5000
    assert [o["status"] for o in schedules.month(me, me.period().shift(2))["all"]] == ["paid"]
    assert schedules.fixed_costs(me, me.period().shift(2)) == 5000
    today("2027-03-01")
    schedules.sync(me, force=True)
    assert [o["due_on"] for o in schedules.due_between(me, None, date(2027, 4, 30), "due")] == ["2027-04-03"]


def test_money_owed_on_a_later_day_isnt_free(conn, today):
    """Paying a friend back on the 25th, written down today: it isn't free to spend, with a plan or without one."""
    me, _, bank = setup(conn, today, day="2027-01-10")
    before = safe.safe_to_spend(me)["amount"]
    transactions.save(me, {"kind": "expense", "amount": "80", "payee": "Ada, paying back", "account_id": bank, "date": "2027-01-25"})
    assert safe.safe_to_spend(me)["amount"] == before - 8000
    assert transactions.month_totals(me, me.period())["spent"] == 8000
    free = plan(me, "2027-04-11")["free"]
    transactions.save(me, {"kind": "expense", "amount": "80", "payee": "Ada, paying back", "account_id": bank, "date": "2027-02-25"})
    assert stretch.view(me)["free"] == free - 8000


@pytest.mark.parametrize("kind", ["goal", "yearly", "emergency"])
def test_buying_what_a_goal_saved_for_isnt_spending_today(conn, today, kind):
    """The money was set aside long ago: buying the thing mustn't eat today's living money (like paying off early)."""
    from app import goals
    me, _, bank = setup(conn, today, day="2027-03-01", money="3000")
    more = {"target_date": "2027-03-20"} if kind == "yearly" else {"months": "3", "target": "500"} if kind == "emergency" else {}
    g = goals.save(me, {"name": "bike", "kind": kind, "account_id": bank, "target": "500", **more})
    goals.put(me, g, me.parse("500"))
    v = plan(me, "2027-06-01")
    safe_before = safe.safe_to_spend(me)["amount"]
    tx_id = goals.use(me, g, me.parse("500"))
    after = stretch.view(me)
    assert after["today_left"] == v["today_left"] == after["daily"]   # nothing of today's living money is gone
    assert after["free"] == v["free"]                                   # and nothing more is free either
    assert me.one("tx", tx_id)["planned"] == 1
    assert safe.safe_to_spend(me)["amount"] == safe_before


def test_automatic_saving_stops_when_the_goal_is_reached(conn, today):
    """Monthly amounts, payday shares and round-ups fill a goal up to its target and no further; safe to spend stops
    keeping next month's amount for it; taking money out later doesn't bring back the months it was full."""
    from app import goals, notify
    me, _, bank = setup(conn, today, day="2027-01-10", money="3000")
    dad = every_month(me, "income", "dad", "150", "2027-02-05", bank)
    trip = goals.save(me, {"name": "trip", "account_id": bank, "target": "200", "auto_amount": "80"})
    share = goals.save(me, {"name": "phone", "account_id": bank, "target": "50", "auto_amount": "30", "auto_schedule_id": str(dad)})
    jar = goals.save(me, {"name": "jar", "account_id": bank, "target": "1", "round_to": "100"})
    for d in ("2027-01-11", "2027-01-12"):
        transactions.save(me, {"kind": "expense", "amount": "0,40", "account_id": bank, "date": d})  # 0,60 + 0,60 of round-ups
    saved = lambda g: goals.one(me, g)["saved"]
    today("2027-02-01")
    schedules.sync(me)
    assert saved(trip) == 8000 and saved(jar) == 100  # the jar is full at 1,00, not 1,20
    o = schedules.due_between(me, None, date(2027, 2, 28), "due")[0]
    schedules.pay(me, o["id"], o["amount"])
    assert saved(share) == 3000
    today("2027-03-01")
    schedules.sync(me)
    assert saved(trip) == 16000
    o = next(o for o in schedules.due_between(me, None, date(2027, 3, 31), "due") if o["kind"] == "income")
    schedules.pay(me, o["id"], o["amount"])
    assert saved(share) == 5000  # 30 + 20 to the target
    # until dad's next money on 5 April, so 1 April is inside: only the 40 the trip still needs is kept, not 80
    assert safe.safe_to_spend(me)["goals"] == 16000 + 5000 + 100 + 4000
    for m in ("2027-04-01", "2027-05-01", "2027-06-01"):
        today(m)
        schedules.sync(me)
    assert saved(trip) == 20000
    assert safe.safe_to_spend(me)["goals"] == 20000 + 5000 + 100  # nothing more kept for later
    goals.put(me, trip, -5000)  # some taken out: only months to come fill it again
    schedules.sync(me)
    assert saved(trip) == 15000
    today("2027-07-01")
    schedules.sync(me)
    assert saved(trip) == 20000
    assert [e["amount"] for e in goals.one(me, trip)["entries"] if e["amount"] == 0] == []  # nothing odd on the goal's page
    notify.collect(me)
    text = me.value("SELECT text FROM notification WHERE user_id = :me AND key = :k", {"k": f"goal:{trip}"})
    assert "complete" in text and "Automatic saving for it has stopped" in text


def test_a_yearly_cost_rings_each_year_it_is_reached(conn, today):
    from app import goals, notify
    me, _, bank = setup(conn, today, day="2027-01-10")
    ins = goals.save(me, {"name": "insurance", "kind": "yearly", "account_id": bank, "target": "100", "target_date": "2027-03-01"})
    rings = lambda: me.value("SELECT count(*) FROM notification WHERE user_id = :me AND key LIKE 'goal:%'")
    goals.put(me, ins, 10000)
    notify.collect(me)
    assert rings() == 1
    goals.use(me, ins, 10000)  # paid; it starts over for next year
    notify.collect(me)
    goals.put(me, ins, 10000)
    notify.collect(me)
    assert rings() == 2


def _own_and_a_big_bill(conn, today):
    """3000 in the bank, 600 of it moved to a pocket of my own, 300 marked for a goal, and 700 to pay on 16 June."""
    from app import goals
    me, name, bank = setup(conn, today)
    pocket = stretch.pocket(me, {"name": "Extras", "amount": "600"})
    trip = goals.save(me, {"name": "trip", "account_id": bank, "target": "1000"})
    goals.put(me, trip, 30000)
    every_month(me, "bill", "tuition", "700", "2027-06-16", bank, ends_on="2027-06-17")
    return me, name, bank, pocket


def test_look_ahead_counts_the_same_money_as_the_plan(conn, today):
    """With a plan, the line is the living money: the pocket of my own is mine to spend and money marked for goals is
    gone, so both pages run out on the same day."""
    me, name, bank, pocket = _own_and_a_big_bill(conn, today)
    v = plan(me, "2027-04-11")
    look = forecast.look(me, 12)
    assert v["lasts"] == date(2027, 6, 15)
    assert look["start"] == 240000 - 30000 and [a["name"] for a in look["accounts"]] == ["Revolut"]
    assert look["warnings"][0]["from"] == date(2027, 6, 16)
    left = {d["date"]: d["left"] for d in v["days"]}
    assert all(d["mid"] == left[d["date"]] for d in look["days"] if d["date"] in left) and len(left) == 100
    assert [a["name"] for a in look["own"]] == ["Extras"] and look["aside"] == 30000
    page = Browser(name).get("/ahead?months=12").text
    assert "Extras" in page and "isn't in this line" in page


def test_without_a_plan_look_ahead_counts_every_everyday_account(conn, today):
    me, name, bank, pocket = _own_and_a_big_bill(conn, today)
    look = forecast.look(me, 12)
    assert look["start"] == 300000 and look["own"] == [] and not look["warnings"]


def test_can_i_afford_it_pays_from_my_own_money_first(conn, today):
    me, name, bank, pocket = _own_and_a_big_bill(conn, today)
    v = plan(me, "2027-04-11")
    covered, over = forecast.afford(me, {"price": "500"}), forecast.afford(me, {"price": "700"})
    assert covered["plan"]["lasts"] == v["lasts"] and covered["after"]["lowest"]["mid"] == covered["before"]["lowest"]["mid"]
    assert over["after"]["lowest"]["mid"] == over["before"]["lowest"]["mid"] - 10000 and over["safe_after"] == covered["safe_after"] - 20000
    # twelve payments of 100: the pocket pays the first six, the rest come after the plan's date, one a month
    parts = forecast.afford(me, {"price": "1200", "count": "12"})
    assert parts["plan"]["free"] == v["free"] and parts["safe_after"] == v["extra"]
    assert parts["plan"]["lasts"] == v["lasts"]  # and after the bill that ends it, so that day stays
    b = Browser(name)
    assert "It all comes out of your own money" in b.get("/ahead/afford?price=500").text
    assert "of it comes out of your own money, the rest out of your living money" in b.get("/ahead/afford?price=700").text


def test_the_month_ahead_is_the_living_money_with_a_plan(conn, today):
    me, name, bank, pocket = _own_and_a_big_bill(conn, today)
    every_month(me, "income", "dad", "200", "2027-02-10", bank)
    every_month(me, "income", "brother", "150", "2027-02-10", pocket)
    schedules.create(me, {"kind": "transfer", "name": "for me", "amount": "50", "account_id": bank, "to_account_id": pocket, "every_n": "1", "unit": "month",
                          "next_date": "2027-02-12", "shift": "none"})
    plan(me, "2027-04-11")
    m = forecast.month_preview(me, me.period("2027-02"))
    assert (m["sum_income"], m["sum_away"], m["flex"]) == (20000, 5000, 36500)
    assert m["left"] == 20000 - 5000 - 36500


def test_the_running_low_warnings_follow_the_living_money(conn, today):
    """200 to live on at 12 a day runs out on 17 January. The 300 of my own would hide that until February."""
    from app import notify
    me, name, bank = setup(conn, today, money="500")
    stretch.pocket(me, {"name": "Extras", "amount": "300"})
    plan(me, "2027-02-11")
    assert stretch.view(me)["lasts"] == date(2027, 1, 16)
    notify.collect(me)
    text = me.value("SELECT text FROM notification WHERE user_id = :me AND key LIKE 'low:%'")
    assert text and "17 january" in text
    import re
    assert "17 jan: you could run out" in re.sub(r"<[^>]+>", "", Browser(name).get("/").text)
