"""Database backups: a gzipped snapshot once a day in data/backups/ (the newest few are kept), and one on demand to
download. The database holds everything there is, so that's a complete backup. scripts/restore.py puts one back."""
import gzip
import logging
import re
import shutil
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .config import get_settings
from .db import connect

log = logging.getLogger("kutup.backups")
NAME = re.compile(r"^yukidama-\d{4}-\d{2}-\d{2}-\d{6}\.db\.gz$")
DAY_SECONDS = 23.5 * 3600  # "once a day", with a little slack for the hourly job


def folder() -> Path:
    d = get_settings().data_dir / "backups"
    d.mkdir(parents=True, exist_ok=True)
    return d


def make(dest: Path | None = None) -> Path:
    """A consistent copy of the database while the site keeps running (SQLite's online backup), gzipped."""
    dest = dest or folder()
    at = datetime.now(timezone.utc)
    while (out := dest / f"yukidama-{at:%Y-%m-%d-%H%M%S}.db.gz").exists():
        at += timedelta(seconds=1)
    tmp, part = out.with_suffix(".tmp"), out.with_suffix(".part")
    src = connect()
    try:
        copy = sqlite3.connect(tmp)
        try:
            src.backup(copy)
            # a backup shouldn't let anyone in: sessions and password links stay behind
            copy.execute("DELETE FROM session")
            copy.execute("DELETE FROM reset_link")
            copy.commit()
        finally:
            copy.close()
        with open(tmp, "rb") as f, gzip.open(part, "wb", compresslevel=6) as g:
            shutil.copyfileobj(f, g, 1 << 20)
        part.replace(out)
    finally:
        src.close()
        tmp.unlink(missing_ok=True)
        part.unlink(missing_ok=True)
    return out


def listing() -> list[dict]:
    out = [{"name": p.name, "size": p.stat().st_size,
            "created": datetime.fromtimestamp(p.stat().st_mtime, timezone.utc).strftime("%Y-%m-%d %H:%M:%S")}
           for p in folder().iterdir() if NAME.match(p.name)]
    return sorted(out, key=lambda x: x["name"], reverse=True)


def path_of(name: str) -> Path | None:
    p = folder() / name if NAME.match(name or "") else None
    return p if p and p.is_file() else None


def auto_tick() -> Path | None:
    s = get_settings()
    have = listing()
    if not s.backup_auto or (have and time.time() - (folder() / have[0]["name"]).stat().st_mtime < DAY_SECONDS):
        return None
    if shutil.disk_usage(s.data_dir).free < 2 * s.db_path.stat().st_size + 64 * 1024 * 1024:
        log.warning("not enough free disk space for the daily database backup")
        return None
    out = make()
    for old in listing()[max(1, s.backup_keep):]:
        (folder() / old["name"]).unlink(missing_ok=True)
    log.info("daily database backup: %s", out.name)
    return out
