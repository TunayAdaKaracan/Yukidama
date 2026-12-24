"""Monthly limits per category (or for the whole month), with pace, upcoming bills and optional rollover.

A budget row covers a stretch of months. Changing an amount closes the old row and starts a new one, so past months keep
the limit they had."""
from statistics import median

from . import categories as C
from . import schedules as S
from .errors import Problem
from .periods import Period
from .scope import Scope

ROLLOVER = {0: "start again from zero", 1: "add what was left over", 2: "add what was left, or take off what was overspent"}
LOOK_BACK = 24  # months of rollover to follow


def _spent(me: Scope, p: Period) -> dict:
    """{category id or None: spent in this month}"""
    return {r[0]: r[1] for r in me.rows(
        """SELECT s.category_id, sum(s.amount) FROM tx t JOIN tx_split s ON s.tx_id = t.id WHERE t.user_id = :me AND t.deleted_at IS NULL
           AND t.kind = 'expense' AND t.date BETWEEN :a AND :b GROUP BY s.category_id""", {"a": p.start.isoformat(), "b": p.end.isoformat()})}


def _rows(me: Scope):
    return me.rows("SELECT * FROM budget WHERE user_id = :me ORDER BY from_month")


def _in_force(rows, category_id, month: str):
    return next((b for b in rows if b["category_id"] == category_id and b["from_month"] <= month and (not b["to_month"] or b["to_month"] >= month)), None)


def _overrides(me: Scope) -> dict:
    return {(r["budget_id"], r["month"]): r["amount"] for r in me.rows(
        "SELECT o.* FROM budget_override o JOIN budget b ON b.id = o.budget_id WHERE b.user_id = :me")}


def overview(me: Scope, p: Period) -> list[dict]:
    """Every budget of a month, whole-month budget first."""
    rows, special = _rows(me), _overrides(me)
    cats = {c["id"]: c for c in C.list_categories(me, "expense")}
    kids: dict[int, list[int]] = {}
    for c in cats.values():
        if c["parent_id"]:
            kids.setdefault(c["parent_id"], []).append(c["id"])
    cache: dict[str, dict] = {}

    def spent(cat, month: Period) -> int:
        if month.key not in cache:
            cache[month.key] = _spent(me, month)
        got = cache[month.key]
        return sum(got.values()) if cat is None else sum(got.get(i, 0) for i in [cat, *kids.get(cat, [])])

    upcoming: dict = {}
    now = me.period()
    if p.key >= now.key:
        for o in S.month(me, p)["all"]:
            if o["status"] == "due" and o["kind"] in S.SPENDING:
                upcoming[o["category_id"]] = upcoming.get(o["category_id"], 0) + o["left"]
    day = p.day_number(me.today)
    out = []
    for b in rows:
        if _in_force([b], b["category_id"], p.key) is None:
            continue
        cat = b["category_id"]
        limit = special.get((b["id"], p.key), b["amount"])
        # what earlier months hand on
        carry, month = 0, p.shift(-LOOK_BACK)
        while month.key < p.key:
            old = _in_force(rows, cat, month.key)
            if old and old["rollover"]:
                left = special.get((old["id"], month.key), old["amount"]) + carry - spent(cat, month)
                carry = left if left > 0 or old["rollover"] == 2 else 0
            else:
                carry = 0
            month = month.shift(1)
        total = limit + carry
        used = spent(cat, p)
        soon = sum(upcoming.values()) if cat is None else sum(upcoming.get(i, 0) for i in [cat, *kids.get(cat, [])])
        left = total - used
        pct = max(0, used * 100 / total) if total > 0 else (100 if used > 0 else 0)
        out.append({**dict(b), "cat": cats.get(cat), "limit": limit, "carry": carry, "total": total, "spent": used, "left": left, "soon": soon,
                    "pct": pct, "soon_pct": min(max(0, soon * 100 / total), 100 - min(pct, 100)) if total > 0 else 0,
                    "pace": day * 100 / p.days, "special": (b["id"], p.key) in special,
                    "state": "over" if left < 0 else "close" if pct >= 80 else "fine",
                    "per_day": max(0, left - soon) // max(1, p.days - day + 1) if p.key == now.key else None})
    out.sort(key=lambda b: (b["category_id"] is not None, b["cat"]["sort"] if b["cat"] else 0, b["cat"]["name"].lower() if b["cat"] else ""))
    return out


def summary(me: Scope, p: Period, items: list[dict]) -> dict:
    """Totals of the category budgets. A subcategory inside a budgeted parent isn't counted twice."""
    have = {b["category_id"] for b in items}
    top = [b for b in items if b["cat"] and b["cat"]["parent_id"] not in have]
    got = _spent(me, p)
    names = {c["id"]: c for c in C.list_categories(me, "expense")}
    loose = [{"cat": names.get(c), "spent": n} for c, n in got.items()
             if n and c not in have and (c is None or names[c]["parent_id"] not in have)]
    return {"limit": sum(b["total"] for b in top), "spent": sum(b["spent"] for b in top),
            "loose": sorted(loose, key=lambda x: -x["spent"])}


def save(me: Scope, category_id, amount: int, rollover: int, p: Period, only_this: bool = False) -> None:
    cat = me.pick("category", category_id, required=False)
    if cat and cat["kind"] != "expense":
        raise Problem("budgets are for spending.")
    if rollover not in ROLLOVER:
        raise Problem("pick what happens with money that's left.")
    cid = cat["id"] if cat else None
    b = _in_force(_rows(me), cid, p.key)
    if only_this:
        if not b:
            raise Problem("make the budget first, then you can change one month.")
        me.conn.execute("INSERT INTO budget_override VALUES (?,?,?) ON CONFLICT DO UPDATE SET amount = excluded.amount", (b["id"], p.key, amount))
        return
    if b and b["from_month"] == p.key:
        me.update("budget", b["id"], amount=amount, rollover=rollover)
        me.conn.execute("DELETE FROM budget_override WHERE budget_id = ? AND month = ?", (b["id"], p.key))
        return
    # a budget that starts later would overlap: the new one runs until then
    later = next((x["from_month"] for x in _rows(me) if x["category_id"] == cid and x["from_month"] > p.key), None)
    until = Period(later, me.start_day).shift(-1).key if later else None
    if b:
        until = b["to_month"] or until
        me.update("budget", b["id"], to_month=p.shift(-1).key)
        me.conn.execute("DELETE FROM budget_override WHERE budget_id = ? AND month >= ?", (b["id"], p.key))
    me.insert("budget", category_id=cid, amount=amount, rollover=rollover, from_month=p.key, to_month=until)


def remove(me: Scope, id_: int, p: Period) -> None:
    """Stops from this month on. Months before keep it."""
    b = me.one("budget", id_)
    if b["from_month"] >= p.key:
        me.delete("budget", id_)
    else:
        me.update("budget", id_, to_month=p.shift(-1).key)
        me.conn.execute("DELETE FROM budget_override WHERE budget_id = ? AND month >= ?", (id_, p.key))


def move(me: Scope, from_id: int, to_id: int, amount: int, p: Period) -> None:
    """Take from one shelf, put on another, for this month only."""
    a, b = me.one("budget", from_id), me.one("budget", to_id)
    if a["id"] == b["id"]:
        raise Problem("pick two different budgets.")
    special = _overrides(me)
    for row in (a, b):
        if _in_force([row], row["category_id"], p.key) is None:
            raise Problem("that budget doesn't cover this month.")
    have = special.get((a["id"], p.key), a["amount"])
    if amount > have:
        raise Problem(f"there's only {me.show(have)} in that budget.")
    for row, n in ((a, have - amount), (b, special.get((b["id"], p.key), b["amount"]) + amount)):
        me.conn.execute("INSERT INTO budget_override VALUES (?,?,?) ON CONFLICT DO UPDATE SET amount = excluded.amount", (row["id"], p.key, n))


def suggestions(me: Scope, p: Period) -> list[dict]:
    """For categories without a budget: a typical month out of the last three, rounded up to the next 5."""
    have = {b["category_id"] for b in _rows(me) if _in_force([b], b["category_id"], p.key)}
    first = me.value("SELECT min(date) FROM tx WHERE user_id = :me AND deleted_at IS NULL AND kind = 'expense'")
    months = [m for m in (p.shift(-1), p.shift(-2), p.shift(-3)) if first and m.end.isoformat() >= first]
    if not months:
        return []
    from .money import decimals
    step = 5 * 10 ** decimals(me.currency)
    got = [_spent(me, m) for m in months]
    out = []
    for c in C.list_categories(me, "expense"):
        if c["id"] in have or c["depth"]:
            continue
        typical = median(sum(g.get(i, 0) for i in C.family(me, c["id"])) for g in got)
        if typical > 0:
            out.append({"cat": c, "amount": int(-(-typical // step) * step), "months": len(months)})
    return sorted(out, key=lambda x: -x["amount"])


def split_503020(me: Scope, p: Period) -> dict | None:
    """Needs / wants / what's kept, as shares of this month's income (received and still expected)."""
    from .transactions import month_totals
    income = month_totals(me, p)["received"] + sum(o["left"] for o in S.month(me, p)["income"])
    if income <= 0:
        return None
    types = {c["id"]: c["type"] for c in C.list_categories(me, "expense")}
    got = {"need": 0, "want": 0, "saving": 0, None: 0}
    for cat, n in _spent(me, p).items():
        got[types.get(cat)] += n
    kept = income - got["need"] - got["want"] - got[None]
    return {"income": income, "rows": [("needs", got["need"], 50, "ice"), ("wants", got["want"], 30, "pink"), ("kept or saved", kept, 20, "mint")],
            "unsorted": got[None]}
