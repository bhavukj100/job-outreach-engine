"""CLI: python3 -m joe <command>

Collector:  discover | collect | ingest-alerts FILE
Outreach:   next [--limit N] | add-person ... | contacted EMAIL | render FIRST POSITION COMPANY | record-draft ...
Safety:     guard-status | guard-check SITE | guard-record SITE KIND [URL] [STATUS] [NOTE] | guard-trip SITE REASON | guard-scan SITE FILE
Data:       export PATH.xlsx | stats
"""
import argparse
import json
import sys

from . import collector, outreach
from .config import load_config
from .db import connect
from .export import export_xlsx
from .guard import Blocked, Guard


def main(argv=None):
    p = argparse.ArgumentParser(prog="joe")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("discover"); a.add_argument("--limit", type=int)
    a = sub.add_parser("collect"); a.add_argument("--max-minutes", type=float); a.add_argument("--limit", type=int)
    a.add_argument("--dry-run", action="store_true", help="show what would be checked; no requests, no writes")
    sub.add_parser("seed")
    sub.add_parser("coverage")
    sub.add_parser("reevaluate")
    a = sub.add_parser("ingest-alerts"); a.add_argument("file")
    a = sub.add_parser("next"); a.add_argument("--limit", type=int, default=5)
    a = sub.add_parser("add-person")
    for f in ("name", "company", "role", "contact_type"):
        a.add_argument(f)
    a.add_argument("--linkedin"); a.add_argument("--verified", action="store_true")
    a.add_argument("--email"); a.add_argument("--email-source"); a.add_argument("--email-status")
    a = sub.add_parser("contacted"); a.add_argument("email")
    a = sub.add_parser("import-history"); a.add_argument("file")
    a = sub.add_parser("verify-alerts"); a.add_argument("files", nargs="+")
    a = sub.add_parser("render"); a.add_argument("first"); a.add_argument("position"); a.add_argument("company")
    a = sub.add_parser("check-html"); a.add_argument("file")
    a = sub.add_parser("record-draft")
    for f in ("job_key", "person_key", "gmail_draft_id", "resume"):
        a.add_argument(f)
    a.add_argument("--test", action="store_true")
    a = sub.add_parser("email-pattern"); a.add_argument("pattern"); a.add_argument("name"); a.add_argument("domain")
    a = sub.add_parser("set-pattern"); a.add_argument("domain"); a.add_argument("pattern")
    a.add_argument("--share", type=float); a.add_argument("--sources", default=""); a.add_argument("--agree", type=int, default=1)
    a = sub.add_parser("email-for"); a.add_argument("name"); a.add_argument("domain")
    a = sub.add_parser("bounced"); a.add_argument("email")
    a = sub.add_parser("verify-email"); a.add_argument("email")
    sub.add_parser("guard-status")
    a = sub.add_parser("guard-check"); a.add_argument("site")
    a = sub.add_parser("guard-record"); a.add_argument("site"); a.add_argument("kind")
    a.add_argument("url", nargs="?", default=""); a.add_argument("status", nargs="?", default="ok"); a.add_argument("note", nargs="?", default="")
    a = sub.add_parser("guard-trip"); a.add_argument("site"); a.add_argument("reason")
    a = sub.add_parser("guard-scan"); a.add_argument("site"); a.add_argument("file")
    a = sub.add_parser("export"); a.add_argument("path")
    a = sub.add_parser("export-dashboard"); a.add_argument("out_dir")
    sub.add_parser("stats")
    args = p.parse_args(argv)

    cfg = load_config()
    con = connect()
    g = Guard(con, cfg)
    out = lambda x: print(json.dumps(x, indent=2, default=str))

    try:
        if args.cmd == "discover":
            collector.discover_all(g, con, cfg, limit=args.limit)
        elif args.cmd == "collect":
            if args.dry_run:
                out(collector.plan(con, cfg, limit=args.limit or 20))
            else:
                out(collector.collect_boards(g, con, cfg, max_minutes=args.max_minutes, limit=args.limit))
        elif args.cmd == "seed":
            from . import seed
            collector.sync_companies(con, cfg)
            out({"boards_added": seed.seed_directory(con), "sponsor_matches": seed.apply_sponsors(con)})
        elif args.cmd == "reevaluate":
            out({"newly_skipped": collector.reevaluate(con, cfg)})
        elif args.cmd == "coverage":
            q = lambda sql: con.execute(sql).fetchone()[0]
            out({"boards_tracked": q("SELECT COUNT(*) FROM companies WHERE ats IN ('greenhouse','lever','ashby')"),
                 "boards_checked": q("SELECT COUNT(*) FROM companies WHERE last_checked IS NOT NULL AND ats IN ('greenhouse','lever','ashby')"),
                 "boards_due_now": len(collector.due_companies(con, cfg, __import__('joe.db', fromlist=['iso']).iso())),
                 "known_h1b_sponsors": q("SELECT COUNT(*) FROM companies WHERE sponsor_all>0"),
                 "companies_with_open_data_jobs": q("SELECT COUNT(*) FROM companies WHERE de_jobs_open>0"),
                 "eligible_jobs": q("SELECT COUNT(*) FROM jobs WHERE status='eligible'"),
                 "eligible_companies": q("SELECT COUNT(DISTINCT company) FROM jobs WHERE status='eligible'")})
        elif args.cmd == "ingest-alerts":
            out({"new": collector.ingest_alerts(con, cfg, args.file)})
        elif args.cmd == "next":
            out(outreach.next_jobs(con, args.limit))
        elif args.cmd == "add-person":
            out({"key": outreach.add_person(con, args.name, args.company, args.role, args.contact_type, args.linkedin,
                                            args.verified, args.email, args.email_source, args.email_status)})
        elif args.cmd == "contacted":
            out(outreach.contact_check(con, args.email))
        elif args.cmd == "verify-alerts":
            items = [x for f in args.files for x in json.load(open(f, encoding="utf-8"))]
            out(collector.verify_alerts(con, cfg, items))
        elif args.cmd == "import-history":
            out({"added": outreach.import_history(con, json.load(open(args.file, encoding="utf-8")))})
        elif args.cmd == "render":
            print(json.dumps({"subject": outreach.subject(args.position, args.company),
                              "plain": outreach.render_plain(args.first, args.position, args.company)}, indent=2))
        elif args.cmd == "check-html":
            probs = outreach.check_final_html(open(args.file, encoding="utf-8").read())
            out({"ok": not probs, "problems": probs})
            return 0 if not probs else 3
        elif args.cmd == "record-draft":
            outreach.record_draft(con, args.job_key, args.person_key, args.gmail_draft_id, args.resume, test=args.test)
            out({"ok": True})
        elif args.cmd == "email-pattern":
            out({"email": outreach.apply_pattern(args.pattern, args.name, args.domain)})
        elif args.cmd == "set-pattern":
            from . import emails
            emails.set_pattern(con, args.domain, args.pattern, args.share, args.sources, args.agree)
            out({"ok": True})
        elif args.cmd == "email-for":
            from . import emails
            parts = args.name.split()
            r = emails.hunter_find(g, parts[0], parts[-1], args.domain) if len(parts) > 1 else None
            out(r or emails.guess(con, args.name, args.domain) or {"email": None, "why": "no pattern known: look up '<company> email format' and run set-pattern"})
        elif args.cmd == "verify-email":
            from . import emails
            out(emails.hunter_verify(g, args.email) or {"error": "HUNTER_API_KEY not set"})
        elif args.cmd == "bounced":
            from . import emails
            emails.mark_bounced(con, args.email)
            out({"ok": True})
        elif args.cmd == "guard-status":
            out(g.status())
        elif args.cmd == "guard-check":
            g.check(args.site)
            out({"allowed": True, "site": args.site})
        elif args.cmd == "guard-record":
            g.record(args.site, args.kind, args.url, args.status, args.note)
            out({"recorded": True})
        elif args.cmd == "guard-trip":
            out({"tripped_until": g.trip(args.site, args.reason)})
        elif args.cmd == "guard-scan":
            sig = g.scan(args.site, open(args.file, encoding="utf-8").read())
            out({"stop_signal": sig})
            return 2 if sig else 0
        elif args.cmd == "export-dashboard":
            from .export import export_dashboard
            out(export_dashboard(con, cfg, args.out_dir))
        elif args.cmd == "export":
            out({"written": export_xlsx(con, args.path)})
        elif args.cmd == "stats":
            out({r["status"]: r["n"] for r in con.execute("SELECT status, COUNT(*) n FROM jobs GROUP BY status")})
    except Blocked as e:
        out({"allowed": False, "blocked": str(e)})
        return 2
    except ValueError as e:
        out({"ok": False, "error": str(e)})
        return 4
    return 0


if __name__ == "__main__":
    sys.exit(main())
