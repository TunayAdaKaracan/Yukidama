import sqlite3
from pathlib import Path
from typing import Iterator

from .config import get_settings

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


def connect(path: Path | None = None) -> sqlite3.Connection:
    path = path or get_settings().db_path
    conn = sqlite3.connect(path, check_same_thread=False, timeout=15, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 15000")
    conn.execute("PRAGMA synchronous = NORMAL")
    return conn


def get_db() -> Iterator[sqlite3.Connection]:
    """FastAPI dependency: one connection per request (autocommit; use `with tx(conn):` for multi-statement writes)."""
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()


class tx:
    """`with tx(conn): ...` — one IMMEDIATE transaction (takes the write lock up front, so no deadlocks)."""

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def __enter__(self):
        self.conn.execute("BEGIN IMMEDIATE")
        return self.conn

    def __exit__(self, exc_type, exc, tb):
        self.conn.execute("ROLLBACK" if exc_type else "COMMIT")
        return False


def migrate(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version TEXT PRIMARY KEY)")
    applied = {r[0] for r in conn.execute("SELECT version FROM schema_migrations")}
    for file in sorted(MIGRATIONS_DIR.glob("*.sql")):
        if file.stem in applied:
            continue
        sql = file.read_text(encoding="utf-8")
        # a migration that rebuilds a table says so on its first line: foreign keys are off while it runs (else
        # dropping the old table would cascade-delete every row that points at it), and checked right after
        rebuild = sql.startswith("-- foreign_keys: off")
        if rebuild:
            conn.execute("PRAGMA foreign_keys = OFF")
        try:
            conn.executescript("BEGIN;\n" + sql +
                               f"\nINSERT INTO schema_migrations(version) VALUES ('{file.stem}');\nCOMMIT;")
            if rebuild and conn.execute("PRAGMA foreign_key_check").fetchall():
                raise RuntimeError(f"migration {file.stem} left rows pointing at nothing")
        finally:
            if rebuild:
                conn.execute("PRAGMA foreign_keys = ON")


def init_storage() -> None:
    s = get_settings()
    s.data_dir.mkdir(parents=True, exist_ok=True)
    conn = connect()
    try:
        migrate(conn)
    finally:
        conn.close()
