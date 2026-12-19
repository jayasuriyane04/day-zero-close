import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from functools import lru_cache

from .core import DAY, advance
from .intake import Intake, SourceError, decode

PAGE = re.compile(r"(?ms)^:60[FM]:([CD])(\d{6})INR([\d,]+)\n(.*?)^:62[FM]:([CD])(\d{6})INR([\d,]+)")
# The mark is C or D, with a leading R when the bank reverses an earlier entry.
ENTRY = re.compile(r"(?ms)^:61:(\d{6})(?:\d{4})?(R?[CD])[A-Z]?([\d,]+)(.*?)(?=^:61:|\Z)")
COURIERS = ("delhivery", "bluedart")
INSURERS = ("medibuddy", "visithealth", "visionsure")


@lru_cache(None)
def iso(s, fmt="%y%m%d"):
    return datetime.strptime(s, fmt).date().isoformat()


@dataclass(frozen=True, slots=True)
class Bank:
    id: str
    account: str
    day: str
    amount: int
    text: str
    file: str
    line: int
    valid: bool


def signed(mark, s):
    """MT940 writes the decimal as a comma. Reversing a credit takes the money back out."""
    m = re.fullmatch(r"(\d+),(\d{0,2})", s)
    if not m:
        raise SourceError(f"Unreadable amount {s!r}")
    return (int(m[1]) * 100 + int((m[2] + "00")[:2])) * (-1 if mark in ("D", "RC") else 1)


def pages(raw, f):
    """Parse one statement file completely or raise. A partial statement proves nothing."""
    raw = raw.replace("\r\n", "\n").replace("\r", "\n")
    acct = re.search(r"^:25:(\S+)", raw, re.MULTILINE)
    if not acct:
        raise SourceError("No account number")
    opened = len(re.findall(r"(?m)^:60[FM]:", raw))
    found = list(PAGE.finditer(raw))
    if not opened or opened != len(re.findall(r"(?m)^:62[FM]:", raw)) or opened != len(found):
        raise SourceError("Incomplete or unreadable statement page")
    for m in found:
        sign, _start, opening, chunk, end_sig, end, closing = m.groups()
        lines = []
        for v in ENTRY.finditer(chunk):
            row = raw.count("\n", 0, m.start(4) + v.start()) + 1
            text = " ".join(v[4].replace(":86:", " ").split())
            lines.append((f + "#" + str(row), acct[1], iso(v[1]), signed(v[2], v[3]), text, f, row))
        if len(re.findall(r"(?m)^:61:", chunk)) != len(lines):
            raise SourceError("Unreadable statement line")
        number = re.findall(r"(?m)^:28C?:(\S+)", raw[: m.start()])
        identity = (acct[1], number[-1] if number else "", " ".join(m[0].split()))
        yield identity, (iso(end), m.start(), signed(sign, opening), signed(end_sig, closing), lines, f)


class Statements:
    def __init__(self, root, holidays, asof, intake=None):
        self.intake = intake = intake if intake is not None else Intake()
        self.by_key = defaultdict(list)
        self.lines = {}
        self.days = defaultdict(set)
        self.accounts = defaultdict(set)
        self.errors = []
        self.holidays = holidays
        self.asof = asof
        self.gaps = []
        ledger = defaultdict(list)
        seen = set()
        for p in sorted((root / "bank/mt940").glob("*")):
            if p.suffix.lower() not in (".txt", ".swt1"):
                continue
            f = p.relative_to(root).as_posix()
            try:
                parsed = intake.once(f, (), lambda p=p, f=f: list(pages(decode(p), f)))
            except ValueError as e:
                intake.note(f, 0, str(e), "Statement treated as not received")
                continue
            for identity, page in parsed:
                if page[0] > asof:
                    continue
                if identity in seen:
                    intake.note(f, 0, "Statement delivered twice", "Second copy ignored")
                    continue
                seen.add(identity)
                ledger[identity[0]].append(page)
        for acct, received in ledger.items():
            prev = None
            for d, _, op, cl, lines, f in sorted(received):
                valid = op + sum(v[3] for v in lines) == cl
                if not valid:
                    self.errors.append([f, "Page does not balance"])
                if prev and prev[1] != op:
                    gap = advance(prev[0], 1, holidays) < d
                    self.errors.append([f, "Opening after gap" if gap else "Opening balance mismatch"])
                    if not gap:
                        valid = False
                self.days[acct].add(d)
                prev = d, cl
                for fields in lines:
                    b = Bank(*fields, valid)
                    if b.day > asof:
                        continue
                    self.lines[b.id] = b
                    self.index(b)
            dt = date.fromisoformat(min(self.days[acct]))
            while dt.isoformat() <= asof:
                ds = dt.isoformat()
                if dt.weekday() != 6 and ds not in holidays and ds not in self.days[acct]:
                    self.gaps.append((acct, ds))
                dt += DAY

    def index(self, b):
        s = b.text.upper()
        if "AUTO SWEEPOUT" in s or "CASH MANAGEMENT SERVICES" in s:
            return
        keys = set()
        m = re.search(r"(\w+)TERMINAL.*?(\d\d/\d\d/\d\d)", s)
        v = re.search(r"CR\.VOUCHER PROCESSED - (\w+) - (\d{6})", s)
        c = re.search(r"CSH/\w+\s*-(\d\d)/(\d\d)-\w+\s+(\d{3,})", s)
        if m or v:
            try:
                when = iso(m[2], "%d/%m/%y") if m else iso(v[2], "%d%m%y")
            except ValueError:
                self.intake.note(b.file, b.line, "Impossible date in narration", "Line left unmatched")
                return
            keys.add((m or v)[1] + "@" + when)
        elif c:
            keys.add("cash:" + c[3] + "@" + b.day[:4] + "-" + c[2] + "-" + c[1])
        else:
            keys.update(re.findall(r"(?<![A-Z0-9])[A-Z0-9]{7,}(?![A-Z0-9])", s))
            keys.update(re.findall(r"EASEBUZZ-[\d-]+", s))
            keys.update(re.findall(r"NTRF([A-Z0-9]+)//", s))
            for partner in ("BLUE DART", "DELHIVERY", "MEDIBUDDY", "VISION SURE", "VISIT HEALTH"):
                if partner in s:
                    keys.add(partner.replace(" ", "").lower())
        for k in keys:
            self.by_key[k].append(b)

    def candidates(self, ref, d, net):
        found = self.by_key.get(ref, [])
        if ref in COURIERS:
            near = [
                b for b in found if abs((date.fromisoformat(b.day) - date.fromisoformat(d)).days) <= 10
            ]
            match = [b for b in near if b.amount == net]
            # No reference to tell them apart: a matching debit may have taken this credit back.
            return match and match + [b for b in near if net > 0 and b.amount == -net]
        if ref in INSURERS:
            return [b for b in found if b.day[:7] == d[:7]]
        return found

    def missing(self, provider, d):
        accounts = self.accounts.get(provider) or set(self.days)
        return not accounts or any(d not in self.days[a] for a in accounts)
