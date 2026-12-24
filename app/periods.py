"""Dates: months that may start on payday, and payments that repeat."""
import calendar
import re
from datetime import date, timedelta

from .errors import Problem

MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")


def parse_date(text, what: str = "the date") -> date:
    try:
        d = date.fromisoformat(str(text or "").strip())
    except ValueError:
        raise Problem(f"{what} doesn't look right.")
    if not 1990 <= d.year <= 2100:
        raise Problem(f"{what} is too far away.")
    return d


def add_months(year: int, month: int, n: int) -> tuple[int, int]:
    i = year * 12 + month - 1 + n
    return i // 12, i % 12 + 1


def clamp(year: int, month: int, day: int) -> date:
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


class Period:
    """One budget month. With start_day 15, '2026-03' runs from 15 March to 14 April."""

    def __init__(self, key: str, start_day: int = 1):
        if not re.fullmatch(r"(19|20)\d\d-(0[1-9]|1[0-2])", key or ""):
            raise Problem("that month doesn't look right.")
        self.key, self.start_day = key, start_day
        y, m = int(key[:4]), int(key[5:])
        self.start = date(y, m, start_day)
        self.end = date(*add_months(y, m, 1), start_day) - timedelta(days=1)

    @classmethod
    def of(cls, d: date, start_day: int = 1) -> "Period":
        y, m = (d.year, d.month) if d.day >= start_day else add_months(d.year, d.month, -1)
        return cls(f"{y}-{m:02d}", start_day)

    def shift(self, n: int) -> "Period":
        y, m = add_months(int(self.key[:4]), int(self.key[5:]), n)
        return Period(f"{y}-{m:02d}", self.start_day)

    @property
    def name(self) -> str:
        return f"{MONTHS[int(self.key[5:]) - 1]} {self.key[:4]}"

    @property
    def month_name(self) -> str:
        return MONTHS[int(self.key[5:]) - 1]

    @property
    def range_text(self) -> str:
        """Only worth showing when the month doesn't start on the 1st."""
        return "" if self.start_day == 1 else f"{self.start.day} {self.start:%b} – {self.end.day} {self.end:%b}"

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1

    def __contains__(self, d: date) -> bool:
        return self.start <= d <= self.end

    def day_number(self, d: date) -> int:
        """How far into the month a date is: 0 before it starts, `days` once it's over."""
        return max(0, min(self.days, (d - self.start).days + 1))


def repeats(anchor: date, every: int, unit: str, start: date, end: date) -> list[date]:
    """Every date of a repeating payment between start and end (both included). Always counted from the original
    date, so the 31st becomes 28 February and then the 31st of March again."""
    out: list[date] = []
    if end < anchor:
        return out
    if unit in ("day", "week"):
        step = every * (7 if unit == "week" else 1)
        n = max(0, -(-(start - anchor).days // step))
        d = anchor + timedelta(days=n * step)
        while d <= end:
            out.append(d)
            d += timedelta(days=step)
        return out
    step = every * (12 if unit == "year" else 1)
    n = max(0, ((start.year - anchor.year) * 12 + start.month - anchor.month) // step)
    while True:
        d = clamp(*add_months(anchor.year, anchor.month, n * step), anchor.day)
        if d > end:
            return out
        if d >= start:
            out.append(d)
        n += 1


def off_weekend(d: date, shift: str) -> date:
    if shift == "none" or d.weekday() < 5:
        return d
    return d - timedelta(days=d.weekday() - 4) if shift == "before" else d + timedelta(days=7 - d.weekday())


def per_year(amount: int, every: int, unit: str) -> int:
    times = {"day": 365, "week": 52, "month": 12, "year": 1}[unit]
    return round(amount * times / every)


def every_text(every: int, unit: str) -> str:
    if every == 1:
        return {"day": "daily", "week": "weekly", "month": "monthly", "year": "yearly"}[unit]
    return f"every {every} {unit}s"
