import argparse
import csv
import json
import os
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path

from . import graph, memory
from .core import AS_OF, OUT
from .engine import Engine
from .trace import Trace, now


def close(root, month="", out=OUT, asof=AS_OF, progress=None):
    """Build a run in its own folder. It becomes current only after every check passes."""
    from .models import Settings

    settings = Settings(asof=asof, month=month)
    asof = settings.asof.isoformat()
    root = Path(root).resolve()
    if not (root / "sales_report").exists():
        raise ValueError("Select the source folder containing sales_report")
    run = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    with closing(memory.connect(out)) as audit:
        folder = out / run
        folder.mkdir()
        trace = Trace(folder / "trace.jsonl")
        try:
            stats = build(root, month, out, asof, progress, run, folder, trace, audit)
        except Exception as e:
            # A failed run keeps its trace, so the reason can be opened afterwards.
            audit.rollback()
            # Guard refusals carry no errno. Operating system file errors do.
            blocked = isinstance(e, PermissionError) and e.errno is None
            trace.step("BLOCK" if blocked else "STOPPED", error=type(e).__name__, reason=str(e))
            if blocked:
                memory.record(audit, "BLOCK", "Rerun", "Guard", str(e), "Locked period", run)
            raise
        finally:
            trace.close()
        audit.execute("insert into runs values(?,?)", (run, json.dumps(stats)))
        (folder / "summary.json").write_text(json.dumps(stats, indent=2), encoding="utf8")
        (out / "current.tmp").write_text(run)
        os.replace(out / "current.tmp", out / "current")
        audit.commit()
    print(json.dumps({k: v for k, v in stats.items() if k != "history"}, indent=2), flush=True)
    return stats


def build(root, month, out, asof, progress, run, folder, trace, audit):
    from . import history
    from .agents.monitor import monitor
    from .period import verify

    trace.step("ingest", asof=asof)
    e = Engine(root, out, asof)
    with closing(e.db):
        duplicates = e.db.execute("select duplicates from meta").fetchone()[0]
        trace.step("source checks", duplicates=duplicates, gaps=e.bank.gaps, errors=e.bank.errors)
        with closing(graph.build(e, folder, trace, month)) as db:
            if not e.daily:
                raise ValueError("No sales for this period")
            duck = graph.export_duckdb(db, folder / "graph.duckdb")
            stats = {
                "run": run,
                "root": str(root),
                "asof": asof,
                "month": month,
                "orders": sum(e.totals.values()),
                "statuses": e.totals,
                "reasons": e.reasons,
                "days": len(e.daily),
                "balanced": True,
                "duplicates": duplicates,
                "gaps": e.bank.gaps,
                "errors": e.bank.errors,
                "storage": "DuckDB + SQLite" if duck else "SQLite",
                "at": now(),
                "cost": 0,
                "ai": "Local rules",
                "postings": db.execute("select count(*) from ledger").fetchone()[0],
                "intake": report_intake(e.intake.issues, folder, trace),
                "unclaimed": report_unclaimed(db, folder, trace),
            }
            stats["seconds"] = round(time.perf_counter() - trace.start, 3)
            stats["history"] = history.build(e, folder, trace, progress)
            monitor(audit, stats, db, trace)
            stats["regressions"] = saved_cases(audit, db)
    trace.step("saved cases", results=stats["regressions"])
    stats["seconds"] = round(time.perf_counter() - trace.start, 3)
    trace.step("checks complete", orders=stats["orders"], seconds=stats["seconds"])
    audit.execute("begin immediate")
    verify(audit, folder)
    trace.step("published", orders=stats["orders"])
    return stats


def saved_cases(audit, db):
    results = []
    for case in audit.execute("select * from actions where action='Save case'"):
        row = db.execute("select status,reason from decisions where id=?", (case["scope"],)).fetchone()
        results.append(
            {
                "id": case["scope"],
                "expected": case["pattern"],
                "observed": row[0] if row else "MISSING",
                "passed": bool(row and row[0] == case["pattern"]),
            }
        )
    return results


def write_csv(path, header, rows):
    with path.open("w", encoding="utf8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(header)
        writer.writerows(rows)


def report_intake(issues, folder, trace):
    """List every input we refused to trust."""
    write_csv(folder / "intake.csv", ["file", "line", "problem", "effect"], issues)
    for file, line, problem, effect in issues[:200]:
        trace.step("quarantine", source=file, line=line, problem=problem, effect=effect)
    return {"count": len(issues), "files": len({i[0] for i in issues}), "first": issues[:20]}


def report_unclaimed(db, folder, trace):
    """Money that reached the bank but that no closed order explains."""
    rows = db.execute(
        """select b.id,b.account,b.day,b.amount,b.narration,
           case when exists(select 1 from batches x where x.bank=b.id) then 'Batch held' else 'No settlement found' end
           from bank b where b.amount>0 and not exists(select 1 from ledger l where l.bank=b.id)
           and upper(b.narration) not like '%AUTO SWEEPOUT%'
           and upper(b.narration) not like '%CASH MANAGEMENT SERVICES%' order by b.amount desc,b.id"""
    ).fetchall()
    write_csv(
        folder / "unclaimed.csv", ["bank_line", "account", "day", "paise", "narration", "why"], rows
    )
    summary = {"lines": len(rows), "paise": sum(r[3] for r in rows)}
    trace.step("unclaimed credits", **summary)
    return summary


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("data", nargs="?", default="data/lenskart")
    p.add_argument("--month", default="")
    p.add_argument("--as-of", default=AS_OF)
    p.add_argument("--out", type=Path, default=OUT)
    args = p.parse_args()
    close(args.data, args.month, args.out, args.as_of)
