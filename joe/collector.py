"""Collector service: gather jobs into the database, safely and idempotently."""
import hashlib
import json

from .db import iso
from .filters import evaluate
from .guard import Blocked
from .sources import ats as ats_src


def sync_companies(con, cfg):
    for c in cfg.get("companies", []):
        con.execute(
            "INSERT INTO companies(name, ats, token, priority, defense) VALUES (?,?,?,?,?) "
            "ON CONFLICT(name) DO UPDATE SET priority=excluded.priority, defense=excluded.defense, "
            "ats=COALESCE(excluded.ats, companies.ats), token=COALESCE(excluded.token, companies.token)",
            (c["name"], c.get("ats"), c.get("token"), c.get("priority", 2), int(bool(c.get("defense")))),
        )
    con.commit()


def upsert_job(con, cfg, company, source, j):
    key = f"{source}:{company.lower()}:{j['id']}"
    ok, reason = evaluate(j, cfg.get("targets", {}))
    status = "eligible" if ok else "skipped"
    h = hashlib.sha256((j.get("title", "") + j.get("text", "")).encode()).hexdigest()[:16]
    row = con.execute("SELECT status FROM jobs WHERE key=?", (key,)).fetchone()
    t = iso()
    if row:
        # Never downgrade a job already contacted.
        keep = row["status"] if row["status"] in ("contacted", "closed") else status
        con.execute(
            "UPDATE jobs SET title=?, location=?, url=?, last_seen=?, status=?, skip_reason=?, content_hash=? WHERE key=?",
            (j["title"], j.get("location"), j.get("url"), t, keep, None if ok else reason, h, key),
        )
        return key, False, ok
    con.execute(
        "INSERT INTO jobs(key, company, title, location, url, source, posted_at, first_seen, last_seen, status, skip_reason, content_hash) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (key, company, j["title"], j.get("location"), j.get("url"), source, str(j.get("posted_at") or ""), t, t,
         status, None if ok else reason, h),
    )
    return key, True, ok


def discover_all(guard, con, cfg, log=print):
    sync_companies(con, cfg)
    rows = con.execute("SELECT name FROM companies WHERE ats IS NULL ORDER BY priority, name").fetchall()
    for r in rows:
        try:
            ats, token = ats_src.discover(guard, r["name"])
        except Blocked as e:
            log(f"STOP: {e}")
            break
        con.execute("UPDATE companies SET ats=?, token=?, last_checked=? WHERE name=?",
                    (ats or "none", token, iso(), r["name"]))
        con.commit()
        log(f"{r['name']}: {ats or 'not found'} {token or ''}")


def collect_boards(guard, con, cfg, log=print):
    sync_companies(con, cfg)
    done = {x.lower() for x in cfg.get("done_companies", []) + cfg.get("skip_companies", [])}
    rows = con.execute(
        "SELECT * FROM companies WHERE ats IN ('greenhouse','lever','ashby') ORDER BY priority, name"
    ).fetchall()
    summary = {"boards": 0, "unchanged": 0, "new": 0, "eligible_new": 0, "stopped": None}
    for c in rows:
        if c["name"].lower() in done:
            continue
        try:
            jobs, bhash = ats_src.fetch_jobs(guard, c["ats"], c["token"])
        except Blocked as e:
            summary["stopped"] = str(e)
            log(f"STOP: {e}")
            break
        summary["boards"] += 1
        con.execute("UPDATE companies SET last_checked=? WHERE name=?", (iso(), c["name"]))
        if jobs is None:
            continue
        if bhash == c["board_hash"]:
            summary["unchanged"] += 1
            continue
        for j in jobs:
            _, new, ok = upsert_job(con, cfg, c["name"], c["ats"], j)
            summary["new"] += int(new)
            summary["eligible_new"] += int(new and ok)
        con.execute("UPDATE companies SET board_hash=? WHERE name=?", (bhash, c["name"]))
        con.commit()
    return summary


def ingest_alerts(con, cfg, path):
    """Load Jobright alert jobs extracted from Gmail (JSON list of {company,title,location,url,text}).
    The URL is kept only as a reference; the Jobright website is never opened."""
    items = json.load(open(path, encoding="utf-8"))
    n = 0
    for it in items:
        jid = hashlib.sha256((it["company"] + "|" + it["title"] + "|" + it.get("location", "")).encode()).hexdigest()[:12]
        it = dict(it, id=jid)
        _, new, _ = upsert_job(con, cfg, it["company"], "jobright_alert", it)
        n += int(new)
    con.commit()
    return n
