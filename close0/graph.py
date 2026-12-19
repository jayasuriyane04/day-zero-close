"""Relational graph. Lightweight views keep edges synchronized with evidence."""

import csv
import sqlite3

SCHEMA = """
create table orders(oid text primary key,day text,channel text,gross integer,status text);
create table decisions(id text primary key,oid text,provider text,mode text,amount integer,status text,
 reason text,tier text,due text,bank text,txn text,batch text,file text,line integer,net integer,fee integer,expected integer,settled text,day text);
create table evidence(oid text,kind text,ref text,file text,line integer,detail text);
create table bank(id text primary key,account text,day text,amount integer,narration text,file text,line integer,valid integer);
create table ledger(bank text primary key,amount integer,batch text unique);
create table daily(day text primary key,sales integer,closed integer,pending integer,exceptions integer,uncovered integer,n integer);
create table batches(id text primary key,amount integer,rows_n integer,bank text);
create table settlement(id text,oid text,provider text,txn text,batch text,file text,line integer,gross integer,fee integer,net integer,issue text);
"""

VIEWS = """
create view edges(src,dst,type,source_file,source_ref) as
select 'order:'||oid,'tender:'||id,'paid by',file,line from decisions
union all select 'tender:'||d.id,'row:'||s.id,'settled by',s.file,s.line from decisions d join settlement s on s.oid=d.oid and s.provider=d.provider and s.txn=d.txn
union all select 'row:'||id,'batch:'||batch,'part of',file,line from settlement
union all select 'batch:'||b.id,'bank:'||a.id,case when l.bank is not null then 'posted to' else 'candidate only' end,a.file,a.line from batches b join bank a on b.bank=a.id left join ledger l on l.bank=b.bank and l.batch=b.id
union all select 'order:'||oid,kind||':'||file||'#'||line,kind,file,line from evidence
union all select kind||':'||file||'#'||line,'file:'||file,'sourced from',file,line from evidence
union all select 'row:'||id,'file:'||file,'sourced from',file,line from settlement
union all select 'bank:'||id,'file:'||file,'sourced from',file,line from bank
union all select 'tender:'||id,'file:'||file,'sourced from',file,line from decisions where file!='';
create view nodes(id,type,attrs) as
select 'order:'||oid,'order',status from orders
union all select 'tender:'||id,'tender',provider||' '||reason from decisions
union all select 'row:'||id,'settlement',txn from settlement
union all select 'batch:'||id,'batch',cast(amount as varchar) from batches
union all select 'bank:'||id,'bank',narration from bank
union all select distinct kind||':'||file||'#'||line,kind,ref||' '||detail from evidence
union all select distinct 'file:'||source_file,'file',source_file from edges where source_file!='';
"""


def export_duckdb(db, path):
    try:
        import duckdb
    except ImportError:
        return False
    with duckdb.connect(str(path)) as target:
        target.execute(SCHEMA.replace(" integer", " bigint"))
        for (table,) in db.execute("select name from sqlite_master where type='table'"):
            temp = path.with_suffix(".csv")
            with temp.open("w", encoding="utf8", newline="") as f:
                csv.writer(f).writerows(db.execute("select * from " + table))
            if temp.stat().st_size:
                target.execute(
                    f"COPY {table} FROM '{temp.as_posix().replace(chr(39), chr(39) * 2)}' (FORMAT CSV,HEADER false,DELIMITER ',',AUTO_DETECT false)"
                )
            temp.unlink()
        target.execute(VIEWS)
    return True


def build(engine, folder, trace, month=""):
    db = sqlite3.connect(folder / "close.db")
    try:
        return fill(db, engine, folder, trace, month)
    except BaseException:
        db.close()
        raise


def fill(db, engine, folder, trace, month):
    db.executescript("pragma journal_mode=off; pragma synchronous=off;" + SCHEMA)
    db.executemany(
        "insert into bank values(?,?,?,?,?,?,?,?)",
        (
            (b.id, b.account, b.day, b.amount, b.text, b.file, b.line, b.valid)
            for b in engine.bank.lines.values()
        ),
    )
    db.executemany("insert into evidence values(?,?,?,?,?,?)", engine.links)
    db.executemany(
        "insert into evidence values(?,?,?,?,?,?)",
        engine.db.execute("select oid,'item',item,file,line,state||' · '||gross||' paise' from item"),
    )
    db.executemany(
        "insert into evidence values(?,?,?,?,?,?)",
        engine.db.execute("select oid,'OMS',oid,file,line,'Order feed' from oms"),
    )
    db.executemany(
        "insert into settlement values(?,?,?,?,?,?,?,?,?,?,?)",
        (
            (
                r.file + "#" + str(r.line),
                r.oid,
                r.provider,
                r.txn,
                "|".join(r.key),
                r.file,
                r.line,
                r.gross,
                r.fee,
                r.net,
                r.issue,
            )
            for r in engine.records
        ),
    )
    trace.step("graph", rows=len(engine.records), bank_lines=len(engine.bank.lines))
    orders, decisions = [], []
    for oid, d, ch, gross, status, ts in engine.run(month):
        orders.append((oid, d, ch, gross, status))
        for t, v, r in ts:
            decisions.append(
                (
                    t.id,
                    oid,
                    t.provider,
                    t.mode,
                    t.amount,
                    v.status,
                    v.reason,
                    v.tier,
                    v.due,
                    v.bank,
                    r.txn if r else "",
                    "|".join(r.key) if r else "",
                    t.file,
                    t.line,
                    r.net if r else None,
                    r.fee if r else None,
                    r.expected if r else None,
                    r.date if r else "",
                    d,
                ),
            )
            trace.step(
                "guard",
                order=oid,
                tender=t.id,
                skill=t.provider,
                status=v.status,
                reason=v.reason,
                tier=v.tier,
                bank=v.bank,
                source=r.file + "#" + str(r.line) if r else t.file,
            )
    db.executemany("insert into orders values(?,?,?,?,?)", orders)
    db.executemany("insert into decisions values(" + ",".join("?" * 19) + ")", decisions)
    guard = engine.guard
    db.executemany("insert into ledger values(?,?,?)", guard.ledger.entries())
    db.executemany(
        "insert into batches values(?,?,?,?)",
        (
            ("|".join(k), guard.nets[k], len(g), guard.checked[k].bank if k in guard.checked else "")
            for k, g in guard.batches.items()
        ),
    )
    for d, s, n in db.execute("select day,sum(gross),count(*) from orders group by day").fetchall():
        a = engine.daily[d]
        guard.balance(s, a)
        db.execute(
            "insert into daily values(?,?,?,?,?,?,?)",
            (d, s, a["CLOSED"], a["PENDING"], a["EXCEPTION"], a["NOT_COVERED"], n),
        )
    db.executescript(
        """
    create index e_order on evidence(oid);
    create index s_order on settlement(oid);
    create index d_order on decisions(oid);
    create index d_status on decisions(status,day);
    create index o_day on orders(day);
    """
        + VIEWS
    )
    if db.execute("""select count(*) from decisions d left join ledger l on l.bank=d.bank
    where d.status='CLOSED' and d.reason='Bank verified' and (l.bank is null or l.batch<>d.batch)""").fetchone()[
        0
    ]:
        raise ArithmeticError("Unbacked close")
    if db.execute(
        "select count(*) from ledger l join bank b on l.bank=b.id where l.amount!=b.amount or not valid"
    ).fetchone()[0]:
        raise ArithmeticError("Unsafe posting")
    for table in ("ledger", "decisions", "orders", "bank", "settlement", "daily", "batches", "evidence"):
        for op in ("insert", "update", "delete"):
            db.execute(f"""create trigger seal_{table}_{op} before {op} on {table}
                       begin select raise(abort,'Sealed snapshot. Rerun through the guard.'); end""")
    db.commit()
    with (folder / "daily.csv").open("w", encoding="utf8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            [
                "date",
                "sales_paise",
                "closed_paise",
                "pending_paise",
                "exception_paise",
                "not_covered_paise",
                "orders",
            ]
        )
        writer.writerows(db.execute("select * from daily order by day"))
    trace.step("daily checks", days=len(engine.daily), balanced=True)
    return db
