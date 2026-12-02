"""Email addresses: company patterns from public sources (cached), Hunter.io when Bhavuk adds a key, bounce feedback.

Order of trust: hunter (verified) > pattern from 2+ public sources agreeing > pattern from 1 source.
Every pattern-based address is marked so Bhavuk sees it before sending.
"""
import json
import os
import re
import urllib.parse
import urllib.request

from .db import iso

SCHEMA = """
CREATE TABLE IF NOT EXISTS email_patterns (
    domain TEXT PRIMARY KEY,
    pattern TEXT NOT NULL,        -- first | first.last | flast | firstlast | first_last | last
    share REAL,                   -- share of mailboxes using it, from the public source (0-1)
    sources TEXT,                 -- where the pattern came from
    agree INTEGER DEFAULT 1,      -- how many independent sources agree
    bounces INTEGER DEFAULT 0,
    checked_at TEXT
);
"""
FORMATS = {"first": "{f}", "first.last": "{f}.{l}", "flast": "{fi}{l}", "firstlast": "{f}{l}",
           "first_last": "{f}_{l}", "last": "{l}", "f.last": "{fi}.{l}", "firstl": "{f}{li}"}


def ensure(con):
    con.executescript(SCHEMA)


def _clean(s):
    return re.sub(r"[^a-z]", "", (s or "").lower())


def set_pattern(con, domain, pattern, share=None, sources="", agree=1):
    ensure(con)
    if pattern not in FORMATS:
        raise ValueError(f"unknown pattern {pattern}; use one of {sorted(FORMATS)}")
    con.execute("INSERT INTO email_patterns(domain, pattern, share, sources, agree, checked_at) VALUES (?,?,?,?,?,?) "
                "ON CONFLICT(domain) DO UPDATE SET pattern=excluded.pattern, share=excluded.share, "
                "sources=excluded.sources, agree=excluded.agree, checked_at=excluded.checked_at",
                (domain.lower(), pattern, share, sources, agree, iso()))
    con.commit()


def guess(con, full_name, domain):
    """Returns {email, status, why} or None when no pattern is known."""
    ensure(con)
    row = con.execute("SELECT * FROM email_patterns WHERE domain=?", (domain.lower(),)).fetchone()
    if not row:
        return None
    parts = [p for p in (_clean(x) for x in full_name.split()) if p]
    if not parts:
        return None
    f, l = parts[0], parts[-1] if len(parts) > 1 else ""
    if "{l" in FORMATS[row["pattern"]] and not l:
        return None
    email = FORMATS[row["pattern"]].format(f=f, l=l, fi=f[:1], li=l[:1]) + "@" + domain.lower()
    confident = (row["agree"] or 1) >= 2 and (row["share"] or 0) >= 0.6 and (row["bounces"] or 0) == 0
    return {"email": email, "status": "pattern" if confident else "guessed",
            "why": f"{row['pattern']} used by about {int((row['share'] or 0) * 100)}% at {domain} ({row['sources']})"}


def hunter_find(guard, first, last, domain, opener=None):
    """Hunter.io email finder. Needs HUNTER_API_KEY set by Bhavuk (never typed by Claude). Guarded and logged."""
    key = os.environ.get("HUNTER_API_KEY")
    if not key:
        return None
    guard.check("hunter")
    q = urllib.parse.urlencode({"domain": domain, "first_name": first, "last_name": last, "api_key": key})
    url = "https://api.hunter.io/v2/email-finder?" + q
    try:
        with (opener or urllib.request.urlopen)(urllib.request.Request(url), timeout=30) as r:
            data = json.loads(r.read().decode())
        guard.record("hunter", "email-finder", f"hunter:{domain}", "200")
    except urllib.error.HTTPError as e:
        guard.record("hunter", "email-finder", f"hunter:{domain}", str(e.code))
        if e.code in (401, 403, 429):
            guard.trip("hunter", f"HTTP {e.code}")
        return None
    d = (data or {}).get("data") or {}
    if not d.get("email"):
        return None
    return {"email": d["email"], "status": "valid" if (d.get("score") or 0) >= 80 else "hunter_low",
            "why": f"Hunter.io score {d.get('score')}"}


def mark_bounced(con, email):
    """A bounce marks the person and counts against the domain's pattern (2 bounces: pattern no longer trusted)."""
    ensure(con)
    domain = email.split("@")[-1].lower()
    con.execute("UPDATE people SET email_status='bounced' WHERE lower(email)=lower(?)", (email,))
    con.execute("UPDATE drafts SET status='bounced' WHERE person_key IN (SELECT key FROM people WHERE lower(email)=lower(?))", (email,))
    con.execute("UPDATE email_patterns SET bounces=bounces+1 WHERE domain=?", (domain,))
    con.commit()


def hunter_verify(guard, email, opener=None):
    """Hunter.io email verifier: deliverable / risky / undeliverable. Guarded, logged, needs HUNTER_API_KEY."""
    key = os.environ.get("HUNTER_API_KEY")
    if not key:
        return None
    guard.check("hunter")
    url = "https://api.hunter.io/v2/email-verifier?" + urllib.parse.urlencode({"email": email, "api_key": key})
    try:
        with (opener or urllib.request.urlopen)(urllib.request.Request(url), timeout=60) as r:
            d = (json.loads(r.read().decode()) or {}).get("data") or {}
        guard.record("hunter", "email-verifier", f"hunter:{email.split('@')[-1]}", "200")
    except urllib.error.HTTPError as e:
        guard.record("hunter", "email-verifier", f"hunter:{email.split('@')[-1]}", str(e.code))
        if e.code in (401, 403, 429):
            guard.trip("hunter", f"HTTP {e.code}")
        return None
    return {"email": email, "result": d.get("result") or d.get("status"), "score": d.get("score")}


def domain_ok(email, company_domain):
    """Reject any address outside the company's own domain (Hunter once returned roblox.ru.net for Roblox)."""
    d = (email or "").lower().rsplit("@", 1)[-1]
    c = (company_domain or "").lower()
    return bool(d) and (d == c or d.endswith("." + c))
