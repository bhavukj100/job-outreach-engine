"""Safety guard: every external action goes through here.

Rules (in order):
1. A site marked blocked in config is never touched.
2. A tripped circuit breaker keeps a site off until it expires.
3. Daily and monthly caps per site.
4. A minimum gap between actions on the same site (human pace).
5. Any stop signal (captcha, 'unusual activity', 429...) trips the breaker at once.
Every action is written to the requests ledger, so risk is visible before a ban.
"""
import time
from datetime import timedelta

from .db import iso, now


class Blocked(Exception):
    """Raised when the guard refuses an action. Never catch and retry this."""


class Guard:
    def __init__(self, con, cfg, sleep=time.sleep, clock=now):
        self.con = con
        self.cfg = cfg
        self.sleep = sleep
        self.clock = clock

    def site_cfg(self, site):
        sites = self.cfg.get("sites", {})
        if site not in sites:
            raise Blocked(f"{site}: not in config, so not allowed")
        return sites[site]

    def _counts(self, site):
        t = self.clock()
        day, month = t.strftime("%Y-%m-%d"), t.strftime("%Y-%m")
        d = self.con.execute(
            "SELECT COUNT(*) FROM requests WHERE site=? AND day=? AND status!='refused'", (site, day)
        ).fetchone()[0]
        m = self.con.execute(
            "SELECT COUNT(*) FROM requests WHERE site=? AND month=? AND status!='refused'", (site, month)
        ).fetchone()[0]
        return d, m

    def breaker_state(self, site):
        row = self.con.execute("SELECT until, reason FROM breaker WHERE site=?", (site,)).fetchone()
        if row and row["until"] > iso(self.clock()):
            return row["until"], row["reason"]
        return None

    def check(self, site, wait=True):
        """Raise Blocked if the action is not allowed; otherwise wait out the min gap and return."""
        sc = self.site_cfg(site)
        if sc.get("blocked"):
            raise Blocked(f"{site}: blocked in config (never touch this site)")
        br = self.breaker_state(site)
        if br:
            raise Blocked(f"{site}: circuit breaker tripped until {br[0]} ({br[1]})")
        d, m = self._counts(site)
        if sc.get("daily_cap") is not None and d >= sc["daily_cap"]:
            raise Blocked(f"{site}: daily cap {sc['daily_cap']} reached")
        if sc.get("monthly_cap") is not None and m >= sc["monthly_cap"]:
            raise Blocked(f"{site}: monthly cap {sc['monthly_cap']} reached")
        gap = float(sc.get("min_interval_s", 0))
        if gap and wait:
            last = self.con.execute(
                "SELECT ts FROM requests WHERE site=? AND status!='refused' ORDER BY id DESC LIMIT 1", (site,)
            ).fetchone()
            if last:
                from datetime import datetime, timezone
                lt = datetime.strptime(last["ts"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
                elapsed = (self.clock() - lt).total_seconds()
                if elapsed < gap:
                    self.sleep(gap - elapsed)
        return True

    def record(self, site, kind, url="", status="ok", note=""):
        t = self.clock()
        self.con.execute(
            "INSERT INTO requests(ts, day, month, site, kind, url, status, note) VALUES (?,?,?,?,?,?,?,?)",
            (iso(t), t.strftime("%Y-%m-%d"), t.strftime("%Y-%m"), site, kind, url, status, note),
        )
        self.con.commit()

    def trip(self, site, reason, hours=None):
        hours = hours or self.cfg.get("safety", {}).get("breaker_hours", 24)
        t = self.clock()
        until = iso(t + timedelta(hours=hours))
        self.con.execute(
            "INSERT INTO breaker(site, tripped_at, until, reason) VALUES (?,?,?,?) "
            "ON CONFLICT(site) DO UPDATE SET tripped_at=excluded.tripped_at, until=excluded.until, reason=excluded.reason",
            (site, iso(t), until, reason),
        )
        self.con.commit()
        self.record(site, "breaker", status="tripped", note=reason)
        return until

    def reset(self, site):
        self.con.execute("DELETE FROM breaker WHERE site=?", (site,))
        self.con.commit()

    def scan(self, site, text):
        """Trip the breaker if the text contains any stop signal. Returns the signal or None."""
        low = (text or "").lower()
        for sig in self.cfg.get("safety", {}).get("stop_signals", []):
            if sig in low:
                self.trip(site, f"stop signal seen: '{sig}'")
                return sig
        return None

    def status(self):
        out = []
        for site, sc in self.cfg.get("sites", {}).items():
            d, m = self._counts(site)
            br = self.breaker_state(site)
            out.append({
                "site": site,
                "blocked": bool(sc.get("blocked")),
                "today": d,
                "daily_cap": sc.get("daily_cap"),
                "month": m,
                "monthly_cap": sc.get("monthly_cap"),
                "breaker_until": br[0] if br else None,
                "breaker_reason": br[1] if br else None,
            })
        return out
