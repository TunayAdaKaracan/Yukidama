"""Other currencies, bank files, rules, receipts, exports and the API."""
import io
import json
import re
import zipfile
from types import SimpleNamespace

import pytest

from app import exporter, importer, rates, receipts, rules, scope, wallets
from app import schedules as S
from app import transactions as T
from app.errors import Problem
from app.scope import Missing

from .conftest import Browser, account, new_user, spend, with_bank


@pytest.fixture(autouse=True)
def fixed_rates(conn, monkeypatch):
    """1 € = 1,25 $ (1,00 $ from 12 March) = 160 ¥. Nothing here may ask the real bank."""
    monkeypatch.setattr(rates, "_get", lambda name: (_ for _ in ()).throw(OSError("no network in tests")))
    conn.execute("DELETE FROM fx_rate")
    conn.executemany("INSERT INTO fx_rate VALUES (?,?,?)", [("USD", "2026-01-01", 1.25), ("USD", "2026-03-12", 1.0), ("JPY", "2026-01-01", 160)])


def dollars(me, amount="100", **more):
    return wallets.create(me, {"name": "dollars", "kind": "bank", "currency": "USD", "opening_balance": amount, "opening_date": "2026-01-01", "in_net_worth": "1", **more})


def cat(me, name, kind="expense"):
    from app import categories
    return categories.save(me, None, {"name": name, "kind": kind})


# ---------------------------------------------------------------- currencies
def test_spending_in_another_currency(me):
    usd = dollars(me)
    id_ = spend(me, "10", "2026-03-10", account=usd)
    t = T.get(me, id_)
    assert (t["amount"], t["from_amount"], t["splits"][0]["amount"]) == (800, 1000, 800)  # 10 $ = 8 € that day
    assert wallets.own_balance(me, usd) == 9000 and wallets.balance(me, usd) == 9000  # 90 $, worth 90 € at today's rate
    assert T.month_totals(me, me.period())["spent"] == 800
    # changing the note keeps what it cost; doubling it doubles it; another day takes that day's rate
    form = {"kind": "expense", "amount": "10", "base_amount": "8,00", "date": "2026-03-10", "account_id": usd}
    T.save(me, {**form, "note": "x"}, id_)
    assert T.get(me, id_)["amount"] == 800
    T.save(me, {**form, "amount": "20"}, id_)
    assert T.get(me, id_)["amount"] == 1600
    T.save(me, {**form, "amount": "20", "base_amount": "15,55"}, id_)
    assert T.get(me, id_)["amount"] == 1555  # typed wins
    T.save(me, {**form, "amount": "20", "base_amount": "15,55", "date": "2026-03-14"}, id_)
    assert T.get(me, id_)["amount"] == 2000
    T.save(me, {**form, "account_id": me.bank}, id_)
    assert T.get(me, id_)["from_amount"] is None and T.get(me, id_)["amount"] == 1000 and wallets.own_balance(me, usd) == 10000


def test_parts_add_up_in_both_currencies(me):
    usd = dollars(me)
    form = scope_form(kind="expense", amount="10", date="2026-03-10", account_id=str(usd), base_amount="9,99",
                      split_category=["", "", ""], split_amount=["3,33", "3,33", "3,34"], split_note=["", "", ""])
    t = T.get(me, T.save(me, form))
    assert sum(s["amount"] for s in t["splits"]) == t["amount"] == 999 and sum(s["from_amount"] for s in t["splits"]) == 1000
    assert T.share([1, 1, 1], 100) == [33, 34, 33] and sum(T.share([7, 5, 3], -1001)) == -1001


def scope_form(**values):
    from starlette.datastructures import FormData
    return FormData([(k, x) for k, v in values.items() for x in (v if isinstance(v, list) else [v])])


def test_transfers_between_currencies(me):
    usd, yen = dollars(me), wallets.create(me, {"name": "yen", "kind": "cash", "currency": "JPY", "opening_balance": "1000", "opening_date": "2026-01-01", "in_net_worth": "1"})
    move = lambda **f: T.get(me, T.save(me, {"kind": "transfer", "date": "2026-03-10", **f}))
    t = move(amount="50", account_id=me.bank, to_account_id=usd, to_amount="60")
    assert (t["amount"], t["from_amount"], t["to_amount"]) == (5000, None, 6000)
    t = move(amount="60", account_id=usd, to_account_id=me.bank, to_amount="47,50")
    assert (t["amount"], t["from_amount"], t["to_amount"]) == (4750, 6000, 4750)  # what arrived is what it was worth
    t = move(amount="12,50", account_id=usd, to_account_id=yen)
    assert (t["amount"], t["from_amount"], t["to_amount"]) == (1000, 1250, 1600)
    assert wallets.own_balance(me, yen) == 2600 and wallets.own_balance(me, usd) == 8750
    assert wallets.balance(me, me.bank) == 100000 - 5000 + 4750
    assert T.month_totals(me, me.period())["spent"] == 0


def test_checks_bulk_and_net_worth_with_currencies(me):
    usd = dollars(me)
    assert wallets.check_balance(me, usd, "90") == -1000
    assert wallets.own_balance(me, usd) == 9000 and wallets.net_worth(wallets.list_accounts(me)) == 100000 + 9000
    a = spend(me, "8")
    T.bulk(me, [a], "account", {"account_id": usd})
    assert T.get(me, a)["from_amount"] == 1000 and T.get(me, a)["amount"] == 800 and wallets.own_balance(me, usd) == 8000
    T.bulk(me, [a], "account", {"account_id": me.bank})
    assert T.get(me, a)["from_amount"] is None and T.get(me, a)["splits"][0]["from_amount"] is None and wallets.own_balance(me, usd) == 9000


def test_a_subscription_in_dollars(me, conn):
    usd = dollars(me)
    rule = {"kind": "subscription", "name": "cloud", "amount": "10", "currency": "USD", "unit": "month", "next_date": "2026-03-20", "account_id": me.bank}
    id_ = S.create(me, rule)
    due = lambda: me.row("SELECT * FROM occurrence WHERE user_id = :me AND schedule_id = :s AND status = 'due' ORDER BY due_on", {"s": id_})
    assert due()["amount"] == 1000
    conn.execute("INSERT INTO fx_rate VALUES ('USD', '2026-03-14', 2.0)")
    me._rates.clear()
    conn.execute("UPDATE user SET synced_on = NULL WHERE id = ?", (me.uid,))
    S.sync(me)
    assert due()["amount"] == 500  # it follows the rate
    S.pay(me, due()["id"], account_id=usd)
    t = me.row("SELECT * FROM tx WHERE user_id = :me ORDER BY id DESC LIMIT 1")
    assert (t["amount"], t["from_amount"]) == (500, 1000)
    d = S.describe(me, S.rule(me, id_))
    assert d["own"] == 1000 and d["amount"] == 500
    S.update(me, id_, {**rule, "amount": "7", "currency": "EUR", "next_date": "2026-04-20"})
    assert S.own_prices(me, id_)[1] is None and due()["amount"] == 700


def test_rates_by_hand_and_missing_ones(me, conn):
    with pytest.raises(Problem, match="CHF"):
        rates.ready(me, "CHF")
    rates.ready(me, "CHF", "1,1")
    assert me.convert(1000, "CHF") == 1100
    rates.set_mine(me, "USD", "0.5")
    assert me.convert(1000, "USD") == 500
    rates.set_mine(me, "USD", "")
    assert me.convert(1000, "USD") == 1000
    for bad in ("x", "-1", "0", "nan", "inf"):
        with pytest.raises(Problem):
            rates.set_mine(me, "USD", bad)
    xml = b"<a xmlns='x'><Cube><Cube time='2026-03-13'><Cube currency='USD' rate='1.1'/><Cube currency='XXX' rate='2'/></Cube></Cube></a>"
    assert rates.read_xml(xml) == [("USD", "2026-03-13", 1.1)]
    assert rates.read_csv("Date,USD,TRY,\n2026-03-13,1.1,N/A,\n2001-01-01,1,1,\n") == [("USD", "2026-03-13", 1.1)]
    with pytest.raises(ValueError):
        rates.read_xml(b"<!DOCTYPE a [<!ENTITY b 'c'>]><a/>")


def test_a_foreign_card_has_no_bill(me):
    from app import cards
    id_ = wallets.create(me, {"name": "us card", "kind": "credit_card", "currency": "USD", "in_net_worth": "1"})
    with pytest.raises(Problem, match="another currency"):
        cards.configure(me, id_, {"statement_day": "5", "due_day": "20", "pay_from": me.bank})


def test_goals_use_the_main_currency_with_a_foreign_account(me):
    from app import goals
    usd = dollars(me, "1000")
    g = goals.save(me, {"name": "trip", "target": "300", "account_id": usd})
    goals.put(me, g, 8000)
    goals.use(me, g, 5000)
    t = me.row("SELECT * FROM tx WHERE user_id = :me ORDER BY id DESC LIMIT 1")
    assert (t["amount"], t["from_amount"]) == (5000, 5000)


# ---------------------------------------------------------------- bank files
IT = "Estratto conto;;;\r\nData;Descrizione;Importo;Saldo\r\n03/03/2026;PAGAMENTO ESSELUNGA MILANO;-1.045,20;100,00\r\n04/03/2026;STIPENDIO;2.000,00;200,00\r\n05/03/2026;BAR CENTRALE;-3,50;3,00\r\n05/03/2026;BAR CENTRALE;-3,50;3,00\r\n"
TR = "Tarih;Açıklama;Borç;Alacak\n14.03.2026;ŞOK MARKET İSTANBUL;150,75;\n15.03.2026;MAAŞ ÖDEMESİ;;10.000,00\n"
US = '"Date","Description","Amount"\n"03/14/2026","COFFEE, INC","-4.50"\n"03/02/2026","REFUND","1,200.00"\n'


@pytest.mark.parametrize("raw, want", [
    (IT.encode("cp1252"), [("2026-03-03", -104520), ("2026-03-04", 200000), ("2026-03-05", -350), ("2026-03-05", -350)]),
    (TR.encode("cp1254"), [("2026-03-14", -15075), ("2026-03-15", 1000000)]),
    (TR.encode("utf-16"), [("2026-03-14", -15075), ("2026-03-15", 1000000)]),
    (US.encode("utf-8-sig"), [("2026-03-14", -450), ("2026-03-02", 120000)]),
    (b"2026-03-01,shop,-5\n2026-03-02,shop two,-6.25\n", [("2026-03-01", -500), ("2026-03-02", -625)]),
])
def test_reading_files_from_different_banks(raw, want):
    data = importer.table(importer.text_of(raw))
    rows = importer.rows_of(data, importer.guess(data), 2)
    assert [(r["day"].isoformat() if r["day"] else None, r["amount"]) for r in rows if not r["bad"]] == want
    assert all(r["text"] for r in rows if not r["bad"])


def test_turkish_names_survive():
    data = importer.table(importer.text_of(TR.encode("cp1254")))
    assert importer.rows_of(data, importer.guess(data), 2)[0]["text"] == "ŞOK MARKET İSTANBUL"


@pytest.mark.parametrize("cell, comma, want", [("1.234,50", True, 123450), ("1,234.50", False, 123450), ("(12.00)", False, -1200), ("12,00-", True, -1200), ("−5", False, -500),
                                               ("+5 €", True, 500), ("1'000.5", False, 100050), ("abc", False, None), ("", True, None), ("9" * 30, True, None), ("12,3,4.5.6", True, None)])
def test_numbers(cell, comma, want):
    assert importer.number(cell, comma, 2) == want


@pytest.mark.parametrize("cells, comma", [
    (["-25.000", "45.000"], True), (["-25,000", "45,000"], False), (["1.250.000"], True), (["1,250,000"], False), (["25.000 TL", "-500"], True),
    (["25.000", "12.50"], False), (["25,000", "12,50"], True),  # one amount with cents is enough for the whole file
    (["0.500", "25.000"], False), (["1234,500"], True),  # these cant be thousands
    (["-5", "20"], False), ([], False)])
def test_which_sign_is_for_the_cents(cells, comma):
    assert importer.comma_decimals(cells) is comma


def test_a_file_with_only_whole_thousands(me):
    before = wallets.balance(me, me.bank)
    bring(me, "Tarih;Açıklama;Tutar\n10.03.2026;KİRA;-25.000\n11.03.2026;MAAŞ;45.000\n12.03.2026;ARABA;-1.250.000\n")
    assert wallets.balance(me, me.bank) == before - 2_500_000 + 4_500_000 - 125_000_000
    data = importer.table("Date,Description,Amount\n2026-03-10,RENT,\"-25,000\"\n2026-03-11,PAY,\"45,000\"\n")
    assert [r["amount"] for r in importer.rows_of(data, importer.guess(data), 2)] == [-2_500_000, 4_500_000]


def read(text, **corrected):
    data = importer.table(text)
    return [(r["day"].isoformat() if r["day"] else None, r["amount"], r["bad"]) for r in importer.rows_of(data, {**importer.guess(data), **corrected}, 2)]


@pytest.mark.parametrize("one, two", [
    ("1 Aralık 2026", "13 Şubat 2026"), ("01-ARA-2026", "13-ŞUB-26"), ("1 Aralık 2026 14:22", "13 Şubat 2026 09:05:10"), ("01/12/2026-14:22:10", "13/02/2026-09:05:10"),
    ("Dec 1, 2026", "February 13, 2026"), ("1 dicembre 2026", "13 feb 2026"), ("1. Dezember 2026", "13. Februar 2026"), ("1 déc. 2026", "13 févr. 2026"),
    ("1 de diciembre de 2026", "13 de febrero de 2026")])
def test_dates_with_month_names_and_times(one, two):
    file = f"Tarih;Açıklama;Tutar\n{one};MİGROS;-50,00\n{two};MAAŞ;10,00\n"
    want = [("2026-12-01", -5000, ""), ("2026-02-13", 1000, "")]
    assert read(file) == want
    assert read(file, order="dmy") == want  # picking day first by hand works too


def test_two_ways_of_writing_dates_in_one_file():
    assert read("Tarih;Açıklama;Tutar\n1 Aralık 2026;MİGROS;-50,00\n2 Aralık 2026;MAAŞ;10,00\n03/12/2026-14:22:10;KİRA;-20,00\n") == [
        ("2026-12-01", -5000, ""), ("2026-12-02", 1000, ""), ("2026-12-03", -2000, "")]


def test_month_names_dont_get_in_the_way():
    # numbers are the dates here, the month names are just text
    assert read("Dönem;1 Aralık 2026;;\nTarih;Açıklama;Tutar;Bakiye\n03.12.2026;1 Aralık 2026;-50,00;5,00\n04.12.2026;2 Aralık 2026;-20,00;5,00\n") == [
        ("2026-12-03", -5000, ""), ("2026-12-04", -2000, "")]
    assert read("Tarih;Açıklama;Tutar\n1 Aralık 2026;5 MART 2026 KİRA;-50,00\n31 Şubat 2026;OCAK;-20,00\n") == [("2026-12-01", -5000, ""), (None, -2000, "no date")]


@pytest.mark.parametrize("name, out, in_", [("Borç/Alacak", "B", "A"), ("B/A", "(B)", "(A)"), ("İşlem", "Borç", "Alacak"), ("D/C", "D", "C"), ("Type", "DEBIT", "CREDIT"),
                                            ("Type", "Dr.", "Cr."), ("Soll/Haben", "S", "H"), ("Segno", "Dare", "Avere"), ("+/-", "-", "+")])
def test_a_column_that_says_in_or_out(name, out, in_):
    assert read(f"Tarih;Açıklama;Tutar;{name}\n01.12.2026;MİGROS;50,00;{out}\n02.12.2026;MAAŞ;10,00;{in_}\n") == [("2026-12-01", -5000, ""), ("2026-12-02", 1000, "")]


def test_a_column_that_only_looks_like_in_or_out():
    # the amounts have their own minus, so that one counts
    assert [n for _, n, _ in read("Tarih;Açıklama;Tutar;B/A\n01.12.2026;İADE;50,00;B\n02.12.2026;MAAŞ;-10,00;A\n")] == [5000, -1000]
    # one letter the whole way down can be anything
    assert [n for _, n, _ in read("Tarih;Açıklama;Tutar;Şube\n01.12.2026;MİGROS;50,00;B\n02.12.2026;MAAŞ;10,00;B\n")] == [5000, 1000]
    # but not if the column or the word says what it is
    assert [n for _, n, _ in read("Tarih;Açıklama;Tutar;Borç/Alacak\n01.12.2026;MİGROS;50,00;B\n")] == [-5000]
    assert [n for _, n, _ in read("Date;Description;Amount;Type\n2026-12-01;SHOP;50.00;Debit\n")] == [-5000]


def test_a_row_without_a_date_still_shows_the_right_sign():
    assert read("Tarih;Açıklama;Tutar;B/A\n01.12.2026;MAAŞ;10,00;A\n02.12.2026;ŞOK;5,00;B\n?;KİRA;20,00;B\n")[2] == (None, -2000, "no date")


def test_in_or_out_picked_by_hand(me):
    text = "Tarih;Açıklama;Tutar;Yön\n01.03.2026;ŞOK;50,00;B\n02.03.2026;MAAŞ;10,00;A\n03.03.2026;ŞOK;20,00;?\n"
    id_ = importer.start(me, me.bank, "x.csv", text.encode())
    _, data, m = importer.draft(me, id_)
    assert m["way"] is None  # it doesnt know what ? is
    importer.remap(me, id_, {"date": "0", "name": "1", "amount": "2", "way": "3", "header": "1"})
    _, data, m = importer.draft(me, id_)
    assert [(r["amount"], r["bad"]) for r in importer.rows_of(data, m, 2)] == [(-5000, ""), (1000, ""), (2000, "in or out?")]  # better to skip it than guess
    importer.remap(me, id_, {"date": "0", "name": "1", "out": "2", "way": "3", "header": "1"})
    assert importer.draft(me, id_)[2]["way"] is None  # with separate columns theres nothing to say


@pytest.mark.parametrize("flip, want", [(False, [-5000, 1000]), (True, [-5000, -1000])])
def test_a_bank_remembered_from_before_there_was_in_or_out(me, conn, flip, want):
    import json
    text = "Tarih;Açıklama;Tutar;B/A\n01.03.2026;ŞOK;50,00;B\n02.03.2026;MAAŞ;10,00;A\n"
    old = {"date": 0, "amount": 2, "out": None, "in": None, "name": 1, "note": None, "header": True, "order": "auto", "flip": flip}
    conn.execute("INSERT INTO import_profile VALUES (?,?,?)", (me.uid, importer._header(importer.table(text)), json.dumps(old)))
    _, data, m = importer.draft(me, importer.start(me, me.bank, "x.csv", text.encode()))
    assert [r["amount"] for r in importer.rows_of(data, m, 2)] == want  # someone who fixed it with the box keeps what they had


def bring(me, raw, picked=None, acc=None):
    id_ = importer.start(me, acc or me.bank, "bank.csv", raw if isinstance(raw, bytes) else raw.encode())
    b, data, m = importer.draft(me, id_)
    rows = importer.plan(me, acc or me.bank, importer.rows_of(data, m, 2))
    if picked is None:
        picked = [r["i"] for r in rows if r["state"] in ("new", "tick")]
    return id_, rows, importer.finish(me, id_, picked) if picked else None


def test_importing_twice_adds_nothing_twice_and_undo(me):
    before = wallets.balance(me, me.bank)
    id_, rows, got = bring(me, IT)
    assert got["n"] == 4 and wallets.balance(me, me.bank) == before - 104520 + 200000 - 700
    _, rows, _ = bring(me, IT, [])
    assert {r["state"] for r in rows if not r["bad"]} == {"here"}
    with pytest.raises(Problem):  # even when someone ticks them by force
        bring(me, IT, [0, 1, 2, 3, 4])
    assert importer.undo(me, id_) == 4 and wallets.balance(me, me.bank) == before
    assert bring(me, IT)[2]["n"] == 4  # what's in the trash doesn't count


def test_what_was_typed_by_hand_is_noticed(me):
    spend(me, "3,50", "2026-03-04", payee="bar")
    save = account(me, "savings", "savings")
    T.save(me, {"kind": "transfer", "amount": "200", "date": "2026-03-07", "account_id": me.bank, "to_account_id": save})
    _, rows, got = bring(me, IT + "06/03/2026;GIROCONTO;-200,00;0\r\n")
    assert [r["state"] for r in rows if not r["bad"]] == ["new", "new", "maybe", "new", "maybe"] and got["n"] == 3
    _, rows, _ = bring(me, "date;what;amount\n08/03/2026;from bank;200,00\n", [], save)
    assert rows[0]["state"] == "maybe"  # the other side of the same transfer


def test_a_row_ticks_off_a_payment(me):
    id_ = S.create(me, {"kind": "bill", "name": "rent", "amount": "700", "unit": "month", "next_date": "2026-03-10", "account_id": me.bank})
    _, rows, got = bring(me, "date;what;amount\n2026-03-12;LANDLORD;-700,00\n2026-03-12;OTHER;-701,00\n")
    assert [r["state"] for r in rows] == ["tick", "new"] and got == {"n": 2, "ticked": 1}
    o = me.row("SELECT * FROM occurrence WHERE user_id = :me AND schedule_id = :s ORDER BY due_on", {"s": id_})
    assert o["status"] == "paid" and me.value("SELECT date FROM tx WHERE user_id = :me AND occurrence_id = :o", {"o": o["id"]}) == "2026-03-12"


# ---------------------------------------------------------------- the import editor
FILE = "date;what;amount\n2026-01-08;DORM FOUNDATION;-400,00\n2026-03-07;DORM FOUNDATION;-405,00\n2026-03-09;MARKET 12;-30,00\n2026-03-10;MARKET 7;-20,00\n2026-03-11;MARKET 12;-12,00\n2026-03-12;TO SAVINGS;-50,00\n2026-03-13;MUM;50,00\nsomeday;UNREADABLE;-1,00\n"


def editor(me, raw=FILE):
    id_ = importer.start(me, me.bank, "bank.csv", raw.encode())
    return id_, lambda: {r["line"]: r for r in importer.look(me, id_)[2]}


def test_the_editor_names_categories_and_ticks(me):
    food, gifts = cat(me, "food"), cat(me, "gifts", "income")
    id_, rows = editor(me)
    importer.edit_row(me, id_, 3, {"name": "Market", "category_id": food, "all": "1", "rule": "1", "use": "new"})
    assert rows()[3]["name"] == "Market" and rows()[3]["category_id"] == food
    assert rows()[5]["category_id"] is None  # "MARKET 12" again, but it isn't called Market yet
    importer.edit_row(me, id_, 5, {"name": "Market", "use": "new", "category_id": ""})
    assert rows()[5]["category_id"] == food  # now it is: the name's category counts for it too
    importer.edit_row(me, id_, 5, {"name": "Market", "use": "new", "category_id": ""})  # but a row can still say no
    importer.edit_row(me, id_, 5, {"name": "Market", "use": "new", "category_id": "", "all": ""})
    assert rows()[5]["category_id"] is None and rows()[3]["category_id"] == food
    importer.edit_row(me, id_, 7, {"name": "Mum", "use": "new", "category_id": gifts})
    with pytest.raises(Problem):  # an income category for spending
        importer.edit_row(me, id_, 4, {"use": "new", "category_id": gifts})
    importer.pick_row(me, id_, 4, False)
    assert not rows()[4]["on"] and rows()[3]["on"]
    importer.edit_names(me, id_, {"key-0": "", "cat-0": ""})  # a stale form changes nothing
    picked = [r["i"] for r in rows().values() if r["on"]]
    got = importer.finish(me, id_, picked)
    assert got["n"] == 6  # MARKET 7 was left out
    assert me.value("SELECT count(*) FROM rule WHERE user_id = :me AND text = 'market' AND category_id = :c", {"c": food}) == 1
    names = {r["payee"]: r["category_id"] for r in me.rows("SELECT p.name AS payee, s.category_id FROM tx t JOIN payee p ON p.id = t.payee_id JOIN tx_split s ON s.tx_id = t.id WHERE t.user_id = :me")}
    assert names["Market"] in (food, None) and names["Mum"] == gifts
    assert importer.edits_of(me.one("import_batch", id_)) == {"rows": {}, "names": {}, "no_repeat": [], "links": {}}


def test_sorting_by_name_still_counts_after_rows_were_ticked(me):
    """The page's list of names, then ticks changed below it (they're saved without a reload): every name's category
    still lands where it was picked, not by its place in a list that has moved on."""
    picks = {n: cat(me, c) for n, c in [("bakery", "food"), ("bus", "transport"), ("cafe", "treats"), ("dorm", "rent"), ("gym", "health")]}
    raw = "date;what;amount\n" + "".join(f"2026-03-{d:02d};{name.upper()};-{amount},00\n" for d, name, amount in [
        (1, "bakery", 3), (2, "bakery", 4), (3, "bakery", 5), (4, "bus", 2), (5, "bus", 2), (6, "cafe", 6), (7, "dorm", 300), (8, "gym", 30)])
    id_, rows = editor(me, raw)
    shown = importer.name_groups(importer.look(me, id_)[2])  # what the page shows
    assert [g["name"] for g in shown] == ["BAKERY", "BUS", "DORM", "GYM", "CAFE"]
    form = {}
    for i, g in enumerate(shown):
        form.update({f"key-{i}": g["key"], f"cat-{i}": str(picks[g["name"].lower()])})
    bakery = [r["line"] for r in rows().values() if r["name"] == "BAKERY"]
    importer.pick_row(me, id_, bakery[0], False)  # unticked below the list: BAKERY moves down a place
    importer.pick_row(me, id_, [r["line"] for r in rows().values() if r["name"] == "GYM"][0], False)  # and GYM leaves it
    assert importer.edit_names(me, id_, form) == (5, 0)
    assert importer.edit_names(me, id_, {"key-0": "expense|nobody", "cat-0": str(picks["gym"])}) == (0, 1)  # gone: said, not hidden
    for r in rows().values():
        assert r["category_id"] == picks[r["name"].lower()], r["name"]
    importer.finish(me, id_, [r["i"] for r in rows().values()])  # added with every row ticked again
    got = {p: c for p, c in me.rows("""SELECT p.name, s.category_id FROM tx t JOIN payee p ON p.id = t.payee_id JOIN tx_split s ON s.tx_id = t.id
                                      WHERE t.user_id = :me AND t.import_id = :b""", {"b": id_})}
    assert got == {n.upper(): c for n, c in picks.items()}


def test_the_editor_links_payments_moves_and_history(me):
    save = account(me, "savings", "savings")
    rent = S.create(me, {"kind": "bill", "name": "Rent", "amount": "400", "unit": "month", "next_date": "2026-01-08", "account_id": me.bank})
    id_, rows = editor(me)
    assert rows()[2]["state"] == "new"  # 405 isn't 400: Kutup doesn't guess
    occ = me.value("SELECT id FROM occurrence WHERE user_id = :me AND schedule_id = :s AND original_due = '2026-03-08'", {"s": rent})
    b, acc, all_rows, r = importer.row_of(me, id_, 2)
    assert [o["id"] for o in importer.payments_for(me, acc, all_rows, r)] == [occ]
    importer.edit_row(me, id_, 2, {"use": f"occ:{occ}"})
    importer.edit_row(me, id_, 1, {"use": f"plan:{rent}"})  # January: before the plan's first month here
    importer.edit_row(me, id_, 6, {"use": f"to:{save}"})
    with pytest.raises(Problem):
        importer.edit_row(me, id_, 3, {"use": f"to:{me.bank}"})  # not a move to itself
    got = rows()
    assert (got[2]["state"], got[2]["occ"], got[1]["state"], got[1]["plan"], got[6]["other"]["other_account_id"]) == ("tick", occ, "tick", rent, save)
    b, acc, all_rows, r = importer.row_of(me, id_, 3)
    assert occ not in [o["id"] for o in importer.payments_for(me, acc, all_rows, r)]  # taken by the other row
    importer.finish(me, id_, [r["i"] for r in got.values() if r["on"]])
    S.sync(me, force=True)
    paid = me.rows("SELECT o.original_due, o.status, t.amount, t.date FROM occurrence o JOIN tx t ON t.occurrence_id = o.id WHERE o.user_id = :me AND o.schedule_id = :s ORDER BY 1", {"s": rent})
    assert [tuple(x) for x in paid] == [("2026-01-08", "paid", 40000, "2026-01-08"), ("2026-03-08", "paid", 40500, "2026-03-07")]
    assert wallets.balance(me, save) == 5000
    _, rows = editor(me)  # the same file again: nothing twice, and nothing left to link
    assert {r["state"] for r in rows().values()} == {"here", "bad"}


def test_the_editor_can_start_over_and_stays_private(me, conn):
    id_, rows = editor(me)
    importer.edit_row(me, id_, 3, {"name": "Market", "use": "new"})
    importer.pick_row(me, id_, 4, False)
    importer.start_over(me, id_)
    assert rows()[3]["name"] == "MARKET 12" and rows()[4]["on"]
    other = scope.Scope(conn, SimpleNamespace(id=new_user(conn)[0], prefs={}))
    for f in (lambda: importer.edit_row(other, id_, 3, {}), lambda: importer.pick_row(other, id_, 3, True), lambda: importer.start_over(other, id_), lambda: importer.edit_names(other, id_, {})):
        with pytest.raises(Missing):
            f()
    with pytest.raises(Missing):  # a line that isn't a row, or one already here
        importer.edit_row(me, id_, 0, {})


SUBS = ("date;what;amount\n2026-01-05;NETFLIX.COM;-12,99\n2026-02-05;NETFLIX.COM;-12,99\n2026-03-05;NETFLIX.COM;-12,99\n"
        "2026-02-10;SPOTIFY;-9,99\n2026-03-10;SPOTIFY;-9,99\n2025-12-20;GYM;-30,00\n2026-01-20;GYM;-30,00\n"
        "2026-02-01;MARKET;-20,00\n2026-02-09;MARKET;-25,00\n2026-03-02;MARKET;-21,00\n2026-03-11;MARKET;-22,00\n2026-02-27;SALARY;900,00\n")


def test_the_editor_asks_what_repeats_and_makes_it(me):
    fun = cat(me, "fun")
    id_, rows = editor(me, SUBS)
    offers = {o["name"]: o for o in importer.repeat_offers(me, list(rows().values()))}
    assert set(offers) == {"NETFLIX.COM", "SPOTIFY", "GYM"}  # Market's gaps aren't steady; one salary isn't a rhythm
    assert (offers["NETFLIX.COM"]["n"], offers["NETFLIX.COM"]["unit"], offers["NETFLIX.COM"]["live"], offers["GYM"]["live"]) == (3, "month", True, False)
    got = importer.make_repeat(me, id_, {"key": offers["NETFLIX.COM"]["key"], "name": "Netflix", "kind": "subscription", "category_id": fun, "live": "1", "autopay": "1"})
    assert got["n"] == 3 and rows()[1]["name"] == "Netflix" and {rows()[k]["state"] for k in (1, 2, 3)} == {"tick"}
    importer.make_repeat(me, id_, {"key": offers["GYM"]["key"], "kind": "bill"})  # it stopped: only the history
    assert importer.no_repeat(me, id_, offers["SPOTIFY"]["key"]) == "SPOTIFY"
    assert importer.repeat_offers(me, list(rows().values()), importer.edits_of(me.one("import_batch", id_))) == []
    with pytest.raises(Problem):
        importer.make_repeat(me, id_, {"key": offers["NETFLIX.COM"]["key"]})  # not twice
    importer.finish(me, id_, [r["i"] for r in rows().values() if r["on"]])
    S.sync(me, force=True)
    net = me.row("SELECT * FROM schedule WHERE user_id = :me AND name = 'Netflix'")
    assert (net["kind"], net["category_id"], net["cancelled_at"], net["autopay"]) == ("subscription", fun, None, 1)
    occ = [tuple(r) for r in me.rows("SELECT original_due, status FROM occurrence WHERE user_id = :me AND schedule_id = :s ORDER BY 1", {"s": net["id"]})]
    assert occ[:4] == [("2026-01-05", "paid"), ("2026-02-05", "paid"), ("2026-03-05", "paid"), ("2026-04-05", "due")]
    assert me.value("SELECT count(*) FROM tx WHERE user_id = :me AND payee_id = (SELECT id FROM payee WHERE user_id = :me AND name = 'Netflix')") == 3
    gym = me.row("SELECT * FROM schedule WHERE user_id = :me AND name = 'GYM'")
    assert gym["cancelled_at"] and me.value("SELECT count(*) FROM occurrence WHERE user_id = :me AND schedule_id = :s AND status = 'paid'", {"s": gym["id"]}) == 2
    assert "SPOTIFY" not in [x["name"] for x in S.suspects(me)] and "SPOTIFY" in [x["name"] for x in S.ignored(me)]


def test_a_repeating_row_on_the_31st_stays_on_the_31st(me, today):
    today("2026-03-20")
    id_, rows = editor(me, "date;what;amount\n2025-12-31;CLOUD;-2,00\n2026-01-31;CLOUD;-2,00\n2026-02-28;CLOUD;-2,00\n")
    offer = importer.repeat_offers(me, list(rows().values()))[0]
    sid = importer.make_repeat(me, id_, {"key": offer["key"], "kind": "subscription", "live": "1", "autopay": "1"})["id"]
    importer.finish(me, id_, [r["i"] for r in rows().values() if r["on"]])
    today("2026-04-02")
    S.sync(me, force=True)  # 31 March came and was paid by itself: once, not on top of a row of the file
    got = [tuple(r) for r in me.rows("SELECT original_due, status FROM occurrence WHERE user_id = :me AND schedule_id = :s ORDER BY 1", {"s": sid})]
    assert got[:5] == [("2025-12-31", "paid"), ("2026-01-31", "paid"), ("2026-02-28", "paid"), ("2026-03-31", "paid"), ("2026-04-30", "due")]
    assert me.value("SELECT count(*) FROM tx WHERE user_id = :me AND occurrence_id IS NOT NULL") == 4


def test_a_linked_bank_name_is_remembered(me, today):
    today("2026-03-20")
    rent = S.create(me, {"kind": "bill", "name": "Rent", "amount": "400", "unit": "month", "next_date": "2026-03-16", "account_id": me.bank})
    march = me.value("SELECT id FROM occurrence WHERE user_id = :me AND schedule_id = :s AND original_due = '2026-03-16'", {"s": rent})
    id_, rows = editor(me, "date;what;amount\n2026-01-16;FONDAZIONE CAMPLUS;-400,00\n2026-02-16;FONDAZIONE CAMPLUS;-400,00\n"
                          "2026-03-16;FONDAZIONE CAMPLUS;-405,00\n2026-03-17;FONDAZIONE CAMPLUS;50,00\n")
    assert [r["state"] for r in rows().values()] == ["new", "new", "new", "new"]  # 405 isn't 400, and the name means nothing yet
    importer.edit_row(me, id_, 3, {"use": f"occ:{march}"})
    got = rows()  # one link, and the others of that name follow: earlier payments here (the plan starts in March)
    assert [(got[k]["state"], got[k].get("earlier")) for k in (1, 2, 3)] == [("tick", True), ("tick", True), ("tick", None)]
    assert got[4]["state"] == "new"  # money coming in from them isn't rent
    importer.edit_row(me, id_, 1, {"use": "new"})  # one of them isn't: only that one changes
    assert [rows()[k]["state"] for k in (1, 2, 3)] == ["new", "tick", "tick"]
    importer.forget_row(me, id_, 1)  # (undo my changes: it follows the others again)
    importer.finish(me, id_, [r["i"] for r in rows().values() if r["on"]])
    assert me.one("schedule", rent)["bank_name"] == "fondazione camplus"
    paid = [tuple(r) for r in me.rows("SELECT o.original_due, t.amount FROM occurrence o JOIN tx t ON t.occurrence_id = o.id WHERE o.user_id = :me AND o.schedule_id = :s ORDER BY 1", {"s": rent})]
    assert paid == [("2026-01-16", 40000), ("2026-02-16", 40000), ("2026-03-16", 40500)]

    today("2026-05-20")
    S.sync(me, force=True)
    may = me.value("SELECT id FROM occurrence WHERE user_id = :me AND schedule_id = :s AND original_due = '2026-05-16'", {"s": rent})
    S.pay(me, may)  # ticked by hand in the app already, 400
    id_, rows = editor(me, "date;what;amount\n2026-04-15;BONIFICO FONDAZIONE CAMPLUS REF 88213;-410,00\n2026-05-15;BONIFICO FONDAZIONE CAMPLUS REF 90551;-410,00\n")
    got = rows()  # the next file: by name, whatever the amount
    assert (got[1]["state"], got[1]["occ_name"], got[2]["state"]) == ("tick", "Rent", "maybe")
    assert importer.repeat_offers(me, list(got.values())) == []  # never a second rent
    importer.finish(me, id_, [r["i"] for r in got.values() if r["on"]])
    assert me.value("SELECT t.amount FROM occurrence o JOIN tx t ON t.occurrence_id = o.id WHERE o.user_id = :me AND o.schedule_id = :s AND o.original_due = '2026-04-16'", {"s": rent}) == 41000
    assert me.value("SELECT count(*) FROM tx WHERE user_id = :me AND deleted_at IS NULL AND amount IN (40000, 40500, 41000)") == 5  # nothing twice
    assert me.one("schedule", rent)["bank_name"] == "fondazione camplus"  # not taught again by rows it already knew


def test_the_bank_name_can_be_seen_and_changed(me):
    rent = S.create(me, {"kind": "bill", "name": "Rent", "amount": "400", "unit": "month", "next_date": "2026-03-16", "account_id": me.bank,
                         "bank_name": "Bonifico Fondazione Camplus 2026/03"})
    assert me.one("schedule", rent)["bank_name"] == "bonifico fondazione camplus"
    S.update(me, rent, {"kind": "bill", "name": "Rent", "amount": "400", "unit": "month", "next_date": "2026-04-16", "account_id": me.bank, "bank_name": ""})
    assert me.one("schedule", rent)["bank_name"] == ""


def test_the_editor_pages(conn):
    uid, name = new_user(conn)
    m = with_bank(conn, uid)
    a = Browser(name)
    r = a.post("/import", data={"csrf": a.csrf, "account_id": m.bank}, files={"file": ("bank.csv", FILE.encode(), "text/csv")})
    url = r.headers["location"]
    page = a.get(url).text
    assert f'{url}/row/3' in page and "sort by name" in page
    assert a.get(f"{url}/row/3", headers={"X-Dialog": "1"}).status_code == 200
    assert a.act(f"{url}/row/3", name="Market 12", use="new").status_code == 303
    assert a.act(f"{url}/row/3", use="occ:999999", _dialog=True).status_code == 422
    assert a.act(f"{url}/row/4/pick", on="0").status_code == 204
    assert a.act(f"{url}/names", **{"key-0": "x", "cat-0": ""}).status_code == 303
    page = a.get(url).text
    assert "changed" in page and "add the 6 ticked" in page
    assert a.act(f"{url}/start-over").status_code == 303 and "add the 7 ticked" in a.get(url).text
    assert a.get(f"{url}/row/99").status_code == 404
    r = a.post("/import", data={"csrf": a.csrf, "account_id": m.bank}, files={"file": ("subs.csv", SUBS.encode(), "text/csv")})
    url = r.headers["location"]
    page = a.get(url).text
    assert "do these repeat?" in page and "NETFLIX.COM" in page
    key = re.search(r'name="key" value="([^"]+)"', page).group(1)
    assert a.act(f"{url}/repeat", key=key, kind="subscription", live="1").status_code == 303
    assert a.act(f"{url}/repeat", key=key).status_code == 303  # (gone now: says so, doesn't break)
    assert "as an earlier payment" in a.get(url).text


def test_columns_can_be_corrected_and_are_remembered(me):
    text = "a;b;c\n01/03/2026;5,00;shop\n02/03/2026;6,00;shop\n"
    id_ = importer.start(me, me.bank, "x.csv", text.encode())
    importer.remap(me, id_, {"date": "0", "amount": "1", "name": "2", "note": "99", "header": "1", "flip": "1", "order": "mdy"})
    _, data, m = importer.draft(me, id_)
    rows = importer.rows_of(data, m, 2)
    assert [(r["day"].isoformat(), r["amount"]) for r in rows] == [("2026-01-03", -500), ("2026-02-03", -600)]
    importer.finish(me, id_, ["0"])
    _, _, m = importer.draft(me, importer.start(me, me.bank, "y.csv", text.encode()))
    assert m["flip"] and m["order"] == "mdy"


def test_a_title_line_above_the_table_and_zeros_in_the_balance(me):
    text = "Estratto conto;;;\nData;Descrizione;Importo;Saldo\n03/03/2026;shop;-5,00;0\n04/03/2026;bar;-3,50;0\nsaldo finale;;;1\n"
    _, rows, got = bring(me, text)
    assert got["n"] == 2 and [r["amount"] for r in rows if not r["bad"]] == [-500, -350]
    id_ = importer.start(me, me.bank, "x", b"date;amount\n2026-01-01;0\n")  # nothing usable in it: still a page, not a crash
    _, data, m = importer.draft(me, id_)
    assert [r["state"] for r in importer.plan(me, me.bank, importer.rows_of(data, m, 2))] == ["bad"]


@pytest.mark.parametrize("raw", [b"", b"PK\x03\x04junk", b"%PDF-1.7", b"just some words", b"\x00\x01\x02" * 50, b"\xff\xfe\x00"])
def test_odd_files(me, raw):
    with pytest.raises(Problem):
        importer.start(me, me.bank, "x", raw)


def test_a_long_file_is_refused(me):
    with pytest.raises(Problem, match="rows"):
        importer.start(me, me.bank, "x", b"date;amount\n" + b"2026-01-01;1\n" * 6000)


# ---------------------------------------------------------------- rules
def test_rules_fill_in_what_was_open(me):
    food, fun = cat(me, "groceries"), cat(me, "fun")
    rules.save(me, {"text": "Migros", "category_id": food, "rename": "Migros"})
    assert T.get(me, spend(me, "5", payee="MIGROS ANKARA"))["splits"][0]["category_id"] == food
    assert T.get(me, spend(me, "5", payee="Migros", category=fun))["splits"][0]["category_id"] == fun
    other = account(me, "piggy", "savings")
    rules.save(me, {"text": "to piggy", "other_account_id": other})
    assert T.get(me, spend(me, "5", payee="to piggy"))["kind"] == "expense"  # only for bank files
    _, rows, _ = bring(me, "date;what;amount\n2026-03-01;MIGROS 0123 KART;-9,00\n2026-03-02;TO PIGGY;-50,00\n2026-03-03;to piggy back;20,00\n")
    t = [T.get(me, r[0]) for r in me.rows("SELECT id FROM tx WHERE user_id = :me AND import_id IS NOT NULL ORDER BY date")]
    assert (t[0]["payee"], t[0]["splits"][0]["category_id"], t[0]["note"]) == ("Migros", food, "MIGROS 0123 KART")
    assert (t[1]["kind"], t[1]["to_account_id"], t[2]["account_id"], t[2]["to_account_id"]) == ("transfer", other, other, me.bank)


def test_rules_for_old_ones_only_where_asked(me):
    food = cat(me, "groceries")
    a, b = spend(me, "5", payee="bakery one"), spend(me, "5", payee="bakery two")
    assert [t["id"] for t in rules.would_change(me, "BAKERY", food)] == [b, a]
    r = rules.save(me, {"text": "bakery", "category_id": food})
    assert rules.apply(me, r, [str(a), "999999", "x"]) == 1
    assert T.get(me, a)["splits"][0]["category_id"] == food and T.get(me, b)["splits"][0]["category_id"] is None
    for bad in ({"text": "x"}, {"text": "bakery", "category_id": food}, {"text": "abc"}):
        with pytest.raises(Problem):
            rules.save(me, bad)


def test_a_rule_is_offered_after_doing_the_same_twice(me):
    food = cat(me, "groceries")
    spend(me, "5", payee="corner shop", category=food)
    spend(me, "6", payee="corner shop")
    assert not rules.offers(me)
    spend(me, "7", payee="corner shop", category=food)
    assert [(o["name"], o["open"]) for o in rules.offers(me)] == [("corner shop", 1)]


# ---------------------------------------------------------------- receipts
def photo(kind="JPEG", size=(3000, 1500)):
    from PIL import Image
    im, out = Image.new("RGB", size, "#fa8"), io.BytesIO()
    exif = Image.Exif()
    exif[0x0112], exif[0x010F] = 6, "SecretPhone"  # taken sideways, by this phone
    im.save(out, kind, exif=exif)
    return out.getvalue()


def test_receipts_keep_only_the_picture(me, conn):
    from PIL import Image
    t = spend(me, "5")
    raw = photo()
    assert b"SecretPhone" in raw
    id_ = receipts.add(me, t, raw)
    p = receipts.path_of(me, id_)
    got = p.read_bytes()
    im = Image.open(io.BytesIO(got))
    assert im.format == "WEBP" and im.size == (1100, 2200) and b"SecretPhone" not in got and not im.getexif()
    for bad in (b"<svg onload=alert(1)>", b"", b"\x89PNG broken"):
        with pytest.raises(Problem):
            receipts.add(me, t, bad)
    import os
    receipts.sweep(conn)
    assert p.exists()
    T.trash(me, t)
    conn.execute("UPDATE tx SET deleted_at = '2020-01-01 00:00:00' WHERE id = ?", (t,))
    T.purge_trash(conn, 30)
    os.utime(p, (1, 1))
    receipts.sweep(conn)
    assert not p.exists()


def test_receipts_are_private_and_come_with_the_form(conn):
    (a, an), (b, bn) = new_user(conn), new_user(conn)
    ma, _ = with_bank(conn, a), with_bank(conn, b)
    x, y = Browser(an), Browser(bn)
    r = x.post("/add", data={"csrf": x.csrf, "kind": "expense", "amount": "5", "date": "2026-03-01", "account_id": ma.bank}, files={"receipt": ("a.jpg", photo(size=(60, 40)), "image/jpeg")})
    assert r.status_code == 303
    id_ = ma.value("SELECT id FROM receipt WHERE user_id = :me")
    got = x.get(f"/receipts/{id_}")
    assert got.headers["content-type"] == "image/webp" and "no-store" in got.headers["cache-control"]
    assert y.get(f"/receipts/{id_}").status_code == 404 and y.act(f"/receipts/{id_}/delete").status_code == 404
    # a broken photo: nothing is saved, and what was typed is still there
    r = x.post("/add", data={"csrf": x.csrf, "kind": "expense", "amount": "77", "date": "2026-03-01", "account_id": ma.bank}, files={"receipt": ("a.jpg", b"nope", "image/jpeg")}, headers={"X-Dialog": "1"})
    assert r.status_code == 422 and 'value="77"' in r.text and ma.value("SELECT count(*) FROM tx WHERE user_id = :me") == 1
    assert x.act(f"/receipts/{id_}/delete").status_code == 303 and x.get(f"/receipts/{id_}").status_code == 404


# ---------------------------------------------------------------- out, and back in
def test_csv_is_safe_for_excel(me):
    spend(me, "1.234,50", payee="=HYPERLINK(1)", note="+cmd", category=cat(me, "food"))
    text = exporter.transactions_csv(me, T.Filter.read(me, {"all": "1"}))
    assert text[0] == "\ufeff" and "2026-03-10;spending;'=HYPERLINK(1);food;-1234,50;bank" in text and "'+cmd" in text


def full(me):
    """A bit of everything, to take along."""
    from app import budgets, goals, installments
    food = cat(me, "food")
    usd = dollars(me)
    spend(me, "12", category=food, payee="şok", tags="a, b", account=usd)
    receipts.add(me, spend(me, "3", payee="bar"), photo(size=(80, 80)))
    S.create(me, {"kind": "subscription", "name": "cloud", "amount": "10", "currency": "USD", "unit": "month", "next_date": "2026-03-10", "account_id": me.bank, "category_id": food})
    installments.create(me, {"name": "phone", "amount": "60", "count": "3", "next_date": "2026-03-20", "account_id": me.bank, "category_id": food})
    S.pay(me, me.value("SELECT min(id) FROM occurrence WHERE user_id = :me"))
    budgets.save(me, food, 10000, 0, me.period())
    g = goals.save(me, {"name": "trip", "target": "300", "account_id": me.bank})
    goals.put(me, g, 1000)
    goals.wish(me, {"name": "lamp", "amount": "20", "days": "5"})
    rules.save(me, {"text": "bar", "category_id": food})
    T.trash(me, spend(me, "9", payee="gone"))


def picture(me):
    from app import budgets, goals, reports
    p = me.period()
    return [[(a["name"], a["own"], a["balance"]) for a in wallets.list_accounts(me)], T.month_totals(me, p), [b["left"] for b in budgets.overview(me, p)],
            [(g["name"], g["saved"]) for g in goals.list_goals(me)], [(o["name"], o["due_on"], o["status"], o["left"]) for o in S.month(me, p)["all"]],
            [(t["date"], t["title"], t["amount"], [s["cat"] for s in t["splits"]], [g["name"] for g in t["tags"]]) for t in T.search(me, T.Filter.read(me, {"all": "1", "q": ""}))[0]],
            [c["amount"] for c in reports.categories(me, reports.Range("1", [p], [p.shift(-1)]))], me.value("SELECT count(*) FROM receipt WHERE user_id = :me")]


def test_everything_out_and_into_another_account(me, conn):
    full(me)
    out = io.BytesIO()
    exporter.write_zip(me, out)
    assert "user_id" not in zipfile.ZipFile(out).read("yukidama.json").decode()
    uid, _ = new_user(conn)
    you = scope.Scope(conn, SimpleNamespace(id=uid, prefs={}))
    n = exporter.bring_in(you, out)
    you = scope.Scope(conn, SimpleNamespace(id=uid, prefs=json.loads(conn.execute("SELECT prefs_json FROM user WHERE id = ?", (uid,)).fetchone()[0])))
    assert n > 20 and picture(you) == picture(me)
    assert T.search(you, T.Filter.read(you, {"all": "1", "q": "şok"}))[0]
    a, b = ({r[0] for r in m.rows("SELECT file FROM receipt WHERE user_id = :me")} for m in (me, you))
    assert a and b and not a & b
    with pytest.raises(Problem, match="empty"):
        exporter.bring_in(you, out)
    S.sync(you)
    assert picture(you) == picture(me)  # nothing is made twice


def broken(data, change):
    data = json.loads(json.dumps(data))
    change(data["tables"])
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("yukidama.json", json.dumps(data))
    return out


def test_tampered_exports_are_refused_whole(me, conn):
    from app.db import tx
    full(me)
    data = exporter.everything(me)
    uid, _ = new_user(conn)
    you = scope.Scope(conn, SimpleNamespace(id=uid, prefs={}))
    spoil = [lambda t: t["account"][0].update(color="x\" onload=1"), lambda t: t["schedule"][0].update(url="javascript:alert(1)"), lambda t: t["tx"][0].update(amount="many"),
             lambda t: t["tx"][0].update(date="soon"), lambda t: t["tx"][0].update(account_id=me.bank + 10 ** 6), lambda t: t["tx"].append(5), lambda t: t["tx_split"][0].update(amount=10 ** 30),
             lambda t: t["account"][0].update(currency="XXX"), lambda t: t["account"][0].update(kind="castle")]
    for s in spoil:
        with pytest.raises(Problem), tx(conn):
            exporter.bring_in(you, broken(data, s))
        assert not you.value("SELECT (SELECT count(*) FROM account WHERE user_id = :me) + (SELECT count(*) FROM tx WHERE user_id = :me)")
    with pytest.raises(Problem), tx(conn):
        exporter.bring_in(you, io.BytesIO(b"not a zip"))


# ---------------------------------------------------------------- the API
def test_api_keys_and_what_they_may_do(conn):
    uid, name = new_user(conn)
    m = with_bank(conn, uid)
    a = Browser(name)
    key = lambda **f: __import__("re").search(r'value="(yd_[^"]+)"', a.act("/settings/keys", name="k", **f).text).group(1)
    w, r = key(write="1"), key(read="1")
    assert not conn.execute("SELECT 1 FROM api_key WHERE hash IN (?, ?)", (w, r)).fetchone()  # only its hash is kept
    api = lambda k, url, body=None: (a.post if body is not None else a.get)(url, headers={"Authorization": f"Bearer {k}"}, **({"json": body} if body is not None else {}))
    got = api(w, "/api/v1/quick", {"text": "3,50 coffee #morning"})
    assert got.status_code == 201 and got.json()["transaction"]["amount"] == 3.5 and got.json()["transaction"]["tags"] == ["morning"]
    assert api(w, "/api/v1/summary").status_code == 403 and api(r, "/api/v1/quick", {"text": "1 x"}).status_code == 403
    s = api(r, "/api/v1/summary").json()
    assert s["currency"] == "EUR" and "safe_to_spend" in s
    assert api(r, "/api/v1/transactions?q=coffee&all=1").json()["transactions"][0]["name"] == "coffee"
    assert api(r, "/api/v1/accounts").json()["accounts"][0]["name"] == "bank"
    assert api(w, "/api/v1/quick", {"text": "coffee"}).status_code == 422 and api(w, "/api/v1/quick", {"x": 1}).status_code == 422
    assert api(r, "/api/v1/transactions?account=99999999").status_code in (200, 404)
    assert api("yd_wrong", "/api/v1/summary").status_code == 401 and a.get("/api/v1/summary").status_code == 401  # a login cookie isn't a key
    id_ = m.value("SELECT min(id) FROM api_key WHERE user_id = :me")
    a.act(f"/settings/keys/{id_}/delete")
    assert api(w, "/api/v1/quick", {"text": "1 x"}).status_code == 401


def test_the_pages_of_an_import(conn):
    uid, name = new_user(conn)
    m = with_bank(conn, uid)
    a = Browser(name)
    r = a.post("/import", data={"csrf": a.csrf, "account_id": m.bank}, files={"file": ("bank.csv", IT.encode("cp1252"), "text/csv")})
    page = a.get(r.headers["location"]).text
    assert "ESSELUNGA" in page and page.count('name="row"') == 4
    r = a.act(r.headers["location"], row=["1", "2"])
    assert r.status_code == 303 and "2 added" in a.get("/import").text
    assert a.get("/export/transactions.csv?all=1").text.count("\n") == 3
    z = a.act("/export/all")
    assert z.headers["content-type"] == "application/zip" and "yukidama.json" in zipfile.ZipFile(io.BytesIO(z.content)).namelist()


def test_only_the_upload_pages_take_big_files():
    from app.main import MAX_BODY, most_for
    assert most_for("/transactions/12") > MAX_BODY and most_for("/import") > MAX_BODY
    assert most_for("/login") == most_for("/transactions/bulk") == most_for("/import/3") == most_for("/api/v1/quick") == MAX_BODY


def test_missing_things(me):
    for f in (lambda: receipts.path_of(me, 1), lambda: importer.draft(me, 1), lambda: rules.apply(me, 1, [])):
        with pytest.raises(Missing):
            f()


def test_an_old_row_is_an_earlier_payment_of_an_installment_plan(me, today):
    """Pay in 3, set up as "payment 2 of 3, next on 12 January". The bank file still has payment 1 (12 December), and rows of
    another Pay in 3 purchase with the same bank name. Payment 1 is history: the plan's own payments stay as they are."""
    from app import installments
    from app.errors import Problem
    today("2026-12-22")
    lamp = installments.create(me, {"name": "lamp", "amount": "165", "count": "3", "number": "2", "next_date": "2027-01-12", "account_id": me.bank})
    jan = me.value("SELECT id FROM occurrence WHERE user_id = :me AND schedule_id = :s AND original_due = '2027-01-12'", {"s": lamp})
    plan = lambda: installments.describe(me, installments.one(me, lamp))  # noqa: E731
    assert (plan()["done"], plan()["n_left"], plan()["left"], plan()["next"]["due_on"]) == (1, 2, 11000, "2027-01-12")
    id_, rows = editor(me, "date;what;amount\n2026-11-15;PAGA IN 3 RATE;-13,37\n2026-12-12;PAGA IN 3 RATE;-55,00\n2026-12-15;PAGA IN 3 RATE;-13,37\n")
    acc, row = me.one("account", me.bank), rows()[2]
    assert jan not in [o["id"] for o in importer.payments_for(me, acc, list(rows().values()), row)]  # 12 January is still to come
    with pytest.raises(Problem):
        importer.edit_row(me, id_, 2, {"use": f"occ:{jan}"})
    assert lamp in [p["id"] for p in importer.plans_for(me, {me.bank}, row)]  # what it really is
    importer.edit_row(me, id_, 2, {"use": f"plan:{lamp}"})
    got = rows()
    assert (got[2]["state"], got[2].get("earlier")) == ("tick", True)
    assert [got[k]["state"] for k in (1, 3)] == ["new", "new"]  # another purchase: it isn't 55
    importer.finish(me, id_, [r["i"] for r in got.values() if r["on"]])
    assert (plan()["done"], plan()["n_left"], plan()["left"], plan()["next"]["due_on"]) == (1, 2, 11000, "2027-01-12")
    assert me.value("""SELECT t.amount FROM tx t JOIN occurrence o ON o.id = t.occurrence_id WHERE o.schedule_id = :s AND o.original_due = '2026-12-12'
                       AND t.deleted_at IS NULL AND t.user_id = :me""", {"s": lamp}) == 5500  # kept, as history

    today("2027-01-20")
    S.sync(me, force=True)
    id_, rows = editor(me, "date;what;amount\n2027-01-12;PAGA IN 3 RATE;-55,00\n2027-01-15;PAGA IN 3 RATE;-13,37\n")
    got = rows()  # the next file: its own amount pays it, the other purchase doesn't
    assert (got[1]["state"], got[1].get("occ"), got[2]["state"]) == ("tick", jan, "new")
    importer.finish(me, id_, [r["i"] for r in got.values() if r["on"]])
    assert (plan()["done"], plan()["n_left"], plan()["left"], plan()["next"]["due_on"]) == (2, 1, 5500, "2027-02-12")


def test_an_installment_paid_weeks_early_ticks_it_off(me):
    """Paid in the bank's app a month early: it's that installment, not everyday spending on top of it."""
    from app import installments
    phone = installments.create(me, {"name": "phone", "mode": "each", "amount": "61,63", "count": "2", "next_date": "2026-04-10", "account_id": me.bank})
    S.create(me, {"kind": "bill", "name": "rent", "amount": "700", "unit": "month", "next_date": "2026-04-10", "account_id": me.bank})
    S.create(me, {"kind": "income", "name": "dad", "amount": "300", "unit": "month", "next_date": "2026-04-12", "account_id": me.bank})
    S.sync(me, force=True)
    _, rows, got = bring(me, "date;what;amount\n2026-03-14;PAYPAL;-61,63\n2026-03-14;LANDLORD;-700,00\n2026-03-14;FROM DAD;300,00\n2026-03-14;GIFT;50,00\n")
    assert [r["state"] for r in rows] == ["tick", "new", "tick", "new"] and got["ticked"] == 2  # a bill's amount can change: not that far away
    first = installments.describe(me, installments.one(me, phone))["payments"][0]
    assert first["status"] == "paid" and first["paid_on"] == "2026-03-14"
    assert me.value("SELECT planned FROM tx WHERE user_id = :me AND note = '' AND amount = 6163") == 1
