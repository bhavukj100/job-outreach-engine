"""Build seeds/h1b_sponsors.csv from DOL OFLC LCA public disclosure files (official US government data).

Usage: python3 tools/build_h1b_seed.py LCA_Disclosure_Data_FY2026_Q1.xlsx ... Q4.xlsx
Download the files from https://www.dol.gov/agencies/eta/foreign-labor/performance (no login).
Only employer-level counts are kept. No contact or personal fields are stored.
"""
import collections
import csv
import re
import sys

from python_calamine import CalamineWorkbook

DE = re.compile(r"\b(data engineer|data engineering|big data|etl|data platform|analytics engineer|data architect|"
                r"data warehouse|databricks|spark|snowflake|data infrastructure|data integration)\b", re.I)


def main(paths, out="seeds/h1b_sponsors.csv"):
    agg = collections.defaultdict(lambda: {"all": 0, "de": 0, "transfers": 0, "de_transfers": 0, "dep": 0,
                                           "states": collections.Counter(), "wages": [], "title": collections.Counter()})
    for p in paths:
        rows = CalamineWorkbook.from_path(p).get_sheet_by_index(0).to_python()
        h = {k: i for i, k in enumerate(rows[0])}
        for r in rows[1:]:
            if r[h["VISA_CLASS"]] != "H-1B" or not str(r[h["CASE_STATUS"]]).startswith("Certified"):
                continue
            a = agg[str(r[h["EMPLOYER_NAME"]]).strip().upper()]
            a["all"] += 1
            tr = int(float(r[h["CHANGE_EMPLOYER"]] or 0) > 0)
            a["transfers"] += tr
            a["dep"] += int(r[h["H_1B_DEPENDENT"]] == "Yes")
            t = str(r[h["JOB_TITLE"]])
            if DE.search(t):
                a["de"] += 1
                a["de_transfers"] += tr
                a["title"][t.title()] += 1
                a["states"][r[h["WORKSITE_STATE"]]] += 1
                try:
                    w, u = float(r[h["WAGE_RATE_OF_PAY_FROM"]]), r[h["WAGE_UNIT_OF_PAY"]]
                    a["wages"].append(w if u == "Year" else w * 2080 if u == "Hour" else w)
                except (TypeError, ValueError):
                    pass
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["employer", "h1b_all", "h1b_transfers", "de_lcas", "de_transfers", "h1b_dependent_share",
                    "de_median_wage", "de_top_states", "de_top_title"])
        for e, a in sorted(agg.items(), key=lambda x: (-x[1]["de"], -x[1]["all"])):
            if a["all"] < 2 and not a["de"]:
                continue
            ws = sorted(a["wages"])
            w.writerow([e, a["all"], a["transfers"], a["de"], a["de_transfers"], round(a["dep"] / a["all"], 2),
                        int(ws[len(ws) // 2]) if ws else "", ";".join(s for s, _ in a["states"].most_common(3)),
                        a["title"].most_common(1)[0][0] if a["title"] else ""])
    print("wrote", out)


if __name__ == "__main__":
    main(sys.argv[1:])
