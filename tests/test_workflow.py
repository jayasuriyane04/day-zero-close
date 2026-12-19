import base64
import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from close0.__main__ import close
from close0.ui import progress, read_api, rerun, write_api
from tests.test_routes import fixture


class Workflow(unittest.TestCase):
    def test_sign_replay_and_upload(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            contextlib.chdir(tmp),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            root = Path("data/demo")
            fixture(root)
            first = close(root, asof="2026-07-03")
            review = {
                "run": first["run"],
                "scope": "payment14",
                "actor": "Test reviewer",
                "reason": "Confirm reference",
            }
            write_api("action", dict(review, action="Approve"))
            write_api("action", dict(review, action="Save case", expected="EXCEPTION"))
            write_api("action", dict(review, action="Lock", scope="2026-07-01"))
            with self.assertRaises(PermissionError):
                write_api("action", dict(review, action="Reject"))
            second = close(root, asof="2026-07-03")
            self.assertTrue(second["regressions"][0]["passed"])
            self.assertFalse(any("changed" in alert for alert in second["alerts"]))
            result = read_api("order", {"oid": "8100000014"})["tenders"][0]
            self.assertEqual(result["status"], "EXCEPTION")
            self.assertEqual(result["memory"]["scope"], "payment14")
            self.assertEqual(result["memory"]["actor"], "Test reviewer")
            rel = "bank/mt940/unit.TXT"
            original = (root / rel).read_bytes()
            rerun(
                second,
                {
                    "file": rel,
                    "content": base64.b64encode(original.replace(b"100,00", b"101,00", 1)).decode(),
                },
            )
            self.assertIn("Period locked", progress["message"])
            self.assertEqual((root / rel).read_bytes(), original)
            self.assertEqual(read_api("init", {})["summary"]["run"], second["run"])
            with self.assertRaises(ValueError):
                write_api("action", dict(review, action="Reject"))

    def test_upload_and_monitor(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            contextlib.chdir(tmp),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            root = Path("data/demo")
            fixture(root)
            first = close(root, asof="2026-07-03")
            rel = "bank/mt940/unit.TXT"
            original = (root / rel).read_bytes()
            rerun(
                first,
                {
                    "file": rel,
                    "content": base64.b64encode(original.replace(b"100,00", b"101,00", 1)).decode(),
                },
            )
            self.assertEqual(progress["message"], "Close completed")
            s = read_api("init", {})["summary"]
            self.assertTrue(any("Closed share changed" in x for x in s["alerts"]))
            self.assertEqual((root / rel).read_bytes(), original)
            self.assertEqual(read_api("order", {"oid": "8100000001"})["order"]["status"], "EXCEPTION")
