"""Build a plain jobs page (HTML) from the joe database: newest eligible jobs first.
Usage: python3 tools/jobs_page.py OUT.html [--days 14]
"""
import html
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
out = Path(sys.argv[1])
days = int(sys.argv[sys.argv.index("--days") + 1]) if "--days" in sys.argv else 14

con = sqlite3.connect(ROOT / "data" / "joe.sqlite3")
con.row_factory = sqlite3.Row
rows = con.execute(
    "SELECT j.company, j.title, j.location, j.posted_at, j.url, j.status, j.source, "
    "MAX(COALESCE(c.sponsor_de,0)) de, MAX(COALESCE(c.sponsor_all,0)) h1b "
    "FROM jobs j LEFT JOIN companies c ON c.name=j.company OR c.display_name=j.company "
    "WHERE j.status IN ('eligible','unverified','contacted') AND j.posted_at IS NOT NULL "
    "AND j.posted_at >= strftime('%Y-%m-%dT%H:%M:%SZ','now',?) "
    "GROUP BY j.key ORDER BY j.posted_at DESC", (f"-{days} days",)).fetchall()

jobs = []
for r in rows:
    url = r["url"] or ""
    if not url.startswith("http"):
        url = "https://www.google.com/search?q=" + "+".join(f"{r['company']} {r['title']} careers".split())
    jobs.append({
        "co": r["company"], "t": r["title"], "loc": (r["location"] or "").strip() or "Not listed",
        "d": r["posted_at"][:10], "url": url,
        "alert": r["source"].endswith("alert"), "done": r["status"] == "contacted",
        "h1b": r["h1b"] > 0, "de": r["de"],
    })

stamp = datetime.now(timezone.utc).astimezone().strftime("%b %d, %Y %I:%M %p")
tpl = (ROOT / "tools" / "jobs_page.html").read_text()
page = tpl.replace("__DATA__", json.dumps(jobs)).replace("__STAMP__", html.escape(stamp)).replace("__DAYS__", str(days))
out.write_text(page)
print(f"{len(jobs)} jobs -> {out}")
