import json

from .llm import call


def review(item):
    evidence = {k: item[k] for k in ("oid", "provider", "reason")}
    evidence["ids"] = [item[k] for k in ("oid", "id", "txn", "bank") if item[k]]
    claim, h = call("investigator", evidence=evidence)
    verdict, v = call("verifier", claim=claim, evidence=evidence)
    return {"claim": claim if verdict == "supported" else None, "verdict": verdict, "hashes": [h, v]}


def monitor(audit, stats, db, trace):
    prior = next(
        (
            s
            for s in (json.loads(r[0]) for r in audit.execute("select stats from runs order by id desc"))
            if s["month"] == stats["month"]
        ),
        None,
    )
    alerts = []
    if prior:
        if prior["orders"] != stats["orders"]:
            alerts.append(f"Order count changed from {prior['orders']:,} to {stats['orders']:,}")
        for label, key in [("Statement gaps", "gaps"), ("Bank checks", "errors")]:
            if prior[key] != json.loads(json.dumps(stats[key])):
                alerts.append(f"{label} changed from {len(prior[key])} to {len(stats[key])}")
        old = prior["statuses"].get("CLOSED", 0) / prior["orders"]
        new = stats["statuses"].get("CLOSED", 0) / stats["orders"]
        if old != new:
            alerts.append(f"Closed share changed from {old:.3%} to {new:.3%}")
        for reason in sorted(set(stats["reasons"]) | set(prior["reasons"])):
            n = stats["reasons"].get(reason, 0)
            last = prior["reasons"].get(reason, 0)
            if n != last and reason != "Bank verified":
                alerts.append(f"{reason} · {last} → {n}")
    if stats["intake"]["count"]:
        alerts.append(
            f"{stats['intake']['count']} source problems quarantined in {stats['intake']['files']} files"
        )
    if stats["gaps"]:
        alerts.append(f"{len(stats['gaps'])} account statements missing")
    db.row_factory = __import__("sqlite3").Row
    groups = db.execute(
        "select *,count(*) as cases,max(amount) as biggest from decisions where status='EXCEPTION' group by provider,reason"
    ).fetchall()
    for row in groups:
        result = review(dict(row))
        trace.step(
            "investigator",
            order=row["oid"],
            provider=row["provider"],
            cause=row["reason"],
            cases=row["cases"],
            input=result["hashes"][0],
        )
        trace.step("verifier", order=row["oid"], verdict=result["verdict"], input=result["hashes"][1])
    stats["groups"] = len(groups)
    stats["alerts"] = alerts
    trace.step("monitor", alerts=alerts)
