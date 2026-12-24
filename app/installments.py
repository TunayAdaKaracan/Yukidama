"""Paying monthly: installment plans and loans.

Both are schedules with a known number of payments, so ticking, autopay, budgets and "this month" work as for any bill.
Each payment is spending in its own month; what's left to pay is a debt from the first day."""
from datetime import date

from . import schedules as S
from .errors import Problem
from .money import split_evenly
from .periods import Period, add_months, clamp, parse_date, repeats
from .scope import Missing, Scope

KINDS = ("installment", "loan")


def rate_bp(text) -> int | None:
    """'4,5' (percent a year) → 450"""
    text = (text or "").strip().rstrip("%").strip().replace(",", ".")
    if not text:
        return None
    try:
        n = round(float(text) * 100)
    except (ValueError, OverflowError):
        n = -1
    if not 0 <= n <= 20_000:
        raise Problem("the interest is a yearly percentage, like 4,5.")
    return n


def _int(text, what: str, low: int, high: int) -> int:
    text = str(text or "").strip()
    if not text.isdigit() or not low <= int(text) <= high:
        raise Problem(f"{what}: a number from {low} to {high}.")
    return int(text)


def plan(me: Scope, form) -> dict:
    """What a filled-in form would become. Used by the preview and by create(), so they can't disagree."""
    kind = form.get("kind") if form.get("kind") in KINDS else "installment"
    count = _int(form.get("count"), "how many payments", 2, 480)
    number = _int(form.get("number") or "1", "the next payment's number", 1, count)
    if (form.get("mode") or "total") == "total":
        amounts = split_evenly(me.parse(form.get("amount")), count)
        if not amounts[-1]:
            raise Problem("that's too little to share out over so many payments.")
    else:
        amounts = [me.parse(form.get("amount"))] * count
    total = sum(amounts)
    price = me.parse(form["price"]) if (form.get("price") or "").strip() else None
    first = parse_date(form.get("next_date") or me.today.isoformat(), "the next payment's date")
    if first < me.period().start:
        raise Problem("start with the next payment you still have to make. Earlier ones aren't needed.")
    pays = [{"n": n, "date": clamp(*add_months(first.year, first.month, n - number), first.day), "amount": amounts[n - 1]} for n in range(number, count + 1)]
    if pays[-1]["date"].year > 2100:
        raise Problem("that ends too far away.")
    return {"kind": kind, "count": count, "number": number, "total": total, "before": sum(amounts[:number - 1]), "price": price, "extra": total - price if price is not None else None,
            "payments": pays, "first": first, "rate": rate_bp(form.get("rate")) if kind == "loan" else None}


def preview(me: Scope, form, limit: int = 12) -> dict:
    """The plan, and what each month already has to carry before and after it."""
    got = plan(me, form)
    months: dict[str, dict] = {}
    for x in got["payments"]:
        p = Period.of(x["date"], me.start_day)
        if p.key not in months:
            if len(months) >= limit:
                break
            months[p.key] = {"p": p, "before": S.fixed_costs(me, p), "add": 0, "numbers": []}
        months[p.key]["add"] += x["amount"]
        months[p.key]["numbers"].append(x["n"])
    return {**got, "months": list(months.values()), "more": len(got["payments"]) - sum(len(m["numbers"]) for m in months.values())}


def _details(me: Scope, form) -> dict:
    name = (form.get("name") or "").strip()[:80]
    if not name:
        raise Problem("give it a name.")
    acc = me.pick("account", form.get("account_id"))
    if acc["archived_at"]:
        raise Problem("that account is put away. Bring it back first.")
    cat = me.pick("category", form.get("category_id"), required=False)
    if cat and cat["kind"] != "expense":
        raise Problem(f"“{cat['name']}” is for income.")
    return {"name": name, "account_id": acc["id"], "category_id": cat["id"] if cat else None, "autopay": int(form.get("autopay") == "1"),
            "notes": (form.get("notes") or "").strip()[:1000]}


def create(me: Scope, form) -> int:
    v, p = _details(me, form), plan(me, form)
    pays = p["payments"]
    id_ = me.insert("schedule", **v, kind=p["kind"], unit="month", anchor_date=p["first"].isoformat(), from_date=p["first"].isoformat(),
                    ends_on=pays[-1]["date"].isoformat(), total_count=p["count"], first_number=p["number"], cash_price=p["price"], interest_bp=p["rate"],
                    paid_before=p["before"])
    prev = None
    for x in pays:  # a price from each payment where the amount changes (the last ones are a cent less, say)
        if x["amount"] != prev:
            me.conn.execute("INSERT INTO schedule_price VALUES (?,?,?)", (id_, x["date"].isoformat(), x["amount"]))
        prev = x["amount"]
    S.sync(me, force=True)
    return id_


def one(me: Scope, id_):
    s = me.one("schedule", id_)
    if s["kind"] not in KINDS:
        raise Missing()
    return s


def update(me: Scope, id_: int, form) -> None:
    """The amounts and dates are the contract; only what's around them changes. (One payment can be changed on its own.)"""
    s = one(me, id_)
    me.update("schedule", id_, **_details(me, form), interest_bp=rate_bp(form.get("rate")) if s["kind"] == "loan" else None)


def describe(me: Scope, s) -> dict:
    prices = S._prices(me, s["id"])
    rows = {r["original_due"]: r for r in me.rows(
        """SELECT o.*, coalesce((SELECT sum(t.amount) FROM tx t WHERE t.occurrence_id = o.id AND t.deleted_at IS NULL), 0) AS paid,
             (SELECT max(t.date) FROM tx t WHERE t.occurrence_id = o.id AND t.deleted_at IS NULL) AS paid_on
           FROM occurrence o WHERE o.user_id = :me AND o.schedule_id = :id""", {"id": s["id"]})}
    anchor = date.fromisoformat(s["anchor_date"])
    pays, today = [], me.today.isoformat()
    for i, d in enumerate(repeats(anchor, 1, "month", anchor, date.fromisoformat(s["ends_on"]))):
        iso = d.isoformat()
        o = rows.get(iso)
        amount = o["amount"] if o else S.price_on(prices, iso)
        status = o["status"] if o else ("gone" if s["cancelled_at"] else "due")
        paid = o["paid"] if o else 0
        due_on = o["due_on"] if o else iso
        pays.append({"n": s["first_number"] + i, "id": o["id"] if o else None, "due_on": due_on, "amount": amount, "paid": paid, "status": status,
                     "paid_on": o["paid_on"] if o else None, "left": max(0, amount - paid) if status == "due" else 0, "late": status == "due" and due_on < today})
    open_ = [x for x in pays if x["status"] == "due"]
    left = sum(x["left"] for x in open_)
    before = s["paid_before"] if s["paid_before"] is not None else (s["first_number"] - 1) * (pays[-1]["amount"] if pays else 0)
    total = sum(x["amount"] for x in pays) + before
    live = not s["cancelled_at"] and bool(open_)
    return {**dict(s), "payments": pays, "left": left, "n_left": len(open_), "done": s["first_number"] - 1 + sum(x["status"] == "paid" for x in pays),
            "next": open_[0] if open_ else None, "ends": open_[-1]["due_on"] if open_ else None, "total": total, "live": live,
            "extra": total - s["cash_price"] if s["cash_price"] is not None else None, "monthly": open_[-1]["amount"] if open_ else 0,
            "owed": principal([x["left"] for x in open_], s["interest_bp"]) if s["kind"] == "loan" else left}


def principal(lefts: list[int], bp: int | None) -> int:
    """What's owed today: with an interest rate, the payments to come without the interest that hasn't built up yet."""
    if not bp:
        return sum(lefts)
    i = bp / 10_000 / 12
    return round(sum(a / (1 + i) ** (k + 1) for k, a in enumerate(lefts)))


def list_plans(me: Scope) -> list[dict]:
    rows = me.rows("""SELECT s.*, a.name AS account_name, a.kind AS account_kind, c.name AS cat, c.icon, c.color FROM schedule s
                      JOIN account a ON a.id = s.account_id LEFT JOIN category c ON c.id = s.category_id
                      WHERE s.user_id = :me AND s.kind IN ('installment','loan') ORDER BY s.ends_on, s.name COLLATE NOCASE""")
    return [describe(me, r) for r in rows]


def debt(plans: list[dict]) -> int:
    return sum(p["owed"] for p in plans)


def on_card(plans: list[dict], account_id: int) -> int:
    return sum(p["left"] for p in plans if p["account_id"] == account_id)


def close(me: Scope, id_: int, amount: int, refund: bool = False) -> int | None:
    """Pay the rest off at once, or give the thing back (the amount is then money returned). Nothing is due after it."""
    s = one(me, id_)
    d = describe(me, s)
    if not d["live"]:
        raise Problem("there's nothing left to pay on that one.")
    from . import transactions as T
    tx_id = None
    if amount:
        tx_id = T.save(me, {"kind": "expense", "amount": me.plain(amount), "main_currency": True, "date": me.today.isoformat(), "account_id": s["account_id"], "payee": s["name"],
                            "category_id": s["category_id"], "note": "given back" if refund else "paid off early", "refund": "1" if refund else ""})
        me.update("tx", tx_id, planned=1)  # money for the plan, only earlier: not everyday spending
    for x in d["payments"]:
        if x["status"] == "due" and x["id"]:
            if x["paid"]:
                me.update("occurrence", x["id"], amount=x["paid"], status="paid")
            else:
                me.delete("occurrence", x["id"])
    me.update("schedule", id_, cancelled_at=me.today.isoformat())
    return tx_id


def spoken_for(me: Scope, plans: list[dict], n: int = 12) -> list[dict]:
    """How much of each coming month is already taken: installments and loans, and everything else that's fixed."""
    out = []
    for k in range(n):
        p = me.period().shift(k)
        a, b = p.start.isoformat(), p.end.isoformat()
        mine = sum(x["left"] + x["paid"] for d in plans for x in d["payments"] if x["status"] in ("due", "paid") and a <= x["due_on"] <= b)
        ends = [d["name"] for d in plans if d["ends"] and a <= d["ends"] <= b]
        out.append({"p": p, "plans": mine, "other": max(0, S.fixed_costs(me, p) - mine), "ends": ends})
    return out
