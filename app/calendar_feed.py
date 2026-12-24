"""The private calendar link: what's due, as an .ics that a phone's calendar can follow. The address is the key: only its hash
is stored, it can be replaced any time, and it says no amounts unless asked to."""
import json
import secrets
from datetime import date, timedelta
from types import SimpleNamespace

from . import goals
from . import schedules as S
from .auth import sha
from .config import get_settings
from .scope import Scope

MONTHS = 6


def make(me: Scope, amounts: bool) -> str:
    token = secrets.token_urlsafe(32)
    me.conn.execute("INSERT INTO calendar_link VALUES (?,?,?) ON CONFLICT DO UPDATE SET hash = excluded.hash, amounts = excluded.amounts", (me.uid, sha(token), int(amounts)))
    return f"{get_settings().public_base}/calendar/{token}.ics"


def remove(me: Scope) -> None:
    me.conn.execute("DELETE FROM calendar_link WHERE user_id = ?", (me.uid,))


def current(me: Scope):
    return me.row("SELECT * FROM calendar_link WHERE user_id = :me")


def owner(conn, token: str):
    """(their Scope, with amounts?), or None."""
    r = conn.execute("SELECT u.id, u.prefs_json, c.amounts FROM calendar_link c JOIN user u ON u.id = c.user_id WHERE c.hash = ? AND u.disabled = 0", (sha(token),)).fetchone()
    return (Scope(conn, SimpleNamespace(id=r["id"], prefs=json.loads(r["prefs_json"] or "{}"))), bool(r["amounts"])) if r else None


def _text(s: str) -> str:
    return "".join(c for c in s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n") if ord(c) >= 32)


def _fold(line: str) -> str:
    """Lines may be 75 bytes long at most; the rest goes on the next one, after a space."""
    out, now = [], ""
    for c in line:
        if len((now + c).encode()) > 74:
            out.append(now)
            now = " "
        now += c
    return "\r\n".join([*out, now])


def feed(me: Scope, amounts: bool) -> str:
    stamp = f"{me.today:%Y%m%d}T000000Z"
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Yukidama//EN", "CALSCALE:GREGORIAN", f"X-WR-CALNAME:{_text(get_settings().title)}", "REFRESH-INTERVAL;VALUE=DURATION:PT12H", "X-PUBLISHED-TTL:PT12H"]

    def event(uid: str, day: date, text: str):
        lines.extend(["BEGIN:VEVENT", f"UID:{uid}@yukidama", f"DTSTAMP:{stamp}", f"DTSTART;VALUE=DATE:{day:%Y%m%d}", f"DTEND;VALUE=DATE:{day + timedelta(days=1):%Y%m%d}",
                      f"SUMMARY:{_text(text)}", "TRANSP:TRANSPARENT", "END:VEVENT"])
    seen, p = set(), me.period()
    for k in range(-1, MONTHS):
        got = S.month(me, p.shift(k))
        for o in got["all"] + got["income"]:
            uid = f"{o['schedule_id']}-{o['due_on']}"
            if o["status"] == "skipped" or uid in seen:
                continue
            seen.add(uid)
            mark = "✓ " if o["status"] == "paid" else ""
            event(uid, date.fromisoformat(o["due_on"]), f"{mark}{o['name']}" + (f" ({me.show(o['amount'])})" if amounts else ""))
    for g in goals.list_goals(me):
        if g["target_date"] and not g["done"]:
            event(f"goal-{g['id']}", date.fromisoformat(g["target_date"]), f"❄ {g['name']}")
    return "\r\n".join(map(_fold, [*lines, "END:VCALENDAR"])) + "\r\n"
