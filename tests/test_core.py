"""Money, months, and the rule that nothing is ever counted twice."""
from datetime import date

import pytest

from app import categories as C
from app import money, quickadd
from app import transactions as T
from app import wallets as W
from app.errors import Problem
from app.periods import Period, repeats
from app.scope import Missing

from .conftest import account, spend


@pytest.mark.parametrize("text,fmt,cents", [
    ("3,50", "eu", 350), ("1.234,56", "eu", 123456), ("1234", "eu", 123400), ("1.234", "eu", 123400), ("45+30", "eu", 7500), ("3,5", "eu", 350),
    ("1,234.56", "us", 123456), ("3.50", "us", 350), ("€ 12", "eu", 1200), ("0,1+0,2", "eu", 30)])
def test_amounts_are_read(text, fmt, cents):
    assert money.parse(text, "EUR", fmt) == cents


@pytest.mark.parametrize("text", ["", "abc", "-5", "0", "1,234,5", "1e5", "99999999999999999", "1,2,3"])
def test_nonsense_amounts_are_refused(text):
    with pytest.raises(Problem):
        money.parse(text, "EUR", "eu")


def test_typed_amounts_come_back_the_same():
    for fmt in ("eu", "us"):
        for n in (1, 10, 99, 350, 100000, 123456789):
            assert money.parse(money.plain(n, "EUR", fmt), "EUR", fmt) == n
            assert money.parse(money.plain(n, "EUR", fmt, group=False), "EUR", fmt) == n


def test_months_can_start_on_payday():
    p = Period.of(date(2026, 3, 10), 15)
    assert (p.start, p.end) == (date(2026, 2, 15), date(2026, 3, 14))
    assert p.shift(1).start == date(2026, 3, 15)
    days = [d for k in range(12) for d in [Period("2026-01", 15).shift(k)]]
    assert all(a.end.toordinal() + 1 == b.start.toordinal() for a, b in zip(days, days[1:]))


def test_the_31st_stays_the_31st():
    got = repeats(date(2026, 1, 31), 1, "month", date(2026, 1, 1), date(2026, 5, 31))
    assert [d.isoformat() for d in got] == ["2026-01-31", "2026-02-28", "2026-03-31", "2026-04-30", "2026-05-31"]
    leap = repeats(date(2024, 2, 29), 1, "year", date(2024, 1, 1), date(2028, 12, 31))
    assert [d.isoformat() for d in leap] == ["2024-02-29", "2025-02-28", "2026-02-28", "2027-02-28", "2028-02-29"]


def test_a_card_purchase_counts_once(me):
    card = account(me, "card", "credit_card")
    spend(me, "60", account=card)
    assert T.month_totals(me, me.period())["spent"] == 6000
    T.save(me, {"kind": "transfer", "amount": "60", "date": "2026-03-12", "account_id": me.bank, "to_account_id": card})
    assert T.month_totals(me, me.period())["spent"] == 6000
    assert W.balance(me, card) == 0 and W.balance(me, me.bank) == 94000
    assert W.net_worth(W.list_accounts(me)) == 94000


def test_refunds_transfers_and_balance_checks(me):
    jar = account(me, "jar", "savings")
    spend(me, "50")
    spend(me, "20", refund="1")
    T.save(me, {"kind": "transfer", "amount": "100", "date": "2026-03-12", "account_id": me.bank, "to_account_id": jar})
    assert T.month_totals(me, me.period()) == {"spent": 3000, "received": 0, "saved": -3000}
    assert W.check_balance(me, me.bank, "875") == 500  # 870 by the book
    assert W.balance(me, me.bank) == 87500
    assert T.month_totals(me, me.period())["spent"] == 3000


def test_transactions_before_the_starting_day_and_in_the_future(me):
    spend(me, "10", "2025-12-31")
    spend(me, "10", "2026-04-01")
    assert W.balance(me, me.bank) == 100000


def test_parts_have_to_add_up(me):
    a, b = (C.save(me, None, {"name": n, "kind": "expense"}) for n in ("food", "fun"))
    parts = {"split_category": [str(a), str(b)], "split_amount": ["30", "20"], "split_note": ["", ""]}
    with pytest.raises(Problem, match="add up"):
        spend(me, "60", **parts)
    id_ = spend(me, "50", **parts)
    assert [s["amount"] for s in T.get(me, id_)["splits"]] == [3000, 2000]
    f = T.Filter.read(me, {"category": str(a)})
    assert T.totals(me, f) == {"spent": 3000, "received": 0, "n": 1}


def test_trash_takes_it_out_and_back(me):
    id_ = spend(me, "10")
    T.trash(me, id_)
    assert W.balance(me, me.bank) == 100000 and T.month_totals(me, me.period())["spent"] == 0
    T.trash(me, id_, False)
    assert W.balance(me, me.bank) == 99000


def test_search(me):
    spend(me, "10", payee="Caffè Nero", note="with Mochi", tags="holiday")
    spend(me, "500", payee="Lidl")
    find = lambda **p: len(T.search(me, T.Filter.read(me, p))[0])
    assert find(q="caffe") == find(q="mochi") == find(q="holid") == 1
    assert find(q='"; DROP') == 0 and find(q="***") == 2
    assert find(low="100") == 1 and find(high="100") == 1 and find(low="junk") == 2
    assert find(none="1") == 2 and find(m="2026-02") == 0 and find(all="1") == 2 and find(m="junk") == 2


def test_one_line_entry(me):
    card = account(me, "blue card", "credit_card")
    food = C.save(me, None, {"name": "groceries", "kind": "expense"})
    v = quickadd.understand(me, "45,50 groceries @card #home yesterday")
    assert (v["amount"], v["account_id"], v["category_id"], v["tags"], v["date"]) == ("45,50", card, food, "home", "2026-03-14")
    assert quickadd.understand(me, "+1200 salary")["kind"] == "income"
    for bad in ("coffee", "", "5 @nowhere"):
        with pytest.raises(Problem):
            quickadd.understand(me, bad)


def test_other_peoples_things_are_missing(me, conn):
    from .conftest import new_user, with_bank
    other = with_bank(conn, new_user(conn)[0])
    id_ = spend(other, "10")
    cat = C.save(other, None, {"name": "secret", "kind": "expense"})
    with pytest.raises(Missing):
        T.get(me, id_)
    for bad in ({"account": other.bank}, {"category": cat}):
        with pytest.raises((Missing, Problem)):
            spend(me, "10", **bad)


def test_deleting_a_category_keeps_its_entries(me):
    a, b = (C.save(me, None, {"name": n, "kind": "expense"}) for n in ("a", "b"))
    one, two = spend(me, "10", category=a), spend(me, "10", category=a)
    C.delete(me, a, b)
    assert T.get(me, one)["splits"][0]["category_id"] == b
    C.delete(me, b, "")
    assert T.get(me, two)["splits"][0]["category_id"] is None
    assert T.month_totals(me, me.period())["spent"] == 2000


def test_favourites(me):
    for _ in range(3):
        spend(me, "3,50", payee="bar")
    spend(me, "9", payee="bar")
    assert [(x["payee"], x["amount"]) for x in T.favourites(me)] == [("bar", 350)]


def test_moving_an_account_stays_in_its_own_row(me):
    """Credit cards have a row of their own on the accounts page: an arrow moves an account past the next one you can see."""
    card = account(me, "blue card", "credit_card")
    jar = account(me, "jar", "savings")
    names = lambda: [a["name"] for a in W.list_accounts(me)]
    plain = lambda: [n for n in names() if n != "blue card"]
    first = plain()
    assert first[-2:] == [first[-2], "jar"] and names().index("blue card") < names().index("jar")  # the card sits between them
    W.move(me, jar, -1)
    assert plain() == [*first[:-2], "jar", first[-2]]  # it went past the card, in one step
    W.move(me, jar, 1)
    assert plain() == first
    W.move(me, card, 1)
    W.move(me, card, -1)
    assert [n for n in names() if n == "blue card"] == ["blue card"] and plain() == first  # the only card: nowhere to go
