"""Snowballs: saving goals and the wishlist."""
from fastapi import APIRouter, Depends, Request

from .. import categories as C
from .. import goals as G
from .. import schedules as S
from .. import wallets as W
from ..auth import get_me, post_me
from ..db import tx
from ..errors import Problem
from ..money import decimals
from ..web import redirect, render

router = APIRouter()


@router.get("/goals")
def page(request: Request, me=Depends(get_me)):
    with tx(me.conn):
        S.sync(me)
    every = G.list_goals(me, everything=True)
    live, accounts = [g for g in every if g["status"] == "active"], W.list_accounts(me)
    return render(request, "goals.html", {"me": me, "goals": live, "closed": [g for g in every if g["status"] != "active"], "short": G.overdrawn(me, accounts),
                                          "saved": sum(g["saved"] for g in live), "wishes": G.wishes(me)})


def _form(request, me, v: dict, status: int = 200, **ctx):
    accounts = [a for a in W.list_accounts(me) if a["kind"] not in ("credit_card", "asset")]
    if not accounts:
        return redirect("/accounts/new", "first, tell Kutup where your money is.")
    return render(request, "goal_form.html", {"me": me, "v": v, "accounts": accounts, "kinds": G.KINDS, "icons": G.ICONS, "colors": W.COLORS, "rounds": G.ROUND,
                                              "incomes": [s for s in S.list_schedules(me, "income") if s["live"]], "essential": G.essential(me), **ctx}, status)


@router.get("/goals/new")
def new_page(request: Request, kind: str = "goal", name: str = "", target: str = "", wish: str = "", me=Depends(get_me)):
    return _form(request, me, {"kind": kind if kind in G.KINDS else "goal", "icon": "jar" if kind == "emergency" else "snow", "color": "ice", "months": 3,
                               "name": name[:60], "target": target[:20], "wish": wish[:20]})


@router.post("/goals/new")
def new(request: Request, me=Depends(post_me)):
    f = me.form
    try:
        with tx(me.conn):
            id_ = G.save(me, f)
            if f.get("wish"):
                me.update("wish", me.one("wish", f["wish"])["id"], status="goal")
    except Problem as e:
        return _form(request, me, dict(f), 422, error=str(e))
    return redirect(f"/goals/{id_}", "your goal is set ✧ now save a little.")


@router.get("/goals/{id_}")
def goal_page(id_: int, request: Request, done: str = "", me=Depends(get_me)):
    g = G.one(me, id_)
    subs = [s for s in S.list_schedules(me, "subscription") if s["live"]]
    return render(request, "goal.html", {"me": me, "g": g, "slider": G.slider(g["left"], 10 ** decimals(me.currency)), "subs": sorted(subs, key=lambda s: (s["rating"] or 3, -s["monthly"]))[:6], "done": done == "1" and g["done"],
                                         "accounts": [a for a in W.list_accounts(me) if a["kind"] != "asset"], "expense": C.list_categories(me, "expense")})


@router.get("/goals/{id_}/edit")
def edit_page(id_: int, request: Request, me=Depends(get_me)):
    g = dict(me.one("goal", id_))
    return _form(request, me, {**g, "target": me.plain(g["target_amount"]), "auto_amount": me.plain(g["auto_amount"]) if g["auto_amount"] else ""}, g=g)


@router.post("/goals/{id_}/edit")
def edit(id_: int, request: Request, me=Depends(post_me)):
    g = me.one("goal", id_)
    try:
        with tx(me.conn):
            G.save(me, me.form, id_)
    except Problem as e:
        return _form(request, me, {**dict(me.form), "id": id_}, 422, error=str(e), g=g)
    return redirect(f"/goals/{id_}", "saved ✧")


@router.post("/goals/{id_}/put")
def put(id_: int, request: Request, me=Depends(post_me)):
    n = me.parse(me.form.get("amount"))
    out = me.form.get("take") == "1"
    with tx(me.conn):
        reached = G.put(me, id_, -n if out else n, me.form.get("from_account"))
    return redirect(f"/goals/{id_}" + ("?done=1" if reached else ""), "you did it! It's all saved ♡" if reached else "taken out." if out else "saved ✧")


@router.post("/goals/{id_}/use")
def use(id_: int, request: Request, me=Depends(post_me)):
    f = me.form
    with tx(me.conn):
        t = G.use(me, id_, me.parse(f.get("amount")), f.get("category_id"), f.get("account_id"))
    return redirect("/goals", "enjoy it, you saved for it ♡", f"/transactions/{t}/trash")


@router.post("/goals/{id_}/entry")
def entry(id_: int, request: Request, me=Depends(post_me)):
    """Take one entry back. When money moved with it, that transfer goes to the trash too."""
    from .. import transactions as T
    G.one(me, id_)
    with tx(me.conn):
        e = me.conn.execute("SELECT * FROM goal_entry WHERE goal_id = ? AND id = ?", (id_, me.form.get("entry"))).fetchone()
        if not e:
            raise Problem("that one is already gone.")
        if e["tx_id"]:
            T.trash(me, e["tx_id"])
        elif e["source"]:  # an automatic one stays as a zero, so it isn't added again
            me.conn.execute("UPDATE goal_entry SET amount = 0 WHERE id = ?", (e["id"],))
        else:
            me.conn.execute("DELETE FROM goal_entry WHERE id = ?", (e["id"],))
    return redirect(f"/goals/{id_}", "taken back.")


@router.post("/goals/{id_}/archive")
def archive(id_: int, request: Request, me=Depends(post_me)):
    on = me.one("goal", id_)["status"] == "active"
    with tx(me.conn):
        G.archive(me, id_, on)
    return redirect("/goals", "put away. Its money is free again." if on else "it's back ✧")


@router.post("/goals/{id_}/delete")
def delete(id_: int, request: Request, me=Depends(post_me)):
    with tx(me.conn):
        me.delete("goal", id_)
    return redirect("/goals", "melted away. The money is still where it was.")


@router.post("/wishes")
def wish(request: Request, me=Depends(post_me)):
    with tx(me.conn):
        G.wish(me, me.form)
    return redirect("/goals#wishes", "Kutup will ask again when the time is up.")


@router.post("/wishes/{id_}/drop")
def drop(id_: int, request: Request, me=Depends(post_me)):
    with tx(me.conn):
        me.update("wish", id_, status="dropped")
    return redirect("/goals#wishes", "let go. That's money kept ✧")
