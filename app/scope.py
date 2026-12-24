"""One person's view of the database. Every read and write of someone's money goes through a Scope, which adds
`user_id = ?` itself, so a forgotten check can't show one person another person's data.

Tables without a user_id (splits, prices, overrides) are only ever reached through a parent row fetched here."""
import sqlite3
from datetime import date, datetime
from zoneinfo import ZoneInfo

from . import money
from .config import get_settings
from .errors import Problem
from .periods import Period

TABLES = {"account": "account", "category": "category", "tag": "tag", "payee": "payee", "tx": "transaction",
          "schedule": "payment", "occurrence": "payment", "budget": "budget",
          "goal": "goal", "wish": "wish", "rule": "rule", "import_batch": "import", "receipt": "receipt", "api_key": "key",
          "notification": "reminder", "stretch": "plan"}


class Missing(Exception):
    """No such thing, or it's someone else's: both look the same (a 404)."""


class Scope:
    def __init__(self, conn: sqlite3.Connection, user):
        self.conn, self.user, self.uid = conn, user, user.id
        self._rates: dict = {}  # exchange rates looked up during this request
        self.memo: dict = {}  # things worked out during this request (see wallets.list_accounts)
        p, s = user.prefs or {}, get_settings()
        self.currency = p.get("currency") or s.default_currency
        self.fmt = p.get("number_format") or s.default_number_format
        self.start_day = int(p.get("month_start_day") or 1)
        self.week_start = int(p.get("week_start") or 0)  # 0 = Monday, 6 = Sunday
        try:
            self.tz = ZoneInfo(p.get("timezone") or s.timezone)
        except Exception:
            self.tz = s.tz

    # ---- dates and money, the way this person likes them
    @property
    def today(self) -> date:
        return datetime.now(self.tz).date()

    def period(self, key: str | None = None) -> Period:
        return Period(key, self.start_day) if key else Period.of(self.today, self.start_day)

    def show(self, amount: int, sign: bool = False, currency: str | None = None) -> str:
        return money.show(amount, currency or self.currency, self.fmt, sign)

    def plain(self, amount: int, currency: str | None = None) -> str:
        """The way it's typed into a form."""
        return money.plain(amount, currency or self.currency, self.fmt, group=False).replace("−", "-")

    def parse(self, text, currency: str | None = None, **kw) -> int:
        return money.parse(text, currency or self.currency, self.fmt, **kw)

    def convert(self, amount: int, a: str, b: str | None = None, day: date | None = None) -> int:
        """From one currency to another (the main one, unless said otherwise) at that day's rate."""
        from .rates import convert
        return convert(self, amount, a, b or self.currency, day)

    # ---- rows
    def rows(self, sql: str, *args) -> list[sqlite3.Row]:
        """A query that names :me. Refused without it, on purpose."""
        if ":me" not in sql:
            raise RuntimeError("a query about someone's data must filter by :me")
        named = args[0] if args else {}
        return self.conn.execute(sql, {"me": self.uid, **named}).fetchall()

    def row(self, sql: str, *args):
        got = self.rows(sql, *args)
        return got[0] if got else None

    def value(self, sql: str, *args):
        r = self.row(sql, *args)
        return r[0] if r else None

    def one(self, table: str, id_) -> sqlite3.Row:
        assert table in TABLES
        try:
            id_ = int(id_)
        except (TypeError, ValueError):
            raise Missing()
        r = self.conn.execute(f"SELECT * FROM {table} WHERE id = ? AND user_id = ?", (id_, self.uid)).fetchone()
        if r is None:
            raise Missing()
        return r

    def pick(self, table: str, id_, required: bool = True):
        """An id that came from a form: the row, or None when it's empty and that's fine."""
        if id_ in (None, "", "0", 0):
            if required:
                raise Problem(f"pick {'an' if table == 'account' else 'a'} {TABLES[table]} first.")
            return None
        return self.one(table, id_)

    def insert(self, table: str, **values) -> int:
        assert table in TABLES
        values["user_id"] = self.uid
        cols = ", ".join(values)
        return self.conn.execute(f"INSERT INTO {table} ({cols}) VALUES ({', '.join('?' * len(values))})",
                                 tuple(values.values())).lastrowid

    def update(self, table: str, id_: int, **values) -> None:
        assert table in TABLES and "user_id" not in values
        n = self.conn.execute(f"UPDATE {table} SET {', '.join(f'{k} = ?' for k in values)} WHERE id = ? AND user_id = ?",
                              (*values.values(), id_, self.uid)).rowcount
        if not n:
            raise Missing()

    def delete(self, table: str, id_: int) -> None:
        assert table in TABLES
        if not self.conn.execute(f"DELETE FROM {table} WHERE id = ? AND user_id = ?", (id_, self.uid)).rowcount:
            raise Missing()


def fold(text: str) -> str:
    """For comparing names: ignores case, and treats Turkish ı/İ as i."""
    return " ".join((text or "").replace("İ", "i").replace("ı", "i").casefold().split())
