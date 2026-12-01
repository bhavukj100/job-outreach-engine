import io
import urllib.error
from datetime import datetime, timedelta, timezone

import pytest

from joe import collector, outreach
from joe.config import load_config
from joe.db import connect
from joe.filters import evaluate
from joe.guard import Blocked, Guard
from joe.http import fetch


class Clock:
    def __init__(self):
        self.t = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += timedelta(seconds=s)


@pytest.fixture
def env():
    cfg = load_config()
    con = connect(":memory:")
    clk = Clock()
    return cfg, con, Guard(con, cfg, sleep=clk.sleep, clock=clk), clk


def test_jobright_is_blocked(env):
    _, _, g, _ = env
    with pytest.raises(Blocked):
        g.check("jobright")


def test_unknown_site_is_blocked(env):
    _, _, g, _ = env
    with pytest.raises(Blocked):
        g.check("indeed")


def test_daily_cap_and_pacing(env):
    cfg, con, g, clk = env
    cap = cfg["sites"]["linkedin"]["daily_cap"]
    start = clk.t
    for _ in range(cap):
        g.check("linkedin")
        g.record("linkedin", "view")
    with pytest.raises(Blocked):
        g.check("linkedin")
    assert (clk.t - start).total_seconds() >= (cap - 1) * cfg["sites"]["linkedin"]["min_interval_s"]


def test_monthly_cap_hunter(env):
    cfg, con, g, clk = env
    for i in range(cfg["sites"]["hunter"]["monthly_cap"]):
        clk.t += timedelta(days=1) if i and i % 5 == 0 else timedelta(seconds=0)
        g.check("hunter")
        g.record("hunter", "lookup")
    clk.t += timedelta(days=1)
    with pytest.raises(Blocked):
        g.check("hunter")


def test_stop_signal_trips_breaker(env):
    _, _, g, clk = env
    assert g.scan("linkedin", "We noticed unusual activity on your account")
    with pytest.raises(Blocked):
        g.check("linkedin")
    clk.t += timedelta(hours=25)
    assert g.check("linkedin")


class FakeResp:
    def __init__(self, status, body, headers=None):
        self.status, self._b, self.headers = status, body.encode(), headers or {}

    def read(self):
        return self._b

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_429_trips_breaker(env):
    _, _, g, _ = env

    def opener(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 429, "x", {}, io.BytesIO(b""))

    with pytest.raises(Blocked):
        fetch(g, "greenhouse", "https://x/test", opener=opener, sleep=lambda s: None)
    with pytest.raises(Blocked):
        g.check("greenhouse")


def test_cache_detects_unchanged(env):
    _, _, g, _ = env
    op = lambda req, timeout: FakeResp(200, '{"jobs": []}', {"ETag": "abc"})
    r1 = fetch(g, "greenhouse", "https://x/a", opener=op)
    r2 = fetch(g, "greenhouse", "https://x/a", opener=op)
    assert r1.changed and not r2.changed


def test_filters(env):
    cfg, *_ = env
    t = cfg["targets"]
    assert evaluate({"title": "Senior Data Engineer", "location": "New York, NY", "text": ""}, t)[0]
    assert not evaluate({"title": "Data Engineering Manager", "location": "Remote", "text": ""}, t)[0]
    assert not evaluate({"title": "Data Engineer", "location": "London, UK", "text": ""}, t)[0]
    assert not evaluate({"title": "Data Engineer", "location": "Austin, TX",
                         "text": "We are unable to sponsor visas for this role."}, t)[0]
    assert not evaluate({"title": "Data Engineer", "location": "Remote", "text": "Requires active security clearance"}, t)[0]
    assert not evaluate({"title": "Product Designer", "location": "Remote", "text": ""}, t)[0]


def test_outreach_flow_idempotent(env):
    cfg, con, _, _ = env
    collector.sync_companies(con, cfg)
    job = {"id": "1", "title": "Data Engineer", "location": "Remote - US", "url": "u", "text": "", "remote": True}
    k, new, ok = collector.upsert_job(con, cfg, "Stripe", "greenhouse", job)
    assert new and ok
    _, new2, _ = collector.upsert_job(con, cfg, "Stripe", "greenhouse", job)
    assert not new2
    assert [j["company"] for j in outreach.next_jobs(con)] == ["Stripe"]
    pk = outreach.add_person(con, "Jane Doe", "Stripe", "Recruiter", "Recruiter", email="jane@stripe.com")
    outreach.record_draft(con, k, pk, "r-1", "AWS")
    assert outreach.already_contacted(con, email="JANE@stripe.com")
    assert outreach.next_jobs(con) == []
    collector.upsert_job(con, cfg, "Stripe", "greenhouse", job)
    assert con.execute("SELECT status FROM jobs WHERE key=?", (k,)).fetchone()[0] == "contacted"


def test_template_is_final_format():
    body = outreach.render_plain("Jane", "Data Engineer", "Stripe")
    assert outreach.check_text(body) == []
    assert "I'm interested in this opportunity." in body
    assert outreach.subject("Data Engineer", "Stripe") == "Interest in Data Engineer opportunity @ Stripe"
    assert outreach.apply_pattern("first.last", "Jane Q Doe", "stripe.com") == "jane.doe@stripe.com"
