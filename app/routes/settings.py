"""A person's own settings: preferences, categories, tags, password, where they're logged in."""
from fastapi import APIRouter, Depends, Request

from pathlib import Path

from .. import apikeys, rates, receipts
from .. import categories as C
from .. import people as P
from .. import wallets as W
from ..auth import COOKIE, get_me, post_me
from ..db import tx
from ..errors import Problem
from ..money import CURRENCIES
from ..web import redirect, render

router = APIRouter()


@router.get("/settings")
def page(request: Request, me=Depends(get_me)):
    return render(request, "settings.html", {"me": me, "currencies": CURRENCIES, "has_accounts": bool(W.list_accounts(me, archived=True)),
                                             "sessions": P.sessions(me.conn, me.uid), "device": P.device_label, "rates": rates.in_use(me), "keys": apikeys.list_keys(me), "tags": C.list_tags(me), "colors": C.COLORS})


@router.post("/settings")
def save(request: Request, me=Depends(post_me)):
    f = me.form
    try:
        values = {"number_format": f.get("number_format"), "timezone": (f.get("timezone") or "").strip(),
                  "month_start_day": int(f.get("month_start_day") or 1), "week_start": 6 if f.get("week_start") == "6" else 0}
    except ValueError:
        raise Problem("a month can start on day 1 to 28.")
    if f.get("currency") and f["currency"] != me.currency:
        if W.list_accounts(me, archived=True):
            raise Problem("the currency can't change once you have accounts: the amounts would mean something else.")
        values["currency"] = f["currency"]
    with tx(me.conn):
        if "currency" in values:
            me.conn.execute("DELETE FROM my_rate WHERE user_id = ?", (me.uid,))  # they were about the old one
        P.set_prefs(me.conn, me.user, **values)
        me.conn.execute("UPDATE user SET display_name = ?, synced_on = NULL WHERE id = ?", ((f.get("display_name") or "").strip()[:60], me.uid))
    return redirect("/settings", "saved ✧")


@router.post("/settings/password")
def password(request: Request, me=Depends(post_me)):
    f = me.form
    if f.get("new") != f.get("again"):
        raise Problem("the two new passwords aren't the same.")
    P.change_own_password(me.conn, me.user, f.get("current") or "", f.get("new") or "")
    return redirect("/settings#safety", "new password saved. Other devices were logged out.")


@router.post("/settings/delete")
def delete_me(request: Request, me=Depends(post_me)):
    with tx(me.conn):
        files = P.delete_self(me.conn, me.user, me.form.get("password") or "", me.form.get("username_again") or "")
    for name in files:  # only once it's really gone from the database
        (receipts.folder() / Path(name).name).unlink(missing_ok=True)
    resp = redirect("/login", "your account and everything in it is gone. Take care ✧")
    resp.delete_cookie(COOKIE, path="/")
    return resp


@router.post("/settings/start-over")
def start_over(request: Request, me=Depends(post_me)):
    with tx(me.conn):
        files = P.start_over(me.conn, me.user, me.form.get("password") or "", me.form.get("username_again") or "")
    for name in files:  # only once it's really gone from the database
        (receipts.folder() / Path(name).name).unlink(missing_ok=True)
    return redirect("/welcome", "everything is cleared. A fresh pantry ✧")


@router.post("/settings/session")
def end_session(request: Request, me=Depends(post_me)):
    P.end_session_by_id(me.conn, me.uid, me.form.get("id") or "")
    return redirect("/settings#safety", "logged out there.")


# ---------------------------------------------------------------- categories
@router.get("/categories")
def categories(request: Request, me=Depends(get_me)):
    counts = {r[0]: r[1] for r in me.rows("""SELECT s.category_id, count(*) FROM tx_split s JOIN tx t ON t.id = s.tx_id
                                             WHERE t.user_id = :me AND t.deleted_at IS NULL GROUP BY 1""")}
    have = {c["name"].lower() for c in C.list_categories(me)}
    return render(request, "categories.html", {"me": me, "expense": C.list_categories(me, "expense"), "income": C.list_categories(me, "income"),
                                               "counts": counts, "types": C.TYPES,
                                               "starter": [s for s in [*C.STARTER, *C.STARTER_INCOME] if s[0] not in have]})


def _category_form(request, me, v, status: int = 200, **ctx):
    same = [c for c in C.list_categories(me, v.get("kind") or "expense") if c["id"] != v.get("id")]
    return render(request, "category_form.html", {"me": me, "v": v, "parents": [c for c in same if not c["depth"]], "others": same,
                                                  "icons": C.ICONS, "colors": C.COLORS, "types": C.TYPES, **ctx}, status)


@router.get("/categories/new")
def category_new_page(request: Request, kind: str = "expense", me=Depends(get_me)):
    return _category_form(request, me, {"kind": "income" if kind == "income" else "expense", "icon": "paw", "color": "ice"})


@router.post("/categories/starter")
def starter(request: Request, me=Depends(post_me)):
    with tx(me.conn):
        C.add_starter(me, me.form.getlist("starter"))
    return redirect("/categories", "added ✧")


@router.get("/categories/{id_}")
def category_page(id_: int, request: Request, me=Depends(get_me)):
    return _category_form(request, me, dict(me.one("category", id_)))


@router.post("/categories/new")
def category_new(request: Request, me=Depends(post_me)):
    try:
        C.save(me, None, me.form)
    except Problem as e:
        return _category_form(request, me, dict(me.form), 422, error=str(e))
    return redirect("/categories", "saved ✧")


@router.post("/categories/{id_}")
def category_save(id_: int, request: Request, me=Depends(post_me)):
    old = me.one("category", id_)
    try:
        C.save(me, id_, me.form)
    except Problem as e:
        return _category_form(request, me, {**dict(me.form), "id": id_, "kind": old["kind"]}, 422, error=str(e))
    return redirect("/categories", "saved ✧")


@router.post("/categories/{id_}/delete")
def category_delete(id_: int, request: Request, me=Depends(post_me)):
    with tx(me.conn):
        C.delete(me, id_, me.form.get("move_to"))
    return redirect("/categories", "deleted. Its entries are safe.")


# ---------------------------------------------------------------- tags
@router.post("/tags/{id_}")
def tag_save(id_: int, request: Request, me=Depends(post_me)):
    with tx(me.conn):
        if me.form.get("delete"):
            C.delete_tag(me, id_)
        else:
            C.save_tag(me, id_, me.form.get("name"), me.form.get("color"))
    return redirect("/settings#tags", "deleted." if me.form.get("delete") else "saved ✧")
