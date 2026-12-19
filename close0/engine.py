import re
from collections import Counter, defaultdict
from dataclasses import replace

from .bank import Statements
from .core import AS_OF, OUT, file_day
from .guard import Guard, Verdict, issue, pending
from .ingest import load_orders
from .intake import Intake
from .skills import cash, cod, gateway, insurance, order, refund


class Engine:
    def __init__(self, root, output=OUT, asof=AS_OF, locked=(), *, base=None, source=None):
        self.root = root
        self.intake = Intake(base.intake.parsed if base is not None else {})
        self.unreadable = defaultdict(set)
        self.db = source if source is not None else load_orders(root, output, self.intake)
        self.historical = base is not None
        self.deferred = {}
        self.refund_pending = {}
        self.asof = asof
        self.holidays = {
            self.intake.day(r["date"], f, i, "date")
            for f, i, r in self.intake.rows(root, "mdr/bank_holidays.csv", ("date",))
        }
        self.bank = Statements(root, self.holidays, asof, self.intake)
        self.table = gateway.rules(root, self.intake)
        self.files = defaultdict(set)
        self.manual = {
            r["orderId"]: (f, i)
            for f, i, r in self.intake.rows(root, "cms_pos/missing_credit_upload/*.csv", ("orderId",))
            if not self.historical or not (stamp := re.search(r"\d{4}-\d{2}", f)) or stamp[0] <= asof[:7]
        }
        if self.historical:
            self.records = [
                r
                for r in base.records
                if r.provider in gateway.LAYOUTS and r.date <= asof and file_day(r.file) <= asof
            ]
            for p, days in base.files.items():
                self.files[p].update(d for d in days if d <= asof)
            for p, days in base.unreadable.items():
                self.unreadable[p].update(d for d in days if d <= asof)
        else:
            self.records = list(
                gateway.read(
                    root, self.holidays, asof, self.files, self.table, self.intake, self.unreadable
                )
            )
        self.links = [
            (oid, "manual override", oid, f, i, "Finance override · independent evidence required")
            for oid, (f, i) in self.manual.items()
        ]
        self.parcels = {}
        self.problems = {}
        self.refund_issues = {}
        for module in (cash, cod, insurance):
            self.records.extend(module.read(self))
        if self.historical:
            cohort = {r[0] for r in self.db.execute("select oid from cohort")}
            self.links = [r for r in self.links if r[0] in cohort]
            self.links.extend(
                r for r in base.links if r[1] == "wallet" and r[0] in cohort and file_day(r[3]) <= asof
            )
        else:
            cash.wallet(self)
        self.by_order = defaultdict(list)
        for r in self.records:
            if r.gross >= 0:
                self.by_order[r.oid, r.provider, r.mode].append(r)
        self.guard = Guard(self.bank, self.records, locked, self.db, self.parcels)
        refund.audit(self)
        if self.historical:
            self.records = [r for r in self.records if r.oid in cohort]
        self.daily = defaultdict(Counter)
        self.sales = Counter()
        self.totals = Counter()
        self.reasons = Counter()

    def check(self, t, problem):
        rs = self.by_order.get((t.oid, t.provider, t.mode), [])
        r = rs[0] if rs else None
        if t.oid in self.manual:
            return issue("Manual override", tier="ASK"), r
        if problem:
            if self.historical and problem == "Payment record missing" and t.day == self.asof:
                return pending("Payment file not received", ""), None
            return issue(problem), r
        if t.provider == "sc":
            return self.guard.noncash(t, "Store credit"), None
        if t.amount == 0:
            return self.guard.noncash(t, "Zero value"), None
        if t.provider == "franchisecredit":
            return Verdict("NOT_COVERED", "Franchise credit · no bank collection due"), None
        if t.provider == "storecash":
            return Verdict("NOT_COVERED", "Franchise cash · wallet only"), None
        if (t.oid, t.provider) in self.deferred:
            return self.deferred[t.oid, t.provider], None
        if t.provider == "cod":
            if t.oid in self.problems:
                return issue(self.problems[t.oid]), r
            if self.historical and (t.oid not in self.parcels or not self.parcels[t.oid][1]):
                return pending("Awaiting delivery", ""), None
            if t.oid not in self.parcels:
                return issue("Delivery record missing"), r
            _awb, due, state, value, partner = self.parcels[t.oid]
            if value != t.amount:
                return issue("Parcel amount mismatch", due), r
            if state == "RTO" and not rs and due and due <= self.asof:
                return self.guard.noncash(replace(t, rto=True), "Returned to origin"), None
            if not rs:
                if not due or due > self.asof:
                    return pending("Delivery or remittance not due", due or self.asof), None
                if due in self.unreadable[partner]:
                    return pending("Remittance file unreadable", due), None
                return issue("Remittance missing", due), None
            if len(rs) > 1:
                return issue("Duplicate remittance", due), r
            if r.issue == "Courier amount within tolerance":
                return issue(r.issue, due, tier="ASK"), r
        if t.mode == "INSURANCE" and t.oid in self.problems:
            return issue(self.problems[t.oid]), r
        if t.mode == "INSURANCE" and not r:
            return issue("Vendor invoice missing"), None
        if t.provider == "offlinecash" and not r:
            if self.historical and cash.report_due(t.day) > self.asof:
                return pending("Cash report not received", cash.report_due(t.day)), None
            return issue("Cash order line missing"), None
        if r and r.date > self.asof:
            return pending("Not due yet", r.date), None if self.historical else r
        if len(rs) > 1:
            return issue("Duplicate settlement row", r.date), r
        if r:
            if t.mode == "INSURANCE" and t.amount != r.gross and abs(t.amount - r.gross) <= 100:
                return issue("Insurance rounding difference", r.date, tier="ASK"), r
            return self.guard.decide(t, r), r
        if t.provider in gateway.LAYOUTS:
            _, due = gateway.terms(self.table, t.provider, t.mode, t.created, t.amount, self.holidays)
            if due > self.asof:
                return pending("Not due yet", due), None
            if due in self.unreadable[t.provider]:
                return pending("Gateway file unreadable", due), None
            if due not in self.files[t.provider]:
                return pending("Gateway file not received", due), None
            return issue("Settlement row missing", due), None
        return Verdict("NOT_COVERED", "No settlement route"), None

    def run(self, month=""):
        for oid, d, ch, gross, ts, problem in order.orders(self.db, month, self.asof):
            outcome = [(t, *self.check(t, problem)) for t in ts]
            if oid in self.refund_issues:
                msg = self.refund_issues[oid]
                if msg == "Statement not received":
                    msg = "Refund statement not received"
                outcome = [
                    (
                        t,
                        (pending(msg, v.due) if "statement" in msg else issue(msg))
                        if v.status == "CLOSED"
                        else v,
                        r,
                    )
                    for t, v, r in outcome
                ]
            elif oid in self.refund_pending:
                outcome = [
                    (t, self.refund_pending[oid] if v.status == "CLOSED" else v, r)
                    for t, v, r in outcome
                ]
            status = self.guard.order_status({v.status for _, v, _ in outcome})
            self.sales[d] += gross
            self.totals[status] += 1
            for t, v, r in outcome:
                self.reasons[v.reason] += 1
                self.daily[d][v.status] += gross if problem and len(ts) == 1 else (t.amount or 0)
            if problem and len(ts) > 1:
                self.daily[d]["EXCEPTION"] += gross - sum(t.amount or 0 for t in ts)
            yield oid, d, ch, gross, status, outcome
        for d, sales in self.sales.items():
            self.guard.balance(sales, self.daily[d])


if __name__ == "__main__":
    import sys
    from pathlib import Path

    e = Engine(Path("data/lenskart"))
    for o in e.run(sys.argv[1] if len(sys.argv) > 1 else ""):
        pass
    print(e.totals, len(e.daily), e.reasons)
