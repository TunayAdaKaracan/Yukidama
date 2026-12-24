"""People: accounts, invites, one-time password links and the activity log.

Roles: owner (exactly one) > admin > user. Admins manage plain users; only the owner manages admins.
Nothing here ever reads anyone's money."""
import json
import re
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone

from . import registration
from .auth import MAX_FAILURES, User, clear_failures, hash_password, sha, take_try, verify_password
from .errors import Problem
from .money import CURRENCIES

USERNAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{1,31}$")
RESERVED_NAMES = {"admin", "api", "root", "system", "yukidama", "anonymous", "null", "owner"}
RESET_HOURS = 24


def audit(conn: sqlite3.Connection, actor_id: int | None, action: str, **details) -> None:
    conn.execute("INSERT INTO audit_log(actor_id, action, details_json) VALUES (?,?,?)",
                 (actor_id, action, json.dumps(details, ensure_ascii=False, default=str)))


def audit_entries(conn: sqlite3.Connection, limit: int = 200) -> list[dict]:
    rows = conn.execute("""SELECT a.*, u.username FROM audit_log a LEFT JOIN user u ON u.id = a.actor_id
                           ORDER BY a.id DESC LIMIT ?""", (limit,)).fetchall()
    return [{**dict(r), "details": json.loads(r["details_json"] or "{}")} for r in rows]


# ---------------------------------------------------------------- accounts
def check_username(conn: sqlite3.Connection, name: str) -> str:
    name = (name or "").strip()
    if not USERNAME_RE.match(name):
        raise Problem("usernames are 2–32 letters, numbers, dots, - or _, starting with a letter or number.")
    if name.lower() in RESERVED_NAMES:
        raise Problem("that username is reserved.")
    if conn.execute("SELECT 1 FROM user WHERE username = ?", (name,)).fetchone():
        raise Problem("that username is taken.")
    return name


def check_password(pw: str) -> str:
    if len(pw or "") < 8:
        raise Problem("passwords need at least 8 characters.")
    if len(pw) > 200:
        raise Problem("that password is too long.")
    return pw


def create_user(conn, username: str, password: str, *, display_name: str = "", role: str = "user") -> int:
    username = check_username(conn, username)
    check_password(password)
    if role not in ("admin", "user"):
        raise Problem("unknown role.")
    return conn.execute("INSERT INTO user(username, display_name, password_hash, role) VALUES (?,?,?,?)",
                        (username, display_name.strip()[:60], hash_password(password), role)).lastrowid


def get_user(conn, user_id: int):
    row = conn.execute("SELECT * FROM user WHERE id = ?", (user_id,)).fetchone()
    if row is None:
        raise Problem("that person doesn't exist any more.")
    return row


def can_manage(actor: User, target) -> bool:
    if target["role"] == "owner" or target["id"] == actor.id:
        return False
    return actor.role == "owner" or (actor.role == "admin" and target["role"] == "user")


def _managed(conn, actor: User, user_id: int):
    target = get_user(conn, user_id)
    if not can_manage(actor, target):
        raise Problem("you can't change that account.")
    return target


def list_users(conn):
    return conn.execute("""SELECT id, username, display_name, role, disabled, created_at, last_login_at, last_active_at
                           FROM user ORDER BY role = 'owner' DESC, role = 'admin' DESC, username""").fetchall()


def set_disabled(conn, actor: User, user_id: int, off: bool) -> None:
    target = _managed(conn, actor, user_id)
    conn.execute("UPDATE user SET disabled = ? WHERE id = ?", (int(off), user_id))
    if off:
        conn.execute("DELETE FROM session WHERE user_id = ?", (user_id,))
    audit(conn, actor.id, "user.disable" if off else "user.enable", user=target["username"])


def set_role(conn, actor: User, user_id: int, role: str) -> None:
    target = _managed(conn, actor, user_id)
    if actor.role != "owner" or role not in ("admin", "user"):
        raise Problem("only the owner can do that.")
    conn.execute("UPDATE user SET role = ? WHERE id = ?", (role, user_id))
    audit(conn, actor.id, "user.role", user=target["username"], role=role)


def _erase(conn, user_id: int) -> list[str]:
    """Everything of one person, and their receipt photos' file names (to remove once this is saved)."""
    files = [r[0] for r in conn.execute("SELECT file FROM receipt WHERE user_id = ?", (user_id,))]
    # in this order: accounts are pointed at by transactions and payments, which don't let go by themselves
    for table in ("receipt", "goal", "tx", "occurrence", "schedule"):
        conn.execute(f"DELETE FROM {table} WHERE user_id = ?", (user_id,))
    conn.execute("DELETE FROM user WHERE id = ?", (user_id,))  # the rest goes with it (ON DELETE CASCADE)
    return files


def delete_user(conn, actor: User, user_id: int) -> str:
    target = _managed(conn, actor, user_id)
    _erase(conn, user_id)  # (the photos go with the next sweep)
    audit(conn, actor.id, "user.delete", user=target["username"])
    return target["username"]


def delete_self(conn, user: User, password: str, typed: str) -> list[str]:
    """Someone leaving: their password and their username typed out. The owner can't: the site would make a new, empty owner
    from its settings at the next start, so the data folder is the way for them."""
    row = get_user(conn, user.id)
    if row["role"] == "owner":
        raise Problem("you run this site, so your account can't be deleted here. To remove everything, stop Yukidama and delete its data folder.")
    if not take_try((f"pw:{user.id}", MAX_FAILURES)):
        raise Problem("too many tries. Wait a few minutes.")
    if not verify_password(row["password_hash"], password or ""):
        raise Problem("that's not your password.")
    clear_failures(f"pw:{user.id}")
    if (typed or "").strip() != row["username"]:
        raise Problem(f"type your username, {row['username']}, exactly as it is.")
    audit(conn, user.id, "user.delete_self")  # (who it was isn't kept: the log only says someone left)
    return _erase(conn, user.id)


# Starting over empties these (in this order: a row goes before what it points at). Kept: the login itself
# (sessions, API keys, reset links) and where reminders go (ntfy, browsers, the calendar link).
CLEARED = ("receipt", "goal", "tx", "occurrence", "schedule", "budget", "rule", "import_batch", "import_profile", "wish", "stretch",
           "my_rate", "insight_seen", "notification", "account", "category", "payee", "tag")
KEPT = ("session", "api_key", "reset_link", "channel", "push_device", "calendar_link")
KEPT_PREFS = ("notify_off", "notify_days", "notify_hour", "notify_amounts", "notify_low")


def start_over(conn, user: User, password: str, typed: str) -> list[str]:
    """Empty someone's pantry but keep their account: afterwards it's as if they had just signed up, so the welcome
    screen asks for the currency and the first account again. Returns the receipt photos' file names."""
    row = get_user(conn, user.id)
    if not take_try((f"pw:{user.id}", MAX_FAILURES)):
        raise Problem("too many tries. Wait a few minutes.")
    if not verify_password(row["password_hash"], password or ""):
        raise Problem("that's not your password.")
    clear_failures(f"pw:{user.id}")
    if (typed or "").strip() != row["username"]:
        raise Problem(f"type your username, {row['username']}, exactly as it is.")
    files = [r[0] for r in conn.execute("SELECT file FROM receipt WHERE user_id = ?", (user.id,))]
    for table in CLEARED:
        conn.execute(f"DELETE FROM {table} WHERE user_id = ?", (user.id,))
    try:
        prefs = json.loads(row["prefs_json"] or "{}")
    except ValueError:
        prefs = {}
    kept = {k: prefs[k] for k in KEPT_PREFS if isinstance(prefs, dict) and k in prefs}
    conn.execute("UPDATE user SET prefs_json = ? WHERE id = ?", (json.dumps(kept), user.id))
    audit(conn, user.id, "user.start_over")
    return files


def change_own_password(conn, user: User, current: str, new: str) -> None:
    key = f"pw:{user.id}"
    if not take_try((key, MAX_FAILURES)):
        raise Problem("too many tries. Wait a few minutes.")
    row = get_user(conn, user.id)
    if not verify_password(row["password_hash"], current):
        raise Problem("that's not your current password.")
    clear_failures(key)
    check_password(new)
    conn.execute("UPDATE user SET password_hash = ? WHERE id = ?", (hash_password(new), user.id))
    conn.execute("DELETE FROM session WHERE user_id = ? AND id != ?", (user.id, user.session_id))
    audit(conn, user.id, "password.change")


# ---------------------------------------------------------------- preferences
PREFS = {"currency", "number_format", "timezone", "month_start_day", "week_start", "last_account", "onboarded",
         "notify_off", "notify_days", "notify_hour", "notify_amounts", "notify_low", "notify_sent"}


def set_prefs(conn, user: User, **values) -> None:
    assert set(values) <= PREFS
    if "currency" in values and values["currency"] not in CURRENCIES:
        raise Problem("pick one of the currencies.")
    if "number_format" in values and values["number_format"] not in ("eu", "us"):
        raise Problem("pick a number format.")
    if "timezone" in values:
        from zoneinfo import ZoneInfo
        try:
            ZoneInfo(values["timezone"])
        except Exception:
            raise Problem(f"“{values['timezone']}” isn't a time zone I know. Try Europe/Rome.")
    if "month_start_day" in values and not 1 <= values["month_start_day"] <= 28:
        raise Problem("a month can start on day 1 to 28.")
    user.prefs = {**user.prefs, **values}
    conn.execute("UPDATE user SET prefs_json = ? WHERE id = ?", (json.dumps(user.prefs), user.id))


# ---------------------------------------------------------------- sessions
def sessions(conn, user_id: int):
    return conn.execute("SELECT * FROM session WHERE user_id = ? ORDER BY last_seen_at DESC", (user_id,)).fetchall()


def end_session_by_id(conn, user_id: int, sid: str) -> None:
    conn.execute("DELETE FROM session WHERE user_id = ? AND id = ?", (user_id, sid))


def device_label(ua: str) -> str:
    ua = ua or ""
    browser = next((n for k, n in (("Edg", "Edge"), ("OPR", "Opera"), ("Firefox", "Firefox"), ("Chrome", "Chrome"),
                                   ("Safari", "Safari")) if k in ua), "a browser")
    system = next((n for k, n in (("Android", "Android"), ("iPhone", "iPhone"), ("iPad", "iPad"), ("Windows", "Windows"),
                                  ("Mac OS", "Mac"), ("Linux", "Linux")) if k in ua), "")
    return f"{browser} on {system}" if system else browser


# ---------------------------------------------------------------- invites, signing up
def _in(days: float) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")


def create_invite(conn, actor: User, uses: int, days: int | None, note: str = "") -> str:
    if not 1 <= uses <= 1000 or (days is not None and not 1 <= days <= 3650):
        raise Problem("an invite can be used 1 to 1000 times, for up to 10 years.")
    code = secrets.token_urlsafe(12)
    conn.execute("INSERT INTO invite(code, created_by, uses_left, expires_at, note) VALUES (?,?,?,?,?)",
                 (code, actor.id, uses, _in(days) if days else None, note.strip()[:200]))
    audit(conn, actor.id, "invite.create", uses=uses)
    return code


def list_invites(conn):
    return conn.execute("""SELECT i.*, u.username AS by_name,
                             (i.uses_left > 0 AND (i.expires_at IS NULL OR i.expires_at > datetime('now'))) AS live
                           FROM invite i LEFT JOIN user u ON u.id = i.created_by ORDER BY i.created_at DESC""").fetchall()


def valid_invite(conn, code: str):
    return conn.execute("""SELECT * FROM invite WHERE code = ? AND uses_left > 0
                           AND (expires_at IS NULL OR expires_at > datetime('now'))""", (code or "",)).fetchone()


def register(conn, username: str, password: str, invite_code: str = "") -> int:
    """Call inside a transaction: the mode is looked at again here, when the form arrives, so a form that was open
    while registrations closed doesn't get in, and two people can't share the last place."""
    state = registration.state(conn)
    invite = valid_invite(conn, invite_code) if state.mode == "invite" else None
    if state.mode == "closed":
        raise Problem("the den is full right now. Registrations are closed.")
    if state.mode == "invite" and not invite:
        raise Problem("that invite doesn't work any more. Ask for a new one!")
    if state.full(conn):
        raise Problem("the den is full right now.")
    uid = create_user(conn, username, password)
    if invite:
        conn.execute("UPDATE invite SET uses_left = uses_left - 1 WHERE code = ?", (invite["code"],))
    registration.someone_joined(conn, state)
    audit(conn, uid, "user.register", via=state.mode)
    return uid


# ---------------------------------------------------------------- one-time password links
def create_reset(conn, actor: User, user_id: int) -> str:
    target = _managed(conn, actor, user_id)
    token = secrets.token_urlsafe(24)
    conn.execute("DELETE FROM reset_link WHERE user_id = ?", (user_id,))
    conn.execute("INSERT INTO reset_link(token_hash, user_id, expires_at) VALUES (?,?,?)",
                 (sha(token), user_id, _in(RESET_HOURS / 24)))
    audit(conn, actor.id, "password.link", user=target["username"])
    return token


def reset_target(conn, token: str):
    return conn.execute("""SELECT u.id, u.username FROM reset_link r JOIN user u ON u.id = r.user_id
                           WHERE r.token_hash = ? AND r.expires_at > datetime('now') AND u.disabled = 0""",
                        (sha(token),)).fetchone()


def use_reset(conn, token: str, password: str) -> None:
    target = reset_target(conn, token)
    if not target:
        raise Problem("that link has been used or has expired. Ask an admin for a new one.")
    check_password(password)
    conn.execute("UPDATE user SET password_hash = ? WHERE id = ?", (hash_password(password), target["id"]))
    conn.execute("DELETE FROM reset_link WHERE user_id = ?", (target["id"],))
    conn.execute("DELETE FROM session WHERE user_id = ?", (target["id"],))
    audit(conn, target["id"], "password.reset")
