"""Damaged input must never stop a close, close the wrong order, or harm unrelated orders."""

import contextlib
import csv
import io
import json
import os
import shutil
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from close0.__main__ import close
from close0.bank import Statements
from close0.core import day, money
from close0.engine import Engine
from close0.guard import Guard
from close0.ingest import load_orders
from close0.skills.gateway import Settlement
from tests.test_routes import fixture

PAYU = "pg/payu/test_2026-07-02.csv"
BANK = "bank/mt940/unit.TXT"
SALES = "sales_report/date_partition=2026-07-01/data.csv"
PAYMENT = "oms/payment/date_partition=2026-07-01/data.csv"
ORDER = "8100000001"


def table(path, edit):
    with path.open(encoding="utf8", newline="") as f:
        records = list(csv.DictReader(f))
    edit(records)
    with path.open("w", encoding="utf8", newline="") as f:
        writer = csv.DictWriter(f, list(records[0]))
        writer.writeheader()
        writer.writerows(records)


def cell(rel, column, value):
    return lambda root: table(root / rel, lambda rs: rs[0].update({column: value}))


def text(rel, old, new):
    def edit(root):
        body = (root / rel).read_text(encoding="utf8")
        assert old in body
        (root / rel).write_text(body.replace(old, new, 1), encoding="utf8")

    return edit


def raw(rel, change):
    return lambda root: (root / rel).write_bytes(change((root / rel).read_bytes()))


def second_day(root):
    later = root / SALES.replace("07-01", "07-03")
    shutil.copytree((root / SALES).parent, later.parent)
    table(later, lambda rs: rs[0].update(magento_item_id="Z9"))


def retry(root):
    failed = {"_id": "retry", "paymentStatus": '{"status":"FAILED"}'}
    table(root / PAYMENT, lambda rs: rs.append(dict(rs[0], **failed)))


def again(rel, name):
    return lambda root: shutil.copy(root / rel, (root / rel).with_name(name))


def payments_again(root):
    shutil.copytree((root / PAYMENT).parent, (root / PAYMENT.replace("07-01", "07-02")).parent)


# Order 1 must still close: the content is intact and only its presentation differs.
HARMLESS = {
    "rupee sign": cell(PAYU, "Amount", "₹100"),
    "header case and spaces": text(PAYU, "Merchant UTR", " merchant utr "),
    "windows encoding": raw(PAYU, lambda b: b + b"caf\xe9,,\n"),
    "utf-16": raw(PAYU, lambda b: b.decode().encode("utf-16")),
    "semicolons": raw(PAYU, lambda b: b.replace(b",", b";")),
    "undated file name": lambda root: (root / PAYU).rename(root / "pg/payu/latest.csv"),
    "old mac and windows line ends": raw(
        BANK, lambda b: b.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    ),
    "statement delivered twice": again(BANK, "unit (1).TXT"),
    "settlement file delivered twice": again(PAYU, "test_2026-07-02 (1).csv"),
    "payment delivered twice": payments_again,
    "failed attempt before success": retry,
    "no facility column": text(SALES, "order_facility_code", "other"),
    "no courier folder": lambda root: shutil.rmtree(root / "cod"),
}
# Order 1 must stay open with this status and reason.
DAMAGED = {
    "amount text": (cell(PAYU, "Amount", "abc"), "EXCEPTION", "Incomplete settlement"),
    "impossible grouping": (cell(PAYU, "Amount", "1,00.00"), "EXCEPTION", "Incomplete settlement"),
    "not a number": (cell(PAYU, "Amount", "NaN"), "EXCEPTION", "Incomplete settlement"),
    "date text": (cell(PAYU, "Settlement Date", "soon"), "EXCEPTION", "Incomplete settlement"),
    "impossible date": (
        cell(PAYU, "Settlement Date", "31/02/2026"),
        "EXCEPTION",
        "Incomplete settlement",
    ),
    "missing column": (text(PAYU, "Merchant UTR", "Other"), "PENDING", "Gateway file unreadable"),
    "empty file": (raw(PAYU, lambda b: b""), "PENDING", "Gateway file unreadable"),
    "truncated statement": (
        raw(BANK, lambda b: b[: len(b) // 2]),
        "PENDING",
        "Statement not received",
    ),
    "not a statement": (raw(BANK, lambda b: b"hello"), "PENDING", "Statement not received"),
    "no account": (text(BANK, ":25:TEST\n", ""), "PENDING", "Statement not received"),
    "blank sale": (
        cell(SALES, "grand_total", ""),
        "EXCEPTION",
        "Sales amount or order number unreadable",
    ),
    "sale text": (
        cell(SALES, "grand_total", "N/A"),
        "EXCEPTION",
        "Sales amount or order number unreadable",
    ),
    "two dispatch days": (second_day, "EXCEPTION", "Dispatched on more than one day"),
    "broken payment json": (cell(PAYMENT, "amount", "{oops"), "EXCEPTION", "Payment record unreadable"),
    "bad fee terms": (
        cell("mdr/pg_commercials.csv", "value", "free"),
        "EXCEPTION",
        "Fee terms unavailable",
    ),
}


class MessyInput(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))

    def outcomes(self, name, damage=lambda root: None):
        root = self.tmp / name / "pack"
        fixture(root)
        damage(root)
        engine = Engine(root, self.tmp / name / "out")
        with contextlib.closing(engine.db):
            # run() raises if any day fails to balance.
            found = {o: (status, ts[0][1].reason) for o, _, _, _, status, ts in engine.run()}
        return found, engine

    def test_presentation_differences_change_nothing(self):
        clean, engine = self.outcomes("clean")
        self.assertEqual(engine.intake.issues, [])
        for name, damage in HARMLESS.items():
            with self.subTest(name):
                found, _ = self.outcomes(name, damage)
                if name == "no courier folder":
                    found = {o: found[o] if o != "8100000015" else clean[o] for o in found}
                self.assertEqual(found, clean)

    def test_damage_is_held_and_reported(self):
        clean, _ = self.outcomes("clean")
        for name, (damage, status, reason) in DAMAGED.items():
            with self.subTest(name):
                found, engine = self.outcomes(name, damage)
                self.assertEqual(found[ORDER], (status, reason))
                self.assertFalse(
                    [o for o in found if found[o][0] == "CLOSED" != clean[o][0]], "Unexpected close"
                )
                if name != "two dispatch days":
                    self.assertTrue(engine.intake.issues)

    def test_damage_in_one_gateway_stays_there(self):
        clean, _ = self.outcomes("clean")
        for name in ("amount text", "missing column", "empty file", "broken payment json"):
            found, _ = self.outcomes("local-" + name, DAMAGED[name][0])
            changed = {o for o in clean if clean[o] != found[o]}
            # Order 14 is also PayU. Its missing row may be inside the unreadable file.
            self.assertLessEqual(changed, {ORDER, "8100000014"}, name)

    def test_courier_file_names(self):
        # SHADOWFAX starts like "summary" on a case-insensitive disk. Both files share a folder.
        root = self.tmp / "pack"
        fixture(root)
        rules = root / "cod/partner_rules.csv"
        rules.write_text(rules.read_text().replace("DEMO", "SHADOWFAX"))
        parcel = root / "cod/fsr/demo.csv"
        fields = {"partner": "SHADOWFAX", "delivered_at": "2026-07-02", "rto_date": ""}
        table(parcel, lambda rs: rs[0].update(fields, order_status="DELIVERED"))
        folder = root / "cod/shadowfax"
        folder.mkdir()
        (folder / "remittance_SHADOWFAX_2026-07-04.csv").write_text(
            "awb,amount,UTR\nPK15,100,REFCOD0001\n"
        )
        (folder / "remittance_summary_SHADOWFAX_2026-07-04.csv").write_text("total\n100\n")
        engine = Engine(root, self.tmp / "out")
        with contextlib.closing(engine.db):
            found = [r for r in engine.records if r.provider == "cod"]
            self.assertEqual([(r.oid, r.gross, r.issue) for r in found], [("8100000015", 10000, "")])
            self.assertEqual(engine.intake.issues, [])

    def test_unusable_sales_file_names_itself(self):
        root = self.tmp / "pack"
        fixture(root)
        text(SALES, "grand_total", "total")(root)
        with self.assertRaisesRegex(ValueError, "date_partition=2026-07-01.*Missing column grand_total"):
            load_orders(root, self.tmp / "out")

    def test_cache_survives_a_failed_load(self):
        root, out = self.tmp / "pack", self.tmp / "out"
        fixture(root)
        load_orders(root, out).close()
        good = (root / SALES).read_bytes()
        (root / SALES).write_bytes(b"")
        with self.assertRaises(ValueError):
            load_orders(root, out)
        (root / SALES).write_bytes(good)
        with contextlib.closing(load_orders(root, out)) as db:
            self.assertEqual(db.execute("select count(distinct oid) from item").fetchone()[0], 20)

    def test_cache_follows_content(self):
        root, out = self.tmp / "pack", self.tmp / "out"
        fixture(root)
        with contextlib.closing(load_orders(root, out)) as db:
            db.execute("create table marker(x)")
        copy = shutil.copytree(root, self.tmp / "copy")
        with contextlib.closing(load_orders(copy, out)) as db:
            db.execute("select * from marker")
        # Same size and timestamp, different content: timestamps alone would miss this edit.
        stat = (copy / SALES).stat()
        (copy / SALES).write_bytes((copy / SALES).read_bytes().replace(b"DTC,100", b"DTC,900", 1))
        os.utime(copy / SALES, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        with contextlib.closing(load_orders(copy, out)) as db:
            self.assertEqual(
                db.execute("select gross from item where oid=?", (ORDER,)).fetchone()[0], 90000
            )

    def test_failed_run_keeps_its_trace(self):
        root, out = self.tmp / "pack", self.tmp / "out"
        fixture(root)
        first = close(root, out=out, asof="2026-07-10")
        self.assertEqual(first["intake"]["count"], 0)
        (root / SALES).write_bytes(b"")
        with self.assertRaises(ValueError):
            close(root, out=out, asof="2026-07-10")
        self.assertEqual((out / "current").read_text(), first["run"])
        last = max(p for p in out.iterdir() if (p / "trace.jsonl").exists())
        step = json.loads((last / "trace.jsonl").read_text(encoding="utf8").splitlines()[-1])
        self.assertEqual(step["step"], "STOPPED")
        self.assertIn("Empty file", step["reason"])

    def test_vanishing_sales_raise_an_alert(self):
        root, out = self.tmp / "pack", self.tmp / "out"
        fixture(root)
        close(root, out=out, asof="2026-07-10")
        table(root / SALES, lambda rs: rs[1].update(sale_order_item_status="???"))
        stats = close(root, out=out, asof="2026-07-10")
        self.assertIn("Order count changed from 20 to 19", stats["alerts"])
        self.assertEqual(stats["intake"]["first"][0][2], "Unknown sale state '???'")

    def test_unclaimed_money_is_listed(self):
        root, out = self.tmp / "pack", self.tmp / "out"
        fixture(root)
        text(BANK, "UNITREF001", "MYSTERY001")(root)
        stats = close(root, out=out, asof="2026-07-10")
        self.assertEqual(stats["unclaimed"], {"lines": 1, "paise": 10000})
        self.assertIn("MYSTERY001", (out / stats["run"] / "unclaimed.csv").read_text(encoding="utf8"))


class Evidence(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "bank/mt940").mkdir(parents=True)

    def bank(self, *lines, closing):
        body = "".join(f":61:2607030703{mark}NTRFX//1\n:86:{note}\n" for mark, note in lines)
        (self.root / BANK).write_text(
            f":25:42\n:60F:C260703INR0,00\n{body}:62F:C260703INR{closing}\n", encoding="utf8"
        )
        return Statements(self.root, set(), "2026-07-03")

    def status(self, bank, provider, ref):
        row = Settlement("1", provider, "T1", ref, "2026-07-03", 10000, 0, 10000, "UPI", "f", 2)
        return Guard(bank, [row]).verify_batch(row.key)

    def test_courier_credit_taken_back_is_not_proof(self):
        bank = self.bank(("CR100,00", "DELHIVERY COD"), closing="100,00")
        self.assertEqual(self.status(bank, "cod", "delhivery").status, "CLOSED")
        for mark in ("DR", "RCR"):
            bank = self.bank(
                ("CR100,00", "DELHIVERY COD"), (mark + "100,00", "DELHIVERY RETURN"), closing="0,00"
            )
            self.assertEqual(bank.errors, [])
            self.assertEqual(
                self.status(bank, "cod", "delhivery").reason, "Duplicate or ambiguous bank credit"
            )

    def test_reference_cannot_borrow_another_route(self):
        bank = self.bank(
            ("CR100,00", "DELHIVERY COD"),
            ("CR100,00", "AB1234567TERMINAL 1 CARDS SETTL. 03/07/26"),
            ("CR100,00", "CSH/CASH -03/07-STORE 901"),
            closing="300,00",
        )
        self.assertEqual(self.status(bank, "pinelab", "AB1234567@2026-07-03").status, "CLOSED")
        self.assertEqual(self.status(bank, "offlinecash", "cash:901@2026-07-03").status, "CLOSED")
        for ref in ("delhivery", "AB1234567@2026-07-03", "cash:901@2026-07-03"):
            verdict = self.status(bank, "payu", ref)
            self.assertEqual(verdict.reason, "Reference belongs to another payment route")

    def test_forged_row_cannot_block_the_real_batch(self):
        bank = self.bank(("CR100,00", "DELHIVERY COD"), closing="100,00")
        real = Settlement("1", "cod", "T1", "delhivery", "2026-07-03", 10000, 0, 10000, "COD", "f", 2)
        guard = Guard(bank, [real, replace(real, oid="2", provider="payu", txn="T2")])
        self.assertEqual(guard.verify_batch(real.key).status, "CLOSED")

    def test_parsing(self):
        for good, paise in {
            "₹1,00,000.50": 10000050,
            "Rs. 1,234": 123400,
            "INR 12": 1200,
            "(25.00)": -2500,
            "-0.5": -50,
            "43,07": 4307,
            " ": None,
        }.items():
            self.assertEqual(money(good), paise, good)
        for bad in ("abc", "NaN", "Infinity", "1e5", "1,00.00", "1.2.3", "१२", "0.001", "--5"):
            with self.assertRaises(ValueError, msg=bad):
                money(bad)
        for good in ("02/07/2026", "02-07-26", "2026-07-02 09:00:00", "20260702", "1782950400"):
            self.assertEqual(day(good), "2026-07-02", good)
        for bad in ("31/02/2026", "soon", "2026-13-01", "9", "99999999999999999"):
            with self.assertRaises(ValueError, msg=bad):
                day(bad)
