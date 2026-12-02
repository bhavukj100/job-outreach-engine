"""End-to-end tests with fake job-board APIs: no network, real code paths."""
import io
import json
import subprocess
import urllib.error
from pathlib import Path

import pytest

from joe import collector, outreach, seed
from joe.export import export_xlsx
from joe.guard import Guard
from tests.test_core import Clock, FakeResp

GH_LIST = {"jobs": [
    {"id": 1, "title": "Senior Data Engineer", "location": {"name": "Atlanta, GA"}, "absolute_url": "https://x/1"},
    {"id": 2, "title": "Data Engineer", "location": {"name": "Austin, TX"}, "absolute_url": "https://x/2"},
    {"id": 3, "title": "Account Executive", "location": {"name": "Remote"}, "absolute_url": "https://x/3"},
    {"id": 4, "title": "Data Engineer", "location": {"name": "London, UK"}, "absolute_url": "https://x/4"},
]}
GH_DETAIL = {1: "<p>We sponsor visas.</p>", 2: "<p>We are unable to sponsor visas.</p>"}
LEVER = [{"id": "lv1", "text": "Analytics Engineer", "categories": {"location": "New York, NY"},
          "hostedUrl": "https://l/1", "descriptionPlain": "Great team", "lists": []}]
ASHBY = {"jobs": [{"id": "a1", "title": "Data Platform Engineer", "location": "Remote", "isRemote": True,
                   "jobUrl": "https://a/1", "descriptionHtml": "<p>Requires active security clearance</p>"},
                  {"id": "a2", "title": "Staff Data Engineer", "location": "San Francisco", "jobUrl": "https://a/2",
                   "descriptionHtml": "<p>Spark</p>"}]}


class FakeNet:
    def __init__(self):
        self.calls = []
        self.lever_429 = False

    def __call__(self, req, timeout=30):
        url = req.full_url
        self.calls.append(url)
        if "boards-api.greenhouse.io" in url:
            tail = url.rsplit("/", 1)[-1]
            if tail.isdigit():
                return FakeResp(200, json.dumps({"content": GH_DETAIL.get(int(tail), "")}))
            if "/boards/acme/" in url:
                return FakeResp(200, json.dumps(GH_LIST))
        if "api.lever.co" in url and "/beta" in url:
            if self.lever_429:
                raise urllib.error.HTTPError(url, 429, "x", {}, io.BytesIO(b""))
            return FakeResp(200, json.dumps(LEVER))
        if "api.ashbyhq.com" in url and "/gamma" in url:
            return FakeResp(200, json.dumps(ASHBY))
        raise urllib.error.HTTPError(url, 404, "nf", {}, io.BytesIO(b""))


@pytest.fixture
def world(monkeypatch):
    from joe.config import load_config
    from joe.db import connect
    cfg = load_config()
    cfg["companies"] = []
    con = connect(":memory:")
    clk = Clock()
    g = Guard(con, cfg, sleep=clk.sleep, clock=clk)
    net = FakeNet()
    monkeypatch.setattr("joe.http.urllib.request.urlopen", net)
    for name, ats, tok in [("Acme", "greenhouse", "acme"), ("Beta", "lever", "beta"), ("Gamma", "ashby", "gamma")]:
        con.execute("INSERT INTO companies(name, ats, token, priority, display_name) VALUES (?,?,?,?,?)",
                    (f"{ats}:{tok}", ats, tok, 3, name))
    return cfg, con, g, net


def statuses(con):
    return {(r["company"], r["title"], r["location"]): (r["status"], r["skip_reason"])
            for r in con.execute("SELECT * FROM jobs")}


def test_collect_end_to_end(world):
    cfg, con, g, net = world
    s = collector.collect_boards(g, con, cfg, log=lambda *_: None)
    assert s["boards"] == 3 and not s["stopped"]
    st = statuses(con)
    assert st[("Acme", "Senior Data Engineer", "Atlanta, GA")][0] == "eligible"
    assert st[("Acme", "Data Engineer", "Austin, TX")] == ("skipped", "posting says 'unable to sponsor'")
    assert not any(k[1] == "Account Executive" for k in st)          # non-data roles are not stored
    assert ("Acme", "Data Engineer", "London, UK") not in st          # non-US never stored
    assert st[("Beta", "Analytics Engineer", "New York, NY")][0] == "eligible"
    assert st[("Gamma", "Data Platform Engineer", "Remote")][1].startswith("posting says")
    assert st[("Gamma", "Staff Data Engineer", "San Francisco")][0] == "eligible"
    # Greenhouse descriptions fetched only for new data-titled jobs (2), never for the others
    assert sum(1 for u in net.calls if u.rsplit("/", 1)[-1].isdigit()) == 2
    # Second run the same day: nothing is due, so no requests at all
    n = len(net.calls)
    s2 = collector.collect_boards(g, con, cfg, log=lambda *_: None)
    assert s2["boards"] == 0 and len(net.calls) == n


def test_removed_posting_is_closed_and_contacted_kept(world):
    cfg, con, g, net = world
    collector.collect_boards(g, con, cfg, log=lambda *_: None)
    key = con.execute("SELECT key FROM jobs WHERE title='Staff Data Engineer'").fetchone()[0]
    pk = outreach.add_person(con, "Pat Lee", "Gamma", "Recruiter", "Recruiter", email="pat@gamma.com")
    outreach.record_draft(con, key, pk, "r-1", "AWS")
    ASHBY["jobs"].pop()  # both Gamma postings: one contacted, then removed from the board
    try:
        con.execute("UPDATE companies SET next_check=NULL")
        collector.collect_boards(g, con, cfg, log=lambda *_: None)
    finally:
        ASHBY["jobs"].append({"id": "a2", "title": "Staff Data Engineer", "location": "San Francisco",
                              "jobUrl": "https://a/2", "descriptionHtml": "<p>Spark</p>"})
    assert con.execute("SELECT status FROM jobs WHERE key=?", (key,)).fetchone()[0] == "contacted"


def test_removed_posting_is_closed(world):
    import time
    cfg, con, g, net = world
    collector.collect_boards(g, con, cfg, log=lambda *_: None)
    saved = LEVER.pop()
    try:
        time.sleep(1.1)
        con.execute("UPDATE companies SET next_check=NULL")
        collector.collect_boards(g, con, cfg, log=lambda *_: None)
    finally:
        LEVER.append(saved)
    assert con.execute("SELECT status FROM jobs WHERE company='Beta'").fetchone()[0] == "closed"


def test_429_on_one_vendor_does_not_stop_others(world):
    cfg, con, g, net = world
    net.lever_429 = True
    s = collector.collect_boards(g, con, cfg, log=lambda *_: None)
    assert "lever" in s["stopped"] and s["boards"] == 2
    assert g.breaker_state("lever")


def test_dry_run_makes_no_requests(world):
    cfg, con, g, net = world
    plan = collector.plan(con, cfg, limit=10)
    assert len(plan) == 3 and net.calls == []


def test_discover_finds_board(world):
    cfg, con, g, net = world
    con.execute("INSERT INTO companies(name, display_name, priority, source) VALUES ('Acme','Acme',2,'alert')")
    collector.discover_all(g, con, cfg, log=lambda *_: None)
    r = con.execute("SELECT ats, token FROM companies WHERE name='Acme'").fetchone()
    assert (r["ats"], r["token"]) == ("greenhouse", "acme")


def test_seed_files_load(world):
    cfg, con, g, net = world
    added = seed.seed_directory(con)
    assert added > 9000
    hits = seed.apply_sponsors(con)
    assert hits > 1000
    r = con.execute("SELECT sponsor_de FROM companies WHERE display_name='Airbnb'").fetchone()
    assert r and r[0] > 0


def test_export(world, tmp_path):
    cfg, con, g, net = world
    collector.collect_boards(g, con, cfg, log=lambda *_: None)
    from openpyxl import load_workbook
    p = export_xlsx(con, str(tmp_path / "out.xlsx"))
    wb = load_workbook(p)
    assert wb.sheetnames == ["Jobs", "People", "Drafts", "Safety log"]
    assert wb["Jobs"].max_row >= 4


def test_state_roundtrip(tmp_path):
    """tools/state.sh push then pull against a throwaway local remote."""
    root = Path(__file__).resolve().parent.parent
    remote = tmp_path / "remote.git"
    work = tmp_path / "work"
    subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
    subprocess.run(["git", "init", "-q", str(work)], check=True)
    subprocess.run(["git", "-C", str(work), "remote", "add", "origin", str(remote)], check=True)
    (work / "tools").mkdir()
    (work / "tools" / "state.sh").write_bytes((root / "tools" / "state.sh").read_bytes())
    (work / "tools" / "state.sh").chmod(0o755)
    (work / "data").mkdir()
    import sqlite3
    c = sqlite3.connect(work / "data" / "joe.sqlite3")
    c.executescript("CREATE TABLE http_cache(body); CREATE TABLE requests(ts); CREATE TABLE t(x); INSERT INTO t VALUES (42);")
    c.commit(); c.close()
    env = {"PATH": "/usr/bin:/bin:/usr/local/bin", "HOME": str(tmp_path), "GIT_AUTHOR_NAME": "t",
           "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    subprocess.run(["tools/state.sh", "push"], cwd=work, check=True, env=env, capture_output=True)
    (work / "data" / "joe.sqlite3").unlink()
    subprocess.run(["tools/state.sh", "pull"], cwd=work, check=True, env=env, capture_output=True)
    c = sqlite3.connect(work / "data" / "joe.sqlite3")
    assert c.execute("SELECT x FROM t").fetchone()[0] == 42


def test_dead_board_dropped_and_alert_jobs_expire(world):
    cfg, con, g, net = world
    con.execute("INSERT INTO companies(name, ats, token, priority, display_name) VALUES ('greenhouse:gone','greenhouse','gone',3,'Gone')")
    for _ in range(2):
        con.execute("UPDATE companies SET next_check=NULL")
        collector.collect_boards(g, con, cfg, log=lambda *_: None)
    assert con.execute("SELECT ats FROM companies WHERE name='greenhouse:gone'").fetchone()[0] == "dead"
    con.execute("INSERT INTO jobs(key, company, title, source, status, first_seen) VALUES "
                "('a:x:1','X','Data Engineer','jobright_alert','eligible','2026-01-01T00:00:00Z')")
    assert collector.expire_alert_jobs(con) == 1
