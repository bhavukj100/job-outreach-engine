# Justification and testing report

## Why this design
- **Safety first.** The guard sits in front of every request: daily and monthly caps, a minimum gap per site, a 24 h pause on any 429/401/403 or captcha text, and a request log. It already stopped Greenhouse once on its own.
- **Fresh jobs, broad coverage.** 9,945 board addresses (a Jul-Aug 2026 list; only 1,726 confirmed live so far, about 9% dead) plus daily alert emails, ranked by real H-1B data, filtered to postings from the last 30 days.
- **Low cost.** Collection runs on GitHub Actions with no Claude tokens. Claude is used only for Gmail alerts and outreach.
- **You stay in control.** Drafts only, never sent. Every person is checked to be in the role now (two bounces taught this).
- **Inspectable.** One SQLite file, one git branch, one dashboard, all code and tests in one repo.

## What it does not do yet (honest list)
- Companies on Workday, iCIMS or their own sites are reached only through alert emails.
- The board directory is from Jul-Aug 2026; the live check is the truth (about 9% dead).
- Alert-email jobs have no posting link until outreach finds it on the company site.
- The scheduled collector has not yet had a run with fresh daily caps (first: Dec 2, 6:13 AM ET).

## Testing report (as of Dec 1, 2026)
**Automated: 40 tests, all passing; run on every push and before every scheduled collection.**

| Area | Tests | What is proven |
|---|---|---|
| Safety guard | 6 | Jobright and unknown sites refused; daily and monthly caps; pacing gap; stop words and 429 trip the 24 h pause |
| Caching | 1 | Unchanged board costs one request; 304 handled |
| Filters | 1 | Data titles only; manager, intern, frontend, sales out; non-US out; sponsorship, clearance, ITAR wording out; company name not read as a skill |
| Freshness | 1 | Over 30 days marked stale and never offered; order is 0-3, 4-7, 15-30 days |
| Ranking and scheduling | 2 | Known H-1B sponsors checked first; recheck interval backs off when a board is empty |
| Collector end to end (fake boards) | 7 | Correct keep/skip; descriptions only for new data jobs; second run same day makes no requests; removed postings closed; contacted job never touched; 429 on one vendor does not stop others; dead boards dropped and alert jobs expire; dry run makes no requests; board discovery |
| Break-it (fake failures) | 8 | Captcha page with HTTP 200 trips the pause; broken JSON, 5xx, network down, read timeout and junk fields no longer crash a run or wrongly drop a board (5 bugs found and fixed) |
| Alert emails | 1 | Jobright and LinkedIn subjects parsed; skip and done companies ignored; new companies queued |
| Email addresses | 1 | Pattern applied per domain; trusted only with 2+ agreeing sources and no bounces; a bounce lowers trust; Hunter never called without a key |
| Outreach | 2 | Template matches the final format; drafts idempotent; same email never contacted twice |
| Data loading | 3 | Board directory and H-1B data load; Excel export; database save and load through a git remote |

**Manual end-to-end checks**
- Live collection: 1,726 real boards checked; the guard paused Greenhouse after its 429.
- Live alert intake: 124 jobs from 7 days of emails.
- One real test draft to Bhavuk's own address: picked job, rendered template, attached resume, real links added in Gmail web, verified through Gmail, recorded as a test so the job stays open.
- GitHub Actions run: all steps passed (it checked 0 boards because the day's caps were already used).

**Smoke test, Dec 1 at 9:40 PM:** all 9 stages ran live. Collector on GitHub (466 boards in 6 min, 8 new jobs), alert intake (6 new jobs), job pick (Stripe), LinkedIn (2 page views), email via public pattern, 2 real drafts verified in Gmail, recorded, state and dashboard saved. Gap found and closed: email finding. Gap found and accepted: Workday blocked.

**Test round, Dec 1, 10 PM:** 12 jobs, 8 drafts first pass; Hunter then checked 10 addresses: 6 confirmed, 2 corrected (drafts recreated), 1 not found, 1 rejected (look-alike domain). Found and fixed: alert jobs used before verification; test-then-real draft label; drafts recorded against unknown people; India-only LinkedIn results.

**Wide smoke test, Dec 1, 11 PM:** audit of 10,041 companies and the top 20 queued jobs; 400-board collect (Greenhouse paused by its breaker, 15 new jobs, 13 eligible); 28 new alert emails ingested. Found and fixed: wrong sponsor matches, pre-IPO list outranking real sponsors, 'Remote, Ontario' treated as US, an aggregator ranked 2nd, alert jobs never reaching outreach.

**Bugs found by testing and fixed:** cache skipping unchanged boards wrongly; "intern" matching "Internals"; two companies matched to the wrong boards; 676 MB database from stored pages; freshness measured by first-seen date; five crash bugs from bad network answers.
