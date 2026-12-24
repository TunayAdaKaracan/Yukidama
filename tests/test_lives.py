"""Whole lives. A few people live through months of ordinary days and odd ones: purchases (some typed in late, some for
later), refunds, deleted and corrected entries, money that comes a few days early or late, bills paid early, in parts or
typed in by hand, payments ticked by mistake and undone, installments paid off, prices that change, card statements,
and goals: money marked by hand, moved there, set aside on the first of the month, on payday and by round-ups, taken
out again, and spent (for less or more than was saved, once a year, a part of an emergency fund, and by mistake).
After every single step a separate, much simpler model of their money is compared with what the app says: every
balance, every payment still due, the card bills, what's left on installments, the month's totals, the fixed and
everyday spending, what each goal holds, safe to spend and the make-it-last plan.

The model knows nothing of the app's code. It keeps its own transactions and its own list of payments, and works the
numbers out the way GUIDE.md explains them. When the two disagree, the last steps are printed."""
import random
from datetime import date, timedelta

import pytest

from app import cards, forecast, reports, safe, stretch, transactions as T, wallets as W
from app import goals as G
from app import installments as I
from app import schedules as S

from .conftest import new_user
from .test_last import scope

SPENDING = ("bill", "subscription", "installment", "loan")
FAR = date(2100, 1, 1)


def plus_months(d: date, n: int, day: int | None = None) -> date:
    """`day` of the month n months later; a month that's too short has its last day instead (31 January → 28 February)."""
    m = d.month - 1 + n
    y, m = d.year + m // 12, m % 12 + 1
    return date(y, m, min(day or d.day, month_end(date(y, m, 1)).day))


def last_close(day: int, today: date) -> date:
    """The latest statement day strictly before today: that statement is closed."""
    d = today.replace(day=day)
    return d if d < today else plus_months(d, -1)


def next_close(day: int, on: date) -> date:
    """The statement a purchase on this day is on."""
    d = on.replace(day=day)
    return d if d >= on else plus_months(d, 1)


def due_after(close: date, day: int) -> date:
    d = close.replace(day=day)
    return d if d > close else plus_months(d, 1)


def month_end(d: date) -> date:
    return (d.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)


def sign(p) -> int:
    return 1 if p["kind"] == "income" else -1


class Life:
    def __init__(self, conn, set_today, start: date, seed: int):
        self.conn, self.set_today, self.today = conn, set_today, start
        set_today(start.isoformat())
        self.rng = random.Random(seed)
        self.uid, _ = new_user(conn)
        self.me = scope(conn, self.uid)
        self.opening: dict[int, tuple[date, int]] = {}
        self.txs: list[dict] = []  # id, kind, day, acc, to, amount (a refund is < 0), payee, planned, pay (the payment it's for), settles, gone
        self.plans: dict[int, dict] = {}  # schedules
        self.pays: dict[tuple[int, str], dict] = {}  # (schedule, original due) → the payment
        self.cards: dict[int, dict] = {}
        self.goals: dict[int, dict] = {}  # kind, acc, target, when, status, entries (amount, tx, source), auto, auto_sid, auto_from, round, round_from
        self.steps: list[str] = []

    @property
    def n_tx(self) -> int:
        return len(self.txs)

    # ------------------------------------------------------------ the model's own bookkeeping
    def live(self):
        return (t for t in self.txs if not t["gone"])

    def bal(self, acc: int, day: date | None = None) -> int:
        day = day or self.today
        since, n = self.opening[acc]
        for t in self.live():  # what happened before the account was added is in its opening balance already
            if since <= t["day"] <= day:
                if t["acc"] == acc:
                    n += t["amount"] if t["kind"] == "income" else -t["amount"]
                if t["to"] == acc:
                    n += t["amount"]
        return n

    def book(self, id_, kind, day, acc, amount, to=None, payee="", pay=None, settles=True, planned=None) -> dict:
        t = {"id": id_, "kind": kind, "day": day, "acc": acc, "to": to, "amount": amount, "payee": payee, "pay": pay, "settles": settles,
             "planned": bool(pay) if planned is None else planned, "gone": False}
        self.txs.append(t)
        if pay:
            self.settle(pay)
        return t

    def settle(self, key):
        """Paid when one payment for all of it is there, or the parts add up (GUIDE: "pay only a part")."""
        p = self.pays[key]
        mine = [t for t in self.live() if t["pay"] == key]
        p["paid"] = sum(t["amount"] for t in mine)
        if p["status"] in ("skipped", "gone") or p.get("final"):
            return
        p["status"] = "paid" if mine and (any(t["settles"] for t in mine) or p["paid"] >= p["amount"]) else "due"
        if p["kind"] == "income":
            self.payday(p)

    # ------------------------------------------------------------ goals (GUIDE, part 11)
    def tx(self, id_):
        return next(t for t in self.txs if t["id"] == id_)

    def saved(self, gid) -> int:
        """What a goal holds: what was put in and taken out, without what went with a transaction that is in the trash."""
        return sum(e["amount"] for e in self.goals[gid]["entries"] if e["tx"] is None or not self.tx(e["tx"])["gone"])

    def aside(self, acc) -> int:
        """Marked in an account for goals that are still open."""
        return sum(self.saved(gid) for gid, g in self.goals.items() if g["acc"] == acc and g["status"] == "active")

    def mark(self, gid, amount, source=None, tx=None):
        g = self.goals[gid]
        if source is None or all(e["source"] != source for e in g["entries"]):
            g["entries"].append({"amount": amount, "source": source, "tx": tx})

    def missing(self, gid) -> int:
        return max(0, self.goals[gid]["target"] - self.saved(gid))

    def fill(self, gid, amount, source):
        """GUIDE: automatic saving stops once a goal is reached: it only ever fills it up to its target."""
        self.mark(gid, min(amount, self.missing(gid)), source)

    def payday(self, p):
        """GUIDE: "each time a certain income arrives, a fixed amount is set aside" (and given back when it's unticked)."""
        for gid, g in self.goals.items():
            if g["status"] != "active" or g["auto_sid"] != p["sid"] or p["due"] < g["auto_from"].replace(day=1):
                continue
            source = f"occ:{self.occ(p)}"
            if p["status"] == "paid":
                self.fill(gid, g["auto"], source)
            else:
                g["entries"] = [e for e in g["entries"] if e["source"] != source]

    def goals_by_themselves(self):
        """GUIDE: on the first day of each month a fixed amount; every Monday last week's round-ups. They catch up."""
        today = self.today
        for gid, g in self.goals.items():
            if g["status"] != "active":
                continue
            if g["auto"] and not g["auto_sid"]:
                m = plus_months(g["auto_from"].replace(day=1), 1)
                while m <= today:
                    self.fill(gid, g["auto"], f"month:{m:%Y-%m}")
                    m = plus_months(m, 1)
            if g["round"]:
                week = g["round_from"] - timedelta(days=g["round_from"].weekday())
                while week + timedelta(days=7) <= today:
                    r = g["round"]
                    n = sum((r - t["amount"] % r) % r for t in self.live() if t["kind"] == "expense" and t["amount"] > 0 and not t["planned"]
                            and t["day"] >= g["round_from"] and week <= t["day"] <= week + timedelta(days=6))
                    if n:
                        self.fill(gid, n, f"round:{week}")
                    week += timedelta(days=7)

    def goal(self, name, kind, acc, target, when=None, auto=None, auto_sid=None, round_to=None) -> int:
        f = {"name": name, "kind": kind, "account_id": acc, "target": self.me.plain(target)}
        if when:
            f["target_date"] = when.isoformat()
        if kind == "emergency":
            f["months"] = "3"
        if auto:
            f["auto_amount"] = self.me.plain(auto)
            if auto_sid:
                f["auto_schedule_id"] = auto_sid
        if round_to:
            f["round_to"] = str(round_to)
            for g in self.goals.values():  # one goal gets the small change
                g["round"] = None
        gid = G.save(self.me, f)
        self.goals[gid] = {"name": name, "kind": kind, "acc": acc, "target": target, "when": when, "status": "active", "entries": [], "auto": auto,
                           "auto_sid": auto_sid, "auto_from": self.today, "round": round_to, "round_from": self.today, "used_tx": None}
        self.say(f"new goal {name} ({kind}) {target} in {acc}")
        return gid

    def save_up(self, gid, amount, from_acc=None):
        """Marked where it is, or moved there from another account first."""
        g = self.goals[gid]
        G.put(self.me, gid, amount, from_acc)
        tx = None
        if from_acc and from_acc != g["acc"]:
            tx = self.me.value("SELECT max(id) FROM tx WHERE user_id = :me")
            self.book(tx, "transfer", self.today, from_acc, amount, to=g["acc"])
        self.mark(gid, amount, tx=tx)
        self.say(f"put {amount} into {g['name']}{f' from {from_acc}' if tx else ''}")

    def take_out(self, gid, amount):
        G.put(self.me, gid, -amount)
        self.mark(gid, -amount)
        self.say(f"took {amount} out of {self.goals[gid]['name']}")

    def buy(self, gid, price):
        """GUIDE: the purchase is spending, paid with money set aside before; a goal closes, a yearly cost starts over,
        an emergency fund loses what was used."""
        g = self.goals[gid]
        have = self.saved(gid)
        tx = G.use(self.me, gid, price, None, g["acc"])
        self.book(tx, "expense", self.today, g["acc"], price, payee=g["name"], planned=True)
        if g["kind"] == "goal":
            g.update(status="used", used_tx=tx)
        else:
            spent = min(price, have) if g["kind"] == "emergency" else have
            if spent > 0:
                self.mark(gid, -spent, tx=tx)
            if g["kind"] == "yearly":
                g["when"] = plus_months(g["when"], 12)
        self.say(f"bought {g['name']} for {price} with {have} saved")
        return tx

    def unbuy(self, gid, tx):
        """The purchase was a mistake: in the trash, the goal is as it was."""
        T.trash(self.me, tx)
        self.tx(tx)["gone"] = True
        if self.goals[gid]["kind"] == "goal":
            self.goals[gid]["status"] = "active"
        self.say(f"the purchase for {self.goals[gid]['name']} went to the trash")

    def auto_goals(self, accounts: set) -> list[dict]:
        return [g for gid, g in self.goals.items() if g["status"] == "active" and g["auto"] and g["acc"] in accounts]

    def say(self, text: str):
        self.steps.append(f"{self.today} {text}")

    def price(self, sid: int, iso: str) -> int:
        got = [a for f, a in self.plans[sid]["prices"] if f <= iso]
        return got[-1] if got else self.plans[sid]["prices"][0][1]

    def gen(self, upto: date):
        """Every payment of every schedule up to a day, made the first time it's needed."""
        for sid, s in self.plans.items():
            if s["kind"] == "card":
                continue
            end = upto if s["count"] else min(upto, self.today + timedelta(days=800))
            n = 0
            while (s["count"] is None or n < s["count"]) and (d := plus_months(s["first"], n)) <= end:
                iso = d.isoformat()
                if (sid, iso) not in self.pays and not s["closed"]:
                    self.pays[(sid, iso)] = {"sid": sid, "iso": iso, "due": d, "amount": self.price(sid, iso), "paid": 0, "status": "due",
                                             "edited": False, "kind": s["kind"], "acc": s["acc"], "to": s["to"], "name": s["name"]}
                n += 1

    def open_pays(self, upto: date) -> list[dict]:
        self.gen(upto)
        return sorted((p for p in self.pays.values() if p["status"] == "due" and p["due"] <= upto), key=lambda p: (p["due"], p["name"].lower()))

    def left(self, p) -> int:
        return max(0, p["amount"] - p["paid"])

    def card_bills(self):
        """A statement is closed the day after its statement day, for what was owed on the card then. Only the latest one
        stays open: an older one that was partly paid is done with what was paid, and the rest is in the new one."""
        for card, c in self.cards.items():
            close = last_close(c["close"], self.today)
            if close < c["from"]:
                continue
            for p in self.pays.values():
                if p["sid"] == c["sid"] and p["status"] == "due" and p["iso"] != close.isoformat():
                    if p["paid"]:
                        p.update(amount=p["paid"], status="paid", final=True)
                    else:
                        p["status"] = "gone"
            key = (c["sid"], close.isoformat())
            p = self.pays.get(key)
            if p and p["status"] != "gone" and (p["paid"] or p["edited"] or p["status"] == "skipped"):
                continue  # once it's being paid, it stays as it was
            owed = max(0, -self.bal(card, close))
            # GUIDE: paying the card some other way (a transfer typed in by hand) after it closed pays this bill too
            by_hand = sum(t["amount"] for t in self.live() if t["kind"] == "transfer" and t["to"] == card and not t["pay"] and close < t["day"] <= self.today)
            v = {"amount": owed - by_hand if owed > by_hand else owed, "status": "due" if owed > by_hand else "paid"}
            if not owed:
                if p:
                    p["status"] = "gone"
            elif not p or p["status"] == "gone":
                self.pays[key] = {"sid": c["sid"], "iso": close.isoformat(), "due": due_after(close, c["due"]), "paid": 0, "edited": False, "kind": "card",
                                  "acc": c["pay_from"], "to": card, "name": c["name"] + " bill", **v}
            else:
                p.update(v)

    # ------------------------------------------------------------ doing things, in the app and in the model
    def account(self, name, kind, money, everyday=True, purpose="living") -> int:
        id_ = W.create(self.me, {"name": name, "kind": kind, "opening_balance": self.me.plain(money), "opening_date": self.today.isoformat(),
                                 "is_everyday": "1" if everyday else "0", "in_net_worth": "1", "purpose": purpose})
        self.opening[id_] = (self.today, money)
        return id_

    def card(self, name, close, due, pay_from, purpose="living") -> int:
        id_ = self.account(name, "credit_card", 0, everyday=False, purpose=purpose)
        cards.configure(self.me, id_, {"statement_day": str(close), "due_day": str(due), "pay_from": pay_from})
        sid = self.me.value("SELECT id FROM schedule WHERE user_id = :me AND kind = 'card' AND to_account_id = :id", {"id": id_})
        self.cards[id_] = {"close": close, "due": due, "pay_from": pay_from, "sid": sid, "name": name, "from": last_close(close, self.today)}
        self.plans[sid] = {"kind": "card", "name": name + " bill"}
        return id_

    def repeat(self, kind, name, amount, acc, first: date, to=None, estimate=False) -> int:
        f = {"kind": kind, "name": name, "amount": self.me.plain(amount), "account_id": acc, "every_n": "1", "unit": "month", "next_date": first.isoformat(), "shift": "none"}
        if to:
            f["to_account_id"] = to
        if estimate:
            f["is_estimate"] = "1"
        sid = S.create(self.me, f)
        self.plans[sid] = {"kind": kind, "name": name, "acc": acc, "to": to, "first": first, "count": None, "closed": False, "prices": [(first.isoformat(), amount)], "form": f}
        self.say(f"new {kind} {name} {amount} from {first}")
        return sid

    def installment(self, name, each, count, acc, first: date) -> int:
        sid = I.create(self.me, {"name": name, "mode": "each", "amount": self.me.plain(each), "count": str(count), "next_date": first.isoformat(), "account_id": acc})
        self.plans[sid] = {"kind": "installment", "name": name, "acc": acc, "to": None, "first": first, "count": count, "closed": False, "prices": [(first.isoformat(), each)]}
        self.say(f"new installment {name} {count} × {each} from {first}")
        return sid

    def spend(self, acc, amount, payee="shop", day=None):
        day = day or self.today
        id_ = T.save(self.me, {"kind": "expense", "amount": self.me.plain(amount), "account_id": acc, "payee": payee, "date": day.isoformat()})
        self.book(id_, "expense", day, acc, amount, payee=payee)
        self.say(f"spent {amount} at {payee} from {acc} on {day}")

    def bought(self, days=30):
        return [t for t in self.live() if t["kind"] == "expense" and not t["planned"] and t["amount"] > 0 and abs((self.today - t["day"]).days) <= days]

    def refund(self):
        got = self.bought()
        if got:
            t = self.rng.choice(got)
            back = t["amount"] if self.rng.random() < .5 else max(1, t["amount"] * self.rng.randint(1, 9) // 10)
            id_ = T.save(self.me, {"kind": "expense", "amount": self.me.plain(back), "account_id": t["acc"], "payee": t["payee"], "refund": "1"})
            self.book(id_, "expense", self.today, t["acc"], -back, payee=t["payee"])
            self.say(f"refund {back} to {t['acc']}")

    def delete(self):
        got = self.bought(10)
        if got:
            t = self.rng.choice(got)
            T.trash(self.me, t["id"])
            t["gone"] = True
            self.say(f"deleted the {t['amount']} at {t['payee']} of {t['day']}")

    def correct(self):
        """A purchase had the wrong amount."""
        got = self.bought(10)
        if got:
            t = self.rng.choice(got)
            t["amount"] = max(1, t["amount"] + self.rng.choice((-1, 1)) * self.rng.randint(1, 900))
            T.save(self.me, {"kind": "expense", "amount": self.me.plain(t["amount"]), "account_id": t["acc"], "payee": t["payee"], "date": t["day"].isoformat()}, t["id"])
            self.say(f"corrected the purchase of {t['day']} to {t['amount']}")

    def correct_payment(self):
        """A payment was ticked with the wrong amount: corrected in its transaction. Its payment is paid or due again by that."""
        got = [t for t in self.live() if t["pay"] and t["kind"] == "expense" and (self.today - t["day"]).days <= 10 and not self.pays[t["pay"]].get("final")]
        if got:
            t = self.rng.choice(got)
            t["amount"] = max(1, t["amount"] + self.rng.choice((-1, 1)) * self.rng.randint(1, 900))
            T.save(self.me, {"kind": "expense", "amount": self.me.plain(t["amount"]), "account_id": t["acc"], "payee": t["payee"], "date": t["day"].isoformat()}, t["id"])
            self.settle(t["pay"])
            self.say(f"corrected the payment for {t['payee']} of {t['day']} to {t['amount']}")

    def pay_card_by_hand(self, card):
        bill = next((p for p in self.open_pays(FAR) if p["kind"] == "card" and p["to"] == card), None)
        if bill:
            self.move(bill["acc"], card, self.left(bill) if self.rng.random() < .6 else max(1, self.left(bill) // 3))

    def move(self, a, b, amount):
        id_ = T.save(self.me, {"kind": "transfer", "amount": self.me.plain(amount), "account_id": a, "to_account_id": b})
        self.book(id_, "transfer", self.today, a, amount, to=b)
        self.say(f"moved {amount} from {a} to {b}")

    def occ(self, p) -> int:
        return self.me.value("SELECT id FROM occurrence WHERE user_id = :me AND schedule_id = :s AND original_due = :d", {"s": p["sid"], "d": p["iso"]})

    def pay(self, p, amount=None, part=False):
        """The paw, or the payment's window with another amount or only a part. GUIDE: it's dated the day it was due,
        or today when that's in another month or still to come."""
        amount = self.left(p) if amount is None else amount
        id_ = S.pay(self.me, self.occ(p), amount, None, None, part)
        on = p["due"] if self.today.replace(day=1) <= p["due"] <= self.today else self.today
        kind = "income" if p["kind"] == "income" else "transfer" if p["kind"] in ("card", "transfer") else "expense"
        self.book(id_, kind, on, p["acc"], amount, to=p["to"] if kind == "transfer" else None, payee=p["name"], pay=(p["sid"], p["iso"]), settles=not part)
        self.say(f"paid {p['name']} due {p['due']}: {amount}{' (a part)' if part else ''}, dated {on}")

    def undo(self, p):
        """Ticked by mistake: its (latest) transaction goes, and it's due again."""
        t = max((t for t in self.live() if t["pay"] == (p["sid"], p["iso"])), key=lambda t: t["id"])
        S.unpay(self.me, self.occ(p))
        t["gone"] = True
        self.settle((p["sid"], p["iso"]))
        self.say(f"undid the payment of {p['name']} due {p['due']}")

    def typed(self, p, amount=None):
        """Paid some other way and typed in with +: it must tick the payment off by itself."""
        amount = self.left(p) if amount is None else amount
        kind = "income" if p["kind"] == "income" else "expense"
        id_ = T.save(self.me, {"kind": kind, "amount": self.me.plain(amount), "account_id": p["acc"], "payee": p["name"]})
        got = S.claim(self.me, id_)
        fits = [q for q in self.open_pays(self.today + timedelta(days=35)) if q["kind"] in (("income",) if kind == "income" else SPENDING)
                and q["acc"] == p["acc"] and q["name"].lower() == p["name"].lower() and q["due"] >= self.today - timedelta(days=42)
                and (amount == self.left(q) if q["kind"] in ("installment", "loan") else abs(amount - self.left(q)) * 4 <= self.left(q))]
        want = min(fits, key=lambda q: abs((q["due"] - self.today).days)) if fits else None
        assert (got and (got["schedule_id"], got["original_due"])) == (want and (want["sid"], want["iso"])), self.why(f"typed {p['name']}")
        self.book(id_, kind, self.today, p["acc"], amount, payee=p["name"], pay=want and (want["sid"], want["iso"]))
        self.say(f"typed {p['name']} {amount} by hand, ticks off {want and want['due']}")

    def pay_off(self, sid, amount=None):
        open_ = [p for p in self.open_pays(FAR) if p["sid"] == sid]
        amount = sum(self.left(p) for p in open_) if amount is None else amount
        id_ = I.close(self.me, sid, amount)
        self.book(id_, "expense", self.today, self.plans[sid]["acc"], amount, payee=self.plans[sid]["name"], planned=True)
        for p in open_:
            if p["paid"]:
                p.update(amount=p["paid"], status="paid", final=True)
            else:
                p["status"] = "gone"
        self.plans[sid]["closed"] = True
        self.say(f"paid off {self.plans[sid]['name']} with {amount}")

    def change_price(self, sid, amount):
        s = self.plans[sid]
        S.update(self.me, sid, {**s["form"], "amount": self.me.plain(amount), "next_date": ""})
        nxt = min((p["iso"] for p in self.pays.values() if p["sid"] == sid and p["status"] == "due" and p["iso"] >= self.today.isoformat()), default=None)
        s["prices"].append((nxt or self.today.isoformat(), amount))
        for p in self.pays.values():
            if p["sid"] == sid and p["status"] == "due" and not p["paid"] and not p["edited"] and p["iso"] >= self.today.isoformat():
                p["amount"] = amount
        self.say(f"{s['name']} costs {amount} from now on")

    def real_amount(self, p, amount):
        """An estimate's real bill came."""
        S.change(self.me, self.occ(p), amount, p["due"])
        p.update(amount=amount, edited=True)
        self.settle((p["sid"], p["iso"]))
        self.say(f"{p['name']} due {p['due']} is really {amount}")

    def skip(self, p):
        S.skip(self.me, self.occ(p))
        p["status"] = "skipped"
        self.say(f"skipped {p['name']} due {p['due']}")

    def next_day(self):
        self.today += timedelta(days=1)
        self.set_today(self.today.isoformat())

    # ------------------------------------------------------------ comparing
    def why(self, what: str) -> str:
        return f"{what} — after these steps:\n" + "\n".join(self.steps[-40:])

    def check(self, also=None):
        me, today = self.me, self.today
        S.sync(me)
        self.goals_by_themselves()
        self.card_bills()
        accounts = W.list_accounts(me)
        got = {a["id"]: a["balance"] for a in accounts}
        assert got == {a: self.bal(a) for a in got}, self.why("balances")
        horizon = month_end(plus_months(today.replace(day=1), 1))
        mine = [(p["sid"], p["iso"], p["due"].isoformat(), self.left(p)) for p in self.open_pays(horizon)]
        app = [(o["schedule_id"], o["original_due"], o["due_on"], o["left"]) for o in S.due_between(me, None, horizon, "due")]
        assert sorted(app) == sorted(mine), self.why("payments still due")
        plans = {d["id"]: (d["left"], d["done"]) for d in I.list_plans(me)}
        want = {sid: (sum(self.left(p) for p in self.open_pays(FAR) if p["sid"] == sid), sum(p["sid"] == sid and p["status"] == "paid" for p in self.pays.values()))
                for sid in plans}
        assert plans == want, self.why("what's left on installments, and how many are paid")
        got = me.rows("SELECT id, kind, date, account_id, to_account_id, amount FROM tx WHERE user_id = :me AND deleted_at IS NULL ORDER BY id")
        assert [tuple(r) for r in got] == [(t["id"], t["kind"], t["day"].isoformat(), t["acc"], t["to"], t["amount"]) for t in sorted(self.live(), key=lambda t: t["id"])], \
            self.why("every transaction")
        p = me.period()
        whole = [t for t in self.live() if p.start <= t["day"] <= p.end]  # GUIDE: with what's written down for later days
        spent, came = sum(t["amount"] for t in whole if t["kind"] == "expense"), sum(t["amount"] for t in whole if t["kind"] == "income")
        assert T.month_totals(me, p) == {"spent": spent, "received": came, "saved": came - spent}, self.why("the month's totals")
        month = [t for t in whole if t["day"] <= today]  # the charts: what has happened
        spent = sum(t["amount"] for t in month if t["kind"] == "expense")
        f = reports.flow(me, [p])[0]
        fixed = sum(t["amount"] for t in month if t["kind"] == "expense" and t["planned"])
        assert (f["fixed"], f["free"]) == (fixed, spent - fixed), self.why("fixed and everyday spending")
        got = {g["id"]: (g["saved"], g["status"]) for g in G.list_goals(me, everything=True)}
        assert got == {gid: (self.saved(gid), g["status"]) for gid, g in self.goals.items()}, self.why("what each goal holds")
        marked = {a: n for a, n in G.set_aside(me).items() if n}
        assert marked == {a: n for a in self.opening if (n := self.aside(a))}, self.why("money marked for goals")
        if also:
            also(accounts)

    def counted(self, here: set, spends: set) -> int:
        """Safe to spend as GUIDE.md explains it: the money in everyday accounts, minus card debt, minus what's due before
        the next income (or until the end of the month), minus spending already written down for those days."""
        today = self.today
        coming = self.open_pays(month_end(plus_months(today.replace(day=1), 1)))
        income = next((p for p in coming if p["kind"] == "income" and p["due"] > today and (p["acc"] in here or not here)), None)
        until = income["due"] - timedelta(days=1) if income else month_end(today)
        due = sum(self.left(p) for p in coming if p["due"] <= until and (p["kind"] in SPENDING and p["acc"] in spends or p["kind"] == "transfer"
                                                                          and p["acc"] in here and p["to"] not in here and p["to"] not in self.cards))
        later = sum(t["amount"] for t in self.live() if today < t["day"] <= until and (t["kind"] == "expense" and t["acc"] in spends and t["amount"] > 0
                    or t["kind"] == "transfer" and t["acc"] in here and t["to"] not in here and t["to"] not in self.cards))
        owed = sum(max(0, -self.bal(c)) for c in self.cards if c in spends)
        # GUIDE: money marked for goals in those accounts, and what goals take on the first of a month before then
        goals = sum(max(0, self.aside(a)) for a in here)
        if plus_months(today.replace(day=1), 1) <= until:
            goals += sum(min(g["auto"], self.missing(gid)) for gid, g in self.goals.items() if g in self.auto_goals(here) and not g["auto_sid"])
        return sum(self.bal(a) for a in here) - owed - due - later - goals


def everyday_mess(life: Life, r, accounts, cheap, dear):
    """What every day can bring, on top of the payments."""
    for _ in range(r.choice((0, 1, 1, 2, 3))):
        life.spend(r.choice(accounts), r.randint(*dear) if r.random() < .06 else r.randint(*cheap), r.choice(("market", "cafe", "bus", "books", "G2A", "pizza")))
        yield
    if r.random() < .06:  # typed in late
        life.spend(r.choice(accounts), r.randint(*cheap), "yesterday's dinner", life.today - timedelta(days=r.randint(1, 3)))
        yield
    if r.random() < .03:  # for a day still to come
        life.spend(r.choice(accounts), r.randint(*cheap), "concert", life.today + timedelta(days=r.randint(1, 12)))
        yield
    for chance, do in ((.08, life.refund), (.03, life.delete), (.03, life.correct), (.04, life.correct_payment)):
        if r.random() < chance:
            do()
            yield


def goal_mess(life: Life, r, others, wants: list):
    """Saving up, now and then taking some out, and spending it. `wants`: names for the next thing to save for."""
    active = [gid for gid, g in life.goals.items() if g["status"] == "active"]
    if active and r.random() < .1:
        gid = r.choice(active)
        acc = life.goals[gid]["acc"]
        src = r.choice([None, None, *[a for a in others if a != acc]])
        if src is None or life.bal(src) > 20000:
            life.save_up(gid, r.randint(500, 15000), src)
            yield
    if active and r.random() < .025:
        gid = r.choice(active)
        if life.saved(gid) > 0:
            life.take_out(gid, r.randint(1, life.saved(gid)))
            yield
    for gid, g in list(life.goals.items()):
        if g["status"] != "active":
            continue
        have = life.saved(gid)
        if g["kind"] == "goal" and have >= g["target"] and r.random() < .3:
            tx = life.buy(gid, max(1, g["target"] + r.choice((-1, 1)) * r.randint(0, g["target"] // 4)))  # for a bit less, or a bit more
            yield
            if r.random() < .4:  # bought by mistake: the goal is open again, with its money
                life.unbuy(gid, tx)
                yield
            elif wants:
                life.goal(wants.pop(0), "goal", g["acc"], r.randint(10000, 60000))
                yield
        elif g["kind"] == "yearly" and life.today >= g["when"]:
            tx = life.buy(gid, max(1, g["target"] + r.randint(-3000, 3000)))
            yield
            if r.random() < .15:
                life.unbuy(gid, tx)
                yield
        elif g["kind"] == "emergency" and have > 1000 and r.random() < .01:
            tx = life.buy(gid, r.randint(1000, have + 5000))  # a part, or more than there is
            yield
            if r.random() < .2:
                life.unbuy(gid, tx)
                yield


# ---------------------------------------------------------------- one: a salary, a card, bills, installments
def salary_life(life: Life, days: int):
    r, me = life.rng, life.me
    start = life.today
    bank = life.account("bank", "bank", 150000)
    savings = life.account("savings", "savings", 200000, everyday=False)
    visa = life.card("visa", 25, 10, bank)
    salary = life.repeat("income", "salary", 180000, bank, date(start.year, start.month, 27))
    rent = life.repeat("bill", "rent", 65000, bank, plus_months(start.replace(day=1), 1))
    power = life.repeat("bill", "electricity", 6000, bank, start.replace(day=18) if start.day < 18 else plus_months(start.replace(day=18), 1), estimate=True)
    phone = life.repeat("subscription", "phone", 1500, visa, plus_months(start.replace(day=3), 1))
    life.repeat("transfer", "to savings", 10000, bank, start.replace(day=28), to=savings)
    life.goal("bike", "goal", bank, 60000)
    life.goal("insurance", "yearly", bank, 24000, when=start + timedelta(days=150), auto=6000)
    life.goal("rainy days", "emergency", savings, 300000, auto=5000, auto_sid=salary)
    life.goal("holiday", "goal", bank, 6000, round_to=r.choice((100, 500, 1000)))  # small: the round-ups fill it
    wants = ["laptop", "sofa", "camera", "guitar", "watch"]
    life.check()
    when: dict[tuple, date] = {}  # the day each payment is really made

    def also(accounts):
        assert safe.safe_to_spend(me, accounts)["amount"] == life.counted({bank}, {bank, visa}), life.why("safe to spend")

    for n in range(days):
        if n == 25:
            life.installment("headphones", 3000, 3, bank, life.today + timedelta(days=10))
        if n == 40:
            life.installment("tv", 5000, 6, visa, life.today + timedelta(days=5))
        if n == 70:
            life.change_price(rent, 68000)
        if n == 95:
            tv = next(s for s, x in life.plans.items() if x["name"] == "tv")
            open_ = [p for p in life.open_pays(FAR) if p["sid"] == tv]
            if open_:
                life.pay(open_[0], 2000, part=True)  # a part of one, then all the rest at once
                life.check(also)
                life.pay_off(tv)
        for _ in everyday_mess(life, r, (bank, bank, visa), (100, 3000), (8000, 25000)):
            life.check(also)
        for _ in goal_mess(life, r, (bank, savings), wants):
            life.check(also)
        if r.random() < .04:
            life.move(bank, savings, r.randint(1000, 20000)) if r.random() < .7 else life.move(savings, bank, r.randint(1000, 20000))
            life.check(also)
        if r.random() < .05:
            life.pay_card_by_hand(visa)
            life.check(also)
        for p in life.open_pays(life.today + timedelta(days=10)):
            key = (p["sid"], p["iso"])
            if key not in when:
                when[key] = p["due"] + timedelta(days=r.randint(*{"income": (-4, 4), "card": (-6, 0)}.get(p["kind"], (-5, 3))))
            if p["sid"] == power and not p["edited"] and life.today >= p["due"] - timedelta(days=3):
                life.real_amount(p, r.randint(4000, 9000))
                life.check(also)
            if when[key] > life.today:
                continue
            if p["paid"] and p["kind"] == "installment":
                life.pay(p, life.left(p), part=True)  # the second part makes it whole
            elif p["sid"] == phone and r.random() < .15 and p["due"] >= life.today:
                life.skip(p)
            elif p["kind"] == "card" and r.random() < .3:
                life.pay(p, max(1, life.left(p) // 2), part=True)  # the rest goes on the next statement
                when[key] = FAR
            elif p["sid"] == salary and r.random() < .3:
                life.pay(p, p["amount"] + r.choice((-5000, 2500, 12000)))  # a bit more or less this time
            elif p["sid"] == rent and r.random() < .4:
                life.typed(p)
            elif p["kind"] == "installment" and r.random() < .3 and life.left(p) > 1000:
                life.pay(p, life.left(p) // 2, part=True)
                when[key] = life.today + timedelta(days=r.randint(1, 4))
            else:
                life.pay(p)
                if r.random() < .05 and p["kind"] != "card":  # oops, not yet
                    life.check(also)
                    life.undo(p)
                    when[key] = life.today + timedelta(days=r.randint(0, 3))
            life.check(also)
        life.next_day()
        life.check(also)


# ---------------------------------------------------------------- two: money that has to last, and a pocket
def lasting_life(life: Life, days: int, with_card: bool):
    r, me = life.rng, life.me
    start = life.today
    bank = life.account("Revolut", "bank", 300000)
    life.check()
    pocket = stretch.pocket(me, {"name": "Extras", "amount": "200"})
    life.opening[pocket] = (life.today, 0)
    life.book(me.value("SELECT max(id) FROM tx WHERE user_id = :me"), "transfer", life.today, bank, 20000, to=pocket)
    card = life.card("mastercard", 20, 5, bank) if with_card else None
    cash = life.account("wallet", "cash", 4000)
    m1 = plus_months(start.replace(day=1), 1)
    life.repeat("bill", "rent", 51500, bank, start.replace(day=16) if start.day < 16 else m1.replace(day=16))
    dad = life.repeat("income", "dad", 15000, bank, m1.replace(day=5))
    life.repeat("income", "brother", 20000, pocket, m1.replace(day=12))
    life.repeat("subscription", "phone", 1000, card or bank, m1.replace(day=3))
    life.repeat("bill", "gym", 2500, pocket, m1.replace(day=20))
    life.repeat("transfer", "cash machine", 4000, bank, m1.replace(day=8), to=cash)  # living money stays living money
    life.repeat("transfer", "pocket money", 3000, bank, m1.replace(day=2), to=pocket)  # this leaves it
    life.installment("keyboard", 6163, 2, bank, start + timedelta(days=12))
    life.installment("3d printer", 4000, 3, pocket, start + timedelta(days=20))
    if card:
        life.installment("soldering iron", 3605, 3, card, start + timedelta(days=8))
    life.goal("trip", "goal", bank, 20000, auto=3000)
    life.goal("gift", "goal", pocket, 8000)
    life.goal("rainy days", "emergency", bank, 50000, auto=2000, auto_sid=dad)
    life.goal("jar", "goal", bank, 4000, round_to=r.choice((100, 500)))
    wants = ["headphones", "boots", "concert", "books"]
    plan = {"until": start + timedelta(days=110), "late": r.choice((0, 2, 4)), "monthly": r.choice((24000, 22000, 30000))}

    def save_plan():
        stretch.save(me, {"until_on": plan["until"].isoformat(), "monthly": me.plain(plan["monthly"]), "pace": "amount", "late_weeks": str(plan["late"]), "name": "scholarship"})
        life.say(f"plan until {plan['until']}, {plan['late']} weeks late at most, {plan['monthly']} a month")
    save_plan()
    when: dict[tuple, date] = {}
    living = {bank, cash} | ({card} if card else set())

    def leaves(on: date) -> date:
        """A purchase on the card leaves the bank with its bill."""
        c = life.cards[card]
        return due_after(next_close(c["close"], on), c["due"])

    def also(accounts):
        """GUIDE, make it last: the living money day by day (income on its day, payments on theirs, card purchases with
        the card's bill, and the same amount for everyday living every day). Its lowest point is what's free."""
        today = life.today
        end = plan["until"] - timedelta(days=1) + timedelta(weeks=plan["late"])
        s = safe.safe_to_spend(me, accounts)
        if end < today:  # the plan is over: safe to spend as without one
            assert s["plan"] is None and s["amount"] == life.counted({bank, cash, pocket}, living | {pocket}), life.why("safe to spend after the plan")
            return
        v = s["plan"]
        daily = plan["monthly"] * 12 // 365
        spent = sum(t["amount"] for t in life.live() if t["kind"] == "expense" and t["day"] == today and t["acc"] in living and not t["planned"])
        credit = max(0, min(daily, spent))
        events: dict[date, int] = {}

        def on(d, n):
            events[max(d, today)] = events.get(max(d, today), 0) + n
        for p in life.open_pays(end):
            if p["acc"] in (bank, cash) and p["kind"] in ("income", *SPENDING):
                on(p["due"], sign(p) * life.left(p))
            elif p["kind"] == "transfer":
                on(p["due"], life.left(p) * ((p["to"] in (bank, cash)) - (p["acc"] in (bank, cash))))
            elif p["acc"] == card and p["kind"] in SPENDING:
                on(leaves(max(p["due"], today)), -life.left(p))
            elif p["kind"] == "card":
                on(p["due"], -life.left(p))
        if card:
            billed = sum(life.left(p) for p in life.open_pays(FAR) if p["kind"] == "card")
            # what's on the card and not on a bill yet; a refund after the bill closed doesn't make the bill smaller (it
            # stays on the card as credit, for the next purchases), so this is never below zero
            on(leaves(today), -max(0, max(0, -life.bal(card)) - billed))
        for t in life.live():  # written down for later days
            if today < t["day"] <= end and t["kind"] == "expense":
                on(t["day"] if t["acc"] in (bank, cash) else leaves(t["day"]) if t["acc"] == card else FAR, -t["amount"])
        for g in life.auto_goals({bank, cash}):  # GUIDE: automatic saving for goals, until they're reached
            gid = next(i for i, x in life.goals.items() if x is g)
            left, m = max(0, g["target"] - life.saved(gid)), plus_months(today.replace(day=1), 1)
            while m <= end and left > 0:
                on(m, -min(left, g["auto"]))
                left, m = left - min(left, g["auto"]), plus_months(m, 1)
        # what's marked for goals isn't there to live on
        base, low, line = life.bal(bank) + life.bal(cash) - max(0, life.aside(bank)) - max(0, life.aside(cash)), None, {}
        for n in range((end - today).days + 1):
            base += events.get(today + timedelta(days=n), 0)
            left = line[today + timedelta(days=n)] = base - (daily * (n + 1) - credit)
            low = left if low is None else min(low, left)
        # GUIDE, look ahead: with a plan, the line is this same living money, day by day
        drawn = {d["date"]: d["mid"] for d in forecast.look(me, 3)["days"]}
        assert all(drawn[d] == n for d, n in line.items() if d in drawn), life.why("look ahead with the plan")
        assert (v["daily"], v["today_left"], v["free"]) == (daily, daily - spent, low), life.why("the plan")
        own = life.counted({pocket}, {pocket})
        assert s["own"]["amount"] == own and s["amount"] == max(0, own + max(0, low)), life.why("free to spend with the plan")

    for n in range(days):
        if n == 60:
            plan["late"] = {0: 2, 2: 4, 4: 0}[plan["late"]]
            save_plan()
            life.check(also)
        if life.today == plan["until"] + timedelta(days=r.randint(0, 3)):
            id_ = T.save(me, {"kind": "income", "amount": "2500", "account_id": bank, "payee": "scholarship"})
            life.book(id_, "income", life.today, bank, 250000, payee="scholarship")
            plan["until"] = life.today + timedelta(days=120)
            save_plan()
            life.check(also)
        for _ in everyday_mess(life, r, (bank, bank, cash, pocket) + ((card,) if card else ()), (150, 1500), (5000, 20000)):
            life.check(also)
        for _ in goal_mess(life, r, (bank, pocket), wants):
            life.check(also)
        if r.random() < .03 and life.bal(bank) > 10000:
            life.move(bank, pocket, r.randint(1000, 5000))
            life.check(also)
        if card and r.random() < .05:
            life.pay_card_by_hand(card)
            life.check(also)
        for p in life.open_pays(life.today + timedelta(days=40)):
            key = (p["sid"], p["iso"])
            if key not in when:
                when[key] = p["due"] + timedelta(days=r.choice((-30, -20, -6, -2, 0, 0, 0, 1, 3)) if p["kind"] == "installment"
                                                 else r.randint(-6, 0) if p["kind"] == "card" else r.randint(-5, 4))
            if when[key] > life.today:
                continue
            if not life.occ(p):  # too far ahead to be on the list yet: there's no paw for it, so it's paid when it's there
                continue
            if p["paid"] and p["kind"] == "installment":
                life.pay(p, life.left(p), part=True)
            elif p["kind"] == "installment" and r.random() < .15:
                life.pay_off(p["sid"])
            elif p["kind"] in ("income", "bill", "subscription") and r.random() < .3:
                life.typed(p)
            elif p["kind"] == "installment" and r.random() < .25 and life.left(p) > 1000:
                life.pay(p, life.left(p) // 3, part=True)
                when[key] = life.today + timedelta(days=r.randint(1, 5))
            else:
                life.pay(p)
                if r.random() < .05 and p["kind"] != "card":
                    life.check(also)
                    life.undo(p)
                    when[key] = life.today + timedelta(days=r.randint(0, 3))
            life.check(also)
        if n in (30, 90, 150):
            life.installment(f"thing {n}", r.randint(2000, 9000), r.choice((2, 3, 4)), r.choice((bank, pocket) + ((card,) if card else ())),
                             life.today + timedelta(days=r.randint(3, 25)))
            life.check(also)
        life.next_day()
        life.check(also)


@pytest.mark.parametrize("seed", [1, 2])
def test_a_salary_with_a_card_bills_and_installments(conn, today, seed):
    life = Life(conn, today, date(2027, 1, 4) + timedelta(days=seed * 9), seed)
    salary_life(life, 200)
    assert life.n_tx >= 300


@pytest.mark.parametrize("seed, with_card", [(1, False), (2, False), (3, True), (4, True)])
def test_money_that_has_to_last_with_a_pocket(conn, today, seed, with_card):
    life = Life(conn, today, date(2026, 12, 1) + timedelta(days=seed * 11), seed)
    lasting_life(life, 240, with_card)
    assert life.n_tx >= 300
