"""The numbers behind the charts. Only transactions that aren't in the trash and aren't in the future count; transfers
and balance checks never do (except in net worth, which is about balances)."""
from dataclasses import dataclass
from datetime import date, timedelta
from statistics import median

from . import categories as C
from . import installments as I
from . import wallets as W
from .errors import Problem
from .periods import Period, add_months, clamp
from .scope import Scope

RANGES = {"1": "this month", "3": "3 months", "6": "6 months", "12": "12 months", "year": "this year", "custom": "pick months"}
LIVE = "t.user_id = :me AND t.deleted_at IS NULL AND t.date <= :today"


@dataclass
class Range:
    key: str
    periods: list[Period]
    before: list[Period]  # the stretch just before it, equally long, to compare with

    @property
    def start(self) -> date:
        return self.periods[0].start

    @property
    def end(self) -> date:
        return self.periods[-1].end

    @property
    def name(self) -> str:
        a, b = self.periods[0], self.periods[-1]
        return a.name if a.key == b.key else f"{a.name} – {b.name}"


def pick_range(me: Scope, q) -> Range:
    key, now = q.get("range") if q.get("range") in RANGES else "6", me.period()
    if key == "custom":
        try:
            a, b = me.period(q.get("from")), me.period(q.get("to"))
        except Problem:
            a, b = now, now
        a, b = (a, b) if a.key <= b.key else (b, a)
        n = (b.start.year - a.start.year) * 12 + b.start.month - a.start.month + 1
        if n > 60:
            a, n = b.shift(-59), 60
    elif key == "year":
        a, n = Period(f"{now.key[:4]}-01", me.start_day), int(now.key[5:])
    else:
        n = int(key)
        a = now.shift(1 - n)
    return Range(key, [a.shift(i) for i in range(n)], [a.shift(i - n) for i in range(n)])


def _args(me: Scope, a: date, b: date) -> dict:
    return {"a": a.isoformat(), "b": b.isoformat(), "today": me.today.isoformat()}


def _by_period(me: Scope, periods: list[Period], sql: str, more: dict | None = None) -> dict[str, dict]:
    """Rows of (date, key, amount) added up per month and key."""
    out = {p.key: {} for p in periods}
    for r in me.rows(sql, {**_args(me, periods[0].start, periods[-1].end), **(more or {})}):
        month = out[Period.of(date.fromisoformat(r[0]), me.start_day).key]
        month[r[1]] = month.get(r[1], 0) + r[2]
    return out


def flow(me: Scope, periods: list[Period]) -> list[dict]:
    """Per month: came in, spent, kept, and the part of it that was fixed (ticked bills, subscriptions, installments)."""
    got = _by_period(me, periods, f"""SELECT t.date, CASE WHEN t.kind = 'income' THEN 'in' WHEN t.occurrence_id IS NOT NULL OR t.planned = 1 THEN 'fixed' ELSE 'free' END, sum(t.amount)
                                      FROM tx t WHERE {LIVE} AND t.kind IN ('income','expense') AND t.date BETWEEN :a AND :b GROUP BY 1, 2""")
    out = []
    for p in periods:
        g = got[p.key]
        came, fixed, free = g.get("in", 0), g.get("fixed", 0), g.get("free", 0)
        out.append({"p": p, "in": came, "out": fixed + free, "kept": came - fixed - free, "fixed": fixed, "free": free,
                    "rate": round((came - fixed - free) * 100 / came) if came > 0 else None})
    return out


def _spent_by_category(me: Scope, a: date, b: date) -> dict:
    return {r[0]: r[1] for r in me.rows(f"""SELECT s.category_id, sum(s.amount) FROM tx t JOIN tx_split s ON s.tx_id = t.id
                                            WHERE {LIVE} AND t.kind = 'expense' AND t.date BETWEEN :a AND :b GROUP BY 1""", _args(me, a, b))}


def categories(me: Scope, r: Range) -> list[dict]:
    """Spending per main category, biggest first, with its share, what it was in the stretch before, and its parts."""
    now, old = _spent_by_category(me, r.start, r.end), _spent_by_category(me, r.before[0].start, r.before[-1].end)
    first = me.value(f"SELECT min(t.date) FROM tx t WHERE {LIVE}", {"today": me.today.isoformat()})
    fair = first and first <= (r.before[0].start + timedelta(days=5)).isoformat()  # nothing to compare with before the first entries
    cats = C.list_categories(me, "expense")
    kids: dict[int, list] = {}
    for c in cats:
        if c["parent_id"]:
            kids.setdefault(c["parent_id"], []).append(c)
    out = []
    for c in [c for c in cats if not c["depth"]] + [None]:
        family = [c["id"], *(k["id"] for k in kids.get(c["id"], []))] if c else [None]
        n, was = sum(now.get(i, 0) for i in family), sum(old.get(i, 0) for i in family)
        if n or was:
            parts = [{"cat": k, "amount": now[k["id"]]} for k in kids.get(c["id"], []) if now.get(k["id"])] if c else []
            if parts and now.get(c["id"]):
                parts.append({"cat": {**c, "name": f"{c['name']}, no further"}, "amount": now[c["id"]]})
            out.append({"cat": c, "amount": n, "before": was, "change": round((n - was) * 100 / was) if fair and was > 0 else None, "parts": sorted(parts, key=lambda x: -x["amount"])})
    total = sum(x["amount"] for x in out if x["amount"] > 0)
    for x in out:
        x["share"] = x["amount"] * 100 / total if total and x["amount"] > 0 else 0
    return sorted(out, key=lambda x: -x["amount"])


def running(me: Scope, p: Period) -> dict:
    """Spending adding up through the month: this one, the one before, and the average of the three before."""
    periods = [p.shift(-k) for k in (0, 1, 2, 3)]
    first = me.value(f"SELECT min(t.date) FROM tx t WHERE {LIVE} AND t.kind = 'expense'", {"today": me.today.isoformat()})
    per_day = {r[0]: r[1] for r in me.rows(f"SELECT t.date, sum(t.amount) FROM tx t WHERE {LIVE} AND t.kind = 'expense' AND t.date BETWEEN :a AND :b GROUP BY 1",
                                           _args(me, periods[-1].start, p.end))}

    def line(q: Period, days: int) -> list[int]:
        out, n = [], 0
        for i in range(days):
            d = q.start + timedelta(days=i)
            n += per_day.get(d.isoformat(), 0) if d <= q.end else 0  # a shorter month stays flat at its end
            out.append(n)
        return out
    this = line(p, p.day_number(me.today))
    old = [q for q in periods[1:] if first and q.end.isoformat() >= first]
    lines = [line(q, p.days) for q in old]
    return {"p": p, "this": this, "last": lines[0] if lines else [], "usual": [sum(x) // len(lines) for x in zip(*lines)] if len(lines) > 1 else [], "days": p.days}


def over_time(me: Scope, periods: list[Period], category_id: int | None) -> list[int]:
    ids = C.family(me, category_id) if category_id else []
    only = f"s.category_id IN ({','.join(map(str, ids))})" if ids else "s.category_id IS NULL"
    got = _by_period(me, periods, f"""SELECT t.date, 0, sum(s.amount) FROM tx t JOIN tx_split s ON s.tx_id = t.id
                                      WHERE {LIVE} AND t.kind = 'expense' AND {only} AND t.date BETWEEN :a AND :b GROUP BY 1""")
    return [got[p.key].get(0, 0) for p in periods]


def sources(me: Scope, r: Range) -> list[dict]:
    """Where the income came from: by category, or by name when it has none."""
    return [dict(x) for x in me.rows(f"""SELECT coalesce(c.name, p.name, 'other income') AS name, sum(s.amount) AS amount FROM tx t JOIN tx_split s ON s.tx_id = t.id
        LEFT JOIN category c ON c.id = s.category_id LEFT JOIN payee p ON p.id = t.payee_id WHERE {LIVE} AND t.kind = 'income' AND t.date BETWEEN :a AND :b
        GROUP BY 1 HAVING sum(s.amount) > 0 ORDER BY 2 DESC""", _args(me, r.start, r.end))]


def rivers(incomes: list[dict], cats: list[dict], most: int = 7) -> dict | None:
    """Income on the left, where it went on the right: heights in percent, for the flow chart."""
    left = [{"name": x["name"], "amount": x["amount"], "url": None} for x in incomes]
    right = [{"name": x["cat"]["name"] if x["cat"] else "no category", "amount": x["amount"], "id": x["cat"]["id"] if x["cat"] else None} for x in cats if x["amount"] > 0]
    if not left or not right:
        return None
    if len(right) > most:
        right = right[:most - 1] + [{"name": "everything else", "amount": sum(x["amount"] for x in right[most - 1:]), "id": None}]
    came, went = sum(x["amount"] for x in left), sum(x["amount"] for x in right)
    if came > went:
        right.append({"name": "kept", "amount": came - went, "id": None, "kept": True})
    elif went > came:
        left.append({"name": "from savings", "amount": went - came, "url": None, "kept": True})
    total = max(came, went)

    def place(items):
        room = 100 - 2.5 * (len(items) - 1)
        y = 0.0
        for x in items:
            x["y"], x["h"] = y, x["amount"] * room / total
            y += x["h"] + 2.5
        # names keep their distance even when the bars are thin
        at = -11.0
        for x in items:
            x["at"] = at = max(at + 11, x["y"] + x["h"] / 2, 4)
        at = 105.0
        for x in reversed(items):
            x["at"] = at = min(at - 11, x["at"])
    place(left)
    place(right)
    # ribbons: every source gives each target its share, in order
    links, given = [], {i: 0.0 for i in range(len(left))}
    for b in right:
        taken = 0.0
        for i, a in enumerate(left):
            part = a["amount"] * b["amount"] / total
            ha, hb = a["h"] * b["amount"] / total, b["h"] * a["amount"] / total
            y1, y2 = a["y"] + given[i], b["y"] + taken
            links.append({"d": f"M0 {y1:.2f}C50 {y1:.2f} 50 {y2:.2f} 100 {y2:.2f}V{y2 + hb:.2f}C50 {y2 + hb:.2f} 50 {y1 + ha:.2f} 0 {y1 + ha:.2f}Z", "kept": b.get("kept"),
                          "from": a["name"], "to": b["name"], "amount": round(part)})
            given[i] += ha
            taken += hb
    return {"left": left, "right": right, "links": links, "total": total}


def worth(me: Scope, periods: list[Period]) -> list[dict]:
    """What's owned and owed at the end of each month (today, for the current one)."""
    plans = I.list_plans(me)
    first = min([a["opening_date"] for a in W.list_accounts(me, archived=True)], default="9999")
    periods = [p for p in periods if min(p.end, me.today).isoformat() >= first and p.start <= me.today]
    every = W.on_days(me, [min(p.end, me.today) for p in periods])
    out = []
    for p in periods:
        day = min(p.end, me.today)
        accounts = [a for a in every[day] if a["in_net_worth"]]
        iso = day.isoformat()
        debt = 0
        for d in plans:
            # "payment 15 of 48" means the first 14 were still owed further back
            first_pay = date.fromisoformat(d["anchor_date"])
            older = [clamp(*add_months(first_pay.year, first_pay.month, -k), first_pay.day).isoformat() for k in range(d["first_number"] - 1, 0, -1)]
            if min(d["created_at"][:10], *older[:1], d["anchor_date"]) <= iso or day == me.today:
                # by then: all of it, or what a part payment left (one ticked off as paid leaves nothing, even if it cost less)
                lefts = [x["amount"] if (x["paid_on"] or "9999") > iso else x["amount"] - x["paid"] if x["status"] == "due" else 0
                         for x in d["payments"] if x["status"] in ("due", "paid")]
                lefts = [d["payments"][-1]["amount"] for o in older if o > iso] + lefts
                debt += I.principal([n for n in lefts if n > 0], d["interest_bp"])
        own = sum(a["balance"] for a in accounts if a["balance"] > 0)
        owe = debt - sum(a["balance"] for a in accounts if a["balance"] < 0)
        out.append({"p": p, "own": own, "owe": owe, "net": own - owe})
    return out


def top(me: Scope, r: Range, what: str) -> list[dict]:
    """The eight payees or tags that cost the most."""
    join, key = (("JOIN payee x ON x.id = t.payee_id", "x.id"), ("JOIN tx_tag g ON g.tx_id = t.id JOIN tag x ON x.id = g.tag_id", "x.id"))[what == "tag"]
    return [dict(x) for x in me.rows(f"""SELECT {key} AS id, x.name, sum(t.amount) AS amount, count(*) AS n FROM tx t {join}
        WHERE {LIVE} AND t.kind = 'expense' AND t.date BETWEEN :a AND :b GROUP BY 1 HAVING sum(t.amount) > 0 ORDER BY 3 DESC LIMIT 8""", _args(me, r.start, r.end))]


# ---------------------------------------------------------------- reviews
def review(me: Scope, p: Period) -> dict:
    """One month, looked back at."""
    from . import goals
    month, before = flow(me, [p])[0], flow(me, [p.shift(-1)])[0]
    r = Range("1", [p], [p.shift(-1)])
    cats = categories(me, r)
    changes = sorted((c for c in cats if c["before"] or c["amount"]), key=lambda c: -abs(c["amount"] - c["before"]))
    per_day = [(x[0], x[1]) for x in me.rows(f"SELECT t.date, sum(t.amount) FROM tx t WHERE {LIVE} AND t.kind = 'expense' AND t.occurrence_id IS NULL AND t.planned = 0 AND t.date BETWEEN :a AND :b GROUP BY 1",
                                             _args(me, p.start, p.end))]
    days = p.day_number(me.today)
    biggest = me.row(f"""SELECT t.*, x.name FROM tx t LEFT JOIN payee x ON x.id = t.payee_id WHERE {LIVE} AND t.kind = 'expense' AND t.occurrence_id IS NULL AND t.planned = 0
                         AND t.date BETWEEN :a AND :b ORDER BY t.amount DESC LIMIT 1""", _args(me, p.start, p.end))
    aside = me.value("""SELECT coalesce(sum(e.amount), 0) FROM goal_entry e JOIN goal g ON g.id = e.goal_id LEFT JOIN tx t ON t.id = e.tx_id
                        WHERE g.user_id = :me AND t.deleted_at IS NULL AND e.amount > 0 AND e.date BETWEEN :a AND :b""", {"a": p.start.isoformat(), "b": p.end.isoformat()})
    out = {"p": p, "month": month, "before": before, "cats": cats[:5], "change": changes[0] if changes and before["out"] else None, "quiet": days - len({d for d, n in per_day if n > 0}),
           "biggest": biggest, "aside": aside, "goals": goals.list_goals(me)[:3], "top": top(me, r, "payee")[:3], "over": days >= p.days}
    out["tip"] = _suggestion(me, out)
    return out


def _suggestion(me: Scope, r: dict) -> str:
    """One, gentle."""
    from . import budgets as B
    over = [b for b in B.overview(me, r["p"]) if b["left"] < 0 and b["cat"]]
    if over:
        b = min(over, key=lambda b: b["left"])
        return f"{b['cat']['name']} went {me.show(-b['left'])} over its budget. Maybe the limit is too low?"
    if r["month"]["in"] and r["month"]["kept"] > 0 and not r["aside"]:
        return f"you kept {me.show(r['month']['kept'])}. You could save some of it for a goal."
    if r["month"]["in"] and r["month"]["kept"] < 0:
        return "more went out than came in. A look at the subscriptions could be a gentle start."
    return "nothing to change. That was a tidy month ✧"


def year(me: Scope, y: int) -> dict:
    now = me.period()
    periods = [p for p in (Period(f"{y}-{m:02d}", me.start_day) for m in range(1, 13)) if p.key <= now.key]
    if not periods:
        raise Problem("that year hasn't started yet.")
    months = flow(me, periods)
    r = Range("year", periods, [p.shift(-12) for p in periods])
    lived = [m for m in months if m["in"] or m["out"]]
    return {"y": y, "months": months, "in": sum(m["in"] for m in months), "out": sum(m["out"] for m in months), "kept": sum(m["kept"] for m in months), "cats": categories(me, r)[:6],
            "top": top(me, r, "payee")[:5], "best": max(lived, key=lambda m: m["kept"], default=None), "dearest": max(lived, key=lambda m: m["out"], default=None),
            "typical": int(median(m["out"] for m in lived)) if lived else 0, "n": len(lived)}
