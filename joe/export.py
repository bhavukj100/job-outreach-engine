from openpyxl import Workbook
from openpyxl.styles import Font


def export_xlsx(con, path):
    wb = Workbook()
    sheets = {
        "Jobs": "SELECT company, title, location, status, skip_reason, source, url, first_seen FROM jobs ORDER BY status, company",
        "People": "SELECT name, company, role, contact_type, verified_current, email, email_source, email_status, linkedin_url FROM people ORDER BY company",
        "Drafts": "SELECT d.created_at, j.company, j.title, p.name, p.email, d.resume, d.status, j.url FROM drafts d "
                  "LEFT JOIN jobs j ON j.key=d.job_key LEFT JOIN people p ON p.key=d.person_key ORDER BY d.created_at DESC",
        "Safety log": "SELECT ts, site, kind, status, note, url FROM requests ORDER BY id DESC LIMIT 2000",
    }
    first = True
    for name, sql in sheets.items():
        ws = wb.active if first else wb.create_sheet()
        first = False
        ws.title = name
        cur = con.execute(sql)
        cols = [d[0] for d in cur.description]
        ws.append(cols)
        for c in ws[1]:
            c.font = Font(bold=True)
        for row in cur.fetchall():
            ws.append(list(row))
        ws.freeze_panes = "A2"
    wb.save(path)
    return path
