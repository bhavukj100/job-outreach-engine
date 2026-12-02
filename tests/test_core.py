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

    def op304(req, timeout):
        assert req.get_header("If-none-match") == "abc"
        raise urllib.error.HTTPError(req.full_url, 304, "nm", {}, io.BytesIO(b""))
    assert fetch(g, "greenhouse", "https://x/a", opener=op304).status == 304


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
    from datetime import datetime, timezone, timedelta
    fresh = (datetime.now(timezone.utc) - timedelta(hours=20)).isoformat()
    old = (datetime.now(timezone.utc) - timedelta(days=40)).isoformat()
    _, _, ok_old = collector.upsert_job(con, cfg, "Plaid", "greenhouse",
                                        {"id": "9", "title": "Data Engineer", "location": "Remote - US", "text": "", "posted_at": old})
    assert not ok_old and con.execute("SELECT status FROM jobs WHERE company='Plaid'").fetchone()[0] == "stale"
    job = {"id": "1", "title": "Data Engineer", "location": "Remote - US", "url": "u", "text": "", "remote": True, "posted_at": fresh}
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


def test_freshness_tiers(env):
    from datetime import datetime, timezone, timedelta
    cfg, con, _, _ = env
    collector.sync_companies(con, cfg)
    ago = lambda d: (datetime.now(timezone.utc) - timedelta(days=d)).isoformat()
    for name, d in [("Old", 25), ("Week", 6), ("Fresh", 1), ("TooOld", 45)]:
        collector.upsert_job(con, cfg, name, "lever", {"id": name, "title": "Data Engineer", "location": "Remote - US",
                                                         "text": "", "posted_at": ago(d)})
    assert [j["company"] for j in outreach.next_jobs(con, limit=10)] == ["Fresh", "Week", "Old"]


def test_template_is_final_format():
    body = outreach.render_plain("Jane", "Data Engineer", "Stripe")
    assert outreach.check_text(body) == []
    assert "I'm interested in this opportunity." in body
    assert outreach.subject("Data Engineer", "Stripe") == "Interest in Data Engineer opportunity @ Stripe"
    assert outreach.apply_pattern("first.last", "Jane Q Doe", "stripe.com") == "jane.doe@stripe.com"


def test_norm_and_sponsor_rank(env):
    from joe import seed
    assert seed.norm("Airbnb, Inc.") == seed.norm("AIRBNB INC") == "AIRBNB"
    assert seed.norm("Fidelity Technology Group, LLC D/B/A Fidelity Investments") == "FIDELITY"
    cfg, con, _, _ = env
    con.execute("INSERT INTO companies(name, ats, token, priority, display_name, sponsor_de, sponsor_all) "
                "VALUES ('greenhouse:a','greenhouse','a',3,'A',10,50), ('greenhouse:b','greenhouse','b',3,'B',0,0)")
    due = collector.due_companies(con, cfg, "2099-01-01T00:00:00Z")
    names = [r["name"] for r in due]
    assert names.index("greenhouse:a") < names.index("greenhouse:b")


def test_interval_backoff():
    c = {"sponsor_de": 0, "priority": 3, "misses": 0}
    assert collector.next_interval_days(c, ["job"]) == 1
    assert collector.next_interval_days(c, []) == 7
    assert collector.next_interval_days(dict(c, misses=10), []) == 28
    assert collector.next_interval_days(dict(c, sponsor_de=2), []) == 3


def test_alert_subjects_and_universe_growth(env, tmp_path):
    import json
    from joe.sources.email_alerts import parse_subject
    assert parse_subject("noreply@jobright.ai", "Carvana just posted a 96% match Senior Data Engineer role 7 minutes ago") == \
        {"company": "Carvana", "title": "Senior Data Engineer", "source": "jobright_alert"}
    assert parse_subject("jobalerts-noreply@linkedin.com", "American Express is hiring: Senior Data Engineer")["company"] == "American Express"
    assert parse_subject("jobs-noreply@linkedin.com", "Bhavuk, apply now to 'Senior Data Engineer, C&I at EnergyHub'")["company"] == "EnergyHub"
    assert parse_subject("jobalerts-noreply@linkedin.com", "You may be a fit for MSR Technology Group's Full Time - GCP Data Engineer role")["title"] == "Full Time - GCP Data Engineer"
    cfg, con, _, _ = env
    f = tmp_path / "a.json"
    f.write_text(json.dumps([
        {"id": "1", "sender": "noreply@jobright.ai", "subject": "Home Depot just posted a 96% match Data Engineer II (Remote) role 19 minutes ago"},
        {"id": "2", "sender": "noreply@jobright.ai", "subject": "Carvana just posted a 96% match Senior Data Engineer role 7 minutes ago"}]))
    r = collector.ingest_alerts(con, cfg, str(f))
    assert r["new_jobs"] == 1 and r["new_companies_queued"] == 1  # Carvana is on the skip list
    q = outreach.next_jobs(con)                                      # alerts are queued but must be checked first
    assert q and all(j["needs_check"] for j in q)
    title = "Data Engineer II (Remote)"
    collector.verify_alerts(con, cfg, [{"company": "Home Depot", "title": title, "open": True,
                                        "posting_url": "https://careers.homedepot.com/job/1", "blockers": []}])
    assert outreach.next_jobs(con)[0]["company"] == "Home Depot"
    collector.verify_alerts(con, cfg, [{"company": "Home Depot", "title": title, "open": True,
                                        "posting_url": "x", "blockers": ["unable to sponsor"]}])
    assert outreach.next_jobs(con) == []


def test_email_patterns_and_bounces(env):
    from joe import emails
    cfg, con, g, _ = env
    assert emails.guess(con, "Pilar Lauren Wilsie", "stripe.com") is None
    emails.set_pattern(con, "stripe.com", "first", 0.6, "addtocrm, mailmo", agree=2)
    r = emails.guess(con, "Pilar Lauren Wilsie", "stripe.com")
    assert r["email"] == "pilar@stripe.com" and r["status"] == "pattern"
    emails.set_pattern(con, "acme.com", "flast", 0.4, "one site")
    assert emails.guess(con, "Jane Q Doe", "acme.com") == {"email": "jdoe@acme.com", "status": "guessed",
                                                          "why": "flast used by about 40% at acme.com (one site)"}
    outreach.add_person(con, "Pilar Lauren Wilsie", "Stripe", "Recruiter", "Recruiter", email="pilar@stripe.com")
    emails.mark_bounced(con, "pilar@stripe.com")
    assert emails.guess(con, "Ann Lee", "stripe.com")["status"] == "guessed"   # a bounce lowers trust
    assert emails.hunter_find(g, "A", "B", "x.com") is None                    # no key set: never called


def test_history_blocks_repeat_contacts(env):
    cfg, con, _, _ = env
    outreach.import_history(con, [{"email": "Ryan.Wade@FedEx.com"}, {"email": "x"}])
    assert outreach.already_contacted(con, email="ryan.wade@fedex.com")
    c = outreach.contact_check(con, "wes@fedex.com")
    assert c["ok_to_draft"] and c["others_at_company"] == ["ryan.wade@fedex.com"]
    assert not outreach.contact_check(con, "RYAN.WADE@fedex.com")["ok_to_draft"]


def test_real_draft_after_test_draft_counts(env):
    cfg, con, _, _ = env
    import pytest as _p
    con.execute("INSERT INTO jobs(key, company, title, status) VALUES ('j1','Acme','Data Engineer','eligible')")
    pk = outreach.add_person(con, "Pat Lee", "Acme", "Recruiter", "Recruiter", email="pat@acme.com")
    with _p.raises(ValueError):
        outreach.record_draft(con, "j1", pk.replace(" ", ""), "d-x", "AWS")
    outreach.record_draft(con, "j1", pk, "d-test", "AWS", test=True)
    assert not outreach.already_contacted(con, email="pat@acme.com")
    outreach.record_draft(con, "j1", pk, "d-real", "AWS")
    assert outreach.already_contacted(con, email="pat@acme.com")


def test_hunter_verify_uses_guard_and_key(env, monkeypatch):
    import io as _io
    from joe import emails
    cfg, con, g, _ = env
    assert emails.hunter_verify(g, "a@b.com") is None
    monkeypatch.setenv("HUNTER_API_KEY", "k")
    op = lambda req, timeout: FakeResp(200, '{"data": {"result": "deliverable", "score": 95}}')
    assert emails.hunter_verify(g, "a@b.com", opener=op)["result"] == "deliverable"
    assert con.execute("SELECT COUNT(*) FROM requests WHERE site='hunter'").fetchone()[0] == 1
    assert "k" not in con.execute("SELECT url FROM requests WHERE site='hunter'").fetchone()[0]  # key never logged


def test_reject_lookalike_domains():
    from joe.emails import domain_ok
    assert domain_ok("salex@roblox.com", "roblox.com")
    assert domain_ok("a@corp.roblox.com", "roblox.com")
    assert not domain_ok("alexsantosh@roblox.ru.net", "roblox.com")
    assert not domain_ok("x@notroblox.com", "roblox.com")


def test_sponsor_match_no_collisions():
    from joe import db as jdb, seed
    con = jdb.connect(":memory:")
    for n, d in [("g:block", "Block"), ("a:block-labs", "Block Labs"), ("l:tb", "The Block"), ("g:dd", "DoorDash USA")]:
        con.execute("INSERT INTO companies(name, ats, token, priority, display_name) VALUES (?,?,?,3,?)", (n, "greenhouse", n, d))
    loose = {"BLOCK": (127, 31, 6, 0.0), "DOORDASH": (900, 195, 14, 0.0)}
    strict = {"BLOCK": (127, 31, 6, 0.0), "DOORDASH": (900, 195, 14, 0.0)}
    seed.apply_sponsors(con, loose, strict)
    got = {r[0]: r[1] for r in con.execute("SELECT display_name, sponsor_de FROM companies")}
    assert got["Block"] == 6 and got["Block Labs"] is None and got["The Block"] is None
    assert got["DoorDash USA"] == 14   # loose match, unique and long enough


def test_mega_brand_ranked_below_mid_size_sponsor():
    from joe.collector import score
    mid = dict(priority=3, sponsor_all=120, sponsor_transfers=40, sponsor_de=8, sponsor_dep=0, de_jobs_open=0)
    mega = dict(priority=1, sponsor_all=9000, sponsor_transfers=900, sponsor_de=8, sponsor_dep=0, de_jobs_open=0)
    assert score(mid) > score(mega)


def test_remote_canada_is_not_us():
    from joe.config import load_config
    from joe.filters import evaluate
    t = load_config()["targets"]
    j = dict(title="Senior Data Engineer", location="Remote, Ontario, Remote, British Columbia", posted_at=None, text="")
    assert evaluate(j, t)[0] is False
    j["location"] = "Remote"
    ok, why = evaluate(j, t)
    assert "location" not in str(why) and "not US" not in str(why)
    j["location"] = "Remote - US"
    assert "not US" not in str(evaluate(j, t)[1])
