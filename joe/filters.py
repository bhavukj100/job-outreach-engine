"""Job eligibility: title fit, IC-only, US location, and H-1B blockers."""
import re


def _has(text, terms):
    low = (text or "").lower()
    for t in terms:
        t = t.lower()
        pat = re.escape(t)
        if t[:1].isalnum():
            pat = r"\b" + pat
        if t[-1:].isalnum():
            pat = pat + r"\b"
        if re.search(pat, low):
            return t
    return None


def evaluate(job, targets, company=None):
    """Return (eligible: bool, reason: str)."""
    title = job.get("title") or ""
    if company:  # "Observe by Snowflake" is not a Snowflake skill
        for w in re.findall(r"[a-z0-9]+", company.lower()):
            if len(w) > 3:
                title = re.sub(r"\b" + re.escape(w) + r"\b", " ", title, flags=re.I)
    if not _has(title, targets.get("title_include", [])):
        return False, "title not a data role"
    bad = _has(title, targets.get("title_exclude", []))
    if bad:
        return False, f"title excluded ({bad})"
    loc = job.get("location") or ""
    if loc:
        us = _has(loc, targets.get("us_location_terms", []))
        non_us = _has(loc, targets.get("non_us_terms", []))
        if non_us and not us:
            return False, f"not US ({loc})"
        remote = job.get("remote") or re.search(r"\bremote\b", loc, re.I)
        if not us and not remote:
            return False, f"location unclear ({loc})"
    age = age_days(job)
    max_age = targets.get("max_age_days", 14)
    if age is not None and age > max_age:
        return False, f"stale: posted {int(age)} days ago"
    blocker = _has(job.get("text") or "", targets.get("hard_reject_terms", []))
    if blocker:
        return False, f"posting says '{blocker}'"
    return True, "ok"


def to_utc(v):
    """Vendor dates -> datetime UTC. Lever uses epoch ms; others ISO 8601."""
    from datetime import datetime, timezone
    if v in (None, "", "None"):
        return None
    try:
        v = str(v)
        if v.isdigit():
            return datetime.fromtimestamp(int(v) / 1000, timezone.utc)
        d = datetime.fromisoformat(v.replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def age_days(job, now=None):
    from datetime import datetime, timezone
    d = to_utc(job.get("posted_at"))
    if not d:
        return None
    return ((now or datetime.now(timezone.utc)) - d).total_seconds() / 86400
