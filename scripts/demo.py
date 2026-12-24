"""Fill a separate demo folder (demo-data/) with half a year of made-up money, to look around in.
usage:  python -m scripts.demo && DATA_DIR=demo-data OWNER_PASSWORD=kutup python -m app      (log in: kutup / kutup)
It refuses to touch a folder that already has a database; delete demo-data/ yourself to start over."""
import os
import random
import sys
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
os.environ["DATA_DIR"] = str(ROOT / "demo-data")
os.environ["OWNER_USERNAME"], os.environ["OWNER_PASSWORD"] = "kutup", "kutup"
sys.path.insert(0, str(ROOT))

from app import budgets, cards, categories, goals, installments, notify, people, rates, receipts, rules, schedules, transactions, wallets  # noqa: E402
from app.auth import ensure_owner  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.db import connect, init_storage, tx  # noqa: E402
from app.periods import clamp  # noqa: E402
from app.scope import Scope  # noqa: E402


def fill(conn, uid: int) -> None:
    rnd = random.Random(7)
    me = Scope(conn, SimpleNamespace(id=uid, prefs={}))
    first = me.period().shift(-6).start
    categories.add_starter(me, [x[0] for x in [*categories.STARTER, *categories.STARTER_INCOME]])
    cat = {c["name"]: c["id"] for c in categories.list_categories(me)}

    def pick(*names):
        return next((cat[n] for n in names if n in cat), None)
    food, out = pick("groceries", "food"), pick("eating out", "coffee")
    ids = {}
    for name, kind, color, amount, everyday in (("Fineco", "bank", "ice", "2.150", 1), ("wallet", "cash", "mint", "60", 1),
                                                ("winter jar", "savings", "lav", "3.200", 0), ("blue card", "credit_card", "fox", "0", 0)):
        ids[name] = wallets.create(me, {"name": name, "kind": kind, "color": color, "opening_balance": amount, "opening_date": first.isoformat(),
                                        "is_everyday": str(everyday), "in_net_worth": "1", "credit_limit": "2.500" if kind == "credit_card" else ""})

    def add(day, amount, payee, category, account="Fineco", **more):
        transactions.save(me, {"kind": "expense", "amount": f"{amount:.2f}".replace(".", ","), "date": day.isoformat(), "account_id": ids[account],
                               "payee": payee, "category_id": category, **more})

    day = first
    while day <= me.today:
        if day.weekday() in (1, 5):
            add(day, rnd.uniform(18, 62), rnd.choice(["Esselunga", "Coop", "Lidl"]), food, rnd.choice(["Fineco", "blue card"]))
        if rnd.random() < .38:
            add(day, 3.5, "bar Sport", pick("coffee", "eating out"), "wallet")
        if day.weekday() in (4, 5) and rnd.random() < .7:
            add(day, rnd.uniform(14, 48), rnd.choice(["Da Mario", "sushi", "pizzeria"]), out, "blue card")
        if rnd.random() < .12:
            add(day, rnd.uniform(9, 60), rnd.choice(["Decathlon", "libreria", "farmacia"]), pick("shopping", "clothes", "fun", "health"), "blue card")
        if day.day == 3:
            add(day, 35, "ATM", pick("transport"))
        if day.day == 6:
            add(day, 9.99, "Paperino+", pick("subscriptions", "fun"), "blue card")
        if day.day == 20:
            transactions.save(me, {"kind": "transfer", "amount": "80", "date": day.isoformat(), "account_id": ids["Fineco"], "to_account_id": ids["wallet"]})
        if day.day == 15 and day > first:
            owed = -wallets.balance(me, ids["blue card"], day - timedelta(days=1))
            if owed > 0:
                transactions.save(me, {"kind": "transfer", "amount": f"{owed / 100:.2f}".replace(".", ","), "date": day.isoformat(), "account_id": ids["Fineco"],
                                       "to_account_id": ids["blue card"], "note": "card bill"})
        day += timedelta(days=1)
    add(me.today, 45.5, "Coop", None, tags="holiday", split_category=[str(food), str(out)], split_amount=["38,00", "7,50"], split_note=["", "cake"])

    now = me.period().start

    def repeat(kind, name, amount, day_, account="Fineco", months=6, **more):
        """Made half a year ago: what fell due before this month is paid."""
        start = clamp(me.period().shift(-months).start.year, me.period().shift(-months).start.month, day_)
        id_ = schedules.create(me, {"kind": kind, "name": name, "amount": amount, "next_date": start.isoformat(), "unit": "month", "every_n": "1",
                                    "account_id": ids[account], **more})
        conn.execute("UPDATE schedule SET from_date = ? WHERE id = ?", (start.isoformat(), id_))
        schedules.sync(me, force=True)
        for o in schedules.due_between(me, None, me.today, "due"):
            if o["schedule_id"] == id_ and (o["due_on"] < now.isoformat() or (me.today - timedelta(days=4)).isoformat() > o["due_on"]):
                from datetime import date
                schedules.pay(me, o["id"], on=date.fromisoformat(o["due_on"]))
        return id_
    repeat("income", "salary", "2.300", 27, category_id=pick("salary"))
    repeat("bill", "rent", "850", 1, category_id=pick("rent", "home"))
    repeat("bill", "internet", "27,90", 12, category_id=pick("bills", "home"))
    repeat("bill", "electricity", "64", 18, category_id=pick("bills", "home"), is_estimate="1")
    repeat("bill", "gym", "39", 28, "blue card", category_id=pick("health"))
    repeat("transfer", "to the winter jar", "200", 28, to_account_id=ids["winter jar"])
    music = repeat("subscription", "Spotifox", "10,99", 23, "blue card", category_id=pick("subscriptions", "fun"), autopay="1", rating="5")
    conn.execute("INSERT INTO schedule_price VALUES (?,?,?) ON CONFLICT DO NOTHING", (music, me.period().shift(-1).start.isoformat(), 1299))
    conn.execute("UPDATE occurrence SET amount = 1299 WHERE schedule_id = ? AND status = 'due'", (music,))
    repeat("subscription", "Snowflix", "13,99", 9, "blue card", category_id=pick("subscriptions", "fun"), rating="2")
    repeat("subscription", "cloud den", "2,99", 14, category_id=pick("subscriptions", "fun"), rating="4", autopay="1", months=5)
    schedules.create(me, {"kind": "subscription", "name": "language app", "amount": "6,99", "next_date": (me.today + timedelta(days=3)).isoformat(),
                          "unit": "month", "account_id": ids["blue card"], "trial_ends_on": (me.today + timedelta(days=3)).isoformat()})
    p = me.period()
    start = p.shift(-2)
    for name, amount, roll in ((food, 36000, 0), (out, 18000, 1), (pick("transport"), 18000, 0), (pick("shopping", "clothes"), 6000, 0), (pick("subscriptions"), 4500, 0)):
        if name:
            budgets.save(me, name, amount, roll, start)
    # installments: a phone on the card (halfway through) and a car loan
    def back(months, day_):
        q = me.period().shift(-months).start
        return clamp(q.year, q.month, day_)
    for months, form in ((4, {"kind": "installment", "mode": "total", "name": "phone", "amount": "899", "price": "860", "count": "12", "account_id": ids["blue card"],
                              "category_id": pick("shopping", "fun")}),
                         (5, {"kind": "loan", "mode": "each", "name": "little car", "amount": "140", "count": "48", "number": "15", "rate": "5,9",
                              "account_id": ids["Fineco"], "category_id": pick("transport")})):
        then = type("Then", (Scope,), {"today": back(months, 1)})(conn, me.user)  # as if it was added back then
        id_ = installments.create(then, {**form, "next_date": back(months, 10).isoformat()})
        schedules.sync(me, force=True)
        for o in schedules.due_between(me, None, me.today, "due"):
            if o["schedule_id"] == id_:
                schedules.pay(me, o["id"], on=clamp(int(o["due_on"][:4]), int(o["due_on"][5:7]), 10))
    cards.configure(me, ids["blue card"], {"statement_day": "16", "due_day": "5", "pay_from": str(ids["Fineco"])})
    # snowballs and wishes
    trip = goals.save(me, {"name": "Hokkaidō in winter", "icon": "plane", "color": "ice", "target": "2.400", "target_date": back(-9, 1).isoformat(), "account_id": ids["winter jar"], "auto_amount": "100"})
    rainy = goals.save(me, {"name": "rainy days", "kind": "emergency", "months": "3", "icon": "jar", "color": "mint", "account_id": ids["winter jar"], "target": ""})
    bike = goals.save(me, {"name": "a new bike", "icon": "star", "color": "fox", "target": "350", "account_id": ids["Fineco"], "round_to": "500"})
    for id_, n in ((trip, 90000), (rainy, 160000), (bike, 12000)):
        goals.put(me, id_, n)
    goals.wish(me, {"name": "noise-free headphones", "amount": "249", "days": "0"})
    goals.wish(me, {"name": "a second teapot", "amount": "38", "days": "14"})
    # a little bit of everything from milestones 9 and 10
    if rates.per_unit(me, "USD"):
        usd = wallets.create(me, {"name": "travel dollars", "kind": "cash", "color": "pink", "currency": "USD", "opening_balance": "340", "opening_date": first.isoformat(), "in_net_worth": "1"})
        ids["travel dollars"] = usd
        add(me.today - timedelta(days=2), 18.5, "airport ramen", out, "travel dollars", tags="hokkaido")
        schedules.create(me, {"kind": "subscription", "name": "pixel tools", "amount": "12", "currency": "USD", "unit": "month", "rating": "4",
                              "next_date": (me.today + timedelta(days=6)).isoformat(), "account_id": ids["blue card"], "category_id": pick("subscriptions", "fun")})
    rules.save(me, {"text": "esselunga", "category_id": food, "rename": "Esselunga"})
    rules.save(me, {"text": "giroconto jar", "other_account_id": ids["winter jar"]})
    for k in (1, 4, 6):
        add(me.today - timedelta(days=k), 7.2 + k, "corner bakery", food if k > 1 else None)
    receipts.add(me, me.value("SELECT max(t.id) FROM tx t JOIN payee p ON p.id = t.payee_id WHERE t.user_id = :me AND p.name = 'corner bakery'"), _receipt())
    schedules.sync(me, force=True)
    notify.collect(me)


def _receipt() -> bytes:
    """A made-up till receipt."""
    import io

    from PIL import Image, ImageDraw
    im = Image.new("RGB", (420, 640), "#fffaf0")
    d = ImageDraw.Draw(im)
    for i, line in enumerate(["CORNER BAKERY", "", "2x croissant     3,60", "1x bread         2,40", "1x cocoa         2,20", "", "TOTAL            8,20", "", "thank you!"]):
        d.text((40, 50 + i * 48), line, fill="#4a3434", font_size=26)
    out = io.BytesIO()
    im.save(out, "PNG")
    return out.getvalue()


def main() -> int:
    s = get_settings()
    if s.db_path.exists():
        print(f"there's already a database in {s.data_dir}. Delete that folder first if you want a fresh demo.")
        return 1
    init_storage()
    conn = connect()
    ensure_owner(conn)
    rates.refresh(conn)  # (without a connection, the demo just has no dollars)
    with tx(conn):
        fill(conn, conn.execute("SELECT id FROM user").fetchone()[0])
        people.create_user(conn, "mochi", "mochi-mochi", display_name="Mochi")
    conn.close()
    print(f"made {s.data_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
