import hashlib
import re
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from ..core import advance, file_day, rounded
from ..intake import SourceError, sheet
from .terminal import reference

# order / transaction / reference / date / gross / net / fees / mode / event / transaction date
LAYOUTS = {
    "payu": "Merchant Txn ID|PayU ID|Merchant UTR|Settlement Date|Amount|Net Amount|Payment Processing Fee;Service Tax|Payment Type1|Requested Action|AddedOn",
    "plural": "Merchant Order ID|Transaction Id|UTR No|Settlement Date|Gross Txn Amount|Paid to Merchant A/c|MDR / MSF processing fee(1);GST on Total Fee(A)|Instrument Type|Trxn type|Txn Date",
    "razorpay": "order_id|entity_id|settlement_utr|settled_at|amount|credit|fee (exclusive tax);tax|payment_method|transaction_entity|entity_created_at",
    "cred": "Merchant_Order_Id|entity_id|Settlement_utr|Settlement_Time|Amount|CREDIT|CRED_REVENUE_SHARE;tax|payment_method_1|Entity_Type|Entity_Created_At",
    "easebuzz": "Merchant Transaction ID|Easebuzz ID|Settlement ID|Settlement Date|Amount|Settlement Amount|Service Charge;GST|Card Type|Transaction Status|Date of Transaction",
    "phonepe": "MerchantOrderId|MerchantReferenceId|BankReferenceNo|SettlementDate|Amount|Amount|Fee;IGST;CGST;SGST|Instrument|PaymentType|TransactionDate",
    "pinelab": "dealskart_order_id|TRAN_ID|TERMINAL NUMBER|SETTLE DATE|DOMESTIC AMT|Net Amount|MSF;SERV TAX|CARD_TYPE|DEBITCREDIT_TYPE|TRANS DATE",
    "razorpay_pos": "lenskart_order_id|txn_id|tid|settle_date|gross_amt|net_amount|mdr_amt;cgst_amt;sgst_amt;igst_amt|payment_mode|debitcredit_type|txn_dt",
}


@dataclass(frozen=True, slots=True)
class Settlement:
    oid: str
    provider: str
    txn: str
    ref: str
    date: str
    gross: int
    fee: int
    net: int
    mode: str
    file: str
    line: int
    issue: str = ""
    due: str = ""
    expected: int = 0

    @property
    def key(self):
        return self.provider, self.ref, self.date


TERMS = ("provider", "payment_mode", "value", "tax_rate", "settlement_cycle", "effective_from", "active")


def rules(root, intake):
    table = defaultdict(list)
    for f, i, r in intake.rows(root, "mdr/pg_commercials.csv", TERMS):
        if r["active"].strip().lower() == "true":
            try:
                usable = Decimal(r["value"]) >= 0 and Decimal(r["tax_rate"]) >= 0
            except InvalidOperation:
                usable = False
            if not usable or not re.fullmatch(r"T\+\d+", r["settlement_cycle"]):
                intake.note(f, i, "Unreadable fee terms", "Rule ignored. Its payments stay open.")
                continue
            table[
                r["provider"].lower().replace(" ", "_").replace("pine_labs", "pinelab"),
                r["payment_mode"],
            ].append(r)
    return table


def terms(table, provider, mode, date, amount, holidays):
    for rule in table.get((provider, mode), []):
        if rule["effective_from"] <= date <= (rule.get("effective_to") or "9999"):
            fee = rounded(Decimal(rule["value"]) * amount / 100)
            return fee + rounded(Decimal(rule["tax_rate"]) * fee / 100), advance(
                date, int(rule["settlement_cycle"].split("+")[1]), holidays
            )
    return None, date


def read(root, holidays, asof, files, table, intake, unreadable):
    copies = {}
    for p in sorted(root.glob("pg/*/*.csv")):
        provider = p.parent.name.lower().replace("pinelabs", "pinelab")
        if provider not in LAYOUTS or (provider == "cred" and "refund" in p.name.lower()):
            continue
        f = p.relative_to(root).as_posix()
        arrived = file_day(f)
        if arrived > asof:
            continue
        order, transaction, ref, dt, amt, net, fee, mode, event, created = LAYOUTS[provider].split("|")
        need = [order, transaction, ref, dt, amt, net, *fee.split(";"), mode, event, created]
        settlement_file = "refund" not in p.name.lower()
        if provider == "easebuzz" and not settlement_file:
            need.append("EBZ Refund ID")
        try:
            fields, records = sheet(p, need)
        except SourceError as e:
            intake.note(f, 0, str(e), "File treated as not received")
            if settlement_file:
                unreadable[provider].add(arrived)
            continue
        if settlement_file and arrived:
            files[provider].add(arrived)
        content = (provider, hashlib.blake2b(repr((fields, records)).encode()).digest())
        if records and content in copies:
            intake.note(f, 0, "Same content as " + copies[content], "Second copy ignored")
            continue
        copies[content] = f
        for i, values in enumerate(records, 2):
            r = dict(zip(fields, values))
            action = r[event].strip().lower()
            if provider == "easebuzz" and "refund" in f.lower() and action != "refunded":
                continue
            refund = action in ("refund", "refunded", "debit")
            err = (
                ""
                if refund or action in ("payment", "order", "credit", "success", "sale", "capture")
                else "Unexpected settlement state"
            )
            t = r["EBZ Refund ID"] if refund and provider == "easebuzz" else r[transaction]
            order_match = re.search(r"(?<!\d)\d{10}(?!\d)", r[order])
            oid = order_match[0] if order_match else r[order]
            d = intake.day(r[dt], f, i, dt)
            if d > asof:
                continue
            if settlement_file and d and not arrived:
                files[provider].add(d)
            k = (
                reference(r[ref], d)
                if provider in ("pinelab", "razorpay_pos") and r[ref] and d
                else r[ref]
            )
            made = intake.day(r[created], f, i, created)
            a = intake.money(r[amt], f, i, amt)
            fees = [intake.money(r[c], f, i, c) for c in fee.split(";")]
            n = intake.money(r[net], f, i, net)
            if refund and provider in ("cred", "razorpay"):
                column = "DEBIT" if provider == "cred" else "debit"
                debit = intake.money(r.get(column), f, i, column)
                n = -debit if debit is not None else None
            if (
                refund
                and provider in ("payu", "plural")
                and all(x is None for x in fees)
                and n == -abs(a or 0)
            ):
                fees = []
            if None in [a, n, *fees] or not all([oid, d, t, k]):
                err = "Incomplete settlement"
            actual = sum(x for x in fees if x is not None)
            m = r[mode].strip().upper()
            m = "UPI" if "UPI" in m else "CARD" if "CARD" in m or m == "CREDIT" else m
            a = -(abs(a or 0)) if refund else (a or 0)
            expected, due = (0, d) if refund else terms(table, provider, m, made, a, holidays)
            if expected is None:
                err = err or "Fee terms unavailable"
            elif actual != expected:
                err = err or "Fee differs from contract"
            if a - actual != n:
                err = err or "Settlement arithmetic mismatch"
            if not refund and (a <= 0 or d < made):
                err = err or "Invalid amount or date"
            yield Settlement(oid, provider, t, k, d, a, actual, n or 0, m, f, i, err, due, expected)
