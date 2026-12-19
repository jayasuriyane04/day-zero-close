"""Rebuild allocations from immutable normalized records. No skill imports."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date

from .bank import COURIERS, INSURERS
from .core import advance
from .ledger import Ledger


@dataclass(frozen=True, slots=True)
class Verdict:
    status: str
    reason: str
    tier: str = "BLOCK"
    bank: str = ""
    due: str = ""

    def __post_init__(self):
        if self.status == "CLOSED":
            raise PermissionError("Only the guard may close")


def issue(reason, due="", bank="", tier="BLOCK"):
    return Verdict("EXCEPTION", reason, tier, bank, due)


def route(provider, ref):
    """A reference may only reach bank lines of its own payment route."""
    if provider in ("pinelab", "razorpay_pos"):
        return "@" in ref and not ref.startswith("cash:")
    if provider == "offlinecash":
        return ref.startswith("cash:")
    if provider in INSURERS:
        return ref == provider
    return "@" not in ref and ref not in INSURERS and (provider == "cod" or ref not in COURIERS)


def pending(reason, due):
    return Verdict("PENDING", reason, "BLOCK", "", due)


class Guard:
    def __init__(self, bank, records, locked=(), sources=None, parcels=None):
        self.bank = bank
        self.sources = sources
        self.parcels = parcels or {}
        self.invalid = set()
        self.tenders = Counter()
        if sources is not None:
            # The guard's own copy of the payment feed. It never asks a skill what was paid.
            self.tenders.update(
                sources.execute("select oid,id,provider,mode,amount,created from tender")
            )
            self.invalid.update(
                r[0]
                for r in sources.execute("""with sales as (
              select oid,sum(gross) gross,sum(sc) sc,sum(gross is null or sc is null or oid='') bad,
              count(distinct day) days from item where state='DISPATCHED' group by oid
            ), payments as (select oid,sum(amount) total,sum(amount is null) bad,
              sum(case when provider='sc' then amount else 0 end) sc from tender group by oid)
            select sales.oid from sales left join payments using(oid)
            where sales.bad or days<>1 or payments.bad or gross<>total or sales.sc<>payments.sc""")
            )
        self.ledger = Ledger()
        self.__cap = self.ledger.bind(self)
        self.locked = locked
        self.batches = defaultdict(list)
        self.by_txn = Counter()
        self.used = set()
        self.checked = {}
        for r in records:
            self.batches[r.key].append(r)
            self.by_txn[r.provider, r.txn] += 1
        self.nets = {k: sum(r.net for r in g) for k, g in self.batches.items()}
        self.claims = Counter()
        for (p, k, d), net in self.nets.items():
            if not d or not route(p, k):
                continue
            for b in bank.candidates(k, d, net):
                self.claims[b.id] += 1
                bank.accounts[p].add(b.account)

    def __close(self, reason, bank="", due=""):
        obj = Verdict("VERIFIED", reason, "AUTO", bank, due)
        object.__setattr__(obj, "status", "CLOSED")
        return obj

    def authentic(self, t):
        if self.sources is None:
            return True
        if t.oid in self.invalid:
            return False
        if t.provider == "payzero" and not t.file:
            return (
                self.sources.execute(
                    "select sum(gross) from item where oid=? and state='DISPATCHED'", (t.oid,)
                ).fetchone()[0]
                == 0
            )
        return self.tenders[t.oid, t.id, t.provider, t.mode, t.amount, t.created] == 1

    def noncash(self, t, kind):
        if not self.authentic(t):
            return issue("Unverified tender")
        if t.day in self.locked:
            return issue("Period locked")
        if kind == "Store credit" and t.provider == "sc" and t.amount >= 0:
            return self.__close(kind)
        if kind == "Zero value" and t.amount == 0:
            return self.__close(kind)
        if (
            kind == "Returned to origin"
            and t.provider == "cod"
            and t.rto
            and self.parcels.get(t.oid, ("", "", ""))[2] == "RTO"
        ):
            return self.__close(kind)
        return issue("Non-cash evidence missing")

    def verify_batch(self, key, claimed_id=None, amount=None):
        if key not in self.batches:
            return issue("Settlement does not exist")
        p, k, d = key
        group = self.batches[key]
        net = sum(r.gross - r.fee for r in group)
        due = advance(d, 1, self.bank.holidays) if d and p in ("cred", "pinelab", "plural") else d
        if not d or not k:
            return issue("Missing batch reference")
        if not route(p, k):
            return issue("Reference belongs to another payment route", due)
        lines = self.bank.candidates(k, d, net)
        if len(lines) > 1:
            return issue("Duplicate or ambiguous bank credit", due)
        if not lines:
            if p == "cod" and not self.bank.missing(p, due):
                due = advance(d, 1, self.bank.holidays)
            if due > self.bank.asof:
                return pending("Not due yet", due)
            if self.bank.missing(p, due):
                return pending("Statement not received", due)
            return issue("Bank credit missing" if net else "Zero net batch without bank line", due)
        b = self.bank.lines.get(lines[0].id)
        if not b or (claimed_id is not None and b.id != claimed_id):
            return issue("Bank evidence does not exist", due)
        if amount is not None and amount != net:
            return issue("Altered batch amount", due)
        if self.claims[b.id] != 1:
            return issue("Bank line claimed more than once", due, b.id)
        if not b.valid:
            return issue("Bank statement does not balance", due, b.id)
        if (
            b.day > self.bank.asof
            or b.day < d
            or (date.fromisoformat(b.day) - date.fromisoformat(d)).days > 10
        ):
            return issue("Impossible bank date", due, b.id)
        if p != "cod" and any(self.by_txn[r.provider, r.txn] != 1 for r in group):
            return issue("Duplicate settlement row", due, b.id)
        if any(
            r.provider not in ("cod", "offlinecash", "medibuddy", "visithealth", "visionsure")
            and r.fee != r.expected
            for r in group
        ):
            return issue("Contract fee mismatch", due, b.id)
        if any(r.net != r.gross - r.fee or (r.issue and p != "cod") for r in group):
            return issue("Batch contains invalid rows", due, b.id)
        if b.amount != net:
            return issue(
                "Bank amount within tolerance" if abs(b.amount - net) <= 100 else "Bank amount mismatch",
                due,
                b.id,
                "ASK" if abs(b.amount - net) <= 100 else "BLOCK",
            )
        try:
            self.ledger.post(b.id, net, "|".join(key), self.__cap)
        except PermissionError as e:
            return issue(str(e), due, b.id)
        return self.__close("Bank verified", b.id, due)

    def decide(self, t, r):
        if t.day in self.locked:
            return issue("Period locked")
        if not self.authentic(t):
            return issue("Unverified tender")
        if r not in self.batches.get(r.key, ()):
            return issue("Settlement does not exist")
        if (t.oid, t.provider, t.mode) != (r.oid, r.provider, r.mode):
            return issue("Settlement identity mismatch")
        if (r.provider, r.txn) in self.used or self.by_txn[r.provider, r.txn] != 1:
            return issue("Duplicate settlement row", r.date)
        if r.issue:
            return issue(r.issue, r.due)
        if t.amount != r.gross:
            return issue("Payment amount mismatch", r.due)
        if r.provider == "cod" and (not r.txn or self.parcels.get(t.oid, ("",))[0] != r.txn):
            return issue("Parcel missing")
        if not r.date or r.date < t.created or r.date > self.bank.asof:
            return issue("Impossible settlement date", r.due)
        if r.key not in self.checked:
            self.checked[r.key] = self.verify_batch(r.key)
        v = self.checked[r.key]
        if v.status == "CLOSED":
            self.used.add((r.provider, r.txn))
        return v

    @staticmethod
    def balance(sales, totals):
        if sales != sum(totals.values()):
            raise ArithmeticError("Day does not balance")

    @staticmethod
    def order_status(statuses):
        return next(s for s in ("EXCEPTION", "NOT_COVERED", "PENDING", "CLOSED") if s in statuses)
