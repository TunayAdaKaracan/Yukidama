"""Installments and loans."""
from fastapi import APIRouter, Depends, Request

from .. import categories as C
from .. import charts
from .. import installments as I
from .. import schedules as S
from .. import wallets as W
from ..auth import get_me, post_me
from ..db import tx
from ..errors import Problem
from ..web import back, local, redirect, render

router = APIRouter(prefix="/installments")


@router.get("")
def page(request: Request, me=Depends(get_me)):
    with tx(me.conn):
        S.sync(me)
    plans = I.list_plans(me)
    live = [p for p in plans if p["live"]]
    chart = None
    if live:
        rows = I.spoken_for(me, plans)
        chart = charts.columns(me, [{"label": f"{r['p'].start:%b}".lower(), "long": r["p"].name, "values": [r["plans"], r["other"]], "url": f"/month?m={r['p'].key}",
                                     "note": f"last payment: {', '.join(r['ends'])} ✧" if r["ends"] else ""} for r in rows],
                               ["installments and loans", "other fixed costs"], stacked=True, colors=("c", "b"))
        chart["ends"] = [r for r in rows if r["ends"]]
    return render(request, "installments.html", {"me": me, "live": live, "done": [p for p in plans if not p["live"]], "debt": I.debt(live), "left": sum(p["left"] for p in live),
                                                 "monthly": sum(p["monthly"] for p in live), "chart": chart})


def _form(request, me, v: dict, status: int = 200, **ctx):
    accounts = W.list_accounts(me)
    if not accounts:
        return redirect("/accounts/new", "first, tell Kutup where your money is.")
    return render(request, "installment_form.html", {"me": me, "v": v, "accounts": accounts, "expense": C.list_categories(me, "expense"),
                                                     "back": local(request.query_params.get("back") or back(request), "/installments"), **ctx}, status)


@router.get("/new")
def new_page(request: Request, kind: str = "installment", me=Depends(get_me)):
    return _form(request, me, {"kind": "loan" if kind == "loan" else "installment", "mode": "total", "number": 1, "next_date": me.today.isoformat()})


@router.get("/preview")
def preview(request: Request, me=Depends(get_me)):
    try:
        got, error = I.preview(me, request.query_params), ""
    except Problem as e:
        got, error = None, str(e) if request.query_params.get("amount") and request.query_params.get("count") else ""
    return render(request, "installment_preview.html", {"me": me, "x": got, "error": error})


@router.post("/new")
def new(request: Request, me=Depends(post_me)):
    try:
        with tx(me.conn):
            I.create(me, me.form)
    except Problem as e:
        return _form(request, me, dict(me.form), 422, error=str(e), back=local(me.form.get("back"), "/installments"))
    return redirect("/installments", f"“{me.form['name'].strip()}” is on the list ✧")


@router.get("/{id_}")
def plan_page(id_: int, request: Request, me=Depends(get_me)):
    d = I.describe(me, I.one(me, id_))
    return _form(request, me, {**d, "rate": f"{d['interest_bp'] / 100:g}" if d["interest_bp"] is not None else ""}, d=d)


@router.post("/{id_}")
def save(id_: int, request: Request, me=Depends(post_me)):
    with tx(me.conn):
        I.update(me, id_, me.form)
    return redirect("/installments", "saved ✧")


@router.post("/{id_}/close")
def close(id_: int, request: Request, me=Depends(post_me)):
    refund = me.form.get("refund") == "1"
    with tx(me.conn):
        I.close(me, id_, me.parse(me.form.get("amount"), zero=True), refund)
    return redirect("/installments", "given back. Nothing more is due." if refund else "paid off! One less thing to carry ♡")


@router.post("/{id_}/delete")
def delete(id_: int, request: Request, me=Depends(post_me)):
    I.one(me, id_)
    with tx(me.conn):
        S.delete(me, id_)
    return redirect("/installments", "deleted. What you already paid stays in your transactions.")
