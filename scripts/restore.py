"""Put a backup back. Stop the site first.

usage:  python -m scripts.restore <backup.db.gz>
        docker compose run --rm yukidama python -m scripts.restore /data/backups/<backup.db.gz>

The backup is checked before anything changes; the current database is then moved to data/before-restore-<time>/
(never deleted) and the backup takes its place."""
import argparse
import gzip
import shutil
import sqlite3
import sys
import urllib.request
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
FILES = ("app.db", "app.db-wal", "app.db-shm")


class RestoreError(Exception):
    pass


def _check(path: Path) -> None:
    conn = sqlite3.connect(path)
    try:
        ok = conn.execute("PRAGMA integrity_check").fetchone()[0]
        users = conn.execute("SELECT count(*) FROM user").fetchone()[0]
        conn.execute("SELECT count(*) FROM tx, account")
    except sqlite3.DatabaseError as e:
        raise RestoreError(f"the database in the backup can't be read: {e}")
    finally:
        conn.close()
    if ok != "ok" or not users:
        raise RestoreError("the database in the backup is damaged or empty.")


def restore(backup: Path, data_dir: Path) -> Path:
    """Returns the folder the old database went to."""
    if not Path(backup).is_file():
        raise RestoreError(f"no such file: {backup}")
    data_dir.mkdir(parents=True, exist_ok=True)
    new = data_dir / "restoring.db"
    try:
        try:
            with gzip.open(backup, "rb") as src, open(new, "wb") as dst:
                shutil.copyfileobj(src, dst, 1 << 20)
        except (OSError, EOFError) as e:
            raise RestoreError(f"that file can't be unpacked: {e}")
        _check(new)
        aside = data_dir / f"before-restore-{datetime.now():%Y%m%d-%H%M%S}"
        aside.mkdir()
        for name in FILES:
            if (data_dir / name).exists():
                shutil.move(str(data_dir / name), str(aside / name))
        new.replace(data_dir / "app.db")
        return aside
    finally:
        new.unlink(missing_ok=True)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Put a Yukidama backup back (stop the site first).")
    ap.add_argument("backup", type=Path)
    args = ap.parse_args(argv)
    from app.config import get_settings
    s = get_settings()
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{s.port}/healthz", timeout=2)
        print("the site is still running. Stop it first, then run this again.")
        return 1
    except OSError:
        pass
    try:
        aside = restore(args.backup, s.data_dir)
    except RestoreError as e:
        print(f"nothing was changed: {e}")
        return 1
    print(f"restored! your previous database is in {aside}\nstart the site again; everyone logs in anew.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
