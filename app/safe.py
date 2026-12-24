"""Safe to spend: one number, and every line behind it (PLAN.md §4.9).

  money in everyday accounts
− what's owed on credit cards right now
− unpaid payments until the next income (or the end of the month, if none is planned)
− spending and moves out of them already written down for later days
− money set aside for goals that sits in everyday accounts

Income that's still on its way never counts. Paying a card off isn't subtracted again: the whole card debt already is.

With a plan to make money last (stretch.py) it's something else: that sum for the "just for me" accounts only, plus whatever
the living money can spare."""
from datetime import date, timedelta

from . import schedules as S
from . import stretch
from . import wallets as W
from .goals import set_aside
from .scope import Scope


def safe_to_spend(me: Scope, accounts: list[dict] | None = None) -> dict:
    accounts = accounts if accounts is not None else W.list_accounts(me)
    plan = stretch.view(me, accounts)
    if not plan or not plan["active"]:
        return {**_count(me, accounts), "plan": None, "over": plan}
    own = _count(me, stretch.only(accounts, "own"))
    return {**own, "own": own, "amount": max(0, own["amount"] + plan["extra"]), "per_day": plan["daily"], "days": plan["n_days"], "until": plan["end"], "plan": plan, "over": None}


def _count(me: Scope, accounts: list[dict]) -> dict:
    today, end_of_month = me.today, me.period().end
    everyday = [a for a in accounts if a["is_everyday"]]
    cards = [a for a in accounts if a["kind"] == "credit_card" and a["balance"] < 0]
    here = {a["id"] for a in everyday}
    spends = here | {a["id"] for a in accounts if a["kind"] == "credit_card"}
    horizon = me.period().shift(1).end
    coming = S.due_between(me, None, horizon, "due")
    income = next((o for o in coming if o["kind"] == "income" and o["due_on"] > today.isoformat() and (o["account_id"] in here or not here)), None)
    until = date.fromisoformat(income["due_on"]) - timedelta(days=1) if income else end_of_month

    def counts(o) -> bool:
        if o["kind"] in S.SPENDING:
            return o["account_id"] in spends
        # moving money away from everyday accounts; to a card it only pays off debt that's subtracted already
        return o["kind"] == "transfer" and o["account_id"] in here and o["to_account_id"] not in here and o["to_kind"] != "credit_card"
    bills = [o for o in coming if o["due_on"] <= until.isoformat() and o["left"] and counts(o)]
    # written down for later days: spending (a refund that's still on its way doesn't count, like income), and money
    # moved out of the everyday accounts, the way planned transfers count above
    later = 0
    for r in me.rows("""SELECT t.kind, t.account_id, t.to_account_id, t.amount, a.kind AS to_kind FROM tx t LEFT JOIN account a ON a.id = t.to_account_id
                        WHERE t.user_id = :me AND t.deleted_at IS NULL AND t.kind IN ('expense','transfer') AND t.date > :today AND t.date <= :until""",
                     {"today": today.isoformat(), "until": until.isoformat()}):
        if r["kind"] == "expense" and r["account_id"] in spends and r["amount"] > 0 or \
                r["kind"] == "transfer" and r["account_id"] in here and r["to_account_id"] not in here and r["to_kind"] != "credit_card":
            later += r["amount"]
    have, owed, due = sum(a["balance"] for a in everyday), -sum(a["balance"] for a in cards), sum(o["left"] for o in bills)
    marked = set_aside(me)
    goals = sum(max(0, marked.get(a["id"], 0)) for a in everyday)
    # what goals will take by themselves on the first day of a month before then: only what they still need
    if me.period().shift(1).start <= until:
        from .goals import list_goals
        goals += sum(min(g["auto_amount"], g["left"]) for g in list_goals(me)
                     if g["auto_amount"] and not g["auto_schedule_id"] and g["account_id"] in here)
    amount = have - owed - due - later - goals
    days = (until - today).days + 1
    return {"amount": amount, "per_day": max(0, amount) // days, "days": days, "until": until, "income": income, "everyday": everyday, "cards": cards,
            "bills": bills, "have": have, "owed": owed, "due": due, "later": later, "goals": goals}
