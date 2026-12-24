"""Logging in and out, signing up, one-time password links."""
from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse

from .. import people as P
from .. import registration
from ..auth import (ACCOUNT_MAX_FAILURES, COOKIE, MAX_FAILURES, clear_failures, client_ip, create_session, end_session, optional_user, post_me,
                    read_form, set_session_cookie, take_try, verify_password)
from ..db import get_db, tx
from ..errors import Problem
from ..strings import t
from ..web import local, redirect, render

router = APIRouter()


def _login(request, ctx: dict, conn, status: int = 200):
    return render(request, "login.html", {"registration": registration.state(conn).mode, **ctx}, status)


@router.get("/login")
def login_page(request: Request, next: str = "/", user=Depends(optional_user), conn=Depends(get_db)):
    if user:
        return RedirectResponse("/", status_code=303)
    return _login(request, {"next": local(next)}, conn)


@router.post("/login")
def login(request: Request, form=Depends(read_form), conn=Depends(get_db)):
    username, nxt = str(form.get("username") or "").strip(), local(form.get("next"))
    ip, account = "login:" + client_ip(request), "login-user:" + username.lower()[:64]
    if not take_try((ip, MAX_FAILURES), (account, ACCOUNT_MAX_FAILURES)):
        return _login(request, {"error": t("login.limited"), "next": nxt, "username": username}, conn, 429)
    row = conn.execute("SELECT id, password_hash, disabled FROM user WHERE username = ?", (username,)).fetchone()
    # verify even for unknown accounts, so the answer takes as long either way
    ok = verify_password(row["password_hash"] if row else None, str(form.get("password") or ""))
    if not row or row["disabled"] or not ok:
        return _login(request, {"error": t("login.wrong"), "next": nxt, "username": username}, conn, 401)
    clear_failures(ip)
    clear_failures(account)
    resp = RedirectResponse(nxt, status_code=303)
    set_session_cookie(resp, create_session(conn, row["id"], request))
    return resp


@router.post("/logout")
def logout(request: Request, me=Depends(post_me)):
    end_session(me.conn, request)
    resp = RedirectResponse("/login", status_code=303)
    resp.delete_cookie(COOKIE, path="/")
    return resp


# ---------------------------------------------------------------- signing up
def _register(request, conn, ctx: dict, invite: str, status: int = 200):
    s = registration.state(conn)
    good = s.mode == "open" or (s.mode == "invite" and P.valid_invite(conn, invite))
    return render(request, "register.html", {"open": bool(good) and not s.full(conn), "mode": s.mode, "invite": invite, **ctx}, status)


@router.get("/register")
def register_page(request: Request, invite: str = "", user=Depends(optional_user), conn=Depends(get_db)):
    return RedirectResponse("/", status_code=303) if user else _register(request, conn, {}, invite[:100])


@router.post("/register")
def register(request: Request, form=Depends(read_form), conn=Depends(get_db)):
    username, invite = str(form.get("username") or "").strip(), str(form.get("invite") or "")[:100]
    ctx = {"username": username}
    if form.get("website"):  # a field people can't see: only bots fill it in
        return _register(request, conn, {**ctx, "error": "that didn't work. Try again later."}, invite, 400)
    if not take_try(("register:" + client_ip(request), 10)):
        return _register(request, conn, {**ctx, "error": t("login.limited")}, invite, 429)
    try:
        if form.get("password") != form.get("again"):
            raise Problem("the two passwords aren't the same.")
        with tx(conn):
            uid = P.register(conn, username, str(form.get("password") or ""), invite)
    except Problem as e:
        return _register(request, conn, {**ctx, "error": str(e)}, invite, 400)
    resp = RedirectResponse("/welcome", status_code=303)
    set_session_cookie(resp, create_session(conn, uid, request))
    return resp


# ---------------------------------------------------------------- a forgotten password
@router.get("/reset/{token}")
def reset_page(token: str, request: Request, conn=Depends(get_db)):
    return render(request, "reset.html", {"target": P.reset_target(conn, token), "token": token})


@router.post("/reset/{token}")
def reset(token: str, request: Request, form=Depends(read_form), conn=Depends(get_db)):
    try:
        if form.get("password") != form.get("again"):
            raise Problem("the two passwords aren't the same.")
        with tx(conn):
            P.use_reset(conn, token, str(form.get("password") or ""))
    except Problem as e:
        return render(request, "reset.html", {"target": P.reset_target(conn, token), "token": token, "error": str(e)}, 400)
    return redirect("/login", "your new password works. Come in!")
