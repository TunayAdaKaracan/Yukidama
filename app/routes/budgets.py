from fastapi import APIRouter, Depends, Request

from .. import budgets as B
from .. import categories as C
from ..auth import get_me, post_me
from ..db import tx
from ..errors import Problem
from ..web import redirect, render

router = APIRouter()


@router.get("/budgets")
def page(request: Request, m: str = "", me=Depends(get_me)):
    p = me.period(m or None)
    items = B.overview(me, p)
    have = {b["category_id"] for b in items}
    return render(request, "budgets.html", {
        "me": me, "p": p, "is_now": p.key == me.period().key, "past": p.key < me.period().key, "items": items, "sum": B.summary(me, p, items),
        "free": [c for c in C.list_categories(me, "expense") if c["id"] not in have], "whole": None in have, "rollover": B.ROLLOVER,
        "suggestions": B.suggestions(me, p), "rule": B.split_503020(me, p), "has_categories": bool(C.list_categories(me, "expense"))})


@router.get("/budgets/{id_}")
def edit_page(id_: int, request: Request, m: str = "", me=Depends(get_me)):
    p = me.period(m or None)
    me.one("budget", id_)
    b = next((x for x in B.overview(me, p) if x["id"] == id_), None)
    if not b:
        return redirect(f"/budgets?m={p.key}", "that budget doesn't cover this month.")
    return render(request, "budget_form.html", {"me": me, "p": p, "b": b, "rollover": B.ROLLOVER,
                                                "others": [x for x in B.overview(me, p) if x["id"] != id_]})


def _go(p, text: str):
    return redirect(f"/budgets?m={p.key}", text)


def _rollover(form) -> int:
    v = form.get("rollover") or "0"
    if v not in ("0", "1", "2"):
        raise Problem("pick what happens with money that's left.")
    return int(v)


@router.post("/budgets")
def save(request: Request, me=Depends(post_me)):
    f = me.form
    p = me.period(f.get("m"))
    with tx(me.conn):
        B.save(me, f.get("category_id"), me.parse(f.get("amount")), _rollover(f), p, f.get("only") == "1")
    return _go(p, "saved ✧")


@router.post("/budgets/suggested")
def suggested(request: Request, me=Depends(post_me)):
    f = me.form
    p = me.period(f.get("m"))
    picked = set(f.getlist("pick"))
    with tx(me.conn):
        n = 0
        for x in B.suggestions(me, p):
            if str(x["cat"]["id"]) in picked:
                B.save(me, x["cat"]["id"], x["amount"], 0, p)
                n += 1
    return _go(p, f"{n} budget{'' if n == 1 else 's'} made ✧" if n else "nothing was ticked.")


@router.post("/budgets/move")
def move(request: Request, me=Depends(post_me)):
    f = me.form
    p = me.period(f.get("m"))
    with tx(me.conn):
        B.move(me, f.get("from_id"), f.get("to_id"), me.parse(f.get("amount")), p)
    return _go(p, "moved, just for this month.")


@router.post("/budgets/{id_}/remove")
def remove(id_: int, request: Request, me=Depends(post_me)):
    p = me.period(me.form.get("m"))
    with tx(me.conn):
        B.remove(me, id_, p)
    return _go(p, "removed from this month on.")
