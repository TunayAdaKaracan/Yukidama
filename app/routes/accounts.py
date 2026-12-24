from fastapi import APIRouter, Depends, Request

from .. import cards, rates
from .. import installments as I
from .. import schedules as S
from .. import wallets as W
from ..auth import get_me, post_me
from ..db import tx
from ..errors import Problem
from ..money import CURRENCIES
from ..web import redirect, render

router = APIRouter()


@router.get("/accounts")
def page(request: Request, me=Depends(get_me)):
    with tx(me.conn):
        S.sync(me)
    rows, plans = W.list_accounts(me, archived=True), I.list_plans(me)
    debt = I.debt(plans)
    live = [a for a in rows if not a["archived_at"]]
    own = sum(a["balance"] for a in live if a["in_net_worth"] and a["balance"] > 0)
    return render(request, "accounts.html", {"me": me, "accounts": live, "away": [a for a in rows if a["archived_at"]], "kinds": W.KINDS,
                                             "icons": W.KIND_ICONS, "worth": W.net_worth(live, debt), "names": {a["id"]: a["name"] for a in rows}, "inside": _inside(rows), "own": own, "owe": own - W.net_worth(live, debt), "debt": debt,
                                             "cards": {a["id"]: cards.view(me, a, plans) for a in live if a["kind"] == "credit_card"}})


def _inside(rows) -> dict:
    """{account with pockets: what the bank should show, in its currency}"""
    out: dict = {}
    for a in rows:
        if a["part_of"]:
            out[a["part_of"]] = out.get(a["part_of"], 0) + a["own"]
    return {a["id"]: a["own"] + out[a["id"]] for a in rows if a["id"] in out}


def _form(request, me, v, status: int = 200, **ctx):
    return render(request, "account_form.html", {"me": me, "v": v, "kinds": W.KINDS, "colors": W.COLORS, "icons": W.KIND_ICONS, "currencies": CURRENCIES,
                                                 "parents": [a for a in W.list_accounts(me) if a["kind"] in ("bank", "cash", "savings") and not a["part_of"] and str(a["id"]) != str(v.get("id"))],
                                                 "sources": [a for a in W.list_accounts(me) if a["kind"] in ("bank", "cash", "savings")], **ctx}, status)


@router.get("/accounts/new")
def new_page(request: Request, me=Depends(get_me)):
    return _form(request, me, {"kind": "bank", "color": "ice", "is_everyday": 1, "in_net_worth": 1, "opening_date": me.today.isoformat()})


@router.post("/accounts/new")
def new(request: Request, me=Depends(post_me)):
    try:
        rates.ready(me, me.form.get("currency") or me.currency, me.form.get("rate"))
        with tx(me.conn):
            cards.configure(me, W.create(me, me.form), me.form)
    except Problem as e:
        return _form(request, me, dict(me.form), 422, error=str(e))
    return redirect("/accounts", f"“{me.form['name'].strip()}” is added ✧")


@router.get("/accounts/{id_}")
def edit_page(id_: int, request: Request, me=Depends(get_me)):
    from .transactions import me_typed
    a = dict(me.one("account", id_))
    shown = -a["opening_balance"] if a["kind"] == "credit_card" else a["opening_balance"]
    v = {**a, "opening_balance": me_typed(me, shown, a["currency"]).replace("−", "-"), "credit_limit": me_typed(me, a["credit_limit"], a["currency"]) if a["credit_limit"] else ""}
    if a["statement_day"]:
        got = cards.view(me, {**a, "balance": W.balance(me, id_)}, [])
        v.update(pay_from=got["pay_from"], card_autopay=got["autopay"])
    return _form(request, me, v, a=a, balance=W.balance(me, id_), used=W.in_use(me, id_))


@router.post("/accounts/{id_}")
def edit(id_: int, request: Request, me=Depends(post_me)):
    a = dict(me.one("account", id_))
    try:
        with tx(me.conn):
            W.update(me, id_, me.form)
            cards.configure(me, id_, me.form)
    except Problem as e:
        return _form(request, me, {**dict(me.form), "id": id_, "currency": a["currency"]}, 422, error=str(e), a=a, balance=W.balance(me, id_), used=W.in_use(me, id_))
    return redirect("/accounts", "saved ✧")


@router.post("/accounts/{id_}/check")
def check(id_: int, request: Request, me=Depends(post_me)):
    with tx(me.conn):
        diff = W.check_balance(me, id_, me.form.get("real"))
    return redirect("/accounts", f"corrected by {me.show(diff, True, me.one('account', id_)['currency'])}." if diff else "it matches exactly ✧")


@router.post("/accounts/{id_}/{action}")
def act(id_: int, action: str, request: Request, me=Depends(post_me)):
    do = {"up": lambda: W.move(me, id_, -1), "down": lambda: W.move(me, id_, 1), "archive": lambda: W.archive(me, id_, True),
          "bring-back": lambda: W.archive(me, id_, False), "delete": lambda: W.delete(me, id_)}.get(action)
    if not do:
        from ..scope import Missing
        raise Missing()
    with tx(me.conn):
        do()
    return redirect("/accounts", {"archive": "put away. Its history stays.", "bring-back": "it's back ✧", "delete": "deleted."}.get(action))
