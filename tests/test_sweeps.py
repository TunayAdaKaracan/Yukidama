"""Regression tests for the bugs found so far. One test per bug, named after it."""
from app import transactions as T
from app import wallets as W

from .conftest import account


def test_bug_1_a_balance_check_isnt_moved_to_another_account(me):
    cash = account(me, "cash", "cash", "50")
    W.check_balance(me, me.bank, "900")  # the bank says 900: a −100 balance check
    check = me.value("SELECT id FROM tx WHERE user_id = :me AND kind = 'adjustment'")
    assert T.bulk(me, [check], "account", {"account_id": cash}) == 0
    assert (W.balance(me, me.bank), W.balance(me, cash)) == (90000, 5000)


def test_bug_2_deleting_a_category_keeps_its_rules(me):
    from app import categories as C
    from app import rules
    coffee, food = C.save(me, None, {"name": "coffee"}), C.save(me, None, {"name": "food"})
    tidy = rules.save(me, {"text": "lidl", "category_id": coffee, "rename": "Lidl"})
    bar = rules.save(me, {"text": "bar", "category_id": coffee})
    C.delete(me, coffee, food)  # its entries move to food: so do its rules
    got = lambda: {r["text"]: (r["category_id"], r["rename"]) for r in me.rows("SELECT * FROM rule WHERE user_id = :me")}
    assert got() == {"lidl": (food, "Lidl"), "bar": (food, "")}
    C.delete(me, food)  # its entries get no category: a rule that still renames stays, one with nothing left to do goes
    assert got() == {"lidl": (None, "Lidl")} and tidy and bar


def test_bug_3_an_account_with_pockets_stays_one_that_can_hold_them(me):
    import pytest
    from app.errors import Problem
    W.create(me, {"name": "fun", "kind": "bank", "is_everyday": "1", "in_net_worth": "1", "purpose": "own", "part_of": str(me.bank),
                  "opening_balance": "100", "opening_date": "2026-01-01"})
    for kind in ("credit_card", "asset"):
        with pytest.raises(Problem):
            W.update(me, me.bank, {"name": "bank", "kind": kind, "opening_balance": "0", "opening_date": "2026-01-01", "in_net_worth": "1"})
    assert me.one("account", me.bank)["kind"] == "bank"
    W.update(me, me.bank, {"name": "savings now", "kind": "savings", "opening_balance": "1000", "opening_date": "2026-01-01", "in_net_worth": "1"})


def test_bug_4_a_payment_from_before_a_plan_doesnt_come_back_as_a_bill(me, today):
    """A bank file's row from before the plan is kept as its history. Undoing the import, or trashing that row, must
    not leave an unpaid payment behind: the plan never asked for it."""
    from app import importer, installments, safe
    from app import schedules as S
    from .test_inout import editor
    today("2026-12-22")
    lamp = installments.create(me, {"name": "lamp", "amount": "165", "count": "3", "number": "2", "next_date": "2027-01-12", "account_id": me.bank})
    owed = lambda: [o["due_on"] for o in S.month(me, me.period())["all"] if o["status"] == "due" and o["schedule_id"] == lamp]
    for undo in (lambda id_, t: importer.undo(me, id_), lambda id_, t: T.trash(me, t)):
        id_, rows = editor(me, "date;what;amount\n2026-12-12;PAGA IN 3 RATE;-55,00\n")
        importer.edit_row(me, id_, 1, {"use": f"plan:{lamp}"})
        importer.finish(me, id_, [r["i"] for r in rows().values() if r["on"]])
        free = safe.safe_to_spend(me)["amount"]
        undo(id_, me.value("SELECT max(id) FROM tx WHERE user_id = :me AND import_id = :b", {"b": id_}))
        assert owed() == [] and safe.safe_to_spend(me)["amount"] == free + 5500  # only the money comes back
    T.trash(me, me.value("SELECT max(id) FROM tx WHERE user_id = :me", {}), gone=False)  # and back from the trash: paid again
    assert me.value("SELECT status FROM occurrence WHERE user_id = :me AND schedule_id = :s AND original_due = '2026-12-12'", {"s": lamp}) == "paid"


def test_bug_4_rows_imports_made_before_get_the_history_mark(tmp_path):
    import shutil
    from app import db
    old = tmp_path / "old"
    old.mkdir()
    for f in sorted(db.MIGRATIONS_DIR.glob("*.sql")):
        if f.stem < "012":
            shutil.copy(f, old)
    conn = db.connect(tmp_path / "x.db")
    real = db.MIGRATIONS_DIR
    try:
        db.MIGRATIONS_DIR = old
        db.migrate(conn)
        conn.executescript("""INSERT INTO user(id, username, password_hash) VALUES (1, 'a', 'x');
          INSERT INTO account(id, user_id, name, kind, currency, opening_date) VALUES (1, 1, 'b', 'bank', 'EUR', '2026-01-01');
          INSERT INTO import_batch(id, user_id, account_id, name) VALUES (1, 1, 1, 'f');
          INSERT INTO schedule(id, user_id, kind, name, account_id, unit, anchor_date, from_date) VALUES (1, 1, 'installment', 'lamp', 1, 'month', '2027-01-12', '2027-01-12');
          INSERT INTO occurrence(id, user_id, schedule_id, original_due, due_on, amount, status) VALUES
            (1, 1, 1, '2026-12-12', '2026-12-12', 5500, 'paid'),  -- the bank file's, from before the plan
            (2, 1, 1, '2026-11-30', '2026-11-30', 5500, 'paid'),  -- before too, but paid by hand
            (3, 1, 1, '2027-01-12', '2027-01-12', 5500, 'paid'),  -- the plan's own
            (4, 1, 1, '2026-10-12', '2026-10-12', 5500, 'due');  -- the bank file's, its import undone: a bill nobody asked for
          INSERT INTO tx(user_id, kind, date, account_id, amount, occurrence_id, import_id) VALUES (1, 'expense', '2026-12-12', 1, 5500, 1, 1), (1, 'expense', '2027-01-12', 1, 5500, 3, 1);
          INSERT INTO tx(user_id, kind, date, account_id, amount, occurrence_id, import_id, deleted_at) VALUES (1, 'expense', '2026-10-12', 1, 5500, 4, 1, '2026-12-01');
          INSERT INTO tx(user_id, kind, date, account_id, amount, occurrence_id) VALUES (1, 'expense', '2026-11-30', 1, 5500, 2);""")
        db.MIGRATIONS_DIR = real
        db.migrate(conn)
        assert [tuple(r) for r in conn.execute("SELECT history, status FROM occurrence ORDER BY id")] == [(1, "paid"), (0, "paid"), (0, "paid"), (1, "skipped")]
    finally:
        db.MIGRATIONS_DIR = real
        conn.close()


def test_bug_5_a_rate_that_is_needed_cant_be_cleared_without_an_official_one(conn, today, monkeypatch):
    """Clearing a typed rate goes back to the official one. Without one, every page that shows that account's money
    failed and sent the person to the home page, which failed the same way: no way back in, not even to settings."""
    import pytest
    from app import rates
    from app.errors import Problem
    from .conftest import Browser, new_user, with_bank
    monkeypatch.setattr(rates, "_get", lambda name: (_ for _ in ()).throw(OSError("no network in tests")))
    conn.execute("DELETE FROM fx_rate")
    today("2026-03-15")
    uid, name = new_user(conn)
    me = with_bank(conn, uid)
    rates.set_mine(me, "USD", "0,9")
    rates.set_mine(me, "GBP", "1,2")
    W.create(me, {"name": "dollars", "kind": "bank", "currency": "USD", "opening_balance": "100", "opening_date": "2026-01-01", "in_net_worth": "1"})
    with pytest.raises(Problem):
        rates.set_mine(me, "USD", "")
    rates.set_mine(me, "GBP", "")  # nothing uses pounds: fine
    assert Browser(name).get("/").status_code == 200
    conn.execute("INSERT INTO fx_rate VALUES ('USD', '2026-01-01', 1.25)")
    rates.set_mine(me, "USD", "")  # there's an official one now
    assert W.balance(me, max(a["id"] for a in W.list_accounts(me))) == 8000


def test_bug_6_a_backup_isnt_taken_in_when_its_currency_has_no_rate(conn, today, monkeypatch):
    """Taking in a file with a dollar account on a server without rates locked the person out the same way as bug 5.
    Now the rates are looked up first, and without them nothing is taken in."""
    import io
    import zipfile
    from app import exporter, rates
    from .conftest import Browser, new_user, with_bank
    today("2026-03-15")
    conn.execute("INSERT OR REPLACE INTO fx_rate VALUES ('USD', '2026-01-01', 1.25)")
    me = with_bank(conn, new_user(conn)[0])
    W.create(me, {"name": "dollars", "kind": "bank", "currency": "USD", "opening_balance": "100", "opening_date": "2026-01-01", "in_net_worth": "1"})
    buf = io.BytesIO()
    exporter.write_zip(me, buf)
    conn.execute("DELETE FROM fx_rate")
    uid, name = new_user(conn)
    b = Browser(name)
    bring = lambda: b.post("/bring", data={"csrf": b.csrf}, files={"file": ("all.zip", buf.getvalue(), "application/zip")})  # noqa: E731
    accounts = lambda: conn.execute("SELECT count(*) FROM account WHERE user_id = ?", (uid,)).fetchone()[0]  # noqa: E731

    monkeypatch.setattr(rates, "_get", lambda name: (_ for _ in ()).throw(OSError("no network in tests")))
    assert bring().status_code == 303 and accounts() == 0  # nothing kept
    assert b.get("/").status_code == 200

    def bank(name):  # the bank's file, with one rate in it
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as z:
            z.writestr("eurofxref-hist.csv", "Date,USD,\n2026-03-13,1.1,\n")
        return out.getvalue()
    monkeypatch.setattr(rates, "_get", bank)
    assert bring().status_code == 303 and accounts() == 2  # looked up, then taken in
    assert b.get("/").status_code == 200


def test_bug_7_moving_a_bill_this_month_doesnt_count_it_twice(me, today):
    """Rent due on the 10th, still unpaid on the 15th; the person says it's really on the 12th (or the 20th): one rent
    in March, not two. Moved to April instead, March's is still owed."""
    from app import schedules as S
    today("2026-03-15")
    form = {"kind": "bill", "name": "rent", "amount": "500", "account_id": me.bank, "every_n": "1", "unit": "month"}
    march = lambda id_: [(o["due_on"], o["status"]) for o in S.month(me, me.period())["all"] if o["schedule_id"] == id_]  # noqa: E731
    for day in ("2026-03-12", "2026-03-20"):
        rent = S.create(me, {**form, "next_date": "2026-03-10"})
        S.update(me, rent, {**form, "next_date": day})
        assert march(rent) == [(day, "due")]
    rent = S.create(me, {**form, "next_date": "2026-03-10"})
    S.update(me, rent, {**form, "next_date": "2026-04-20"})
    assert march(rent) == [("2026-03-10", "due")]
    paid = S.create(me, {**form, "next_date": "2026-03-10"})  # paid already: that stays, of course
    S.pay(me, me.value("SELECT id FROM occurrence WHERE user_id = :me AND schedule_id = :s", {"s": paid}))
    S.update(me, paid, {**form, "next_date": "2026-04-12"})
    assert march(paid) == [("2026-03-10", "paid")]


def test_bug_8_trashing_a_yearly_costs_purchase_puts_its_date_back(me):
    """Insurance due 1 April, paid with what was saved: the date moves on to next year. That payment trashed (a mistake),
    the money is back, and so is this year's date; restored, it's next year's again. Twice in the trash changes nothing."""
    from app import goals
    g = goals.save(me, {"name": "insurance", "kind": "yearly", "target": "300", "account_id": me.bank, "target_date": "2026-04-01"})
    goals._add(me, g, 30000, me.today)
    show = lambda: (goals.one(me, g)["saved"], goals.one(me, g)["target_date"], goals.one(me, g)["status"])  # noqa: E731
    t = goals.use(me, g, 30000)
    assert show() == (0, "2027-04-01", "active")
    T.trash(me, t)
    T.trash(me, t)
    assert show() == (30000, "2026-04-01", "active")
    T.trash(me, t, gone=False)
    assert show() == (0, "2027-04-01", "active")


def test_bug_9_a_plan_added_partway_through_knows_its_total(me):
    """369,29 in three (123,10 + 123,10 + 123,09), added at payment 2 or 3: still 369,29 in all, not a cent or two less."""
    from app import installments as I
    for n in ("1", "2", "3"):
        f = {"name": "lamp", "amount": "369,29", "count": "3", "number": n, "next_date": "2026-04-01", "account_id": me.bank, "price": "369,29"}
        d = I.describe(me, I.one(me, I.create(me, f)))
        assert (d["total"], d["extra"]) == (36929, 0)


def test_bug_10_search_follows_renamed_and_merged_categories_and_tags(me):
    """The search box finds transactions by category and tag names, from an index that only changed when the
    transaction did: a renamed category was found by its old name only, merged ones by neither."""
    from app import categories as C
    from .conftest import spend
    food, groceries = C.save(me, None, {"name": "food"}), C.save(me, None, {"name": "groceries"})
    t = spend(me, "20", category=food)
    T.bulk(me, [t], "tag", {"tags": "trip"})
    find = lambda q: len(T.search(me, T.Filter.read(me, {"q": q, "all": "1"}))[0])  # noqa: E731
    assert (find("food"), find("trip")) == (1, 1)
    C.save(me, food, {"name": "meals"})
    assert (find("meals"), find("food")) == (1, 0)
    C.delete(me, food, groceries)
    assert (find("groceries"), find("meals")) == (1, 0)
    C.delete(me, groceries)
    assert find("groceries") == 0
    tag = me.value("SELECT id FROM tag WHERE user_id = :me AND name = 'trip'")
    C.save_tag(me, tag, "holiday", "ice")
    assert (find("holiday"), find("trip")) == (1, 0)
    C.delete_tag(me, tag)
    assert find("holiday") == 0


def test_bug_11_a_bought_goal_opened_again_doesnt_keep_the_spent_money(me):
    """Saved 300, bought it, then "open it again": the 300 is spent, so it isn't set aside any more (free to spend stays).
    If the purchase goes to the trash after all, the money is back in the goal."""
    from app import goals, safe
    g = goals.save(me, {"name": "bike", "target": "300", "account_id": me.bank})
    goals.put(me, g, 30000)
    t = goals.use(me, g, 30000)
    free = safe.safe_to_spend(me)["amount"]
    goals.archive(me, g, False)
    assert (goals.one(me, g)["status"], goals.one(me, g)["saved"], safe.safe_to_spend(me)["amount"]) == ("active", 0, free)
    T.trash(me, t)
    assert (goals.one(me, g)["status"], goals.one(me, g)["saved"]) == ("active", 30000)
    T.trash(me, t, gone=False)
    assert (goals.one(me, g)["status"], goals.one(me, g)["saved"]) == ("active", 0)


def test_bug_14_a_long_cell_in_a_bank_file_is_read_at_once():
    """The pattern that tells numbers took time growing with the square of a cell's length (a cube, with brackets):
    a 6 MB file of long cells kept the server busy for hours. Same answers, and quick."""
    import time
    from app import importer as I
    for cell in ("1 " * 60_000 + "x", "1" * 120_000 + "x", "(" + " " * 60_000 + "1" + " " * 60_000 + "x"):
        t = time.perf_counter()
        assert I.number(cell, True, 2) is None and not I.comma_decimals([cell])
        assert time.perf_counter() - t < 0.5
    same = {"12,50": 1250, "-12,50": -1250, "(12,50)": -1250, "12,50-": -1250, "1.234,50": 123450, "+ 3": 300, " 7 ": 700, "1 234,5": 123450,
            "−4,00": -400, "€ 9,99": 999, "x": None, "-": None, "(": None, "": None, "1,2,3": None, "12)": 1200}
    assert {c: I.number(c, True, 2) for c in same} == same


def test_bug_15_the_net_worth_chart_agrees_with_the_accounts_page(me):
    """An installment payment ticked off, then its amount set to what the bank really took (a little less): it's paid,
    the plan says so and the accounts page too, but the net-worth chart still counted the difference as owed."""
    from app import installments as I
    from app import reports
    from app import schedules as S
    plan = I.create(me, {"name": "phone", "amount": "100", "count": "3", "next_date": "2026-03-10", "account_id": me.bank})
    occ = me.value("SELECT min(id) FROM occurrence WHERE user_id = :me AND schedule_id = :s", {"s": plan})
    t = S.pay(me, occ)
    T.save(me, {"kind": "expense", "amount": "30", "date": "2026-03-10", "account_id": me.bank, "payee": "phone"}, t)
    page = W.net_worth(W.list_accounts(me), I.debt(I.list_plans(me)))
    assert (me.one("occurrence", occ)["status"], page) == ("paid", 90334)
    assert reports.worth(me, [me.period()])[-1]["net"] == page


def test_bug_16_tags_past_the_twentieth_are_not_made(me):
    """At most 20 tags go on one entry, but every tag typed was made first: the rest were left in the tag list,
    and one big form could fill it with hundreds of thousands."""
    from app import categories as C
    C.tag_ids(me, "t0")
    got = C.tag_ids(me, ", ".join(f"t{i}" for i in range(25)) + ", t0")
    assert len(got) == 20 and me.value("SELECT count(*) FROM tag WHERE user_id = :me") == 20


def test_decision_5_only_an_empty_account_can_be_put_away(me):
    """Money in a put-away account counted in the net-worth chart but not on the accounts page. Decided: an account has to be
    empty to be put away, today and with its entries for later days."""
    import pytest
    from app.errors import Problem
    from .conftest import spend
    cash = account(me, "cash", "cash", "70")
    with pytest.raises(Problem, match="70,00"):
        W.archive(me, cash, True)
    card = account(me, "card", "credit_card", "0")
    spend(me, "20", "2026-03-10", account=card)
    with pytest.raises(Problem, match="owes 20,00"):
        W.archive(me, card, True)
    T.save(me, {"kind": "transfer", "amount": "20", "date": "2026-03-15", "account_id": me.bank, "to_account_id": card})
    W.archive(me, card, True)
    W.check_balance(me, cash, "0")
    T.save(me, {"kind": "expense", "amount": "5", "date": "2026-04-01", "account_id": cash})  # a later day
    with pytest.raises(Problem, match="later days"):
        W.archive(me, cash, True)
    T.trash(me, me.value("SELECT max(id) FROM tx WHERE user_id = :me"))
    W.archive(me, cash, True)
    assert {a["id"] for a in W.list_accounts(me)} == {me.bank}
