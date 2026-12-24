"""Saving goals. Setting money aside isn't spending: the money stays in its account and is only marked for the goal, so one
savings account can hold several goals. What's set aside in an everyday account is taken out of "safe to spend"."""
import math
from datetime import date, timedelta
from statistics import median

from . import wallets as W
from .errors import Problem
from .periods import Period, add_months, clamp, parse_date, per_year
from .scope import Scope

KINDS = {"goal": "something I want", "emergency": "emergency fund", "yearly": "a cost once a year"}
ICONS = ("snow", "home", "plane", "gift", "game", "phone", "book", "heart", "bus", "shirt", "music", "jar", "star", "paw")
ROUND = (100, 500, 1000)  # round each expense up to the next 1, 5 or 10


# ---------------------------------------------------------------- numbers
def essential(me: Scope) -> int:
    """A typical month of needs (median of the last three full ones that had any)."""
    got = []
    for k in (1, 2, 3):
        p = me.period().shift(-k)
        n = me.value("""SELECT sum(s.amount) FROM tx t JOIN tx_split s ON s.tx_id = t.id JOIN category c ON c.id = s.category_id
                        WHERE t.user_id = :me AND t.deleted_at IS NULL AND t.kind = 'expense' AND c.type = 'need' AND t.date BETWEEN :a AND :b""",
                     {"a": p.start.isoformat(), "b": p.end.isoformat()})
        if n and n > 0:
            got.append(n)
    return int(median(got)) if got else 0


def months_until(today: date, day: date) -> int:
    """How many times there's still a month's money to set aside."""
    return max(1, (day.year - today.year) * 12 + day.month - today.month + (day.day >= today.day))


def slider(left: int, unit: int) -> tuple[int, int]:
    """(end, step) for "what if I add … a month": up to everything that's missing, in round steps that land exactly on the end."""
    step, sizes = unit, (1, 2, 5)
    k = 0
    while step * 200 < left:
        k += 1
        step = unit * sizes[k % 3] * 10 ** (k // 3)
    return max(1, -(-left // step)) * step, step


def arrival(today: date, left: int, monthly: int) -> date | None:
    if left <= 0:
        return today
    if monthly <= 0 or left / monthly > 600:
        return None
    return clamp(*add_months(today.year, today.month, math.ceil(left / monthly)), today.day)


def _entries(me: Scope):
    return me.rows("""SELECT e.* FROM goal_entry e JOIN goal g ON g.id = e.goal_id LEFT JOIN tx t ON t.id = e.tx_id
                      WHERE g.user_id = :me AND t.deleted_at IS NULL AND e.amount != 0 ORDER BY e.date DESC, e.id DESC""")


def list_goals(me: Scope, everything: bool = False) -> list[dict]:
    entries: dict[int, list] = {}
    for e in _entries(me):
        entries.setdefault(e["goal_id"], []).append(e)
    names = {a["id"]: a for a in W.list_accounts(me, archived=True)}
    need = None
    out = []
    for g in me.rows("SELECT * FROM goal WHERE user_id = :me ORDER BY status != 'active', target_date IS NULL, target_date, id"):
        if g["status"] != "active" and not everything:
            continue
        mine = entries.get(g["id"], [])
        saved, target = sum(e["amount"] for e in mine), g["target_amount"]
        if g["kind"] == "emergency" and g["months"]:
            need = essential(me) if need is None else need
            target = need * g["months"] or target
        left = max(0, target - saved)
        auto = 0
        if g["auto_amount"]:
            s = me.one("schedule", g["auto_schedule_id"]) if g["auto_schedule_id"] else None
            auto = per_year(g["auto_amount"], s["every_n"], s["unit"]) // 12 if s else g["auto_amount"]
        # by hand: what came after the first time (that's often money that was already there), in the last three months
        since = (me.today - timedelta(days=90)).isoformat()
        by_hand = sum(e["amount"] for e in mine[:-1] if e["date"] > since and e["amount"] > 0 and not (e["source"] or "").startswith(("occ:", "month:")))
        age = min(3.0, (me.today - date.fromisoformat(mine[-1]["date"])).days / 30.4) if mine else 0
        by_hand, age = (by_hand, age) if age >= .7 else (0, 1)  # too early to say
        pace = auto + round(by_hand / age)
        when = date.fromisoformat(g["target_date"]) if g["target_date"] else None
        out.append({**dict(g), "saved": saved, "target": target, "left": left, "pct": min(100, max(0, saved * 100 / target)) if target else 0,
                    "done": saved >= target > 0, "entries": mine, "pace": pace, "auto_monthly": auto, "account": names.get(g["account_id"]),
                    "needed": -(-left // months_until(me.today, when)) if when and left else 0, "months_left": months_until(me.today, when) if when else None,
                    "arrives": arrival(me.today, left, pace), "late": bool(when and left and when < me.today)})
    return out


def one(me: Scope, id_) -> dict:
    me.one("goal", id_)
    return next(g for g in list_goals(me, everything=True) if g["id"] == int(id_))


def set_aside(me: Scope) -> dict[int, int]:
    """{account: how much of it is marked for open goals}"""
    return {r[0]: r[1] for r in me.rows("""SELECT g.account_id, sum(e.amount) FROM goal_entry e JOIN goal g ON g.id = e.goal_id LEFT JOIN tx t ON t.id = e.tx_id
                                           WHERE g.user_id = :me AND g.status = 'active' AND t.deleted_at IS NULL GROUP BY 1""")}


def overdrawn(me: Scope, accounts: list[dict]) -> list[dict]:
    """Accounts that hold less than what's marked for goals in them."""
    marked = set_aside(me)
    return [{**a, "marked": marked[a["id"]], "short": marked[a["id"]] - a["balance"]} for a in accounts if marked.get(a["id"], 0) > max(0, a["balance"])]


# ---------------------------------------------------------------- changing them
def save(me: Scope, form, id_: int | None = None) -> int:
    old = me.one("goal", id_) if id_ else None
    name = (form.get("name") or "").strip()[:60]
    if not name:
        raise Problem("what are we saving for?")
    kind = form.get("kind") if form.get("kind") in KINDS else "goal"
    acc = me.pick("account", form.get("account_id"))
    if acc["kind"] in ("credit_card", "asset"):
        raise Problem("the money has to be in a bank account, savings or cash.")
    if acc["archived_at"] and not (old and old["account_id"] == acc["id"]):
        raise Problem("that account is put away. Bring it back first.")
    months = None
    if kind == "emergency":
        text = str(form.get("months") or "3")
        if not text.isdigit() or not 1 <= int(text) <= 36:
            raise Problem("an emergency fund covers 1 to 36 months.")
        months = int(text)
        # until there's a month of spending to learn from, the typed amount is used
        target = me.parse(form["target"]) if (form.get("target") or "").strip() else essential(me) * months
        if not target:
            raise Problem("Kutup doesn't know what a month costs you yet. Type an amount for now.")
    else:
        target = me.parse(form.get("target"))
    when = parse_date(form.get("target_date"), "the date").isoformat() if form.get("target_date") else None
    if when and when <= me.today.isoformat() and not (old and old["target_date"] == when):
        raise Problem("the date has to be in the future.")
    if kind == "yearly" and not when:
        raise Problem("when does it have to be paid? Pick the date.")
    auto = me.parse(form["auto_amount"]) if (form.get("auto_amount") or "").strip() else None
    rule = me.pick("schedule", form.get("auto_schedule_id"), required=False) if auto else None
    if rule and rule["kind"] != "income":
        raise Problem("pick one of your incomes.")
    round_to = int(form["round_to"]) if str(form.get("round_to") or "").isdigit() and int(form["round_to"]) in ROUND else None
    today = me.today.isoformat()
    v = {"name": name, "kind": kind, "account_id": acc["id"], "target_amount": target, "target_date": when if kind != "emergency" else None, "months": months,
         "icon": form.get("icon") if form.get("icon") in ICONS else "snow", "color": form.get("color") if form.get("color") in W.COLORS else "ice",
         "auto_amount": auto, "auto_schedule_id": rule["id"] if rule else None, "round_to": round_to, "note": (form.get("note") or "").strip()[:500],
         "auto_from": (old and old["auto_amount"] and old["auto_from"] or today) if auto else None,
         "round_from": (old and old["round_to"] and old["round_from"] or today) if round_to else None}
    if round_to:  # one place for the small change
        for g in me.rows("SELECT id FROM goal WHERE user_id = :me AND round_to IS NOT NULL AND id != :id", {"id": id_ or 0}):
            me.update("goal", g["id"], round_to=None, round_from=None)
    if id_:
        me.update("goal", id_, **v)
        return id_
    return me.insert("goal", **v)


def _add(me: Scope, goal_id: int, amount: int, day: date, source: str | None = None, tx_id: int | None = None) -> bool:
    return me.conn.execute("INSERT OR IGNORE INTO goal_entry(goal_id, date, amount, source, tx_id) VALUES (?,?,?,?,?)",
                           (goal_id, day.isoformat(), amount, source, tx_id)).rowcount > 0


class _Fill:
    """Automatic saving fills a goal up to its target and no further. A time when it was full still gets its entry, of
    0, so taking money out later doesn't bring back the months (or weeks) it was full."""

    def __init__(self, me: Scope):
        self.me, self.left = me, {g["id"]: g["left"] for g in list_goals(me)}

    def __call__(self, goal_id: int, amount: int, day: date, source: str) -> None:
        n = max(0, min(amount, self.left.get(goal_id, 0)))
        if _add(self.me, goal_id, n, day, source):
            self.left[goal_id] = self.left.get(goal_id, 0) - n


def put(me: Scope, id_: int, amount: int, from_account=None) -> bool:
    """Set money aside (or take it out, when negative). With an account to take it from, the money moves too.
    Returns whether this reached the goal."""
    g = one(me, id_)
    if g["status"] != "active":
        raise Problem("that goal is closed.")
    if amount < 0 and -amount > g["saved"]:
        raise Problem(f"there's only {me.show(max(0, g['saved']))} in it.")
    tx_id = None
    if from_account and amount > 0 and str(from_account) != str(g["account_id"]):
        from . import transactions as T
        tx_id = T.save(me, {"kind": "transfer", "amount": me.plain(amount), "main_currency": True, "date": me.today.isoformat(), "account_id": from_account,
                            "to_account_id": g["account_id"], "note": g["name"]})
    _add(me, id_, amount, me.today, tx_id=tx_id)
    return not g["done"] and g["saved"] + amount >= g["target"] > 0


def use(me: Scope, id_: int, amount: int, category_id=None, account_id=None) -> int:
    """Buy the thing. A goal closes; a yearly cost starts over for next year. Anything left over is free again."""
    from . import transactions as T
    g = one(me, id_)
    if g["status"] != "active":
        raise Problem("that goal is closed.")
    tx_id = T.save(me, {"kind": "expense", "amount": me.plain(amount), "main_currency": True, "date": me.today.isoformat(), "account_id": account_id or g["account_id"],
                        "payee": g["name"], "category_id": category_id})
    me.update("tx", tx_id, planned=1)  # paid with money set aside long ago, not today's living money
    if g["kind"] == "goal":
        me.update("goal", id_, status="used", used_tx_id=tx_id)
    else:
        spent = min(amount, g["saved"]) if g["kind"] == "emergency" else g["saved"]
        if spent > 0:
            _add(me, id_, -spent, me.today, tx_id=tx_id)
        if g["kind"] == "yearly":  # (remembered, so the date goes back if this purchase goes to the trash)
            d = date.fromisoformat(g["target_date"])
            me.update("goal", id_, target_date=clamp(d.year + 1, d.month, d.day).isoformat(), used_tx_id=tx_id)
    return tx_id


def recheck(me: Scope, tx_id: int, gone: bool) -> None:
    """The purchase that closed a goal went to the trash (the goal is open again), or came back from it. A yearly cost's
    date goes back to this year's (or on to next year's)."""
    for g in me.rows("SELECT id, kind, status, target_date FROM goal WHERE user_id = :me AND used_tx_id = :t", {"t": tx_id}):
        if g["kind"] == "yearly" and g["target_date"]:
            d = date.fromisoformat(g["target_date"])
            me.update("goal", g["id"], target_date=clamp(d.year + (-1 if gone else 1), d.month, d.day).isoformat())
        elif g["status"] != "archived":
            me.update("goal", g["id"], status="active" if gone else "used")


def archive(me: Scope, id_: int, on: bool) -> None:
    g = me.one("goal", id_)
    if on == (g["status"] == "active"):
        if not on and g["status"] == "used" and g["used_tx_id"]:  # bought, and open again: what the purchase took is gone from it
            t = me.row("SELECT amount FROM tx WHERE user_id = :me AND id = :t AND deleted_at IS NULL", {"t": g["used_tx_id"]})
            spent = min(t["amount"], one(me, id_)["saved"]) if t else 0
            if spent > 0:
                _add(me, id_, -spent, me.today, tx_id=g["used_tx_id"])  # (back, if the purchase goes to the trash)
            me.update("goal", id_, used_tx_id=None)
        me.update("goal", id_, status="archived" if on else "active")


# ---------------------------------------------------------------- by itself
def payday(me: Scope, occ, paid: bool) -> None:
    """An income was ticked (or unticked): goals that take a bit of it get their share (or give it back)."""
    source, fill = f"occ:{occ['id']}", None
    for g in me.rows("SELECT * FROM goal WHERE user_id = :me AND status = 'active' AND auto_amount IS NOT NULL AND auto_schedule_id = :s", {"s": occ["schedule_id"]}):
        if paid and occ["due_on"] >= g["auto_from"][:8] + "01":
            fill = fill or _Fill(me)
            fill(g["id"], g["auto_amount"], me.today, source)
        elif not paid:
            me.conn.execute("DELETE FROM goal_entry WHERE goal_id = ? AND source = ?", (g["id"], source))


def sync(me: Scope) -> None:
    """Monthly amounts and last week's round-ups. Catches up after downtime; the source keeps anything from being added twice."""
    now, fill = me.period(), None
    for g in me.rows("SELECT * FROM goal WHERE user_id = :me AND status = 'active' AND (auto_amount IS NOT NULL OR round_to IS NOT NULL)"):
        fill = fill or _Fill(me)
        if g["auto_amount"] and not g["auto_schedule_id"]:
            p = Period.of(date.fromisoformat(g["auto_from"]), me.start_day).shift(1)
            while p.key <= now.key:
                fill(g["id"], g["auto_amount"], p.start, f"month:{p.key}")
                p = p.shift(1)
        if g["round_to"]:
            start = date.fromisoformat(g["round_from"])
            week = start - timedelta(days=start.weekday())
            while week + timedelta(days=7) <= me.today:
                n = me.value("""SELECT sum((:r - t.amount % :r) % :r) FROM tx t WHERE t.user_id = :me AND t.deleted_at IS NULL AND t.kind = 'expense'
                                AND t.amount > 0 AND t.occurrence_id IS NULL AND t.planned = 0 AND t.date >= :from AND t.date BETWEEN :a AND :b""",
                             {"r": g["round_to"], "from": g["round_from"], "a": week.isoformat(), "b": (week + timedelta(days=6)).isoformat()})
                if n:
                    fill(g["id"], n, week + timedelta(days=7), f"round:{week}")
                week += timedelta(days=7)


# ---------------------------------------------------------------- the wishlist
def wishes(me: Scope) -> list[dict]:
    return [{**dict(w), "ready": w["ask_on"] <= me.today.isoformat()} for w in
            me.rows("SELECT * FROM wish WHERE user_id = :me AND status = 'waiting' ORDER BY ask_on, id")]


def wish(me: Scope, form) -> int:
    name = (form.get("name") or "").strip()[:60]
    if not name:
        raise Problem("what would you like?")
    url = (form.get("url") or "").strip()[:500]
    if url and not url.lower().startswith(("https://", "http://")):
        raise Problem("the link must start with https://.")
    days = int(form.get("days")) if str(form.get("days") or "").isdigit() else 14
    return me.insert("wish", name=name, amount=me.parse(form.get("amount")), url=url, ask_on=(me.today + timedelta(days=min(days, 365))).isoformat())
