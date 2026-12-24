"""Reminders. collect() works out what's worth saying and keeps it for the bell; deliver() sends one message a day with what's
new to the person's browsers (webpush.py) or own ntfy topic, without amounts unless they asked for them."""
import json
import logging
import re
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from urllib.parse import urlparse

from . import budgets, forecast, goals, secretbox, webpush
from . import schedules as S
from . import transactions as T
from . import wallets as W
from .auth import sha
from .config import get_settings
from .db import tx
from .errors import Problem
from .people import set_prefs
from .scope import Scope

log = logging.getLogger("kutup.notify")
KINDS = {"due": "something is due soon", "overdue": "something is overdue", "trial": "a free trial is about to end", "budget": "a budget is at 80% or 100%",
         "low": "an everyday account might run low", "goal": "a goal is reached", "review": "a month is over"}
ICONS = {"due": "calendar", "overdue": "bell", "trial": "clock", "budget": "shelf", "low": "eye", "goal": "star", "review": "chart"}
STAYS = ("goal", "review")  # worth reading even later; the others disappear when they're no longer true
TIMEOUT = 8
TOPIC = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def options(me: Scope) -> dict:
    p = me.user.prefs
    return {"off": set(p.get("notify_off") or []), "days": p.get("notify_days", 2), "hour": p.get("notify_hour", 8),
            "amounts": bool(p.get("notify_amounts")), "low": p.get("notify_low", 0)}


# ---------------------------------------------------------------- what's worth saying
def _day(d) -> str:
    d = date.fromisoformat(d) if isinstance(d, str) else d
    return f"{d:%A} {d.day} {d:%B}".lower()


def _now(me: Scope, o: dict) -> list[tuple[str, str, str, str, str]]:
    """(kind, key, address, with amounts, without)"""
    out, p, today = [], me.period(), me.today
    off = o["off"]
    if not {"due", "overdue"} <= off:
        for x in S.due_between(me, None, today + timedelta(days=o["days"]), "due"):
            kind = "overdue" if x["due_on"] < today.isoformat() else "due"
            if kind in off or (kind == "due" and x["kind"] == "income"):
                continue
            verb = ("should have arrived" if x["kind"] == "income" else "was due") if kind == "overdue" else "is paid automatically" if x["autopay"] else "is due"
            out.append((kind, f"{kind}:{x['id']}", "/month", f"{x['name']} {verb} on {_day(x['due_on'])}: {me.show(x['left'])}.", f"{x['name']} {verb} on {_day(x['due_on'])}."))
    if "trial" not in off:
        until = (today + timedelta(days=max(3, o["days"]))).isoformat()
        for s in me.rows("""SELECT id, name, trial_ends_on FROM schedule WHERE user_id = :me AND kind = 'subscription' AND cancelled_at IS NULL AND paused_at IS NULL
                            AND trial_ends_on BETWEEN :a AND :b""", {"a": today.isoformat(), "b": until}):
            cost = S.price_on(S._prices(me, s["id"]), s["trial_ends_on"])
            out.append(("trial", f"trial:{s['id']}:{s['trial_ends_on']}", "/repeating?show=subscription", f"the free trial of {s['name']} ends on {_day(s['trial_ends_on'])}. After that it's {me.show(cost)}.",
                        f"the free trial of {s['name']} ends on {_day(s['trial_ends_on'])}. Cancel it before, or keep it."))
    if "budget" not in off:
        for b in budgets.overview(me, p):
            if b["total"] > 0 and b["pct"] >= 80:
                name, full = b["cat"]["name"] if b["cat"] else "the whole month", b["pct"] >= 100
                key = f"budget:{b['id']}:{p.key}:{100 if full else 80}"
                if b["left"] < 0:
                    out.append(("budget", key, "/budgets", f"{name} went {me.show(-b['left'])} over. You can move some from another budget.", f"{name} went over its budget."))
                else:
                    out.append(("budget", key, "/budgets", f"{name} is at {b['pct']:.0f}% of its budget: {me.show(b['left'])} left.", f"{name} is at {b['pct']:.0f}% of its budget."))
    if "low" not in off and any(a["is_everyday"] for a in W.list_accounts(me)):
        look = forecast.look(me, 1)
        soon = [d for d in look["days"] if d["date"] <= today + timedelta(days=21)]
        hit = None if look["learning"] and look["start"] == 0 else next((d for d in soon if d["mid"] < o["low"]), None)
        if hit:
            out.append(("low", f"low:{p.key}", "/ahead", f"around {_day(hit['date'])} there might only be {me.show(hit['mid'])} left for everyday things.",
                        f"around {_day(hit['date'])} your everyday money might run low."))
    if "goal" not in off:
        for g in goals.list_goals(me):
            if g["done"]:
                stops = " Automatic saving for it has stopped." if g["auto_amount"] or g["round_to"] else ""
                key = f"goal:{g['id']}" + (f":{g['target_date']}" if g["kind"] == "yearly" else "")  # a yearly cost is reached again each year
                out.append(("goal", key, f"/goals/{g['id']}", f"“{g['name']}” is complete: {me.show(g['saved'])} saved! ❄{stops}", f"“{g['name']}” is complete! ❄{stops}"))
    before = p.shift(-1)
    if "review" not in off and p.day_number(today) <= 5:
        m = T.month_totals(me, before)
        if m["spent"] or m["received"]:
            kept = m["received"] - m["spent"]
            tail = f"{me.show(kept)} kept" if kept >= 0 else f"and {me.show(-kept)} more went out than came in"
            out.append(("review", f"review:{before.key}", f"/charts/review?m={before.key}", f"{before.month_name} is over: {me.show(m['spent'])} spent, {tail}. Have a look back?",
                        f"{before.month_name} is over. Have a look back?"))
    return out


def collect(me: Scope) -> int:
    """Bring the bell up to date. Call inside a transaction, after schedules.sync. Returns how many are new."""
    now = _now(me, options(me))
    keys, n = {x[1] for x in now}, 0
    for old in me.rows("SELECT id, key FROM notification WHERE user_id = :me AND seen_at IS NULL"):
        if old["key"] not in keys and not old["key"].startswith(STAYS):
            me.delete("notification", old["id"])
    for kind, key, url, text, plain in now:
        n += me.conn.execute("""INSERT INTO notification(user_id, key, icon, url, text, plain) VALUES (?,?,?,?,?,?)
                                ON CONFLICT(user_id, key) DO NOTHING""", (me.uid, key, ICONS[kind], url, text, plain)).rowcount
        # the sentence follows the numbers, without ringing again
        me.conn.execute("UPDATE notification SET text = ?, plain = ? WHERE user_id = ? AND key = ? AND text != ?", (text, plain, me.uid, key, text))
    me.conn.execute("DELETE FROM notification WHERE user_id = ? AND seen_at < datetime('now', '-60 days') AND key NOT LIKE 'goal:%'", (me.uid,))
    return n


def unseen(me: Scope) -> int:
    return me.value("SELECT count(*) FROM notification WHERE user_id = :me AND seen_at IS NULL AND cleared_at IS NULL")


def latest(me: Scope, limit: int = 60):
    return me.rows("SELECT * FROM notification WHERE user_id = :me AND cleared_at IS NULL ORDER BY seen_at IS NOT NULL, id DESC LIMIT :n", {"n": limit})


def clear(me: Scope, id_=None) -> int:
    """Off the bell: one, or all of them. The row stays (hidden), so while it's still true it doesn't come back and ring again;
    it goes for good with the others after 60 days. Cleared ones aren't in the daily message either."""
    if id_ is not None:
        me.one("notification", id_)
    return me.conn.execute(f"""UPDATE notification SET cleared_at = datetime('now'), seen_at = coalesce(seen_at, datetime('now'))
                               WHERE user_id = ? AND cleared_at IS NULL{' AND id = ?' if id_ is not None else ''}""",
                           (me.uid, int(id_)) if id_ is not None else (me.uid,)).rowcount


# ---------------------------------------------------------------- where they go
def servers() -> list[str]:
    return [s.strip().rstrip("/") for s in get_settings().notify_ntfy_servers.split(",") if s.strip()]


def _checked(kind: str, url: str) -> str:
    """Only the ntfy servers the owner allows: this server never calls anything else for someone."""
    url = (url or "").strip()
    if kind != "ntfy":
        raise Problem("that's not a place Kutup sends to.")
    u = urlparse(url if "//" in url else f"{(servers() or [''])[0]}/{url}")
    topic = u.path.strip("/")
    if f"{u.scheme}://{u.netloc}" not in servers() or not TOPIC.match(topic) or u.query or u.fragment:
        raise Problem(f"an ntfy topic looks like {(servers() or ['https://ntfy.sh'])[0]}/something-hard-to-guess. Servers allowed here: {', '.join(servers()) or 'none'}.")
    return f"{u.scheme}://{u.netloc}/{topic}"


def set_channel(me: Scope, kind: str, url: str) -> None:
    if kind != "ntfy":
        raise Problem("that's not a place Kutup sends to.")
    if not (url or "").strip():
        me.conn.execute("DELETE FROM channel WHERE user_id = ? AND kind = ?", (me.uid, kind))
        return
    if not secretbox.ready():
        raise Problem("whoever runs this site has to set a SECRET_KEY first, so your address can be stored safely.")
    me.conn.execute("INSERT INTO channel(user_id, kind, sealed) VALUES (?,?,?) ON CONFLICT DO UPDATE SET sealed = excluded.sealed, last_error = ''",
                    (me.uid, kind, secretbox.seal({"url": _checked(kind, url)})))


def channels(me: Scope) -> dict:
    return {r["kind"]: r for r in me.rows("SELECT * FROM channel WHERE user_id = :me AND kind = 'ntfy'")}


# ---------------------------------------------------------------- browsers
def devices(me: Scope):
    return me.rows("SELECT id, name, created_at, last_error, endpoint_hash FROM push_device WHERE user_id = :me ORDER BY id")


def browser_name(agent: str) -> str:
    """"Chrome on Windows", from the browser's User-Agent: only so the list says which is which."""
    a = agent or ""
    name = next((n for k, n in (("Edg/", "Edge"), ("OPR/", "Opera"), ("SamsungBrowser", "Samsung Internet"), ("Firefox/", "Firefox"),
                                ("Chrome/", "Chrome"), ("Safari/", "Safari")) if k in a), "a browser")
    where = next((n for k, n in (("Android", "Android"), ("iPhone", "iPhone"), ("iPad", "iPad"), ("Windows", "Windows"), ("Mac OS", "Mac"),
                                 ("CrOS", "ChromeOS"), ("Linux", "Linux")) if k in a), "")
    return f"{name} on {where}" if where else name


def add_device(me: Scope, subscription, agent: str = "") -> None:
    if not secretbox.ready():
        raise Problem("whoever runs this site has to set a SECRET_KEY first, so this can be stored safely.")
    s = webpush.checked(subscription)
    key = sha(s["endpoint"])
    if me.value("SELECT count(*) FROM push_device WHERE user_id = :me AND endpoint_hash != :h", {"h": key}) >= webpush.MOST:
        raise Problem(f"{webpush.MOST} browsers are enough. Remove one first.")
    me.conn.execute("""INSERT INTO push_device(user_id, endpoint_hash, sealed, name) VALUES (?,?,?,?) ON CONFLICT(endpoint_hash) DO UPDATE
                       SET user_id = excluded.user_id, sealed = excluded.sealed, name = excluded.name, last_error = ''""",
                    (me.uid, key, secretbox.seal(s), browser_name(agent)))


def remove_device(me: Scope, id_=None, endpoint: str = "") -> None:
    """One from the list, or this browser (by its push address)."""
    if endpoint:
        me.conn.execute("DELETE FROM push_device WHERE user_id = ? AND endpoint_hash = ?", (me.uid, sha(str(endpoint))))
    else:
        me.conn.execute("DELETE FROM push_device WHERE user_id = ? AND id = ?", (me.uid, int(id_) if str(id_).isdigit() else 0))


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None  # a redirect could lead to an address we'd never call


_opener = urllib.request.build_opener(_Stay)


def _post(url: str, payload: dict) -> None:
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST", headers={"Content-Type": "application/json", "User-Agent": "Yukidama"})
    with _opener.open(req, timeout=TIMEOUT) as r:
        r.read(1024)


def _text(lines: list[str]) -> str:
    return "\n".join(f"• {x}" for x in lines[:20]) + (f"\n…and {len(lines) - 20} more" if len(lines) > 20 else "")


def _send(kind: str, url: str, lines: list[str]) -> None:
    url = _checked(kind, url)  # the owner may have changed what's allowed
    server, _, topic = url.rpartition("/")
    _post(server + "/", {"topic": topic, "title": f"{get_settings().title}: from the pantry"[:200], "message": _text(lines)[:3800], "tags": ["fox_face"]})


def _to_all(me: Scope, lines: list[str]) -> dict[str, str]:
    """{channel: "" when it worked, or what went wrong}. Waits for the network: never inside a transaction."""
    got = {}
    for kind, c in channels(me).items():
        try:
            _send(kind, secretbox.unseal(c["sealed"])["url"], lines)
            got[kind] = ""
        except secretbox.CantOpen:
            got[kind] = "the server's SECRET_KEY changed. Type the address again."
        except urllib.error.HTTPError as e:
            got[kind] = "that address doesn't exist any more." if e.code in (401, 403, 404) else f"it answered with an error ({e.code})."
        except Problem as e:
            got[kind] = str(e)
        except Exception:
            got[kind] = "it couldn't be reached."
        if got[kind]:
            log.warning("a %s reminder of user %s didn't go out", kind, me.uid)  # (never the address)
    out, browsers, gone = dict(got), {}, []

    def say(d, error):  # "Chrome on Windows", or "Chrome on Windows (2)" for a second one
        name, n = d["name"] or "a browser", 2
        while name in out:
            name, n = f"{d['name'] or 'a browser'} ({n})", n + 1
        out[name] = error
    for d in me.rows("SELECT id, name, sealed FROM push_device WHERE user_id = :me ORDER BY id"):
        try:
            webpush.send(me.conn, secretbox.unseal(d["sealed"]), {"title": f"{get_settings().title}: from the pantry", "body": _text(lines), "url": "/bell"})
            browsers[d["id"]] = ""
        except webpush.Gone:
            gone.append(d["id"])
            say(d, "it doesn't want messages any more, so it's off the list.")
            continue
        except secretbox.CantOpen:
            browsers[d["id"]] = "the server's SECRET_KEY changed. Turn notifications on again in that browser."
        except urllib.error.HTTPError as e:
            browsers[d["id"]] = f"its push service answered with an error ({e.code})."
        except Problem as e:
            browsers[d["id"]] = str(e)
        except Exception:
            browsers[d["id"]] = "its push service couldn't be reached."
        say(d, browsers[d["id"]])
        if browsers[d["id"]]:
            log.warning("a browser reminder of user %s didn't go out", me.uid)
    with tx(me.conn):
        for kind, error in got.items():
            me.conn.execute("UPDATE channel SET last_error = ? WHERE user_id = ? AND kind = ?", (error, me.uid, kind))
        for id_, error in browsers.items():
            me.conn.execute("UPDATE push_device SET last_error = ? WHERE user_id = ? AND id = ?", (error, me.uid, id_))
        for id_ in gone:
            me.conn.execute("DELETE FROM push_device WHERE user_id = ? AND id = ?", (me.uid, id_))
    return out


def send_test(me: Scope) -> dict[str, str]:
    return _to_all(me, ["if you can read this, your reminders will find you ✧"])


def deliver(me: Scope, now: datetime | None = None) -> bool:
    """Once a day, from the chosen hour on: everything new in one message."""
    o, now = options(me), now or datetime.now(me.tz)
    today = now.date().isoformat()
    if now.hour < o["hour"] or me.user.prefs.get("notify_sent") == today or not (channels(me) or devices(me)):
        return False
    new = me.rows("SELECT id, text, plain FROM notification WHERE user_id = :me AND sent_at IS NULL AND cleared_at IS NULL ORDER BY id")
    got = _to_all(me, [r["text"] if o["amounts"] else r["plain"] for r in new]) if new else {"": ""}
    if all(got.values()):
        return False  # try again in an hour
    with tx(me.conn):
        for r in new:
            me.conn.execute("UPDATE notification SET sent_at = datetime('now') WHERE id = ?", (r["id"],))
        set_prefs(me.conn, me.user, notify_sent=today)
    return bool(new)


def save_options(me: Scope, form) -> None:
    def number(name, low, high, what):
        text = str(form.get(name) or "").strip()
        if not text.isdigit() or not low <= int(text) <= high:
            raise Problem(f"{what}: a number from {low} to {high}.")
        return int(text)
    set_prefs(me.conn, me.user, notify_off=[k for k in KINDS if k not in form.getlist("kind")], notify_days=number("days", 0, 14, "days before"),
              notify_hour=number("hour", 0, 23, "the hour"), notify_amounts=form.get("amounts") == "1",
              notify_low=me.parse(form.get("low"), zero=True) if (form.get("low") or "").strip() else 0)
