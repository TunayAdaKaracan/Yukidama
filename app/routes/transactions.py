"""Adding and looking at transactions."""
from datetime import date, datetime
from urllib.parse import parse_qsl, quote

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse

from .. import budgets as B
from .. import categories as C
from .. import people as P
from .. import quickadd, receipts
from .. import schedules as S
from .. import transactions as T
from .. import cards
from .. import wallets as W
from ..auth import get_me, post_me
from ..config import get_settings
from ..db import tx
from ..errors import Problem
from ..periods import Period
from ..strings import t as strings
from ..web import back, local, redirect, render

router = APIRouter()


# ---------------------------------------------------------------- the form
def _form(request, me, v: dict, status: int = 200, **ctx):
    accounts = W.list_accounts(me, archived=True)
    keep = {str(v.get("account_id")), str(v.get("to_account_id"))}
    accounts = [a for a in accounts if not a["archived_at"] or str(a["id"]) in keep]
    if not accounts:
        return redirect("/accounts/new", "first, tell Kutup where your money is.")
    return render(request, "tx_form.html", {
        "me": me, "v": v, "accounts": accounts, "expense": C.list_categories(me, "expense"), "income": C.list_categories(me, "income"),
        "cards": cards.hints(accounts), "payees": C.payees(me), "favourites": [] if v.get("id") else T.favourites(me), "back": local(request.query_params.get("back") or back(request)),
        **ctx}, status)


def _typed(form) -> dict:
    """What was in the form, to show it again after a mistake."""
    v = {k: form.get(k) for k in ("kind", "amount", "date", "account_id", "to_account_id", "payee", "category_id", "note", "tags", "refund", "base_amount", "to_amount")}
    v["splits"] = [{"category_id": c, "amount": a, "note": n} for c, a, n in
                   zip(form.getlist("split_category"), form.getlist("split_amount"), form.getlist("split_note")) if (a or "").strip()]
    return v


@router.get("/add")
def add_page(request: Request, me=Depends(get_me)):
    q = request.query_params
    v = {"kind": q.get("kind") if q.get("kind") in ("expense", "income", "transfer") else "expense", "date": me.today.isoformat(),
         "account_id": me.user.prefs.get("last_account"), "to_account_id": q.get("to")}
    error = ""
    if q.get("line"):
        try:
            v.update(quickadd.understand(me, q["line"]))
        except Problem as e:
            error = str(e)
    if q.get("copy"):
        v.update(_values(me, T.get(me, q["copy"])), date=me.today.isoformat())
        for k in ("id", "base_amount", "to_amount"):
            v.pop(k, None)
    return _form(request, me, v, line=q.get("line", ""), error=error)


@router.post("/add")
def add(request: Request, me=Depends(post_me)):
    f = me.form
    try:
        with tx(me.conn):
            id_ = T.save(me, f)
            paid = S.claim(me, id_)
            receipts.add_from(me, id_, f)
            if f.get("account_id"):
                P.set_prefs(me.conn, me.user, last_account=int(f["account_id"]))
    except Problem as e:
        return _form(request, me, _typed(f), 422, error=str(e), back=local(f.get("back")))
    return redirect(local(f.get("back")) if not f.get("more") else "/add?back=" + quote(local(f.get("back")), safe="/"), _ticked(paid) if paid else _saved(me, id_), f"/transactions/{id_}/trash")


def _ticked(o: dict) -> str:
    d = date.fromisoformat(o["due_on"])
    return f"saved, and {o['name']} ({d.day} {d:%B}) is ticked off, so it isn't counted twice ✧"


def _saved(me, id_: int) -> str:
    """The toast after saving. For spending it says what's left in the budget it touched."""
    t = T.get(me, id_)
    if get_settings().egg_night_owl and t["kind"] == "expense" and t["date"] == me.today.isoformat() and datetime.now(me.tz).hour < 5 \
            and any(w in f"{t['title']} {' '.join(s['cat'] or '' for s in t['splits'])}".lower() for w in ("coffee", "caffè", "kahve", "espresso")):
        return strings("night_coffee")
    if t["kind"] == "expense" and t["amount"] > 0 and date.fromisoformat(t["date"]) in me.period():
        cats = {s["category_id"] for s in t["splits"]}
        for b in B.overview(me, me.period()):
            if b["category_id"] and cats & set(C.family(me, b["category_id"])):
                name = b["cat"]["name"]
                return f"saved. {me.show(b['left'])} left for {name} this month." if b["left"] >= 0 else \
                    f"saved. {name} is {me.show(-b['left'])} over this month."
    return "saved ✧"


def _values(me, t: dict) -> dict:
    cur = t["account"]["currency"]
    own = lambda x: me_typed(me, abs(x["amount"] if x["from_amount"] is None else x["from_amount"]), cur)
    return {"id": t["id"], "kind": t["kind"], "amount": own(t), "base_amount": me_typed(me, abs(t["amount"])) if t["from_amount"] is not None else "",
            "to_amount": me_typed(me, t["to_amount"], t["to_account"]["currency"]) if t["to_account"] else "", "date": t["date"], "account_id": t["account_id"],
            "to_account_id": t["to_account_id"], "payee": t["payee"], "note": t["note"], "tags": ", ".join(g["name"] for g in t["tags"]),
            "refund": "1" if t["kind"] == "expense" and t["amount"] < 0 else "", "category_id": t["splits"][0]["category_id"] if len(t["splits"]) == 1 else None,
            "splits": [{"category_id": s["category_id"], "amount": own(s), "note": s["note"]} for s in t["splits"]]
            if len(t["splits"]) > 1 else []}


def me_typed(me, n: int, currency: str | None = None) -> str:
    from ..money import plain
    return plain(n, currency or me.currency, me.fmt, group=False)


@router.get("/transactions/{id_}")
def edit_page(id_: int, request: Request, me=Depends(get_me)):
    t = T.get(me, id_)
    if t["kind"] == "adjustment" or t["deleted_at"]:
        return render(request, "tx_view.html", {"me": me, "tx": t, "back": back(request, "/transactions")})
    return _form(request, me, _values(me, t), tx=t, receipts=receipts.of(me, id_), others=_others(me, t))


@router.post("/transactions/bulk")
def bulk(request: Request, me=Depends(post_me)):
    f = me.form
    with tx(me.conn):
        ids = f.getlist("id")
        if f.get("matching") == "1":  # the whole filtered list, also what isn't on this page
            ids = T.matching(me, T.Filter.read(me, dict(parse_qsl(f.get("query") or ""))))
        n = T.bulk(me, ids, f.get("action") or "", f)
    word, rest = "moved to the trash" if f.get("action") == "delete" else "changed", len(set(ids)) - n
    why = " The others are split into parts, or it doesn't fit them." if rest and f.get("action") == "category" else ""
    return redirect(back(request, "/transactions"), f"{n} transaction{'' if n == 1 else 's'} {word}.{why}")


@router.post("/transactions/{id_}")
def edit(id_: int, request: Request, me=Depends(post_me)):
    t = T.get(me, id_)
    try:
        with tx(me.conn):
            T.save(me, me.form, id_)
            receipts.add_from(me, id_, me.form)
            n = _others_too(me, t, id_)
    except Problem as e:
        return _form(request, me, {**_typed(me.form), "id": id_}, 422, error=str(e), tx=t, receipts=receipts.of(me, id_), others=_others(me, t), back=local(me.form.get("back")))
    return redirect(local(me.form.get("back"), "/transactions"), f"saved, and changed {n} more from {t['payee']} ✧" if n else "saved ✧")


def _others(me, t) -> dict:
    return {"open": len(T.same_name(me, t, True)), "all": len(T.same_name(me, t))}


def _others_too(me, old, id_: int) -> int:
    """"Also change the others from Lidl": they get the category this one has now."""
    which, now = me.form.get("also"), T.get(me, id_)
    if which not in ("open", "all") or now["kind"] != old["kind"]:
        return 0
    if len(now["splits"]) != 1 or not now["splits"][0]["category_id"]:
        raise Problem("pick one category first, then the others can get it too.")
    ids = T.same_name(me, old, which == "open")
    return T.bulk(me, ids, "category", {"category_id": now["splits"][0]["category_id"]}) if ids else 0


@router.post("/transactions/{id_}/trash")
def trash(id_: int, request: Request, me=Depends(post_me)):
    with tx(me.conn):
        T.trash(me, id_)
    where = local(me.form.get("back"), back(request, "/transactions"))
    return redirect("/transactions" if where == f"/transactions/{id_}" else where, "moved to the trash.", f"/transactions/{id_}/restore")


@router.post("/transactions/{id_}/restore")
def restore(id_: int, request: Request, me=Depends(post_me)):
    with tx(me.conn):
        T.trash(me, id_, False)
    return redirect(back(request, "/transactions"), "it's back ✧")


# ---------------------------------------------------------------- the list
@router.get("/transactions")
def list_page(request: Request, me=Depends(get_me)):
    q = request.query_params
    f = T.Filter.read(me, q)
    if q.get("was") == "-" and f.q and not (f.start or f.end):  # someone starts to search: look everywhere, not only in the open month
        return RedirectResponse(f.url(all="1"), status_code=303)
    rows, more = T.search(me, f)
    totals = T.totals(me, f)
    whole_month = not (f.everywhere or f.start or f.end or f.trash)
    one_day = date.fromisoformat(f.start) if f.start and f.start == f.end else None  # a day picked on the calendar
    return render(request, "transactions.html", {
        "me": me, "f": f, "days": T.by_day(rows), "more": more, "totals": totals, "elsewhere": len(T.matching(me, T.Filter.read(me, dict(parse_qsl(f.url(all="1", page=1).partition("?")[2]))))) - totals["n"] if whole_month and f.active else 0, "accounts": W.list_accounts(me, archived=True),
        "categories": C.list_categories(me), "tags": C.list_tags(me), "heat": T.heat(me, f.period) if whole_month and not f.active else None,
        "whole_month": whole_month, "is_now": f.period.key == me.period().key,
        "one_day": one_day, "its_month": Period.of(one_day, me.start_day) if one_day else None})


@router.get("/spending")
def spending():
    return RedirectResponse("/transactions", status_code=303)
