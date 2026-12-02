"""Outreach service helpers. External steps (LinkedIn checks, Hunter.io, Gmail drafts) are done by
the agent with its tools, but every one of them is gated and logged here first."""
import re

from .db import iso

PLAIN = """Hi {first},

I hope you are doing well.

I came across the {position} position at {company} and believe my background aligns well with what you are looking for. I'm interested in this opportunity.

I have attached my resume for your review. I would love to connect and discuss the opportunity further!

Best regards,
Bhavuk Jain
Phone: 470-929-4575"""

LINKS = {
    "github": ("https://github.com/bhavukj100", "github.com/bhavukj100"),
    "portfolio": ("https://bhavukj100.github.io", "bhavukj100.github.io"),
    "linkedin": ("https://www.linkedin.com/in/bhavukj100", "linkedin.com/in/bhavukj100"),
}
RETIRED = ["forward it to the hiring team", "interested in applying", "thank you for your time",
           "aligns very well", "i am very interested", "google.com/url", "—"]


def first_name(full):
    return (full or "").strip().split()[0] if (full or "").strip() else ""


def subject(position, company):
    return f"Interest in {position} opportunity @ {company}"


def render_plain(first, position, company):
    return PLAIN.format(first=first, position=position, company=company)


def check_text(text):
    """Return the list of retired phrases found (must be empty)."""
    low = (text or "").lower()
    return [r for r in RETIRED if r in low]


def check_final_html(html):
    problems = check_text(html)
    for key, (href, _) in LINKS.items():
        if f'href="{href}"' not in html:
            problems.append(f"missing {key} link")
    if "<ul>" not in html:
        problems.append("missing bullet list")
    return problems


def next_jobs(con, limit=5, per_company=1, max_age_days=30):
    """By POSTING date tiers: <=3 days, 4-7, 8-14, 15-30 (lowest). Within a tier, the most relevant company
    first (real H-1B data-engineering sponsor history, transfers; mega-brands and staffing firms ranked down),
    then newest."""
    from .collector import score
    rows = con.execute(
        "SELECT j.*, c.priority, c.sponsor_all, c.sponsor_transfers, c.sponsor_de, c.sponsor_dep, c.de_jobs_open, "
        "CASE WHEN j.posted_at >= strftime('%Y-%m-%dT%H:%M:%SZ','now','-3 days') THEN 1 "
        "WHEN j.posted_at >= strftime('%Y-%m-%dT%H:%M:%SZ','now','-7 days') THEN 2 "
        "WHEN j.posted_at >= strftime('%Y-%m-%dT%H:%M:%SZ','now','-14 days') THEN 3 ELSE 4 END AS tier "
        "FROM jobs j LEFT JOIN companies c ON c.name=j.company OR c.display_name=j.company "
        "WHERE (j.status='eligible' OR (j.status='unverified' AND j.source LIKE '%alert')) AND j.posted_at IS NOT NULL "
        "AND replace(replace(j.posted_at,'T',' '),'Z','') >= datetime('now', '-' || ? || ' days') "
        "AND NOT EXISTS (SELECT 1 FROM jobs k WHERE k.company=j.company AND k.status='contacted')",
        (max_age_days,)
    ).fetchall()
    best = {}
    for r in rows:  # one row per job even if several boards share the display name
        d = dict(r)
        d["priority"] = d["priority"] or 3
        d["relevance"] = round(score(d), 1)
        # Jobright/LinkedIn already matched these to Bhavuk's profile: they are the relevant mid-size
        # employers our ATS boards miss (mostly Workday). Ranked up, but the posting must be read first.
        d["needs_check"] = d["status"] == "unverified"
        if d["needs_check"]:
            d["relevance"] += 60
        if d["key"] not in best or d["relevance"] > best[d["key"]]["relevance"]:
            best[d["key"]] = d
    out, seen = [], {}
    for r in sorted(best.values(), key=lambda d: (d["tier"], -d["relevance"], -_ts(d["posted_at"]))):
        if seen.get(r["company"], 0) >= per_company:
            continue
        seen[r["company"]] = seen.get(r["company"], 0) + 1
        out.append(r)
        if len(out) >= limit:
            break
    return out


def _ts(iso):
    from .filters import to_utc
    t = to_utc(iso)
    return t.timestamp() if t else 0


def add_person(con, name, company, role, contact_type, linkedin_url=None, verified_current=False,
               email=None, email_source=None, email_status=None):
    key = (linkedin_url or f"{name.lower()}|{company.lower()}").rstrip("/")
    con.execute(
        "INSERT INTO people(key, name, first_name, company, role, contact_type, linkedin_url, verified_current, "
        "verified_at, email, email_source, email_status, added_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(key) DO UPDATE SET role=excluded.role, verified_current=excluded.verified_current, "
        "verified_at=excluded.verified_at, email=COALESCE(excluded.email, people.email), "
        "email_source=COALESCE(excluded.email_source, people.email_source), "
        "email_status=COALESCE(excluded.email_status, people.email_status)",
        (key, name, first_name(name), company, role, contact_type, linkedin_url, int(verified_current),
         iso() if verified_current else None, email, email_source, email_status, iso()),
    )
    con.commit()
    return key


def import_history(con, items, source="gmail_sent"):
    """items: [{"email": ...}] from Gmail Sent. Idempotent."""
    n = 0
    for it in items:
        e = (it.get("email") or "").strip().lower()
        if "@" not in e:
            continue
        cur = con.execute("INSERT OR IGNORE INTO contact_history(email, domain, source, seen_at) VALUES (?,?,?,?)",
                          (e, e.split("@")[1], source, iso()))
        n += cur.rowcount
    con.commit()
    return n


def contact_check(con, email):
    """Before any draft: has this exact person, or anyone at this company domain, been emailed before?"""
    e = (email or "").lower()
    d = e.split("@")[-1] if "@" in e else ""
    person = already_contacted(con, email=e)
    others = [r[0] for r in con.execute(
        "SELECT email FROM contact_history WHERE domain=? AND email!=? UNION "
        "SELECT p.email FROM drafts dr JOIN people p ON p.key=dr.person_key WHERE dr.status IN ('draft','sent') "
        "AND lower(p.email) LIKE ? AND lower(p.email)!=?", (d, e, "%@" + d, e))]
    return {"email": e, "already_emailed": person, "others_at_company": sorted(set(others)),
            "ok_to_draft": not person}


def already_contacted(con, email=None, person_key=None):
    if email and con.execute("SELECT 1 FROM contact_history WHERE email=lower(?)", (email,)).fetchone():
        return True
    if email:
        r = con.execute(
            "SELECT 1 FROM drafts d JOIN people p ON p.key=d.person_key WHERE lower(p.email)=lower(?) "
            "AND d.status IN ('draft','sent')", (email,)).fetchone()
        if r:
            return True
    if person_key:
        r = con.execute("SELECT 1 FROM drafts WHERE person_key=? AND status IN ('draft','sent')", (person_key,)).fetchone()
        if r:
            return True
    return False


def record_draft(con, job_key, person_key, gmail_draft_id, resume, test=False):
    """test=True records an end-to-end test draft (to Bhavuk himself) without marking the job contacted."""
    if not con.execute("SELECT 1 FROM people WHERE key=?", (person_key,)).fetchone():
        raise ValueError(f"unknown person {person_key!r}: add-person first (keys are case and space sensitive)")
    if not con.execute("SELECT 1 FROM jobs WHERE key=?", (job_key,)).fetchone():
        raise ValueError(f"unknown job {job_key!r}")
    con.execute(
        "INSERT INTO drafts(job_key, person_key, gmail_draft_id, resume, created_at, status) VALUES (?,?,?,?,?,?) "
        "ON CONFLICT(job_key, person_key) DO UPDATE SET gmail_draft_id=excluded.gmail_draft_id, resume=excluded.resume, "
        "status=excluded.status, created_at=excluded.created_at",
        (job_key, person_key, gmail_draft_id, resume, iso(), "test" if test else "draft"),
    )
    if not test:
        con.execute("UPDATE jobs SET status='contacted' WHERE key=?", (job_key,))
    con.commit()


EMAIL_PATTERNS = {
    "first.last": "{f}.{l}", "flast": "{fi}{l}", "first": "{f}", "firstlast": "{f}{l}", "first_last": "{f}_{l}",
}


def apply_pattern(pattern, full_name, domain):
    parts = [re.sub(r"[^a-z]", "", p.lower()) for p in full_name.split() if p]
    if len(parts) < 2:
        return None
    f, l = parts[0], parts[-1]
    tpl = EMAIL_PATTERNS.get(pattern)
    return (tpl.format(f=f, l=l, fi=f[0]) + "@" + domain) if tpl else None
