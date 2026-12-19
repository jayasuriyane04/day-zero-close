import json
import os
import re
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from functools import lru_cache
from pathlib import Path

OUT = Path("out")
AS_OF = os.getenv("AS_OF", "2027-01-31")
IST = timezone(timedelta(hours=5, minutes=30))
DAY = timedelta(days=1)


GROUPED = re.compile(r"\d{1,3}(?:,\d{2,3})*,\d{3}(?:\.\d+)?", re.ASCII)
PLAIN = re.compile(r"\d+(?:\.\d*)?|\.\d+", re.ASCII)
CURRENCY = re.compile(r"^(-?)\s*(?:₹|rs\.?|inr)\s*", re.IGNORECASE)


def money(s):
    """Exact paise, or None for a blank. Anything else unreadable raises ValueError."""
    if s is None:
        return None
    t = s = s.strip()
    if not t:
        return None
    sign = 1
    if not (t[0].isdigit() and t.isascii() and "," not in t):
        t = CURRENCY.sub(r"\1", t)
        if t.startswith("(") and t.endswith(")"):
            sign, t = -1, t[1:-1].strip()
        elif t[:1] in ("-", "+"):
            sign, t = (-1 if t[0] == "-" else 1), t[1:]
        if GROUPED.fullmatch(t):
            t = t.replace(",", "")
        elif re.fullmatch(r"\d+,\d{1,2}", t):
            t = t.replace(",", ".")
    if not PLAIN.fullmatch(t):
        raise ValueError(f"Unreadable amount {s[:40]!r}")
    whole, _, part = t.partition(".")
    if part[2:].strip("0"):
        raise ValueError("Fractional paise")
    return sign * (int(whole or 0) * 100 + int((part + "00")[:2]))


def rounded(x):
    return int(x.quantize(Decimal(1), rounding=ROUND_HALF_UP))


@lru_cache(1 << 16)
def day(s):
    """ISO date in India, or "" for a blank. An impossible date raises ValueError."""
    s = (s or "").strip()
    if not s:
        return ""
    try:
        if s.isdigit() and len(s) in (10, 13):
            return datetime.fromtimestamp(int(s[:-3] if len(s) == 13 else s), IST).date().isoformat()
        if s.endswith(" UTC"):
            s = s[:-4] + "Z"
        if s.endswith("Z"):
            return datetime.fromisoformat(s).astimezone(IST).date().isoformat()
        if s.isdigit() and len(s) == 8:
            s = s[:4] + "-" + s[4:6] + "-" + s[6:]
        elif s[2:3] in ("/", "-", "."):
            year = s[6:10].strip()
            s = (year if len(year) == 4 else "20" + year) + "-" + s[3:5] + "-" + s[:2]
        return date.fromisoformat(s[:10]).isoformat()
    except (ValueError, OverflowError, OSError):
        raise ValueError(f"Unreadable date {s[:40]!r}") from None


def advance(when, count, holidays):
    d = date.fromisoformat(when)
    while count or d.isoformat() in holidays or d.weekday() == 6:
        d += DAY
        if count and d.isoformat() not in holidays and d.weekday() != 6:
            count -= 1
    return d.isoformat()


def file_day(name):
    """Arrival date written in the path, or "" when the name carries none."""
    m = re.search(r"\d{4}-\d\d-\d\d", name)
    return m[0] if m else ""


def filename_date(name):
    if not (d := file_day(name)):
        raise ValueError("No date in the file name " + name)
    return d


def emit(path, item):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf8") as f:
        f.write(json.dumps(item, default=str) + "\n")
