import base64
import contextlib
import io
import tempfile
import time
import unittest
from pathlib import Path

from close0.__main__ import close
from close0.history import month_end
from close0.ui import progress, read_api, write_api
from tests.test_routes import fixture, save

JULY = {"view": "month-end", "period": "2026-07"}


class HistoricalClose(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(contextlib.chdir(tmp.name))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.root = Path("data/demo")
        fixture(self.root)

    def test_only_completed_months(self):
        self.assertEqual(month_end("2028-02"), "2028-02-29")
        self.assertEqual(close(self.root, asof="2026-07-30")["history"], {})
        with self.assertRaises(ValueError):
            read_api("overview", JULY)

    def test_late_credits_returns_and_refunds(self):
        # Settlement known in July but the statement and courier return arrive in August.
        bank = self.root / "bank/mt940/unit.TXT"
        bank.write_text(bank.read_text().replace("260702", "260801"))
        settlement = self.root / "pg/payu/test_2026-07-02.csv"
        settlement.write_text(settlement.read_text().replace("2026-07-02", "2026-07-31"))
        settlement.rename(settlement.with_name("test_2026-07-31.csv"))
        route = self.root / "cod/fsr/demo.csv"
        route.write_text(route.read_text().replace("2026-07-02", "2026-08-01"))
        save(
            self.root,
            "oms/refund/date_partition=2026-08-01/data.csv",
            [
                {
                    "order_id": "8100000009",
                    "refund_request_id": "later",
                    "pg_txn_id": "refund",
                    "refund_amount": "100",
                    "pg_refund_status": "FAILED",
                    "refund_method": "payu",
                }
            ],
        )
        s = close(self.root, asof="2026-08-10")
        self.assertEqual(list(s["history"]), ["2026-07"])
        h = s["history"]["2026-07"]
        self.assertEqual(h["asof"], "2026-07-31")
        self.assertEqual(h["days"][0]["sales"], read_api("init", {})["days"][0]["sales"])
        queue = read_api("queue", dict(JULY, status="PENDING"))
        self.assertEqual(h["pending_tenders"], queue["count"])
        self.assertEqual(sum(x["total"] for x in queue["groups"]), h["pending"])
        self.assertEqual(sum(x["total"] for x in read_api("overview", JULY)["causes"]), h["pending"])
        for oid in ("8100000001", "8100000015"):
            old = read_api("order", dict(JULY, oid=oid))
            self.assertEqual(old["order"]["status"], "PENDING")
            self.assertEqual(old["tenders"][0]["credits"], [])
            self.assertNotIn("RTO", str(old["evidence"]))
            self.assertEqual(read_api("order", {"oid": oid})["order"]["status"], "CLOSED")
        self.assertEqual(read_api("order", dict(JULY, oid="8100000009"))["order"]["status"], "CLOSED")
        self.assertEqual(read_api("order", {"oid": "8100000009"})["order"]["status"], "EXCEPTION")
        with self.assertRaises(PermissionError):
            write_api("action", dict(JULY, run=s["run"], action="Lock", scope="2026-07"))

    def test_attack_and_rebuild(self):
        s = close(self.root, asof="2026-08-31")
        checks = write_api("attack", {"run": s["run"]})
        self.assertEqual(len(checks), 6)
        self.assertTrue(all(x["blocked"] for x in checks))
        self.assertEqual(read_api("init", {})["summary"]["run"], s["run"])

        def upload(rel, data):
            write_api(
                "rerun", {"run": s["run"], "file": rel, "content": base64.b64encode(data).decode()}
            )
            deadline = time.monotonic() + 10
            while progress["busy"] and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertFalse(progress["busy"])

        upload("pg/payu/test_2026-07-02.csv", b"bad,headers\n1,2\n")
        self.assertIn("headers differ", progress["message"])
        self.assertEqual(read_api("init", {})["summary"]["run"], s["run"])
        rel = "bank/mt940/unit.TXT"
        original = (self.root / rel).read_bytes()
        upload(rel, original.replace(b"100,00", b"101,00", 1))
        self.assertEqual(progress["message"], "Close completed")
        self.assertEqual((self.root / rel).read_bytes(), original)
        new = read_api("init", {})["summary"]
        self.assertNotEqual(new["run"], s["run"])
        self.assertIn("2026-07", new["history"])
        for scope in ({}, JULY):
            self.assertEqual(
                read_api("order", dict(scope, oid="8100000001"))["order"]["status"], "EXCEPTION"
            )
