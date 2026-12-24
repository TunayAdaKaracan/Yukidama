"""Exchange rates from the European Central Bank: one public file a day, downloaded whole, so nothing about anyone is sent.
Only fetched when somebody uses a second currency. A rate typed by hand wins; the last known one is used when the bank can't be reached."""
import csv
import io
import logging
import threading
import urllib.request
import zipfile
from datetime import date, timedelta
from xml.etree import ElementTree

from .config import get_settings
from .db import connect, tx
from .errors import Problem
from .money import CURRENCIES, decimals

log = logging.getLogger("kutup.rates")
BASE = "https://www.ecb.europa.eu/stats/eurofxref/"
SINCE = "2015-01-01"
MAX_BYTES = 5_000_000
_busy = threading.Lock()


def _get(name: str) -> bytes:
    req = urllib.request.Request(BASE + name, headers={"User-Agent": "Yukidama"})
    with urllib.request.urlopen(req, timeout=10) as r:
        got = r.read(MAX_BYTES + 1)
    if len(got) > MAX_BYTES:
        raise ValueError("the rates file is far too big")
    return got


def read_xml(raw: bytes) -> list[tuple[str, str, float]]:
    if b"<!DOCTYPE" in raw or b"<!ENTITY" in raw:
        raise ValueError("that's not a rates file")
    out = []
    for day in ElementTree.fromstring(raw).iter():
        if "time" in day.attrib:
            when = date.fromisoformat(day.attrib["time"]).isoformat()
            out += [(c.attrib["currency"], when, float(c.attrib["rate"])) for c in day if c.attrib.get("currency") in CURRENCIES]
    return out


def read_csv(text: str) -> list[tuple[str, str, float]]:
    rows = csv.reader(io.StringIO(text))
    head = [h.strip() for h in next(rows)]
    keep = [(i, c) for i, c in enumerate(head) if c in CURRENCIES]
    out = []
    for r in rows:
        if r and r[0] >= SINCE:
            when = date.fromisoformat(r[0]).isoformat()
            out += [(c, when, float(r[i])) for i, c in keep if i < len(r) and r[i].strip() not in ("", "N/A")]
    return out


def _save(conn, rows) -> int:
    rows = [r for r in rows if r[2] > 0]
    with tx(conn):
        conn.executemany("INSERT INTO fx_rate(currency, date, per_eur) VALUES (?,?,?) ON CONFLICT DO UPDATE SET per_eur = excluded.per_eur", rows)
    return len(rows)


def refresh(conn, today: date | None = None) -> bool:
    """Bring the rates up to date. True when there are some to work with. Never inside a transaction (it waits for the network)."""
    today = today or date.today()
    if not get_settings().rates_auto:
        return False
    with _busy:
        last = conn.execute("SELECT max(date) FROM fx_rate").fetchone()[0]
        if last and last >= (today - timedelta(days=1)).isoformat():
            return True
        try:
            if last and last >= (today - timedelta(days=85)).isoformat():
                _save(conn, read_xml(_get("eurofxref-hist-90d.xml")))
            else:
                z = zipfile.ZipFile(io.BytesIO(_get("eurofxref-hist.zip")))
                info = z.infolist()[0]
                if info.file_size > 50_000_000:
                    raise ValueError("the rates file is far too big")
                _save(conn, read_csv(z.read(info).decode()))
            return True
        except Exception as e:
            log.warning("no new exchange rates: %s", e)
            return bool(last)


def tick() -> None:
    """From the hourly job: only when someone needs them."""
    conn = connect()
    try:
        if conn.execute("""SELECT 1 FROM account a JOIN user u ON u.id = a.user_id WHERE a.currency != coalesce(json_extract(u.prefs_json, '$.currency'), ?)
                           UNION ALL SELECT 1 FROM schedule WHERE currency IS NOT NULL LIMIT 1""", (get_settings().default_currency,)).fetchone():
            refresh(conn)
    finally:
        conn.close()


# ---------------------------------------------------------------- one person's view
def per_unit(me, currency: str, day: date | None = None) -> float | None:
    """How much of the person's main currency one unit costs. Without a rate for that day, the nearest one before it (or the first one there is)."""
    if currency == me.currency:
        return 1.0
    key = (currency, day)
    if key not in me._rates:
        mine = me.value("SELECT rate FROM my_rate WHERE user_id = :me AND currency = :c", {"c": currency})
        if mine is None:
            a, b = _per_eur(me.conn, currency, day), _per_eur(me.conn, me.currency, day)
            mine = b / a if a and b else None
        me._rates[key] = mine
    return me._rates[key]


def _per_eur(conn, currency: str, day: date | None) -> float | None:
    if currency == "EUR":
        return 1.0
    r = conn.execute("SELECT per_eur FROM fx_rate WHERE currency = ? AND date <= ? ORDER BY date DESC LIMIT 1", (currency, (day or date.max).isoformat())).fetchone() or \
        conn.execute("SELECT per_eur FROM fx_rate WHERE currency = ? ORDER BY date LIMIT 1", (currency,)).fetchone()
    return r[0] if r else None


def convert(me, amount: int, a: str, b: str, day: date | None = None) -> int:
    if a == b:
        return amount
    x, y = per_unit(me, a, day), per_unit(me, b, day)
    if x is None or y is None:
        raise Problem(f"there's no exchange rate for {a if x is None else b} yet. Type one in settings → currencies.")
    return round(amount * x / y * 10 ** (decimals(b) - decimals(a)))


def ready(me, currency: str, typed: str = "") -> None:
    """Before something in another currency is made: is there a rate? Fetches it if needed (so: not inside a transaction)."""
    if currency == me.currency:
        return
    if currency not in CURRENCIES:
        raise Problem("pick one of the currencies.")
    if (typed or "").strip():
        set_mine(me, currency, typed)
    elif per_unit(me, currency) is None:
        me._rates.clear()
        refresh(me.conn, me.today)
        if per_unit(me, currency) is None:
            raise Problem(f"Kutup couldn't look up the rate for {currency}. Type it yourself: how many {me.currency} is 1 {currency}?")


def set_mine(me, currency: str, text: str) -> None:
    """A rate by hand; an empty one goes back to the official rate."""
    me._rates.clear()
    text = (text or "").strip().replace(",", ".")
    if not text:
        held = me.value("SELECT count(*) FROM account WHERE user_id = :me AND currency = :c", {"c": currency}) + \
            me.value("SELECT count(*) FROM schedule WHERE user_id = :me AND currency = :c", {"c": currency})
        if held and not (_per_eur(me.conn, currency, None) and _per_eur(me.conn, me.currency, None)):
            raise Problem(f"there's no official rate for {currency} yet, so yours stays until there is one.")
        me.conn.execute("DELETE FROM my_rate WHERE user_id = ? AND currency = ?", (me.uid, currency))
        return
    try:
        rate = float(text)
    except ValueError:
        rate = 0
    if currency not in CURRENCIES or not 1e-6 < rate < 1e6:
        raise Problem("a rate is a number like 0,92.")
    me.conn.execute("INSERT INTO my_rate VALUES (?,?,?) ON CONFLICT DO UPDATE SET rate = excluded.rate", (me.uid, currency, rate))


def in_use(me) -> list[dict]:
    """The other currencies this person has, for the settings page."""
    mine = {r["currency"]: r["rate"] for r in me.rows("SELECT * FROM my_rate WHERE user_id = :me")}
    codes = {r[0] for r in me.rows("SELECT currency FROM account WHERE user_id = :me UNION SELECT currency FROM schedule WHERE user_id = :me AND currency IS NOT NULL")} | set(mine)
    last = me.conn.execute("SELECT max(date) FROM fx_rate").fetchone()[0]
    return [{"code": c, "rate": per_unit(me, c), "mine": mine.get(c), "date": last} for c in sorted(codes - {me.currency})]
