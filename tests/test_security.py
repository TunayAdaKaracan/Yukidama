"""Nobody reaches anyone else's things: every address with a number in it, and every form field that names something, is
tried by one person with another person's numbers. Nothing of the other's may show, change or get linked."""
import hashlib
import re

import pytest

from app import apikeys, importer, notify
from app import transactions as T
from app.exporter import TABLES

from .conftest import Browser, account, new_user, spend, with_bank
from .test_inout import IT, fixed_rates, full  # noqa: F401  (a fixture)
from .test_webpush import AUTH, UA_PUBLIC

SECRET = "zebrasecret"

ADDRESSES = [  # (method, address, the table its number is from)
    ("GET", "/transactions/{}", "tx"), ("POST", "/transactions/{}", "tx"), ("POST", "/transactions/{}/trash", "tx"), ("POST", "/transactions/{}/restore", "tx"),
    ("GET", "/month/{}", "occurrence"), ("POST", "/month/{}/pay", "occurrence"), ("POST", "/month/{}/undo", "occurrence"),
    ("POST", "/month/{}/skip", "occurrence"), ("POST", "/month/{}/change", "occurrence"),
    ("POST", "/repeating/suggestion/{}/ignore", "payee"), ("POST", "/repeating/suggestion/{}/undo", "payee"),
    ("GET", "/repeating/{}", "schedule"), ("POST", "/repeating/{}", "schedule"),
    *[("POST", f"/repeating/{{}}/{a}", "schedule") for a in ("archive", "bring-back", "cancel", "delete", "pause", "restart", "resume")],
    ("GET", "/budgets/{}", "budget"), ("POST", "/budgets/{}/remove", "budget"),
    ("GET", "/accounts/{}", "account"), ("POST", "/accounts/{}", "account"), ("POST", "/accounts/{}/check", "account"),
    *[("POST", f"/accounts/{{}}/{a}", "account") for a in ("archive", "bring-back", "delete", "up", "down")],
    ("GET", "/installments/{}", "schedule"), ("POST", "/installments/{}", "schedule"), ("POST", "/installments/{}/close", "schedule"),
    ("POST", "/installments/{}/delete", "schedule"),
    ("GET", "/goals/{}", "goal"), ("GET", "/goals/{}/edit", "goal"), ("POST", "/goals/{}/edit", "goal"), ("POST", "/goals/{}/put", "goal"),
    ("POST", "/goals/{}/use", "goal"), ("POST", "/goals/{}/entry", "goal"), ("POST", "/goals/{}/archive", "goal"), ("POST", "/goals/{}/delete", "goal"),
    ("POST", "/wishes/{}/drop", "wish"), ("POST", "/last/switch/{}", "schedule"),
    ("GET", "/import/{}", "import_batch"), ("GET", "/import/{}/row/1", "import_batch"), ("POST", "/import/{}/row/1", "import_batch"),
    ("POST", "/import/{}/row/1/pick", "import_batch"), ("POST", "/import/{}/names", "import_batch"), ("POST", "/import/{}/repeat", "import_batch"),
    ("POST", "/import/{}/start-over", "import_batch"), ("POST", "/import/{}/columns", "import_batch"), ("POST", "/import/{}", "import_batch"),
    ("POST", "/import/{}/undo", "import_batch"),
    ("GET", "/receipts/{}", "receipt"), ("POST", "/receipts/{}/delete", "receipt"),
    ("GET", "/rules/{}", "rule"), ("POST", "/rules/{}", "rule"), ("POST", "/rules/{}/delete", "rule"),
    ("POST", "/settings/keys/{}/delete", "api_key"),
    ("GET", "/categories/{}", "category"), ("POST", "/categories/{}", "category"), ("POST", "/categories/{}/delete", "category"),
    ("POST", "/tags/{}", "tag"), ("POST", "/settings/reminders/browser/{}/off", "push_device"),
    ("POST", "/bell/{}/clear", "notification"),
]

CHILDREN = {  # tables without user_id, and how they reach one
    "tx_split": "SELECT x.* FROM tx_split x JOIN tx t ON t.id = x.tx_id WHERE t.user_id = ?",
    "tx_tag": "SELECT x.* FROM tx_tag x JOIN tx t ON t.id = x.tx_id WHERE t.user_id = ?",
    "schedule_price": "SELECT x.* FROM schedule_price x JOIN schedule s ON s.id = x.schedule_id WHERE s.user_id = ?",
    "budget_override": "SELECT x.* FROM budget_override x JOIN budget b ON b.id = x.budget_id WHERE b.user_id = ?",
    "goal_entry": "SELECT x.* FROM goal_entry x JOIN goal g ON g.id = x.goal_id WHERE g.user_id = ?",
}


def fingerprint(conn, uid) -> str:
    """Everything that's someone's, as one hash."""
    h = hashlib.sha256()
    for table in [*TABLES, "import_batch", "api_key", "notification", "channel", "calendar_link", "insight_seen", "push_device"]:
        if table in CHILDREN:
            rows = conn.execute(CHILDREN[table], (uid,)).fetchall()
        else:
            rows = conn.execute(f"SELECT * FROM {table} WHERE user_id = ?", (uid,)).fetchall()
        h.update(repr((table, sorted(tuple(r) for r in rows))).encode())
    return h.hexdigest()


def strays(conn) -> list:
    """Rows that point at a row of another person."""
    out = []
    for table, links in TABLES.items():
        for col, parent in links.items():
            if table in CHILDREN:
                owner, via = {"tx_split": ("tx", "tx_id"), "tx_tag": ("tx", "tx_id"), "schedule_price": ("schedule", "schedule_id"),
                              "budget_override": ("budget", "budget_id"), "goal_entry": ("goal", "goal_id")}[table]
                if col == via:
                    continue
                sql = f"""SELECT x.rowid FROM {table} x JOIN {owner} o ON o.id = x.{via} JOIN {parent} p ON p.id = x.{col} WHERE p.user_id != o.user_id"""
            else:
                sql = f"SELECT x.rowid FROM {table} x JOIN {parent} p ON p.id = x.{col} WHERE p.user_id != x.user_id"
            out += [(table, col, r[0]) for r in conn.execute(sql)]
    return out


@pytest.fixture
def two(conn, today, fixed_rates):  # noqa: F811
    """Alice with a bit of everything (all named with SECRET), and Bob, logged in."""
    today("2026-03-15")
    ua, an = new_user(conn)
    a = with_bank(conn, ua)
    full(a)
    jar = account(a, f"{SECRET} jar", "savings", "100")
    T.save(a, {"kind": "transfer", "amount": "5", "date": "2026-03-11", "account_id": a.bank, "to_account_id": jar})
    spend(a, "7", payee=f"{SECRET} shop", note=SECRET, tags=SECRET)
    conn.execute("UPDATE category SET name = name || ? WHERE user_id = ?", (SECRET, ua))
    conn.execute("UPDATE account SET name = name || ? WHERE user_id = ?", (SECRET, ua))
    apikeys.create(a, SECRET, True, True)
    conn.execute("INSERT INTO notification(user_id, key, icon, url, text, plain) VALUES (?, 'due:x', 'bell', '/month', ?, ?)", (ua, SECRET, SECRET))
    notify.add_device(a, {"endpoint": f"https://fcm.googleapis.com/fcm/send/{SECRET}", "keys": {"p256dh": UA_PUBLIC, "auth": AUTH}}, SECRET)
    alice = Browser(an)
    alice.post("/import", data={"csrf": alice.csrf, "account_id": a.bank}, files={"file": ("bank.csv", IT.encode("cp1252"), "text/csv")})
    assert a.value("SELECT count(*) FROM import_batch WHERE user_id = :me")
    ub, bn = new_user(conn)
    b = with_bank(conn, ub)
    return a, b, Browser(bn)


def test_nobody_reaches_anyone_elses_things(conn, two):
    a, b, bob = two
    ids = {t: [r[0] for r in conn.execute(f"SELECT id FROM {t} WHERE user_id = ?", (a.uid,))] for t in {t for _, _, t in ADDRESSES}}
    assert all(ids.values()), {t: n for t, n in ids.items() if not n}
    before, seen = fingerprint(conn, a.uid), []
    for method, address, table in ADDRESSES:
        for i in ids[table]:
            url = address.format(i)
            if method == "GET":
                r = bob.get(url)
            else:
                r = bob.post(url, data={"csrf": bob.csrf, "amount": "1", "name": "x", "kind": "expense", "date": "2026-03-10", "on": "1",
                                        "use": "new", "row": ["1", "2"], "entry": "1", "price": "1"})
            assert SECRET not in r.text, (method, url)
            assert r.status_code not in (200, 201, 204), (method, url, r.status_code)
            seen.append(r.status_code)
    assert fingerprint(conn, a.uid) == before
    assert set(seen) <= {303, 400, 404, 422}, set(seen)
    assert len(seen) > 80 and seen.count(404) > len(seen) * 3 // 4, (len(seen), {n: seen.count(n) for n in set(seen)})


def test_form_fields_cant_name_anyone_elses_things(conn, two):
    a, b, bob = two
    one = lambda t: conn.execute(f"SELECT max(id) FROM {t} WHERE user_id = ?", (a.uid,)).fetchone()[0]  # noqa: E731
    acc, cat, tx_id, bud, goal, sched = one("account"), one("category"), one("tx"), one("budget"), one("goal"), one("schedule")
    income = conn.execute("SELECT id FROM category WHERE user_id = ? AND kind = 'income'", (a.uid,)).fetchone()
    before = fingerprint(conn, a.uid)
    names = {"account_id": acc, "to_account_id": acc, "category_id": cat, "parent_id": cat, "other_account_id": acc, "part_of": acc,
             "from_id": bud, "to_id": bud, "id": tx_id, "split_category": cat, "goal_id": goal, "schedule_id": sched, "move_to": cat}
    plain = {"csrf": bob.csrf, "name": "mine", "kind": "expense", "amount": "5", "date": "2026-03-10", "next_date": "2026-03-20", "unit": "month",
             "target": "50", "count": "3", "text": "bar", "action": "category", "opening_balance": "1", "opening_date": "2026-01-01", "until_on": "2026-06-01",
             "pace": "amount", "monthly": "100", "late_weeks": "0", "days": "5", "price": "5", "rollover": "0"}
    for url in ("/add", "/transactions/bulk", "/repeating/new", "/budgets", "/budgets/move", "/accounts/new", "/installments/new", "/goals/new",
                "/wishes", "/last", "/last/pocket", "/last/take", "/rules/new", "/categories/new"):
        for field, value in names.items():
            for kind in ("expense", "transfer", "income", "bill"):
                bob.post(url, data={**plain, "kind": kind, field: str(value)})
        bob.post(url, data={**plain, **{k: str(v) for k, v in names.items()}})
    if income:
        bob.post("/add", data={**plain, "kind": "income", "category_id": str(income[0])})
    assert fingerprint(conn, a.uid) == before
    assert strays(conn) == []
    page = "".join(bob.get(u).text for u in ("/", "/transactions?all=1", "/accounts", "/budgets", "/repeating", "/goals", "/charts", "/rules", "/categories"))
    assert SECRET not in page


def test_the_stray_check_works(conn, two):
    """(It would see a row that points at someone else's.)"""
    a, b, _ = two
    t = spend(b, "1")
    conn.execute("UPDATE tx_split SET category_id = ? WHERE tx_id = ?", (conn.execute("SELECT max(id) FROM category WHERE user_id = ?", (a.uid,)).fetchone()[0], t))
    assert strays(conn) == [("tx_split", "category_id", conn.execute("SELECT rowid FROM tx_split WHERE tx_id = ?", (t,)).fetchone()[0])]
    conn.execute("DELETE FROM tx WHERE id = ?", (t,))


def test_an_import_of_someone_else_cant_be_used(conn, two):
    a, b, _ = two
    batch = conn.execute("SELECT max(id) FROM import_batch WHERE user_id = ?", (a.uid,)).fetchone()[0]
    for f in (lambda: importer.draft(b, batch), lambda: importer.finish(b, batch, ["1"])):
        with pytest.raises(Exception) as e:
            f()
        assert not re.search(SECRET, str(e.value))


ODD = ["", "0", "-1", "999999", "abc", "2026-13", "2026-00", "1e9", "9" * 40, "%00", "'", '"', "<b>", "2026-02-30", "２０２６", "null", "[]"]
PAGES = {"/": [], "/transactions": ["m", "q", "kind", "category", "account", "tag", "low", "high", "start", "end", "page", "none", "all", "trash"],
         "/month": ["m", "view"], "/budgets": ["m"], "/repeating": ["show"], "/installments": [], "/goals": [], "/accounts": [],
         "/charts": ["range", "from", "to", "category", "what"], "/charts/review": ["m"], "/charts/year": ["y", "year"], "/ahead": ["months", "m"],
         "/ahead/afford": ["price", "count"], "/last": [], "/categories": [], "/rules": ["show"], "/import": [], "/settings": [], "/bell": [],
         "/add": ["kind", "back", "date", "account", "copy"], "/export/transactions.csv": ["m", "q", "all", "category"], "/repeating/new": ["kind", "name", "amount", "back"],
         "/installments/new": [], "/goals/new": [], "/accounts/new": ["kind"], "/rules/new": ["text"], "/categories/new": ["kind", "parent"]}


def test_odd_addresses_never_break_a_page(conn, two):
    """Old bookmarks and hand-typed addresses: whatever is in them, a page or a polite 4xx, never a crash."""
    _, b, bob = two
    full(b)
    for page, params in PAGES.items():
        r = bob.get(page)
        assert r.status_code == 200 or (page == "/ahead/afford" and r.headers["location"] == "/ahead"), page  # (its form is on "look ahead")
        for p in params:
            for v in ODD:
                r = bob.get(page, params={p: v})
                assert r.status_code < 500, (page, p, v, r.status_code)
    for v in ODD:
        r = bob.get("/charts", params={"range": "custom", "from": v, "to": "2026-03"})
        assert r.status_code < 500, v
        r = bob.get("/transactions", params={"low": v, "high": v, "start": v, "end": v})
        assert r.status_code < 500, v


def test_odd_form_values_never_break_anything(conn, two):
    """Every form, with odd values in each field: a message, never a crash."""
    _, b, bob = two
    full(b)
    me = b
    one = lambda t: str(conn.execute(f"SELECT max(id) FROM {t} WHERE user_id = ?", (me.uid,)).fetchone()[0])  # noqa: E731
    ok = {"name": "x", "kind": "expense", "amount": "5", "date": "2026-03-10", "next_date": "2026-03-20", "unit": "month", "every_n": "1",
          "account_id": str(me.bank), "category_id": one("category"), "target": "50", "count": "3", "text": "bar", "opening_balance": "1",
          "opening_date": "2026-01-01", "until_on": "2026-06-01", "pace": "amount", "monthly": "100", "late_weeks": "0", "days": "5", "price": "5",
          "rollover": "0", "m": "2026-03", "from_id": one("budget"), "to_id": one("budget"), "id": one("tx"), "action": "category", "balance": "10"}
    forms = ["/add", "/transactions/bulk", "/repeating/new", "/budgets", "/budgets/move", "/accounts/new", "/installments/new", "/goals/new", "/wishes",
             "/last", "/last/pocket", "/last/take", "/rules/new", "/categories/new", "/settings", "/settings/rate", "/settings/reminders",
             f"/transactions/{one('tx')}", f"/repeating/{one('schedule')}", f"/accounts/{me.bank}", f"/accounts/{me.bank}/check",
             f"/goals/{one('goal')}/put", f"/goals/{one('goal')}/use", f"/goals/{one('goal')}/edit", f"/month/{one('occurrence')}/pay",
             f"/month/{one('occurrence')}/change", f"/categories/{one('category')}", f"/rules/{one('rule')}"]
    for url in forms:
        for field in ok:
            for v in ["", "-5", "abc", "9" * 30, "2026-02-30"]:
                r = bob.post(url, data={"csrf": bob.csrf, **ok, field: v})
                assert r.status_code < 500, (url, field, v, r.status_code)
