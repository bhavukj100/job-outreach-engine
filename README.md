# job-outreach-engine (`joe`)

Two independent services that can run alone or in sequence, with a safety guard in front of every external call.

```
 Jobright alert emails (Gmail) ─┐
 Greenhouse / Lever / Ashby API ─┼─► COLLECTOR ─► SQLite (jobs, companies) ─► OUTREACH ─► Gmail drafts
 Wellfound (Apify, no login) ───┘        ▲                                    │  ▲
                                         └──────── GUARD (caps, pacing, ───────┘  └ LinkedIn check + Hunter.io
                                                   breaker, ledger)
```

## Scale: the company universe

The collector does not depend on a hand-picked list.

- **9,945 board addresses** (a third-party list crawled Jul-Aug 2026, not live jobs; about 9% were dead where checked; 1,726 confirmed so far) from the LastRound AI ATS Company Directory (CC BY 4.0, https://datahub.io/lastroundai-hiring-data/lastroundai-hiring-data/ats-directory). Attribution required and given here.
- **31,000+ H-1B employers** from DOL OFLC FY2026 LCA disclosure data (official public data), with data-engineering LCAs and change-of-employer (transfer) counts per employer. Used to rank, not to gate. Rebuild with `tools/build_h1b_seed.py`.
- Companies from Jobright alert emails and config.yaml are added on top and discovered automatically.

Scheduling (priority queue + adaptive refresh):
- Score = priority list + H-1B data-engineering sponsorship + transfer history + open data jobs; H-1B-dependent staffing firms ranked down.
- Boards with open data roles: re-check daily. Known sponsors: every 3 days. Others: weekly, backing off to every 4 weeks when empty. Dead boards: every 4 weeks.
- Round-robin across Greenhouse/Lever/Ashby so per-site pacing overlaps (about 3 requests/second overall, 1/second per site).
- Greenhouse list calls are light; descriptions are fetched only for new data-titled jobs.
- Only data-titled jobs are stored; postings that vanish are marked closed.

## Commands

```
python3 -m joe discover            # find each company's public board (one time, cached in DB)
python3 -m joe seed                # load the board directory + H-1B sponsor data
python3 -m joe collect --max-minutes 45  # check due boards, best first
python3 -m joe coverage            # how much of the universe is covered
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
