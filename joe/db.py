import sqlite3
from datetime import datetime, timezone

from .config import db_path

SCHEMA = """
CREATE TABLE IF NOT EXISTS companies (
    name TEXT PRIMARY KEY,
    ats TEXT,                 -- greenhouse | lever | ashby | none
    token TEXT,
    priority INTEGER DEFAULT 2,
    defense INTEGER DEFAULT 0,
    last_checked TEXT,
    board_hash TEXT,          -- hash of the board body last processed (skip work if unchanged)
    notes TEXT,
    source TEXT,              -- config | ats_directory | alert | lca
    display_name TEXT,
    sponsor_all INTEGER DEFAULT 0,       -- certified H-1B LCAs, FY2026 (DOL)
    sponsor_transfers INTEGER DEFAULT 0, -- of those, change-of-employer (transfer) cases
    sponsor_de INTEGER DEFAULT 0,        -- data-engineering LCAs
    sponsor_dep REAL,                    -- H-1B dependent share (staffing-firm signal)
    de_jobs_open INTEGER DEFAULT 0,      -- eligible data jobs seen on last check
    misses INTEGER DEFAULT 0,            -- consecutive checks with no data-titled jobs
    next_check TEXT
);
CREATE INDEX IF NOT EXISTS companies_due ON companies(next_check);
CREATE TABLE IF NOT EXISTS jobs (
    key TEXT PRIMARY KEY,     -- <source>:<company>:<job id>, stable across runs
    company TEXT NOT NULL,
    title TEXT NOT NULL,
    location TEXT,
    url TEXT,
    source TEXT,              -- greenhouse | lever | ashby | jobright_alert | wellfound
    posted_at TEXT,
    first_seen TEXT,
    last_seen TEXT,
    status TEXT DEFAULT 'new',-- new | eligible | skipped | contacted | closed
    skip_reason TEXT,
    content_hash TEXT
);
CREATE INDEX IF NOT EXISTS jobs_status ON jobs(status);
CREATE INDEX IF NOT EXISTS jobs_company ON jobs(company);
CREATE TABLE IF NOT EXISTS people (
    key TEXT PRIMARY KEY,     -- linkedin url, or lower(name)|company
    name TEXT,
    first_name TEXT,
    company TEXT,
    role TEXT,
    contact_type TEXT,        -- Recruiter | Hiring lead
    linkedin_url TEXT,
    verified_current INTEGER DEFAULT 0,
    verified_at TEXT,
    email TEXT,
    email_source TEXT,        -- hunter | pattern | known
    email_status TEXT,        -- valid | accept_all | unknown | guessed | bounced
    added_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS people_email ON people(email) WHERE email IS NOT NULL;
CREATE TABLE IF NOT EXISTS drafts (
    job_key TEXT,
    person_key TEXT,
    gmail_draft_id TEXT,
    resume TEXT,
    created_at TEXT,
    status TEXT DEFAULT 'draft',  -- draft | sent | bounced | removed
    PRIMARY KEY (job_key, person_key)
);
CREATE TABLE IF NOT EXISTS contact_history (
    email TEXT PRIMARY KEY,   -- every address Bhavuk already emailed, from Gmail Sent (any tool, any time)
    domain TEXT,
    source TEXT,
    seen_at TEXT
);
CREATE INDEX IF NOT EXISTS contact_history_domain ON contact_history(domain);
CREATE TABLE IF NOT EXISTS requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT,
    day TEXT,
    month TEXT,
    site TEXT,
    kind TEXT,
    url TEXT,
    status TEXT,
    note TEXT
);
CREATE INDEX IF NOT EXISTS requests_site_day ON requests(site, day);
CREATE TABLE IF NOT EXISTS http_cache (
    url TEXT PRIMARY KEY,
    etag TEXT,
    last_modified TEXT,
    body_hash TEXT,
    body TEXT,
    fetched_at TEXT
);
CREATE TABLE IF NOT EXISTS breaker (
    site TEXT PRIMARY KEY,
    tripped_at TEXT,
    until TEXT,
    reason TEXT
);
"""


def now():
    return datetime.now(timezone.utc)


def iso(dt=None):
    return (dt or now()).strftime("%Y-%m-%dT%H:%M:%SZ")


def connect(path=None):
    p = path or db_path()
    if str(p) != ":memory:":
        from pathlib import Path
        Path(p).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(p))
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=DELETE")
    con.executescript(SCHEMA.replace("CREATE INDEX IF NOT EXISTS companies_due ON companies(next_check);", ""))
    migrate(con)
    con.execute("CREATE INDEX IF NOT EXISTS companies_due ON companies(next_check)")
    return con


def migrate(con):
    """Add columns introduced after the first release (SQLite has no ADD COLUMN IF NOT EXISTS)."""
    have = {r[1] for r in con.execute("PRAGMA table_info(companies)")}
    for col, typ in [("board_hash", "TEXT"), ("source", "TEXT"), ("display_name", "TEXT"),
                     ("sponsor_all", "INTEGER DEFAULT 0"), ("sponsor_transfers", "INTEGER DEFAULT 0"),
                     ("sponsor_de", "INTEGER DEFAULT 0"), ("sponsor_dep", "REAL"),
                     ("de_jobs_open", "INTEGER DEFAULT 0"), ("misses", "INTEGER DEFAULT 0"), ("next_check", "TEXT")]:
        if col not in have:
            con.execute(f"ALTER TABLE companies ADD COLUMN {col} {typ}")
    con.commit()
