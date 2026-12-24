"""How fast are the pages with a lot of money in them? Makes a made-up person with N transactions over several years
(on top of the demo's accounts, plans, budgets and goals), then times every page.

usage:  python -m scripts.benchmark make <folder> 100000     (once: builds <folder>/app.db, refuses an existing one)
        python -m scripts.benchmark time <folder> [runs]     (times every page; the median of `runs`, default 3)
        python -m scripts.benchmark profile <folder> <url>   (where the time of one page goes)
The folder is a throwaway: never point it at real data."""
import os
import random
import statistics
import sys
import time
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

if len(sys.argv) < 3:
    print(__doc__)
    sys.exit(1)
FOLDER = Path(sys.argv[2]).resolve()

from scripts import demo  # noqa: E402  (it points DATA_DIR at demo-data when imported: point it back)

os.environ.update(DATA_DIR=str(FOLDER), OWNER_USERNAME="bench", OWNER_PASSWORD="bench-bench", SECRET_KEY="bench", CONFIG_FILE=str(FOLDER / "none.yml"))

from app.config import get_settings  # noqa: E402

get_settings.cache_clear()

PAGES = ["/", "/transactions", "/transactions?all=1", "/transactions?q=market&all=1", "/transactions?category={food}&all=1", "/month", "/month?view=calendar",
         "/budgets", "/repeating", "/installments", "/goals", "/accounts", "/charts", "/charts?range=12", "/charts?range=custom&from={first}&to={last}",
         "/charts/review", "/charts/year", "/ahead", "/ahead?months=12", "/ahead/afford?price=500&count=1", "/last", "/categories", "/rules", "/import",
         "/settings", "/bell", "/add", "/export/transactions.csv?all=1"]


def make(n: int) -> None:
    from app import categories, people
    from app.auth import ensure_owner
    from app.db import connect, init_storage, tx
    from app.scope import Scope, fold

    s = get_settings()
    if s.db_path.exists():
        sys.exit(f"there's already a database in {FOLDER}.")
    init_storage()
    conn = connect()
    ensure_owner(conn)
    uid = conn.execute("SELECT id FROM user").fetchone()[0]
    rnd = random.Random(42)
    started = time.perf_counter()
    with tx(conn):
        demo.fill(conn, uid)
        from types import SimpleNamespace
        me = Scope(conn, SimpleNamespace(id=uid, prefs={}))
        per_day = 34
        days = max(60, n // per_day)
        first = me.today - timedelta(days=days)
        conn.execute("UPDATE account SET opening_date = ? WHERE user_id = ?", (first.isoformat(), uid))
        accounts = {r["name"]: r["id"] for r in conn.execute("SELECT id, name FROM account WHERE user_id = ?", (uid,))}
        bank, cash, jar, card = accounts["Fineco"], accounts["wallet"], accounts["winter jar"], accounts["blue card"]
        cats = [c for c in categories.list_categories(me, "expense")]
        income = [c for c in categories.list_categories(me, "income")]
        for i in range(12):
            categories.save(me, None, {"name": f"extra {i}", "kind": "expense", "parent_id": str(cats[i % len(cats)]["id"]) if i % 2 else ""})
        cats = categories.list_categories(me, "expense")
        tags = [categories.tag_ids(me, f"tag{i}")[0] for i in range(15)]
        names = [f"shop {i}" for i in range(1500)] + ["Market", "Pizzeria", "Cafe", "Bakery", "Pharmacy"]
        payees = {}
        for name in names:
            payees[name] = categories.payee_id(me, name)
        cat_names = {c["id"]: c["name"] for c in cats + income}
        tx_rows, split_rows, tag_rows, fts_rows = [], [], [], []
        next_id = (conn.execute("SELECT max(id) FROM tx").fetchone()[0] or 0) + 1
        for k in range(n):
            day = first + timedelta(days=int(k * days / n))
            r = rnd.random()
            note = "" if rnd.random() < .9 else f"note {k}"
            if r < .08:  # income
                kind, acc, to, amount, payee = "income", bank, None, rnd.randint(2000, 250000), rnd.choice(names)
                parts = [(rnd.choice(income)["id"], amount)]
            elif r < .14:  # transfers between own accounts
                kind, payee = "transfer", None
                acc, to = rnd.choice([(bank, cash), (bank, jar), (jar, bank), (bank, card)])
                amount, parts = rnd.randint(1000, 60000), []
            else:  # spending, now and then a refund or split
                kind, payee = "expense", rnd.choice(names)
                acc, to = rnd.choice([bank, bank, bank, cash, card]), None
                amount = rnd.randint(50, 15000) * (-1 if rnd.random() < .02 else 1)
                if rnd.random() < .05:
                    a = amount // 3
                    parts = [(rnd.choice(cats)["id"], a), (rnd.choice(cats)["id"], amount - a)]
                else:
                    parts = [(rnd.choice(cats)["id"] if rnd.random() < .93 else None, amount)]
            tid = next_id + k
            tx_rows.append((tid, uid, kind, day.isoformat(), acc, amount, to, amount if to else None, payees.get(payee), note))
            split_rows += [(tid, c, a) for c, a in parts]
            mine = rnd.sample(tags, 1) if rnd.random() < .1 else []
            tag_rows += [(tid, g) for g in mine]
            fts_rows.append((tid, fold(" ".join([note, payee or ""] + [cat_names.get(c, "") or "" for c, _ in parts]))))
        conn.executemany("INSERT INTO tx(id, user_id, kind, date, account_id, amount, to_account_id, to_amount, payee_id, note) VALUES (?,?,?,?,?,?,?,?,?,?)", tx_rows)
        conn.executemany("INSERT INTO tx_split(tx_id, category_id, amount) VALUES (?,?,?)", split_rows)
        conn.executemany("INSERT INTO tx_tag(tx_id, tag_id) VALUES (?,?)", tag_rows)
        conn.executemany("INSERT INTO tx_fts(rowid, body) VALUES (?,?)", fts_rows)
        people.create_user(conn, "mochi", "mochi-mochi")
    conn.execute("ANALYZE")
    conn.close()
    print(f"{n} transactions over {days} days ({first} to today) in {time.perf_counter() - started:.1f} s: {FOLDER}")


def client():
    from fastapi.testclient import TestClient

    from app import jobs
    from app.main import app

    async def quiet():  # the hourly job would run at start-up, next to the pages being timed: it's timed on its own
        return None
    jobs.loop = quiet
    c = TestClient(app, follow_redirects=False)
    c.__enter__()
    r = c.post("/login", data={"username": "bench", "password": "bench-bench"})
    assert r.status_code == 303, r.text
    return c


def urls(c) -> list[str]:
    from app.db import connect
    conn = connect()
    uid = conn.execute("SELECT id FROM user WHERE username = 'bench'").fetchone()[0]
    food = conn.execute("SELECT id FROM category WHERE user_id = ? AND name = 'groceries'", (uid,)).fetchone()[0]
    first = conn.execute("SELECT min(date) FROM tx WHERE user_id = ?", (uid,)).fetchone()[0][:7]
    tx_id = conn.execute("SELECT max(id) FROM tx WHERE user_id = ?", (uid,)).fetchone()[0]
    n = conn.execute("SELECT count(*) FROM tx WHERE user_id = ?", (uid,)).fetchone()[0]
    conn.close()
    last = date.today().strftime("%Y-%m")
    return n, [p.format(food=food, first=first, last=last) for p in PAGES] + [f"/transactions/{tx_id}"]


def timing(runs: int) -> None:
    c = client()
    n, pages = urls(c)
    c.get("/")  # (catching up: the first visit of the day does the day's work)
    print(f"{n} transactions, median of {runs} runs\n")
    total = 0.0
    for url in pages:
        times = []
        for _ in range(runs):
            t = time.perf_counter()
            r = c.get(url)
            times.append((time.perf_counter() - t) * 1000)
            assert r.status_code == 200, (url, r.status_code)
        m = statistics.median(times)
        total += m
        print(f"{m:8.0f} ms  {url}")
    print(f"{total:8.0f} ms  all of them")
    print(f"{hourly():8.0f} ms  the hourly job's work for this person (repeating payments and reminders)")


def hourly() -> float:
    import json
    from types import SimpleNamespace

    from app import notify, schedules
    from app.db import connect, tx
    from app.scope import Scope
    conn = connect()
    u = conn.execute("SELECT id, prefs_json FROM user WHERE username = 'bench'").fetchone()
    me = Scope(conn, SimpleNamespace(id=u["id"], prefs=json.loads(u["prefs_json"] or "{}")))
    t = time.perf_counter()
    with tx(conn):
        schedules.sync(me)
        notify.collect(me)
        conn.execute("ROLLBACK")
        conn.execute("BEGIN")  # (nothing is kept: the next run finds the same work)
    conn.close()
    return (time.perf_counter() - t) * 1000


def profile(url: str) -> None:
    import cProfile
    import pstats
    c = client()
    print(url, "->", c.get(url).status_code)
    pr = cProfile.Profile()
    pr.enable()
    c.get(url)
    pr.disable()
    pstats.Stats(pr).sort_stats("cumulative").print_stats(r"app[\\/]", 35)


if __name__ == "__main__":
    what = sys.argv[1]
    if what == "make":
        make(int(sys.argv[3]))
    elif what == "time":
        timing(int(sys.argv[3]) if len(sys.argv) > 3 else 3)
    elif what == "profile":
        profile(sys.argv[3])
