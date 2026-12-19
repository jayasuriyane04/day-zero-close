from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from ..core import advance, money, rounded
from ..guard import pending
from .gateway import Settlement

RULE = (
    "vendor",
    "rule_type",
    "rate_or_service_fee",
    "min_period_value",
    "max_period_value",
    "insurance_benefit_discount",
    "particular",
    "effective_from",
    "effective_to",
)
ORDER = (
    "order_id",
    "insurance_vendor",
    "order_date",
    "order_status",
    "insurance_benefit_discount",
    "particular",
    "taxable_value",
    "total_package_value",
    "invoice_reference",
    "expected_credit_reference",
)


def terms(ctx):
    for f, i, r in ctx.intake.rows(ctx.root, "insurance/vendor_rules.csv", RULE):
        try:
            if r["rule_type"] == "SERVICE_FEE":
                complete = None not in (
                    money(r["rate_or_service_fee"]),
                    money(r["insurance_benefit_discount"]),
                )
            else:
                complete = (
                    Decimal(r["rate_or_service_fee"]) >= 0 and money(r["min_period_value"]) is not None
                )
                money(r["max_period_value"])
        except (ValueError, InvalidOperation):
            complete = False
        if complete:
            yield r
        else:
            ctx.intake.note(f, i, "Unreadable insurer terms", "Rule ignored. Its orders stay open.")


def read(ctx):
    rules = list(terms(ctx))
    groups = defaultdict(list)
    for f, i, r in ctx.intake.rows(ctx.root, "insurance/insurance_orders*.csv", ORDER):
        r["order_date"] = ctx.intake.day(r["order_date"], f, i, "order_date")
        for column in ("taxable_value", "total_package_value", "insurance_benefit_discount"):
            r[column] = ctx.intake.money(r[column], f, i, column)
        if not r["order_date"]:
            ctx.problems[r["order_id"]] = "Vendor invoice unreadable"
            continue
        if ctx.historical and r["order_date"] > ctx.asof:
            continue
        groups[r["insurance_vendor"], r["expected_credit_reference"]].append((f, i, r))
    for (vendor, ref), batch in groups.items():
        p = vendor.lower().replace(" ", "")
        total = sum(r["taxable_value"] or 0 for _, _, r in batch)
        for f, i, r in batch:
            oid = r["order_id"]
            d = date.fromisoformat(r["order_date"])
            following = (d.replace(day=28) + timedelta(days=4)).replace(day=15)
            due = advance(following.isoformat(), 0, ctx.holidays)
            if ctx.historical and due > ctx.asof:
                ctx.deferred[oid, p] = pending("Insurance credit not due", due)
                continue
            gross = r["total_package_value"]
            commission = None
            for rule in rules:
                if rule["vendor"] != vendor or not rule["effective_from"] <= str(d) <= (
                    rule["effective_to"] or "9999"
                ):
                    continue
                if rule["rule_type"] == "SERVICE_FEE":
                    if (
                        money(rule["insurance_benefit_discount"]) == r["insurance_benefit_discount"]
                        and rule["particular"] == r["particular"]
                    ):
                        commission = money(rule["rate_or_service_fee"])
                elif money(rule["min_period_value"]) <= total and (
                    not rule["max_period_value"] or total <= money(rule["max_period_value"])
                ):
                    commission = rounded(
                        Decimal(rule["rate_or_service_fee"]) * (r["taxable_value"] or 0)
                    )
            err = (
                ""
                if commission is not None
                and gross is not None
                and r["taxable_value"] is not None
                and ref
                and r["order_status"] == "DELIVERED"
                else "Insurance terms incomplete"
            )
            ctx.links.append(
                (
                    oid,
                    "insurance",
                    vendor + " " + ref,
                    f,
                    i,
                    f"Gross credit · separate fee estimate {commission} paise",
                )
            )
            yield Settlement(
                oid,
                p,
                r["invoice_reference"],
                p,
                due,
                gross or 0,
                0,
                gross or 0,
                "INSURANCE",
                f,
                i,
                err,
                due,
                commission,
            )
