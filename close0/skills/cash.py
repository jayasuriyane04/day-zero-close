from collections import defaultdict
from datetime import date, timedelta

from ..core import advance
from ..guard import pending
from .gateway import Settlement


def report_due(dispatch):
    # The monthly cash reconciliation export arrives on the second of the next month.
    return (date.fromisoformat(dispatch).replace(day=28) + timedelta(days=4)).replace(day=2).isoformat()


PICKUP = ("cms_order_id", "facility_code", "payment_ref_id", "amount", "status", "is_deleted")
STORE_DAY = (
    "facility_code",
    "business_date",
    "order_values_amount",
    "cms_collected_1_order_id",
    "cms_collected_1_amount",
    "cms_collected_1_collection_date",
    "cms_collected_1_is_processed",
    "cms_collected_1_cash_reco_id",
    "is_deleted",
)
LINE = (
    "facility_code",
    "business_date",
    "dealskart_order_id",
    "net_cash_amount",
    "order_status",
    "is_deleted",
)


def read(ctx):
    intake = ctx.intake

    def current(pattern, need):
        for f, i, r in intake.rows(ctx.root, pattern, need):
            if ctx.historical and intake.day(r.get("exported_at"), f, i, "exported_at") > ctx.asof:
                continue
            if r["is_deleted"] != "0":
                continue
            if "business_date" in need:
                r["business_date"] = intake.day(r["business_date"], f, i, "business_date")
                if not r["business_date"]:
                    continue
            yield f, i, r

    pickups = defaultdict(list)
    days = defaultdict(list)
    lines = defaultdict(list)
    for f, i, r in current("cms_pos/cms_orders/*.csv", PICKUP):
        pickups[r["cms_order_id"]].append((r, f, i))
    for f, i, r in current("cms_pos/cash_reco_franchise_day/*.csv", STORE_DAY):
        days[r["facility_code"], r["business_date"]].append((r, f, i))
    for f, i, r in current("cms_pos/cash_reco_order_lines/*.csv", LINE):
        if ctx.historical and r["business_date"] > ctx.asof:
            continue
        cash = intake.money(r["net_cash_amount"], f, i, "net_cash_amount")
        lines[r["facility_code"], r["business_date"]].append(
            (r["dealskart_order_id"], cash, f, i, r["order_status"])
        )
    for (store, d), group in lines.items():
        daily = days[store, d]
        err = ""
        collected = advance(d, 1, ctx.holidays)
        pickup = []
        if len(daily) != 1:
            err = "Store day missing or duplicated"
        else:
            r, f, i = daily[0]
            pickup = pickups[r["cms_collected_1_order_id"]]
            stated = r["cms_collected_1_collection_date"]
            column = "cms_collected_1_collection_date"
            known = intake.day(stated, f, i, column)
            collected = known or collected
            total = sum(x[1] or 0 for x in group)
            if (
                len(pickup) != 1
                or r["cms_collected_1_is_processed"] != "1"
                or pickup[0][0]["status"] != "Success"
            ):
                err = "Cash pickup missing"
            elif (
                pickup[0][0]["facility_code"] != store
                or pickup[0][0]["payment_ref_id"] != r["cms_collected_1_cash_reco_id"]
                or collected < d
                or bool(stated and not known)
                or any(
                    intake.money(x, source, row, "store cash amount") != total
                    for x, source, row in (
                        (r["order_values_amount"], f, i),
                        (r["cms_collected_1_amount"], f, i),
                        (pickup[0][0]["amount"], *pickup[0][1:]),
                    )
                )
            ):
                err = "Cash pickup mismatch"
        for oid, a, file, line, status in group:
            if ctx.historical and collected > ctx.asof:
                ctx.deferred[oid, "offlinecash"] = pending("Cash pickup not due", collected)
                continue
            if daily:
                ctx.links.append((oid, "store-day", store + "@" + d, f, i, store + " · " + d))
            if pickup:
                ctx.links.append(
                    (oid, "pickup", pickup[0][0]["cms_order_id"], pickup[0][1], pickup[0][2], collected)
                )
            if status != "success" or a is None:
                err = "Invalid cash order"
            yield Settlement(
                oid,
                "offlinecash",
                oid,
                "cash:" + store[-3:] + "@" + collected,
                collected,
                a or 0,
                0,
                a or 0,
                "CASH",
                file,
                line,
                err,
                collected,
            )


def wallet(ctx):
    need = ("id", "operation_type", "payment_method", "transaction_type_description")
    need += ("dealskart_order_id", "Amount")
    for f, i, r in ctx.intake.rows(ctx.root, "cms_pos/wallet_transaction_report/*/*.csv", need):
        if r["operation_type"] == "DEBIT" and (
            r["payment_method"] == "cash" or r["transaction_type_description"] == "BULK_ORDER_DEDUCTION"
        ):
            ctx.links.append(
                (
                    r["dealskart_order_id"],
                    "wallet",
                    r["id"],
                    f,
                    i,
                    r["transaction_type_description"] + " · INR " + r["Amount"],
                )
            )
