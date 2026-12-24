"""The payment checklist, and the rules behind it (bills, subscriptions, income, planned transfers)."""
from datetime import timedelta

from fastapi import APIRouter, Depends, Request

from .. import categories as C
from .. import rates
from .. import schedules as S
from .. import wallets as W
from ..auth import get_me, post_me
from ..db import tx
from ..errors import Problem
from ..money import CURRENCIES
from ..periods import parse_date
from ..web import back, local, redirect, render

router = APIRouter()


@router.get("/month")
def month_page(request: Request, m: str = "", view: str = "list", me=Depends(get_me)):
    with tx(me.conn):
        S.sync(me)
    p = me.period(m or None)
    got = S.month(me, p)
    grid = None
    if view == "calendar":
        by_day: dict[str, list] = {}
        for o in got["all"] + got["income"]:
            by_day.setdefault(o["due_on"], []).append(o)
        grid = [None] * ((p.start.weekday() - me.week_start) % 7)
        grid += [(d := p.start + timedelta(days=i), by_day.get(d.isoformat(), [])) for i in range(p.days)]
    return render(request, "month.html", {"me": me, "p": p, "is_now": p.key == me.period().key, "grid": grid, "icons": S.KIND_ICONS, **got})


# ---------------------------------------------------------------- one payment
def _done(request, me, text: str, undo: str | None = None):
    return redirect(local(me.form.get("back"), back(request, "/month")), text, undo)


@router.get("/month/{id_}")
def payment_page(id_: int, request: Request, me=Depends(get_me)):
    o = S.occurrence(me, id_)
    accounts = [a for a in W.list_accounts(me) if a["id"] != o["to_account_id"]]
    return render(request, "payment.html", {"me": me, "o": o, "accounts": accounts, "back": back(request, "/month")})


@router.post("/month/{id_}/pay")
def pay(id_: int, request: Request, me=Depends(post_me)):
    f = me.form
    with tx(me.conn):
        amount = me.parse(f["amount"]) if (f.get("amount") or "").strip() else None
        on = parse_date(f["date"]) if f.get("date") else None
        S.pay(me, id_, amount, on, f.get("account_id"), f.get("part") == "1")
        o = S.occurrence(me, id_)
    word = "received" if o["kind"] == "income" else "paid"
    text = f"{o['name']}: {word} ✧" if o["status"] == "paid" else f"{o['name']}: {me.show(o['left'])} still to go."
    return _done(request, me, text, f"/month/{id_}/undo")


@router.post("/month/{id_}/undo")
def undo(id_: int, request: Request, me=Depends(post_me)):
    with tx(me.conn):
        S.unpay(me, id_)
    return _done(request, me, "undone.")


@router.post("/month/{id_}/skip")
def skip(id_: int, request: Request, me=Depends(post_me)):
    with tx(me.conn):
        S.skip(me, id_)
    return _done(request, me, "skipped, just this once.", f"/month/{id_}/undo")


@router.post("/month/{id_}/change")
def change(id_: int, request: Request, me=Depends(post_me)):
    with tx(me.conn):
        S.change(me, id_, me.parse(me.form.get("amount")), parse_date(me.form.get("due_on")))
    return _done(request, me, "changed, only this one.")


# ---------------------------------------------------------------- the rules
def _form(request, me, v: dict, status: int = 200, **ctx):
    accounts = W.list_accounts(me)
    if not accounts:
        return redirect("/accounts/new", "first, tell Kutup where your money is.")
    return render(request, "schedule_form.html", {"me": me, "v": v, "accounts": accounts, "expense": C.list_categories(me, "expense"),
                                                  "income": C.list_categories(me, "income"), "kinds": S.KINDS, "units": S.UNITS, "currencies": CURRENCIES,
                                                  "back": local(request.query_params.get("back") or back(request, "/month")), **ctx}, status)


TITLES = {"bill": "bills", "subscription": "subscriptions", "income": "income", "transfer": "transfers"}


@router.get("/repeating")
def rules_page(request: Request, show: str = "", me=Depends(get_me)):
    """Everything that repeats, on one page. ?show=subscription narrows it down."""
    with tx(me.conn):
        S.sync(me)
    show = show if show in TITLES else ""
    rows = S.list_schedules(me)
    over = lambda s: bool(s["cancelled_at"] or (s["ended"] and not s["paused_at"]))
    groups = {k: sorted((s for s in rows if s["kind"] == k and not over(s)), key=lambda s: (not s["live"], -s["yearly"])) for k in TITLES}
    return render(request, "repeating.html", {
        "me": me, "show": show, "here": f"/repeating?show={show}" if show else "/repeating", "titles": TITLES, "icons": S.KIND_ICONS, "groups": groups, "n_all": len(rows),
        "sums": {k: sum(s["monthly"] for s in g if s["live"]) for k, g in groups.items()}, "sub_year": sum(s["yearly"] for s in groups["subscription"] if s["live"]),
        "gone": [{**s, "total": S.total_spent(me, s["id"])} for s in rows if over(s) and show in ("", s["kind"])],
        "let_go": [s for s in groups["subscription"] if s["live"] and s["rating"] and s["rating"] <= 2], "suspects": S.suspects(me), "ignored": S.ignored(me)})


@router.get("/subscriptions")
def subscriptions():
    """Its old address."""
    return redirect("/repeating?show=subscription")


@router.post("/repeating/suggestion/{payee_id}/ignore")
def ignore(payee_id: int, request: Request, me=Depends(post_me)):
    with tx(me.conn):
        name = S.ignore(me, payee_id)
    return redirect(back(request, "/repeating"), f"okay, Kutup won't suggest {name} again.", f"/repeating/suggestion/{payee_id}/undo")


@router.post("/repeating/suggestion/{payee_id}/undo")
def unignore(payee_id: int, request: Request, me=Depends(post_me)):
    with tx(me.conn):
        name = S.ignore(me, payee_id, False)
    return redirect(back(request, "/repeating"), f"{name} can be suggested again.")


@router.get("/repeating/new")
def new_page(request: Request, me=Depends(get_me)):
    q = request.query_params
    v = {"kind": q.get("kind") if q.get("kind") in S.KINDS else "bill", "every_n": 1, "unit": "month", "next_date": me.today.isoformat()}
    v.update({k: q[k][:200] for k in ("name", "amount", "unit", "next_date", "account_id", "category_id", "bank_name") if q.get(k)})
    return _form(request, me, v)


@router.post("/repeating/new")
def new(request: Request, me=Depends(post_me)):
    try:
        rates.ready(me, me.form.get("currency") or me.currency, me.form.get("rate"))
        with tx(me.conn):
            S.create(me, me.form)
    except Problem as e:
        return _form(request, me, dict(me.form), 422, error=str(e), back=local(me.form.get("back"), "/month"))
    return redirect(local(me.form.get("back"), "/month"), f"“{me.form['name'].strip()}” is on the list ✧")


@router.get("/repeating/{id_}")
def edit_page(id_: int, request: Request, me=Depends(get_me)):
    s = S.describe(me, S.rule(me, id_))
    from .transactions import me_typed
    v = {**s, "amount": me_typed(me, s["own"], s["currency"]), "next_date": s["next"].isoformat() if s["next"] else ""}
    return _form(request, me, v, s=s, total=S.total_spent(me, id_))


@router.post("/repeating/{id_}")
def edit(id_: int, request: Request, me=Depends(post_me)):
    s = S.rule(me, id_)
    try:
        rates.ready(me, me.form.get("currency") or me.currency, me.form.get("rate"))
        with tx(me.conn):
            S.update(me, id_, me.form)
    except Problem as e:
        return _form(request, me, {**dict(me.form), "id": id_}, 422, error=str(e), s=S.describe(me, s), total=S.total_spent(me, id_),
                     back=local(me.form.get("back"), "/month"))
    return redirect(local(me.form.get("back"), "/month"), "saved. It counts from the next payment on.")


@router.post("/repeating/{id_}/{action}")
def act(id_: int, action: str, request: Request, me=Depends(post_me)):
    S.rule(me, id_)
    do = {"pause": (lambda: S.pause(me, id_, True), "paused."), "resume": (lambda: S.pause(me, id_, False), "it's running again ✧"),
          "cancel": (lambda: S.cancel(me, id_, True), "cancelled. It stays in the archive."),
          "restart": (lambda: S.cancel(me, id_, False), "it's running again ✧"),
          "delete": (lambda: S.delete(me, id_), "deleted. What you already paid stays in your transactions.")}.get(action)
    if not do:
        from ..scope import Missing
        raise Missing()
    with tx(me.conn):
        do[0]()
    return redirect(local(me.form.get("back"), "/repeating"), do[1])
