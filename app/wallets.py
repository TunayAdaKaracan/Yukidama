"""Accounts: where money is. Balances are always worked out (opening balance + everything after it), never stored."""
from datetime import date

from .errors import Problem
from .periods import parse_date
from .scope import Scope

KINDS = {"bank": "bank account", "cash": "cash", "savings": "savings", "credit_card": "credit card", "asset": "something I own"}
KIND_ICONS = {"bank": "bank", "cash": "coin", "savings": "jar", "credit_card": "card", "asset": "home"}
COLORS = ("ice", "fox", "pink", "mint", "lav", "cream")

# What one transaction does to its account(s): the same as the `movement` view, but read straight from the indexes
# tx_out and tx_in, which is many times faster with a long history. tests/test_scale.py checks they agree.
OUT = "CASE WHEN t.kind IN ('income','adjustment') THEN 1 ELSE -1 END * coalesce(t.from_amount, t.amount)"
BALANCE = f"""a.opening_balance * (a.opening_date <= :day)
  + coalesce((SELECT sum({OUT}) FROM tx t WHERE t.account_id = a.id AND t.date >= a.opening_date AND t.date <= :day AND t.deleted_at IS NULL), 0)
  + coalesce((SELECT sum(t.to_amount) FROM tx t WHERE t.to_account_id = a.id AND t.date >= a.opening_date AND t.date <= :day
              AND t.kind = 'transfer' AND t.deleted_at IS NULL), 0)"""
ORDER = "ORDER BY a.archived_at IS NOT NULL, a.sort, a.id"


def _shown(me: Scope, r, own: int, day: date) -> dict:
    a = dict(r)
    a["balance"] = a["own"] = own  # `own` is in the account's currency; `balance` and `credit_limit` are in the main one
    a["foreign"] = a["currency"] != me.currency
    if a["foreign"]:
        a["balance"] = me.convert(own, a["currency"], day=day)
        a["own_limit"] = a["credit_limit"]
        a["credit_limit"] = me.convert(a["credit_limit"], a["currency"], day=day) if a["credit_limit"] else a["credit_limit"]
    return a


def list_accounts(me: Scope, archived: bool = False, day: date | None = None) -> list[dict]:
    day = day or me.today
    # Pages ask for this several times: it's worked out once per request, and again after any change to the database
    # (total_changes counts every insert, update and delete made through this connection).
    key = ("accounts", archived, day, me.conn.total_changes)
    if key not in me.memo:
        rows = me.rows(f"""SELECT a.*, {BALANCE} AS balance_now FROM account a WHERE a.user_id = :me
                           {'' if archived else 'AND a.archived_at IS NULL'} {ORDER}""", {"day": day.isoformat()})
        me.memo[key] = [_shown(me, {k: r[k] for k in r.keys() if k != "balance_now"}, r["balance_now"], day) for r in rows]
    return [dict(a) for a in me.memo[key]]


def on_days(me: Scope, days: list[date]) -> dict[date, list[dict]]:
    """list_accounts(me, archived=True, day=d) for each of `days`, in one pass over the history instead of one per day."""
    if not days:
        return {}
    accounts = me.rows(f"SELECT a.* FROM account a WHERE a.user_id = :me {ORDER}")
    moves = me.rows(f"""SELECT a.id, t.date, sum({OUT}) AS n FROM account a JOIN tx t ON t.account_id = a.id
                          WHERE a.user_id = :me AND t.date >= a.opening_date AND t.date <= :last AND t.deleted_at IS NULL GROUP BY 1, 2
                        UNION ALL
                        SELECT a.id, t.date, sum(t.to_amount) FROM account a JOIN tx t ON t.to_account_id = a.id
                          WHERE a.user_id = :me AND t.date >= a.opening_date AND t.date <= :last AND t.kind = 'transfer' AND t.deleted_at IS NULL
                          GROUP BY 1, 2
                        ORDER BY 2""", {"last": max(days).isoformat()})
    total, i, out = {a["id"]: 0 for a in accounts}, 0, {}
    for day in sorted(set(days)):
        iso = day.isoformat()
        while i < len(moves) and moves[i]["date"] <= iso:
            total[moves[i]["id"]] += moves[i]["n"]
            i += 1
        out[day] = [_shown(me, a, a["opening_balance"] * (a["opening_date"] <= iso) + total[a["id"]], day) for a in accounts]
    return out


def own_balance(me: Scope, account_id: int, day: date | None = None) -> int:
    """In the account's own currency."""
    return me.value(f"SELECT {BALANCE} FROM account a WHERE a.user_id = :me AND a.id = :id",
                    {"id": account_id, "day": (day or me.today).isoformat()}) or 0


def balance(me: Scope, account_id: int, day: date | None = None) -> int:
    """In the person's main currency."""
    return me.convert(own_balance(me, account_id, day), me.one("account", account_id)["currency"], day=day or me.today)


def net_worth(accounts: list[dict], debt: int = 0) -> int:
    """`debt`: what's left to pay on installments and loans."""
    return sum(a["balance"] for a in accounts if a["in_net_worth"]) - debt


def _parent(me: Scope, form, kind: str, currency: str, id_: int | None) -> int | None:
    """A pocket: money that's really inside another account, kept apart here."""
    top = me.pick("account", form.get("part_of"), required=False) if kind in ("bank", "cash", "savings") else None
    if not top:
        return None
    if top["id"] == id_ or top["part_of"] or top["kind"] not in ("bank", "cash", "savings"):
        raise Problem("a pocket has to be inside a normal account.")
    if top["currency"] != currency:
        raise Problem("a pocket has the same currency as the account it's in.")
    if id_ and me.value("SELECT count(*) FROM account WHERE user_id = :me AND part_of = :id", {"id": id_}):
        raise Problem("this account has pockets of its own, so it can't be inside another one.")
    return top["id"]


def family(me: Scope, id_: int) -> set[int]:
    """An account and the pockets inside it: one account, as far as the bank knows."""
    return {id_} | {r[0] for r in me.rows("SELECT id FROM account WHERE user_id = :me AND part_of = :id", {"id": id_})}


def _values(me: Scope, form, currency: str, id_: int | None = None) -> dict:
    name = (form.get("name") or "").strip()[:60]
    if not name:
        raise Problem("give the account a name.")
    kind = form.get("kind")
    if kind not in KINDS:
        raise Problem("pick what kind of account it is.")
    color = form.get("color")
    limit = me.parse(form.get("credit_limit"), currency, zero=True) if kind == "credit_card" and (form.get("credit_limit") or "").strip() else None
    # a credit card is counted as what you owe on it, and things you own can't be spent
    return {"name": name, "kind": kind, "color": color if color in COLORS else "ice", "credit_limit": limit,
            "is_everyday": int(form.get("is_everyday") == "1" and kind not in ("credit_card", "asset")),
            "in_net_worth": int(form.get("in_net_worth") == "1"), "purpose": "own" if form.get("purpose") == "own" else "living",
            "part_of": _parent(me, form, kind, currency, id_)}


def _opening(me: Scope, form, kind: str, currency: str) -> dict:
    text = (form.get("opening_balance") or "").strip() or "0"
    amount = me.parse(text, currency, zero=True, negative=True)
    if kind == "credit_card":
        amount = -abs(amount)  # "I owe 200" is what people type for a card
    day = parse_date(form.get("opening_date") or me.today.isoformat())
    if day > me.today:
        raise Problem("the starting day can't be in the future.")
    return {"opening_balance": amount, "opening_date": day.isoformat()}


def create(me: Scope, form) -> int:
    currency = form.get("currency") or me.currency
    me.convert(100, currency)  # complains when there's no rate for it
    v = _values(me, form, currency)
    sort = me.value("SELECT coalesce(max(sort), 0) + 1 FROM account WHERE user_id = :me")
    return me.insert("account", **v, **_opening(me, form, v["kind"], currency), currency=currency, sort=sort)


def update(me: Scope, id_: int, form) -> None:
    currency = me.one("account", id_)["currency"]  # stays: its amounts would mean something else
    v = _values(me, form, currency, id_)
    if v["kind"] not in ("bank", "cash", "savings") and len(family(me, id_)) > 1:
        raise Problem("this account has pockets inside it, so it stays a bank account, savings or cash.")
    me.update("account", id_, **v, **_opening(me, form, v["kind"], currency))


def move(me: Scope, id_: int, step: int) -> None:
    """One place up or down among its own kind: credit cards have their own row on the page, the rest share one."""
    me.one("account", id_)
    rows = list_accounts(me)
    ids, card = [a["id"] for a in rows], {a["id"]: a["kind"] == "credit_card" for a in rows}
    if id_ not in ids:
        return
    i = ids.index(id_)
    near = [j for j in (range(i - 1, -1, -1) if step < 0 else range(i + 1, len(ids))) if card[ids[j]] == card[id_]]
    if not near:
        return
    ids.pop(i)
    ids.insert(near[0], id_)  # before the one above it, or (everything after it moved up one) after the one below
    for n, x in enumerate(ids):
        me.update("account", x, sort=n)


def in_use(me: Scope, id_: int) -> bool:
    return bool(me.value("""SELECT (SELECT count(*) FROM tx WHERE user_id = :me AND :id IN (account_id, to_account_id))
                            + (SELECT count(*) FROM schedule WHERE user_id = :me AND :id IN (account_id, to_account_id) AND NOT (kind = 'card' AND to_account_id = :id))
                            + (SELECT count(*) FROM goal WHERE user_id = :me AND account_id = :id)""", {"id": id_}))


def archive(me: Scope, id_: int, on: bool) -> None:
    from . import cards, goals
    me.one("account", id_)
    if on and me.value("""SELECT count(*) FROM schedule WHERE user_id = :me AND :id IN (account_id, to_account_id) AND NOT (kind = 'card' AND to_account_id = :id)
                          AND cancelled_at IS NULL AND (ends_on IS NULL OR ends_on >= :today)""",
                       {"id": id_, "today": me.today.isoformat()}):
        raise Problem("some repeating payments still use this account. Move or cancel them first.")
    if on and goals.set_aside(me).get(id_):
        raise Problem("a goal keeps its money in this account. Change that goal's account first.")
    if on:
        # empty, today and with the entries for later days too: money in a put-away account would count in some totals and not others
        a = me.one("account", id_)
        left = own_balance(me, id_)
        if left or own_balance(me, id_, date.max):
            what = (f"there's still {me.show(left, currency=a['currency'])} in it" if left > 0 else
                    f"it still owes {me.show(-left, currency=a['currency'])}" if left < 0 else "entries for later days still change what's in it")
            how = ("Pay it off" if left < 0 else "Move the money out") + ("" if a["part_of"] else ", or set the real balance under “balance doesn't match?”")
            raise Problem(f"{what}. {how} first: only an empty account can be put away.")
    cards.put_away(me, id_, on)
    me.update("account", id_, archived_at=me.today.isoformat() if on else None)


def delete(me: Scope, id_: int) -> None:
    from . import cards
    me.one("account", id_)
    if in_use(me, id_):
        raise Problem("this account is in use, so it can only be put away, not deleted.")
    cards.forget(me, id_)
    me.delete("account", id_)


def check_balance(me: Scope, id_: int, text: str) -> int:
    """"The bank says I have X": the difference becomes an adjustment. Returns the difference, in the account's currency."""
    acc = me.one("account", id_)
    real = me.parse(text, acc["currency"], zero=True, negative=True)
    if acc["kind"] == "credit_card":
        real = -abs(real)
    diff = real - sum(own_balance(me, i) for i in family(me, id_))  # the bank counts the pockets too
    if diff:
        from .transactions import reindex
        tx_id = me.insert("tx", kind="adjustment", date=me.today.isoformat(), account_id=id_, amount=me.convert(diff, acc["currency"], day=me.today),
                          from_amount=diff if acc["currency"] != me.currency else None, note="balance check")
        reindex(me, tx_id)
    return diff
