"""Public job-board APIs (no login): Greenhouse, Lever, Ashby."""
import html
import re

from ..guard import Blocked
from ..http import FetchError, fetch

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
    if ats == "lever" and not isinstance(data, list):
        return out
    if ats != "lever" and not isinstance(data, dict):
        return out
    if ats == "greenhouse":
        for j in data.get("jobs") or []:
            if not isinstance(j, dict):
                continue
            out.append({
                "id": str(j["id"]) if j.get("id") is not None else "",
                "title": j.get("title") or "",
                "location": (j.get("location") or {}).get("name") or "",
                "url": j.get("absolute_url") or "",
                "posted_at": j.get("first_published") or j.get("updated_at"),
                "text": strip_html(j.get("content", "")),
            })
    elif ats == "lever":
        for j in data:
            if not isinstance(j, dict):
                continue
            cats = j.get("categories") or {}
            out.append({
                "id": j.get("id") or "",
                "title": j.get("text") or "",
                "location": cats.get("location", "") or ", ".join(cats.get("allLocations") or []),
                "url": j.get("hostedUrl", ""),
                "posted_at": j.get("createdAt"),
                "text": strip_html(j.get("descriptionPlain") or j.get("description", "")) + " "
                + " ".join(strip_html(x.get("content", "")) for x in j.get("lists", [])),
            })
    elif ats == "ashby":
        for j in data.get("jobs") or []:
            if not isinstance(j, dict):
                continue
            loc = j.get("location") or ""
            sec = ", ".join(x.get("location", "") for x in j.get("secondaryLocations") or [])
            out.append({
                "id": j.get("id") or "",
                "title": j.get("title") or "",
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
    if r.status == 404:
        return None, None                  # board does not exist
    data = r.json() if r.status == 200 else None
    if data is None:
        return "transient", None           # 5xx or broken JSON: try again next run, no penalty
    import hashlib
    return [j for j in normalize(ats, data) if j["id"] and j["title"]], hashlib.sha256(r.body.encode()).hexdigest()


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
            except FetchError:
                continue
            if r.status == 200:
                jobs = normalize(ats, r.json())
                if jobs:
                    return ats, slug
    return None, None
