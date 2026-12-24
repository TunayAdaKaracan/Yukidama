"""Make it last: money that has to reach until a date (the next part of a scholarship), instead of until the next salary.

  in the living accounts now, minus what's set aside there
+ income on its way into them, on its day
− payments that repeat, card bills, and what goes to other accounts, on their days
− everyday living, the same amount every day

That gives a line, day by day. Its lowest point before the date is what can be spent on anything: taking that much out today
never leaves a day short, even when most of the money only comes later. Below zero, it doesn't reach."""
from datetime import date, timedelta

from . import budgets as B
from . import forecast as F
from . import goals as G
from . import schedules as S
from . import wallets as W
from .errors import Problem
from .periods import parse_date
from .scope import Scope

LATE = (0, 2, 4, 8, 12)  # weeks
BEYOND = 730  # days after the date that are still looked at, for "it would last until"
PURPOSES = {"living": "living", "own": "just for me"}


def only(accounts: list[dict], purpose: str) -> list[dict]:
    """The accounts as if just the ones for this purpose were for everyday spending."""
    return [{**a, "is_everyday": int(a["is_everyday"] and a["purpose"] == purpose)} for a in accounts if a["kind"] != "credit_card" or a["purpose"] == purpose]


def plan(me: Scope):
    return me.row("SELECT * FROM stretch WHERE user_id = :me")


def from_budgets(me: Scope) -> int | None:
    """What the budgets leave for a month of everyday things: without the payments that repeat inside them."""
    items = B.overview(me, me.period())
    if not items:
        return None
    soon = (me.today + timedelta(days=60)).isoformat()
    fixed: dict = {}
    for s in S.list_schedules(me, *S.SPENDING):
        if s["live"] and (not s["ends_on"] or s["ends_on"] > soon):
            fixed[s["category_id"]] = fixed.get(s["category_id"], 0) + s["monthly"]
    whole = next((b for b in items if b["category_id"] is None), None)
    if whole:
        return max(0, whole["limit"] - sum(fixed.values()))
    from . import categories as C
    have = {b["category_id"] for b in items}
    return sum(max(0, b["limit"] - sum(fixed.get(i, 0) for i in C.family(me, b["category_id"]))) for b in items if b["cat"] and b["cat"]["parent_id"] not in have)


def monthly(me: Scope, p, living: list[dict]) -> int | None:
    """Everyday living in a month, or None when it isn't known (yet)."""
    if p["pace"] == "budgets":
        return from_budgets(me)
    if p["pace"] == "usual":
        flex = F.flexible(me, living)
        return flex["typical"] if flex["months"] else None
    return p["monthly"]


def _goal_events(me: Scope, living: set[int], until: date) -> list[dict]:
    out = []
    for g in G.list_goals(me):
        if not g["auto_monthly"] or g["done"] or g["account_id"] not in living:
            continue
        left, p = g["left"], me.period().shift(1)
        while p.start <= until and left > 0:
            n = min(left, g["auto_monthly"])
            out.append({"date": p.start, "name": g["name"], "amount": -n, "kind": "goal"})
            left, p = left - n, p.shift(1)
    return out


def running(me: Scope, p=None):
    """The plan while it's on (its date, plus the late weeks, isn't past), or None."""
    p = p or plan(me)
    if not p:
        return None
    end = date.fromisoformat(p["until_on"]) - timedelta(days=1) + timedelta(weeks=p["late_weeks"])
    return p if end >= me.today else None


def ground(me: Scope, p, accounts: list[dict], until: date) -> dict:
    """The living money and what will change it until `until`. "Make it last" and "look ahead" both start from this,
    so they can't disagree: the money of my own isn't in it, money marked for goals is gone already, and automatic
    saving for goals goes out on its day."""
    accounts = only(accounts, "living")
    living = {a["id"]: a for a in accounts if a["is_everyday"]}
    everyday = {**living, **{a["id"]: a for a in accounts if a["kind"] == "credit_card"}}
    month = monthly(me, p, accounts)
    daily = (month or 0) * 12 // 365
    spent = sum(r["amount"] for r in me.rows("""SELECT account_id, amount FROM tx WHERE user_id = :me AND deleted_at IS NULL AND kind = 'expense'
                                                AND occurrence_id IS NULL AND planned = 0 AND date = :today""", {"today": me.today.isoformat()}) if r["account_id"] in everyday)
    marked = G.set_aside(me)
    have, aside = sum(a["balance"] for a in living.values()), sum(max(0, marked.get(i, 0)) for i in living)
    return {"accounts": accounts, "living": living, "monthly": month, "daily": daily, "spent": spent,
            "credit": max(0, min(daily, spent)),  # today's share that's gone already
            "have": have, "aside": aside, "known": F.events(me, until, accounts) + _goal_events(me, set(living), until)}


def view(me: Scope, accounts: list[dict] | None = None, buys: list[tuple[date, int]] = ()) -> dict | None:
    """The whole picture, or None without a plan. `buys`: the payments for something bought, for "can I afford it?"."""
    p = plan(me)
    if not p:
        return None
    today, until = me.today, date.fromisoformat(p["until_on"])
    end = until - timedelta(days=1) + timedelta(weeks=p["late_weeks"])
    out = {**dict(p), "until": until, "end": end, "arrived": until <= today, "active": end >= today, "title": p["name"] or "the next money"}
    if not out["active"]:
        return out
    scan = end + timedelta(days=BEYOND)
    g = ground(me, p, accounts if accounts is not None else W.list_accounts(me), scan)
    living, month, daily, spent, credit, have, aside = g["living"], g["monthly"], g["daily"], g["spent"], g["credit"], g["have"], g["aside"]
    known = g["known"] + [{"date": max(d, today), "name": "this", "amount": -n, "kind": "extra"} for d, n in buys]
    by_day: dict[date, list[int]] = {}
    for e in known:
        got = by_day.setdefault(e["date"], [0, 0])
        got[e["kind"] == "income"] += e["amount"]
    base = have - aside
    bare, days, low, most, lasts, alone = base, [], None, None, None, None
    for n in range((scan - today).days + 1):
        d = today + timedelta(days=n)
        out_, in_ = by_day.get(d, (0, 0))
        base, bare = base + out_ + in_, bare + out_
        need = daily * (n + 1) - credit
        left = base - need
        if d <= end:
            days.append({"date": d, "left": left})
            if low is None or left < low["left"]:
                low = days[-1]
            can = (base + credit) // (n + 1)
            most = can if most is None else min(most, can)
        if left < 0 and lasts is None:
            lasts = d - timedelta(days=1)
        if bare - need < 0 and alone is None:
            alone = d - timedelta(days=1)
        if d > end and lasts and alone:
            break
    inside = [e for e in known if e["date"] <= end]
    incomes, bills = [e for e in inside if e["kind"] == "income"], [e for e in inside if e["kind"] not in ("income", "goal", "extra")]
    final = days[-1]["left"]
    free = low["left"] if month is not None else 0
    return {**out, "accounts": list(living.values()), "monthly": month, "unknown": month is None, "daily": daily, "spent_today": spent, "today_left": daily - spent,
            "have": have, "aside": aside, "coming": sum(e["amount"] for e in incomes), "incomes": _names(incomes), "bills": -sum(e["amount"] for e in bills), "bill_names": _names(bills),
            "to_goals": -sum(e["amount"] for e in inside if e["kind"] == "goal"), "everyday": daily * len(days) - credit, "n_days": len(days),
            "days": days, "final": final, "free": free, "extra": max(0, free), "short": max(0, -free), "lowest": low, "held": max(0, final - max(0, low["left"])),
            "most": max(0, most), "lasts": lasts, "alone": alone, "scan": scan}


def _names(events: list[dict]) -> list[str]:
    return list(dict.fromkeys(e["name"] for e in events))


# ---------------------------------------------------------------- changing it
def save(me: Scope, form) -> None:
    until = parse_date(form.get("until_on"))
    if until <= me.today:
        raise Problem("the date has to be in the future.")
    if until > me.today + timedelta(days=5 * 365):
        raise Problem("that's too far away. Five years at most.")
    late = str(form.get("late_weeks") or "0")
    if not late.isdigit() or int(late) not in LATE:
        raise Problem("pick how late it might be.")
    how = form.get("pace") or "amount"
    if how not in ("amount", "budgets", "usual"):
        raise Problem("pick where the monthly amount comes from.")
    text = (form.get("monthly") or "").strip()
    amount = me.parse(text, zero=True) if how == "amount" and text else None
    if how == "amount" and amount is None:
        raise Problem("how much do you spend on living in a month? A rough number is fine.")
    v = {"name": (form.get("name") or "").strip()[:60], "until_on": until.isoformat(), "late_weeks": int(late), "pace": how, "monthly": amount}
    if monthly(me, v, only(W.list_accounts(me), "living")) is None:
        raise Problem("there are no budgets for this month yet. Make one, or type an amount." if how == "budgets" else "Kutup needs one whole month of spending first. Type an amount for now.")
    old = plan(me)
    if old:
        me.update("stretch", old["id"], **v)
    else:
        me.insert("stretch", **v)


def stop(me: Scope) -> None:
    old = plan(me)
    if old:
        me.delete("stretch", old["id"])


def _main(me: Scope, purpose: str) -> dict | None:
    """The account for this purpose with the most in it."""
    return max((a for a in only(W.list_accounts(me), purpose) if a["is_everyday"]), key=lambda a: a["balance"], default=None)


def pocket(me: Scope, form) -> int:
    """A place for "just for me" inside the bank account that's there already."""
    parent = _main(me, "living")
    if not parent:
        raise Problem("add the account your money is in first.")
    top = parent["part_of"] or parent["id"]
    id_ = W.create(me, {"name": (form.get("name") or "").strip() or "just for me", "kind": parent["kind"], "color": "pink", "is_everyday": "1", "in_net_worth": "1",
                        "purpose": "own", "part_of": top, "currency": parent["currency"]})
    if (form.get("amount") or "").strip():
        _move(me, me.parse(form.get("amount"), zero=True), id_)
    return id_


def _move(me: Scope, amount: int, to_id: int) -> int | None:
    from . import transactions as T
    source = _main(me, "living")
    if not amount:
        return None
    if not source or amount > source["balance"]:
        raise Problem("there isn't that much in one of your living accounts.")
    return T.save(me, {"kind": "transfer", "amount": me.plain(amount), "main_currency": "1", "account_id": source["id"], "to_account_id": to_id, "note": "for me"})


def take(me: Scope, form) -> tuple[int, int]:
    """Move some of what's free into the pocket. Returns the amount and the transfer."""
    to = me.pick("account", form.get("to")) if form.get("to") else _main(me, "own")
    if not to or to["purpose"] != "own":
        raise Problem("make a pocket for yourself first.")
    amount, v = me.parse(form.get("amount")), view(me)
    if not v or not v["active"] or amount > v["extra"]:
        raise Problem(f"only {me.show(v['extra'] if v and v['active'] else 0)} can be moved. The rest is needed for living.")
    return amount, _move(me, amount, to["id"])


def switch(me: Scope, schedule_id: int) -> tuple[str, dict]:
    """A repeating payment or income changes sides: living ↔ just for me."""
    s = me.one("schedule", schedule_id)
    if s["kind"] not in ("income", *S.SPENDING):
        raise Problem("only income and payments can be switched.")
    now = me.one("account", s["account_id"])["purpose"]
    to = _main(me, "own" if now == "living" else "living")
    if not to:
        raise Problem("make a pocket for yourself first." if now == "living" else "add an account for living first.")
    me.update("schedule", s["id"], account_id=to["id"])
    return s["name"], to
