"""Look ahead: the balance of the everyday accounts, day by day. Plain sums over what's planned plus an estimate for
everyday spending; nothing here writes to the database.

  known      what's in the everyday accounts, plans, bills and income on their days
  estimated  everyday spending: a typical month out of the last three, spread over the days

Whatever goes on a card leaves the bank on the day that card's bill is due."""
from datetime import date, timedelta
from statistics import median

from . import cards, goals
from . import schedules as S
from . import wallets as W
from .money import split_evenly
from .periods import Period, add_months, clamp
from .scope import Scope, fold


def _looks_planned(me: Scope):
    """Payments made before they were tracked here (a bank file full of rents) aren't linked to their plan. This tells them
    by name and about the same amount, or by exactly the same amount around the same day of the month."""
    plans = []
    for s in S.list_schedules(me, *S.SPENDING):
        plans.append((fold(s["name"]), [p[1] for p in s["prices"]], int(s["anchor_date"][8:]) if s["unit"] == "month" else None))

    def check(payee: str, amount: int, day: int) -> bool:
        payee = fold(payee)
        for name, prices, on in plans:
            if len(payee) > 2 and len(name) > 2 and (payee in name or name in payee) and any(abs(amount - p) * 5 <= p for p in prices):
                return True
            if on and amount in prices and min(abs(day - on), 30 - abs(day - on)) <= 4:
                return True
        return False
    return check


def flexible(me: Scope, accounts: list[dict] | None = None) -> dict:
    """Everyday spending in a month (what isn't a planned payment): typical, and the quietest and busiest of the last three."""
    ids = {a["id"] for a in (accounts if accounts is not None else W.list_accounts(me, archived=True)) if a["is_everyday"] or a["kind"] == "credit_card"}
    planned = _looks_planned(me)
    first = me.value("SELECT min(date) FROM tx WHERE user_id = :me AND deleted_at IS NULL AND kind = 'expense' AND occurrence_id IS NULL AND planned = 0")
    got = []
    for k in (1, 2, 3):
        p = me.period().shift(-k)
        if first and first <= (p.start + timedelta(days=5)).isoformat():
            rows = me.rows("""SELECT t.account_id, t.amount, t.date, coalesce(p.name, '') AS payee FROM tx t LEFT JOIN payee p ON p.id = t.payee_id WHERE t.user_id = :me
                              AND t.deleted_at IS NULL AND t.kind = 'expense' AND t.occurrence_id IS NULL AND t.planned = 0 AND t.date BETWEEN :a AND :b""", {"a": p.start.isoformat(), "b": p.end.isoformat()})
            got.append(max(0, sum(r["amount"] for r in rows if r["account_id"] in ids and not planned(r["payee"], r["amount"], int(r["date"][8:])))))
    return {"months": len(got), "typical": int(median(got)) if got else 0, "low": min(got, default=0), "high": max(got, default=0)}


def _leaves(card, on: date) -> date:
    """When a card purchase leaves the bank. Without a statement day: at the end of that calendar month."""
    return cards.bill_day(card, on) or clamp(on.year, on.month, 31)


def events(me: Scope, until: date, accounts: list[dict]) -> list[dict]:
    """Every known change to the everyday money: {date, name, amount (+ in, − out), kind}."""
    today = me.today
    card = {a["id"]: a for a in accounts if a["kind"] == "credit_card"}
    everyday = {a["id"] for a in accounts if a["is_everyday"]}
    out = []

    def add(day: date, name: str, amount: int, kind: str):
        if amount and day <= until:
            out.append({"date": max(day, today), "name": name, "amount": amount, "kind": kind})

    coming, p = S.due_between(me, None, max(until, me.period().shift(1).end), "due"), me.period().shift(2)
    while p.start <= until:
        coming += S._planned(me, p)
        p = p.shift(1)
    billed = {o["to_account_id"]: o["left"] for o in coming if o["kind"] == "card"}
    by_plan = {o["to_account_id"] for o in coming if o["kind"] == "transfer" and o["to_account_id"] in card and not card[o["to_account_id"]]["statement_day"]}
    for o in coming:
        day = date.fromisoformat(o["due_on"])
        if o["kind"] == "income":
            if o["account_id"] in everyday:
                add(day, o["name"], o["left"], "income")
        elif o["kind"] in S.SPENDING:
            if o["account_id"] in card:
                if o["account_id"] not in by_plan:
                    add(_leaves(card[o["account_id"]], max(day, today)), o["name"], -o["left"], "card")
            elif o["account_id"] in everyday:
                add(day, o["name"], -o["left"], o["kind"])
        else:  # transfers and card bills
            to = o["to_account_id"]
            if o["kind"] == "transfer" and to in card and card[to]["statement_day"]:
                continue  # that card's bill is already here
            add(day, o["name"], o["left"] * ((to in everyday) - (o["account_id"] in everyday)), o["kind"])
    # what's on the cards now and isn't on a bill yet
    for id_, a in card.items():
        rest = max(0, -a["balance"]) - billed.get(id_, 0)
        if rest > 0 and id_ not in by_plan:
            add(_leaves(a, today), f"{a['name']}: so far", -rest, "card")
    # already written down for later days
    for r in me.rows("""SELECT t.date, t.kind, t.amount, t.account_id, t.to_account_id, p.name FROM tx t LEFT JOIN payee p ON p.id = t.payee_id
                        WHERE t.user_id = :me AND t.deleted_at IS NULL AND t.date > :today AND t.date <= :until""", {"today": today.isoformat(), "until": until.isoformat()}):
        day, name = date.fromisoformat(r["date"]), r["name"] or r["kind"]
        if r["kind"] == "transfer":
            add(day, name, r["amount"] * ((r["to_account_id"] in everyday) - (r["account_id"] in everyday)), "written")
        elif r["account_id"] in everyday:
            add(day, name, r["amount"] if r["kind"] != "expense" else -r["amount"], "written")
        elif r["account_id"] in card and r["kind"] == "expense" and r["account_id"] not in by_plan:
            add(_leaves(card[r["account_id"]], day), name, -r["amount"], "written")
    return sorted(out, key=lambda e: (e["date"], -e["amount"]))


def look(me: Scope, months: int = 3, extra: list[tuple[date, int, str]] = ()) -> dict:
    """The line for the next `months` months. `extra` are made-up payments, for "can I afford it?".

    While a plan to make money last is on, the line is the living money, counted the way the plan counts it: the money
    of my own is mine to spend, so it can't also carry me further, and money marked for goals is gone already."""
    from . import stretch
    accounts = W.list_accounts(me)
    until = me.period().shift(months - 1).end
    if until < me.today + timedelta(days=27):
        until = me.period().shift(months).end
    p = stretch.running(me)
    g = stretch.ground(me, p, accounts, until) if p else None
    if g and g["living"]:
        known, n = list(g["known"]), g["monthly"]
        flex = {"months": int(n is not None), "typical": n or 0, "low": n or 0, "high": n or 0, "plan": True}
        balance, aside, shown = g["have"] - g["aside"], g["aside"], [a for a in g["accounts"] if a["is_everyday"]]
        own = [a for a in stretch.only(accounts, "own") if a["is_everyday"]]
        spent = lambda k: g["daily"] * (k + 1) - g["credit"]  # the plan's own count: today's share too, less what's gone already
    else:
        known, flex = events(me, until, accounts), flexible(me)
        balance, aside, shown, own = sum(a["balance"] for a in accounts if a["is_everyday"]), 0, [a for a in accounts if a["is_everyday"]], []
        spent = None
    known += [{"date": max(d, me.today), "name": name, "amount": -n, "kind": "extra"} for d, n, name in extra if d <= until]
    known.sort(key=lambda e: (e["date"], -e["amount"]))
    by_day: dict[date, int] = {}
    for e in known:
        by_day[e["date"]] = by_day.get(e["date"], 0) + e["amount"]
    days, plain, d = [], balance, me.today
    while d <= until:
        plain += by_day.get(d, 0)
        if spent:
            mid = plain - spent((d - me.today).days)
            days.append({"date": d, "known": plain, "mid": mid, "low": mid, "high": mid})
        else:
            k = (d - me.today).days / 30.4  # months of everyday spending until then
            days.append({"date": d, "known": plain, "mid": plain - round(flex["typical"] * k), "low": plain - round(flex["high"] * k), "high": plain - round(flex["low"] * k)})
        d += timedelta(days=1)
    worst = min(days, key=lambda x: x["mid"])
    return {"days": days, "events": known, "flex": flex, "start": balance, "until": until, "lowest": worst, "warnings": _warnings(days, known),
            "learning": not flex["months"], "accounts": shown, "own": own, "aside": aside}


def _warnings(days: list[dict], known: list[dict]) -> list[dict]:
    """Each stretch below zero: when it starts, how low it gets, and the biggest payments of the week before."""
    out, low = [], None
    for x in days:
        if x["mid"] < 0:
            if low is None:
                near = [e for e in known if e["amount"] < 0 and x["date"] - timedelta(days=7) <= e["date"] <= x["date"]]
                low = {"from": x["date"], "worst": x, "because": sorted(near, key=lambda e: e["amount"])[:3], "sure": False}
                out.append(low)
            if x["mid"] < low["worst"]["mid"]:
                low["worst"] = x
            low["sure"] = low["sure"] or x["known"] < 0
        else:
            low = None
    return out


def month_preview(me: Scope, p: Period) -> dict:
    """A month to come: what should come in, what's fixed, what the budgets allow, and what's left."""
    from . import budgets as B
    from . import stretch
    m, flex, plan = S.month(me, p), flexible(me), stretch.running(me)
    on = [o for o in m["all"] if o["status"] != "skipped"]
    if plan:  # the living money only, as on the line above it
        accounts = W.list_accounts(me)
        mine = [a for a in stretch.only(accounts, "living") if a["is_everyday"] or a["kind"] == "credit_card"]
        here, n = {a["id"] for a in mine}, stretch.monthly(me, plan, mine)
        flex, own = {"months": int(n is not None), "typical": n or 0}, [a for a in stretch.only(accounts, "own") if a["is_everyday"]]
        incomes = [o for o in m["income"] if o["account_id"] in here]
        fixed = [o for o in on if o["kind"] in S.SPENDING and o["account_id"] in here]
        away = [o for o in on if o["kind"] == "transfer" and o["account_id"] in here and o["to_account_id"] not in here]
        aside = sum(g["auto_monthly"] for g in goals.list_goals(me) if not g["done"] and g["account_id"] in here)
    else:
        own, incomes = [], m["income"]
        fixed = [o for o in on if o["kind"] in S.SPENDING]
        away = [o for o in on if o["kind"] == "transfer" and not o["to_everyday"] and o["is_everyday"]]
        aside = sum(g["auto_monthly"] for g in goals.list_goals(me) if not g["done"] and g["account"]["is_everyday"])
    income, spend = sum(o["amount"] for o in incomes if o["status"] != "skipped"), sum(o["amount"] for o in fixed)
    limit = B.summary(me, p, B.overview(me, p))["limit"]
    return {"income": incomes, "fixed": fixed, "away": away, "sum_income": income, "sum_fixed": spend, "sum_away": sum(o["amount"] for o in away), "plan": bool(plan), "own": own,
            "flex": flex["typical"], "learning": not flex["months"], "budgets": limit, "aside": aside,
            "left": income - spend - sum(o["amount"] for o in away) - flex["typical"] - aside}


def afford(me: Scope, form) -> dict:
    """What buying something would do. Nothing is saved."""
    from .safe import safe_to_spend
    price = me.parse(form.get("price"))
    text = str(form.get("count") or "1")
    count = int(text) if text.isdigit() and 1 <= int(text) <= 60 else 1
    pays = [(clamp(*add_months(me.today.year, me.today.month, i), me.today.day), n, "this") for i, n in enumerate(split_evenly(price, count))]
    months = max(3, min(12, count + 1))
    safe = safe_to_spend(me)
    mine, living = max(0, safe["own"]["amount"]) if safe["plan"] else 0, []
    for d, n, name in pays:  # with a plan, the money of my own pays first; only the rest is living money
        take = min(mine, n)
        mine -= take
        if n > take:
            living.append((d, n - take, name))
    before, after = look(me, months), look(me, months, living)
    monthly = -(-price // count) if count > 1 else 0
    slower = []
    for g in goals.list_goals(me):
        if g["arrives"] and not g["done"] and g["pace"]:
            late = goals.arrival(me.today, g["left"] + (price if count == 1 else 0), max(0, g["pace"] - monthly))
            slower.append({"goal": g, "before": g["arrives"], "after": late})
    low = after["lowest"]["mid"]
    first = pays[0][1]
    if low < 0 and before["lowest"]["mid"] >= 0 or first > safe["amount"] and low < 0:
        verdict = "no"
    elif first > safe["amount"] or low < after["flex"]["typical"] // 4:
        verdict = "tight"
    else:
        verdict = "yes"
    plan, safe_after = None, safe["amount"] - first
    if safe["plan"]:  # money that has to last: what the pocket can't pay comes out of the living money, each on its day
        from .stretch import view
        plan = view(me, buys=[(d, n) for d, n, _ in living])
        safe_after = mine + plan["free"]
        verdict = "yes" if plan["free"] >= 0 and not plan["unknown"] else "tight" if plan["lasts"] is None or plan["lasts"] >= plan["until"] - timedelta(days=1) else "no"
    return {"plan": plan, "plan_before": safe["plan"], "price": price, "count": count, "payments": pays, "safe": safe["amount"], "safe_after": safe_after, "from_own": price - sum(n for _, n, _ in living), "until": safe["until"], "before": before,
            "after": after, "slower": slower, "verdict": verdict}


# ---------------------------------------------------------------- several debts
def pay_off(debts: list[dict], extra: int, how: str) -> dict:
    """debts: {name, owed, bp, minimum}. Pays every minimum, and all the rest to one debt at a time: the smallest first
    ("snowball") or the one with the highest interest ("avalanche"). Months until free, and the interest paid."""
    left = [{"name": d["name"], "owed": float(d["owed"]), "i": (d["bp"] or 0) / 10_000 / 12, "min": d["minimum"], "done": None} for d in debts]
    pot, month, interest = sum(d["min"] for d in left) + extra, 0, 0.0
    while any(d["owed"] > .5 for d in left):
        month += 1
        if month > 600:
            return {"months": None, "interest": None, "order": []}
        for d in left:
            cost = d["owed"] * d["i"]
            d["owed"] += cost
            interest += cost
        money = float(pot)
        for d in left:
            n = min(d["owed"], d["min"], money)
            d["owed"] -= n
            money -= n
        for d in sorted((d for d in left if d["owed"] > .5), key=lambda d: d["owed"] if how == "snowball" else (-d["i"], d["owed"])):
            n = min(d["owed"], money)
            d["owed"] -= n
            money -= n
        for d in left:
            if d["owed"] <= .5 and d["done"] is None:
                d["done"] = month
    return {"months": month, "interest": round(interest), "order": sorted(({"name": d["name"], "month": d["done"]} for d in left), key=lambda x: x["month"] or 0)}
