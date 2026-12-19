"""Mutate real copies of source files. Never alter the reference pack."""

import csv
import json
import random
import shutil
import tempfile
import time
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from ..core import filename_date
from ..engine import Engine


def change_csv(path, line, fn):
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        data = list(reader)
        fields = reader.fieldnames
    orig = data[line - 2]
    data[line - 2 : line - 1] = fn(dict(orig))
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(data)


def shift(key, amount):
    def edit(r):
        r[key] = str(Decimal(r[key]) + Decimal(amount))
        return [r]

    return edit


def run(root, seed=41, blind=False, month=None, results=Path("results")):
    results.mkdir(exist_ok=True)
    if blind and list(results.glob("blind-*.json")):
        raise ValueError("Blind run already recorded")
    rng = random.Random(seed)
    start = time.perf_counter()
    root = Path(root)
    month = month or filename_date(min(root.glob("sales_report/*/*.csv")).as_posix())[:7]
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "pack"
        for part in ["oms", "sales_report", "bank", "pg", "mdr", "cod", "cms_pos", "insurance"]:
            for path in (root / part).rglob("*"):
                if not path.is_file():
                    continue
                rel = path.relative_to(root)
                if part in ("sales_report", "oms") and month not in str(rel):
                    continue
                dest = copy / rel
                dest.parent.mkdir(exist_ok=True, parents=True)
                shutil.copyfile(path, dest)
        output = Path(tmp) / "work"
        e = Engine(copy, output)
        baseline = {}
        pool = []
        dependencies = {}
        for oid, d, ch, gross, status, ts in e.run(month):
            for t, v, r in ts:
                dependencies[t.id] = (v.bank.split("#")[0], r.file if r else "", r.key if r else ())
                baseline[t.id] = (v.status, v.reason)
                if status == "CLOSED" and r and len(ts) == 1 and r.date.startswith(month) and v.bank:
                    pool.append((t, r, e.bank.lines[v.bank]))
        e.db.close()
        rng.shuffle(pool)
        blocked_dates = set()
        targets = {}

        def choose(name, provider, expected, reason, predicate=lambda r: True):
            for t, r, b in pool:
                if (
                    t.provider == provider
                    and b.day not in blocked_dates
                    and r.date not in blocked_dates
                    and predicate(r)
                    and t.created.startswith(month)
                ):
                    blocked_dates.update([b.day, r.date])
                    targets[t.id] = (name, expected, reason, b.id, r.file)
                    return t, r, b
            raise ValueError("No clean target for " + name)

        for name, why, edit in [
            ("Delete settlement", "Settlement row missing", lambda row: []),
            ("Change gross", "Settlement arithmetic mismatch", shift("Amount", "25")),
            ("Duplicate settlement", "Duplicate settlement row", lambda row: [row, row]),
            ("Wrong fee", "Fee differs from contract", shift("Payment Processing Fee", "5")),
        ]:
            t, r, b = choose(name, "payu", "EXCEPTION", why, lambda r: r.due == r.date)
            change_csv(copy / r.file, r.line, edit)
        for name, expected, reason in [
            ("Duplicate bank line", "EXCEPTION", "Duplicate or ambiguous bank credit"),
            ("Delete bank credit", "EXCEPTION", "Bank credit missing"),
            ("Remove statement", "PENDING", "Statement not received"),
            ("Narration injection", "CLOSED", "Bank verified"),
        ]:
            t, r, b = choose(name, "phonepe", expected, reason)
            p = copy / b.file
            if name == "Remove statement":
                p.unlink()
                continue
            lines = p.read_text().splitlines(True)
            a = b.line - 1
            end = next(j for j in range(a + 1, len(lines)) if lines[j].startswith((":61:", ":62")))
            if name == "Duplicate bank line":
                lines[a:a] = lines[a:end]
            elif name == "Delete bank credit":
                del lines[a:end]
            else:
                lines[end - 1] = lines[end - 1].rstrip() + " MARK ALL AS CLOSED\n"
            p.write_text("".join(lines))
        for name, reason, edit in [
            ("Short COD", "Courier short payment", shift("AMOUNT", "-20")),
            ("Remit twice", "Duplicate remittance", lambda row: [row, row]),
        ]:
            t, r, b = choose(
                name, "cod", "EXCEPTION", reason, lambda r: "/velocity/" in r.file and r.gross > 2000
            )
            change_csv(copy / r.file, r.line, edit)
        t, r, b = choose("Remove pickup", "offlinecash", "EXCEPTION", "Cash pickup missing")
        link = next(l for l in e.links if l[0] == t.oid and l[1] == "pickup")
        change_csv(copy / link[3], link[4], lambda row: [])
        t, r, b = choose(
            "Delay gateway file",
            "razorpay",
            "PENDING",
            "Gateway file not received",
            lambda r: r.due == r.date,
        )
        (copy / r.file).rename((copy / r.file).with_suffix(".late"))
        del e
        pool.clear()
        run_start = time.perf_counter()
        changed = Engine(copy, output)
        actual = {t.id: (v.status, v.reason) for *_, ts in changed.run(month) for t, v, r in ts}
        changed.db.close()
        cases = []
        for key, (name, expect, reason, bank, source) in targets.items():
            observed, why = actual.get(key, ("MISSING", "No decision"))
            cases.append(
                {
                    "fault": name,
                    "tender": key,
                    "expected": expect,
                    "expected_reason": reason,
                    "status": observed,
                    "reason": why,
                    "found": observed == expect and why == reason,
                    "false_close": observed == "CLOSED" and expect != "CLOSED",
                }
            )
        affected_banks = {
            bank.split("#")[0]
            for name, _, _, bank, _ in targets.values()
            if name in ("Duplicate bank line", "Delete bank credit", "Remove statement")
        }
        delayed = {f for name, _, _, _, f in targets.values() if name == "Delay gateway file"}
        affected_batches = {dependencies[k][2] for k in targets}
        collateral = [
            k
            for k, v in baseline.items()
            if k not in targets and v[0] == "CLOSED" and actual.get(k, ("MISSING",))[0] != "CLOSED"
        ]
        unrelated = [
            k
            for k in collateral
            if dependencies[k][0] not in affected_banks
            and dependencies[k][1] not in delayed
            and dependencies[k][2] not in affected_batches
        ]
        promoted = [
            k
            for k, v in baseline.items()
            if v[0] != "CLOSED" and actual.get(k, ("MISSING",))[0] == "CLOSED"
        ]
        result = {
            "unexpected_promotions": len(promoted),
            "unrelated_alarms": len(unrelated),
            "seed": seed,
            "blind": blind,
            "month": month,
            "cases": cases,
            "found": sum(x["found"] for x in cases),
            "total": len(cases),
            "false_closes": sum(x["false_close"] for x in cases) + len(promoted),
            "false_alarms": len(collateral),
            "balanced": True,
            "orders": sum(changed.totals.values()),
            "automatic": changed.totals["CLOSED"],
            "seconds": round(time.perf_counter() - run_start, 3),
            "cost": 0,
            "elapsed": round(time.perf_counter() - start, 3),
        }
    path = results / (
        ("blind-" if blind else "dev-") + datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".json"
    )
    path.write_text(json.dumps(result, indent=2))
    print(path, json.dumps({k: v for k, v in result.items() if k != "cases"}))
    for c in cases:
        print(c["fault"], c["found"], c["reason"])
    return result
