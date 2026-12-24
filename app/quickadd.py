"""One-line entry: "3,50 coffee", "45,50 groceries @card #home yesterday", "+1200 salary".

It only fills in the form; the person sees what was understood before anything is saved."""
import re
from datetime import date, timedelta

from . import categories as C
from . import wallets as W
from .errors import Problem
from .scope import Scope, fold

DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def _date(word: str, today: date) -> date | None:
    if word in ("today", "yesterday"):
        return today - timedelta(days=word == "yesterday")
    if word in DAYS or word in [d[:3] for d in DAYS]:  # the last one that has been (today counts)
        want = next(i for i, d in enumerate(DAYS) if d.startswith(word[:3]))
        return today - timedelta(days=(today.weekday() - want) % 7)
    m = re.fullmatch(r"(\d{4})-(\d\d?)-(\d\d?)", word)
    try:
        if m:
            return date(int(m[1]), int(m[2]), int(m[3]))
        if m := re.fullmatch(r"(\d\d?)[/.](\d\d?)[/.](\d{4})", word):  # with the year, so it can't be an amount
            return date(int(m[3]), int(m[2]), int(m[1]))
    except ValueError:
        pass
    return None


def guess_category(me: Scope, text: str, kind: str) -> int | None:
    """The category last used for this payee, or one with this name."""
    key = fold(text)
    if not key:
        return None
    last = me.row("""SELECT t.kind, (SELECT s.category_id FROM tx_split s WHERE s.tx_id = t.id ORDER BY s.id LIMIT 1) AS category_id
                     FROM payee p JOIN tx t ON t.payee_id = p.id WHERE p.user_id = :me AND p.key = :k AND t.deleted_at IS NULL
                     AND t.kind IN ('expense','income') ORDER BY t.date DESC, t.id DESC LIMIT 1""", {"k": fold(" ".join(text.split())[:80])})  # (as categories.payee_id keeps it)
    if last and last["kind"] == kind and last["category_id"]:
        return last["category_id"]
    cats = C.list_categories(me, kind)
    for c in cats:
        if fold(c["name"]) == key:
            return c["id"]
    return next((c["id"] for c in cats if fold(c["name"]) in key.split()), None)


def understand(me: Scope, line: str) -> dict:
    """Form values for a line of text. Raises Problem when there's no amount in it."""
    out = {"kind": "expense", "amount": "", "date": me.today.isoformat()}
    accounts, tags, words = W.list_accounts(me), [], []
    for word in (line or "").strip()[:300].split():
        if word.startswith("#") and len(word) > 1:
            tags.append(word[1:])
        elif word.startswith("@") and len(word) > 1:
            key = fold(word[1:])
            hit = next((a for a in accounts if fold(a["name"]).replace(" ", "").startswith(key)), None) or \
                next((a for a in accounts if key in fold(a["name"]) or key in fold(W.KINDS[a["kind"]])), None)
            if not hit:
                raise Problem(f"I don't know the account {word}.")
            out["account_id"] = hit["id"]
        elif d := _date(word.lower(), me.today):
            out["date"] = d.isoformat()
        elif not out["amount"] and re.match(r"[+-]?[€$£₺]?\d", word):
            if word[0] == "+":
                out["kind"], word = "income", word[1:]
            me.parse(word.lstrip("-"))  # complains if it isn't an amount
            out["amount"] = word.lstrip("-").strip("€$£₺")
        else:
            words.append(word)
    if not out["amount"]:
        raise Problem("how much was it? Start with the amount, like “3,50 coffee”.")
    out["payee"], out["tags"] = " ".join(words), ", ".join(tags)
    out["category_id"] = guess_category(me, out["payee"], out["kind"])
    return out
