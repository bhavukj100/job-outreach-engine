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
    title = job.get("title", "")
    if company:  # "Observe by Snowflake" is not a Snowflake skill
        for w in re.findall(r"[a-z0-9]+", company.lower()):
            if len(w) > 3:
                title = re.sub(r"\b" + re.escape(w) + r"\b", " ", title, flags=re.I)
    if not _has(title, targets.get("title_include", [])):
        return False, "title not a data role"
    bad = _has(title, targets.get("title_exclude", []))
    if bad:
        return False, f"title excluded ({bad})"
    loc = job.get("location", "") or ""
    if loc:
        us = _has(loc, targets.get("us_location_terms", []))
        non_us = _has(loc, targets.get("non_us_terms", []))
        if non_us and not us:
            return False, f"not US ({loc})"
        if not us and not job.get("remote"):
            return False, f"location unclear ({loc})"
    blocker = _has(job.get("text", ""), targets.get("hard_reject_terms", []))
    if blocker:
        return False, f"posting says '{blocker}'"
    return True, "ok"
