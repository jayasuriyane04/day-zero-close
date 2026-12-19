import sqlite3

from .core import OUT
from .trace import now


def connect(out=OUT):
    out.mkdir(exist_ok=True, parents=True)
    db = sqlite3.connect(out / "audit.db", timeout=10)
    db.row_factory = sqlite3.Row
    db.executescript("""
    create table if not exists actions(id integer primary key,ts text,action text,scope text,actor text,reason text,pattern text,run text);
    create trigger if not exists immutable before update on actions begin select raise(abort,'Append only');end;
    create trigger if not exists permanent before delete on actions begin select raise(abort,'Append only');end;
    create table if not exists runs(id text primary key,stats text);
    """)
    return db


def record(db, action, scope, actor, reason, pattern, run):
    if not actor.strip() or not reason.strip():
        raise ValueError("Enter a name and reason")
    db.execute(
        "insert into actions(ts,action,scope,actor,reason,pattern,run) values(?,?,?,?,?,?,?)",
        (now(), action, scope, actor.strip(), reason.strip(), pattern, run),
    )
    db.commit()


def locks(db):
    return [r[0] for r in db.execute("select scope from actions where action='Lock'")]


def suggest(db, pattern, run):
    r = db.execute(
        "select * from actions where action in ('Approve','Reject') and pattern=? and run<>? order by id desc limit 1",
        (pattern, run),
    ).fetchone()
    return dict(r) if r else None
