"""Parse job-alert EMAILS (Jobright, LinkedIn) from Bhavuk's own Gmail. Zero site risk: no website is opened.

Input: a JSON list of {"id", "date", "sender", "subject"} as returned by the Gmail connector search.
Most alerts carry company and title in the subject, so bodies are only needed for digest emails.
"""
import re

PATTERNS = [
    # Jobright: "Carvana just posted a 96% match Senior Data Engineer role 7 minutes ago"
    ("jobright", re.compile(r"^(?P<company>.+?) just posted an? \d+% match (?P<title>.+?) role\b", re.I)),
    # LinkedIn: "American Express is hiring: Senior Data Engineer"
    ("linkedin", re.compile(r"^(?P<company>.+?) is hiring: (?P<title>.+)$", re.I)),
    # LinkedIn: "You may be a fit for MSR Technology Group's Full Time - GCP Data Engineer role"
    ("linkedin", re.compile(r"^You may be a fit for (?P<company>.+?)['’]s (?P<title>.+?) role$", re.I)),
    # LinkedIn: "Bhavuk, apply now to 'Senior Data Engineer, C&I at EnergyHub'"
    ("linkedin", re.compile(r"apply now to ['‘’\"](?P<title>.+) at (?P<company>.+?)['‘’\"]$", re.I)),
    # LinkedIn digest: "Parfums de Marly Data Engineer and 1 other job you may be interested in" (title/company ambiguous)
]


def parse_subject(sender, subject):
    s = (subject or "").strip()
    snd = (sender or "").lower()
    for src, pat in PATTERNS:
        if src == "jobright" and "jobright" not in snd:
            continue
        if src == "linkedin" and "linkedin" not in snd:
            continue
        m = pat.search(s)
        if m:
            return {"company": m.group("company").strip(), "title": m.group("title").strip(), "source": f"{src}_alert"}
    return None


def parse_many(items):
    """Returns (jobs, unparsed). Unparsed alert emails (digests) are left for an LLM helper to read."""
    jobs, unparsed = [], []
    for it in items:
        j = parse_subject(it.get("sender"), it.get("subject"))
        if j:
            j.update({"email_id": it.get("id"), "date": it.get("date"), "location": it.get("location", ""),
                      "text": it.get("text", "")})
            jobs.append(j)
        elif "jobalerts" in (it.get("sender") or "") or "jobright" in (it.get("sender") or ""):
            unparsed.append(it)
    return jobs, unparsed
