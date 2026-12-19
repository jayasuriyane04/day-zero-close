import csv
import hashlib
import json
import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .core import OUT, day, filename_date, money
from .intake import Intake, SourceError, decode, sheet

VERSION = 3
SALES = (
    "display_order_code",
    "magento_item_id",
    "nav_channel",
    "grand_total",
    "shipping_charges",
    "store_credit",
    "sale_order_item_status",
)
PAYMENT = ("_id", "orderId", "paymentGatewayInfo", "amount", "paymentStatus", "createdAt")
REFUND = (
    "order_id",
    "refund_request_id",
    "pg_txn_id",
    "refund_amount",
    "pg_refund_status",
    "refund_method",
)
# Only DISPATCHED counts as a sale. The others are expected. Anything else is reported.
STATES = {"DISPATCHED", "RETURNED", "CANCELLED"}
# An attempt the gateway itself reports as failed never collected money.
FAILED = {"FAILED", "FAILURE", "CANCELLED", "CANCELED", "DECLINED", "EXPIRED", "ABORTED"}


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "blake2b").hexdigest()


def signature(root):
    """Content, not timestamps or location. A copied pack reuses the cache, an edit never does."""
    paths = sorted(
        p
        for d in ["sales_report", "oms/order", "oms/payment", "oms/refund"]
        for p in (root / d).rglob("*.csv")
    )
    with ThreadPoolExecutor(8) as pool:
        parts = zip((p.relative_to(root).as_posix() for p in paths), pool.map(digest, paths))
        return hashlib.sha256(str(list(parts)).encode()).hexdigest()


def cached(db, sig):
    if db.execute("pragma user_version").fetchone()[0] != VERSION:
        return False
    row = db.execute("select signature from meta").fetchone()
    return bool(row and row[0] == sig)


def load_orders(root, output=OUT, intake=None):
    intake = intake if intake is not None else Intake()
    output.mkdir(exist_ok=True, parents=True)
    sig = signature(root)
    db = sqlite3.connect(output / "source.db")
    try:
        if not cached(db, sig):
            # Invalid until the last commit, so an interrupted load is always rebuilt.
            db.execute("pragma user_version=0")
            build(db, root, sig)
        intake.issues.extend(db.execute("select * from intake order by rowid"))
        return db
    except BaseException:
        db.close()
        raise


def build(db, root, sig):
    intake = Intake()
    db.executescript("""
    drop table if exists clocks; drop table if exists meta; drop table if exists item; drop table if exists tender; drop table if exists oms; drop table if exists refund; drop table if exists intake;
    create table meta(signature,duplicates);
    create table intake(file text, line integer, problem text, effect text);
    create table clocks(kind text, ref text, event text, published text);
    create table item(oid text, item text, day text, channel text, gross integer, sc integer, state text, file text, line integer, store text);
    create table tender(id text, oid text, provider text, mode text, amount integer, created text, file text,line integer, state text);
    create table oms(oid text, file text, line integer);
    create table refund(oid text, request text, txn text, amount integer, state text, file text, line integer, method text);
    """)
    duplicates = sales(db, root, intake)
    print("Sales loaded, duplicates:", duplicates, flush=True)
    orders(db, root, intake)
    clocks = []
    db.executemany("insert into tender values(?,?,?,?,?,?,?,?,?)", payments(root, intake, clocks))
    db.executemany("insert into refund values(?,?,?,?,?,?,?,?)", refunds(root, intake, clocks))
    db.executemany("insert into clocks values(?,?,?,?)", clocks)
    db.execute("create index clock_idx on clocks(kind,ref)")
    for t in ("item", "tender", "oms", "refund"):
        db.execute(f"create index {t}_idx on {t}(oid)")
    db.executemany("insert into intake values(?,?,?,?)", intake.issues)
    db.execute("insert into meta values(?,?)", (sig, duplicates))
    db.execute(f"pragma user_version={VERSION}")
    db.commit()


def sales(db, root, intake):
    """Sales define what must be explained, so an unusable sales file stops the close."""
    seen = set()
    duplicates = 0
    for p in sorted((root / "sales_report").rglob("*.csv")):
        name = p.relative_to(root).as_posix()
        date = filename_date(name)
        try:
            fields, records = sheet(p, SALES)
        except SourceError as e:
            raise ValueError(f"Sales file {name} cannot be used. {e}") from None
        idx = [fields.index(k) for k in SALES]
        store = fields.index("order_facility_code") if "order_facility_code" in fields else None
        batch = []
        for i, r in enumerate(records, 2):
            key = hashlib.blake2b(repr(r).encode(), digest_size=16).digest()
            if key in seen:
                duplicates += 1
                continue
            seen.add(key)
            oid, item, ch, g, s, c, state = (r[j] for j in idx)
            total = intake.money(g, name, i, "grand_total")
            shipping = intake.money(s, name, i, "shipping_charges")
            state = state.strip().upper()
            if state not in STATES:
                intake.note(name, i, f"Unknown sale state {state[:40]!r}", "Row not counted as a sale")
            elif not g.strip() or not s.strip() or not c.strip():
                intake.note(name, i, "Blank sale amount", "Order held. A blank is not zero.")
            batch.append(
                (
                    oid.strip(),
                    item,
                    date,
                    ch.strip(),
                    None if total is None or shipping is None else total + shipping,
                    intake.money(c, name, i, "store_credit"),
                    state,
                    name,
                    i,
                    r[store] if store is not None else "",
                )
            )
        db.executemany("insert into item values(?,?,?,?,?,?,?,?,?,?)", batch)
    return duplicates


def orders(db, root, intake):
    for p in sorted((root / "oms/order").rglob("*.csv")):
        name = p.relative_to(root).as_posix()
        # The feed is almost all JSON. When the id leads each line, read only the id.
        head, _, body = decode(p).partition("\n")
        if next(csv.reader([head]), [""])[0] == "order_id":
            ids = (line.partition(",")[0].strip().strip('"') for line in body.splitlines())
        else:
            try:
                fields, records = sheet(p, ("order_id",))
            except SourceError as e:
                intake.note(name, 0, str(e), "File skipped. Affected orders stay open.")
                continue
            at = fields.index("order_id")
            ids = (r[at].strip() for r in records)
        db.executemany("insert into oms values(?,?,?)", ((v, name, i) for i, v in enumerate(ids, 2)))


def payments(root, intake, clocks):
    seen = {}
    for f, i, r in intake.rows(root, "oms/payment/*/*.csv", PAYMENT):
        key, oid = r["_id"].strip(), r["orderId"].strip()
        try:
            info = json.loads(r["paymentGatewayInfo"])
            provider = info["gatewayId"].strip().lower().replace("pinelabs", "pinelab")
            mode = info["paymentMethod"].strip().upper()
            amount = money(json.loads(r["amount"], parse_float=str, parse_int=str)["total"])
            state = str(json.loads(r["paymentStatus"])["status"]).upper()
            created = day(r["createdAt"][:10])
            published = day(r.get("publish_time") or r["createdAt"])
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            intake.note(f, i, f"Payment record unreadable: {e}", "Order held as an exception")
            yield key, oid, "unknown", "UNREADABLE", None, "", f, i, "UNREADABLE"
            continue
        if state in FAILED:
            intake.note(f, i, "Failed payment attempt", "Ignored. It collected no money.")
            continue
        same = (oid, provider, mode, amount)
        if key and seen.get(key) == same:
            intake.note(f, i, "Payment record delivered twice", "Second copy ignored")
            continue
        seen[key] = same
        clocks.append(("payment", key, published, max(published, filename_date(f))))
        yield key, oid, provider, mode, amount, created, f, i, state


def refunds(root, intake, clocks):
    for f, i, r in intake.rows(root, "oms/refund/*/*.csv", REFUND):
        arrived = filename_date(f)
        requested = intake.day(r.get("refund_requested_at"), f, i, "refund_requested_at") or arrived
        event = intake.day(r.get("event_created_at"), f, i, "event_created_at") or requested
        requested = max(requested, arrived)
        clocks.append(("refund", r["refund_request_id"], requested, max(requested, event)))
        amount = intake.money(r["refund_amount"], f, i, "refund_amount")
        yield (
            r["order_id"],
            r["refund_request_id"],
            r["pg_txn_id"],
            amount,
            r["pg_refund_status"],
            f,
            i,
            r["refund_method"],
        )


if __name__ == "__main__":
    load_orders(Path(sys.argv[1])).close()
