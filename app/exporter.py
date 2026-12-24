"""Everything out, and back in: a CSV of transactions for a spreadsheet, and one zip with all of a person's data that another
(empty) account can take in, here or on another server."""
import csv
import io
import json
import re
import zipfile
from datetime import date

from . import receipts
from .errors import Problem
from .money import CURRENCIES, plain
from .scope import Scope

# parents first. Each column that points somewhere, and where to
TABLES: dict[str, dict[str, str]] = {
    "category": {"parent_id": "category"}, "tag": {}, "payee": {}, "account": {"part_of": "account"},
    "schedule": {"account_id": "account", "to_account_id": "account", "category_id": "category"}, "schedule_price": {"schedule_id": "schedule"},
    "occurrence": {"schedule_id": "schedule"}, "tx": {"account_id": "account", "to_account_id": "account", "payee_id": "payee", "occurrence_id": "occurrence"},
    "tx_split": {"tx_id": "tx", "category_id": "category"}, "tx_tag": {"tx_id": "tx", "tag_id": "tag"},
    "budget": {"category_id": "category"}, "budget_override": {"budget_id": "budget"},
    "goal": {"account_id": "account", "auto_schedule_id": "schedule", "used_tx_id": "tx"}, "goal_entry": {"goal_id": "goal", "tx_id": "tx"},
    "wish": {}, "rule": {"category_id": "category", "other_account_id": "account"}, "my_rate": {}, "stretch": {}, "receipt": {"tx_id": "tx"}}
SKIP = {"tx": {"import_id"}}
PREFS = ("currency", "number_format", "timezone", "month_start_day", "week_start")
MAX_ENTRY = 200_000_000


class NoRate(Problem):
    """A currency of the file has no exchange rate here: every page showing it would fail."""


# ---------------------------------------------------------------- a spreadsheet
def safe_cell(text: str) -> str:
    """A name that starts like a formula would be run by Excel."""
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def transactions_csv(me: Scope, f) -> str:
    """The filtered list, one line per part, so every column adds up. Spending is negative."""
    from . import transactions as T
    rows = T.details(me, me.rows(f"SELECT t.* FROM tx t WHERE {' AND '.join(f.where)} ORDER BY t.date, t.id", f.args))
    out = io.StringIO()
    w = csv.writer(out, delimiter=";" if me.fmt == "eu" else ",", lineterminator="\r\n")
    w.writerow(["date", "type", "name", "category", f"amount ({me.currency})", "account", "to account", "in the account's currency", "currency", "note", "tags"])
    num = lambda n, c: plain(n, c, me.fmt, group=False).replace("−", "-")
    for t in rows:
        sign = -1 if t["kind"] == "expense" else 1
        tags = " ".join("#" + g["name"] for g in t["tags"])
        for s in t["splits"] or [None]:
            base, own = (s["amount"], s["from_amount"]) if s else (t["amount"], t["from_amount"])
            cur = t["account"]["currency"]
            w.writerow([t["date"], {"expense": "spending", "adjustment": "balance check"}.get(t["kind"], t["kind"]), safe_cell(t["payee"]), safe_cell((s["cat"] or "") if s else ""),
                        num(sign * base, me.currency), safe_cell(t["account"]["name"]), safe_cell(t["to_account"]["name"]) if t["to_account"] else "",
                        num(sign * (own if own is not None else base), cur), cur, safe_cell(" · ".join(x for x in (t["note"], s["note"] if s else "") if x)), safe_cell(tags)])
    return "\ufeff" + out.getvalue()


# ---------------------------------------------------------------- all of it
def _rows(me: Scope, name: str):
    if name in ("schedule_price", "tx_split", "tx_tag", "budget_override", "goal_entry"):
        col, parent = next(iter(TABLES[name].items()))
        return me.rows(f"SELECT x.* FROM {name} x JOIN {parent} p ON p.id = x.{col} WHERE p.user_id = :me ORDER BY x.rowid")
    return me.rows(f"SELECT * FROM {name} WHERE user_id = :me ORDER BY {'currency' if name == 'my_rate' else 'id'}")


def everything(me: Scope) -> dict:
    out = {"yukidama": 1, "made_on": me.today.isoformat(), "prefs": {k: v for k in PREFS if (v := (me.user.prefs or {}).get(k)) is not None}, "tables": {}}
    out["prefs"].setdefault("currency", me.currency)
    for name in TABLES:
        drop = {"user_id"} | SKIP.get(name, set())
        out["tables"][name] = [{k: r[k] for k in r.keys() if k not in drop} for r in _rows(me, name)]
    return out


def write_zip(me: Scope, target) -> None:
    data = everything(me)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("yukidama.json", json.dumps(data, ensure_ascii=False, indent=1))
        for r in data["tables"]["receipt"]:
            f = receipts.folder() / r["file"]
            if f.exists():
                z.write(f, f"receipts/{r['file']}", zipfile.ZIP_STORED)


ISO = re.compile(r"^\d{4}-\d\d-\d\d( \d\d:\d\d:\d\d)?$")


def _check(table: str, col: str, kind: str, value):
    """Nothing goes in that the app itself couldn't have written."""
    if value is None:
        return None
    if kind in ("INTEGER", "REAL"):
        ok = isinstance(value, (int, float) if kind == "REAL" else int) and not isinstance(value, bool) and abs(value) < 10 ** 15
    else:
        ok = isinstance(value, str) and len(value) <= 2000
        if ok and value and (col.endswith(("_on", "_at", "_from", "_date", "_due")) or col == "date"):
            ok = bool(ISO.match(value))
            date.fromisoformat(value[:10])
        if ok and value and col == "url":
            ok = value.lower().startswith(("https://", "http://"))
        if ok and col == "currency":
            ok = value in CURRENCIES
        if ok and col in ("from_month", "to_month", "month") and value:
            ok = bool(re.match(r"^\d{4}-(0[1-9]|1[0-2])$", value))
        if ok and col in ("icon", "color"):
            ok = bool(re.match(r"^[a-z-]{1,20}$", value))
    if not ok:
        raise ValueError(f"{table}.{col}")
    return value


def bring_in(me: Scope, raw) -> int:
    """Fill an empty account from such a zip. Call inside a transaction: when anything is wrong, nothing is kept."""
    if me.value("SELECT count(*) FROM account WHERE user_id = :me"):
        raise Problem("this only works in an account that's still empty, so nothing gets mixed up.")
    files = []
    try:
        with zipfile.ZipFile(raw) as z:
            info = z.getinfo("yukidama.json")
            if info.file_size > MAX_ENTRY:
                raise ValueError("too big")
            data = json.loads(z.read(info))
            if data.get("yukidama") != 1:
                raise ValueError("version")
            currency = data["prefs"]["currency"]
            if currency not in CURRENCIES:
                raise ValueError("currency")
            for name in ("category", "tag", "payee"):  # what the first visit may have put there
                me.conn.execute(f"DELETE FROM {name} WHERE user_id = ?", (me.uid,))
            ids: dict[str, dict[int, int]] = {n: {} for n in TABLES}
            total = 0
            for name, links in TABLES.items():
                cols = {c["name"]: c["type"].split("(")[0].upper() for c in me.conn.execute(f"PRAGMA table_info({name})")}
                own = "user_id" in cols
                rows = data["tables"].get(name, [])
                if name == "category":
                    rows = sorted(rows, key=lambda r: r["parent_id"] is not None)
                if name == "account":
                    rows = sorted(rows, key=lambda r: r.get("part_of") is not None)
                for r in rows:
                    v = {k: _check(name, k, cols[k], x) for k, x in r.items() if k in cols and k not in {"user_id", "id"} | SKIP.get(name, set())}
                    for col, parent in links.items():
                        if v.get(col) is not None:
                            v[col] = ids[parent][v[col]]
                    if name == "receipt":
                        got = _receipt(me, z, r["file"], v)
                        if got:
                            files.append(got)
                            total += 1
                        continue
                    if own:
                        v["user_id"] = me.uid
                    new = me.conn.execute(f"INSERT INTO {name} ({', '.join(v)}) VALUES ({', '.join('?' * len(v))})", tuple(v.values())).lastrowid
                    if "id" in r:
                        ids[name][r["id"]] = new
                    total += 1
            _entries_follow(me, ids)
            from .people import set_prefs
            from .transactions import reindex
            for i in ids["tx"].values():
                reindex(me, i)
            set_prefs(me.conn, me.user, onboarded=True, **{k: data["prefs"][k] for k in PREFS if k in data["prefs"]})
            me.conn.execute("UPDATE user SET synced_on = NULL WHERE id = ?", (me.uid,))
            from .rates import per_unit
            me._rates.clear()
            for (c,) in me.rows("SELECT currency FROM account WHERE user_id = :me UNION SELECT currency FROM schedule WHERE user_id = :me AND currency IS NOT NULL"):
                if per_unit(me, c) is None:
                    raise NoRate(f"there's no exchange rate for {c} here yet, and Kutup couldn't look it up. Try again a bit later.")
            return total
    except Problem:
        _forget(files)
        raise
    except Exception:
        _forget(files)
        raise Problem("Kutup can't use that file. It has to be the zip from “all my data”, unchanged.")


def _receipt(me: Scope, z, name: str, v: dict):
    try:
        info = z.getinfo(f"receipts/{name}")
    except KeyError:
        return None  # the photo wasn't in the zip
    if info.file_size > receipts.MAX_FILE:
        raise ValueError("receipt")
    if v.get("tx_id") is None:
        return None
    id_ = receipts.add(me, v["tx_id"], z.read(info))
    return receipts.folder() / me.one("receipt", id_)["file"]


def _forget(files) -> None:
    for f in files:
        f.unlink(missing_ok=True)


def _entries_follow(me: Scope, ids: dict) -> None:
    """Goal entries made on a payday remember the payment's number; the numbers are new here."""
    for e in me.rows("SELECT e.id, e.source FROM goal_entry e JOIN goal g ON g.id = e.goal_id WHERE g.user_id = :me AND e.source LIKE 'occ:%'"):
        new = ids["occurrence"].get(int(e["source"][4:]))
        me.conn.execute("UPDATE goal_entry SET source = ? WHERE id = ?", (f"occ:{new}" if new else f"gone:{e['id']}", e["id"]))
