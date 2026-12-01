"""Load the company universe.

1. seeds/ats_directory_*.csv  : ~9,900 public Greenhouse/Lever/Ashby boards
   (LastRound AI ATS Company Directory, CC BY 4.0, https://datahub.io/lastroundai-hiring-data).
2. seeds/h1b_sponsors.csv     : FY2026 DOL H-1B LCA counts per employer (official public data).
   Used to RANK companies (known sponsors and transfer-friendly employers first), never as a gate.
"""
import csv
import glob
import re
from pathlib import Path

from .config import ROOT

SUFFIX = re.compile(r"\b(LLC|L L C|INC|INCORPORATED|CORP|CORPORATION|CO|COMPANY|LTD|LIMITED|LP|L P|LLP|PLC|"
                    r"HOLDINGS|GROUP|TECHNOLOGIES|TECHNOLOGY|TECH|LABS|USA|US|AMERICA|SERVICES|SOFTWARE|THE|HQ)\b")


def norm(name):
    s = (name or "").upper()
    s = re.split(r"\bD/?B/?A\b", s)[0]
    s = s.replace("&", " AND ")
    s = re.sub(r"[.,'()\-/]", " ", s)
    s = SUFFIX.sub(" ", s)
    return re.sub(r"[^A-Z0-9]", "", s)


def load_sponsors(path=None):
    path = path or ROOT / "seeds" / "h1b_sponsors.csv"
    out = {}
    if not Path(path).exists():
        return out
    for r in csv.DictReader(open(path, encoding="utf-8")):
        k = norm(r["employer"])
        if not k:
            continue
        cur = out.get(k)
        vals = (int(r["h1b_all"]), int(r["h1b_transfers"]), int(r["de_lcas"]), float(r["h1b_dependent_share"]))
        if cur:  # several legal entities map to one name: add them up
            vals = (cur[0] + vals[0], cur[1] + vals[1], cur[2] + vals[2], max(cur[3], vals[3]))
        out[k] = vals
    return out


def seed_directory(con, path=None):
    path = path or sorted(glob.glob(str(ROOT / "seeds" / "ats_directory_*.csv")))[-1]
    n = 0
    for r in csv.DictReader(open(path, encoding="utf-8")):
        name = (r["company_name"] or r["board_slug"]).strip()
        key = f"{r['ats_vendor']}:{r['board_slug']}"
        if con.execute("SELECT 1 FROM companies WHERE ats=? AND lower(token)=lower(?)",
                       (r["ats_vendor"], r["board_slug"])).fetchone():
            continue  # already tracked (for example from config.yaml)
        # One row per board; the board key is the identity, the display name can repeat.
        cur = con.execute(
            "INSERT OR IGNORE INTO companies(name, ats, token, priority, source, display_name) VALUES (?,?,?,?,?,?)",
            (key, r["ats_vendor"], r["board_slug"], 3, "ats_directory", name))
        n += cur.rowcount
    con.commit()
    return n


def apply_sponsors(con, sponsors=None):
    sponsors = sponsors if sponsors is not None else load_sponsors()
    hit = 0
    for row in con.execute("SELECT name, display_name FROM companies").fetchall():
        k = norm(row["display_name"] or row["name"])
        v = sponsors.get(k)
        if v:
            hit += 1
            con.execute("UPDATE companies SET sponsor_all=?, sponsor_transfers=?, sponsor_de=?, sponsor_dep=? WHERE name=?",
                        (v[0], v[1], v[2], v[3], row["name"]))
    con.commit()
    return hit
