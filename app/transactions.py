"""Everything that happened: spending, income, transfers. One row each, with at least one split for spending and income
(so every report can simply add up splits)."""
from dataclasses import dataclass, field
from datetime import date
from urllib.parse import urlencode

from . import categories as C
from .errors import Problem
from .periods import Period, parse_date
from .scope import Scope, fold

PAGE = 200
MOST = 10_000  # changed in one go


# ---------------------------------------------------------------- writing
def reindex(me: Scope, tx_id: int) -> None:
    r = me.row("""SELECT t.note, p.name AS payee,
                    (SELECT group_concat(s.note || ' ' || coalesce(c.name, ''), ' ') FROM tx_split s LEFT JOIN category c ON c.id = s.category_id WHERE s.tx_id = t.id) AS splits,
                    (SELECT group_concat(g.name, ' ') FROM tx_tag tt JOIN tag g ON g.id = tt.tag_id WHERE tt.tx_id = t.id) AS tags
                  FROM tx t LEFT JOIN payee p ON p.id = t.payee_id WHERE t.user_id = :me AND t.id = :id""", {"id": tx_id})
    me.conn.execute("DELETE FROM tx_fts WHERE rowid = ?", (tx_id,))
    me.conn.execute("INSERT INTO tx_fts(rowid, body) VALUES (?,?)", (tx_id, fold(" ".join(x or "" for x in r))))


def _account(me: Scope, id_, currently: int | None = None):
    acc = me.pick("account", id_)
    if acc["archived_at"] and acc["id"] != currently:
        raise Problem(f"“{acc['name']}” is put away. Bring it back first.")
    return acc


def _splits(me: Scope, form, kind: str, total: int, sign: int, currency: str) -> list[tuple[int | None, int, str]]:
    """Rows from the form's split_* fields, or one row for the whole amount."""
    def cat(id_):
        c = me.pick("category", id_, required=False)
        if c and c["kind"] != kind:
            raise Problem(f"“{c['name']}” is for {'spending' if c['kind'] == 'expense' else 'income'}.")
        return c["id"] if c else None

    amounts = form.getlist("split_amount") if hasattr(form, "getlist") else form.get("split_amount", [])
    if not any((a or "").strip() for a in amounts):
        return [(cat(form.get("category_id")), sign * total, "")]
    cats = form.getlist("split_category") if hasattr(form, "getlist") else form.get("split_category", [])
    notes = form.getlist("split_note") if hasattr(form, "getlist") else form.get("split_note", [])
    out = []
    for i, text in enumerate(amounts[:50]):
        if not (text or "").strip():
            continue
        out.append((cat(cats[i] if i < len(cats) else None), sign * me.parse(text, currency), (notes[i] if i < len(notes) else "").strip()[:200]))
    left = total - sum(abs(a) for _, a, _ in out)
    if left:
        raise Problem(f"the parts don't add up yet: {me.show(abs(left), currency=currency)} {'left to share out' if left > 0 else 'too much'}.")
    return out


def share(parts: list[int], total: int) -> list[int]:
    """The same parts of another total (in the main currency), adding up exactly."""
    whole, out, seen, given = sum(parts), [], 0, 0
    for n in parts:
        seen += n
        upto = round(total * seen / whole) if whole else 0
        out.append(upto - given)
        given = upto
    return out


def _worth(me: Scope, form, own: int, acc, day: date, old) -> int:
    """What an amount in another currency is in the main one: typed, as it was (when nothing changed), or by the day's rate."""
    typed = me.parse(form["base_amount"]) if (form.get("base_amount") or "").strip() else None
    was = abs(old["amount"]) if old else None
    if typed and typed != was:
        return typed
    if old and old["from_amount"] is not None and old["account_id"] == acc["id"] and old["date"] == day.isoformat():
        return was if abs(old["from_amount"]) == own else max(1, round(own * was / abs(old["from_amount"])))
    return max(1, me.convert(own, acc["currency"], day=day))


def save(me: Scope, form, tx_id: int | None = None) -> int:
    """Add or change a transaction. Call inside a transaction. `form` is form data or a plain dict."""
    old = me.one("tx", tx_id) if tx_id else None
    if old and old["kind"] == "adjustment":
        raise Problem("balance checks can't be edited, only deleted.")
    kind = form.get("kind") or "expense"
    if kind not in ("expense", "income", "transfer"):
        raise Problem("is it spending, income or a transfer?")
    if old and old["occurrence_id"] and kind != old["kind"]:
        raise Problem("this belongs to a repeating payment, so its type has to stay.")
    day = parse_date(form.get("date") or me.today.isoformat())
    acc = _account(me, form.get("account_id"), old["account_id"] if old else None)
    if form.get("main_currency"):  # from our own code, where amounts are always in the main one
        base = me.parse(form.get("amount"))
        form = {**form, "amount": me.plain(max(1, me.convert(base, me.currency, acc["currency"], day)), acc["currency"]), "base_amount": me.plain(base)}
    own = me.parse(form.get("amount"), acc["currency"])
    foreign = acc["currency"] != me.currency
    amount = _worth(me, form, own, acc, day, old) if foreign else own
    v = {"kind": kind, "date": day.isoformat(), "account_id": acc["id"], "note": (form.get("note") or "").strip()[:1000],
         "to_account_id": None, "to_amount": None, "payee_id": None, "from_amount": None}
    if kind == "transfer":
        to = _account(me, form.get("to_account_id"), old["to_account_id"] if old else None)
        if to["id"] == acc["id"]:
            raise Problem("a transfer needs two different accounts.")
        arrives = me.parse(form["to_amount"], to["currency"]) if (form.get("to_amount") or "").strip() and to["currency"] != acc["currency"] else None
        if to["currency"] == me.currency:
            amount = arrives or amount  # what really arrived is the best rate there is
            arrives = amount
        elif to["currency"] == acc["currency"]:
            arrives = own
        elif not arrives:
            arrives = max(1, me.convert(amount, me.currency, to["currency"], day))
        v.update(amount=amount, to_account_id=to["id"], to_amount=arrives, from_amount=own if foreign else None)
        splits = []
    else:
        sign = -1 if kind == "expense" and form.get("refund") == "1" else 1
        v.update(amount=sign * amount, payee_id=C.payee_id(me, form.get("payee")), from_amount=sign * own if foreign else None)
        parts = _splits(me, form, kind, own, sign, acc["currency"])
        if not old and len(parts) == 1 and not parts[0][0]:
            from .rules import find
            hit = find(me, form.get("payee"), kind)
            parts = [(hit["category_id"] if hit else None, *parts[0][1:])]
        worth = share([p[1] for p in parts], sign * amount) if foreign else [p[1] for p in parts]
        splits = [(c, w, note, n if foreign else None) for (c, n, note), w in zip(parts, worth)]
    if old:
        me.conn.execute("UPDATE tx SET updated_at = datetime('now') WHERE id = ?", (tx_id,))
        me.update("tx", tx_id, **v)
        me.conn.execute("DELETE FROM tx_split WHERE tx_id = ?", (tx_id,))
        me.conn.execute("DELETE FROM tx_tag WHERE tx_id = ?", (tx_id,))
    else:
        tx_id = me.insert("tx", **v)
    me.conn.executemany("INSERT INTO tx_split(tx_id, category_id, amount, note, from_amount) VALUES (?,?,?,?,?)", [(tx_id, *s) for s in splits])
    me.conn.executemany("INSERT INTO tx_tag(tx_id, tag_id) VALUES (?,?)", [(tx_id, g) for g in C.tag_ids(me, form.get("tags"))])
    reindex(me, tx_id)
    if old:
        _settle(me, old["occurrence_id"])
    return tx_id


def _settle(me: Scope, occurrence_id: int | None) -> None:
    if occurrence_id:
        from .schedules import resettle
        resettle(me, occurrence_id)


def trash(me: Scope, tx_id: int, gone: bool = True) -> None:
    """To the trash, or back from it. A payment ticked with this transaction becomes unpaid (or paid) again."""
    t = me.one("tx", tx_id)
    me.conn.execute("UPDATE tx SET deleted_at = CASE WHEN ? THEN datetime('now') END WHERE id = ?", (gone, tx_id))
    if (t["deleted_at"] is None) == gone:  # (only when it really went or came back)
        from .goals import recheck
        recheck(me, tx_id, gone)
    _settle(me, t["occurrence_id"])


def purge_trash(conn, days: int) -> int:
    return conn.execute("DELETE FROM tx WHERE deleted_at < datetime('now', ?)", (f"-{int(days)} days",)).rowcount


def matching(me: Scope, f: "Filter") -> list[int]:
    """Every transaction of a filtered list, not only the page that's open."""
    return [r[0] for r in me.rows(f"SELECT t.id FROM tx t WHERE {' AND '.join(f.where)} ORDER BY t.id", f.args)]


def same_name(me: Scope, t, only_open: bool = False) -> list[int]:
    """The others from the same shop (or person) that could get this one's category. Ones split into parts stay out."""
    if not t["payee_id"] or t["kind"] not in ("expense", "income"):
        return []
    return [r[0] for r in me.rows(f"""SELECT t.id FROM tx t JOIN tx_split s ON s.tx_id = t.id WHERE t.user_id = :me AND t.deleted_at IS NULL AND t.payee_id = :p AND t.kind = :k AND t.id != :id
                                      GROUP BY t.id HAVING count(*) = 1 {'AND max(s.category_id) IS NULL' if only_open else ''}""", {"p": t["payee_id"], "k": t["kind"], "id": t["id"]})]


def bulk(me: Scope, ids: list, action: str, form) -> int:
    if len(ids) > MOST:
        raise Problem(f"that's more than {MOST:,} at once. Pick a shorter time, please.")
    rows = [me.one("tx", i) for i in ids]
    if not rows:
        raise Problem("tick some transactions first.")
    n = 0
    if action == "delete":
        for t in rows:
            trash(me, t["id"])
        return len(rows)
    if action == "category":
        if form.get("category_id") == "?":
            raise Problem("pick a category first.")
        cat = me.pick("category", form.get("category_id"), required=False)
        for t in rows:
            if t["kind"] not in ("expense", "income") or (cat and cat["kind"] != t["kind"]):
                continue
            if me.conn.execute("SELECT count(*) FROM tx_split WHERE tx_id = ?", (t["id"],)).fetchone()[0] > 1:
                continue  # split into parts by hand: that work isn't thrown away
            me.conn.execute("DELETE FROM tx_split WHERE tx_id = ?", (t["id"],))
            me.conn.execute("INSERT INTO tx_split(tx_id, category_id, amount, from_amount) VALUES (?,?,?,?)", (t["id"], cat["id"] if cat else None, t["amount"], t["from_amount"]))
            n += 1
    elif action == "tag":
        tags = C.tag_ids(me, form.get("tags"))
        if not tags:
            raise Problem("type a tag first.")
        for t in rows:
            me.conn.executemany("INSERT OR IGNORE INTO tx_tag(tx_id, tag_id) VALUES (?,?)", [(t["id"], g) for g in tags])
            n += 1
    elif action == "account":
        acc = _account(me, form.get("account_id"))
        for t in rows:
            if t["to_account_id"] == acc["id"] or t["kind"] == "adjustment":
                continue  # a balance check belongs to the account it corrected
            own = me.convert(t["amount"], me.currency, acc["currency"], date.fromisoformat(t["date"])) if acc["currency"] != me.currency else None
            me.update("tx", t["id"], account_id=acc["id"], from_amount=own)
            parts = me.conn.execute("SELECT id, amount FROM tx_split WHERE tx_id = ? ORDER BY id", (t["id"],)).fetchall()
            for s, part in zip(parts, share([s["amount"] for s in parts], own) if own is not None else [None] * len(parts)):
                me.conn.execute("UPDATE tx_split SET from_amount = ? WHERE id = ?", (part, s["id"]))
            n += 1
    else:
        raise Problem("pick what to do with them.")
    for t in rows:
        reindex(me, t["id"])
    return n


# ---------------------------------------------------------------- reading
def details(me: Scope, rows) -> list[dict]:
    """Rows of tx with their names, splits and tags."""
    out = [dict(r) for r in rows]
    if not out:
        return out
    ids = [r["id"] for r in out]
    accounts = {a["id"]: a for a in me.rows("SELECT id, name, color, kind, currency FROM account WHERE user_id = :me")}
    names = {p["id"]: p["name"] for p in me.rows("SELECT id, name FROM payee WHERE user_id = :me")}
    splits, tags = {}, {}
    for i in range(0, len(ids), 500):
        part = ids[i:i + 500]
        marks = ",".join("?" * len(part))
        for s in me.conn.execute(f"""SELECT s.*, c.name AS cat, c.icon, c.color FROM tx_split s LEFT JOIN category c ON c.id = s.category_id
                                     WHERE s.tx_id IN ({marks}) ORDER BY s.id""", part):
            splits.setdefault(s["tx_id"], []).append(s)
        for g in me.conn.execute(f"SELECT tt.tx_id, g.* FROM tx_tag tt JOIN tag g ON g.id = tt.tag_id WHERE tt.tx_id IN ({marks}) ORDER BY g.name", part):
            tags.setdefault(g["tx_id"], []).append(g)
    for r in out:
        r.update(account=accounts.get(r["account_id"]), to_account=accounts.get(r["to_account_id"]),
                 payee=names.get(r["payee_id"], ""), splits=splits.get(r["id"], []), tags=tags.get(r["id"], []))
        first = r["splits"][0] if r["splits"] else None
        r["title"] = r["payee"] or (first["cat"] if first and first["cat"] else "") or \
            {"transfer": "transfer", "adjustment": "balance check", "income": "income"}.get(r["kind"], "spending")
    return out


def get(me: Scope, tx_id: int) -> dict:
    return details(me, [me.one("tx", tx_id)])[0]


def _int(v) -> int | None:
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


@dataclass
class Filter:
    """What the spending page is showing. Built from the URL, so a filtered list can be bookmarked."""
    period: Period
    q: str = ""
    kind: str = ""
    category: int | None = None
    account: int | None = None
    tag: int | None = None
    low: str = ""
    high: str = ""
    start: str = ""
    end: str = ""
    none: bool = False          # "no category yet"
    everywhere: bool = False    # all time instead of one month
    trash: bool = False
    page: int = 1
    where: list = field(default_factory=list)
    args: dict = field(default_factory=dict)

    @classmethod
    def read(cls, me: Scope, p) -> "Filter":
        try:
            period = me.period(p.get("m"))
        except Problem:
            period = me.period()
        kind = p.get("kind") if p.get("kind") in ("expense", "income", "transfer", "adjustment") else ""
        f = cls(period, (p.get("q") or "").strip()[:100], kind, _int(p.get("category")), _int(p.get("account")), _int(p.get("tag")),
                (p.get("low") or "").strip()[:20], (p.get("high") or "").strip()[:20], none=p.get("none") == "1",
                everywhere=p.get("all") == "1", trash=p.get("trash") == "1", page=max(1, min(_int(p.get("page")) or 1, 10_000)))
        for table in ("account", "category"):
            if getattr(f, table):
                me.one(table, getattr(f, table))  # someone else's: there's no such thing
        for name in ("start", "end"):
            try:
                setattr(f, name, parse_date(p.get(name)).isoformat())
            except Problem:
                pass
        f._build(me)
        return f

    @property
    def active(self) -> bool:
        return bool(self.q or self.kind or self.category or self.account or self.tag or self.low or self.high or self.none)

    def _build(self, me: Scope) -> None:
        w, a = self.where, self.args
        w += ["t.user_id = :me", "t.deleted_at IS NOT NULL" if self.trash else "t.deleted_at IS NULL"]
        if self.start or self.end:
            if self.start:
                w.append("t.date >= :start")
            if self.end:
                w.append("t.date <= :end")
            a.update(start=self.start, end=self.end)
        elif not self.everywhere and not self.trash:
            w.append("t.date BETWEEN :start AND :end")
            a.update(start=self.period.start.isoformat(), end=self.period.end.isoformat())
        words = [x for x in "".join(ch if ch.isalnum() else " " for ch in fold(self.q)).split()]
        if words:
            w.append("t.id IN (SELECT rowid FROM tx_fts WHERE tx_fts MATCH :q)")
            a["q"] = " ".join(f'"{x}"*' for x in words)
        if self.kind:
            w.append("t.kind = :kind")
            a["kind"] = self.kind
        if self.account:
            w.append("(t.account_id = :account OR t.to_account_id = :account)")
            a["account"] = self.account
        if self.tag:
            w.append("EXISTS (SELECT 1 FROM tx_tag WHERE tx_id = t.id AND tag_id = :tag)")
            a["tag"] = self.tag
        self.cats = ""
        if self.category:
            self.cats = ",".join(map(str, C.family(me, self.category))) or "NULL"
            w.append(f"EXISTS (SELECT 1 FROM tx_split WHERE tx_id = t.id AND category_id IN ({self.cats}))")
        elif self.none:
            w.append("t.kind IN ('expense','income') AND EXISTS (SELECT 1 FROM tx_split WHERE tx_id = t.id AND category_id IS NULL)")
        for name, op in (("low", ">="), ("high", "<=")):
            if getattr(self, name):
                try:
                    a[name] = me.parse(getattr(self, name), zero=True)
                    w.append(f"abs(t.amount) {op} :{name}")
                except Problem:
                    setattr(self, name, "")

    def url(self, **changes) -> str:
        v = {"m": self.period.key, "q": self.q, "kind": self.kind, "category": self.category, "account": self.account, "tag": self.tag,
             "low": self.low, "high": self.high, "start": self.start, "end": self.end, "none": "1" if self.none else "",
             "all": "1" if self.everywhere else "", "trash": "1" if self.trash else "", **changes}
        return "/transactions?" + urlencode({k: x for k, x in v.items() if x not in (None, "")})


def search(me: Scope, f: Filter) -> tuple[list[dict], bool]:
    """This page of transactions, newest first, and whether there are more."""
    rows = me.rows(f"SELECT t.* FROM tx t WHERE {' AND '.join(f.where)} ORDER BY t.date DESC, t.id DESC LIMIT :n OFFSET :skip",
                   {**f.args, "n": PAGE + 1, "skip": (f.page - 1) * PAGE})
    return details(me, rows[:PAGE]), len(rows) > PAGE


def totals(me: Scope, f: Filter) -> dict:
    """Spent and received over the whole filtered list (not just the page). With a category filter only the parts in
    that category count."""
    only = f" AND s.category_id IN ({f.cats})" if f.category else (" AND s.category_id IS NULL" if f.none else "")
    r = me.row(f"""SELECT coalesce(sum(CASE WHEN t.kind = 'expense' THEN s.amount END), 0) AS spent,
                          coalesce(sum(CASE WHEN t.kind = 'income' THEN s.amount END), 0) AS received
                   FROM tx t JOIN tx_split s ON s.tx_id = t.id {only} WHERE {' AND '.join(f.where)}""", f.args)
    n = me.value(f"SELECT count(*) FROM tx t WHERE {' AND '.join(f.where)}", f.args)
    return {"spent": r["spent"], "received": r["received"], "n": n}


def by_day(rows: list[dict]) -> list[tuple[str, int, list[dict]]]:
    days: dict[str, list[dict]] = {}
    for r in rows:
        days.setdefault(r["date"], []).append(r)
    return [(d, sum(r["amount"] for r in rs if r["kind"] == "expense"), rs) for d, rs in days.items()]


def month_totals(me: Scope, p: Period) -> dict:
    """What came in and went out in a month, with what's written down for its later days: that money is spoken for."""
    r = me.row("""SELECT coalesce(sum(CASE WHEN kind = 'expense' THEN amount END), 0) AS spent,
                         coalesce(sum(CASE WHEN kind = 'income' THEN amount END), 0) AS received
                  FROM tx WHERE user_id = :me AND deleted_at IS NULL AND date BETWEEN :a AND :b""",
               {"a": p.start.isoformat(), "b": p.end.isoformat()})
    return {"spent": r["spent"], "received": r["received"], "saved": r["received"] - r["spent"]}


def heat(me: Scope, p: Period) -> list[dict | None]:
    """The month as a calendar: each day's spending and a shade from 0 (nothing) to 4 (this month's busiest days).
    None fills the gap before the first day."""
    got = {r["date"]: r["n"] for r in me.rows(
        """SELECT date, sum(amount) AS n FROM tx WHERE user_id = :me AND deleted_at IS NULL AND kind = 'expense'
           AND date BETWEEN :a AND :b GROUP BY date""", {"a": p.start.isoformat(), "b": p.end.isoformat()})}
    ranked = sorted(v for v in got.values() if v > 0)
    out: list[dict | None] = [None] * ((p.start.weekday() - me.week_start) % 7)
    for i in range(p.days):
        d = date.fromordinal(p.start.toordinal() + i)
        spent = got.get(d.isoformat(), 0)
        level = 1 + min(3, 4 * sum(v < spent for v in ranked) // len(ranked)) if spent > 0 else 0
        out.append({"date": d, "spent": spent, "level": level, "future": d > me.today, "today": d == me.today})
    return out


def favourites(me: Scope, limit: int = 6) -> list[dict]:
    """Things bought often: the same payee for the same amount, three times or more in the last 90 days."""
    return [dict(r) for r in me.rows(
        """SELECT f.payee, f.amount, (SELECT s.category_id FROM tx_split s WHERE s.tx_id = f.last LIMIT 1) AS category_id
           FROM (SELECT p.name AS payee, t.amount, count(*) AS n, max(t.id) AS last FROM tx t JOIN payee p ON p.id = t.payee_id
           WHERE t.user_id = :me AND t.deleted_at IS NULL AND t.kind = 'expense' AND t.amount > 0 AND t.occurrence_id IS NULL AND t.planned = 0 AND t.from_amount IS NULL
             AND t.date >= date(:today, '-90 days')
           GROUP BY t.payee_id, t.amount HAVING count(*) >= 3 ORDER BY n DESC, p.name LIMIT :n) f""",
        {"today": me.today.isoformat(), "n": limit})]
