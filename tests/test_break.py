"""Try to break the system: bad responses, network failures, junk data. Fake network only."""
import io
import json
import socket
import urllib.error

from joe import collector
from joe.filters import evaluate, to_utc
from joe.sources.email_alerts import parse_subject
from tests.test_core import FakeResp
from tests.test_e2e import world  # noqa: F401  (fixture)


def run(world_, opener):
    cfg, con, g, net = world_
    import joe.http
    joe.http.urllib.request.urlopen = opener
    return collector.collect_boards(g, con, cfg, log=lambda *_: None)


def test_captcha_page_with_200_trips_breaker(world, monkeypatch):
    cfg, con, g, net = world
    monkeypatch.setattr("joe.http.urllib.request.urlopen",
                        lambda req, timeout=30: FakeResp(200, "<html>Please verify you are human</html>"))
    s = collector.collect_boards(g, con, cfg, log=lambda *_: None)
    assert s["stopped"] and g.breaker_state("greenhouse")


def test_malformed_json_does_not_crash_run(world, monkeypatch):
    cfg, con, g, net = world
    monkeypatch.setattr("joe.http.urllib.request.urlopen", lambda req, timeout=30: FakeResp(200, '{"jobs": [ broken'))
    s = collector.collect_boards(g, con, cfg, log=lambda *_: None)
    assert s["boards"] == 3
    assert con.execute("SELECT COUNT(*) FROM companies WHERE ats='dead'").fetchone()[0] == 0


def test_server_errors_do_not_mark_board_dead(world, monkeypatch):
    cfg, con, g, net = world

    def boom(req, timeout=30):
        raise urllib.error.HTTPError(req.full_url, 503, "down", {}, io.BytesIO(b""))
    monkeypatch.setattr("joe.http.urllib.request.urlopen", boom)
    monkeypatch.setattr("joe.http.time.sleep", lambda s: None)
    for _ in range(3):
        con.execute("UPDATE companies SET next_check=NULL")
        collector.collect_boards(g, con, cfg, log=lambda *_: None)
    assert con.execute("SELECT COUNT(*) FROM companies WHERE ats='dead'").fetchone()[0] == 0


def test_network_down_stops_cleanly(world, monkeypatch):
    cfg, con, g, net = world

    def down(req, timeout=30):
        raise urllib.error.URLError(socket.timeout("timed out"))
    monkeypatch.setattr("joe.http.urllib.request.urlopen", down)
    s = collector.collect_boards(g, con, cfg, log=lambda *_: None)  # must not raise
    assert set(s["stopped"]) == {"greenhouse", "lever", "ashby"}


def test_read_timeout_mid_body_stops_cleanly(world, monkeypatch):
    cfg, con, g, net = world

    class Slow(FakeResp):
        def read(self):
            raise socket.timeout("read timed out")
    monkeypatch.setattr("joe.http.urllib.request.urlopen", lambda req, timeout=30: Slow(200, ""))
    s = collector.collect_boards(g, con, cfg, log=lambda *_: None)
    assert s["stopped"]


def test_junk_job_fields(world, monkeypatch):
    cfg, con, g, net = world
    junk = {"jobs": [{"id": None, "title": None, "location": None, "absolute_url": None},
                     {"id": 7, "title": "Data Engineer", "location": {"name": None}, "updated_at": "not a date"},
                     {"title": "Data Engineer ‮\u0000 <script>", "id": 8, "location": {"name": "Remote, US"}}]}
    monkeypatch.setattr("joe.http.urllib.request.urlopen",
                        lambda req, timeout=30: FakeResp(200, json.dumps(junk if "greenhouse" in req.full_url else {"jobs": []})))
    s = collector.collect_boards(g, con, cfg, log=lambda *_: None)
    assert s["boards"] >= 1


def test_filters_on_junk():
    t = {"title_include": ["data engineer"], "title_exclude": [], "hard_reject_terms": ["itar"],
         "us_location_terms": ["remote"], "non_us_terms": []}
    assert evaluate({"title": None, "location": None, "text": None}, t, None)[0] is False
    assert evaluate({"title": "Data Engineer", "location": "Remote", "text": None}, t, "Acme (DE)*")[0] is True
    assert to_utc("garbage") is None and to_utc(None) is None and to_utc("1764633600000") is not None


def test_alert_subject_junk():
    for s in [None, "", "just posted a 9% match role", "x" * 5000, "Acme' OR 1=1 just posted a 90% match DE role 1 minute ago"]:
        parse_subject("noreply@jobright.ai", s)  # must not raise
    j = parse_subject("noreply@jobright.ai", "Acme' OR 1=1 just posted a 90% match DE role 1 minute ago")
    assert j["company"] == "Acme' OR 1=1"
