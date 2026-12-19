"""A signed period can survive a rerun only if every underlying posting is unchanged."""

import hashlib
import json
import sqlite3
from contextlib import closing


def fingerprint(folder, period):
    h = hashlib.sha256()
    with closing(sqlite3.connect((folder / "close.db").resolve().as_uri() + "?mode=ro", uri=True)) as db:
        for sql in (
            "select * from daily where day like ? order by day",
            "select * from orders where day like ? order by oid",
            "select d.*,b.*,l.amount from decisions d left join bank b on d.bank=b.id left join ledger l on l.bank=b.id where d.day like ? order by d.id",
            "select e.* from evidence e join orders o using(oid) where o.day like ? order by e.oid,e.kind,e.file,e.line",
            "select s.* from settlement s join orders o using(oid) where o.day like ? order by s.oid,s.file,s.line",
        ):
            for row in db.execute(sql, (period + "%",)):
                h.update(json.dumps(row, separators=(",", ":")).encode())
                h.update(b"\n")
    return h.hexdigest()


def verify(audit, folder):
    for scope, run in audit.execute("select scope,run from actions where action='Lock'"):
        old = folder.parent / run
        if fingerprint(old, scope) != fingerprint(folder, scope):
            raise PermissionError("Period locked · evidence changed in " + scope)
