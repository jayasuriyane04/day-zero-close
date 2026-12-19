from collections import defaultdict
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Tender:
    id: str
    oid: str
    provider: str
    mode: str
    amount: int
    created: str
    file: str
    line: int
    state: str
    day: str
    rto: bool = False


def orders(db, month, asof):
    tenders = defaultdict(list)
    for r in db.execute("select * from tender"):
        tenders[r[1]].append(r)
    oms = {r[0] for r in db.execute("select oid from oms")}
    for (
        oid,
        d,
        ch,
        gross,
        sc,
        n,
        bad,
    ) in db.execute("""select oid,min(day),channel,sum(gross),sum(sc),count(distinct day),
      sum(gross is null or sc is null) from item where state='DISPATCHED' group by oid"""):
        if not d.startswith(month) or d > asof:
            continue
        gross = gross or 0
        ts = [Tender(*r, d) for r in tenders.get(oid, [])]
        bulk = ch.endswith("Bulk")
        problem = ""
        if not oid or bad:
            problem = "Sales amount or order number unreadable"
        elif n != 1:
            problem = "Dispatched on more than one day"
        elif oid not in oms:
            problem = "OMS order missing"
        elif any(t.state == "UNREADABLE" for t in ts):
            problem = "Payment record unreadable"
        elif not ts and not bulk and gross:
            problem = "Payment record missing"
        elif ts and (
            any(t.amount is None for t in ts)
            or sum(t.amount for t in ts) != gross
            or sum(t.amount for t in ts if t.provider == "sc") != sc
        ):
            problem = "Sales and tenders disagree"
        if not ts:
            ts = [
                Tender(
                    oid + "-invoice",
                    oid,
                    "franchisecredit" if bulk else "payzero" if not gross else "unknown",
                    "CREDIT",
                    gross,
                    d,
                    "",
                    0,
                    "",
                    d,
                )
            ]
        yield oid, d, ch, gross, ts, problem
