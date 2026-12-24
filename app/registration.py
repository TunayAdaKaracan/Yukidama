"""The registration switch: closed / invite / open, changed live in admin. It can also close by itself, at a time
or after a number of new accounts."""
import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone

from .config import DB_PREFIX, env_names, get_settings

MODES = ("closed", "invite", "open")
CLOSES_AT, PLACES = "reg.closes_at", "reg.places"   # rows in `setting`: a UTC time, how many more may join


@dataclass
class State:
    mode: str                 # what counts right now
    closes_at: str | None     # UTC, "YYYY-MM-DD HH:MM:SS"
    places: int | None
    locked: bool              # REGISTRATION is set in the environment, so the switch can't move

    def full(self, conn) -> bool:
        limit = get_settings().max_accounts
        return bool(limit) and conn.execute("SELECT count(*) FROM user").fetchone()[0] >= limit


def _get(conn, key: str):
    row = conn.execute("SELECT value FROM setting WHERE key = ?", (key,)).fetchone()
    return json.loads(row[0]) if row else None


def _put(conn, key: str, value) -> None:
    if value is None:
        conn.execute("DELETE FROM setting WHERE key = ?", (key,))
    else:
        conn.execute("INSERT INTO setting(key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                     (key, json.dumps(value)))


def state(conn: sqlite3.Connection) -> State:
    locked = "registration" in env_names()
    mode = get_settings().registration
    if not locked:  # straight from the database, so the switch never lags behind
        saved = _get(conn, DB_PREFIX + "registration")
        mode = saved if saved in MODES else mode
    closes_at, places = _get(conn, CLOSES_AT), _get(conn, PLACES)
    if mode != "closed":
        now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        if (closes_at and closes_at <= now) or (places is not None and places <= 0):
            mode = "closed"
    return State(mode, closes_at, places, locked)


def switch(conn, mode: str, closes_at: str | None = None, places: int | None = None) -> None:
    assert mode in MODES
    _put(conn, DB_PREFIX + "registration", mode)
    _put(conn, CLOSES_AT, closes_at if mode != "closed" else None)
    _put(conn, PLACES, places if mode != "closed" else None)


def someone_joined(conn, now: State) -> None:
    if now.places is not None:
        _put(conn, PLACES, now.places - 1)
