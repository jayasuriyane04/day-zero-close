"""Local-only review service, also used by the Streamlit entry point."""

import base64
import contextlib
import json
import os
import secrets
import shutil
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import memory
from .__main__ import close
from .agents.monitor import review
from .attacks import trials
from .core import OUT

STATIC = Path(__file__).parent / "web"
TOKEN = secrets.token_urlsafe(32)
progress = {"busy": False, "message": ""}
mutex = threading.Lock()


def current():
    return OUT / (OUT / "current").read_text().strip()


def query(db, sql, values=()):
    return [dict(r) for r in db.execute(sql, values)]


def trace_order(db, oid, audit, run, historical=False):
    order = query(db, "select * from orders where oid=?", (oid,))
    if not order:
        raise ValueError(
            "No order found in this dispatch month" if historical else "No order found in this run"
        )
    ts = query(db, "select * from decisions where oid=?", (oid,))
    for t in ts:
        t["review"] = review(t) if t["status"] in ("EXCEPTION", "PENDING") else None
        t["memory"] = (
            None if historical else memory.suggest(audit, t["provider"] + "|" + t["reason"], run)
        )
        t["actions"] = (
            []
            if historical
            else query(audit, "select * from actions where scope=? order by id desc", (t["id"],))
        )
        t["batch_info"] = query(db, "select * from batches where id=?", (t["batch"],))
        candidate = t["batch_info"][0]["bank"] if t["batch_info"] else ""
        t["credits"] = query(db, "select * from bank where id=?", (t["bank"] or candidate,))
    return {
        "order": order[0],
        "tenders": ts,
        "evidence": query(db, "select * from evidence where oid=?", (oid,)),
        "settlements": query(db, "select * from settlement where oid=?", (oid,)),
    }


def read_api(route, a):
    if route == "progress":
        return progress
    folder = current()
    s = json.loads((folder / "summary.json").read_text(encoding="utf8"))
    historical = a.get("view") == "month-end" and route in ("overview", "examples", "order", "queue")
    if historical:
        month = a.get("period", "")[:7]
        if month not in s.get("history", {}):
            raise ValueError("Choose a completed dispatch month")
        folder = folder / "month-end" / month
    with (
        contextlib.closing(
            sqlite3.connect((folder / "close.db").resolve().as_uri() + "?mode=ro", uri=True)
        ) as db,
        contextlib.closing(memory.connect()) as audit,
    ):
        db.row_factory = sqlite3.Row
        period = a.get("period", "")
        params = (period + "%",)
        if route == "init":
            return {
                "summary": s,
                "days": query(db, "select * from daily order by day"),
                "locks": memory.locks(audit),
                "token": TOKEN,
                "progress": progress,
            }
        if route == "overview":

            def aggregate(sql, params):
                if (folder / "graph.duckdb").exists():
                    try:
                        import duckdb

                        with duckdb.connect(str(folder / "graph.duckdb"), read_only=True) as warehouse:
                            cursor = warehouse.execute(sql, params)
                            names = [d[0] for d in cursor.description]
                            return [dict(zip(names, row)) for row in cursor.fetchall()]
                    except ImportError:
                        pass
                return query(db, sql, params)

            causes = aggregate(
                "select reason,count(*) n,sum(amount) total from decisions where status=? and day like ? group by reason order by total desc",
                ("PENDING" if historical else "EXCEPTION", *params),
            )
            paths = aggregate(
                "select provider,count(*) n,sum(amount) total,sum(case when status='CLOSED' then amount else 0 end) closed,sum(status='EXCEPTION') exceptions,sum(status='PENDING') pending from decisions where day like ? group by provider order by total desc",
                params,
            )
            return {"causes": causes, "paths": paths}
        if route == "queue":
            status = a.get("status", "EXCEPTION")
            where = "status=? and day like ?"
            args = [status, *params]
            groups = query(
                db,
                "select reason,sum(amount) total,count(*) n from decisions where "
                + where
                + " group by reason order by total desc",
                args,
            )
            for k in ["reason", "provider"]:
                if a.get(k):
                    where += " and " + k + "=?"
                    args.append(a[k])
            count = db.execute("select count(*) from decisions where " + where, args).fetchone()[0]
            items = query(
                db,
                "select * from decisions where " + where + " order by amount desc,id limit 30 offset ?",
                args + [max(int(a.get("page", 0)), 0) * 30],
            )
            for t in items:
                t["resolution"] = (
                    ""
                    if historical
                    else next(
                        iter(
                            query(
                                audit,
                                "select action from actions where scope=? and action in ('Approve','Reject') order by id desc limit 1",
                                (t["id"],),
                            )
                        ),
                        {},
                    ).get("action", "")
                )
            return {"items": items, "groups": groups, "count": count}
        if route == "order":
            return trace_order(db, a.get("oid", ""), audit, s["run"], historical)
        if route == "examples":
            return [
                dict(r)
                for why in [
                    "Bank verified",
                    *(
                        ["Cash report not received", "Not due yet", "Awaiting delivery"]
                        if historical
                        else []
                    ),
                    "Statement not received",
                    "Courier short payment",
                    "Manual override",
                    "Cash pickup missing",
                ]
                if (
                    r := db.execute(
                        "select oid,reason,provider from decisions where reason=? limit 1", (why,)
                    ).fetchone()
                )
            ]
        if route == "proof":
            results = []
            for f in sorted(Path("results").glob("*.json"), reverse=True):
                results.append(json.loads(f.read_text()))
            with (folder / "trace.jsonl").open("rb") as f:
                f.seek(max(0, f.seek(0, 2) - 32000))
                tail = [json.loads(l) for l in f.readlines()[1:]][-50:]
            lag = db.execute(
                """select round(avg(max(0,julianday(b.day)-julianday(d.day))),2) from decisions d join bank b on b.id=d.bank where d.status='CLOSED'"""
            ).fetchone()[0]
            return {
                "results": results,
                "trace": tail,
                "actions": query(audit, "select * from actions order by id desc limit 30"),
                "lag": lag,
                "risk": db.execute(
                    "select sum(amount) from decisions where status='EXCEPTION'"
                ).fetchone()[0],
                "humans": audit.execute(
                    "select count(distinct scope) from actions where action in ('Approve','Reject') and run=?",
                    (s["run"],),
                ).fetchone()[0],
            }
        if route == "files":
            root = Path(s["root"])
            return [
                p.relative_to(root).as_posix()
                for name in ["sales_report", "oms", "pg", "bank", "cod", "cms_pos", "mdr", "insurance"]
                for p in (root / name).rglob("*")
                if p.suffix.lower() in (".csv", ".txt", ".swt1")
            ]
    raise ValueError("Unknown operation")


# Source folders the close never reads. Skipping them makes the working copy smaller.
UNREAD = (".git", ".env", ".venv", "out", "results", "cogs", "franchise")


def discard(keep):
    """Working copies are about 1.4 GB each. Keep only the one behind the current run."""
    for old in (OUT / "sandbox").glob("*"):
        if old.resolve() != keep.resolve():
            shutil.rmtree(old, ignore_errors=True)


def rerun(s, body):
    try:
        root = Path(s["root"])
        if body.get("file"):
            rel = body["file"]
            if rel not in read_api("files", {}):
                raise ValueError("Select an existing input")
            path = (root / rel).resolve()
            if not path.is_relative_to(root.resolve()):
                raise ValueError("Invalid source path")
            payload = base64.b64decode(body["content"], validate=True)
            if not payload or len(payload) > 25000000:
                raise ValueError("Provide a non-empty file up to 25 MB")
            if path.suffix.lower() == ".csv":
                with path.open(encoding="utf-8-sig") as original:
                    if payload.splitlines()[0].decode("utf-8-sig") != original.readline().rstrip():
                        raise ValueError("CSV headers differ from the target")
            dest = OUT / "sandbox" / secrets.token_hex(6)
            shutil.copytree(
                root,
                dest,
                symlinks=True,
                ignore=shutil.ignore_patterns(*UNREAD),
            )
            target = dest / rel
            if not target.resolve().is_relative_to(dest.resolve()):
                raise ValueError("Invalid target")
            target.write_bytes(payload)
            root = dest
        close(root, s["month"], OUT, s["asof"], progress=lambda msg: progress.update(message=msg))
        discard(root)
        progress["message"] = "Close completed"
    except Exception as e:  # noqa: BLE001 - keep the previous run visible
        discard(Path(s["root"]))
        progress["message"] = "Run stopped · " + str(e)
    finally:
        progress["busy"] = False


def write_api(route, a):
    folder = current()
    s = json.loads((folder / "summary.json").read_text(encoding="utf8"))
    if a.get("run") != s["run"]:
        raise ValueError("Run changed. Refresh to continue.")
    if route == "action" and a.get("view") == "month-end":
        raise PermissionError("Month-end snapshots are read-only")
    with mutex, contextlib.closing(memory.connect()) as audit:
        if route == "attack":
            checks = trials()
            for x in checks:
                memory.record(
                    audit,
                    "BLOCK" if x["blocked"] else "FAIL",
                    x["name"],
                    "Guard",
                    x["reason"],
                    "",
                    s["run"],
                )
            return checks
        if progress["busy"]:
            raise ValueError("Run in progress")
        if route == "rerun":
            progress.update(busy=True, message="Rebuilding from source files")
            threading.Thread(target=rerun, args=(s, a), daemon=True).start()
            return progress
        if route != "action":
            raise ValueError("Unknown operation")
        from .models import Review

        a = Review.model_validate(a).model_dump()
        action = a["action"]
        scope = a["scope"]
        with contextlib.closing(
            sqlite3.connect((folder / "close.db").resolve().as_uri() + "?mode=ro", uri=True)
        ) as db:
            if action == "Lock":
                days = [
                    r[0]
                    for r in db.execute(
                        "select day from daily where sales=closed+pending+exceptions+uncovered"
                    )
                ]
                if not scope or not any(d == scope or d[:7] == scope for d in days):
                    raise ValueError("Choose a balanced day or month")
                if any(e[1] != "Opening after gap" for e in s["errors"]):
                    raise ValueError("Statement integrity check failed")
                if any(scope.startswith(x) or x.startswith(scope) for x in memory.locks(audit)):
                    raise PermissionError("Period already locked")
                pattern = "Signed snapshot"
            elif action in ["Approve", "Reject", "Save case"]:
                row = db.execute(
                    "select provider,reason,day,status from decisions where id=?", (scope,)
                ).fetchone()
                if not row:
                    raise ValueError("Unknown tender")
                if action != "Save case" and any(row[2].startswith(k) for k in memory.locks(audit)):
                    raise PermissionError("Period locked")
                if action != "Save case" and row[3] != "EXCEPTION":
                    raise ValueError("Only exceptions can be reviewed")
                pattern = a.get("expected") if action == "Save case" else row[0] + "|" + row[1]
                if action == "Save case" and pattern not in [
                    "CLOSED",
                    "PENDING",
                    "NOT_COVERED",
                    "EXCEPTION",
                ]:
                    raise ValueError("Choose a valid outcome")
            else:
                raise ValueError("Unknown action")
        if (OUT / "current").read_text().strip() != s["run"]:
            raise ValueError("Run changed. Refresh to continue.")
        memory.record(audit, action, scope, a.get("actor", ""), a.get("reason", ""), pattern, s["run"])
        return {"saved": True}


class Handler(BaseHTTPRequestHandler):
    def send(self, code, data, mime="application/json"):
        buf = data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(buf)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(buf)

    def do_GET(self):
        u = urlparse(self.path)
        if self.headers.get("Host", "").split(":")[0] not in ("localhost", "127.0.0.1"):
            return self.send(403, {})
        assets = {
            "/": ("index.html", "text/html"),
            "/app.js": ("app.js", "text/javascript"),
            "/style.css": ("style.css", "text/css"),
        }
        if u.path in assets:
            f, m = assets[u.path]
            return self.send(200, (STATIC / f).read_bytes(), m)
        if not u.path.startswith("/api/"):
            return self.send(404, {})
        try:
            self.send(200, read_api(u.path[5:], {k: v[0] for k, v in parse_qs(u.query).items()}))
        except Exception as e:  # noqa: BLE001 - return failure to the local client
            self.send(400, {"error": str(e)})

    def do_POST(self):
        if self.headers.get("X-Review-Token") != TOKEN or self.headers.get("Host", "").split(":")[
            0
        ] not in ("localhost", "127.0.0.1"):
            return self.send(403, {})
        try:
            n = int(self.headers["Content-Length"])
            if n > 34000000:
                raise ValueError("Upload too large")
            self.send(200, write_api(self.path[5:], json.loads(self.rfile.read(n))))
        except Exception as e:  # noqa: BLE001 - return failure to the local client
            self.send(400, {"error": str(e)})


def serve(port=8765):
    http = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"http://127.0.0.1:{port}", flush=True)
    http.serve_forever()


if __name__ == "__main__":
    serve(int(os.getenv("PORT", "8765")))
