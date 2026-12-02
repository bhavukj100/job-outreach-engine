# Flow: how a job becomes a Gmail draft

```
Gmail alerts (Jobright, LinkedIn)   Seed lists (9,945 board addresses, Jul-Aug 2026 list + DOL H-1B data)   Company job boards (Greenhouse, Lever, Ashby)
        |                                        |                                        |
  Alert intake (Claude + Haiku)          Collector (GitHub Actions, weekdays 6:13 AM ET, no Claude)
        |                                        |
        +---------------> Filter: data role? US? sponsors H-1B? posted in last 30 days?
                                     |
                              Safety guard (caps, pacing, 24h pause on 429/captcha, request log)
                                     |
                              joe.sqlite3 (GitHub branch `state`)
                                     |
                 Outreach (Claude): pick job -> find recruiter + hiring lead -> verify on LinkedIn (screenshot)
                                    -> email via Hunter.io or known pattern -> Gmail draft + resume -> fix links
                                     |
                              Gmail Drafts -> Bhavuk reviews and sends
```

## 1. Collector (no Claude tokens)
1. GitHub Actions starts at 6:13 AM ET on weekdays (`.github/workflows/collector.yml`).
2. Runs all tests first. If any test fails, nothing touches a real site.
3. `tools/state.sh pull` loads the database from branch `state`.
4. `joe discover --limit 30`: finds the job board of companies first seen in alert emails.
5. `joe collect --max-minutes 40`: takes boards that are due, best first (score below), round-robin over Greenhouse, Lever and Ashby.
   - Each request: guard check (cap, gap, breaker), conditional GET, logged.
   - Only data-titled jobs are stored. Descriptions fetched only for new ones.
   - Filter: title, not manager level, US location, no "no sponsorship / citizenship / clearance / ITAR", posted within 30 days.
   - Postings gone from the board become `closed`. Boards that 404 twice become `dead`.
   - Next check: daily if the board has data jobs, every 3 days for known sponsors, weekly to every 4 weeks otherwise.
6. `tools/state.sh push` saves the database back to branch `state`.

## 2. Alert intake (Claude, cheap)
1. Gmail search for Jobright and LinkedIn alert emails from the last 2 days (read-only, links never opened).
2. Single-job alerts are parsed from the subject by code. Digest emails go to a Haiku helper.
3. `joe ingest-alerts`: new jobs are stored, new companies are queued for board discovery. Alert jobs expire after 14 days.

## 3. Outreach (Claude)
1. `joe next`: freshest jobs first by posting date (0-3 days, 4-7, 8-14, 15-30), one per company, never one already contacted.
2. For each job: a recruiter and a hiring lead, current role checked on LinkedIn by screenshot (max 30 views a day).
3. Email from Hunter.io (max 5 a day, 45 a month) or a known company pattern, marked as guessed.
4. Gmail draft with the final template and the 1-page resume; real links added in Gmail web (`tools/gmail_links.js`); checked with `joe check-html`.
5. `joe record-draft`: the job is marked contacted. Bhavuk sends the drafts himself.

## Company score (who is checked first)
priority list (+100 / +40) + data-engineering H-1B filings (x2, max 50) + transfer cases (x0.2, max 200) + any H-1B filing (+30) + open data jobs (x10) - 40 if the employer is H-1B dependent (staffing firm signal).
