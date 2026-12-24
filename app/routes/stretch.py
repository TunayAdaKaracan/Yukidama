"""Make it last: the plan page."""
from fastapi import APIRouter, Depends, Request

from .. import charts as K
from .. import forecast as F
from .. import safe
from .. import schedules as S
from .. import stretch as L
from .. import wallets as W
from ..auth import get_me, post_me
from ..db import tx
from ..errors import Problem
from ..web import redirect, render

router = APIRouter(prefix="/last")


def _chart(me, v: dict) -> dict:
    days = v["days"]
    step = 1 if len(days) <= 100 else 3 if len(days) <= 200 else 7
    shown = [d for i, d in enumerate(days) if i % step == 0 or i == len(days) - 1 or d is v["lowest"]]
    ticks, seen, every = [], shown[0]["date"].month, 1 if len(days) <= 400 else 3
    for i, d in enumerate(shown):
        if d["date"].month != seen:
            seen = d["date"].month
            if (seen - 1) % every == 0:
                ticks.append((i, f"{d['date']:%b}".lower()))
    return K.lines(me, [f"{d['date'].day} {d['date']:%b %Y}".lower() for d in shown], [{"name": "left for living", "values": [d["left"] for d in shown], "c": "c", "area": True}], ticks or [(0, "today")])


def _page(request, me, form: dict | None = None, error: str = "", status: int = 200):
    with tx(me.conn):
        S.sync(me)
    accounts = W.list_accounts(me)
    s = safe.safe_to_spend(me, accounts)
    v, p = s["plan"], L.plan(me)
    living = L.only(accounts, "living")
    flex = F.flexible(me, living)
    purpose = {a["id"]: a["purpose"] for a in W.list_accounts(me, archived=True)}
    moves = [{**x, "purpose": purpose.get(x["account_id"], "living")} for x in S.list_schedules(me, "income", *S.SPENDING) if x["live"] and x["next"]]
    if form is None:
        form = {**dict(p), "monthly": me.plain(p["monthly"]) if p["monthly"] is not None else ""} if p else {"pace": "amount", "late_weeks": 0}
    return render(request, "last.html", {"me": me, "s": s, "v": v, "over": s["over"], "form": form, "error": error, "late": L.LATE, "usual": flex, "budgets": L.from_budgets(me),
                                         "own_accounts": [a for a in accounts if a["is_everyday"] and a["purpose"] == "own"], "has_living": any(a["is_everyday"] for a in living),
                                         "incomes": [x for x in moves if x["kind"] == "income"], "payments": [x for x in moves if x["kind"] != "income"],
                                         "chart": _chart(me, v) if v and not v["unknown"] else None}, status)


@router.get("")
def page(request: Request, me=Depends(get_me)):
    return _page(request, me)


@router.post("")
def save(request: Request, me=Depends(post_me)):
    try:
        with tx(me.conn):
            L.save(me, me.form)
    except Problem as e:
        return _page(request, me, dict(me.form), str(e), 422)
    return redirect("/last", "okay! Kutup keeps an eye on it ✧")


@router.post("/stop")
def stop(request: Request, me=Depends(post_me)):
    with tx(me.conn):
        L.stop(me)
    return redirect("/last", "the plan is gone. Your money and accounts are as they were.")


@router.post("/pocket")
def pocket(request: Request, me=Depends(post_me)):
    with tx(me.conn):
        L.pocket(me, me.form)
    return redirect("/last", "a pocket just for you ♡")


@router.post("/take")
def take(request: Request, me=Depends(post_me)):
    with tx(me.conn):
        amount, id_ = L.take(me, me.form)
    return redirect("/last", f"{me.show(amount)} is yours now ♡", f"/transactions/{id_}/trash")


@router.post("/switch/{id_}")
def switch(id_: int, request: Request, me=Depends(post_me)):
    with tx(me.conn):
        name, to = L.switch(me, id_)
    return redirect("/last", f"{name} belongs to “{to['name']}” now.", f"/last/switch/{id_}")
