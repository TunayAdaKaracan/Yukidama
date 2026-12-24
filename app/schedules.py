"""Everything that repeats: bills, subscriptions, income and planned transfers.

A `schedule` is the rule ("rent, monthly from the 1st"). An `occurrence` is one due payment ("rent, March"). Occurrences
are made up to the end of next month; months further ahead are only worked out for looking at. The UNIQUE on
(schedule, original date) means making them twice is harmless."""
import re
from datetime import date, timedelta

from . import categories as C
from .errors import Problem
from .periods import Period, every_text, off_weekend, parse_date, per_year, repeats
from .scope import Missing, Scope, fold

KINDS = {"bill": "bill", "subscription": "subscription", "income": "income", "transfer": "transfer"}  # the ones with the common form
KIND_ICONS = {"bill": "bolt", "subscription": "repeat", "income": "coin", "transfer": "move", "installment": "steps", "loan": "bank", "card": "card"}
SPENDING = ("bill", "subscription", "installment", "loan")  # paying one of these is an expense; a card's bill is a transfer
UNITS = ("day", "week", "month", "year")


# ---------------------------------------------------------------- making the due payments
def _horizon(me: Scope) -> date:
    return me.period().shift(1).end


def _prices(me: Scope, id_: int) -> list[tuple[str, int]]:
    """What it costs from which day on, in the main currency (at today's rate, when its price is in another one)."""
    own, currency = own_prices(me, id_)
    return [(d, max(1, me.convert(a, currency, day=me.today))) for d, a in own] if currency else own


def own_prices(me: Scope, id_: int) -> tuple[list[tuple[str, int]], str | None]:
    """The same as typed, and the currency they're in (None = the main one)."""
    return ([tuple(r) for r in me.conn.execute("SELECT from_date, amount FROM schedule_price WHERE schedule_id = ? ORDER BY from_date", (id_,))],
            me.value("SELECT currency FROM schedule WHERE user_id = :me AND id = :id", {"id": id_}))


def price_on(prices: list[tuple[str, int]], day: str) -> int:
    past = [a for d, a in prices if d <= day]
    return past[-1] if past else prices[0][1]


def dates(s, start: date, end: date) -> list[date]:
    """The original due dates of a schedule between two days, respecting its start, end, pause and cancellation."""
    start = max(start, date.fromisoformat(s["from_date"]))
    if s["ends_on"]:
        end = min(end, date.fromisoformat(s["ends_on"]))
    for stop in (s["cancelled_at"], s["paused_at"]):  # from that day on, nothing
        if stop:
            end = min(end, date.fromisoformat(stop) - timedelta(days=1))
    return repeats(date.fromisoformat(s["anchor_date"]), s["every_n"], s["unit"], start, end)


def make_due(me: Scope, s, until: date | None = None) -> None:
    prices = _prices(me, s["id"])
    for d in dates(s, date(1990, 1, 1), max(until or _horizon(me), _horizon(me))):
        iso = d.isoformat()
        me.conn.execute("""INSERT OR IGNORE INTO occurrence(user_id, schedule_id, original_due, due_on, amount) VALUES (?,?,?,?,?)""",
                        (me.uid, s["id"], iso, off_weekend(d, s["shift"]).isoformat(), price_on(prices, iso)))


def sync(me: Scope, force: bool = False) -> None:
    """Bring this person's payments up to date: once per day of theirs, or when something changed. Catches up on any
    days the server was off."""
    from . import cards, goals
    cards.refresh(me)
    today = me.today.isoformat()
    if not force and me.conn.execute("SELECT synced_on FROM user WHERE id = ?", (me.uid,)).fetchone()[0] == today:
        return
    for s in me.rows("SELECT * FROM schedule WHERE user_id = :me AND cancelled_at IS NULL AND paused_at IS NULL AND kind != 'card'"):
        make_due(me, s)
        if s["currency"]:  # follow the rate until it's paid
            prices = _prices(me, s["id"])
            for o in me.rows("SELECT id, original_due FROM occurrence WHERE user_id = :me AND schedule_id = :s AND status = 'due' AND edited = 0", {"s": s["id"]}):
                me.update("occurrence", o["id"], amount=price_on(prices, o["original_due"]))
    for o in me.rows("""SELECT o.id FROM occurrence o JOIN schedule s ON s.id = o.schedule_id
                        WHERE o.user_id = :me AND o.status = 'due' AND s.autopay = 1 AND o.due_on <= :today ORDER BY o.due_on""", {"today": today}):
        pay(me, o["id"], on=None)
    goals.sync(me)
    me.conn.execute("UPDATE user SET synced_on = ? WHERE id = ?", (today, me.uid))


def ahead(me: Scope, until: date) -> None:
    """Rows for payments further ahead than usual, up to a day: one that was paid weeks early can be ticked off then."""
    if until > _horizon(me):
        for s in me.rows("SELECT * FROM schedule WHERE user_id = :me AND cancelled_at IS NULL AND paused_at IS NULL AND kind != 'card'"):
            make_due(me, s, until)


# ---------------------------------------------------------------- the rules
def _values(me: Scope, form) -> dict:
    kind = form.get("kind")
    if kind not in KINDS:
        raise Problem("pick what kind of payment it is.")
    name = (form.get("name") or "").strip()[:80]
    if not name:
        raise Problem("give it a name.")
    acc = me.pick("account", form.get("account_id"))
    to = me.pick("account", form.get("to_account_id")) if kind == "transfer" else None
    if to and to["id"] == acc["id"]:
        raise Problem("a transfer needs two different accounts.")
    if acc["archived_at"] or (to and to["archived_at"]):
        raise Problem("that account is put away. Bring it back first.")
    cat = me.pick("category", form.get("category_id"), required=False) if kind != "transfer" else None
    if cat and cat["kind"] != ("income" if kind == "income" else "expense"):
        raise Problem(f"“{cat['name']}” doesn't fit here.")
    try:
        every = int(form.get("every_n") or 1)
    except ValueError:
        every = 0
    unit = form.get("unit") or "month"
    if unit not in UNITS or not 1 <= every <= 100:
        raise Problem("how often does it repeat?")
    url = (form.get("url") or "").strip()[:500]
    if url and not url.lower().startswith(("https://", "http://")):
        raise Problem("the link must start with https://.")
    ends = parse_date(form.get("ends_on"), "the last date").isoformat() if form.get("ends_on") else None
    trial = parse_date(form.get("trial_ends_on"), "the trial's end").isoformat() if form.get("trial_ends_on") else None
    rating = form.get("rating")
    currency = form.get("currency") if form.get("currency") not in ("", None, me.currency) else None
    if currency:
        me.convert(100, currency)  # complains when there's no rate for it
    return {"currency": currency, "kind": kind, "name": name, "account_id": acc["id"], "to_account_id": to["id"] if to else None,
            "category_id": cat["id"] if cat else None, "is_estimate": int(form.get("is_estimate") == "1"), "every_n": every, "unit": unit,
            "shift": form.get("shift") if form.get("shift") in ("before", "after") else "none",
            "autopay": int(form.get("autopay") == "1"), "ends_on": ends, "trial_ends_on": trial if kind == "subscription" else None,
            "url": url, "rating": int(rating) if rating in ("1", "2", "3", "4", "5") else None, "bank_name": bank_words(form.get("bank_name")),
            "notes": (form.get("notes") or "").strip()[:1000]}


def bank_words(text) -> str:
    """A bank's name for something, without what changes from row to row (numbers, dates, references): its words."""
    words = re.split(r"[^\w]+", fold(str(text or "")))
    return " ".join(w for w in words if len(w) > 1 and not any(c.isdigit() for c in w))[:120]


def create(me: Scope, form, counted_from: date | None = None) -> int:
    """`counted_from`: a real earlier payment its dates are counted from (a bank file's last one), when the next date
    alone would lose the day, e.g. the 31st after a 28 February."""
    v = _values(me, form)
    amount = me.parse(form.get("amount"), v["currency"])
    first = parse_date(form.get("next_date"), "the next date")
    if v["ends_on"] and v["ends_on"] < first.isoformat():
        raise Problem("it ends before it starts.")
    # a date in the past only counts from this month on: nobody wants two years of "overdue" rent
    start = max(first, me.period().start)
    anchor = counted_from if counted_from and counted_from < first else first
    id_ = me.insert("schedule", **v, anchor_date=anchor.isoformat(), from_date=start.isoformat())
    me.conn.execute("INSERT INTO schedule_price VALUES (?,?,?)", (id_, anchor.isoformat(), amount))
    sync(me, force=True)
    return id_


def next_due(me: Scope, id_: int):
    return me.row("""SELECT * FROM occurrence WHERE user_id = :me AND schedule_id = :id AND status = 'due' AND original_due >= :today
                     ORDER BY original_due LIMIT 1""", {"id": id_, "today": me.today.isoformat()})


def next_date(me: Scope, s) -> date | None:
    """The next original due date from today on, however far away."""
    got = dates(s, me.today, me.today + timedelta(days=366 * 3 if s["unit"] != "year" else 366 * (s["every_n"] + 1)))
    done = {r[0] for r in me.rows("""SELECT original_due FROM occurrence WHERE user_id = :me AND schedule_id = :id AND status != 'due'
                                     AND original_due >= :today""", {"id": s["id"], "today": me.today.isoformat()})}
    return next((d for d in got if d.isoformat() not in done), None)


def rule(me: Scope, id_: int):
    """One of the kinds with the common form. Installments, loans and card bills have their own pages."""
    s = me.one("schedule", id_)
    if s["kind"] not in KINDS:
        raise Missing()
    return s


def update(me: Scope, id_: int, form) -> None:
    """Changes count from the next payment on; what's already paid or overdue stays as it was."""
    s = rule(me, id_)
    v = _values(me, form)
    if v["kind"] != s["kind"] and {v["kind"], s["kind"]} != {"bill", "subscription"}:
        raise Problem("the kind can't change. Cancel this one and make a new one.")
    amount = me.parse(form.get("amount"), v["currency"])
    current = next_date(me, s)
    text = form.get("next_date") or ""
    first = parse_date(text, "the next date") if text else current
    today = me.today.isoformat()
    # the same next date and rhythm keep the original anchor, so "the 31st" stays the 31st
    moved = bool(first and (first != current or v["every_n"] != s["every_n"] or v["unit"] != s["unit"]))
    if moved:
        v.update(anchor_date=first.isoformat(), from_date=max(first, me.period().start).isoformat())
    me.update("schedule", id_, **v)
    # one that was changed by hand stays, unless the days themselves moved (it would show up twice). Moved to a day of
    # this month, the new days stand for this month's: an unpaid one from earlier in it goes too
    p = me.period()
    since = p.start.isoformat() if moved and first <= p.end else today
    me.conn.execute("""DELETE FROM occurrence WHERE schedule_id = ? AND status = 'due' AND (edited = 0 OR ?) AND original_due >= ?
                       AND NOT EXISTS (SELECT 1 FROM tx WHERE occurrence_id = occurrence.id AND deleted_at IS NULL)""", (id_, moved, since))
    if v["currency"] != s["currency"]:  # another currency: the old prices would mean something else
        me.conn.execute("DELETE FROM schedule_price WHERE schedule_id = ?", (id_,))
        me.conn.execute("INSERT INTO schedule_price VALUES (?,?,?)", (id_, v.get("anchor_date") or s["anchor_date"], amount))
    prices, _ = own_prices(me, id_)
    from_day = (first or me.today).isoformat()
    if amount != price_on(prices, max(from_day, prices[-1][0])):
        me.conn.execute("INSERT INTO schedule_price VALUES (?,?,?) ON CONFLICT DO UPDATE SET amount = excluded.amount", (id_, from_day, amount))
        me.conn.execute("DELETE FROM schedule_price WHERE schedule_id = ? AND from_date > ?", (id_, from_day))
    sync(me, force=True)


def _drop_future(me: Scope, id_: int, from_day: str) -> None:
    me.conn.execute("""DELETE FROM occurrence WHERE schedule_id = ? AND status = 'due' AND original_due >= ?
                       AND NOT EXISTS (SELECT 1 FROM tx WHERE occurrence_id = occurrence.id AND deleted_at IS NULL)""", (id_, from_day))


def pause(me: Scope, id_: int, on: bool) -> None:
    rule(me, id_)
    today = me.today.isoformat()
    if on:
        me.update("schedule", id_, paused_at=today)
        _drop_future(me, id_, today)
    else:  # the payments missed while it was paused don't come back
        me.update("schedule", id_, paused_at=None, from_date=today)
        sync(me, force=True)


def cancel(me: Scope, id_: int, on: bool) -> None:
    rule(me, id_)
    today = me.today.isoformat()
    if on:
        me.update("schedule", id_, cancelled_at=today)
        _drop_future(me, id_, today)
    else:
        me.update("schedule", id_, cancelled_at=None, paused_at=None, from_date=today)
        sync(me, force=True)


def delete(me: Scope, id_: int) -> None:
    """The rule and its due payments go; transactions that were paid with it stay."""
    me.one("schedule", id_)
    me.delete("schedule", id_)


def total_spent(me: Scope, id_: int) -> int:
    return me.value("""SELECT coalesce(sum(t.amount), 0) FROM tx t JOIN occurrence o ON o.id = t.occurrence_id
                       WHERE t.user_id = :me AND o.schedule_id = :id AND t.deleted_at IS NULL""", {"id": id_})


def describe(me: Scope, s) -> dict:
    """A schedule with what its card shows."""
    prices, today = _prices(me, s["id"]), me.today.isoformat()
    nxt = next_date(me, s) if not s["cancelled_at"] and not s["paused_at"] else None
    amount = price_on(prices, nxt.isoformat() if nxt else today)
    first_day, first = prices[0]
    own, currency = own_prices(me, s["id"])
    change = round((amount - first) * 100 / first) if len(prices) > 1 and first else 0
    yearly = per_year(amount, s["every_n"], s["unit"])
    ended = bool(s["ends_on"] and s["ends_on"] < today)
    trial_left = (date.fromisoformat(s["trial_ends_on"]) - me.today).days if s["trial_ends_on"] else None
    return {**dict(s), "amount": amount, "yearly": yearly, "monthly": round(yearly / 12), "next": nxt, "change": change, "since": first_day,
            "prices": prices, "own": price_on(own, nxt.isoformat() if nxt else today), "own_prices": own, "every": every_text(s["every_n"], s["unit"]), "live": not (s["cancelled_at"] or s["paused_at"] or ended),
            "ended": ended, "trial_left": trial_left if trial_left is not None and trial_left >= 0 else None}


def list_schedules(me: Scope, *kinds: str) -> list[dict]:
    rows = me.rows("""SELECT s.*, a.name AS account_name, a.kind AS account_kind, c.name AS cat, c.icon, c.color FROM schedule s
                      JOIN account a ON a.id = s.account_id LEFT JOIN category c ON c.id = s.category_id
                      WHERE s.user_id = :me ORDER BY s.name COLLATE NOCASE""")
    return [describe(me, r) for r in rows if r["kind"] in (kinds or KINDS)]


# ---------------------------------------------------------------- one payment
OCC = """SELECT o.*, s.name, s.kind, s.account_id, s.to_account_id, s.category_id, s.autopay, s.is_estimate, s.every_n, s.unit, s.anchor_date, s.total_count, s.first_number, s.currency,
           a.name AS account_name, a.kind AS account_kind, a.is_everyday, b.name AS to_name, b.kind AS to_kind, b.is_everyday AS to_everyday,
           c.name AS cat, c.icon, c.color,
           coalesce((SELECT sum(t.amount) FROM tx t WHERE t.occurrence_id = o.id AND t.deleted_at IS NULL), 0) AS paid,
           (SELECT max(t.id) FROM tx t WHERE t.occurrence_id = o.id AND t.deleted_at IS NULL) AS tx_id
         FROM occurrence o JOIN schedule s ON s.id = o.schedule_id JOIN account a ON a.id = s.account_id
         LEFT JOIN account b ON b.id = s.to_account_id LEFT JOIN category c ON c.id = s.category_id WHERE o.user_id = :me """


def _view(me: Scope, r) -> dict:
    o = dict(r)
    o["left"] = max(0, o["amount"] - o["paid"]) if o["status"] == "due" else 0
    o["late"] = o["status"] == "due" and o["due_on"] < me.today.isoformat()
    o["on_card"] = o["account_kind"] == "credit_card" and o["kind"] in SPENDING
    _number(o, o["original_due"])
    return o


def _number(o: dict, day: str) -> None:
    """"4 of 12" for an installment or a loan."""
    if o["total_count"]:
        a = date.fromisoformat(o["anchor_date"])
        d = date.fromisoformat(day)
        o["number"] = o["first_number"] + (d.year - a.year) * 12 + d.month - a.month


def occurrence(me: Scope, id_: int) -> dict:
    me.one("occurrence", id_)
    return _view(me, me.row(OCC + "AND o.id = :id", {"id": id_}))


def due_between(me: Scope, start: date | None, end: date, status: str = "") -> list[dict]:
    """Payments due in a stretch of days (start None = from the beginning, so overdue ones too)."""
    return [_view(me, r) for r in me.rows(
        OCC + "AND o.due_on <= :b" + (" AND o.due_on >= :a" if start else "") + (" AND o.status = :s" if status else "") +
        " ORDER BY o.due_on, s.name COLLATE NOCASE", {"a": start.isoformat() if start else "", "b": end.isoformat(), "s": status})]


def pay(me: Scope, id_: int, amount: int | None = None, on: date | None = None, account_id=None, part: bool = False) -> int:
    """Tick a payment: makes the transaction. Returns its id. Without a date, it's the day it was due (today, when that's
    in another month or still to come)."""
    from . import transactions as T
    o = occurrence(me, id_)
    if o["status"] == "paid":
        raise Problem("that one is already paid.")
    amount = amount if amount is not None else o["left"]
    due = date.fromisoformat(o["due_on"])
    if on is None:
        on = due if o["autopay"] or (due <= me.today and due >= me.period().start) else me.today
    acc = me.pick("account", account_id) if account_id else me.one("account", o["account_id"])
    kind = {"income": "income", "transfer": "transfer", "card": "transfer"}.get(o["kind"], "expense")
    if kind == "transfer" and acc["id"] == o["to_account_id"]:
        raise Problem("a transfer needs two different accounts.")
    if amount is not None and acc["currency"] != me.currency:
        own = me.convert(amount, me.currency, acc["currency"], on)
        if o["currency"] == acc["currency"] and amount == o["amount"]:
            own = price_on(own_prices(me, o["schedule_id"])[0], o["original_due"])  # exactly its price
    else:
        own = None
    arrives = me.convert(amount, me.currency, me.one("account", o["to_account_id"])["currency"], on) if kind == "transfer" else None
    tx_id = me.insert("tx", kind=kind, date=on.isoformat(), account_id=acc["id"], amount=amount, from_amount=own, occurrence_id=id_, planned=1, settles=int(not part),
                      to_account_id=o["to_account_id"] if kind == "transfer" else None, to_amount=arrives,
                      payee_id=C.payee_id(me, o["name"]) if kind != "transfer" else None, note=o["name"] if kind == "transfer" else "")
    if kind != "transfer":
        me.conn.execute("INSERT INTO tx_split(tx_id, category_id, amount, from_amount) VALUES (?,?,?,?)", (tx_id, o["category_id"], amount, own))
    T.reindex(me, tx_id)
    resettle(me, id_)
    return tx_id


def claim(me: Scope, tx_id: int) -> dict | None:
    """Something typed in by hand that is one of the payments still due: the same name (or the name its bank uses), the
    same bank account, about the same amount (exactly, for an installment; a gift from dad on top isn't his monthly
    money), up to five weeks early or six weeks late. It ticks that payment off, so it isn't counted twice."""
    t = me.one("tx", tx_id)
    if t["occurrence_id"] or t["kind"] not in ("expense", "income") or t["amount"] <= 0 or not t["payee_id"]:
        return None
    name = me.value("SELECT name FROM payee WHERE user_id = :me AND id = :id", {"id": t["payee_id"]}) or ""
    words, day = set(bank_words(name).split()), date.fromisoformat(t["date"])
    ahead(me, day + timedelta(days=35))
    top = lambda id_: me.value("SELECT coalesce(part_of, id) FROM account WHERE user_id = :me AND id = :id", {"id": id_})
    mine, banks = top(t["account_id"]), {r["id"]: r["bank_name"] for r in me.rows("SELECT id, bank_name FROM schedule WHERE user_id = :me")}
    fits = []
    for o in due_between(me, day - timedelta(days=42), day + timedelta(days=35), "due"):
        if (o["kind"] == "income") != (t["kind"] == "income") or o["kind"] not in ("income", *SPENDING) or top(o["account_id"]) != mine:
            continue
        known, size = banks.get(o["schedule_id"]), t["amount"]  # in the main currency, like the payment
        near = size == o["left"] if o["kind"] in ("installment", "loan") else abs(size - o["left"]) * 4 <= o["left"]
        if near and (fold(o["name"]) == fold(name) or (known and set(known.split()) <= words)):
            fits.append(o)
    if not fits:
        return None
    o = min(fits, key=lambda o: abs((date.fromisoformat(o["due_on"]) - day).days))
    me.update("tx", tx_id, occurrence_id=o["id"], planned=1)
    resettle(me, o["id"])
    return o


def resettle(me: Scope, id_: int) -> None:
    """Is it paid? Yes when a full payment is there, or the parts add up. Called whenever one of its transactions changes."""
    o = me.one("occurrence", id_)
    r = me.row("""SELECT coalesce(sum(amount), 0) AS paid, max(settles) AS full FROM tx
                  WHERE user_id = :me AND occurrence_id = :id AND deleted_at IS NULL""", {"id": id_})
    gone = bool(o["history"]) and r["full"] is None  # only there for a payment from before the plan, and that's gone
    if r["full"] or (r["full"] is not None and r["paid"] >= o["amount"]):
        me.update("occurrence", id_, status="paid")
        paid = True
    else:
        paid = False
        if o["status"] == "paid" or gone:
            me.update("occurrence", id_, status="skipped" if gone else "due")
    if me.one("schedule", o["schedule_id"])["kind"] == "income":
        from . import goals
        goals.payday(me, o, paid)


def unpay(me: Scope, id_: int) -> None:
    from . import transactions as T
    o = occurrence(me, id_)
    if o["status"] == "skipped":
        me.update("occurrence", id_, status="due")
    elif o["tx_id"]:
        T.trash(me, o["tx_id"])
    elif o["status"] == "paid":  # its transaction was removed for good
        me.update("occurrence", id_, status="due")


def skip(me: Scope, id_: int) -> None:
    o = occurrence(me, id_)
    if o["status"] != "due":
        raise Problem("only a payment that's still due can be skipped.")
    me.update("occurrence", id_, status="skipped")


def change(me: Scope, id_: int, amount: int, due_on: date) -> None:
    """Just this one: another amount or another day."""
    o = me.one("occurrence", id_)
    if o["status"] != "due":
        raise Problem("it's already paid. Change its transaction instead.")
    me.update("occurrence", id_, amount=amount, due_on=due_on.isoformat(), edited=1)
    resettle(me, id_)


# ---------------------------------------------------------------- a whole month
def month(me: Scope, p: Period) -> dict:
    """The payment checklist. This month also brings along what's still unpaid from earlier ones."""
    now = me.period()
    items = due_between(me, p.start, p.end)
    if p.key == now.key:
        items = due_between(me, None, p.start - timedelta(days=1), "due") + items
    planned = _planned(me, p) if p.key > now.shift(1).key else []
    pays = [o for o in items if o["kind"] != "income"] + [o for o in planned if o["kind"] != "income"]
    income = [o for o in items if o["kind"] == "income"] + [o for o in planned if o["kind"] == "income"]
    pays.sort(key=lambda o: o["due_on"])
    income.sort(key=lambda o: o["due_on"])
    today, week = me.today.isoformat(), (me.today + timedelta(days=7)).isoformat()
    groups: dict[str, list] = {"overdue": [], "today": [], "next 7 days": [], "later": [], "paid": [], "skipped": []}
    for o in pays:
        key = o["status"] if o["status"] != "due" else "overdue" if o["late"] else "today" if o["due_on"] == today else \
            "next 7 days" if o["due_on"] <= week else "later"
        groups[key].append(o)
    count = [o for o in pays if o["status"] != "skipped"]

    def leaves_bank(o):  # a card purchase leaves the bank later, with the card's bill; moving between own everyday accounts never does
        return not o["on_card"] and not (o["kind"] == "transfer" and o["to_everyday"] and o["is_everyday"])
    return {"groups": {k: v for k, v in groups.items() if v}, "income": income, "n": len(count), "paid": sum(o["status"] == "paid" for o in count),
            "to_go": sum(o["left"] for o in pays), "bank": sum(o["left"] + o["paid"] for o in count if leaves_bank(o)), "all": pays}


def fixed_costs(me: Scope, p: Period) -> int:
    """Planned spending of a month: bills, subscriptions, installments, loans (paid or not)."""
    items = due_between(me, p.start, p.end) + (_planned(me, p) if p.key > me.period().shift(1).key else [])
    return sum(o["amount"] for o in items if o["kind"] in SPENDING and o["status"] != "skipped")


def _planned(me: Scope, p: Period) -> list[dict]:
    """Payments of a month too far ahead to have rows yet: worked out, not saved. One that has a row already (it was
    paid early, say) is left out: due_between has it."""
    out = []
    there = {(r[0], r[1]) for r in me.rows("SELECT schedule_id, original_due FROM occurrence WHERE user_id = :me AND original_due BETWEEN :a AND :b",
                                            {"a": (p.start - timedelta(days=3)).isoformat(), "b": (p.end + timedelta(days=3)).isoformat()})}
    for s in me.rows("""SELECT s.*, a.name AS account_name, a.kind AS account_kind, a.is_everyday, b.name AS to_name, b.is_everyday AS to_everyday,
                          c.name AS cat, c.icon, c.color FROM schedule s JOIN account a ON a.id = s.account_id
                        LEFT JOIN account b ON b.id = s.to_account_id LEFT JOIN category c ON c.id = s.category_id WHERE s.user_id = :me AND s.kind != 'card'"""):
        prices = _prices(me, s["id"])
        for d in dates(s, p.start - timedelta(days=3), p.end + timedelta(days=3)):
            due = off_weekend(d, s["shift"])
            if due in p and (s["id"], d.isoformat()) not in there:
                amount = price_on(prices, d.isoformat())
                out.append(o := {**dict(s), "id": None, "schedule_id": s["id"], "due_on": due.isoformat(), "amount": amount, "left": amount, "paid": 0, "status": "due", "late": False,
                            "tx_id": None, "on_card": s["account_kind"] == "credit_card" and s["kind"] in SPENDING})
                _number(o, d.isoformat())
    return out


# ---------------------------------------------------------------- subscriptions hiding in the transactions
def ignore(me: Scope, payee_id, on: bool = True) -> str:
    """ "That's not a subscription": it isn't suggested again. Returns its name."""
    p = me.one("payee", payee_id)
    me.conn.execute("INSERT OR IGNORE INTO insight_seen VALUES (?,?)" if on else "DELETE FROM insight_seen WHERE user_id = ? AND key = ?", (me.uid, f"sub:{p['id']}"))
    return p["name"]


def ignored(me: Scope):
    return me.rows("SELECT p.id, p.name FROM payee p JOIN insight_seen i ON i.user_id = p.user_id AND i.key = 'sub:' || p.id WHERE p.user_id = :me ORDER BY p.name")


def suspects(me: Scope) -> list[dict]:
    """Payees paid at regular intervals for about the same amount, that aren't tracked yet (nor ignored)."""
    tracked = {r[0].casefold() for r in me.rows("SELECT name FROM schedule WHERE user_id = :me")}
    away = {r["id"] for r in ignored(me)}
    seen: dict[int, list] = {}
    for r in me.rows("""SELECT t.payee_id, p.name, t.date, t.amount, t.account_id,
                          (SELECT category_id FROM tx_split WHERE tx_id = t.id LIMIT 1) AS category_id
                        FROM tx t JOIN payee p ON p.id = t.payee_id WHERE t.user_id = :me AND t.deleted_at IS NULL AND t.kind = 'expense'
                          AND t.amount > 0 AND t.occurrence_id IS NULL AND t.planned = 0 AND t.date >= date(:today, '-800 days') ORDER BY t.date""",
                     {"today": me.today.isoformat()}):
        seen.setdefault(r["payee_id"], []).append(r)
    out = []
    for rows in seen.values():
        last = rows[-1]
        if last["name"].casefold() in tracked or last["payee_id"] in away:
            continue
        days = [date.fromisoformat(r["date"]) for r in rows]
        gaps = [(b - a).days for a, b in zip(days, days[1:])]
        same = all(abs(r["amount"] - last["amount"]) * 5 <= last["amount"] for r in rows)
        for unit, low, high, need in (("week", 6, 8, 4), ("month", 26, 35, 3), ("year", 355, 375, 2)):
            recent = (me.today - days[-1]).days <= high + 5
            if len(rows) >= need and gaps and same and recent and all(low <= g <= high for g in gaps):
                upcoming = repeats(days[-1], 1, unit, me.today, me.today + timedelta(days=400))
                out.append({"id": last["payee_id"], "name": last["name"], "amount": last["amount"], "unit": unit, "next": upcoming[0], "times": len(rows),
                            "account_id": last["account_id"], "category_id": last["category_id"] or ""})
    return sorted(out, key=lambda x: -x["amount"])
