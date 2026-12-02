# Decisions

Each entry: what was decided, why, and what it costs. Newest last.

| # | Date | Decision | Why | Trade-off |
|---|------|----------|-----|-----------|
| 1 | Dec 1 | Stop using the Jobright website; read only its alert emails | Account suspended for automated activity | Lose Jobright's people search; replaced by LinkedIn checks + Hunter.io |
| 2 | Dec 1 | Two services: Collector and Outreach, run alone or in sequence | Collecting must never block or risk outreach; inspired by ChainScout | Two schedules to watch |
| 3 | Dec 1 | SQLite in one file | Small data (2.4 MB), zero setup, easy to inspect and back up | Not for many writers at once (only one runs at a time) |
| 4 | Dec 1 | Safety guard in front of every external call | No ban again; every request capped, paced and logged | Slower collection |
| 5 | Dec 1 | Official public job-board APIs (Greenhouse, Lever, Ashby) | No login, meant for programs, nothing tied to Bhavuk's accounts | Misses companies on Workday and other systems |
| 6 | Dec 1 | Company universe from a public directory of 9,945 board addresses (Jul-Aug 2026) instead of a hand list | A 28-company list was too small | Directory is third-party and 4 months old; about 9% of boards were dead |
| 7 | Dec 1 | Rank (not filter) companies by DOL FY2026 H-1B data | Known sponsors and transfer-friendly employers first | Name matching is fuzzy; only affects order |
| 8 | Dec 1 | Collector runs on GitHub Actions | Zero Claude tokens, runs without the Mac | Uses GitHub free minutes (~1,200 of 2,000 a month) |
| 9 | Dec 1 | Database saved on git branch `state`, replaced each run | Next run continues where the last stopped; no extra service | Only the latest copy is kept on that branch |
| 10 | Dec 1 | Greenhouse slowed to 1 request every 4 s, 400 a day | It answered 429 at ~1 request/s | Full first sweep takes about a week |
| 11 | Dec 1 | Any new site or higher limit starts slow; raised only after a week with zero 429s | Never trade safety for speed | Slower ramp-up |
| 12 | Dec 1 | Freshness by the posting date, not by when we first saw the job | First sweep made old postings look new | Jobs without a date are not offered |
| 13 | Dec 1 | Window 30 days; priority 0-3, 4-7, 8-14, 15-30 days | Early applicants win; December slows hiring, so 2-4 week old roles are often still open | 15-30 day jobs rarely reached |
| 14 | Dec 1 | Alert emails are a daily source and grow the company list | Jobright and LinkedIn already find fresh jobs; zero site risk | Alert jobs need a posting check before drafting |
| 15 | Dec 1 | Reading websites with Bhavuk's account by screenshot / visible page only | Precaution requested by Bhavuk | More tokens per page |
| 16 | Dec 1 | No deliberate load-testing of any site | That is abuse of someone else's service | Limits learned from docs, headers and real answers only |
| 17 | Dec 1 | Re-use career-ops company list (19 boards, priority 2) | Bhavuk's own data, idle since May; avoids starting over | Slight bias toward data-tooling companies in check order only |
| 18 | Dec 1 | Re-use the existing "Job Outreach Command Center" dashboard | Fewer artifacts | Old Jobright-era tables removed from it |
| 19 | Dec 2 | Do not use Workday job boards | Our first single test request got a 429; the safety rule says stop | Big companies (Amex, banks) reach us only through alert emails |
| 20 | Dec 2 | Email addresses: Hunter.io when Bhavuk adds a key; otherwise the company's pattern from public pages, cached per domain | Hunter.io needs an account only Bhavuk can create | Pattern emails are unverified; first-name-only formats can collide; every one is marked and shown before sending; a bounce lowers trust in that pattern |
| 21 | Dec 2 | Use the Hunter connector (Email Finder, Email Verifier, Domain Search) before any pattern | Bhavuk's own Hunter account; addresses checked against the mail server | Free plan: 50 credits a month (1 per address found) |
| 22 | Dec 2 | Reject any address outside the company's own domain | Hunter returned alexsantosh@roblox.ru.net for a Roblox recruiter | A real address on an odd domain would be skipped |
| 23 | Dec 2 | Always run the contact check before creating a draft | A duplicate Kiara draft was created because the check was skipped | One extra command per draft |
| 24 | Dec 2 | Rank by real H-1B data-engineering sponsor history; hand-picked list worth +20 (was +100); employers with 3,000+ H-1B filings ranked down | Big brands crowded out the mid-size sponsors that match Bhavuk's situation | Some strong big-brand jobs appear lower |
| 25 | Dec 2 | Sponsor matching: exact legal name first, loose name only if unique and 6+ letters | 'Block Labs' and 'The Block' were given Block, Inc.'s H-1B numbers | Fewer matches (1,494) but correct ones |
| 26 | Dec 2 | Fresh Jobright/LinkedIn alert jobs enter the outreach queue marked 'check posting first' | They are the relevant employers (mostly on Workday, which we can't read); before, they stayed unverified forever | Each needs a posting check before drafting |
| 27 | Dec 2 | 'Remote' alone no longer counts as US; aggregators (Jobgether, Dice, Lensa, Jobot) skipped | 'Remote, Ontario' passed; Jobgether reposts other employers' jobs | None |

