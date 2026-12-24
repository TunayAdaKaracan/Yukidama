"""Credit card statements. A card with a statement day gets a bill for the "this month" checklist each time it closes.
Paying it is a transfer to the card. Only the latest statement stays open: what wasn't paid is part of the next one."""
from datetime import date

from . import wallets as W
from .errors import Problem
from .periods import add_months, clamp
from .scope import Scope


def last_close(day: int, today: date) -> date:
    """The latest closing day that's over."""
    d = clamp(today.year, today.month, day)
    return d if d < today else clamp(*add_months(today.year, today.month, -1), day)


def next_close(day: int, on: date) -> date:
    """The closing day of the statement a purchase on this day belongs to."""
    d = clamp(on.year, on.month, day)
    return d if d >= on else clamp(*add_months(on.year, on.month, 1), day)


def due_after(close: date, due_day: int) -> date:
    d = clamp(close.year, close.month, due_day)
    return d if d > close else clamp(*add_months(close.year, close.month, 1), due_day)


def _schedule(me: Scope, card_id: int):
    return me.row("SELECT * FROM schedule WHERE user_id = :me AND kind = 'card' AND to_account_id = :id", {"id": card_id})


def configure(me: Scope, card_id: int, form) -> None:
    """Statement day, due day and the account it's paid from. Emptying the days switches statements off."""
    a, s = me.one("account", card_id), _schedule(me, card_id)
    days = []
    for name, what in (("statement_day", "the day the statement closes"), ("due_day", "the day it has to be paid")):
        text = str(form.get(name) or "").strip()
        if text and (not text.isdigit() or not 1 <= int(text) <= 31):
            raise Problem(f"{what}: a day from 1 to 31.")
        days.append(int(text) if text else None)
    close, due = days
    if a["kind"] != "credit_card" or not (close or due):
        me.update("account", card_id, statement_day=None, due_day=None, statement_from=None)
        if s:
            _drop_open(me, s["id"])
            me.update("schedule", s["id"], cancelled_at=me.today.isoformat())
        return
    if not (close and due):
        raise Problem("a card needs both days: when the statement closes and when it has to be paid.")
    if close == due:
        raise Problem("the statement can't close on the day it has to be paid.")
    source = me.pick("account", form.get("pay_from"))
    if source["kind"] in ("credit_card", "asset") or source["archived_at"]:
        raise Problem("a card is paid from a bank account, savings or cash.")
    if a["currency"] != me.currency:
        raise Problem("a card in another currency can't have a monthly bill here yet: its amount would change with the rate every day. Leave both days empty.")
    if a["statement_day"] != close:
        if s:
            _drop_open(me, s["id"])
        me.update("account", card_id, statement_from=last_close(close, me.today).isoformat())
    me.update("account", card_id, statement_day=close, due_day=due)
    v = {"name": f"{a['name']} bill", "account_id": source["id"], "autopay": int(form.get("card_autopay") == "1"), "cancelled_at": None}
    if s:
        me.update("schedule", s["id"], **v)
    else:
        me.insert("schedule", **v, kind="card", to_account_id=card_id, unit="month", anchor_date=me.today.isoformat(), from_date=me.today.isoformat())
    refresh(me)
    for o in me.rows("SELECT id, original_due FROM occurrence WHERE user_id = :me AND status = 'due' AND edited = 0 AND schedule_id = :s", {"s": _schedule(me, card_id)["id"]}):
        me.update("occurrence", o["id"], due_on=due_after(date.fromisoformat(o["original_due"]), due).isoformat())


def _drop_open(me: Scope, schedule_id: int, but: str = "") -> None:
    """Older bills that weren't (fully) paid: the next statement carries what's left."""
    for o in me.rows("""SELECT o.id, (SELECT sum(amount) FROM tx WHERE occurrence_id = o.id AND deleted_at IS NULL) AS paid FROM occurrence o
                        WHERE o.user_id = :me AND o.schedule_id = :s AND o.status = 'due' AND o.original_due != :but""", {"s": schedule_id, "but": but}):
        if o["paid"]:
            me.update("occurrence", o["id"], amount=o["paid"], status="paid")
        else:
            me.delete("occurrence", o["id"])


def refresh(me: Scope) -> None:
    """Close statements that are due to close, and keep an untouched one in step with late entries. Safe to run any time."""
    for a in me.rows("SELECT * FROM account WHERE user_id = :me AND kind = 'credit_card' AND statement_day IS NOT NULL AND archived_at IS NULL"):
        s, close = _schedule(me, a["id"]), last_close(a["statement_day"], me.today)
        iso = close.isoformat()
        if not s or iso < a["statement_from"]:
            continue
        _drop_open(me, s["id"], iso)
        o = me.row("""SELECT o.*, EXISTS (SELECT 1 FROM tx WHERE occurrence_id = o.id AND deleted_at IS NULL) AS touched FROM occurrence o
                      WHERE o.user_id = :me AND o.schedule_id = :s AND o.original_due = :d""", {"s": s["id"], "d": iso})
        if o and (o["edited"] or o["touched"] or o["status"] == "skipped"):
            continue
        owed = max(0, -W.balance(me, a["id"], close))
        # a transfer to the card made by hand after it closed pays this bill too
        by_hand = me.value("""SELECT coalesce(sum(amount), 0) FROM tx WHERE user_id = :me AND deleted_at IS NULL AND kind = 'transfer'
                              AND to_account_id = :id AND date > :d AND date <= :today AND occurrence_id IS NULL""",
                           {"id": a["id"], "d": iso, "today": me.today.isoformat()})
        v = {"amount": owed - by_hand if owed > by_hand else owed, "status": "due" if owed > by_hand else "paid"}
        if not owed:
            if o:
                me.delete("occurrence", o["id"])
        elif not o:
            me.insert("occurrence", schedule_id=s["id"], original_due=iso, due_on=due_after(close, a["due_day"]).isoformat(), **v)
        elif (o["amount"], o["status"]) != (v["amount"], v["status"]):
            me.update("occurrence", o["id"], **v)


def view(me: Scope, a: dict, plans: list[dict]) -> dict:
    """What the card's page shows."""
    from .installments import on_card
    from .schedules import due_between
    owed, coming = max(0, -a["balance"]), on_card(plans, a["id"])
    out = {"owed": owed, "coming": coming, "free": a["credit_limit"] - owed - coming if a["credit_limit"] else None, "bill": None, "next": None}
    if a["statement_day"]:
        s = _schedule(me, a["id"])
        out["pay_from"], out["autopay"] = s["account_id"], s["autopay"]
        out["bill"] = next((o for o in due_between(me, None, date(2100, 1, 1), "due") if o["schedule_id"] == s["id"]), None)
        close = next_close(a["statement_day"], me.today)
        out["next"] = {"closes": close, "due": due_after(close, a["due_day"]), "so_far": max(0, owed - (out["bill"]["left"] if out["bill"] else 0))}
    return out


def hints(accounts: list[dict]) -> dict:
    """For the add form: which bill a purchase will be on (worked out in the browser for the chosen day)."""
    return {str(a["id"]): [a["statement_day"], a["due_day"]] for a in accounts if a["statement_day"]}


def bill_day(a, on: date) -> date | None:
    """When a purchase on this day leaves the bank."""
    return due_after(next_close(a["statement_day"], on), a["due_day"]) if a["statement_day"] else None


def put_away(me: Scope, card_id: int, on: bool) -> None:
    s = _schedule(me, card_id)
    if s:
        if on:
            _drop_open(me, s["id"])
        elif not me.one("account", card_id)["statement_day"]:
            return
        me.update("schedule", s["id"], cancelled_at=me.today.isoformat() if on else None)


def forget(me: Scope, card_id: int) -> None:
    s = _schedule(me, card_id)
    if s:
        me.delete("schedule", s["id"])


