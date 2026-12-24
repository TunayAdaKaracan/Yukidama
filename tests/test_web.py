"""The pages: everyone only sees their own, the registration switch, CSRF, dialogs, backups."""
import gzip
import re
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app import apikeys, backups, budgets, categories, goals, importer, installments, notify, receipts, registration, rules, schedules
from app.config import get_settings
from app.main import app
from scripts.restore import RestoreError, restore

from .conftest import Browser, new_user, spend, with_bank

PAGES = ["/", "/transactions", "/month", "/month?view=calendar", "/budgets", "/repeating?show=subscription", "/accounts", "/repeating", "/categories", "/settings",
         "/add", "/repeating/new", "/accounts/new", "/categories/new", "/welcome", "/installments", "/installments/new", "/installments/new?kind=loan",
         "/goals", "/goals/new", "/goals/new?kind=emergency", "/charts", "/charts?range=custom&from=2020-01&to=2026-03", "/charts?range=year", "/charts/review", "/charts/year",
         "/last", "/ahead", "/ahead?months=12&m=2031-01", "/ahead/afford?price=100&count=6", "/ahead/debts",
         "/import", "/rules", "/rules/new", "/rules/new?text=payee", "/bell", "/settings/reminders", "/export/transactions.csv?all=1"]



def _pixel():
    import io

    from PIL import Image
    out = io.BytesIO()
    Image.new("RGB", (9, 9), "#fa8").save(out, "PNG")
    return out.getvalue()


PIXEL = _pixel()


@pytest.fixture
def two(conn):
    """Two people who both have some of everything, and the ids of the first one's things."""
    (a, an), (b, bn) = new_user(conn), new_user(conn)
    ma, mb = with_bank(conn, a), with_bank(conn, b)
    ids = {}
    for m in (ma, mb):
        ids[m.uid] = x = {"account": m.bank, "cat": categories.save(m, None, {"name": f"cat of {m.uid}", "kind": "expense"})}
        x["tx"] = spend(m, "12,34", m.today.isoformat(), x["cat"], payee=f"payee-of-{m.uid}", tags=f"tag{m.uid}")
        x["rule"] = schedules.create(m, {"kind": "subscription", "name": f"rule of {m.uid}", "amount": "5", "next_date": m.today.isoformat(), "unit": "month",
                                         "account_id": m.bank})
        x["occ"] = m.value("SELECT min(id) FROM occurrence WHERE user_id = :me")
        budgets.save(m, x["cat"], 10000, 0, m.period())
        x["budget"] = m.value("SELECT id FROM budget WHERE user_id = :me")
        x["tag"] = m.value("SELECT id FROM tag WHERE user_id = :me")
        x["plan"] = installments.create(m, {"name": f"plan of {m.uid}", "amount": "60", "count": "3", "next_date": m.today.isoformat(), "account_id": m.bank})
        x["goal"] = goals.save(m, {"name": f"goal of {m.uid}", "target": "300", "account_id": m.bank})
        goals.put(m, x["goal"], 1000)
        x["entry"] = goals.one(m, x["goal"])["entries"][0]["id"]
        x["way"] = rules.save(m, {"text": f"cat of {m.uid}", "category_id": x["cat"]})
        x["draft"] = importer.start(m, m.bank, f"cat of {m.uid}.csv", b"date;what;amount\n2026-01-01;shop;-5\n")
        x["key"] = m.value("SELECT max(id) FROM api_key WHERE user_id = :me") if apikeys.create(m, f"goal of {m.uid}", True, True) else 0
        x["photo"] = receipts.add(m, x["tx"], PIXEL)
        notify.collect(m)
        x["payee"] = m.value("SELECT min(id) FROM payee WHERE user_id = :me")
        x["wish"] = goals.wish(m, {"name": f"wish of {m.uid}", "amount": "20", "days": "0"})
    return Browser(an), Browser(bn), ids[a], ids[b], ma


def test_all_pages_work(two):
    a, _, x, _, _ = two
    for url in PAGES + [f"/transactions/{x['tx']}", f"/month/{x['occ']}", f"/repeating/{x['rule']}", f"/budgets/{x['budget']}", f"/accounts/{x['account']}",
                        f"/categories/{x['cat']}", f"/installments/{x['plan']}", f"/goals/{x['goal']}", f"/goals/{x['goal']}/edit", f"/rules/{x['way']}", f"/import/{x['draft']}", "/month?m=2030-05", "/budgets?m=2020-01", "/transactions?trash=1", "/transactions?q=a&all=1&page=2"]:
        r = a.get(url)
        assert r.status_code == 200, (url, r.status_code)
        assert "no-store" in r.headers["cache-control"]
        if "/export/" in url:
            continue
        assert "script-src 'self' 'nonce-" in r.headers["content-security-policy"]
        assert not re.search(r'<[a-z]+ [^<>]*=(&quot;|&#34;|&#39;)', r.text), (url, "an attribute was written as escaped text")
        dialog = a.get(url, headers={"X-Dialog": "1"})
        assert dialog.status_code == 200 and "<html" not in dialog.text


def test_nobody_sees_or_changes_anyone_elses_things(two, conn):
    a, b, x, y, ma = two
    dump = lambda: [conn.execute(f"SELECT * FROM {t} WHERE user_id = ? ORDER BY 1", (ma.uid,)).fetchall()
                    for t in ("account", "category", "tag", "payee", "schedule", "occurrence", "tx", "budget", "goal", "wish", "rule", "import_batch", "api_key", "receipt", "notification", "channel")] + \
        [conn.execute("SELECT s.* FROM tx_split s JOIN tx ON tx.id = s.tx_id WHERE tx.user_id = ?", (ma.uid,)).fetchall()]
    dump = (lambda f: lambda: [[tuple(r) for r in rows] for rows in f()])(dump)
    a.get("/")  # (brings the payments up to date)
    before = dump()
    for url in PAGES:
        text = b.get(url).text
        assert not any(f"{word} {ma.uid}" in text for word in ("rule of", "plan of", "goal of", "wish of", "cat of")) and f"payee-of-{ma.uid}" not in text, url
    for url in (f"/transactions/{x['tx']}", f"/add?copy={x['tx']}", f"/month/{x['occ']}", f"/repeating/{x['rule']}", f"/budgets/{x['budget']}",
                f"/accounts/{x['account']}", f"/categories/{x['cat']}", f"/transactions?account={x['account']}", f"/transactions?category={x['cat']}",
                f"/installments/{x['plan']}", f"/repeating/{x['plan']}", f"/goals/{x['goal']}", f"/goals/{x['goal']}/edit", f"/rules/{x['way']}", f"/import/{x['draft']}", f"/receipts/{x['photo']}",
                f"/rules/new?text=a&category={x['cat']}", f"/export/transactions.csv?account={x['account']}"):
        assert b.get(url).status_code == 404, url
    good = {"amount": "1", "date": "2026-01-01", "name": "x", "kind": "expense", "account_id": y["account"], "unit": "month", "next_date": "2026-01-01"}
    for url, data in [(f"/transactions/{x['tx']}", good), (f"/transactions/{x['tx']}/trash", {}), (f"/transactions/{x['tx']}/restore", {}),
                      ("/transactions/bulk", {"id": x["tx"], "action": "delete"}), (f"/month/{x['occ']}/pay", {}), (f"/month/{x['occ']}/undo", {}),
                      (f"/month/{x['occ']}/skip", {}), (f"/month/{x['occ']}/change", {"amount": "1", "due_on": "2026-01-01"}),
                      (f"/repeating/{x['rule']}", {**good, "kind": "bill"}), (f"/repeating/{x['rule']}/delete", {}), (f"/repeating/{x['rule']}/pause", {}),
                      (f"/repeating/{x['rule']}/cancel", {}), (f"/budgets/{x['budget']}/remove", {}),
                      ("/budgets/move", {"from_id": x["budget"], "to_id": y["budget"], "amount": "1"}), (f"/accounts/{x['account']}", {**good, "kind": "bank"}),
                      (f"/accounts/{x['account']}/check", {"real": "5"}), (f"/accounts/{x['account']}/delete", {}), (f"/accounts/{x['account']}/archive", {}),
                      (f"/accounts/{x['account']}/up", {}), (f"/categories/{x['cat']}", {"name": "mine"}), (f"/categories/{x['cat']}/delete", {}),
                      (f"/tags/{x['tag']}", {"delete": "1"}), (f"/tags/{x['tag']}", {"name": "mine"}),
                      (f"/installments/{x['plan']}", good), (f"/installments/{x['plan']}/close", {"amount": "1"}), (f"/installments/{x['plan']}/delete", {}),
                      (f"/goals/{x['goal']}/put", {"amount": "1"}), (f"/goals/{x['goal']}/use", {"amount": "1"}), (f"/goals/{x['goal']}/entry", {"entry": x["entry"]}),
                      (f"/goals/{x['goal']}/archive", {}), (f"/goals/{x['goal']}/delete", {}), (f"/goals/{x['goal']}/edit", {"name": "a", "target": "1", "account_id": y["account"]}),
                      (f"/wishes/{x['wish']}/drop", {}), (f"/last/switch/{x['rule']}", {}), (f"/repeating/suggestion/{x['payee']}/ignore", {}), (f"/repeating/suggestion/{x['payee']}/undo", {}), (f"/rules/{x['way']}", {"text": "abc", "rename": "x"}), (f"/rules/{x['way']}/delete", {}),
                      (f"/import/{x['draft']}", {"row": "0"}), (f"/import/{x['draft']}/columns", {"date": "0"}), (f"/import/{x['draft']}/undo", {}),
                      (f"/receipts/{x['photo']}/delete", {}), (f"/settings/keys/{x['key']}/delete", {})]:
        assert b.act(url, **data).status_code == 404, url
    # their ids inside my own forms
    for url, data in [("/rules/new", {"text": "abc", "category_id": x["cat"]}), ("/rules/new", {"text": "abc", "other_account_id": x["account"]}),
                      ("/add", {**good, "account_id": x["account"]}), ("/add", {**good, "category_id": x["cat"]}),
                      ("/add", {**good, "kind": "transfer", "to_account_id": x["account"]}), ("/repeating/new", {**good, "kind": "bill", "account_id": x["account"]}),
                      ("/budgets", {"category_id": x["cat"], "amount": "5"}), (f"/month/{y['occ']}/pay", {"account_id": x["account"]}),
                      (f"/categories/{y['cat']}/delete", {"move_to": x["cat"]}), ("/categories/new", {"name": "kid", "parent_id": x["cat"], "kind": "expense"}),
                      ("/transactions/bulk", {"id": y["tx"], "action": "category", "category_id": x["cat"]}),
                      ("/installments/new", {**good, "count": "3", "account_id": x["account"]}), ("/goals/new", {"name": "a", "target": "5", "account_id": x["account"]}),
                      ("/goals/new", {"name": "a", "target": "5", "account_id": y["account"], "wish": x["wish"]}),
                      ("/goals/new", {"name": "a", "target": "5", "account_id": y["account"], "auto_amount": "1", "auto_schedule_id": x["rule"]}),
                      (f"/goals/{y['goal']}/put", {"amount": "1", "from_account": x["account"]}), (f"/goals/{y['goal']}/use", {"amount": "1", "account_id": x["account"]}),
                      (f"/goals/{y['goal']}/entry", {"entry": x["entry"]}),
                      ("/accounts/new", {"name": "c", "kind": "bank", "part_of": x["account"]}), ("/last/take", {"amount": "1", "to": x["account"]}),
                      ("/accounts/new", {"name": "c", "kind": "credit_card", "statement_day": "5", "due_day": "9", "pay_from": x["account"]})]:
        assert b.act(url, _dialog=True, **data).status_code in (404, 422), (url, data)
    assert dump() == before


def test_visitors_get_the_login_page_and_admins_only_admin():
    c = TestClient(app, follow_redirects=False)
    for url in PAGES + ["/admin"]:
        assert c.get(url).headers["location"].startswith("/login")
    assert c.get("/healthz").json() == {"ok": True} and c.get("/nope").status_code == 404


def test_forms_need_their_token(two):
    a, _, x, _, _ = two
    for url in ("/add", f"/transactions/{x['tx']}/trash", "/settings", "/logout", "/accounts/new"):
        assert a.post(url, data={"csrf": "wrong"}).status_code in (400, 403), url


def test_adding_in_the_little_window(two):
    a, _, x, _, _ = two
    r = a.act("/add", _dialog=True, kind="expense", amount="nope", account_id=x["account"], payee="<b>bar</b>")
    assert r.status_code == 422 and "&lt;b&gt;bar" in r.text and "<html" not in r.text
    r = a.act("/add", _dialog=True, kind="expense", amount="5", account_id=x["account"], category_id=x["cat"], back="https://evil.example/")
    assert r.status_code == 204 and r.headers["x-location"] == "/"
    page = a.get("/").text
    assert "left for" in page and re.search(r'action="/transactions/\d+/trash"', page)  # what's left, and an undo
    assert "left for" not in a.get("/").text.split('id="toast"')[1][:400]


def test_first_visit(conn):
    uid, name = new_user(conn)
    conn.execute("UPDATE user SET prefs_json = '{}' WHERE id = ?", (uid,))
    a = Browser(name)
    assert a.get("/").headers["location"] == "/welcome"
    assert a.act("/welcome", currency="USD", number_format="us", month_start_day="40", name="x").status_code == 422
    r = a.act("/welcome", currency="USD", number_format="us", month_start_day="15", name="my bank", opening_balance="1,250.50", starter=["groceries"])
    assert r.status_code == 303
    assert "$1,250.50" in a.get("/accounts").text and "groceries" in a.get("/categories").text
    a.act("/settings", currency="EUR", number_format="us", timezone="Europe/Rome")
    assert "$1,250.50" in a.get("/accounts").text  # the currency stays


def test_tick_from_the_page(two):
    a, _, x, _, _ = two
    r = a.act(f"/month/{x['occ']}/pay", back="/month")
    assert r.status_code == 303 and "s-paid" in a.get("/month").text
    a.act(f"/month/{x['occ']}/undo")
    assert "s-paid" not in a.get("/month").text


# ---------------------------------------------------------------- the registration switch
@pytest.fixture
def owner(conn):
    yield Browser("kutup", "pw-kutup")
    registration.switch(conn, "closed")
    get_settings.cache_clear()


def join(name, **more):
    return TestClient(app, follow_redirects=False).post("/register", data={"username": name, "password": "snowy-paws", "again": "snowy-paws", **more})


def test_the_switch_works_right_away(owner):
    assert join("early1").status_code == 400
    owner.act("/admin/registration", mode="open")
    page = TestClient(app).get("/register").text
    assert 'name="password"' in page
    assert join("open1").headers["location"] == "/welcome"
    owner.act("/admin/registration", mode="closed")  # someone still has the form open
    assert join("late1").status_code == 400 and 'name="password"' not in TestClient(app).get("/register").text
    assert "/register" not in TestClient(app).get("/login").text


def test_invites(owner, conn):
    owner.act("/admin/registration", mode="invite")
    owner.act("/admin/invites", uses="1", days="7")
    code = conn.execute("SELECT code FROM invite ORDER BY created_at DESC, rowid DESC").fetchone()[0]
    assert join("inv1").status_code == 400 and join("inv1", invite="wrong").status_code == 400
    assert join("inv1", invite=code).status_code == 303
    assert join("inv2", invite=code).status_code == 400


def test_closing_by_itself(owner, conn):
    owner.act("/admin/registration", mode="open", places="1")
    assert join("place1").status_code == 303 and join("place2").status_code == 400
    ago = (datetime.now(timezone.utc) - timedelta(seconds=5)).strftime("%Y-%m-%d %H:%M:%S")
    registration.switch(conn, "open", ago)
    assert join("timed1").status_code == 400
    assert owner.act("/admin/registration", mode="open", closes_at="2020-01-01T10:00").status_code == 303
    assert registration.state(conn).mode == "closed"  # refused, so nothing changed


def test_bots_and_odd_names(owner):
    owner.act("/admin/registration", mode="open")
    assert join("botty", website="x").status_code == 400
    for name in ("", "a b", "KUTUP", "x" * 50, "<b>"):
        assert join(name).status_code == 400, name


def test_admins_cant_reach_the_owners_corner(conn):
    _, name = new_user(conn, role="admin")
    _, plain = new_user(conn)
    a, u = Browser(name), Browser(plain)
    assert a.get("/admin").status_code == 200 and u.get("/admin").status_code in (403, 404)
    owner_id = conn.execute("SELECT id FROM user WHERE role = 'owner'").fetchone()[0]
    snap = backups.make()
    assert a.get(f"/admin/backups/{snap.name}").status_code == 404
    for url, data in (("/admin/site", {"title": "mine"}), ("/admin/backups", {}), (f"/admin/people/{owner_id}/delete", {"confirm": "kutup"}),
                      (f"/admin/people/{owner_id}/link", {}), (f"/admin/people/{owner_id}/disable", {})):
        a.act(url, **data)
        assert u.act(url, **data).status_code in (403, 404)
    assert get_settings().title == "Yukidama"
    assert tuple(conn.execute("SELECT role, disabled FROM user WHERE id = ?", (owner_id,)).fetchone()) == ("owner", 0)


def test_admin_pages_and_password_links(owner, conn):
    for tab in ("people", "invites", "site", "backups", "activity"):
        assert owner.get(f"/admin?tab={tab}").status_code == 200
    uid, name = new_user(conn)
    link = re.search(r'data-copy="[^"]*(/reset/[^"]+)"', owner.act(f"/admin/people/{uid}/link").text).group(1)
    c = TestClient(app, follow_redirects=False)
    assert c.post(link, data={"password": "new-paws-1", "again": "new-paws-1"}).status_code == 303
    assert c.post(link, data={"password": "new-paws-2", "again": "new-paws-2"}).status_code == 400
    Browser(name, "new-paws-1")
    assert owner.act(f"/admin/people/{uid}/delete", confirm="wrong") and conn.execute("SELECT 1 FROM user WHERE id = ?", (uid,)).fetchone()
    owner.act(f"/admin/people/{uid}/delete", confirm=name)
    assert not conn.execute("SELECT 1 FROM user WHERE id = ?", (uid,)).fetchone()


def test_deleting_someone_with_data(owner, two, conn):
    *_, ma = two
    name = conn.execute("SELECT username FROM user WHERE id = ?", (ma.uid,)).fetchone()[0]
    assert owner.act(f"/admin/people/{ma.uid}/delete", confirm=name).status_code == 303
    for t in ("tx", "account", "schedule", "occurrence", "budget", "category", "tag", "payee", "goal", "wish", "insight_seen"):
        assert conn.execute(f"SELECT count(*) FROM {t} WHERE user_id = ?", (ma.uid,)).fetchone()[0] == 0, t


def test_leaving_takes_everything_and_only_yours(owner, two, conn):
    from .test_inout import photo
    from .test_security import fingerprint
    a, _, _, _, ma = two
    name = conn.execute("SELECT username FROM user WHERE id = ?", (ma.uid,)).fetchone()[0]
    other = conn.execute("SELECT id FROM user WHERE id != ? AND role = 'user' ORDER BY id DESC", (ma.uid,)).fetchone()[0]
    before = fingerprint(conn, other)
    tx_id = ma.value("SELECT id FROM tx WHERE user_id = :me LIMIT 1")
    file = receipts.folder() / conn.execute("SELECT file FROM receipt WHERE id = ?", (receipts.add(ma, tx_id, photo()),)).fetchone()[0]
    notify.set_channel(ma, "ntfy", "a-long-topic")
    assert file.exists() and "delete my account" in a.get("/settings").text
    # it has to be meant
    assert "not your password" in a.act("/settings/delete", _dialog=True, password="wrong", username_again=name).json()["error"]
    assert "exactly" in a.act("/settings/delete", _dialog=True, password="snowy-paws", username_again=name.upper()).json()["error"]
    assert ma.value("SELECT count(*) FROM tx WHERE user_id = :me") and file.exists()
    # the owner can't (the site would make an empty one again)
    page = owner.get("/settings").text
    assert "you run this site" in page and 'action="/settings/delete"' not in page
    assert "you run this site" in owner.act("/settings/delete", _dialog=True, password="pw-kutup", username_again="kutup").json()["error"]
    r = a.act("/settings/delete", password="snowy-paws", username_again=f" {name} ")
    assert r.status_code == 303 and r.headers["location"] == "/login" and 'yd_session=""' in r.headers.get("set-cookie", "")
    left = [t for (t,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
            if "user_id" in [c[1] for c in conn.execute(f"PRAGMA table_info({t})")]
            and conn.execute(f"SELECT count(*) FROM {t} WHERE user_id = ?", (ma.uid,)).fetchone()[0]]
    assert left == [] and not conn.execute("SELECT 1 FROM user WHERE id = ?", (ma.uid,)).fetchone()
    assert not file.exists() and not conn.execute("PRAGMA foreign_key_check").fetchall()  # nothing left pointing at what's gone
    assert fingerprint(conn, other) == before  # nobody else lost anything
    assert conn.execute("SELECT actor_id, details_json FROM audit_log WHERE action = 'user.delete_self'").fetchall()[-1][0] is None
    assert name not in conn.execute("SELECT details_json FROM audit_log WHERE action = 'user.delete_self'").fetchall()[-1][0]
    assert a.get("/").status_code in (302, 303, 307)  # logged out everywhere
    with pytest.raises(AssertionError):
        Browser(name)


def test_starting_over_empties_the_pantry_and_keeps_the_account(two, conn):
    import json
    from app import people
    from .test_inout import photo
    from .test_security import fingerprint
    a, _, _, _, ma = two
    name = conn.execute("SELECT username FROM user WHERE id = ?", (ma.uid,)).fetchone()[0]
    other = conn.execute("SELECT id FROM user WHERE id != ? AND role = 'user' ORDER BY id DESC", (ma.uid,)).fetchone()[0]
    before = fingerprint(conn, other)
    tx_id = ma.value("SELECT id FROM tx WHERE user_id = :me LIMIT 1")
    file = receipts.folder() / conn.execute("SELECT file FROM receipt WHERE id = ?", (receipts.add(ma, tx_id, photo()),)).fetchone()[0]
    notify.set_channel(ma, "ntfy", "a-long-topic")
    key = apikeys.create(ma, "phone", True, True)
    people.set_prefs(conn, ma.user, number_format="us", notify_hour=9)
    # every table of someone's is either cleared or kept on purpose, so a new table can't be forgotten
    mine = {t for (t,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
            if "user_id" in [c[1] for c in conn.execute(f"PRAGMA table_info({t})")]}
    assert mine == set(people.CLEARED) | set(people.KEPT) and not set(people.CLEARED) & set(people.KEPT)
    assert "start over" in a.get("/settings").text
    # it has to be meant
    assert "not your password" in a.act("/settings/start-over", _dialog=True, password="wrong", username_again=name).json()["error"]
    assert "exactly" in a.act("/settings/start-over", _dialog=True, password="snowy-paws", username_again="nope").json()["error"]
    assert ma.value("SELECT count(*) FROM tx WHERE user_id = :me") and file.exists()
    r = a.act("/settings/start-over", password="snowy-paws", username_again=name)
    assert r.status_code == 303 and r.headers["location"] == "/welcome"
    for t in people.CLEARED:
        assert not conn.execute(f"SELECT count(*) FROM {t} WHERE user_id = ?", (ma.uid,)).fetchone()[0], t
    assert not conn.execute("SELECT count(*) FROM tx_fts WHERE rowid NOT IN (SELECT id FROM tx)").fetchone()[0]
    assert not file.exists() and not conn.execute("PRAGMA foreign_key_check").fetchall()
    assert fingerprint(conn, other) == before  # nobody else lost anything
    # still the same account, still logged in, keys and reminders kept; setup choices gone, reminder choices kept
    prefs = json.loads(conn.execute("SELECT prefs_json FROM user WHERE id = ?", (ma.uid,)).fetchone()[0])
    assert prefs == {"notify_hour": 9}
    assert conn.execute("SELECT count(*) FROM channel WHERE user_id = ?", (ma.uid,)).fetchone()[0] == 1
    assert apikeys.user_of(conn, key)
    home = a.get("/", follow_redirects=False)
    assert home.status_code == 303 and home.headers["location"] == "/welcome"
    # and it works like the first day
    a.act("/welcome", currency="EUR", number_format="eu", month_start_day="1", name="fresh bank", opening_balance="12,50")
    assert a.get("/").status_code == 200 and "fresh bank" in a.get("/accounts").text
    Browser(name)  # the password still works


def test_backup_and_restore(two, tmp_path, conn):
    snap = backups.make()
    raw = tmp_path / "x.db"
    raw.write_bytes(gzip.decompress(snap.read_bytes()))
    copy = sqlite3.connect(raw)
    assert copy.execute("SELECT count(*) FROM session").fetchone()[0] == 0
    copy.close()
    data = tmp_path / "data"
    data.mkdir()
    (data / "app.db").write_bytes(b"old one")
    aside = restore(snap, data)
    assert (aside / "app.db").read_bytes() == b"old one"
    back = sqlite3.connect(data / "app.db")
    assert back.execute("SELECT count(*) FROM tx").fetchone()[0] == conn.execute("SELECT count(*) FROM tx").fetchone()[0]
    back.close()
    (tmp_path / "bad.db.gz").write_bytes(b"not a backup")
    with pytest.raises(RestoreError):
        restore(tmp_path / "bad.db.gz", data)
    assert (data / "app.db").stat().st_size > 1000


def test_site_settings_save(owner):
    owner.act("/admin/site", title="Our den")
    assert "Our den" in owner.get("/settings").text
    owner.act("/admin/site", title="Yukidama")
    assert owner.act("/admin/site", timezone="Mars/Base").status_code == 303 and get_settings().timezone == "Europe/Rome"


def test_a_plan_cheaper_than_its_price_shows_no_extra_cost(conn, today):
    today("2026-03-15")
    uid, name = new_user(conn)
    me, b = with_bank(conn, uid), Browser(name)
    plan = {"name": "phone", "mode": "total", "amount": "1000", "count": "6", "next_date": "2026-03-31", "account_id": me.bank}
    dear, cheap = installments.create(me, {**plan, "price": "940"}), installments.create(me, {**plan, "price": "1100"})
    assert "60,00\u00a0€ more than paying at once" in re.sub(r"<[^>]+>", "", b.get(f"/installments/{dear}").text)
    assert "more than paying at once" not in b.get(f"/installments/{cheap}").text


def test_the_footer_links_to_the_source_code(owner):
    """AGPL-3.0: whoever runs a copy points the footer at the code they run."""
    assert 'href="https://github.com/TunayAdaKaracan/yukidama"' in owner.get("/settings").text
    owner.act("/admin/site", repository="https://github.com/someone/their-fork/")
    page = owner.get("/settings").text
    assert 'href="https://github.com/someone/their-fork"' in page and "TunayAdaKaracan" not in page
    assert "#i-github" in page
    owner.act("/admin/site", repository="not a link")  # refused: it stays as it was
    assert get_settings().repository == "https://github.com/someone/their-fork"
    owner.act("/admin/site", repository="https://github.com/TunayAdaKaracan/yukidama")


def test_odd_addresses_dont_crash(two):
    a, *_ = two
    for url in ("/transactions/" + "9" * 40, "/transactions?category=" + "9" * 40, "/transactions?page=-3", "/month?m=2026-99", "/budgets?m=0000-00", "/month?m=9999-12",
                "/transactions?m=0001-01", "/add?copy=x", "/add?line=" + "9" * 200, "/repeating/new?kind=x", "/month/1/nope"):
        assert a.get(url).status_code < 500, url


def test_installments_goals_and_cards_through_the_pages(two, conn):
    a, _, x, _, ma = two
    p = a.get("/installments/preview?kind=installment&mode=total&amount=100&count=3&number=1&next_date=" + ma.today.isoformat())
    assert p.status_code == 200 and "3 payments" in p.text and "<html" not in p.text
    assert a.get("/installments/preview?amount=x&count=3").status_code == 200
    assert a.act("/installments/new", _dialog=True, name="bike", amount="100", count="1", account_id=x["account"]).status_code == 422
    assert a.act(f"/installments/{x['plan']}/close", amount="60").status_code == 303
    assert a.act(f"/goals/{x['goal']}/put", amount="290").headers["location"].endswith("done=1")
    assert "you did it" in a.get(f"/goals/{x['goal']}?done=1").text
    assert a.act(f"/goals/{x['goal']}/use", amount="300").status_code == 303
    assert a.act("/goals/new", name="wish", target="20", account_id=x["account"], wish=x["wish"]).status_code == 303
    assert conn.execute("SELECT status FROM wish WHERE id = ?", (x["wish"],)).fetchone()[0] == "goal"
    a.act("/accounts/new", name="blue", kind="credit_card", opening_balance="80", opening_date="2026-01-01", statement_day="1", due_day="28", pay_from=x["account"], in_net_worth="1")
    page = a.get("/accounts").text
    assert "this bill" in page and "next bill, so far" in page and "blue bill" in a.get("/month").text
    card = conn.execute("SELECT id FROM account WHERE name = 'blue' AND user_id = ?", (ma.uid,)).fetchone()[0]  # (one database for all the tests)
    rule = conn.execute("SELECT id FROM schedule WHERE kind = 'card' AND user_id = ?", (ma.uid,)).fetchone()[0]
    assert a.get(f"/accounts/{card}").status_code == 200
    for url in (f"/repeating/{rule}/delete", f"/repeating/{x['plan']}/pause", f"/repeating/{x['plan']}"):  # these have their own pages
        assert a.act(url, name="x").status_code == 404
    for url in ("/charts?range=x&category=y", "/charts/review?m=2999-01", "/charts/year?y=1", "/ahead?months=99&m=nope", "/ahead/afford?price=", "/ahead/debts?name=a&owed=x&rate=&minimum=1"):
        assert a.get(url).status_code < 500, url
    a.act("/insights/dismiss", key="k" * 500)


def test_amounts_inside_sentences_can_be_hidden():
    from types import SimpleNamespace

    from app.web import veil
    for currency, text, n in (("EUR", "kept 1.422,89 € <b>, then −3 €.", 2), ("USD", "from $1,250.50 to $7.", 2)):
        out = str(veil({"me": SimpleNamespace(currency=currency)}, text))
        assert out.count('class="amt"') == n and "<b>" not in out


def test_ignoring_a_suggested_subscription(conn, today):
    today("2026-03-15")
    uid, name = new_user(conn)
    m = with_bank(conn, uid)
    for shop in ("ATM", "films", "gym", "paper", "water"):
        for day in ("2026-01-10", "2026-02-10", "2026-03-10"):
            spend(m, "9", day, payee=shop)
    a = Browser(name)
    assert "and 2 more" in a.get("/repeating").text and len(schedules.suspects(m)) == 5
    id_ = next(x["id"] for x in schedules.suspects(m) if x["name"] == "ATM")
    a.act(f"/repeating/suggestion/{id_}/ignore")
    page = a.get("/repeating").text
    assert "won&#39;t suggest ATM again" in page and "ignored suggestions (1)" in page and "ATM" not in {x["name"] for x in schedules.suspects(m)}
    a.act(f"/repeating/suggestion/{id_}/undo")
    assert "ATM" in {x["name"] for x in schedules.suspects(m)} and "ignored suggestions" not in a.get("/repeating").text


def test_one_page_for_everything_that_repeats(conn, today):
    today("2026-03-15")
    uid, name = new_user(conn)
    m = with_bank(conn, uid)
    base = {"account_id": m.bank, "every_n": "1", "unit": "month", "next_date": "2026-03-20", "shift": "none"}
    for kind, what, n in (("bill", "the rent", "300"), ("subscription", "some films", "10"), ("subscription", "old music", "5"), ("income", "from dad", "200")):
        schedules.create(m, {**base, "kind": kind, "name": what, "amount": n})
    schedules.cancel(m, m.value("SELECT id FROM schedule WHERE user_id = :me AND name = 'old music'"), True)
    a = Browser(name)
    page = a.get("/repeating").text
    assert all(x in page for x in ("the rent", "some films", "from dad", "old music", "cancelled or ended (1)", "120,00"))
    page = a.get("/repeating?show=subscription").text
    assert "some films" in page and "the rent" not in page and "from dad" not in page
    r = a.get("/subscriptions")
    assert r.status_code == 303 and r.headers["location"] == "/repeating?show=subscription"


def test_searching_and_regrouping_a_whole_store(conn, today):
    from app import rules
    from app import transactions as T
    today("2026-03-15")
    uid, name = new_user(conn)
    m = with_bank(conn, uid)
    food, fun = (categories.save(m, None, {"name": n, "kind": "expense"}) for n in ("food", "fun"))
    march = [spend(m, "5", "2026-03-10", payee="Lidl") for _ in range(2)]
    old = [spend(m, "6", f"2026-0{k}-10", payee="Lidl") for k in (1, 2)]
    split = T.save(m, {"kind": "expense", "amount": "8", "date": "2026-02-11", "account_id": m.bank, "payee": "Lidl", **{}})
    conn.execute("UPDATE tx_split SET amount = 300, category_id = ? WHERE tx_id = ?", (fun, split))
    conn.execute("INSERT INTO tx_split(tx_id, category_id, amount) VALUES (?,?,500)", (split, food))
    other = spend(m, "7", "2026-02-12", payee="bakery")
    cat = lambda i: [s["category_id"] for s in T.get(m, i)["splits"]]
    a = Browser(name)
    # one month: it says there's more. A new search looks everywhere by itself, and stays in the month when asked to
    assert "3 more</b> in other months" in a.get("/transactions?m=2026-03&q=lidl").text
    r = a.get("/transactions?m=2026-03&was=-&q=lidl")
    assert r.status_code == 303 and "all=1" in r.headers["location"] and "q=lidl" in r.headers["location"]
    assert "5 transactions" in a.get(r.headers["location"]).text
    assert a.get("/transactions?m=2026-03&was=lidl&q=lidl").status_code == 200
    # the hint on the home page says where they are
    T.bulk(m, march, "category", {"category_id": food})
    assert [(o["open"], o["months"]) for o in rules.offers(m)] == [(2, "January 2026 to February 2026")]
    # everything that matches, not only the ticked ones. The one split by hand stays
    a.act("/transactions/bulk", id=str(march[0]), matching="1", query="m=2026-03&q=lidl&all=1", action="category", category_id=str(fun))
    assert [cat(i) for i in march + old] == [[fun]] * 4 and cat(split) == [fun, food] and cat(other) == [None]
    assert "4 transactions changed. The others are split" in a.get("/transactions").text
    a.act("/transactions/bulk", id=str(march[0]), action="category", category_id="?")  # nothing picked yet: nothing is wiped
    assert cat(march[0]) == [fun]
    # from one of them: all the others too
    page = a.get(f"/transactions/{march[0]}").text
    assert "all 4 from Lidl" in page and "without a category</option>" not in page
    form = {"kind": "expense", "amount": "5", "date": "2026-03-10", "account_id": str(m.bank), "payee": "Lidl"}
    assert a.act(f"/transactions/{march[0]}", **form, category_id="", also="all").status_code == 422 and cat(march[0]) == [fun]
    a.act(f"/transactions/{march[0]}", **form, category_id=str(food), also="all")
    assert [cat(i) for i in march + old] == [[food]] * 4 and cat(split) == [fun, food]
    conn.execute("UPDATE tx_split SET category_id = NULL WHERE tx_id = ?", (old[0],))
    a.act(f"/transactions/{march[0]}", **form, category_id=str(fun), also="open")
    assert [cat(i) for i in march + old] == [[fun], [food], [fun], [food]]
    # someone else's list can't be reached with it
    _, stranger = new_user(conn)
    Browser(stranger).act("/transactions/bulk", matching="1", query="all=1", action="delete")
    assert conn.execute("SELECT count(*) FROM tx WHERE user_id = ? AND deleted_at IS NOT NULL", (uid,)).fetchone()[0] == 0


def test_home_shows_what_you_have_with_the_banks_one_by_one(conn, today):
    import html as H
    today("2026-03-15")
    uid, name = new_user(conn)
    m = with_bank(conn, uid)
    from tests.conftest import account
    from app import wallets
    account(m, "jar", "savings", "500")
    account(m, "wallet", "cash", "40")
    account(m, "visa", "credit_card", "-120")
    wallets.create(m, {"name": "hidden bank", "kind": "bank", "opening_balance": "999", "opening_date": "2026-01-01", "in_net_worth": "0"})
    page = H.unescape(Browser(name).get("/").text)
    box = page[page.index('class="o2 panel worth-box"'):page.index('class="o2b panel glance"')]
    flat = re.sub(r"<[^>]+>", "", box).replace("\u2212", "-").replace("\xa0", " ")
    assert "1.540,00 €" in flat  # everything: 1000 + 500 + 40
    assert "you owe 120,00 €, so 1.420,00 € is really yours" in flat
    assert ">bank<" in box and ">jar<" in box and "1.000,00" in box and "500,00" in box
    assert "hidden bank" not in box and ">wallet<" not in box and ">visa<" not in box
    assert "and cash 40,00 €, cards -120,00 €." in re.sub(r"<[^>]+>", "", box).replace("\u2212", "-").replace("\xa0", " ")


def _page_text(browser, url):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", browser.get(url).text).replace("\xa0", " "))


def test_a_day_on_the_calendar_opens_that_day(conn, today):
    """The calendar linked to #d-<day> on the same page: on a long month that day wasn't even there."""
    today("2026-03-20")
    uid, name = new_user(conn)
    me = with_bank(conn, uid)
    for i in range(60):  # more than one page of the list
        spend(me, "1", day=f"2026-03-{1 + i % 18:02d}", payee=f"shop {i}")
    spend(me, "42", day="2026-03-02", payee="the one")
    b = Browser(name)
    page = b.get("/transactions?m=2026-03").text
    assert 'href="/transactions?start=2026-03-02&amp;end=2026-03-02"' in page and 'href="#d-' not in page
    day = _page_text(b, "/transactions?start=2026-03-02&end=2026-03-02")
    assert "spent 46,00 €" in day and "the one" in day and "shop 18" not in day  # 42 + four 1s on the 2nd
    assert 'href="/transactions?m=2026-03">all of' in b.get("/transactions?start=2026-03-02&end=2026-03-02").text
    assert 'href="/transactions?start=2026-03-02&amp;end=2026-03-02"' in b.get("/charts").text


def test_chart_links_stop_at_today_like_the_charts(conn, today):
    """Charts count up to today; something written down for later this month made their lists bigger."""
    today("2026-03-20")
    uid, name = new_user(conn)
    me = with_bank(conn, uid)
    spend(me, "30", day="2026-03-10")
    spend(me, "70", day="2026-03-28")  # written down for later this month
    b = Browser(name)
    page = b.get("/charts?range=1").text
    assert "/transactions?start=2026-03-01&amp;end=2026-03-20" in page and 'href="/transactions?m=2026-03"' not in page
    assert "spent 30,00 €" in _page_text(b, "/transactions?start=2026-03-01&end=2026-03-20&kind=expense")
