"""The bell, where reminders go, the calendar link, and what a phone needs to install the site."""
import json

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response

from .. import calendar_feed, notify, secretbox, webpush
from .. import schedules as S
from ..auth import client_ip, get_me, is_rate_limited, note_failure, post_me
from ..config import ROOT_DIR, get_settings
from ..db import get_db, tx
from ..errors import Problem
from ..scope import Missing
from ..web import asset_version, redirect, render

router = APIRouter()


@router.get("/bell")
def bell(request: Request, me=Depends(get_me)):
    with tx(me.conn):
        S.sync(me)
        notify.collect(me)
    rows = notify.latest(me)
    me.conn.execute("UPDATE notification SET seen_at = datetime('now') WHERE user_id = ? AND seen_at IS NULL", (me.uid,))
    return render(request, "bell.html", {"me": me, "rows": rows})


@router.post("/bell/clear")
def clear_all(request: Request, me=Depends(post_me)):
    with tx(me.conn):
        n = notify.clear(me)
    return redirect("/bell", "all clear ✧" if n else None)


@router.post("/bell/{id_}/clear")
def clear_one(id_: int, request: Request, me=Depends(post_me)):
    with tx(me.conn):
        notify.clear(me, id_)
    return redirect("/bell")


@router.get("/settings/reminders")
def page(request: Request, me=Depends(get_me)):
    return _page(request, me)


def _page(request, me, **ctx):
    return render(request, "reminders.html", {"me": me, "o": notify.options(me), "kinds": notify.KINDS, "icons": notify.ICONS, "channels": notify.channels(me),
                                              "servers": notify.servers(), "calendar": calendar_feed.current(me), "link": "", "devices": notify.devices(me),
                                              "push_key": webpush.public_key(me.conn) if secretbox.ready() else "", **ctx})


@router.post("/settings/reminders")
def save(request: Request, me=Depends(post_me)):
    with tx(me.conn):
        notify.save_options(me, me.form)
        notify.collect(me)
    return redirect("/settings/reminders", "saved ✧")


@router.post("/settings/reminders/channel")
def channel(request: Request, me=Depends(post_me)):
    with tx(me.conn):
        notify.set_channel(me, me.form.get("kind") or "", me.form.get("url") or "")
    return redirect("/settings/reminders#where", "saved. Send a test to be sure ✧" if (me.form.get("url") or "").strip() else "removed.")


@router.post("/settings/reminders/browser")
def browser(request: Request, me=Depends(post_me)):
    """This browser said yes (its subscription, as JSON), or wants no more (off=1 with its push address)."""
    with tx(me.conn):
        if me.form.get("off"):
            notify.remove_device(me, endpoint=me.form.get("endpoint") or "")
        else:
            notify.add_device(me, me.form.get("subscription") or "", request.headers.get("user-agent") or "")
    return redirect("/settings/reminders#browser", "notifications are off in this browser." if me.form.get("off") else "this browser gets reminders now. Send a test to be sure ✧")


@router.post("/settings/reminders/browser/{id_}/off")
def browser_off(id_: int, request: Request, me=Depends(post_me)):
    with tx(me.conn):
        notify.remove_device(me, id_)
    return redirect("/settings/reminders#browser", "removed.")


@router.post("/settings/reminders/test")
def test(request: Request, me=Depends(post_me)):
    key = f"notify-test:{me.uid}"
    if is_rate_limited(key, 5):
        raise Problem("that's enough tests for now. Try again in a few minutes.")
    note_failure(key)
    got = notify.send_test(me)
    if not got:
        raise Problem("add an address first.")
    bad = [f"{k}: {why}" for k, why in got.items() if why]
    return redirect("/settings/reminders#where", " ".join(bad) if bad else "sent! Did it arrive?")


# ---------------------------------------------------------------- the calendar link
@router.post("/settings/reminders/calendar")
def calendar(request: Request, me=Depends(post_me)):
    with tx(me.conn):
        if me.form.get("remove"):
            calendar_feed.remove(me)
            link = None
        else:
            link = calendar_feed.make(me, me.form.get("amounts") == "1")
    return _page(request, me, link=link) if link else redirect("/settings/reminders#calendar", "that link doesn't work any more.")


@router.get("/calendar/{token}.ics")
def feed(token: str, request: Request, conn=Depends(get_db)):
    ip = f"calendar:{client_ip(request)}"
    who = None if is_rate_limited(ip, 20) else calendar_feed.owner(conn, token)
    if not who:
        note_failure(ip)
        raise Missing()
    me, amounts = who
    with tx(conn):
        S.sync(me)
    return Response(calendar_feed.feed(me, amounts), media_type="text/calendar; charset=utf-8")


# ---------------------------------------------------------------- the app on a phone
@router.get("/manifest.webmanifest", include_in_schema=False)
def manifest():
    s = get_settings()
    icon = lambda name, size, purpose: {"src": f"/static/img/{name}", "sizes": f"{size}x{size}", "type": "image/png", "purpose": purpose}
    return JSONResponse({"name": s.title, "short_name": s.title[:12], "description": s.tagline, "start_url": "/", "scope": "/", "display": "standalone",
                         "background_color": "#1d2133", "theme_color": "#1d2133", "icons": [icon("icon-192.png", 192, "any"), icon("icon-512.png", 512, "any"), icon("icon-maskable.png", 512, "maskable")],
                         "shortcuts": [{"name": "add something", "url": "/add", "icons": [icon("icon-192.png", 192, "any")]}, {"name": "this month", "url": "/month"}]},
                        media_type="application/manifest+json")


@router.get("/sw.js", include_in_schema=False)
def service_worker():
    text = (ROOT_DIR / "static" / "js" / "sw.js").read_text(encoding="utf-8").replace("__VERSION__", json.dumps(asset_version()))
    return Response(text, media_type="text/javascript; charset=utf-8", headers={"Cache-Control": "no-cache"})


@router.get("/offline", include_in_schema=False)
def offline(request: Request):
    return render(request, "offline.html")
