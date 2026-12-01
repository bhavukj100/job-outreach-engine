"""Public job-board APIs (no login): Greenhouse, Lever, Ashby."""
import html
import re

from ..guard import Blocked
from ..http import fetch

URLS = {
    "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{t}/jobs",
    "lever": "https://api.lever.co/v0/postings/{t}?mode=json",
    "ashby": "https://api.ashbyhq.com/posting-api/job-board/{t}?includeCompensation=true",
}

TAG = re.compile(r"<[^>]+>")


def strip_html(s):
    return re.sub(r"\s+", " ", TAG.sub(" ", html.unescape(s or ""))).strip()


def normalize(ats, data):
    out = []
    if ats == "greenhouse":
        for j in (data or {}).get("jobs", []):
            out.append({
                "id": str(j.get("id")),
                "title": j.get("title", ""),
                "location": (j.get("location") or {}).get("name", ""),
                "url": j.get("absolute_url", ""),
                "posted_at": j.get("updated_at") or j.get("first_published"),
                "text": strip_html(j.get("content", "")),
            })
    elif ats == "lever":
        for j in data or []:
            cats = j.get("categories") or {}
            out.append({
                "id": j.get("id", ""),
                "title": j.get("text", ""),
                "location": cats.get("location", "") or ", ".join(cats.get("allLocations") or []),
                "url": j.get("hostedUrl", ""),
                "posted_at": j.get("createdAt"),
                "text": strip_html(j.get("descriptionPlain") or j.get("description", "")) + " "
                + " ".join(strip_html(x.get("content", "")) for x in j.get("lists", [])),
            })
    elif ats == "ashby":
        for j in (data or {}).get("jobs", []):
            loc = j.get("location", "")
            sec = ", ".join(x.get("location", "") for x in j.get("secondaryLocations") or [])
            out.append({
                "id": j.get("id", ""),
                "title": j.get("title", ""),
                "location": loc + ((", " + sec) if sec else ""),
                "url": j.get("jobUrl", ""),
                "posted_at": j.get("publishedAt"),
                "text": strip_html(j.get("descriptionHtml") or j.get("descriptionPlain", "")),
                "remote": j.get("isRemote"),
            })
    return out


GH_JOB = "https://boards-api.greenhouse.io/v1/boards/{t}/jobs/{id}"


def job_text(guard, ats, token, job):
    """Greenhouse list calls are light (no descriptions); fetch the description only for candidate jobs."""
    if ats != "greenhouse" or job.get("text"):
        return job.get("text", "")
    r = fetch(guard, ats, GH_JOB.format(t=token, id=job["id"]))
    return strip_html((r.json() or {}).get("content", "")) if r.status == 200 else ""


def fetch_jobs(guard, ats, token):
    r = fetch(guard, ats, URLS[ats].format(t=token))
    if r.status == 304:
        return "unchanged", None
    if r.status != 200:
        return None, None
    import hashlib
    return normalize(ats, r.json()), hashlib.sha256(r.body.encode()).hexdigest()


def slug_candidates(name):
    base = re.sub(r"[^a-z0-9 ]", "", name.lower().replace(".com", "").replace("&", "and")).strip()
    parts = base.split()
    c = ["".join(parts), "-".join(parts), parts[0] if parts else base, "".join(parts) + "hq", "".join(parts) + "ai"]
    seen, out = set(), []
    for x in c:
        if x and x not in seen:
            seen.add(x)
            out.append(x)
    return out


def discover(guard, name, max_tries=9):
    """Find which public board a company uses. Few, paced requests; stops on any guard refusal."""
    tries = 0
    for slug in slug_candidates(name):
        for ats in ("greenhouse", "ashby", "lever"):
            if tries >= max_tries:
                return None, None
            tries += 1
            try:
                r = fetch(guard, ats, URLS[ats].format(t=slug))
            except Blocked:
                continue  # that vendor is paused or capped; try the others, never force it
            if r.status == 200:
                jobs = normalize(ats, r.json())
                if jobs:
                    return ats, slug
    return None, None
