"""Accounts: argon2 passwords, server-side sessions (cookie = random token, DB = its hash), CSRF, login rate limit."""
import hashlib
import json
import hmac
import secrets
import sqlite3
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field
from types import SimpleNamespace

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import Depends, HTTPException, Request

from .config import get_settings
from .db import get_db
from .scope import Scope

COOKIE = "yd_session"  # (its own name: on localhost, Yukibin would share the cookie)
SESSION_DAYS = 30
MAX_SESSIONS = 20  # per account: logging in from a 21st browser signs out the one unused the longest
MAX_FAILURES = 6
ACCOUNT_MAX_FAILURES = 20   # per username, from any IP — looser, so a stranger can't easily lock you out
WINDOW_SECONDS = 600

_ph = PasswordHasher()
_failures: dict[str, deque] = defaultdict(deque)
_DUMMY_HASH = _ph.hash("not a real password")  # unknown usernames cost the same time as real ones


def hash_password(pw: str) -> str:
    return _ph.hash(pw)


def verify_password(hashed: str | None, pw: str) -> bool:
    try:
        # no hash (unknown user): still check one, so the answer takes as long and gives nothing away
        return _ph.verify(hashed or _DUMMY_HASH, pw or "") and bool(hashed)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def sha(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


@dataclass
class User:
    id: int
    username: str
    display_name: str
    role: str
    session_id: str = ""
    csrf: str = ""
    prefs: dict = field(default_factory=dict)   # settings → preferences (filled for session logins)

    @property
    def is_admin(self) -> bool:
        return self.role in ("owner", "admin")

    @property
    def name(self) -> str:
        return self.display_name or self.username


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "?"


# ---------------------------------------------------------------- rate limit (login, share passwords)
def is_rate_limited(key: str, limit: int = MAX_FAILURES) -> bool:
    q = _failures.get(key)
    if not q:
        return False
    now = time.monotonic()
    while q and now - q[0] > WINDOW_SECONDS:
        q.popleft()
    if not q:
        _failures.pop(key, None)
    return len(q) >= limit


def note_failure(key: str) -> None:
    if len(_failures) > 50_000:  # many IPs over time: drop the ones whose window has passed
        cutoff = time.monotonic() - WINDOW_SECONDS
        for k in [k for k, q in _failures.items() if not q or q[-1] < cutoff]:
            del _failures[k]
    _failures[key].append(time.monotonic())


def clear_failures(key: str) -> None:
    _failures.pop(key, None)


_tries = threading.Lock()


def take_try(*limits: tuple[str, int]) -> bool:
    """Before a password is checked: (key, how many failures it may have), one or more. False when one of them is used up.
    The try counts as a failure from the start, so many at the same moment can't all slip in before the first one
    fails. When the password is right, clear_failures() or give_back() undoes that."""
    with _tries:
        if any(is_rate_limited(key, limit) for key, limit in limits):
            return False
        for key, _ in limits:
            note_failure(key)
        return True


def give_back(key: str) -> None:
    """One try less (older failures stay)."""
    with _tries:
        q = _failures.get(key)
        if q:
            q.pop()


def same(a: str, b: str) -> bool:
    """Compare two secrets without giving away where they differ. (compare_digest alone crashes on é in a str.)"""
    return hmac.compare_digest(a.encode("utf-8", "replace"), b.encode("utf-8", "replace"))


# ---------------------------------------------------------------- sessions
def create_session(conn: sqlite3.Connection, user_id: int, request: Request) -> str:
    # logging in again from the same browser replaces its old session instead of leaving it behind
    end_session(conn, request)
    token = secrets.token_urlsafe(32)
    conn.execute("INSERT INTO session(id, user_id, csrf, ip, user_agent) VALUES (?,?,?,?,?)",
                 (sha(token), user_id, secrets.token_urlsafe(24), client_ip(request),
                  (request.headers.get("user-agent") or "")[:300]))
    conn.execute("UPDATE user SET last_login_at = datetime('now'), last_active_at = datetime('now') WHERE id = ?", (user_id,))
    # at most MAX_SESSIONS per account: the ones unused the longest go first
    conn.execute("""DELETE FROM session WHERE user_id = ? AND id NOT IN (
                      SELECT id FROM session WHERE user_id = ? ORDER BY last_seen_at DESC, created_at DESC LIMIT ?)""",
                 (user_id, user_id, MAX_SESSIONS))
    return token


def set_session_cookie(response, token: str) -> None:
    response.set_cookie(COOKIE, token, max_age=SESSION_DAYS * 86400, httponly=True, samesite="lax",
                        secure=get_settings().secure_cookies, path="/")


def end_session(conn: sqlite3.Connection, request: Request) -> None:
    token = request.cookies.get(COOKIE)
    if token:
        conn.execute("DELETE FROM session WHERE id = ?", (sha(token),))


# "last active" (and a session's "last seen") is written at most every 5 minutes: IDLE says whether it's time again, so
# the other requests don't have to wait for the database's write lock
IDLE = "(u.last_active_at IS NULL OR u.last_active_at < datetime('now', '-5 minutes')) AS idle"


def _active(conn: sqlite3.Connection, user_id: int) -> None:
    conn.execute("UPDATE user SET last_active_at = datetime('now') WHERE id = ?", (user_id,))


def load_user(request: Request, conn: sqlite3.Connection) -> User | None:
    """The logged-in user for this request (cached on request.state): from the session cookie."""
    if hasattr(request.state, "user"):
        return request.state.user
    user = None
    token = request.cookies.get(COOKIE)
    if token:
        row = conn.execute(
            f"""SELECT u.id, u.username, u.display_name, u.role, s.id AS sid, s.csrf,
                      s.last_seen_at < datetime('now', '-5 minutes') AS unseen, u.prefs_json, {IDLE}
               FROM session s JOIN user u ON u.id = s.user_id
               WHERE s.id = ? AND u.disabled = 0
                 AND s.last_seen_at > datetime('now', ?)""",
            (sha(token), f"-{SESSION_DAYS} days")).fetchone()
        if row:
            try:
                prefs = json.loads(row["prefs_json"] or "{}")
            except ValueError:
                prefs = {}
            user = User(row["id"], row["username"], row["display_name"], row["role"], row["sid"], row["csrf"], prefs=prefs if isinstance(prefs, dict) else {})
            if row["unseen"]:
                conn.execute("UPDATE session SET last_seen_at = datetime('now') WHERE id = ?", (row["sid"],))
            if row["idle"]:
                _active(conn, row["id"])
    request.state.user = user
    return user


def optional_user(request: Request, conn: sqlite3.Connection = Depends(get_db)) -> User | None:
    return load_user(request, conn)


class LoginRequired(Exception):
    """Raised for pages: main.py turns it into a redirect to /login."""


def require_user(request: Request, conn: sqlite3.Connection = Depends(get_db)) -> User:
    user = load_user(request, conn)
    if user is None:
        raise LoginRequired()
    return user


def require_admin(user: User = Depends(require_user)) -> User:
    if not user.is_admin:
        raise HTTPException(404)
    return user


def check_csrf(request: Request, user: User, token: str | None = None) -> None:
    token = token or request.headers.get("x-csrf")
    if not user.csrf or not token or not same(user.csrf, token):
        raise HTTPException(status_code=400, detail="bad csrf token — reload the page and try again")


def ensure_owner(conn: sqlite3.Connection) -> None:
    """First boot: create the owner account from .env."""
    s = get_settings()
    if conn.execute("SELECT 1 FROM user WHERE role = 'owner'").fetchone() is None:
        conn.execute("INSERT INTO user(username, display_name, password_hash, role) VALUES (?,?,?,'owner')",
                     (s.owner_username, s.owner_username.capitalize(), hash_password(s.owner_password)))


# ---------------------------------------------------------------- what the routes use
def get_me(user: User = Depends(require_user), conn: sqlite3.Connection = Depends(get_db)) -> Scope:
    """The logged-in person's own slice of the database."""
    return Scope(conn, user)


async def read_form(request: Request):
    return await request.form(max_files=20, max_fields=8000)


def post_me(request: Request, me: Scope = Depends(get_me), form=Depends(read_form)) -> Scope:  # (nobody unknown gets to upload anything)
    """For every form that changes something: also checks the CSRF token, so no route can forget to."""
    check_csrf(request, me.user, form.get("csrf"))
    me.form = form
    return me


def post_admin(request: Request, user: User = Depends(require_admin), form=Depends(read_form),
               conn: sqlite3.Connection = Depends(get_db)):
    check_csrf(request, user, form.get("csrf"))
    return SimpleNamespace(conn=conn, user=user, form=form)
