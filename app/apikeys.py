"""Keys for phone shortcuts and scripts. Shown once, stored as a hash. A key can write things down, read, or both."""
import secrets

from .auth import sha
from .errors import Problem
from .scope import Scope

MOST = 20


def create(me: Scope, name: str, read: bool, write: bool) -> str:
    name = (name or "").strip()[:60]
    if not name:
        raise Problem("give the key a name, so you know later what it's for.")
    if not (read or write):
        raise Problem("a key has to be allowed to do something.")
    if me.value("SELECT count(*) FROM api_key WHERE user_id = :me") >= MOST:
        raise Problem(f"{MOST} keys are enough. Remove one first.")
    key = "yd_" + secrets.token_urlsafe(32)
    me.insert("api_key", name=name, hash=sha(key), can_read=int(read), can_write=int(write))
    return key


def list_keys(me: Scope):
    return me.rows("SELECT * FROM api_key WHERE user_id = :me ORDER BY id")


def user_of(conn, key: str):
    """(key row, user row), or None."""
    r = conn.execute("SELECT k.*, u.username, u.display_name, u.role, u.prefs_json FROM api_key k JOIN user u ON u.id = k.user_id WHERE k.hash = ? AND u.disabled = 0",
                     (sha(key or ""),)).fetchone()
    if r:
        conn.execute("UPDATE api_key SET last_used_at = datetime('now') WHERE id = ? AND (last_used_at IS NULL OR last_used_at < datetime('now', '-5 minutes'))", (r["id"],))
    return r
