"""The hourly job: everyone's repeating payments, the trash, old sessions and the daily backup. Every step can run twice
or be late without harm."""
import asyncio
import json
import logging
import time
from types import SimpleNamespace

from . import backups, notify, rates, receipts, schedules
from .auth import SESSION_DAYS
from .config import get_settings
from .db import connect, tx
from .scope import Scope
from .transactions import purge_trash

log = logging.getLogger("kutup.jobs")


def tick() -> None:
    try:
        rates.tick()
    except Exception:
        log.exception("exchange rates")
    conn = connect()
    try:
        for u in conn.execute("SELECT id, prefs_json FROM user WHERE disabled = 0").fetchall():
            try:
                me = Scope(conn, SimpleNamespace(id=u["id"], prefs=json.loads(u["prefs_json"] or "{}")))
                with tx(conn):
                    schedules.sync(me)
                    notify.collect(me)
                notify.deliver(me)
            except Exception:  # one person's trouble shouldn't stop the others
                log.exception("repeating payments and reminders of user %s", u["id"])
        with tx(conn):
            purge_trash(conn, get_settings().trash_days)
            conn.execute("DELETE FROM session WHERE last_seen_at < datetime('now', ?)", (f"-{SESSION_DAYS} days",))
            conn.execute("DELETE FROM import_batch WHERE status = 'draft' AND created_at < datetime('now', '-2 days')")
            conn.execute("DELETE FROM reset_link WHERE expires_at < datetime('now')")
        receipts.sweep(conn)
        for f in get_settings().data_dir.glob("yukidama-*.zip"):  # an "all my data" download that was cut off
            if time.time() - f.stat().st_mtime > 3600:
                f.unlink(missing_ok=True)
    finally:
        conn.close()
    backups.auto_tick()


async def loop() -> None:
    while True:
        try:
            await asyncio.to_thread(tick)
        except Exception:
            log.exception("the hourly job failed")
        await asyncio.sleep(3630 - time.time() % 3600)  # half a minute past every full hour, so messages come when they should
