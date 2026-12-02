from openpyxl import Workbook
from openpyxl.styles import Font


def export_xlsx(con, path):
    wb = Workbook()
    sheets = {
        "Jobs": "SELECT company, title, location, status, skip_reason, source, url, first_seen FROM jobs ORDER BY status, company",
        "People": "SELECT name, company, role, contact_type, verified_current, email, email_source, email_status, linkedin_url FROM people ORDER BY company",
        "Drafts": "SELECT d.created_at, j.company, j.title, p.name, p.email, d.resume, d.status, j.url FROM drafts d "
                  "LEFT JOIN jobs j ON j.key=d.job_key LEFT JOIN people p ON p.key=d.person_key ORDER BY d.created_at DESC",
        "Safety log": "SELECT ts, site, kind, status, note, url FROM requests ORDER BY id DESC LIMIT 2000",
    }
    first = True
    for name, sql in sheets.items():
        ws = wb.active if first else wb.create_sheet()
        first = False
        ws.title = name
        cur = con.execute(sql)
        cols = [d[0] for d in cur.description]
        ws.append(cols)
        for c in ws[1]:
            c.font = Font(bold=True)
        for row in cur.fetchall():
            ws.append(list(row))
        ws.freeze_panes = "A2"
    wb.save(path)
    return path


def export_dashboard(con, cfg, out_dir):
    """Three small JSON files for the Job Outreach Command Center dashboard."""
    import json
    import os
    from datetime import datetime, timezone
    from .guard import Guard
    os.makedirs(out_dir, exist_ok=True)
    now = datetime.now(timezone.utc)
    def tier(p):
        if not p:
            return "unknown"
        d = (now - datetime.strptime(p, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)).days
        return "0-3 days" if d <= 3 else "4-7 days" if d <= 7 else "8-14 days" if d <= 14 else "15-30 days"
    jobs = []
    for r in con.execute(
            "SELECT j.key, j.company, j.title, j.location, j.posted_at, j.source, j.url, "
            "MAX(COALESCE(c.sponsor_de,0)) AS sponsor_de FROM jobs j LEFT JOIN companies c "
            "ON c.display_name=j.company OR c.name=j.company WHERE j.status='eligible' "
            "GROUP BY j.key ORDER BY j.posted_at DESC"):
        jobs.append({"key": r["key"], "company": r["company"], "title": r["title"], "location": r["location"] or "",
                     "posted": (r["posted_at"] or "")[:10], "freshness": tier(r["posted_at"]),
                     "source": r["source"], "url": r["url"] or "", "h1b_data_eng_filings": r["sponsor_de"]})
    sites = [{"site": s["site"], "used_today": s["today"], "daily_cap": s["daily_cap"],
              "status": "blocked" if s["blocked"] else ("paused until " + s["breaker_until"][:16].replace("T", " ") + " UTC"
                                                       if s["breaker_until"] else "ok")}
             for s in Guard(con, cfg).status()]
    q = lambda sql: con.execute(sql).fetchone()[0]
    summary = [{"boards_tracked": q("SELECT COUNT(*) FROM companies WHERE ats IN ('greenhouse','lever','ashby')"),
                "boards_checked": q("SELECT COUNT(*) FROM companies WHERE last_checked IS NOT NULL AND ats IN ('greenhouse','lever','ashby')"),
                "eligible_jobs": len(jobs), "eligible_companies": len({j["company"] for j in jobs}),
                "drafts_made": q("SELECT COUNT(*) FROM drafts WHERE status IN ('draft','sent')"),
                "exported_at": now.strftime("%Y-%m-%d %H:%M UTC")}]
    for name, rows in (("jobs", jobs), ("sites", sites), ("summary", summary)):
        json.dump(rows, open(os.path.join(out_dir, name + ".json"), "w"))
    return {k: len(v) for k, v in (("jobs", jobs), ("sites", sites), ("summary", summary))}
