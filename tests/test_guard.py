import sqlite3
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from close0 import memory
from close0.agents.verifier import verify
from close0.attacks import trials
from close0.bank import Statements
from close0.core import advance, day, money
from close0.guard import Guard, Verdict
from close0.ledger import Ledger
from close0.skills.cod import due_date
from close0.skills.gateway import Settlement, terms
from close0.skills.order import Tender


class GuardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        folder = self.root / "bank/mt940"
        folder.mkdir(parents=True)
        self.path = folder / "demo.TXT"
        self.path.write_text(
            ":25:42\n:60F:C260703INR50,00\n:61:2607030703CR99,00NTRFSYNREF123//01\nSYNREF123\n:86:Gateway\n:62M:C260703INR149,00\n:60M:C260703INR149,00\n:61:2607030703DR10,00NSTO\n:86:AUTO SWEEPOUT\n:62F:C260703INR139,00\n"
        )
        self.bank = Statements(self.root, set(), "2026-07-03")
        self.row = Settlement(
            "100",
            "test",
            "TX1",
            "SYNREF123",
            "2026-07-03",
            10000,
            100,
            9900,
            "CARD",
            "test.csv",
            2,
            expected=100,
        )
        self.t = Tender(
            "T1", "100", "test", "CARD", 10000, "2026-07-01", "payment", 2, "SUCCESS", "2026-07-02"
        )
        self.guard = Guard(self.bank, [self.row])

    def test_no_direct_write(self):
        with self.assertRaises(PermissionError):
            Ledger().post("x", 1, "y")
        with self.assertRaises(PermissionError):
            Verdict("CLOSED", "test")
        with self.assertRaises(PermissionError):
            self.guard.ledger.bind(self.guard)

    def test_attack_panel(self):
        self.assertTrue(all(c["blocked"] for c in trials()))

    def test_multipage(self):
        self.assertEqual(len(self.bank.lines), 2)
        self.assertEqual(self.bank.errors, [])
        self.assertEqual(self.guard.decide(self.t, self.row).status, "CLOSED")
        self.assertEqual(self.guard.decide(self.t, self.row).status, "EXCEPTION")
        self.assertEqual(len(list(self.guard.ledger.entries())), 1)

    def test_invalid_page(self):
        self.path.write_text(self.path.read_text().replace("149,00", "151,00"))
        bank = Statements(self.root, set(), "2026-07-03")
        self.assertEqual(Guard(bank, [self.row]).decide(self.t, self.row).status, "EXCEPTION")

    def test_reuse(self):
        self.guard.verify_batch(self.row.key)
        self.assertEqual(self.guard.verify_batch(self.row.key).tier, "BLOCK")

    def test_money(self):
        self.assertEqual(money("43.07"), 4307)
        self.assertIsNone(money(""))
        with self.assertRaises(ValueError):
            money("0.001")

    def test_locked(self):
        guard = Guard(self.bank, [self.row], [self.t.day])
        self.assertEqual(guard.decide(self.t, self.row).reason, "Period locked")

    def test_mismatch(self):
        self.assertEqual(self.guard.decide(replace(self.t, amount=10001), self.row).tier, "BLOCK")
        self.assertEqual(self.guard.decide(self.t, replace(self.row, net=8000)).tier, "BLOCK")
        self.assertEqual(
            self.guard.decide(replace(self.t, created="2026-07-04"), self.row).tier, "BLOCK"
        )

    def test_split(self):
        self.assertEqual(Guard.order_status(["CLOSED", "PENDING"]), "PENDING")
        self.assertEqual(Guard.order_status(["EXCEPTION", "CLOSED"]), "EXCEPTION")

    def test_tolerance(self):
        line = next(iter(self.bank.lines.values()))
        self.bank.lines[line.id] = replace(line, amount=line.amount + 1)
        self.assertEqual(self.guard.decide(self.t, self.row).tier, "ASK")
        self.assertFalse(list(self.guard.ledger.entries()))

    def test_daily_balance(self):
        with self.assertRaises(ArithmeticError):
            Guard.balance(5, {"CLOSED": 4})

    def test_due(self):
        self.assertEqual(advance("2026-07-03", 1, {"2026-07-04"}), "2026-07-06")
        self.assertEqual(
            due_date("2026-07-01", {"lag_days": "2", "remit_days": "1,4"}, set()), "2026-07-03"
        )
        self.assertEqual(day("1783054800"), "2026-07-03")

    def test_terms(self):
        pricing = {
            ("pg", "CARD"): [
                {
                    "effective_from": "2026-01-01",
                    "effective_to": "2026-09-30",
                    "value": "1.85",
                    "tax_rate": "18",
                    "settlement_cycle": "T+2",
                },
                {
                    "effective_from": "2026-10-01",
                    "effective_to": "",
                    "value": "1.7",
                    "tax_rate": "18",
                    "settlement_cycle": "T+1",
                },
            ]
        }
        self.assertEqual(terms(pricing, "pg", "CARD", "2026-09-30", 10000, set())[0], 218)
        self.assertEqual(terms(pricing, "pg", "CARD", "2026-10-01", 10000, set())[0], 201)

    def test_memory(self):
        db = memory.connect(self.root)
        with self.assertRaises(ValueError):
            memory.record(db, "Approve", "t", " ", "test", "pg|duplicate", "1")
        memory.record(db, "Approve", "t", "Reviewer", "Request invoice", "pg|duplicate", "1")
        self.assertIsNone(memory.suggest(db, "pg|duplicate", "1"))
        self.assertEqual(memory.suggest(db, "pg|duplicate", "2")["actor"], "Reviewer")
        self.assertIsNone(memory.suggest(db, "other|duplicate", "2"))
        with self.assertRaises(sqlite3.IntegrityError):
            db.execute("delete from actions")
        db.close()

    def test_unsupported(self):
        self.assertEqual(verify({"ids": ["invented"]}, {"ids": ["a"]}), "unsupported")
