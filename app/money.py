"""Money is a whole number of the smallest unit (cents), everywhere. Only this file turns it into text and back."""
import re

from .errors import Problem

CURRENCIES = {  # code: (symbol, decimals)
    "EUR": ("€", 2), "USD": ("$", 2), "GBP": ("£", 2), "CHF": ("CHF", 2), "TRY": ("₺", 2), "SEK": ("kr", 2), "NOK": ("kr", 2),
    "DKK": ("kr", 2), "PLN": ("zł", 2), "CZK": ("Kč", 2), "HUF": ("Ft", 2), "RON": ("lei", 2), "JPY": ("¥", 0),
    "CAD": ("CA$", 2), "AUD": ("A$", 2)}
MAX = 10 ** 13


def decimals(currency: str) -> int:
    return CURRENCIES.get(currency, ("", 2))[1]


def symbol(currency: str) -> str:
    return CURRENCIES.get(currency, (currency, 2))[0]


def plain(amount: int, currency: str = "EUR", fmt: str = "eu", group: bool = True) -> str:
    """1234567 -> '12.345,67' (eu) or '12,345.67' (us)."""
    d = decimals(currency)
    whole, cents = divmod(abs(amount), 10 ** d)
    text = f"{whole:,}" if group else str(whole)
    if d:
        text += f".{cents:0{d}d}"
    if fmt == "eu":
        text = text.translate(str.maketrans(",.", ".,"))
    return ("−" if amount < 0 else "") + text


def show(amount: int, currency: str = "EUR", fmt: str = "eu", sign: bool = False) -> str:
    mark = "−" if amount < 0 else "+" if sign and amount > 0 else ""
    text, sym = plain(abs(amount), currency, fmt), symbol(currency)
    return f"{mark}{sym}{text}" if fmt == "us" and len(sym) == 1 else f"{mark}{text}\u00a0{sym}"  # $1,234.56 · 1.234,56 €


def split_evenly(total: int, n: int) -> list[int]:
    """Shares that always add up exactly. The cents left over go one each to the first shares, as PayPal and most
    lenders do it: 369,29 in three is 123,10 + 123,10 + 123,09."""
    each, left = divmod(total, n)
    return [each + 1] * left + [each] * (n - left)


def _number(text: str, currency: str, fmt: str) -> int:
    dec, grp = (",", ".") if fmt == "eu" else (".", ",")
    s = re.sub(r"[\s\u00a0'’]", "", text)
    if dec not in s and s.count(grp) == 1 and len(s.split(grp)[1]) != 3:
        s = s.replace(grp, dec)  # "3.50" typed by someone whose decimals are commas: clear enough
    if grp in s:
        head = s.split(dec)[0]
        if not re.fullmatch(r"\d{1,3}(" + re.escape(grp) + r"\d{3})+", head):
            raise Problem(f"“{text.strip()}” doesn't look like an amount.")
        s = s.replace(grp, "", ) if grp not in s[len(head):] else s
    m = re.fullmatch(r"(\d*)(?:" + re.escape(dec) + r"(\d*))?", s)
    if not m or not (m[1] or m[2]):
        raise Problem(f"“{text.strip()}” doesn't look like an amount.")
    d = decimals(currency)
    cents = m[2] or ""
    if len(cents) > d:
        raise Problem(f"“{text.strip()}” has too many decimals.")
    return int(m[1] or 0) * 10 ** d + int((cents or "0").ljust(d, "0") if d else 0)


def parse(text, currency: str = "EUR", fmt: str = "eu", *, zero: bool = False, negative: bool = False) -> int:
    """'1.234,56', '3,50' or a small sum like '45+30-5' -> cents. Refuses anything it isn't sure about."""
    s = str(text or "").strip().replace("−", "-")
    for sym in {symbol(currency), currency}:
        s = s.replace(sym, "")
    s = s.strip()
    if not s:
        raise Problem("how much? The amount is missing.")
    total, sign, first = 0, 1, True
    for part in re.split(r"([+-])", s):
        if part in "+-" and part:
            if not first and pending is None:
                raise Problem(f"“{s}” doesn't look like an amount.")
            sign, pending, first = (1 if part == "+" else -1), None, False
        elif part.strip():
            pending = _number(part, currency, fmt)
            total, first = total + sign * pending, False
        elif first:
            pending = None
    if pending is None:
        raise Problem(f"“{s}” doesn't look like an amount.")
    if total == 0 and not zero:
        raise Problem("the amount can't be zero.")
    if total < 0 and not negative:
        raise Problem("the amount can't be below zero.")
    if abs(total) > MAX:
        raise Problem("that's more money than Kutup can count.")
    return total
