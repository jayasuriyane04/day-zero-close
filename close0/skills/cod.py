from datetime import date, timedelta

from ..core import advance, day, file_day, money
from .gateway import Settlement


def due_date(delivery: str, rule: dict, holidays: set) -> str:
    d = date.fromisoformat(day(delivery)) + timedelta(days=int(rule["lag_days"]))
    schedule = rule["remit_days"]
    if schedule != "DAILY":
        days = {int(x) for x in schedule.split(",")}
        if not days.intersection(range(7)):
            raise ValueError("Invalid courier calendar")
        while d.weekday() not in days:
            d += timedelta(days=1)
    return advance(d.isoformat(), 0, holidays)


TERMS = ("partner", "lag_days", "remit_days", "tolerance", "amount_column", "awb_column")
PARCEL = ("partner", "awb", "order_id", "order_value", "delivered_at", "order_status", "rto_date")
STATES = {"rto": "RTO", "delivered": "Delivered"}


def partners(ctx):
    rules = {}
    for f, i, r in ctx.intake.rows(ctx.root, "cod/partner_rules.csv", TERMS):
        try:
            due_date("2026-01-01", r, set())
            money(r["tolerance"])
        except ValueError:
            ctx.intake.note(f, i, "Unreadable courier terms", "Rule ignored. Its parcels stay open.")
            continue
        rules[r["partner"].strip().lower()] = r
    return rules


def read(ctx):
    rules = partners(ctx)
    parcels = {}
    seen = set()
    for f, i, r in ctx.intake.rows(ctx.root, "cod/fsr/*.csv", PARCEL):
        oid = r["order_id"].strip()
        p = r["partner"].strip().lower()
        if p not in rules:
            continue
        if (copy := tuple(r.values())) in seen:
            ctx.intake.note(f, i, "Delivery record repeated", "Second copy ignored")
            continue
        seen.add(copy)
        state = r["order_status"].strip()
        r["order_status"] = STATES.get(state.lower(), state)
        for column in ("delivered_at", "rto_date", "pickup_date"):
            if (raw := r.get(column)) and not ctx.intake.day(raw, f, i, column):
                r[column] = ""
                ctx.problems[oid] = "Delivery record unreadable"
        if ctx.historical:
            if day(r.get("pickup_date")) > ctx.asof:
                continue
            if day(r["delivered_at"] or r["rto_date"]) > ctx.asof:
                r = dict(r, delivered_at="", rto_date="", order_status="In transit")
        awb = r["awb"].strip()
        due = (
            due_date(r["delivered_at"], rules[p], ctx.holidays)
            if r["delivered_at"]
            else day(r["rto_date"])
        )
        ctx.links.append((oid, "parcel", awb, f, i, p + " · " + r["order_status"] + " · " + due))
        if awb in parcels or oid in ctx.parcels:
            ctx.problems[oid] = "Duplicate parcel"
        value = ctx.intake.money(r["order_value"], f, i, "order_value")
        ctx.parcels[oid] = (awb, due, r["order_status"], value, p)
        parcels[awb] = oid
    for p, rule in rules.items():
        need = (rule["awb_column"], rule["amount_column"])
        for f, i, r in ctx.intake.rows(
            ctx.root, "cod/" + p + "/remittance_*.csv", need, ctx.unreadable[p], "summary"
        ):
            awb = r[rule["awb_column"]].strip()
            oid = parcels.get(awb, "")
            paid = r.get("Date of Payment") or r.get("UTR DATE")
            paid = ctx.intake.day(paid, f, i, "payment date") if paid else None
            d = file_day(f) or paid or ""
            if d > ctx.asof:
                continue
            a = ctx.intake.money(r[rule["amount_column"]], f, i, rule["amount_column"])
            k = r.get("UTR NO", r.get("UTR", p))
            err = ""
            if oid:
                _, due, state, gross, partner = ctx.parcels[oid]
                if state != "Delivered" or partner != p:
                    err = "Contradictory delivery"
                elif a is None or gross is None:
                    err = "Remittance amount missing"
                elif a != gross:
                    err = (
                        "Courier amount within tolerance"
                        if abs(a - gross) <= money(rule["tolerance"])
                        else "Courier short payment"
                        if a < gross
                        else "Courier overpayment"
                    )
                elif not d or (paid is not None and paid != d):
                    err = "Remittance date mismatch"
            else:
                err, due = "Parcel missing", d
            yield Settlement(oid, "cod", awb, k, d, a or 0, 0, a or 0, "COD", f, i, err, due)
