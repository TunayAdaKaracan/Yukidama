"""Bank files (CSV). Three steps: read the file and guess its columns, show what would happen, then do it. An import can be
undone as a whole, and the same file twice adds nothing twice."""
import csv
import hashlib
import io
import json
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from . import categories as C
from . import quickadd, rules
from . import schedules as S
from . import transactions as T
from . import wallets as W
from .errors import Problem
from .money import MAX, decimals
from .periods import repeats
from .scope import Missing, Scope, fold

MAX_ROWS = 5000
FIELDS = ("date", "amount", "out", "in", "name", "note", "way")
DATE_ORDERS = {"auto": "find out", "dmy": "day first (31.12.2026)", "mdy": "month first (12/31/2026)", "ymd": "year first (2026-12-31)"}
WORDS = {  # what banks call these columns: English, Italian, German, Turkish, French, Spanish
    "date": "date data datum tarih fecha valuta buchungstag",
    "amount": "amount importo betrag tutar montant importe umsatz",
    "in": "credit credits accrediti entrate avere gutschrift haben alacak giren money-in paid-in ingreso",
    "out": "debit debits addebiti uscite dare belastung soll borc cikan money-out paid-out cargo",
    "balance": "balance saldo bakiye solde kontostand",
    "name": "description descrizione causale payee merchant name beneficiary beneficiario verwendungszweck empfanger auftraggeber aciklama libelle concepto details dettagli operazione",
    "note": "memo note notes reference riferimento type tipo"}


# ---------------------------------------------------------------- reading
def _plain(text: str) -> str:
    """Without accents, for finding column names: “Açıklama” → “aciklama”."""
    return "".join(c for c in unicodedata.normalize("NFKD", fold(text).replace("ı", "i")) if not unicodedata.combining(c))


def text_of(raw: bytes) -> str:
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", "replace")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1254", "replace")  # Turkish Windows; the same as the Western one except for six letters


def table(text: str) -> list[list[str]]:
    """Rows of cells, without the lines banks like to put above the table."""
    best: list[list[str]] = []
    for d in (";", ",", "\t", "|"):
        try:
            rows = [[c.strip() for c in r] for r in csv.reader(io.StringIO(text.replace("\0", "")), delimiter=d)]
        except csv.Error:
            continue
        rows = [r for r in rows if any(r)]
        width = Counter(len(r) for r in rows if len(r) > 1).most_common(1)
        rows = [r for r in rows if width and len(r) >= width[0][0] - 1 and len(r) > 1]
        if width and len(rows) * width[0][0] > sum(len(r) for r in best):
            best = [(r + [""] * width[0][0])[:max(width[0][0], len(r))] for r in rows]
    if not best:
        raise Problem("Kutup can't find a table in that file. It has to be a CSV (comma-separated) file from your bank.")
    if len(best) > MAX_ROWS + 1:
        raise Problem(f"that's more than {MAX_ROWS:,} rows. Split it by year, please.")
    # month names become normal dates here so nothing after this has to know about them. if more rows have a date in
    # numbers then those are the real ones and we dont touch anything
    words, numbers = [[_in_words(c) for c in r] for r in best], [any(DATE.match(c) for c in r) for r in best]
    if sum(any(w) and not n for w, n in zip(words, numbers)) > sum(numbers):
        best = [[w or c for w, c in zip(ws, r)] for ws, r in zip(words, best)]
    first = next((i for i, r in enumerate(best) if any(DATE.match(c) for c in r)), 0)
    best = best[max(0, first - 1):]  # the line above the first date has the names; what's above that is decoration
    n = max(map(len, best))
    return [r + [""] * (n - len(r)) for r in best]


DATE = re.compile(r"^\s*(\d{1,4})[./\- ](\d{1,2})[./\- ](\d{2,4})(?:[ T].*|-\d{1,2}:\d.*)?$")
MONTHS = {name: n for n, names in enumerate((  # same languages as WORDS, long and short
    "january jan gennaio gen januar janner ocak oca janvier janv enero ene",
    "february feb febbraio februar subat sub fevrier fevr fev febrero",
    "march mar marzo marz maerz mart mars",
    "april apr aprile nisan nis avril avr abril abr",
    "may maggio mag mai mayis mayo",
    "june jun giugno giu juni haziran haz juin junio",
    "july jul luglio lug juli temmuz tem juillet juil julio",
    "august aug agosto ago agustos agu aout",
    "september sep sept settembre set eylul eyl septembre septiembre",
    "october oct ottobre ott oktober okt ekim eki octobre octubre",
    "november nov novembre kasim kas noviembre",
    "december dec dicembre dic dezember dez aralik ara decembre diciembre"), 1) for name in names.split()}
_CLOCK = r"(?:,?[\sT\-]+\d{1,2}:\d\d.*)?"
DAY_MONTH = re.compile(r"(\d{1,2})[\s./\-]*(?:de )?([a-z]+)[\s.,/\-]*(?:de )?(\d{4}|\d\d)" + _CLOCK)  # 1 aralik 2026, 01-dec-26
MONTH_DAY = re.compile(r"([a-z]+)[\s.]*(\d{1,2})(?:,\s*|\s+)(\d{4})" + _CLOCK)  # dec 1, 2026


def _in_words(cell: str) -> str | None:
    """1 Aralık 2026 -> 2026-12-01. only if the whole cell is a date, so a description that starts with one stays as it is"""
    if len(cell) > 40 or not re.search(r"\d", cell):
        return None
    text = _plain(cell)
    if m := DAY_MONTH.fullmatch(text):
        day, month, year = m.groups()
    elif m := MONTH_DAY.fullmatch(text):
        month, day, year = m.groups()
    else:
        return None
    return f"{int(year) + 2000 * (len(year) == 2)}-{MONTHS[month]:02d}-{int(day):02d}" if month in MONTHS else None


def order_of(cells: list[str]) -> str:
    parts = [m.groups() for c in cells if (m := DATE.match(c))]
    if any(len(a) == 4 for a, _, _ in parts):
        parts = [p for p in parts if len(p[2]) == 4]  # year first reads the same either way, so only the others matter
        if not parts:
            return "ymd"
    return "mdy" if any(int(b) > 12 for _, b, _ in parts) and not any(int(a) > 12 for a, _, _ in parts) else "dmy"


def day_of(cell: str, order: str) -> date | None:
    m = DATE.match(cell) or (re.match(r"^(\d{4})(\d\d)(\d\d)$", cell) if order == "ymd" else None)
    if not m:
        return None
    if len(m[1]) == 4:
        order = "ymd"  # starts with the year, cant be anything else
    a, b, c = map(int, m.groups())
    y, mo, d = {"ymd": (a, b, c), "mdy": (c, a, b), "dmy": (c, b, a)}[order]
    try:
        return date(y + 2000 if y < 100 else y, mo, d)
    except ValueError:
        return None


# A sign or bracket, digits with dots, commas, apostrophes and spaces, a bracket, a sign. Each part takes what it can and
# never gives it back (*+), and "there is a digit" is looked at on its own: with parts that could share characters, a long
# cell that isn't a number took time growing with the square of its length.
NUMBER = re.compile(r"^[+\-−(]?[\d.,'’\s]*+\)?\s*+[+\-−]?$")


def _numberish(cell: str) -> bool:
    return bool(NUMBER.match(cell)) and re.search(r"\d", cell) is not None


def _bare(cell: str) -> str:
    return re.sub(r"[€$£₺¥]|\b[A-Z]{3}\b|\b(TL|kr|zł)\b", "", cell).replace("\u00a0", " ").strip()


THOUSANDS = re.compile(r"[1-9]\d{0,2}([.,])\d{3}(?:\1\d{3})*")  # 25.000 or 1,250,000, no cents in these


def comma_decimals(cells: list[str]) -> bool:
    """does this file use a comma for the cents? if any amount has cents we just go with that. if none do then 25.000 is
    25 thousand not 25,00 since no bank writes 3 decimals, so the cents sign has to be the other one"""
    votes = whole = 0
    for c in map(_bare, cells):
        if _numberish(c):
            if m := THOUSANDS.fullmatch(re.sub(r"[^\d.,]", "", c)):
                whole += 1 if m[1] == "." else -1
            elif tail := re.search(r"([.,])(\d+)\D*$", c):
                votes += 1 if tail[1] == "," else -1
    return (votes or whole) > 0


def number(cell: str, comma: bool, digits: int) -> int | None:
    s = _bare(cell)
    if not s or not _numberish(s):
        return None
    minus = s[0] in "-−(" or s[-1] in "-−"
    s = re.sub(r"[^\d.,]", "", s)
    s = s.replace(".", "").replace(",", ".") if comma else s.replace(",", "")
    try:
        n = Decimal(s) * 10 ** digits
    except InvalidOperation:
        return None
    n = int(n.to_integral_value())
    return None if n > MAX else -n if minus else n


# what a bank writes next to an amount without a sign to say if it came in or went out
OUT = set("- b borc borclu d dr db debit s soll dare addebito debe cargo gider cikis giden".split())
IN = set("+ a alacak alacakli c cr credit h haben avere accredito haber abono gelir giris gelen".split())


def _way(cell: str) -> int:
    """-1 went out, 1 came in, 0 no idea"""
    word = re.sub(r"[^a-z+\-]", "", _plain(cell))
    return -1 if word in OUT else 1 if word in IN else 0


def _way_column(rows: list[list[str]], head: list[list[str]], amount: int, among: list[int]) -> int | None:
    body = rows[1:] if any(head) else rows
    if any(re.search(r"[-−(]", _bare(r[amount])) for r in body):
        return None  # the amounts already have a minus
    for i in among:
        cells = [r[i] for r in body if _numberish(_bare(r[amount]))]
        ways = {_way(c) for c in cells}
        if not cells or 0 in ways:
            continue
        # just B on every row could be anything, so it needs both ways or a real word somewhere
        if len(ways) == 2 or any(len(_plain(c)) > 3 for c in cells) or any(w in OUT | IN for w in head[i]):
            return i
    return None


def guess(rows: list[list[str]]) -> dict:
    """Which column is what. Everything here can be corrected on the page."""
    sample = rows[:200]
    cols = list(zip(*sample))
    dates = [sum(bool(DATE.match(c)) for c in col) for col in cols]
    nums = [sum(_numberish(_bare(c)) and not DATE.match(c) for c in col) for col in cols]
    d = max(range(len(cols)), key=lambda i: dates[i])
    head = [[*re.split(r"[^a-z]+", _plain(c)), re.sub(r"[^a-z]+", "-", _plain(c)).strip("-")] for c in rows[0]] if not DATE.match(rows[0][d]) else [[] for _ in cols]

    def named(what: str, among) -> int | None:
        words = WORDS[what].split()
        return next((i for i in among if any(w in words for w in head[i])), None)
    first = named("date", [i for i in range(len(cols)) if dates[i] >= max(1, dates[d] * .8)])
    m = {f: None for f in FIELDS}
    m.update(header=bool(head[d]), date=first if first is not None else d if dates[d] else None, order="auto", flip=False)
    left = [i for i in range(len(cols)) if i != m["date"] and not dates[i]]
    numeric = [i for i in left if nums[i]]
    m["in"], m["out"] = named("in", numeric), named("out", numeric)
    if m["in"] is None or m["out"] is None or m["in"] == m["out"]:
        m["in"] = m["out"] = None
        balance = named("balance", numeric)
        m["amount"] = named("amount", numeric)
        if m["amount"] is None:
            m["amount"] = next((i for i in sorted(numeric, key=lambda i: -nums[i]) if i != balance), None)
    if m["amount"] is not None:
        m["way"] = _way_column(sample, head, m["amount"], [i for i in left if i not in numeric])
    texts = [i for i in left if i not in (m["amount"], m["in"], m["out"], m["way"]) and nums[i] < len(sample) / 2]
    m["name"] = named("name", texts)
    if m["name"] is None and texts:
        m["name"] = max(texts, key=lambda i: len(set(cols[i])) * 100 + sum(map(len, cols[i])) / len(sample))
    m["note"] = named("note", [i for i in texts if i != m["name"]])
    return m


def rows_of(data: list[list[str]], m: dict, digits: int) -> list[dict]:
    body = data[1:] if m["header"] else data

    def col(name):
        i = m.get(name)
        return [r[i] for r in body] if isinstance(i, int) and 0 <= i < len(data[0]) else None
    dates, amounts, outs, ins, names, notes, ways = (col(f) for f in FIELDS)
    if dates is None or (amounts is None and outs is None and ins is None):
        raise Problem("Kutup needs to know at least the date and the amount column.")
    order = m["order"] if m["order"] in ("dmy", "mdy", "ymd") else order_of(dates)
    comma = comma_decimals([*(amounts or []), *(outs or []), *(ins or [])])
    out = []
    for i in range(len(body)):
        day, bad = day_of(dates[i], order), ""
        if amounts is not None:
            n = number(amounts[i], comma, digits)
        else:
            a, b = number((outs or {i: ""})[i], comma, digits), number((ins or {i: ""})[i], comma, digits)
            n = None if a is None and b is None else abs(b or 0) - abs(a or 0)
        way = _way(ways[i]) if ways and amounts is not None else None
        if n and way:
            n = abs(n) * way
        if day is None:
            bad = "no date"
        elif n is None:
            bad = "no amount"
        elif n == 0:
            bad = "nothing moved"
        elif way == 0:
            bad = "in or out?"
        text = re.sub(r"\s+", " ", names[i]) if names else ""
        out.append({"i": i, "line": i + 1 if m["header"] else i, "day": day, "amount": -n if n and m["flip"] else n, "text": text[:300], "note": notes[i][:300] if notes else "", "bad": bad})
    return out


# ---------------------------------------------------------------- what would happen
def _hash(account_id: int, r: dict, nth: int) -> str:
    return hashlib.sha256(f"{account_id}|{r['day']}|{r['amount']}|{fold(r['text'])}|{nth}".encode()).hexdigest()[:32]


PAID_AHEAD = timedelta(days=35)  # an installment paid early in the bank's app, or money that came early: up to five weeks


def plan(me: Scope, account_id: int, rows: list[dict], edits: dict | None = None) -> list[dict]:
    """Each row with what it would become: new, already here (or probably), or the payment it ticks off. `edits` are
    the changes made in the editor: per row (by its line in the file) and per name; they win over Kutup's guesses."""
    edits = edits or {}
    by_row, by_name = edits.get("rows", {}), edits.get("names", {})
    good = [r for r in rows if not r["bad"]]
    if not good:
        return [{**r, "state": "bad", "on": False} for r in rows]
    lo, hi = min(r["day"] for r in good) - timedelta(days=5), max(r["day"] for r in good) + timedelta(days=5)
    span = {"a": lo.isoformat(), "b": hi.isoformat()}
    here = W.family(me, account_id)  # its pockets are in the bank's file too
    known = {r[0] for r in me.rows("SELECT import_hash FROM tx WHERE user_id = :me AND import_hash IS NOT NULL AND deleted_at IS NULL AND date BETWEEN :a AND :b", span)}
    there: dict[int, list] = defaultdict(list)  # amount → what's already in this account around then
    for t in me.rows("""SELECT m.date, m.delta, m.account_id, t.id, t.import_hash, t.account_id AS a, t.to_account_id AS b FROM movement m JOIN tx t ON t.id = m.tx_id
                        WHERE m.user_id = :me AND m.date BETWEEN :a AND :b ORDER BY m.date""", span):
        if not t["import_hash"] and t["account_id"] in here and not (t["a"] in here and t["b"] in here):
            there[t["delta"]].append([date.fromisoformat(t["date"]), t["id"]])
    acc = me.one("account", account_id)
    S.ahead(me, hi + PAID_AHEAD)
    due = [o for o in S.due_between(me, lo, hi + PAID_AHEAD, "due") if o["kind"] != "card" and (o["account_id"] in here) != (o["to_account_id"] in here)]
    claimed = {_occ_of(e) for e in by_row.values()} - {None}  # linked by hand: not for the guessing
    due = [o for o in due if o["id"] not in claimed]
    names, taken = _bank_names(me, edits, here), set(claimed)
    everything, seen, last = rules._all(me), Counter(), {}
    for r in rows:
        if r["bad"]:
            r["state"], r["on"] = "bad", False
            continue
        same = (r["day"], r["amount"], fold(r["text"]))
        r["hash"] = _hash(account_id, r, seen[same])
        seen[same] += 1
        near = [x for x in there[r["amount"]] if abs((x[0] - r["day"]).days) <= 3]
        r["state"] = "new"
        if r["hash"] in known:
            r["state"] = "here"
        elif near:
            hit = min(near, key=lambda x: abs((x[0] - r["day"]).days))
            there[r["amount"]].remove(hit)
            r["state"], r["like"] = "maybe", hit[1]
        elif (p := _paid_by_name(names, r)) and _fits(me, p, r, acc["currency"]):
            _pay_by_name(me, p, r, taken, due)
        else:
            size = me.convert(abs(r["amount"]), acc["currency"], day=r["day"])
            for o in due:
                away = -1 if o["account_id"] in here and o["kind"] != "income" else 1
                ahead = (date.fromisoformat(o["due_on"]) - r["day"]).days
                # an installment's amount never changes, and money coming in is rare enough: both may be weeks early
                fixed = o["kind"] in ("installment", "loan", "income")
                if o["left"] == size and away * r["amount"] > 0 and (abs(ahead) <= 5 or fixed and 0 < ahead <= PAID_AHEAD.days):
                    r["state"], r["occ"], r["occ_name"] = "tick", o["id"], o["name"]
                    due.remove(o)
                    break
        kind = "expense" if r["amount"] < 0 else "income"
        r.setdefault("line", r["i"])
        e = by_row.get(str(r["line"]), {}) if r["state"] != "here" else {}
        way = rules.find(me, r["text"], kind, [x for x in everything if x["other_account_id"] and x["other_account_id"] != account_id], transfers=True)
        hit = None if way else rules.find(me, r["text"], kind, [x for x in everything if not x["other_account_id"]])
        r["kind"], r["edited"] = kind, bool(e)
        r["name"] = e.get("name") or (hit["rename"] if hit else "") or r["text"][:80]
        r["other"] = dict(way) if way else None
        key = (r["name"], kind)
        if key not in last:
            last[key] = quickadd.guess_category(me, r["name"], kind)
        r["category_id"] = None if way else hit["category_id"] if hit and hit["category_id"] else last[key]
        named = by_name.get(name_key(kind, r["name"]))
        if named and "category_id" in named and not way:
            r["category_id"], r["by_name"] = named["category_id"], True
        if "category_id" in e:
            r["category_id"] = e["category_id"]
        use = e.get("use") or ""
        if use == "new" or use.startswith(("occ:", "to:", "plan:")):
            r["state"], r["other"] = "new", None
            for k in ("occ", "plan", "earlier", "learn", "like"):
                r.pop(k, None)
            if use.startswith("plan:"):
                p = next((x for x in plans_for(me, here, r) if f"plan:{x['id']}" == use), None)
                if p:
                    r["state"], r["plan"], r["occ_name"], r["linked"], r["learn"] = "tick", p["id"], p["name"], True, p["id"]
                    r["earlier"] = not me.value("SELECT 1 FROM occurrence WHERE user_id = :me AND schedule_id = :s AND original_due = :d",
                                                {"s": p["id"], "d": r["day"].isoformat()})
            elif use.startswith("occ:"):
                o = _open_occ(me, _occ_of(e))
                if o:
                    r["state"], r["occ"], r["occ_name"], r["occ_due"], r["linked"], r["learn"] = "tick", o["id"], o["name"], o["due_on"], True, o["schedule_id"]
            elif use.startswith("to:"):
                other = next((a for a in W.list_accounts(me) if str(a["id"]) == use[3:] and a["id"] not in here), None)
                if other:
                    r["other"] = {"other_account_id": other["id"], "other": other["name"]}
        r["on"] = e["on"] if "on" in e else r["state"] in ("new", "tick")
    return rows


# ---------------------------------------------------------------- bank names: "FONDAZIONE CAMPLUS" pays Rent
def _bank_names(me: Scope, edits: dict, here: set) -> list[dict]:
    """The repeating payments with a name in bank files: remembered ones, and the ones linked in this file so far."""
    plans = {p["id"]: dict(p) for p in me.rows("SELECT id, name, kind, account_id, to_account_id, bank_name FROM schedule WHERE user_id = :me AND kind != 'card'")}
    got = {p["bank_name"]: p for p in plans.values() if p["bank_name"]}
    for words, sid in (edits or {}).get("links", {}).items():
        if words and int(sid) in plans:
            got[words] = {**plans[int(sid)], "taught": True}  # linked by hand in this file: what's learned when it's added
    out = []
    for words, p in got.items():
        if (p["account_id"] in here) != (p["to_account_id"] in here):
            out.append({**p, "words": set(words.split()), "away": -1 if p["account_id"] in here and p["kind"] != "income" else 1})
    return sorted(out, key=lambda p: -len(p["words"]))  # the most precise name first


def _paid_by_name(names: list[dict], r: dict):
    mine = set(S.bank_words(r["text"]).split())
    return next((p for p in names if p["words"] <= mine and p["away"] * r["amount"] > 0), None)


def _fits(me: Scope, p: dict, r: dict, currency: str) -> bool:
    """A bill's amount can change; an installment's or a loan's can't. Several Pay-in-3 purchases have the same bank name:
    only a row with one of this plan's amounts is one of its payments."""
    if p["kind"] not in ("installment", "loan"):
        return True
    prices = {n for _, n in S._prices(me, p["id"])}
    return abs(r["amount"]) in prices if currency == me.currency else True


def _pay_by_name(me: Scope, p: dict, r: dict, taken: set, due: list) -> None:
    """A row with a known bank name: the payment of that plan nearest its day, whatever the amount. Already paid
    (ticked by hand)? Then it's probably that one. None at all (older than the plan)? Then an earlier payment."""
    near = [] if _before(me, p["id"], r["day"]) else [o for o in me.rows("""SELECT o.id, o.status, o.due_on, (SELECT t.id FROM tx t WHERE t.occurrence_id = o.id AND t.deleted_at IS NULL LIMIT 1) AS tx
                                  FROM occurrence o WHERE o.user_id = :me AND o.schedule_id = :s AND o.status != 'skipped' AND o.due_on BETWEEN :a AND :b""",
                               {"s": p["id"], "a": (r["day"] - timedelta(days=20)).isoformat(), "b": (r["day"] + timedelta(days=20)).isoformat()})
            if o["id"] not in taken]
    o = min(near, key=lambda o: abs((date.fromisoformat(o["due_on"]) - r["day"]).days), default=None)
    r["occ_name"] = p["name"]
    if p.get("taught"):
        r["learn"] = p["id"]
    if o:
        taken.add(o["id"])
        due[:] = [x for x in due if x["id"] != o["id"]]
        if o["status"] == "due":
            r["state"], r["occ"], r["linked"] = "tick", o["id"], True
        elif o["tx"]:
            r["state"], r["like"] = "maybe", o["tx"]
        return
    if not me.value("SELECT 1 FROM occurrence WHERE user_id = :me AND schedule_id = :s AND original_due = :d", {"s": p["id"], "d": r["day"].isoformat()}):
        r["state"], r["plan"], r["linked"], r["earlier"] = "tick", p["id"], True, True


def name_key(kind: str, name: str) -> str:
    return f"{kind}|{fold(name)}"


def _occ_of(e: dict):
    use = str(e.get("use") or "")
    return int(use[4:]) if use.startswith("occ:") and use[4:].isdigit() else None


def _open_occ(me: Scope, id_):
    try:
        o = S.occurrence(me, id_)
    except Missing:
        return None
    return o if o["status"] == "due" else None


# ---------------------------------------------------------------- the steps
def start(me: Scope, account_id, name: str, raw: bytes) -> int:
    acc = me.pick("account", account_id)
    if not raw:
        raise Problem("pick a file first.")
    if raw[:4] == b"PK\x03\x04" or raw[:5] == b"%PDF-" or raw[:4] == b"\xd0\xcf\x11\xe0":
        raise Problem("that's an Excel or PDF file. Kutup reads CSV: your bank or Excel (“save as”) can make one.")
    data = table(text_of(raw))
    m = guess(data)
    known = me.value("SELECT mapping FROM import_profile WHERE user_id = :me AND header = :h", {"h": _header(data)}) if m["header"] else None
    if known:
        old = json.loads(known)
        if "way" not in old:  # saved before this column existed. if they fixed the signs with the box, leave it like that
            old["way"] = m["way"] if old["amount"] == m["amount"] and not old["flip"] else None
        m = old
    me.conn.execute("DELETE FROM import_batch WHERE user_id = ? AND status = 'draft'", (me.uid,))
    return me.insert("import_batch", account_id=acc["id"], name=(name or "file")[:120], data=json.dumps(data), mapping=json.dumps(m))


def _header(data) -> str:
    return "|".join(fold(c) for c in data[0])[:1000]


def edits_of(b) -> dict:
    try:
        got = json.loads(b["edits"] or "{}")
    except (ValueError, TypeError):
        got = {}
    return {"rows": got.get("rows") or {}, "names": got.get("names") or {}, "no_repeat": got.get("no_repeat") or [], "links": got.get("links") or {}}


def look(me: Scope, id_: int):
    """The draft with every row worked out, the editor's changes included."""
    b, data, m = draft(me, id_)
    acc = me.one("account", b["account_id"])
    return b, acc, plan(me, acc["id"], rows_of(data, m, decimals(acc["currency"])), edits_of(b))


def row_of(me: Scope, id_: int, line) -> tuple:
    b, acc, rows = look(me, id_)
    r = next((r for r in rows if str(r["line"]) == str(line) and r["state"] not in ("bad", "here")), None)
    if not r:
        raise Missing()
    return b, acc, rows, r


EARLY = timedelta(days=7)  # how long before its first payment Kutup knows of a row can still be one of a plan's payments


def _before(me: Scope, schedule_id: int, day: date) -> bool:
    """Is this day from before the plan? (Then a row of that day is an earlier payment, never one of the payments to come.)"""
    start = me.value("SELECT from_date FROM schedule WHERE user_id = :me AND id = :s", {"s": schedule_id})
    return bool(start) and day < date.fromisoformat(start) - EARLY


def payments_for(me: Scope, acc: dict, rows: list[dict], r: dict) -> list[dict]:
    """Open payments this row could be: same direction, due up to a month before or after it, not taken by another row,
    and not of a plan that only starts after it (a bank file from before the plan has its earlier payments)."""
    here = W.family(me, acc["id"])
    taken = {x["occ"] for x in rows if x.get("occ") and x is not r and x["on"]}
    out = []
    for o in S.due_between(me, r["day"] - timedelta(days=31), r["day"] + timedelta(days=31), "due"):
        if o["kind"] == "card" or o["id"] in taken or (o["account_id"] in here) == (o["to_account_id"] in here) or _before(me, o["schedule_id"], r["day"]):
            continue
        away = -1 if o["account_id"] in here and o["kind"] != "income" else 1
        if away * r["amount"] > 0:
            out.append(o)
    return sorted(out, key=lambda o: abs((date.fromisoformat(o["due_on"]) - r["day"]).days))


def plans_for(me: Scope, here: set, r: dict) -> list[dict]:
    """Repeating payments this row can be an earlier payment of (a bank file often goes back further than the plan)."""
    out = []
    for p in me.rows("SELECT * FROM schedule WHERE user_id = :me AND kind IN ('bill','subscription','income','transfer','installment','loan') ORDER BY name COLLATE NOCASE"):
        if (p["account_id"] in here) == (p["to_account_id"] in here):
            continue
        if p["kind"] in ("installment", "loan") and r["day"].isoformat() >= p["from_date"]:
            continue  # its payments from then on are all known: a row then pays one of them
        away = -1 if p["account_id"] in here and p["kind"] != "income" else 1
        if away * r["amount"] <= 0:
            continue
        if me.value("""SELECT 1 FROM occurrence WHERE user_id = :me AND schedule_id = :s AND original_due = :d AND status != 'due'
                       AND NOT (history AND status = 'skipped')""", {"s": p["id"], "d": r["day"].isoformat()}):
            continue  # that day of it is paid already (a payment from before it whose row went is free again)
        out.append(dict(p))
    key = fold(r["name"])
    return sorted(out, key=lambda p: (fold(p["name"]) not in key and key not in fold(p["name"]), fold(p["name"])))


def _store(me: Scope, id_: int, edits: dict) -> None:
    edits["rows"] = {k: v for k, v in edits["rows"].items() if v}
    edits["names"] = {k: v for k, v in edits["names"].items() if v}
    me.update("import_batch", id_, edits=json.dumps(edits))


def edit_row(me: Scope, id_: int, line, form) -> None:
    """What the row dialog saves: the name, the category, what it is, and whether it counts for the other rows of that name."""
    b, acc, rows, r = row_of(me, id_, line)
    edits = edits_of(b)
    e = dict(edits["rows"].get(str(r["line"]), {}))
    name = re.sub(r"\s+", " ", str(form.get("name") or "")).strip()[:80]
    if name and name != r["name"]:
        e["name"] = name
    elif not name:
        e.pop("name", None)
    name = name or r["name"]
    use = str(form.get("use") or "")
    words = S.bank_words(r["text"])
    if use.startswith("plan:"):
        if not any(f"plan:{p['id']}" == use for p in plans_for(me, W.family(me, acc["id"]), r)):
            raise Problem("pick one of the repeating payments in the list.")
        e["use"] = use
        if words:  # the other rows of this name pay it too, in this file and the next ones
            edits["links"][words] = int(use[5:])
    elif use.startswith("occ:"):
        o = next((o for o in payments_for(me, acc, rows, r) if f"occ:{o['id']}" == use), None)
        if not o:
            raise Problem("pick one of the payments in the list.")
        e["use"] = use
        if words:
            edits["links"][words] = o["schedule_id"]
    elif use.startswith("to:"):
        if not any(f"to:{a['id']}" == use and a["id"] not in W.family(me, acc["id"]) for a in W.list_accounts(me)):
            raise Problem("pick one of your other accounts.")
        e["use"] = use
    else:
        if str(e.get("use") or "").startswith(("occ:", "plan:")):
            edits["links"].pop(words, None)  # the row that was linked by hand isn't any more: the others follow
        if use == "new":
            e["use"] = "new"
        else:
            e.pop("use", None)
    cat = me.pick("category", form.get("category_id"), required=False)
    if cat and cat["kind"] != r["kind"]:
        raise Problem("that category is for " + ("income." if cat["kind"] == "income" else "spending."))
    cat_id = cat["id"] if cat else None
    if form.get("all") == "1":  # every row of this name, and maybe a rule for next time
        edits["names"][name_key(r["kind"], name)] = {"category_id": cat_id, "name": name, "rule": form.get("rule") == "1"}
        for x in rows:
            if x.get("kind") == r["kind"] and fold(x["name"]) == fold(name):
                edits["rows"].get(str(x["line"]), {}).pop("category_id", None)
        e.pop("category_id", None)
    elif cat_id != r["category_id"] or "category_id" in e:
        e["category_id"] = cat_id
    edits["rows"][str(r["line"])] = e
    _store(me, id_, edits)


def edit_names(me: Scope, id_: int, form) -> tuple[int, int]:
    """The "sort by name" list: a category for every row of each name at once. Each pick goes to the name it was
    picked for, wherever that name is in the list now: ticks below it are saved without a reload, so the list on the
    page can be older than the rows. Returns how many names changed, and how many aren't in the file any more."""
    b, acc, rows = look(me, id_)
    edits = edits_of(b)
    groups = {g["key"]: g for g in name_groups(rows, edits["names"], everything=True)}
    n = gone = 0
    for field in list(form.keys()):
        if not field.startswith("key-"):
            continue
        i, key = field[4:], form.get(field) or ""
        if f"cat-{i}" not in form or form.get(f"cat-{i}") == "keep":
            continue
        g = groups.get(key)
        if not g:
            gone += bool(key)
            continue
        cat = me.pick("category", form.get(f"cat-{i}"), required=False)
        cat_id = cat["id"] if cat and cat["kind"] == g["kind"] else None
        rule = form.get(f"rule-{i}") == "1"
        if cat_id == g["category_id"] and not g["mixed"] and rule == g["rule"]:
            continue
        edits["names"][g["key"]] = {"category_id": cat_id, "name": g["name"], "rule": rule and bool(cat_id)}
        for x in g["rows"]:
            edits["rows"].get(str(x["line"]), {}).pop("category_id", None)
        n += 1
    _store(me, id_, edits)
    return n, gone


def name_groups(rows: list[dict], by_name: dict | None = None, everything: bool = False) -> list[dict]:
    """New spending and income in the file, by name: the most frequent first. Only the ticked rows, unless `everything`."""
    groups: dict[str, dict] = {}
    for r in rows:
        if r["state"] != "new" or r["other"] or not (r["on"] or everything):
            continue
        g = groups.setdefault(name_key(r["kind"], r["name"]), {"key": name_key(r["kind"], r["name"]), "name": r["name"], "kind": r["kind"], "rows": [], "total": 0})
        g["rows"].append(r)
        g["total"] += r["amount"]
    out = []
    for g in groups.values():
        cats = Counter(x["category_id"] for x in g["rows"])
        g["category_id"], g["mixed"] = cats.most_common(1)[0][0], len(cats) > 1
        g["rule"], g["n"] = bool((by_name or {}).get(g["key"], {}).get("rule")), len(g["rows"])
        out.append(g)
    return sorted(out, key=lambda g: (-g["n"], g["total"], fold(g["name"])))


RHYTHMS = (("week", 6, 8, 4), ("month", 26, 35, 3), ("year", 355, 375, 2))  # gaps in days, and how many times at least


def repeat_offers(me: Scope, rows: list[dict], edits: dict | None = None) -> list[dict]:
    """Names in the file paid at a steady rhythm for about the same amount, that aren't a repeating payment yet:
    "is this a subscription?". The same test as the suggestions on the repeating page, but on the file's rows; a
    monthly one seen twice counts when the amount is exactly the same (a statement of two months is common)."""
    tracked = {fold(r[0]) for r in me.rows("SELECT name FROM schedule WHERE user_id = :me")}
    away = {fold(r["name"]) for r in S.ignored(me)}
    here = {a["id"] for a in W.list_accounts(me, archived=True)}  # any account: a known name is never "new"
    known = _bank_names(me, edits or {}, here)
    groups: dict[str, list] = {}
    for r in rows:
        if r["state"] == "new" and not r["other"] and r["on"]:
            groups.setdefault(name_key(r["kind"], r["name"]), []).append(r)
    out = []
    for key, got in groups.items():
        got = sorted(got, key=lambda r: r["day"])
        last = got[-1]
        if fold(last["name"]) in tracked | away or key in (edits or {}).get("no_repeat", []):
            continue
        if any(_paid_by_name(known, r) for r in got):
            continue
        days = [r["day"] for r in got]
        gaps = [(b - a).days for a, b in zip(days, days[1:])]
        same = all(abs(r["amount"] - last["amount"]) * 5 <= abs(last["amount"]) for r in got)
        for unit, low, high, need in RHYTHMS:
            enough = len(got) >= need or (unit == "month" and len(got) == 2 and all(r["amount"] == last["amount"] for r in got))
            if enough and gaps and same and all(low <= g <= high for g in gaps):
                cats = Counter(r["category_id"] for r in got)
                out.append({"key": key, "name": last["name"], "kind": last["kind"], "amount": abs(last["amount"]), "unit": unit, "n": len(got),
                            "first": days[0], "last": days[-1], "days": days, "text": last["text"], "lines": [r["line"] for r in got], "category_id": cats.most_common(1)[0][0],
                            "live": (me.today - days[-1]).days <= high + 5})
                break
    return sorted(out, key=lambda o: -o["amount"])


def make_repeat(me: Scope, id_: int, form) -> dict:
    """Yes, it repeats: the repeating payment is made, and the file's rows of it become its payments."""
    b, acc, rows = look(me, id_)
    edits = edits_of(b)
    offer = next((o for o in repeat_offers(me, rows, edits) if o["key"] == form.get("key")), None)
    if not offer:
        raise Problem("that one isn't in the list any more.")
    kind = form.get("kind") if form.get("kind") in (("income",) if offer["kind"] == "income" else ("subscription", "bill")) else ("income" if offer["kind"] == "income" else "subscription")
    name = re.sub(r"\s+", " ", str(form.get("name") or "")).strip()[:80] or offer["name"]
    # it's expected from the next date on: every row of the file is an earlier payment, so paying automatically
    # can't pay one of them a second time
    # counted from the latest one on its highest day of the month, so a 31st after a 28 February stays the 31st
    top = max(d.day for d in offer["days"])
    anchor = offer["last"] if offer["unit"] == "week" else max(d for d in offer["days"] if d.day == top)
    after = repeats(anchor, 1, offer["unit"], offer["last"] + timedelta(days=1), offer["last"] + timedelta(days=400))[0]
    sid = S.create(me, {"kind": kind, "name": name, "amount": me.plain(offer["amount"], acc["currency"]), "currency": acc["currency"], "unit": offer["unit"],
                        "every_n": "1", "next_date": after.isoformat(), "account_id": acc["id"], "category_id": form.get("category_id") or "",
                        "autopay": "1" if form.get("autopay") == "1" else "", "bank_name": offer["text"]}, counted_from=anchor)
    if form.get("live") != "1":  # it stopped: only the history is kept
        S.cancel(me, sid, True)
    for line in offer["lines"]:
        e = dict(edits["rows"].get(str(line), {}))
        e["use"] = f"plan:{sid}"
        if name != offer["name"]:
            e["name"] = name
        edits["rows"][str(line)] = e
    _store(me, id_, edits)
    return {"id": sid, "name": name, "n": offer["n"], "kind": kind}


def no_repeat(me: Scope, id_: int, key: str) -> str:
    """Not a repeating payment: not asked again, here or on the repeating page (where it can be undone)."""
    b, acc, rows = look(me, id_)
    offer = next((o for o in repeat_offers(me, rows, edits_of(b)) if o["key"] == key), None)
    if not offer:
        raise Problem("that one isn't in the list any more.")
    S.ignore(me, C.payee_id(me, offer["name"]))
    return offer["name"]


def pick_row(me: Scope, id_: int, line, on: bool) -> None:
    b, _, _, r = row_of(me, id_, line)
    edits = edits_of(b)
    e = dict(edits["rows"].get(str(r["line"]), {}))
    default = r["state"] in ("new", "tick")
    if on == default:
        e.pop("on", None)
    else:
        e["on"] = on
    edits["rows"][str(r["line"])] = e
    _store(me, id_, edits)


def forget_row(me: Scope, id_: int, line) -> None:
    b, _, _, r = row_of(me, id_, line)
    edits = edits_of(b)
    edits["rows"].pop(str(r["line"]), None)
    edits["names"].pop(name_key(r["kind"], r["name"]), None)
    _store(me, id_, edits)


def start_over(me: Scope, id_: int) -> None:
    draft(me, id_)
    me.update("import_batch", id_, edits="{}")


def draft(me: Scope, id_: int):
    b = me.one("import_batch", id_)
    if b["status"] != "draft":
        raise Missing()
    return b, json.loads(b["data"]), json.loads(b["mapping"])


def remap(me: Scope, id_: int, form) -> None:
    _, data, m = draft(me, id_)
    n = len(data[0])
    for f in FIELDS:
        text = str(form.get(f) or "")
        m[f] = int(text) if text.isdigit() and int(text) < n else None
    if m["amount"] is not None:
        m["in"] = m["out"] = None
    else:
        m["way"] = None
    m.update(header=form.get("header") == "1", flip=form.get("flip") == "1", order=form.get("order") if form.get("order") in DATE_ORDERS else "auto")
    me.update("import_batch", id_, mapping=json.dumps(m))


def finish(me: Scope, id_: int, picked: list) -> dict:
    b, data, m = draft(me, id_)
    acc = me.one("account", b["account_id"])
    edits = edits_of(b)
    rows = plan(me, acc["id"], rows_of(data, m, decimals(acc["currency"])), edits)
    want = {int(i) for i in picked if str(i).isdigit()}
    n = ticked = 0
    for r in rows:
        if r["i"] not in want or r["bad"] or r["state"] == "here":
            continue
        kind, size = "expense" if r["amount"] < 0 else "income", me.plain(abs(r["amount"]), acc["currency"])
        note = " · ".join(x for x in (r["text"] if r["name"] != r["text"] else "", r["note"]) if x)
        occ = r.get("occ")
        if r.get("plan") and r["state"] == "tick":  # an earlier payment of a plan: its payment for that day, paid
            day = r["day"].isoformat()
            o = me.row("SELECT id, status, history FROM occurrence WHERE user_id = :me AND schedule_id = :s AND original_due = :d", {"s": r["plan"], "d": day})
            if o and o["history"] and o["status"] == "skipped":  # its row went earlier: this one pays it again
                me.update("occurrence", o["id"], status="due")
                o = {"id": o["id"], "status": "due"}
            paid = me.convert(abs(r["amount"]), acc["currency"], day=r["day"])
            occ = (o["id"] if o["status"] == "due" else None) if o else me.insert("occurrence", schedule_id=r["plan"], original_due=day, due_on=day, amount=paid, edited=1, history=1)
            if not occ:
                r["state"] = "new"
        if occ and r["state"] == "tick":
            # linked by hand, it may differ from what was expected: it's paid with what the bank says
            paid = me.convert(abs(r["amount"]), acc["currency"], day=r["day"]) if r.get("linked") else None
            tx_id = S.pay(me, occ, amount=paid, on=r["day"])
            ticked += 1
        elif r["other"]:
            a, c = (acc["id"], r["other"]["other_account_id"]) if r["amount"] < 0 else (r["other"]["other_account_id"], acc["id"])
            form = {"kind": "transfer", "date": r["day"].isoformat(), "account_id": a, "to_account_id": c, "note": r["text"]}
            other = me.one("account", r["other"]["other_account_id"])
            if r["amount"] < 0 or other["currency"] == acc["currency"]:
                form["amount"] = size
            else:  # only this side is known exactly
                form.update(amount=me.plain(max(1, me.convert(abs(r["amount"]), acc["currency"], other["currency"], r["day"])), other["currency"]), to_amount=size)
            tx_id = T.save(me, form)
        else:
            tx_id = T.save(me, {"kind": kind, "amount": size, "date": r["day"].isoformat(), "account_id": acc["id"], "payee": r["name"],
                                "category_id": r["category_id"], "note": note})
        me.update("tx", tx_id, import_id=id_, import_hash=r["hash"])
        n += 1
    if not n:
        raise Problem("nothing was picked, so nothing was added.")
    learned: dict[int, list] = defaultdict(list)
    for r in rows:
        if r.get("learn") and r["i"] in want and r["state"] == "tick" and r.get("linked"):
            learned[r["learn"]].append(S.bank_words(r["text"]).split())
    for sid, lists in learned.items():  # what the bank calls it, without what changes from row to row
        words = [w for w in lists[0] if all(w in other for other in lists[1:])]
        if words:
            me.update("schedule", sid, bank_name=" ".join(words)[:120])
    for g in edits["names"].values():  # "remember it": a rule for the next file
        if g.get("rule") and g.get("category_id") and len(fold(g.get("name") or "")) >= 2:
            try:
                rules.save(me, {"text": g["name"], "category_id": g["category_id"]})
            except (Problem, Missing):
                pass  # there's one already, or the category is gone
    me.update("import_batch", id_, status="done", data="", edits="{}")
    if m["header"]:
        me.conn.execute("INSERT INTO import_profile VALUES (?,?,?) ON CONFLICT DO UPDATE SET mapping = excluded.mapping", (me.uid, _header(data), json.dumps(m)))
    return {"n": n, "ticked": ticked}


def undo(me: Scope, id_: int) -> int:
    """Everything this import added goes to the trash."""
    me.one("import_batch", id_)
    got = me.rows("SELECT id FROM tx WHERE user_id = :me AND import_id = :id AND deleted_at IS NULL", {"id": id_})
    for t in got:
        T.trash(me, t["id"])
    return len(got)


def list_imports(me: Scope):
    return me.rows("""SELECT b.id, b.name, b.created_at, a.name AS account, (SELECT count(*) FROM tx WHERE import_id = b.id AND deleted_at IS NULL) AS n
                      FROM import_batch b JOIN account a ON a.id = b.account_id WHERE b.user_id = :me AND b.status = 'done' ORDER BY b.id DESC LIMIT 20""")


def category_names(me: Scope) -> dict:
    return {c["id"]: c for c in C.list_categories(me)}
