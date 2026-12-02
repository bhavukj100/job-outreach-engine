# Safety rules (read before every run)

Goal: never get an account banned again. Jobright suspended the account on Dec 1, 2026 for automated activity.

## Site risk

| Site | Risk | How we use it |
|---|---|---|
| Jobright website | Banned | Never opened. Only its alert EMAILS in Gmail are read. `jobright` is `blocked: true` in config. |
| LinkedIn | Highest | Agent views a few profiles at human pace to verify a person's current role. No scraping, no bulk search, no automation tools, no cookies given to anyone. Cap 30 views/day, 40s gap. |
| Wellfound | High | Only through a no-login Apify actor. Never Bhavuk's Wellfound login or cookies. 1 run/day. |
| Apify | Depends on actor | Never run an actor that asks for LinkedIn/Wellfound cookies, a session, or a login. Public-data actors only. |
| Hunter.io | Low | Free plan: 50 credits/month. Cap 5/day, 45/month (5 kept spare). |
| Greenhouse / Lever / Ashby | Lowest (no account involved) | Official public job-board APIs, no login. Cached (ETag + hash). Greenhouse 600/day at 3s (it sent a 429 at ~1 req/s on Dec 1; breaker held it 24h), Lever 800/day and Ashby 1000/day at 1.5s. |
| Gmail | Low | Drafts only. Never send. Cap 40 drafts/day. |

## How we read data

- Job alerts: read from Bhavuk's own Gmail (connector, read-only). Alert links are never opened.
- Websites with his accounts (LinkedIn, Gmail web, Wellfound): read the way a person does, by looking at the page (screenshots or reading the visible page), one page at a time at human pace. No scripted DOM scraping, no bulk JavaScript extraction, no hidden API calls with his cookies. The only script allowed is the Gmail draft link fix, which edits his own draft.
- Note: a site sees page loads, not whether we read by screenshot or text. Volume and pace are what keep an account safe, so the caps below still apply in full.
- Public job-board APIs (Greenhouse, Lever, Ashby) are meant for programs and need no account; they are read directly, slowly.
- Bulk reading and parsing (digest emails, long postings) can be handed to a helper model (a subagent); it gets the same rules: read-only, no links opened, no sends.

## Hard rules

0. New site or raised limit: start slow (5s gap, small cap) and raise only after a full week with zero 429s. Never speed up to "finish faster".

1. Every external action calls `python3 -m joe guard-check <site>` first and `guard-record` after. Refused means stop that site, no retry, no workaround.
2. Any of these on any page trips the breaker for 24h: captcha, "verify you are human", "unusual activity", "suspicious activity", "restricted", "suspended", "too many requests", "rate limit", "automated activity", HTTP 401/403/429. Then tell Bhavuk.
3. Never type passwords, never create accounts, never accept terms, never hand cookies to third-party tools.
4. Never send email. Drafts only; Bhavuk reviews and sends.
5. Before writing to a person, verify on LinkedIn they are currently in that role (bounces: Brian at Life360, Amanda at Atlassian).
6. One job per company per run, max 2 people per job (a recruiter and a hiring lead), dedupe on email across all history.
7. A breaker is reset only by Bhavuk saying so (`guard-reset` is not exposed in the CLI on purpose).
