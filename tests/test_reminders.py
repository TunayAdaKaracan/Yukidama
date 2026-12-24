"""The bell, messages, the calendar link, and the phone app that never keeps a number."""
import json
import logging
from datetime import datetime

import pytest

from app import calendar_feed, config, notify, secretbox, wallets
from app import schedules as S
from app import transactions as T
from app.errors import Problem

from .conftest import Browser, new_user, spend, with_bank

TOPIC = "https://ntfy.sh/my-long-topic"


@pytest.fixture
def sent(monkeypatch):
    out = []
    monkeypatch.setattr(notify, "_post", lambda url, payload: out.append((url, payload)))
    return out


def bill(me, name="rent", amount="700", on="2026-03-17", **more):
    return S.create(me, {"kind": "bill", "name": name, "amount": amount, "unit": "month", "next_date": on, "account_id": me.bank, **more})


def texts(me):
    return [r["text"].replace("\u00a0", " ") for r in notify.latest(me)]


def test_what_the_bell_says(me):
    bill(me)
    bill(me, "phone", "20", "2026-03-12")
    bill(me, "later", "20", "2026-03-19")
    S.create(me, {"kind": "subscription", "name": "films", "amount": "9", "unit": "month", "next_date": "2026-03-18", "account_id": me.bank, "trial_ends_on": "2026-03-18"})
    S.sync(me)
    notify.collect(me)
    got = texts(me)
    assert "rent is due on tuesday 17 march: 700,00 €." in got and "phone was due on thursday 12 march: 20,00 €." in got
    assert any("free trial of films ends on wednesday 18 march" in x and "9,00 €" in x for x in got) and not any("later" in x for x in got)
    n = notify.unseen(me)
    assert notify.collect(me) == 0 and notify.unseen(me) == n  # nothing rings twice
    S.pay(me, me.value("SELECT id FROM occurrence WHERE user_id = :me AND due_on = '2026-03-17'"))
    notify.collect(me)
    assert not any("rent" in x for x in texts(me))  # paid: no need to say it any more
    me.user.prefs = {**me.user.prefs, "notify_off": list(notify.KINDS)}
    notify.collect(me)
    assert not texts(me)


def test_budgets_goals_low_money_and_the_review(me, today):
    from app import budgets, categories, goals
    food = categories.save(me, None, {"name": "food", "kind": "expense"})
    budgets.save(me, food, 10000, 0, me.period())
    spend(me, "85", category=food)
    g = goals.save(me, {"name": "lamp", "target": "20", "account_id": me.bank})
    goals.put(me, g, 2000)
    notify.collect(me)
    assert any("food is at 85%" in x for x in texts(me)) and any("“lamp” is complete" in x for x in texts(me))
    spend(me, "20", category=food)
    notify.collect(me)
    assert any("food went 5,00 € over" in x for x in texts(me)) and not any("85%" in x for x in texts(me))
    bill(me, "new roof", "5000", "2026-03-25")
    notify.collect(me)
    assert any("around wednesday 25 march" in x for x in texts(me))
    today("2026-04-02")
    notify.collect(me)
    assert any("March is over: 105,00 € spent, and 105,00 € more went out than came in" in x for x in texts(me))


def test_plain_texts_never_have_amounts(me):
    test_budgets = [bill(me, "rent"), bill(me, "old", "33", "2026-03-01")]
    assert test_budgets
    S.sync(me)
    notify.collect(me)
    for r in notify.latest(me):
        assert "€" in r["text"] and "€" not in r["plain"] and "700" not in r["plain"] and "33" not in r["plain"]


def at(me, hour, day="2026-03-15"):
    return datetime.fromisoformat(f"{day} {hour:02d}:10").replace(tzinfo=me.tz)


def test_one_message_a_day_at_the_chosen_hour(me, sent):
    bill(me)
    S.sync(me)
    notify.collect(me)
    assert not notify.deliver(me, at(me, 9))  # no address yet
    notify.set_channel(me, "ntfy", "my-long-topic")
    assert not notify.deliver(me, at(me, 7)) and notify.deliver(me, at(me, 9))
    assert [u for u, _ in sent] == ["https://ntfy.sh/"] and sent[0][1]["topic"] == "my-long-topic"
    said = json.dumps([p for _, p in sent], ensure_ascii=False)
    assert "rent is due" in said and "700" not in said
    bill(me, "gas", "50", "2026-03-16")
    S.sync(me)
    notify.collect(me)
    assert not notify.deliver(me, at(me, 20)) and len(sent) == 1  # not twice on one day
    me.user.prefs = {**me.user.prefs, "notify_amounts": True}
    assert notify.deliver(me, at(me, 9, "2026-03-16"))
    said = json.dumps(sent[1][1], ensure_ascii=False)
    assert "gas" in said and "50,00" in said and "rent" not in said  # only what's new


def test_a_message_that_fails_is_tried_again(me, monkeypatch):
    bill(me)
    S.sync(me)
    notify.collect(me)
    notify.set_channel(me, "ntfy", TOPIC)
    monkeypatch.setattr(notify, "_post", lambda *a: (_ for _ in ()).throw(OSError(f"secret {TOPIC}")))
    assert not notify.deliver(me, at(me, 9))
    assert notify.channels(me)["ntfy"]["last_error"] == "it couldn't be reached."
    got = []
    monkeypatch.setattr(notify, "_post", lambda *a: got.append(a))
    assert notify.deliver(me, at(me, 10)) and len(got) == 1 and not notify.channels(me)["ntfy"]["last_error"]


@pytest.mark.parametrize("kind, url", [("discord", "https://discord.com/api/webhooks/123456/" + "a" * 60), ("ntfy", "http://169.254.169.254/"), ("ntfy", "https://evil.example/topic"), ("ntfy", "http://localhost:8000/x"), ("ntfy", "https://ntfy.sh/a/b"),
                                       ("ntfy", "https://ntfy.sh@evil.example/x"), ("ntfy", "https://ntfy.sh/topic?x=1"), ("ntfy", "two words"), ("mail", "x@y.z")])
def test_messages_only_go_where_they_may(me, kind, url):
    with pytest.raises(Problem):
        notify.set_channel(me, kind, url)


def test_addresses_are_stored_locked(me, conn, monkeypatch):
    notify.set_channel(me, "ntfy", TOPIC)
    row = conn.execute("SELECT sealed FROM channel WHERE user_id = ?", (me.uid,)).fetchone()[0]
    assert "my-long-topic" not in row and secretbox.unseal(row)["url"] == TOPIC
    monkeypatch.setattr(config.get_settings(), "secret_key", "another")
    assert "SECRET_KEY" in notify.send_test(me)["ntfy"]
    monkeypatch.setattr(config.get_settings(), "secret_key", "change-me")
    with pytest.raises(Problem, match="SECRET_KEY"):
        notify.set_channel(me, "ntfy", "topic")
    notify.set_channel(me, "ntfy", "")
    assert not notify.channels(me)


# ---------------------------------------------------------------- the calendar
def test_the_calendar_feed(me):
    bill(me, "rent; the, big one", "700")
    bill(me, "ş" * 70, "5")
    S.sync(me)
    text = calendar_feed.feed(me, False)
    assert "SUMMARY:rent\\; the\\, big one\r\n" in text and "DTSTART;VALUE=DATE:20260317" in text and "€" not in text and "700" not in text
    assert "20260817" in text and all(len(x.encode()) <= 75 for x in text.split("\r\n")) and text.count("BEGIN:VEVENT") == text.count("END:VEVENT") >= 10
    assert text.count("DTSTART;VALUE=DATE:20260317") == 2  # every payment once
    assert "700" in calendar_feed.feed(me, True)


def test_the_calendar_link(conn):
    uid, name = new_user(conn)
    m = with_bank(conn, uid)
    S.create(m, {"kind": "bill", "name": "secret rent", "amount": "7", "unit": "month", "next_date": m.today.isoformat(), "account_id": m.bank})
    a = Browser(name)
    make = lambda: __import__("re").search(r'value="[^"]+(/calendar/[^"]+\.ics)"', a.act("/settings/reminders/calendar").text).group(1)
    one = make()
    from .conftest import app_client
    assert "secret rent" in app_client.get(one).text and app_client.get(one).headers["content-type"].startswith("text/calendar")
    two = make()
    assert app_client.get(one, follow_redirects=False).status_code == 404 and app_client.get(two).status_code == 200
    assert not conn.execute("SELECT 1 FROM calendar_link WHERE instr(?, hash)", (two,)).fetchone()
    a.act("/settings/reminders/calendar", remove="1")
    assert app_client.get(two).status_code == 404


# ---------------------------------------------------------------- the pages, the phone, the log
def test_bell_and_settings_pages(conn, sent):
    uid, name = new_user(conn)
    m = with_bank(conn, uid)
    S.create(m, {"kind": "bill", "name": "<b>rent</b>", "amount": "7", "unit": "month", "next_date": m.today.isoformat(), "account_id": m.bank})
    S.sync(m)
    notify.collect(m)
    a = Browser(name)
    assert 'class="bell-n"' in a.get("/").text
    page = a.get("/bell").text
    assert "&lt;b&gt;rent" in page and '<span class="amt">' in page and 'class="bell-n"' not in a.get("/").text
    assert a.act("/settings/reminders", kind=["due", "nonsense"], days="5", hour="21", low="50").status_code == 303
    o = notify.options(__import__("app.scope", fromlist=["Scope"]).Scope(conn, type("U", (), {"id": uid, "prefs": json.loads(conn.execute("SELECT prefs_json FROM user WHERE id = ?", (uid,)).fetchone()[0])})()))
    assert (o["days"], o["hour"], o["low"], o["amounts"]) == (5, 21, 5000, False) and "due" not in o["off"] and "goal" in o["off"]
    assert "from 0 to 23" in a.act("/settings/reminders", _dialog=True, days="5", hour="99").json()["error"]
    a.post("/settings/reminders/channel", data={"csrf": a.csrf, "kind": "ntfy", "url": TOPIC})
    page = a.get("/settings/reminders").text
    assert "my-long-topic" not in page and "✓ set" in page  # the address is never shown again
    for _ in range(8):
        a.act("/settings/reminders/test")
    assert len(sent) == 5


def test_the_phone_app_never_keeps_numbers():
    from .conftest import app_client
    sw = app_client.get("/sw.js")
    assert sw.headers["content-type"].startswith("text/javascript") and "__VERSION__" not in sw.text
    kept = [x for x in ("/transactions", "/month", "/accounts", "/receipts", "/api") if x in sw.text]
    assert not kept and sw.text.count(".put(") == 1 and 'u.pathname.startsWith("/static/")' in sw.text
    m = app_client.get("/manifest.webmanifest").json()
    assert m["start_url"] == "/" and all(app_client.get(i["src"]).status_code == 200 for i in m["icons"])
    assert app_client.get("/offline").status_code == 200


def test_the_access_log_keeps_secrets_out():
    from app.main import QuietLog
    def line(path):
        r = logging.LogRecord("uvicorn.access", 20, "", 1, '%s - "%s %s HTTP/%s" %d', ("1.2.3.4", "GET", path, "1.1", 200), None)
        QuietLog().filter(r)
        return r.getMessage()
    assert "secret" not in line("/transactions?q=secret") + line("/calendar/secret.ics") + line("/reset/secret") and "/month" in line("/month")


def test_coffee_at_night(me, conn, monkeypatch):
    from app.routes import transactions as R
    from datetime import datetime as real
    id_ = T.save(me, {"kind": "expense", "amount": "3", "date": me.today.isoformat(), "account_id": me.bank, "payee": "Coffee"})
    for hour, night in ((3, True), (9, False)):
        monkeypatch.setattr(R, "datetime", type("D", (), {"now": staticmethod(lambda tz=None, h=hour: real(2026, 3, 15, h, 0))}))
        assert ("at this hour" in R._saved(me, id_)) == night


def test_the_hourly_job_rings_for_everyone(conn, sent, monkeypatch):
    from app import jobs, rates
    monkeypatch.setattr(rates, "_get", lambda name: (_ for _ in ()).throw(OSError("no network in tests")))
    uid, _ = new_user(conn, timezone="UTC")
    m = with_bank(conn, uid)
    S.create(m, {"kind": "bill", "name": "rent", "amount": "7", "unit": "month", "next_date": m.today.isoformat(), "account_id": m.bank})
    notify.set_channel(m, "ntfy", "a-topic")
    from app.people import set_prefs
    set_prefs(conn, m.user, notify_hour=0)
    jobs.tick()
    jobs.tick()
    mine = [p for _, p in sent if p.get("topic") == "a-topic"]
    assert len(mine) == 1 and "rent" in mine[0]["message"] and wallets.balance(m, m.bank) == 100000


def listed(a) -> str:
    """Only what the bell lists."""
    page = a.get("/bell").text
    return page.split('class="tx-list bell-list"')[1].split("</ul>")[0] if "bell-list" in page else ""


def test_clearing_the_bell(conn, sent, monkeypatch):
    """Cleared ones leave the bell and the counter, and don't come back while they're still true; new ones still ring."""
    uid, name = new_user(conn)
    me = with_bank(conn, uid)
    bill(me, "rent", "700", me.today.isoformat())
    bill(me, "gas", "50", me.today.isoformat())
    S.sync(me)
    notify.collect(me)
    a = Browser(name)
    assert notify.unseen(me) == 2 and 'class="bell-n"' in a.get("/").text
    rent = conn.execute("SELECT id FROM notification WHERE user_id = ? AND text LIKE 'rent%'", (uid,)).fetchone()[0]
    assert a.act(f"/bell/{rent}/clear").status_code == 303
    assert notify.unseen(me) == 1  # cleared without opening the bell: not counted any more
    page = listed(a)  # (opening it works everything out again)
    assert "rent" not in page and "gas" in page and "clear all" in a.get("/bell").text
    assert a.act("/bell/clear").status_code == 303
    page = listed(a)
    assert page == "" and "clear all" not in a.get("/bell").text
    notify.set_channel(me, "ntfy", "a-long-topic")
    assert not notify.deliver(me, at(me, 23, me.today.isoformat())) and not sent  # nothing left for the daily message
    bill(me, "phone", "9", me.today.isoformat())  # something new rings as usual
    S.sync(me)
    notify.collect(me)
    assert notify.unseen(me) == 1 and 'class="bell-n"' in a.get("/").text
    page = listed(a)
    assert "phone" in page and "rent" not in page
    assert a.act("/bell/999999/clear").status_code == 404
