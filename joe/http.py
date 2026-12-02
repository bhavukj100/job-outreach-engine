"""Guarded, cached HTTP for public job-board APIs.

Caching: conditional requests (ETag / Last-Modified) plus a body hash, so an
unchanged board costs one cheap request and no re-processing. Bodies are not stored.
"""
import hashlib
import json
import os
import time
import urllib.error
import urllib.request

from .db import iso
from .guard import Blocked

UA = "job-outreach-engine/0.1 (personal job search" + (
    "; " + os.environ["JOE_CONTACT"] if os.environ.get("JOE_CONTACT") else "") + ")"


class FetchError(Exception):
    """Network trouble (timeout, DNS, connection reset). Not the site's fault, not a reason to trip the breaker."""


class FetchResult:
    def __init__(self, status, body, changed):
        self.status = status
        self.body = body
        self.changed = changed

    def json(self):
        """None when the body is missing or not valid JSON."""
        try:
            return json.loads(self.body) if self.body else None
        except ValueError:
            return None


def fetch(guard, site, url, opener=None, sleep=None):
    """Fetch url through the guard. Returns FetchResult; raises Blocked on refusal or stop signal."""
    con = guard.con
    safety = guard.cfg.get("safety", {})
    retries = int(safety.get("max_retries", 2))
    backoff = float(safety.get("backoff_seconds", 5))
    cached = con.execute("SELECT * FROM http_cache WHERE url=?", (url,)).fetchone()
    open_ = opener or urllib.request.urlopen
    sleep = sleep or time.sleep
    attempt = 0
    while True:
        guard.check(site)
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
        if cached:
            if cached["etag"]:
                req.add_header("If-None-Match", cached["etag"])
            if cached["last_modified"]:
                req.add_header("If-Modified-Since", cached["last_modified"])
        try:
            with open_(req, timeout=30) as resp:
                status = resp.status
                body = resp.read().decode("utf-8", "replace")
                headers = resp.headers
        except urllib.error.HTTPError as e:
            status = e.code
            body = e.read().decode("utf-8", "replace") if hasattr(e, "read") else ""
            headers = e.headers
        except urllib.error.URLError as e:
            guard.record(site, "fetch", url, "error", str(e.reason)[:200])
            raise FetchError(f"{site}: network error {e.reason}") from e
        except OSError as e:  # read timeout / connection reset mid-body
            guard.record(site, "fetch", url, "error", str(e)[:200])
            raise FetchError(f"{site}: network error {e}") from e
        if status == 304 and cached:
            guard.record(site, "fetch", url, "304")
            return FetchResult(304, None, False)
        if status in (401, 403, 429):
            guard.record(site, "fetch", url, str(status))
            guard.trip(site, f"HTTP {status} from {url}")
            raise Blocked(f"{site}: HTTP {status}, breaker tripped")
        if 500 <= status < 600 and attempt < retries:
            guard.record(site, "fetch", url, str(status), f"retry {attempt + 1}")
            sleep(backoff * (2 ** attempt))
            attempt += 1
            continue
        guard.record(site, "fetch", url, str(status))
        if status != 200:
            return FetchResult(status, body, False)
        # Only scan non-JSON (HTML) bodies; job descriptions can legitimately contain words like "rate limit".
        if not body.lstrip().startswith(("{", "[")):
            sig = guard.scan(site, body)
            if sig:
                raise Blocked(f"{site}: stop signal '{sig}', breaker tripped")
        h = hashlib.sha256(body.encode()).hexdigest()
        changed = not cached or cached["body_hash"] != h
        con.execute(
            "INSERT INTO http_cache(url, etag, last_modified, body_hash, body, fetched_at) VALUES (?,?,?,?,?,?) "
            "ON CONFLICT(url) DO UPDATE SET etag=excluded.etag, last_modified=excluded.last_modified, "
            "body_hash=excluded.body_hash, body=excluded.body, fetched_at=excluded.fetched_at",
            (url, headers.get("ETag"), headers.get("Last-Modified"), h, None, iso()),  # hash only, keeps the DB small
        )
        con.commit()
        return FetchResult(200, body, changed)
