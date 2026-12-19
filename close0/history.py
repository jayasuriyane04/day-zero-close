"""Replay each dispatch month's evidence at its own calendar close."""

import calendar
import csv
import sqlite3
from contextlib import closing
from datetime import date

from . import graph
from .engine import Engine
from .trace import Trace


def month_end(month):
    year, number = map(int, month.split("-"))
    return date(year, number, calendar.monthrange(year, number)[1]).isoformat()


def month_sources(db, source, cutoff):
    # Work with the same frozen raw cache as the current run. Never read current verdicts.
    db.execute("attach database ? as src", (source.execute("pragma database_list").fetchone()[2],))
    month = cutoff[:7]
    db.execute(
        """create table cohort as select distinct oid from src.item
                  where state='DISPATCHED' and day between ? and ?""",
        (month + "-01", cutoff),
    )
    db.execute("create unique index cohort_oid on cohort(oid)")
    db.execute(
        """create table item as select i.* from cohort c cross join src.item i
                   on i.oid=c.oid where i.day<=?""",
        (cutoff,),
    )
    db.execute(
        """create table oms as select o.* from cohort c cross join src.oms o
                   on o.oid=c.oid where substr(o.file,instr(o.file,'date_partition=')+15,10)<=?""",
        (cutoff,),
    )
    db.execute(
        """create table tender as select t.id,t.oid,t.provider,t.mode,t.amount,
                  coalesce(x.event,t.created) as created,t.file,t.line,t.state
                  from cohort c cross join src.tender t on c.oid=t.oid
                  left join src.clocks x on x.kind='payment' and x.ref=t.id
                  where coalesce(x.published,t.created)<=? and t.created<=?""",
        (cutoff, cutoff),
    )
    # Keep the indexed clock lookup inside the cohort join. A clock-first plan
    # visits every order once for every refund in earlier months.
    db.execute(
        """create table refund as select r.oid,r.request,
                  case when x.published<=? then r.txn else '' end as txn,r.amount,
                  case when x.published<=? then r.state else 'AWAITING' end as state,
                  r.file,r.line,r.method,x.event as requested
                  from cohort c cross join src.refund r on c.oid=r.oid
                  cross join src.clocks x on x.kind='refund' and x.ref=r.request
                  where x.event<=?""",
        (cutoff, cutoff, cutoff),
    )
    for table in ("item", "oms", "tender", "refund"):
        db.execute(f"create index {table}_idx on {table}(oid)")
    db.commit()
    db.execute("detach database src")


def replay(base, folder, cutoff):
    folder.mkdir(parents=True)
    trace = Trace(folder / "trace.jsonl")
    try:
        with closing(sqlite3.connect(":memory:")) as source:
            month_sources(source, base.db, cutoff)
            e = Engine(base.root, asof=cutoff, base=base, source=source)
            trace.step("month-end evidence", asof=cutoff, gaps=e.bank.gaps)
            with closing(graph.build(e, folder, trace, cutoff[:7])) as db:
                if db.execute("select count(*) from bank where day>?", (cutoff,)).fetchone()[0]:
                    raise ArithmeticError("Future statement in historical close")
                if db.execute("select count(*) from decisions where settled>?", (cutoff,)).fetchone()[0]:
                    raise ArithmeticError("Future settlement in historical close")
                days = [
                    dict(zip(("day", "sales", "closed", "pending", "exceptions", "uncovered", "n"), r))
                    for r in db.execute("select * from daily order by day")
                ]
                return {
                    "asof": cutoff,
                    "days": days,
                    "orders": sum(e.totals.values()),
                    "statuses": e.totals,
                    "pending": sum(r["pending"] for r in days),
                    "pending_tenders": db.execute(
                        "select count(*) from decisions where status='PENDING'"
                    ).fetchone()[0],
                }
    finally:
        trace.close()


def build(base, folder, trace, progress=None):
    snapshots = {}
    for month in sorted({d[:7] for d in base.daily}):
        cutoff = month_end(month)
        if cutoff > base.asof:
            continue
        if progress:
            progress("Replaying " + cutoff)
        result = replay(base, folder / "month-end" / month, cutoff)
        # Count again from the source. An order with a later dispatch day is not yet complete.
        invoiced = dict(
            base.db.execute(
                """select first,sum(gross) from (select min(day) first,sum(coalesce(gross,0)) gross
                from item where state='DISPATCHED' and day<=? group by oid) where first like ? group by first""",
                (cutoff, month + "%"),
            )
        )
        if {d["day"]: d["sales"] for d in result["days"]} != invoiced:
            raise ArithmeticError("Month-end invoices changed")
        snapshots[month] = result
        trace.step("month end", asof=cutoff, orders=result["orders"], pending=result["pending"])
    with (folder / "month-end.csv").open("w", encoding="utf8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            [
                "as_of",
                "orders",
                "pending_orders",
                "pending_tenders",
                "pending_paise",
                "current_pending_paise",
            ]
        )
        for month, s in snapshots.items():
            writer.writerow(
                [
                    s["asof"],
                    s["orders"],
                    s["statuses"].get("PENDING", 0),
                    s["pending_tenders"],
                    s["pending"],
                    sum(a["PENDING"] for d, a in base.daily.items() if d.startswith(month)),
                ]
            )
    return snapshots
