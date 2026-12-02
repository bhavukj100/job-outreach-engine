"""Collector service: gather jobs into the database, safely and idempotently."""
import hashlib
import json

from .db import iso
from .filters import evaluate
from .guard import Blocked
from .http import FetchError
from .sources import ats as ats_src


def sync_companies(con, cfg):
    for c in cfg.get("companies", []):
        con.execute(
            "INSERT INTO companies(name, ats, token, priority, defense) VALUES (?,?,?,?,?) "
            "ON CONFLICT(name) DO UPDATE SET priority=excluded.priority, defense=excluded.defense, "
            "ats=COALESCE(excluded.ats, companies.ats), token=COALESCE(excluded.token, companies.token)",
            (c["name"], c.get("ats"), c.get("token"), c.get("priority", 2), int(bool(c.get("defense")))),
        )
    # A board listed in config replaces the same board from the directory (never fetch one board twice)
    con.execute("DELETE FROM companies WHERE source='ats_directory' AND EXISTS (SELECT 1 FROM companies k "
                "WHERE k.source IS NOT 'ats_directory' AND k.ats=companies.ats AND lower(k.token)=lower(companies.token))")
    con.commit()


def upsert_job(con, cfg, company, source, j):
    key = f"{source}:{company.lower()}:{j['id']}"
    from .filters import to_utc
    pd = to_utc(j.get("posted_at") or j.get("date"))
    j = dict(j, posted_at=pd.strftime("%Y-%m-%dT%H:%M:%SZ") if pd else (iso() if "alert" in source else None))
    ok, reason = evaluate(j, cfg.get("targets", {}), company)
    status = "eligible" if ok else ("stale" if reason.startswith("stale") else "skipped")
    h = hashlib.sha256((j.get("title", "") + j.get("text", "")).encode()).hexdigest()[:16]
    row = con.execute("SELECT status FROM jobs WHERE key=?", (key,)).fetchone()
    t = iso()
    if row and not j.get("text"):
        # Seen again without a fresh description: just mark it alive, keep its decision.
        con.execute("UPDATE jobs SET last_seen=?, title=?, location=?, url=? WHERE key=?",
                    (t, j["title"], j.get("location"), j.get("url"), key))
        return key, False, row["status"] == "eligible"
    if row:
        # Never downgrade a job already contacted.
        keep = row["status"] if row["status"] in ("contacted", "closed") else status
        con.execute(
            "UPDATE jobs SET title=?, location=?, url=?, last_seen=?, status=?, skip_reason=?, content_hash=?, posted_at=? WHERE key=?",
            (j["title"], j.get("location"), j.get("url"), t, keep, None if ok else reason, h, j.get("posted_at"), key),
        )
        return key, False, ok
    con.execute(
        "INSERT INTO jobs(key, company, title, location, url, source, posted_at, first_seen, last_seen, status, skip_reason, content_hash) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (key, company, j["title"], j.get("location"), j.get("url"), source, j.get("posted_at"), t, t,
         status, None if ok else reason, h),
    )
    return key, True, ok


def discover_all(guard, con, cfg, log=print, limit=None):
    sync_companies(con, cfg)
    rows = con.execute("SELECT name FROM companies WHERE ats IS NULL ORDER BY priority, name").fetchall()
    rows = rows[:limit] if limit else rows
    for r in rows:
        try:
            ats, token = ats_src.discover(guard, r["name"])
        except Blocked as e:
            log(f"STOP: {e}")
            break
        # 'none' is retried later: a vendor may have been paused during this attempt
        con.execute("UPDATE companies SET ats=?, token=?, last_checked=? WHERE name=?",
                    (ats or "none", token, iso(), r["name"]))
        con.commit()
        log(f"{r['name']}: {ats or 'not found'} {token or ''}")


def score(c):
    """Higher = check sooner / contact sooner. Known H-1B sponsors of data roles and transfer-friendly
    employers first; staffing-heavy (H-1B dependent) employers are ranked down, not removed."""
    # Real sponsor history outweighs any hand-picked list (Dec 2: big brands were crowding out
    # the mid-size sponsors that Jobright and LinkedIn actually suggest).
    s = {1: 20, 2: 20}.get(c["priority"], 0)
    s += min(c["sponsor_de"] or 0, 20) * 6 + min(c["sponsor_transfers"] or 0, 100) * 0.3
    s += 30 if (c["sponsor_all"] or 0) > 0 else 0
    if (c["sponsor_all"] or 0) > 3000:  # mega-brands: huge applicant pools, lowest odds
        s -= 40
    s += min(c["de_jobs_open"] or 0, 3) * 10  # capped: a board with 40 data jobs is a reposter, not a better employer
    # Dec 2: Bhavuk wants any job now; staffing and consulting firms (H-1B dependent) do transfers fast,
    # so they are no longer ranked down.
    return s


def next_interval_days(c, data_titles):
    if data_titles:
        return 1
    if (c["sponsor_de"] or 0) > 0 or c["priority"] == 1:
        return 3
    return min(7 * (1 + (c["misses"] or 0)), 28)


def due_companies(con, cfg, now_iso):
    skip = {x.lower() for x in cfg.get("done_companies", []) + cfg.get("skip_companies", [])}
    rows = con.execute(
        "SELECT * FROM companies WHERE ats IN ('greenhouse','lever','ashby') AND (next_check IS NULL OR next_check <= ?)",
        (now_iso,)).fetchall()
    rows = [r for r in rows if (r["display_name"] or r["name"]).lower() not in skip]
    return sorted(rows, key=score, reverse=True)


def plan(con, cfg, limit=20):
    """Dry run: which boards would be checked next and why. Makes no network requests."""
    out = []
    for c in due_companies(con, cfg, iso())[:limit]:
        out.append({"company": c["display_name"] or c["name"], "ats": c["ats"], "token": c["token"],
                    "score": round(score(c), 1), "sponsor_de": c["sponsor_de"], "last_checked": c["last_checked"]})
    return out


def expire_alert_jobs(con, days=14):
    """Alert jobs cannot be re-checked on a board, so they expire after `days` instead of living forever."""
    cur = con.execute("UPDATE jobs SET status='expired' WHERE source LIKE '%alert' AND status IN ('eligible','new') "
                      "AND replace(replace(first_seen,'T',' '),'Z','') < datetime('now', ?)", (f"-{days} days",))
    con.commit()
    return cur.rowcount


def collect_boards(guard, con, cfg, log=print, max_minutes=None, limit=None):
    """Check due boards, best first, round-robin across vendors so per-site pacing overlaps.
    Stops cleanly at the time limit, a cap, or any safety stop."""
    import time
    from datetime import timedelta
    from .db import now
    from .filters import evaluate

    t0 = time.monotonic()
    expire_alert_jobs(con)
    targets = cfg.get("targets", {})
    queues = {"greenhouse": [], "lever": [], "ashby": []}
    for c in due_companies(con, cfg, iso()):
        queues[c["ats"]].append(c)
    summary = {"due": sum(len(q) for q in queues.values()), "boards": 0, "unchanged": 0, "new": 0,
               "eligible_new": 0, "stopped": {}}
    done_sites = set()
    while len(done_sites) < 3:
        if max_minutes and time.monotonic() - t0 > max_minutes * 60:
            summary["stopped"]["all"] = "time limit"
            break
        if limit and summary["boards"] >= limit:
            break
        for site, q in queues.items():
            if site in done_sites:
                continue
            if not q:
                done_sites.add(site)
                continue
            c = q.pop(0)
            try:
                jobs, bhash = ats_src.fetch_jobs(guard, c["ats"], c["token"])
            except (Blocked, FetchError) as e:  # caps/breaker, or the network is down: stop this vendor for the run
                summary["stopped"][site] = str(e)
                log(f"STOP {site}: {e}")
                done_sites.add(site)
                continue
            summary["boards"] += 1
            company = c["display_name"] or c["name"]
            if jobs == "transient":
                summary.setdefault("transient", 0)
                summary["transient"] += 1
                continue
            if jobs == "unchanged":
                summary["unchanged"] += 1
                con.execute("UPDATE companies SET last_checked=?, next_check=? WHERE name=?",
                            (iso(), iso(now() + timedelta(days=next_interval_days(c, [1] * (c["de_jobs_open"] or 0)))),
                             c["name"]))
                con.commit()
                continue
            if jobs is None:  # board gone (404): retry once in a week, then drop it from the list
                dead = c["board_hash"] is None and (c["misses"] or 0) >= 1
                con.execute("UPDATE companies SET misses=misses+1, last_checked=?, next_check=?, ats=? WHERE name=?",
                            (iso(), iso(now() + timedelta(days=7)), "dead" if dead else c["ats"], c["name"]))
                con.commit()
                continue
            titled = [j for j in jobs if evaluate(dict(j, text=""), targets, company)[0]]
            if bhash == c["board_hash"]:
                summary["unchanged"] += 1
            else:
                stamp = iso()
                for j in titled:  # only data roles are stored; the rest of the board is ignored
                    known = con.execute("SELECT 1 FROM jobs WHERE key=?",
                                        (f"{c['ats']}:{company.lower()}:{j['id']}",)).fetchone()
                    if not known:
                        try:
                            j["text"] = ats_src.job_text(guard, c["ats"], c["token"], j)
                        except (Blocked, FetchError) as e:
                            summary["stopped"][site] = str(e)
                            break
                    _, new, ok = upsert_job(con, cfg, company, c["ats"], j)
                    summary["new"] += int(new)
                    summary["eligible_new"] += int(new and ok)
                # postings that disappeared from the board are closed (never touch contacted ones)
                con.execute("UPDATE jobs SET status='closed' WHERE company=? AND source=? AND last_seen < ? "
                            "AND status IN ('eligible','skipped','new')", (company, c["ats"], stamp))
            days = next_interval_days(c, titled)
            con.execute("UPDATE companies SET board_hash=?, last_checked=?, next_check=?, de_jobs_open=?, misses=? "
                        "WHERE name=?", (bhash, iso(), iso(now() + timedelta(days=days)), len(titled),
                                         0 if titled else (c["misses"] or 0) + 1, c["name"]))
            con.commit()
    return summary


def ingest_alerts(con, cfg, path):
    """Load jobs from alert EMAILS (Gmail search results JSON, or pre-parsed {company,title,...} items).
    New companies are queued for board discovery, so the company universe grows every day.
    Alert links are never opened."""
    from .sources.email_alerts import parse_many
    items = json.load(open(path, encoding="utf-8"))
    raw = [i for i in items if "subject" in i]
    jobs, unparsed = parse_many(raw)
    jobs += [i for i in items if "subject" not in i]
    skip = [x.lower() for x in cfg.get("skip_companies", []) + cfg.get("done_companies", [])]
    n, new_companies = 0, 0
    for it in jobs:
        if any(it["company"].lower() == s or it["company"].lower().startswith(s + " ") for s in skip):
            continue
        jid = hashlib.sha256((it["company"] + "|" + it["title"] + "|" + it.get("location", "")).encode()).hexdigest()[:12]
        key, new, ok = upsert_job(con, cfg, it["company"], it.get("source", "alert"), dict(it, id=jid))
        if new and ok:
            # Alerts are leads, not proof: many are reposts, closed, or say "no sponsorship".
            # They stay out of outreach until the posting is found open and checked (verify-alerts).
            con.execute("UPDATE jobs SET status='unverified' WHERE key=?", (key,))
        n += int(new)
        known = con.execute("SELECT 1 FROM companies WHERE lower(name)=lower(?) OR lower(display_name)=lower(?)",
                            (it["company"], it["company"])).fetchone()
        if not known:
            con.execute("INSERT INTO companies(name, display_name, priority, source) VALUES (?,?,2,'alert')",
                        (it["company"], it["company"]))
            new_companies += 1
    con.commit()
    return {"new_jobs": n, "new_companies_queued": new_companies, "unparsed": unparsed}


def verify_alerts(con, cfg, items):
    """items: [{company, title, posting_url, open, posted, location, blockers}] from posting research.
    Open + no blockers -> eligible with the real link and date; otherwise skipped with the reason."""
    from .filters import to_utc
    done = {"eligible": 0, "skipped": 0, "unverified": 0}
    for it in items:
        rows = con.execute("SELECT key FROM jobs WHERE source LIKE '%alert' AND lower(company)=lower(?) AND title=? "
                           "AND status IN ('unverified','eligible')", (it["company"], it["title"])).fetchall()
        for r in rows:
            if it.get("blockers"):
                st, why = "skipped", "posting says: " + "; ".join(it["blockers"])[:200]
            elif it.get("open") is False:
                st, why = "closed", "posting no longer open"
            elif it.get("open") is True and it.get("posting_url"):
                st, why = "eligible", None
            else:
                st, why = "unverified", "posting not found yet"
            d = to_utc(it.get("posted"))
            con.execute("UPDATE jobs SET status=?, skip_reason=?, url=COALESCE(NULLIF(?,''), url), "
                        "location=COALESCE(NULLIF(?,''), location), posted_at=COALESCE(?, posted_at) WHERE key=?",
                        (st, why, it.get("posting_url") or "", it.get("location") or "",
                         d.strftime("%Y-%m-%dT%H:%M:%SZ") if d else None, r["key"]))
            done[st if st in done else "skipped"] += 1
    con.commit()
    return done


def reevaluate(con, cfg):
    """Re-apply title/location rules to open eligible jobs after a filter change (text rules ran at intake)."""
    n = 0
    for r in con.execute("SELECT key, company, title, location, posted_at FROM jobs WHERE status='eligible'").fetchall():
        ok, reason = evaluate({"title": r["title"], "location": r["location"], "text": "", "posted_at": r["posted_at"]},
                              cfg.get("targets", {}), r["company"])
        if not ok:
            con.execute("UPDATE jobs SET status=?, skip_reason=? WHERE key=?",
                        ("stale" if reason.startswith("stale") else "skipped", reason, r["key"]))
            n += 1
    con.commit()
    return n
