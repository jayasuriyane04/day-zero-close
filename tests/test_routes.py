"""Small authored examples with no identifiers or amounts taken from the pack."""

import csv
import json
import tempfile
import unittest
from pathlib import Path

from close0.engine import Engine
from close0.graph import build
from close0.skills.gateway import LAYOUTS
from close0.trace import Trace

DAY = "2026-07-01"
NEXT = "2026-07-02"


def save(root, path, records):
    dest = root / path
    dest.parent.mkdir(exist_ok=True, parents=True)
    with dest.open("w", newline="", encoding="utf8") as f:
        w = csv.DictWriter(f, fieldnames=list(records[0]))
        w.writeheader()
        w.writerows(records)


def fixture(root):
    sales, payments, oms, rules, bank = [], [], [], [], []

    def order(i, provider, amount="100", mode="upi", bulk=False):
        oid = str(8100000000 + i)
        sales.append(
            {
                "display_order_code": oid,
                "magento_item_id": "A" + str(i),
                "nav_channel": "FOFOBulk" if bulk else "WebDTC",
                "grand_total": amount,
                "shipping_charges": "0",
                "store_credit": amount if provider == "sc" else "0",
                "sale_order_item_status": "DISPATCHED",
                "order_facility_code": "TEST123",
            }
        )
        if not bulk:
            payments.append(
                {
                    "_id": "payment" + str(i),
                    "orderId": oid,
                    "amount": json.dumps({"total": amount}),
                    "paymentGatewayInfo": json.dumps({"gatewayId": provider, "paymentMethod": mode}),
                    "paymentStatus": json.dumps({"status": "PENDING"}),
                    "createdAt": DAY,
                }
            )
        oms.append({"order_id": oid})
        return oid

    for i, (provider, layout) in enumerate(LAYOUTS.items(), 1):
        oid = order(i, provider)
        rules.append(
            {
                "active": "true",
                "provider": provider,
                "payment_mode": "UPI",
                "effective_from": "2026-01-01",
                "effective_to": "",
                "value": "0",
                "tax_rate": "18",
                "settlement_cycle": "T+1",
            }
        )
        ordercol, txcol, refcol, dt, amount, net, fees, mode, event, created = layout.split("|")
        ref = f"UNITREF{i:03d}"
        rec = {
            ordercol: oid,
            txcol: f"TX{i}",
            refcol: ref,
            dt: NEXT,
            amount: "100",
            net: "100",
            mode: "UPI",
            event: "payment",
            created: DAY,
        }
        for key in fees.split(";"):
            rec[key] = "0"
        if provider in ("pinelab", "razorpay_pos"):
            text = ref + "TERMINAL 1 CARDS SETTL. 02/07/26"
        else:
            text = ref
        bank.append(text)
        save(root, f"pg/{provider}/test_{NEXT}.csv", [rec])
    order(9, "sc", mode="sc")
    order(10, "payzero", "0", "payzero")
    order(11, "franchisecredit", bulk=True)
    order(12, "storecash", mode="cash")
    order(13, "unknown", mode="other")
    order(14, "payu")
    order(15, "cod", mode="cod")
    order(16, "offlinecash", mode="cash")
    order(17, "payu")
    order(18, "cred")
    order(19, "cod", mode="cod")
    order(20, "medibuddy", mode="insurance")
    payments[-3]["amount"] = '{"total":"50"}'
    save(root, "cms_pos/missing_credit_upload/example.csv", [{"orderId": "8100000017"}])
    save(
        root,
        "cod/partner_rules.csv",
        [
            {
                "partner": "DEMO",
                "lag_days": "2",
                "remit_days": "DAILY",
                "awb_column": "awb",
                "amount_column": "amount",
                "tolerance": "1",
            }
        ],
    )
    save(
        root,
        "cod/fsr/demo.csv",
        [
            {
                "order_id": "8100000015",
                "partner": "DEMO",
                "awb": "PK15",
                "delivered_at": "",
                "rto_date": NEXT,
                "order_status": "RTO",
                "order_value": "100",
            }
        ],
    )
    save(root, "mdr/pg_commercials.csv", rules)
    save(root, "sales_report/date_partition=" + DAY + "/data.csv", sales + [sales[0]])
    save(root, "oms/order/date_partition=" + DAY + "/data.csv", oms)
    save(root, "oms/payment/date_partition=" + DAY + "/data.csv", payments)
    directory = root / "bank/mt940"
    directory.mkdir(parents=True)
    (directory / "unit.TXT").write_text(
        ":25:TEST\n:60F:C260702INR0,00\n"
        + "".join(f":61:2607020702CR100,00NTRFNONREF//{i}\n:86:{text}\n" for i, text in enumerate(bank))
        + ":62F:C260702INR800,00\n"
    )


class RouteTests(unittest.TestCase):
    def test_twenty_orders(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture(root)
            engine = Engine(root, root / "out")
            outcomes = {
                int(o[-2:]): (status, ts[0][1].reason) for o, _, _, _, status, ts in engine.run()
            }
            expected = {i: ("CLOSED", "Bank verified") for i in range(1, 9)}
            expected.update(
                {
                    9: ("CLOSED", "Store credit"),
                    10: ("CLOSED", "Zero value"),
                    11: ("NOT_COVERED", "Franchise credit · no bank collection due"),
                    12: ("NOT_COVERED", "Franchise cash · wallet only"),
                    13: ("NOT_COVERED", "No settlement route"),
                    14: ("EXCEPTION", "Settlement row missing"),
                    15: ("CLOSED", "Returned to origin"),
                    16: ("EXCEPTION", "Cash order line missing"),
                    17: ("EXCEPTION", "Manual override"),
                    18: ("EXCEPTION", "Sales and tenders disagree"),
                    19: ("EXCEPTION", "Delivery record missing"),
                    20: ("EXCEPTION", "Vendor invoice missing"),
                }
            )
            self.maxDiff = None
            self.assertEqual(outcomes, expected)
            self.assertEqual(engine.sales[DAY], 190000)
            self.assertEqual(engine.db.execute("select duplicates from meta").fetchone()[0], 1)
            engine.db.close()

    def test_graph_walk(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture(root)
            engine = Engine(root, root / "out")
            trace = Trace(root / "trace.jsonl")
            db = build(engine, root, trace)
            trace.close()
            links = db.execute("""with recursive walk(id) as (select 'order:8100000001' union select edges.dst from edges join walk on edges.src=walk.id)
            select id from walk where id like 'bank:%'""").fetchall()
            self.assertEqual(len(links), 1)
            import sqlite3

            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("update decisions set status='CLOSED'")
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("insert into ledger values('forged',1,'test')")
            db.close()
            engine.db.close()
