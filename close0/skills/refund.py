from collections import defaultdict

from ..core import advance
from ..guard import pending


def audit(ctx):
    refunds = defaultdict(list)
    for r in ctx.records:
        if r.gross < 0:
            refunds[r.txn].append(r)
    for oid, request, txn, amount, status, f, line, method, *dates in ctx.db.execute(
        "select * from refund"
    ):
        wait = None
        if dates and status == "AWAITING":
            wait = pending("Refund in progress", "")
            msg = wait.reason
        elif method == "franchise":
            msg = "Wallet refund · external collection not covered"
        elif status != "SUCCESS":
            msg = "Refund failed or incomplete"
        elif dates and not refunds[txn] and (due := advance(dates[0], 1, ctx.holidays)) > ctx.asof:
            wait = pending("Refund settlement not due", due)
            msg = wait.reason
        elif len(refunds[txn]) != 1:
            msg = "Refund settlement missing or duplicated"
        else:
            r = refunds[txn][0]
            if r.oid != oid or r.provider != method or -r.gross != amount:
                msg = "Refund amount or identity mismatch"
            else:
                if r.key not in ctx.guard.checked:
                    ctx.guard.checked[r.key] = ctx.guard.verify_batch(r.key)
                v = ctx.guard.checked[r.key]
                msg = v.reason
                if dates and v.status == "PENDING":
                    wait = pending("Refund statement not received", v.due)
                    msg = wait.reason
                ctx.links.append(
                    (
                        oid,
                        "refund settlement",
                        r.txn,
                        r.file,
                        r.line,
                        f"{r.ref} · {v.reason} · {v.bank}",
                    )
                )
        ctx.links.append((oid, "refund", request, f, line, msg))
        if wait:
            ctx.refund_pending[oid] = wait
        elif msg != "Bank verified":
            ctx.refund_issues[oid] = msg
