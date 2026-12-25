"""The MCP server: who gets in, what a key may do, and that the numbers are the same ones the pages show."""
import json
import os
import subprocess
import sys

import pytest

from app import apikeys, auth, budgets, categories, goals, safe, schedules, siteconfig, transactions, wallets
from app.config import NOT_EDITABLE, ROOT_DIR, get_settings
from app.db import tx

from .conftest import account, app_client, new_user, spend, with_bank

READ = {"overview", "accounts", "categories", "transactions", "payments", "budgets", "goals", "forecast", "can_i_afford", "spending_report"}
WRITE = {"add_category", "add_goal", "add_repeating", "import_transactions", "undo_import", "delete_transactions", "restore_transactions", "delete", "change_transaction", "mark_payment", "set_budget", "put_in_goal"}


def send(key, method, params=None, **headers):
    h = {"Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-06-18", **headers}
    if key:
        h["Authorization"] = f"Bearer {key}"
    return app_client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}, headers=h)


def key_of(me, read=True, write=True):
    return apikeys.create(me, "ai", read, write)


def ask(key, tool, **args):
    """(what the tool said, whether it's an error)"""
    r = send(key, "tools/call", {"name": tool, "arguments": args})
    assert r.status_code == 200, r.text
    got = r.json()["result"]
    text = got["content"][0]["text"]
    return (text, True) if got.get("isError") else (json.loads(text), False)


def ok(key, tool, **args):
    got, wrong = ask(key, tool, **args)
    assert not wrong, got
    return got


def no(key, tool, **args):
    got, wrong = ask(key, tool, **args)
    assert wrong, got
    return got


def category(me, name, kind="expense", parent=None):
    return categories.save(me, None, {"name": name, "kind": kind, "parent_id": parent, "icon": "", "color": ""})


# ---------------------------------------------------------------- the door
@pytest.mark.parametrize("env, on", [({}, False), ({"MCP": "false"}, False), ({"MCP": "true"}, True)])
def test_its_not_even_loaded_until_its_on(tmp_path, env, on):
    """In a fresh Python, because this one has it loaded already"""
    code = """
import sys
from fastapi.testclient import TestClient
from app.main import app
with TestClient(app) as c:
    print(c.get("/healthz").status_code, c.post("/mcp", json={}).status_code, any(m.split(".")[0] in ("mcp", "mcp_types") for m in sys.modules))
"""
    clean = {k: v for k, v in os.environ.items() if k.upper() != "MCP"}
    r = subprocess.run([sys.executable, "-c", code], cwd=ROOT_DIR, env={**clean, "DATA_DIR": str(tmp_path), **env}, capture_output=True, text=True, timeout=120)
    assert r.stdout.split() == (["200", "401", "True"] if on else ["200", "404", "False"]), r.stderr


def test_the_admin_page_cant_switch_it():
    assert type(get_settings()).model_fields["mcp"].default is False
    assert "mcp" not in siteconfig.FIELDS and "mcp" in NOT_EDITABLE  # it's decided when the site starts


def test_only_a_working_key_gets_in(me, conn):
    k = key_of(me)
    for bad in (None, "yd_wrong", k + "x"):
        r = send(bad, "tools/list")
        assert r.status_code == 401 and r.headers["www-authenticate"] == "Bearer"
    assert send(k, "tools/list").status_code == 200
    conn.execute("UPDATE user SET disabled = 1 WHERE id = ?", (me.uid,))
    assert send(k, "tools/list").status_code == 401
    conn.execute("UPDATE user SET disabled = 0 WHERE id = ?", (me.uid,))
    me.delete("api_key", me.value("SELECT id FROM api_key WHERE user_id = :me"))
    assert send(k, "tools/list").status_code == 401


def test_too_many_wrong_keys(me):
    k = key_of(me)
    for _ in range(20):
        assert send("yd_guess", "tools/list").status_code == 401
    assert send(k, "tools/list").status_code == 429
    assert app_client.get("/api/v1/summary", headers={"Authorization": f"Bearer {k}"}).status_code == 429  # one count for both doors
    auth._failures.clear()
    assert send(k, "tools/list").status_code == 200


def test_local_names_work_but_other_websites_dont(me):
    k = key_of(me)
    for host in ("localhost:8000", "127.0.0.1:8000", "192.168.1.5:8000", "host.docker.internal:8000", "homeserver.local"):
        assert send(k, "tools/list", Host=host).status_code == 200
    for origin in ("http://localhost:3000", "http://127.0.0.1:6274", "http://[::1]:80", "http://homeserver.local:3000", "app://obsidian.md", "null"):
        assert send(k, "tools/list", Host="homeserver.local", Origin=origin).status_code == 200, origin
    for origin in ("https://evil.example", "http://localhost.evil.example", "http://[broken"):
        assert send(k, "tools/list", Origin=origin).status_code == 403, origin


def test_an_ai_that_runs_in_a_browser_tab(me):
    ask_first = {"Origin": "http://localhost:3000", "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "authorization,content-type"}
    r = app_client.options("/mcp", headers=ask_first)
    assert r.status_code == 204 and r.headers["access-control-allow-origin"] == "http://localhost:3000" and "authorization" in r.headers["access-control-allow-headers"]
    assert send(key_of(me), "tools/list", Origin="http://localhost:3000").headers["access-control-allow-origin"] == "http://localhost:3000"
    assert app_client.options("/mcp", headers={**ask_first, "Origin": "https://evil.example"}).status_code == 403


def test_the_first_hello_and_odd_requests(me):
    k = key_of(me)
    hello = send(k, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "x", "version": "1"}}).json()["result"]
    assert hello["serverInfo"]["name"] == "Yukidama" and hello["instructions"]
    h = {"Authorization": f"Bearer {k}", "Accept": "application/json, text/event-stream"}
    assert app_client.get("/mcp", headers=h).status_code == 405 and app_client.delete("/mcp", headers=h).status_code == 405
    assert app_client.post("/mcp", headers={**h, "Content-Type": "application/json"}, content=b"{nope").status_code == 400
    assert "nope" in no(k, "nope")


# ---------------------------------------------------------------- what a key may do
def test_a_key_only_sees_what_it_may_do(me):
    tools = lambda k: {t["name"]: t for t in send(k, "tools/list").json()["result"]["tools"]}
    both, read, write = key_of(me), key_of(me, write=False), key_of(me, read=False)
    assert set(tools(both)) == READ | WRITE | {"add_transaction"}
    assert set(tools(read)) == READ and all(t["annotations"]["readOnlyHint"] for t in tools(read).values())
    assert set(tools(write)) == {"add_transaction"}
    assert all(t["description"] for t in tools(both).values())
    assert "me" not in json.dumps([list(t["inputSchema"].get("properties", {})) for t in tools(both).values()]).split('"')
    # and calling it by name anyway doesn't help
    assert "isn't allowed to write" in no(read, "add_transaction", amount=5, name="coffee")
    assert "isn't allowed to read" in no(write, "overview")
    assert "isn't allowed to read" in no(write, "change_transaction", id=1, name="x")
    assert me.value("SELECT count(*) FROM tx WHERE user_id = :me") == 0


def test_a_write_only_key_isnt_told_my_accounts(me):
    assert "bank" not in no(key_of(me, read=False), "add_transaction", amount=5, name="coffee", account="zzz")
    assert "bank" in no(key_of(me), "add_transaction", amount=5, name="coffee", account="zzz")


def test_nobody_reaches_someone_elses_money(me, conn):
    uid, _ = new_user(conn)
    other = with_bank(conn, uid)
    secret = account(other, "zebrabank", "savings", "500")
    cat = category(other, "zebracat")
    t = spend(other, "7", category=cat, payee="zebrashop")
    g = goals.save(other, {"name": "zebragoal", "target": "300", "account_id": other.bank})
    bill = schedules.create(other, {"kind": "bill", "name": "zebrabill", "amount": "10", "account_id": other.bank, "next_date": "2026-03-20", "every_n": "1", "unit": "month"})
    o = other.value("SELECT min(id) FROM occurrence WHERE user_id = :me AND schedule_id = :s", {"s": bill})
    theirs = ok(key_of(other), "import_transactions", account="zebrabank", rows=[{"date": "2026-03-01", "amount": -5, "text": "zebrarow"}], file_name="zebrafile")["import_id"]
    before = conn.execute("SELECT count(*), sum(amount) FROM tx").fetchone()[:]
    k = key_of(me)
    for tool in READ:
        assert "zebra" not in json.dumps(ok(k, tool, **({"price": 5} if tool == "can_i_afford" else {})))
    said = [no(k, "change_transaction", id=t, name="mine now"), no(k, "mark_payment", id=o, status="paid"), no(k, "put_in_goal", goal=str(g), amount=5),
            no(k, "put_in_goal", goal="zebragoal", amount=5), no(k, "add_transaction", amount=5, account="zebrabank"), no(k, "add_transaction", amount=5, account=str(secret)),
            no(k, "transactions", account="zebrabank"), no(k, "transactions", category="zebracat"), no(k, "set_budget", amount=5, category="zebracat"),
            no(k, "add_category", name="x", inside="zebracat"), no(k, "add_goal", name="x", target=5, account="zebrabank"),
            no(k, "add_repeating", name="x", amount=5, next_date="2026-03-20", account="zebrabank"), no(k, "add_repeating", name="x", amount=5, next_date="2026-03-20", category="zebracat"),
            no(k, "undo_import", import_id=theirs), no(k, "import_transactions", account="zebrabank", rows=[{"date": "2026-03-01", "amount": -5, "text": "x"}]),
            no(k, "delete_transactions", ids=[t]), no(k, "restore_transactions", ids=[t]), *[no(k, "delete", kind=x, name=n) for x, n in
            (("goal", "zebragoal"), ("goal", str(g)), ("category", "zebracat"), ("category", str(cat)), ("budget", "zebracat"), ("repeating", str(bill)))]]
    assert not any("zebrashop" in x or "zebrabill" in x or "zebrafile" in x for x in said)
    typed = no(k, "delete", kind="repeating", name="zebrabill")
    assert typed.count("zebra") == 1 and typed.endswith("There is: none yet.")  # only what was typed comes back
    assert conn.execute("SELECT count(*), sum(amount) FROM tx").fetchone()[:] == before
    assert transactions.get(other, t)["payee"] == "zebrashop" and not transactions.get(other, t)["deleted_at"]
    assert other.one("goal", g) and other.one("category", cat) and other.one("schedule", bill)


# ---------------------------------------------------------------- reading
def test_the_numbers_are_the_ones_on_the_pages(me):
    food = category(me, "food")
    category(me, "coffee", parent=food)
    spend(me, "12.50", category=food, payee="Şok Market")
    budgets.save(me, food, 10000, 0, me.period())
    k = key_of(me, write=False)
    got = ok(k, "overview")
    assert got["currency"] == "EUR" and got["today"] == "2026-03-15" and got["spent"] == 12.5
    assert got["safe_to_spend"] == safe.safe_to_spend(me)["amount"] / 100
    assert ok(k, "accounts")["accounts"] == [{"name": "bank", "kind": "bank", "balance": 987.5, "currency": "EUR"}]
    assert ok(k, "categories")["expense"][-1] == {"name": "food", "parts": ["coffee"]}
    b = ok(k, "budgets")["budgets"]
    assert (b[0]["category"], b[0]["limit"], b[0]["spent"], b[0]["left"]) == ("food", 100, 12.5, 87.5)
    r = ok(k, "spending_report", month="2026-03")
    assert r["spent"] == 12.5 and r["categories"][0]["name"] == "food"
    f = ok(k, "forecast", months=2)
    assert f["now"] == 987.5 and len(f["months"]) == 2 and "lowest" in f
    assert ok(k, "can_i_afford", price=20)["verdict"] in ("yes", "tight", "no")


def test_finding_transactions(me):
    food = category(me, "food")
    spend(me, "12.50", category=food, payee="Şok Market")
    spend(me, "90", day="2026-02-10", payee="shoes")
    transactions.save(me, {"kind": "income", "amount": "500", "date": "2026-03-01", "account_id": me.bank, "payee": "dad"})
    k = key_of(me, write=False)
    names = lambda **f: [t["name"] for t in ok(k, "transactions", **f)["transactions"]]
    assert names() == ["Şok Market", "dad", "shoes"]  # all of them when no time is given
    assert names(month="2026-02") == ["shoes"] and names(start="2026-03-01", end="2026-03-05") == ["dad"]
    assert names(search="market") == ["Şok Market"] and names(category="FOOD") == ["Şok Market"] and names(kind="income") == ["dad"]
    assert names(at_least=50, kind="expense") == ["shoes"] and names(at_most=20) == ["Şok Market"]
    assert names(uncategorised=True, kind="expense") == ["shoes"]
    got = ok(k, "transactions", kind="expense")
    assert got["spent"] == 102.5 and got["count"] == 2 and got["more"] is False
    # a filter it didn't get is an error, not a different answer
    assert "month" in no(k, "transactions", month="march") and "date" in no(k, "transactions", start="yesterday")
    assert "food" in no(k, "transactions", category="fod") and "expense" in no(k, "transactions", kind="spending")


def test_payments_and_marking_them(me):
    schedules.create(me, {"kind": "bill", "name": "rent", "amount": "400", "account_id": me.bank, "next_date": "2026-03-20", "every_n": "1", "unit": "month"})
    k = key_of(me)
    p = ok(k, "payments")["payments"]
    assert [(x["name"], x["due_on"], x["amount"], x["status"]) for x in p] == [("rent", "2026-03-20", 400, "due")]
    done = ok(k, "mark_payment", id=p[0]["id"], status="paid", amount=390, date="2026-03-14")
    assert done["status"] == "paid" and wallets.balance(me, me.bank) == 100000 - 39000
    assert "already paid" in no(k, "mark_payment", id=p[0]["id"], status="paid")
    assert ok(k, "mark_payment", id=p[0]["id"], status="due")["status"] == "due" and wallets.balance(me, me.bank) == 100000
    assert ok(k, "mark_payment", id=p[0]["id"], status="skipped")["status"] == "skipped"
    assert "paid, skipped or due" in no(k, "mark_payment", id=p[0]["id"], status="done")
    assert "far" in no(k, "payments", month="2099-01")


# ---------------------------------------------------------------- writing
def test_adding(me):
    food = category(me, "food")
    account(me, "wallet", "cash", "50")
    k = key_of(me)
    t = ok(k, "add_transaction", amount=3.5, name="coffee", category="food", account="Wallet", tags="work, morning", date="2026-03-14", note="oat")["transaction"]
    assert (t["amount"], t["name"], t["account"], t["date"], t["parts"][0]["category"], sorted(t["tags"]), t["note"]) == (3.5, "coffee", "wallet", "2026-03-14", "food", ["morning", "work"], "oat")
    t = ok(k, "add_transaction", amount="1250", name="salary", kind="income")["transaction"]  # small models like to send numbers as text
    assert (t["amount"], t["kind"], t["account"], t["date"]) == (1250, "income", "bank", "2026-03-15")
    t = ok(k, "add_transaction", amount=20, kind="transfer", account="bank", to_account="wallet")["transaction"]
    assert (t["account"], t["to_account"]) == ("bank", "wallet")
    assert ok(k, "add_transaction", amount=5, name="shop", refund=True)["transaction"]["amount"] == -5
    n = me.value("SELECT count(*) FROM tx WHERE user_id = :me")
    for bad in (dict(amount=0), dict(amount=-5), dict(amount=1.005), dict(amount=1e30), dict(amount=5, category="nope"), dict(amount=5, date="tomorrow"),
                dict(amount=5, kind="transfer"), dict(amount="lots"), dict()):
        no(k, "add_transaction", **bad)
    assert me.value("SELECT count(*) FROM tx WHERE user_id = :me") == n and food


def test_us_numbers_dont_get_mixed_up(conn, today):
    today("2026-03-15")
    uid, _ = new_user(conn, number_format="us")
    m = with_bank(conn, uid)
    k = key_of(m)
    assert ok(k, "add_transaction", amount=1234.5, name="laptop")["transaction"]["amount"] == 1234.5
    assert ok(k, "transactions", at_least=1234.5)["count"] == 1 and ok(k, "transactions", at_least=1234.51)["count"] == 0


def test_adding_a_bill_by_hand_ticks_it(me):
    schedules.create(me, {"kind": "bill", "name": "rent", "amount": "400", "account_id": me.bank, "next_date": "2026-03-20", "every_n": "1", "unit": "month"})
    k = key_of(me)
    assert ok(k, "add_transaction", amount=400, name="rent")["paid_off"] == "rent"
    assert ok(k, "payments")["payments"][0]["status"] == "paid"


def test_changing_only_what_was_asked(me):
    food, fun = category(me, "food"), category(me, "fun")
    t = spend(me, "12.50", category=food, payee="shop", note="hm", tags="a, b")
    k = key_of(me)
    got = ok(k, "change_transaction", id=t, name="market")["transaction"]
    assert (got["name"], got["amount"], got["note"], got["tags"], got["parts"][0]["category"], got["date"]) == ("market", 12.5, "hm", ["a", "b"], "food", "2026-03-10")
    got = ok(k, "change_transaction", id=t, amount=20, category="fun")["transaction"]
    assert (got["name"], got["amount"], got["parts"]) == ("market", 20, [{"category": "fun", "amount": 20}]) and fun
    assert "nothing to change" in no(k, "change_transaction", id=t)


def test_changing_a_split_or_a_refund_keeps_it(me):
    food, fun = category(me, "food"), category(me, "fun")
    t = spend(me, "30", payee="shop", split_amount=["10", "20"], split_category=[food, fun], split_note=["x", "y"])
    k = key_of(me)
    got = ok(k, "change_transaction", id=t, name="market")["transaction"]
    assert got["name"] == "market" and got["parts"] == [{"category": "food", "amount": 10}, {"category": "fun", "amount": 20}]
    assert [s["note"] for s in transactions.get(me, t)["splits"]] == ["x", "y"]
    assert "parts" in no(k, "change_transaction", id=t, amount=40) and "parts" in no(k, "change_transaction", id=t, category="food")
    r = spend(me, "5", payee="shop", refund="1")
    assert ok(k, "change_transaction", id=r, note="back")["transaction"]["amount"] == -5


def test_changing_something_in_another_currency(me, conn):
    conn.execute("INSERT OR REPLACE INTO fx_rate VALUES ('USD', '2026-03-10', 2.0)")
    usd = wallets.create(me, {"name": "dollars", "kind": "bank", "currency": "USD", "opening_balance": "100", "opening_date": "2026-01-01", "in_net_worth": "1"})
    t = spend(me, "10", account=usd, payee="shop")
    k = key_of(me)
    ok(k, "change_transaction", id=t, name="store")
    row = transactions.get(me, t)
    assert (row["amount"], row["from_amount"], row["payee"]) == (500, 1000, "store")
    assert "amount" in no(k, "change_transaction", id=t, account="bank")  # 10 dollars aren't 10 euros
    assert ok(k, "change_transaction", id=t, account="bank", amount=5)["transaction"]["amount"] == 5


def test_budgets_and_goals(me):
    food = category(me, "food")
    k = key_of(me)
    assert ok(k, "set_budget", amount=200, category="food")["budget"]["limit"] == 200
    budgets.save(me, food, 20000, 1, me.period())  # with what was left over added
    ok(k, "set_budget", amount=150, category="food")
    assert [(b["limit"], b["rollover"]) for b in budgets.overview(me, me.period())] == [(15000, 1)]  # that choice stays
    assert ok(k, "set_budget", amount=300, category="food", only_this_month=True)["budget"]["limit"] == 300
    assert budgets.overview(me, me.period().shift(1))[0]["limit"] == 15000
    assert ok(k, "set_budget", amount=900)["budget"]["category"] is None  # the whole month
    goals.save(me, {"name": "trip", "target": "300", "account_id": me.bank})
    assert ok(k, "put_in_goal", goal="trip", amount=100)["goal"]["saved"] == 100
    assert ok(k, "put_in_goal", goal="Trip", amount=-40)["goal"]["saved"] == 60
    assert "only" in no(k, "put_in_goal", goal="trip", amount=-100)
    assert ok(k, "goals")["goals"][0] | {"name": "trip", "saved": 60, "target": 300, "left": 240} == ok(k, "goals")["goals"][0]


def test_deleting_transactions_and_getting_them_back(me):
    a, b, c = spend(me, "5", payee="one"), spend(me, "6", payee="two"), spend(me, "7", payee="three")
    k = key_of(me)
    names = lambda **f: [t["name"] for t in ok(k, "transactions", **f)["transactions"]]
    got = ok(k, "delete_transactions", ids=[a, b])
    assert [t["name"] for t in got["deleted"]] == ["one", "two"] and names() == ["three"] and wallets.balance(me, me.bank) == 100000 - 700
    assert sorted(names(in_trash=True)) == ["one", "two"]
    assert "trash" in no(k, "change_transaction", id=a, name="x")
    ok(k, "restore_transactions", ids=[a])
    assert sorted(names()) == ["one", "three"] and names(in_trash=True) == ["two"]
    no(k, "delete_transactions", ids=[c, 99999999])  # one it can't find, so none of them go
    assert sorted(names()) == ["one", "three"]
    assert "which" in no(k, "delete_transactions", ids=[])


def test_deleting_what_paid_a_bill_makes_it_due_again(me):
    schedules.create(me, {"kind": "bill", "name": "rent", "amount": "400", "account_id": me.bank, "next_date": "2026-03-20", "every_n": "1", "unit": "month"})
    k = key_of(me)
    t = ok(k, "add_transaction", amount=400, name="rent")["transaction"]["id"]
    ok(k, "delete_transactions", ids=[t])
    assert ok(k, "payments")["payments"][0]["status"] == "due"


def test_deleting_the_rest(me):
    food, fun = category(me, "food"), category(me, "fun")
    category(me, "pizza", parent=food)
    t = spend(me, "5", category=fun, payee="games")
    budgets.save(me, food, 10000, 0, me.period().shift(-1))
    goals.save(me, {"name": "trip", "target": "300", "account_id": me.bank})
    schedules.create(me, {"kind": "bill", "name": "gym", "amount": "40", "account_id": me.bank, "next_date": "2026-03-10", "every_n": "1", "unit": "month"})
    k = key_of(me)
    ok(k, "mark_payment", id=ok(k, "payments")["payments"][0]["id"], status="paid")
    ok(k, "delete", kind="budget", name="food")
    assert not budgets.overview(me, me.period()) and budgets.overview(me, me.period().shift(-1))  # the months before keep it
    ok(k, "delete", kind="goal", name="trip")
    assert ok(k, "goals")["goals"] == []
    ok(k, "delete", kind="repeating", name="gym")
    assert ok(k, "payments")["payments"] == [] and ok(k, "transactions", search="gym")["count"] == 1  # what was paid stays
    assert "subcategories" in no(k, "delete", kind="category", name="food")
    ok(k, "delete", kind="category", name="fun", move_to="pizza")
    assert transactions.get(me, t)["splits"][0]["cat"] == "pizza"
    assert "budget, goal, category or repeating" in no(k, "delete", kind="account", name="bank")
    ok(k, "set_budget", amount=900)
    ok(k, "delete", kind="budget", name="whole month")
    assert not budgets.overview(me, me.period())


def test_two_bills_with_the_same_name(me):
    ids = [schedules.create(me, {"kind": "bill", "name": "phone", "amount": n, "account_id": me.bank, "next_date": "2026-03-20", "every_n": "1", "unit": "month"}) for n in ("10", "20")]
    k = key_of(me)
    said = no(k, "delete", kind="repeating", name="phone")
    assert all(str(i) in said for i in ids)  # with their numbers, else nobody could pick one
    ok(k, "delete", kind="repeating", name=str(ids[0]))
    assert [p["amount"] for p in ok(k, "payments")["payments"]] == [20]


def test_making_categories(me):
    k = key_of(me)
    assert ok(k, "add_category", name="pets", type="need", icon="paw") == {"category": "pets", "kind": "expense", "inside": None}
    assert ok(k, "add_category", name="vet", inside="pets")["inside"] == "pets"
    ok(k, "add_category", name="freelance", kind="income")
    got = ok(k, "categories")
    assert {"name": "pets", "parts": ["vet"]} in got["expense"] and got["income"][-1]["name"] == "freelance"
    assert me.value("SELECT type FROM category WHERE user_id = :me AND name = 'pets'") == "need"
    assert "already" in no(k, "add_category", name="Pets")
    assert "parent" in no(k, "add_category", name="claws", inside="pets > vet")  # only one level
    for bad in (dict(kind="spending"), dict(type="maybe"), dict(icon="dragon"), dict(kind="income", type="need"), dict(name=" ")):
        no(k, "add_category", **{"name": "x", **bad})
    assert me.value("SELECT count(*) FROM category WHERE user_id = :me") == 3
    assert ok(k, "add_transaction", amount=30, name="dr paw", category="vet")["transaction"]["parts"][0]["category"] == "vet"


def test_making_goals(me):
    account(me, "savings", "savings", "500")
    k = key_of(me)
    g = ok(k, "add_goal", name="japan", target=1500.5, account="savings", by="2026-12-01")["goal"]
    assert (g["name"], g["target"], g["saved"], g["wanted_by"]) == ("japan", 1500.5, 0, "2026-12-01")
    assert me.value("SELECT account_id FROM goal WHERE user_id = :me") != me.bank
    assert ok(k, "put_in_goal", goal="japan", amount=100)["goal"]["saved"] == 100
    ok(k, "add_goal", name="bike", target=300)
    assert "already" in no(k, "add_goal", name="Japan", target=5)
    for bad in (dict(target=0), dict(target=-5), dict(by="2026-01-01"), dict(by="soon"), dict(account="nope")):
        no(k, "add_goal", **{"name": "x", "target": 5, **bad})
    assert len(ok(k, "goals")["goals"]) == 2


def test_making_repeating_payments(me):
    category(me, "fun"), category(me, "pay", "income")
    account(me, "savings", "savings", "0")
    k = key_of(me)
    got = ok(k, "add_repeating", name="Netflix", amount=13.99, next_date="2026-03-20", kind="subscription", category="fun")["repeating"]
    assert (got["name"], got["kind"], got["amount"], got["every"], got["next_date"], got["account"], got["category"]) == ("Netflix", "subscription", 13.99, "1 month", "2026-03-20", "bank", "fun")
    p = ok(k, "payments")
    assert [(x["name"], x["amount"], x["status"], x["due_on"]) for x in p["payments"]] == [("Netflix", 13.99, "due", "2026-03-20")]
    assert "already" in no(k, "add_repeating", name="netflix", amount=13.99, next_date="2026-03-20", kind="bill")  # a bill or a subscription, it's the same thing
    ok(k, "add_repeating", name="salary", amount=2000, next_date="2026-03-27", kind="income", category="pay")
    ok(k, "add_repeating", name="to savings", amount=50, next_date="2026-03-18", kind="transfer", to_account="savings", every=2, unit="week")
    assert [x["name"] for x in ok(k, "payments")["income"]] == ["salary"]
    assert ok(k, "add_repeating", name="insurance", amount=90, next_date="2026-06-01", unit="year", ends_on="2028-06-01")["repeating"]["every"] == "1 year"
    n = me.value("SELECT count(*) FROM schedule WHERE user_id = :me")
    for bad in (dict(kind="loan"), dict(kind="transfer"), dict(kind="income", category="fun"), dict(unit="fortnight"), dict(every=0), dict(amount=0), dict(amount=-5), dict(next_date="soon"),
                dict(ends_on="2026-01-01"), dict(kind="transfer", to_account="bank"), dict(to_account="savings"), dict(kind="transfer", to_account="savings", category="fun")):
        no(k, "add_repeating", **{"name": "x", "amount": 5, "next_date": "2026-03-20", **bad})
    assert me.value("SELECT count(*) FROM schedule WHERE user_id = :me") == n
    ok(k, "delete", kind="repeating", name="Netflix")
    ok(k, "add_repeating", name="Netflix", amount=15.99, next_date="2026-04-20", kind="subscription")  # gone, so it can come back


def test_a_repeating_payment_that_pays_itself(me):
    k = key_of(me)
    ok(k, "add_repeating", name="gym", amount=40, next_date="2026-03-20")
    ok(k, "add_repeating", name="phone", amount=10, next_date="2026-03-20", pays_itself=True)
    assert wallets.balance(me, me.bank) == 100000  # nothing before its day
    assert me.row("SELECT autopay FROM schedule WHERE user_id = :me AND name = 'phone'")[0] == 1 and me.row("SELECT autopay FROM schedule WHERE user_id = :me AND name = 'gym'")[0] == 0


# ---------------------------------------------------------------- a bank file the AI read
def row(day, amount, text, **more):
    return {"date": f"2026-03-{day:02d}", "amount": amount, "text": text, **more}


def test_importing_a_file(me):
    food, _ = category(me, "food"), category(me, "pay", "income")
    category(me, "coffee", parent=food)
    k = key_of(me)
    rows = [row(2, -12.5, "POS 4411 SOK MARKET", name="Şok Market", category="food"), row(3, -4, "STARBUCKS 12", category="food > coffee", note="with cream"),
            row(5, "1250.75", "ACME PAYROLL", category="pay"), row(6, -1250, "SOMETHING ODD")]
    seen = ok(k, "import_transactions", account="bank", rows=rows, only_check=True)
    assert seen["would_add"] == 4 and "import_id" not in seen and me.value("SELECT count(*) FROM tx WHERE user_id = :me") == 0
    got = ok(k, "import_transactions", account="bank", rows=rows, file_name="march.pdf")
    assert got["added"] == 4 and got["without_category"] == ["SOMETHING ODD"] and got["already_there"] == got["looks_like"] == []
    assert wallets.balance(me, me.bank) == 100000 - 1250 - 400 + 125075 - 125000
    have = {t["name"]: t for t in ok(k, "transactions")["transactions"]}
    assert have["Şok Market"]["parts"][0]["category"] == "food" and "SOK MARKET" in have["Şok Market"]["note"]  # what the bank wrote stays findable
    assert have["STARBUCKS 12"]["parts"][0]["category"] == "coffee" and have["STARBUCKS 12"]["note"] == "with cream"
    assert (have["ACME PAYROLL"]["kind"], have["ACME PAYROLL"]["amount"]) == ("income", 1250.75)
    # the same file again, with other names this time
    again = ok(k, "import_transactions", account="bank", rows=[{**r, "name": "other"} for r in rows])
    assert again["added"] == 0 and len(again["already_there"]) == 4 and "import_id" not in again
    assert ok(k, "undo_import", import_id=got["import_id"])["moved_to_trash"] == 4 and wallets.balance(me, me.bank) == 100000
    assert "march.pdf" in no(k, "undo_import", import_id=999999)  # says which ones there are
    assert ok(k, "import_transactions", account="bank", rows=rows)["added"] == 4  # undone, so it may come in again


def test_importing_what_was_written_down_by_hand(me):
    t = spend(me, "9.90", day="2026-03-09", payee="cinema")
    k = key_of(me)
    rows = [row(10, -9.9, "CINEMAXX 33"), row(10, -3, "KIOSK"), row(10, -3, "KIOSK")]  # two times the same thing in one file is two purchases
    got = ok(k, "import_transactions", account="bank", rows=rows)
    assert got["added"] == 2 and [(x["row"], x["like"]["id"]) for x in got["looks_like"]] == [(1, t)]
    assert ok(k, "import_transactions", account="bank", rows=[{**rows[0], "add_anyway": True}])["added"] == 1


def test_importing_a_file_ticks_bills(me):
    schedules.create(me, {"kind": "bill", "name": "rent", "amount": "400", "account_id": me.bank, "next_date": "2026-03-20", "every_n": "1", "unit": "month"})
    k = key_of(me)
    got = ok(k, "import_transactions", account="bank", rows=[row(19, -400, "TRANSFER LANDLORD")])
    assert got["paid_off"] == ["rent"] and ok(k, "payments")["payments"][0]["status"] == "paid"


def test_importing_both_sides_of_a_move(me):
    account(me, "wallet", "cash", "50")
    k = key_of(me)
    got = ok(k, "import_transactions", account="bank", rows=[row(4, -20, "ATM", other_account="wallet"), row(4, -20, "ATM", other_account="wallet")])
    assert got["added"] == 2 and [t["kind"] for t in ok(k, "transactions")["transactions"]] == ["transfer"] * 2
    # now the other account's file, it has the same two moves and one more
    got = ok(k, "import_transactions", account="wallet", rows=[row(5, 20, "FROM BANK", other_account="bank") for _ in range(3)])
    assert got["added"] == 1 and len(got["looks_like"]) == 2
    assert wallets.balance(me, me.bank) == 100000 - 6000
    assert "same account" in no(k, "import_transactions", account="bank", rows=[row(4, -20, "ATM", other_account="bank")])


def test_a_wrong_row_stops_the_whole_import(me):
    category(me, "food")
    k = key_of(me)
    said = no(k, "import_transactions", account="bank", rows=[row(1, -5, "fine"), row(2, -5, "a", category="fod"), {"date": "2026-02-30", "amount": -5, "text": "b"}, row(3, 0, "c"), row(3, -1.005, "d"), row(3, -5, " ")])
    assert all(f"row {n}:" in said for n in (2, 3, 4, 5, 6)) and "row 1:" not in said and "food" in said  # all at once, so it's fixed in one go
    assert "rows" in no(k, "import_transactions", account="bank", rows=[]) and "500" in no(k, "import_transactions", account="bank", rows=[row(1, -5, "x")] * 501)
    assert me.value("SELECT count(*) FROM tx WHERE user_id = :me") == 0


def test_a_file_thats_open_on_the_site_stays_open(me):
    from app import importer
    draft = importer.start(me, me.bank, "mine.csv", b"date,amount,name\n2026-03-01,-5.00,shop\n")
    ok(key_of(me), "import_transactions", account="bank", rows=[row(2, -7, "other shop")])
    assert importer.draft(me, draft)[0]["name"] == "mine.csv"
    assert "mine.csv" not in no(key_of(me), "undo_import", import_id=draft)


def test_importing_in_other_currencies(me, conn):
    for code, sent in (("USD", -1234.5), ("JPY", -1250)):
        conn.execute("INSERT OR REPLACE INTO fx_rate VALUES (?, '2026-03-01', 2.0)", (code,))
        wallets.create(me, {"name": code, "kind": "bank", "currency": code, "opening_balance": "0", "opening_date": "2026-01-01", "in_net_worth": "1"})
        assert ok(key_of(me), "import_transactions", account=code, rows=[row(2, sent, "shop")])["added"] == 1
        a = next(a for a in ok(key_of(me), "accounts")["accounts"] if a["name"] == code)
        assert (a["balance"], a["currency"], a["in_EUR"]) == (sent, code, sent / 2)


def test_names_that_could_be_two_things(me):
    a, b = category(me, "home"), category(me, "car")
    category(me, "repairs", parent=a)
    category(me, "repairs", parent=b)
    k = key_of(me)
    assert "car > repairs" in no(k, "add_transaction", amount=5, category="repairs")
    assert ok(k, "add_transaction", amount=5, category="car > repairs")["transaction"]["parts"][0]["category"] == "repairs"


def test_odd_values_never_crash_a_tool(me):
    """an AI can send anything, it should always get a sentence back that helps and never a crash"""
    t = spend(me, "5", payee="shop")
    goals.save(me, {"name": "trip", "target": "300", "account_id": me.bank})
    k = key_of(me)
    odd = ["", " ", "0", "-1", "null", "9" * 40, "2026-13", "2026-02-30", "0000-00-00", "%_\"'", "x" * 5000, "İı🦊", 0, -1, 10 ** 30, 1e308, True, None, [], {}]
    n = 0
    for tool in send(k, "tools/list").json()["result"]["tools"]:
        fields = tool["inputSchema"].get("properties", {})
        good = {"amount": 5, "price": 5, "id": t, "status": "paid", "goal": "trip", "ids": [t], "kind": "goal", "name": "trip", "account": "bank", "import_id": 1, "target": 300, "next_date": "2026-03-20",
                "rows": [{"date": "2026-03-01", "amount": -5, "text": "shop"}]}
        need = {f: good[f] for f in tool["inputSchema"].get("required", [])}
        for field in fields:
            for value in odd:
                n += 1
                if tool["name"].startswith("add_") and "name" in need:
                    need["name"] = f"new {n}"  # else it only ever says there's one already
                got, wrong = ask(k, tool["name"], **{**need, field: value})
                assert not wrong or got != f"Error executing tool {tool['name']}", (tool["name"], field, value)  # nothing after it = it crashed


def test_odd_rows_never_crash_the_import(me):
    k = key_of(me)
    for field in ("date", "amount", "text", "name", "category", "note", "other_account", "add_anyway"):
        for value in ("", "0", "null", "2026-02-30", "%_\"'", "x" * 5000, "İı🦊", "a\x00b", 0, -1, 10 ** 30, 1e308, True, None, [], {}):
            got, wrong = ask(k, "import_transactions", account="bank", rows=[{**row(1, -5, "shop"), field: value}])
            assert not wrong or got != "Error executing tool import_transactions", (field, value)


def test_a_crash_says_nothing(me, monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("secret 123")
    monkeypatch.setattr(wallets, "list_accounts", broken)
    assert no(key_of(me), "accounts") == "Error executing tool accounts"


def test_a_failed_change_leaves_nothing_behind(me, monkeypatch):
    monkeypatch.setattr(schedules, "claim", lambda *a: 1 / 0)
    no(key_of(me), "add_transaction", amount=5, name="coffee")
    assert me.value("SELECT count(*) FROM tx WHERE user_id = :me") == 0
    with tx(me.conn):  # and the lock is free again
        pass


def test_the_key_page_says_how_to_connect(conn, monkeypatch):
    from .conftest import Browser
    _, name = new_user(conn)
    b = Browser(name)
    assert "/mcp" in b.act("/settings/keys", name="ai", read="1").text
    monkeypatch.setattr(get_settings(), "mcp", False)
    assert "/mcp" not in b.act("/settings/keys", name="ai", read="1").text
