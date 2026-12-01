# job-outreach-engine (`joe`)

Two independent services that can run alone or in sequence, with a safety guard in front of every external call.

```
 Jobright alert emails (Gmail) ─┐
 Greenhouse / Lever / Ashby API ─┼─► COLLECTOR ─► SQLite (jobs, companies) ─► OUTREACH ─► Gmail drafts
 Wellfound (Apify, no login) ───┘        ▲                                    │  ▲
                                         └──────── GUARD (caps, pacing, ───────┘  └ LinkedIn check + Hunter.io
                                                   breaker, ledger)
```

## Commands

```
python3 -m joe discover            # find each company's public board (one time, cached in DB)
python3 -m joe collect             # pull boards, filter, store new jobs (unchanged boards are skipped)
python3 -m joe ingest-alerts f.json# load jobs parsed from Jobright alert emails
python3 -m joe next --limit 5      # next eligible jobs, one per company, not yet contacted
python3 -m joe add-person ...      # store a verified contact
python3 -m joe contacted EMAIL     # dedupe check before drafting
python3 -m joe render FIRST POSITION COMPANY
python3 -m joe check-html body.html# final-format check (links, bullets, no retired phrases)
python3 -m joe record-draft JOB PERSON DRAFT_ID RESUME
python3 -m joe guard-status | guard-check SITE | guard-record ... | guard-trip SITE REASON
python3 -m joe export out.xlsx     # Jobs, People, Drafts, Safety log sheets
```

## Design choices

- Idempotent keys: `source:company:job_id` for jobs, `(job, person)` for drafts, unique email for people.
- Caching: conditional GET (ETag/Last-Modified) plus a board hash, so unchanged boards cost one cheap request and no processing.
- Circuit breaker: any 401/403/429 or stop phrase disables the site for 24h.
- Token bucket style pacing: per-site daily/monthly caps and a minimum gap.
- Append-only ledger (`requests`) so usage per site is always visible.

See SAFETY.md. Run tests with `python3 -m pytest -q`.
