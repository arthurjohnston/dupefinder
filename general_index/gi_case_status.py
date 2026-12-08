"""Every GI case's standing, for publishing a "cases to investigate" list: is it real copying, and is it Western.

One row per case with a comparison page (fulltext.page_number), from what has looked at it, best evidence first:

  verdict         real / false positive / unsettled
  verdict_by      you (reviews), case agent (the weigh-case recommendation in GI-NN/findings.md), or why it's
                  unsettled: you said unsure, prepped before weigh-case (gi_prep_batch.py --weigh settles it),
                  no case agent yet (gi_prep_batch.py preps it)
  level           your severity, or the case agent's recommendation (none / low / medium-unlikely / medium / high)
  western         Western / non-Western / unknown: the copying (later) paper's authors, the review tool's own rule
                  (gi_review_cli.affiliation_ranks: gi_affiliations.western_universities() with the author checks
                  applied); with the order unknown, either paper's
  author_checked  yes when the case agent wrote author_checks.json (its verdicts override OpenAlex's guess)
  triage          the API triage agent's decision / type (agent_reviews), for reference only
  on_site         already in the published site's cases.json

A "real" case is one you called a problem, or (where you haven't) one the case agent recommends low or above.
"false positive" is one you called no problem, or one the case agent recommends none. Your verdict always wins;
where it disagrees with the case agent's the row says so in `note`.

Usage: gi_case_status.py [--csv data/case_status.csv]      prints the summary table, writes the CSV
"""
import argparse
import collections
import csv
import json
import sqlite3
from pathlib import Path

import gi_affiliations as ga
import gi_case_findings
import gi_db
import gi_review_cli as cli

SITE_CASES = Path(__file__).resolve().parent.parent / "example_output" / "general_index" / "cases.json"
WESTERN = {ga.TARGET: "Western", ga.ACADEMIC: "non-Western", ga.OTHER: "non-Western", ga.UNKNOWN: "unknown"}
REAL_LEVELS = ("low", "medium-unlikely", "medium", "high")
FIELDS = ["case", "verdict", "verdict_by", "level", "western", "author_checked", "overlap_pct", "triage",
          "on_site", "note"]


def status(r, rec):
    """(verdict, verdict_by, level, note) for one queue row and its case agent recommendation."""
    human, note = r["human_decision"], ""
    if rec == "none" and human == "problem":
        note = "you: problem; case agent: none"
    elif rec in REAL_LEVELS and human == "no problem":
        note = f"you: no problem; case agent: {rec}"
    if human == "problem":
        return "real", "you", r["human_severity"] or "", note
    if human == "no problem":
        return "false positive", "you", "", note
    if rec in REAL_LEVELS:
        return "real", "case agent", rec, note
    if rec == "none":
        return "false positive", "case agent", "none", note
    if human == "unsure":
        return "unsettled", "you said unsure", "", note
    if rec == "":
        return "unsettled", "prepped before weigh-case", "", note
    return "unsettled", "no case agent yet", "", note


def rows(db):
    queue = db.execute(cli.QUEUE_SQL.replace("and f.byline = 'no byline overlap' ", "")).fetchall()
    aff = cli.affiliation_ranks(db, queue)
    try:
        site = json.loads(SITE_CASES.read_text())
    except (OSError, ValueError):
        site = {}
    out = []
    for r in queue:
        case = f"GI-{r['page_number']:02d}"
        verdict, by, level, note = status(r, gi_case_findings.recommendation(case))
        if r["byline"] != "no byline overlap":
            note = "; ".join(x for x in (note, r["byline"]) if x)
        out.append(dict(case=case, verdict=verdict, verdict_by=by, level=level,
                        western=WESTERN.get(aff.get(cli.pair_key(r)), "unknown"),
                        author_checked="yes" if (gi_case_findings.case_dir(case) / "author_checks.json").exists() else "",
                        overlap_pct=round(max(r["ft_pct_a"] or 0, r["ft_pct_b"] or 0)),
                        triage=" / ".join(x for x in (r["ai_decision"], r["ai_type"]) if x),
                        on_site="yes" if case in site else "", note=note))
    return out


def summary(out):
    c = collections.Counter((o["verdict"], o["verdict_by"], o["western"]) for o in out)
    cols = ("Western", "non-Western", "unknown")
    print(f"{'':44}" + "".join(f"{w:>13}" for w in cols) + f"{'all':>8}")
    for v in ("real", "false positive", "unsettled"):
        for by in sorted({k[1] for k in c if k[0] == v}):
            n = [c[(v, by, w)] for w in cols]
            print(f"{v + ' (' + by + ')':44}" + "".join(f"{x:>13}" for x in n) + f"{sum(n):>8}")
    print(f"{'total':44}" + "".join(f"{sum(o['western'] == w for o in out):>13}" for w in cols) + f"{len(out):>8}")
    odd = [o for o in out if o["on_site"] and o["verdict"] != "real"]
    if odd:
        print("\non the site but not settled as real: " + ", ".join(f"{o['case']} ({o['verdict_by']})" for o in odd))
    clash = [o for o in out if o["note"].startswith("you:")]
    if clash:
        print("you and the case agent disagree: " + ", ".join(f"{o['case']} ({o['note']})" for o in clash))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--db", default=str(gi_db.DB_PATH))
    ap.add_argument("--csv", default=str(gi_db.DATA / "case_status.csv"))
    args = ap.parse_args()
    db = gi_db.connect(args.db)
    db.row_factory = sqlite3.Row
    ga.sync_agent_checks(db)     # the case agent's author_checks.json files, so `western` reflects them
    out = sorted(rows(db), key=lambda o: (("real", "unsettled", "false positive").index(o["verdict"]),
                                          ("Western", "unknown", "non-Western").index(o["western"]),
                                          -o["overlap_pct"]))
    with open(args.csv, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(out)
    summary(out)
    print(f"\n{len(out)} cases written to {args.csv}")


if __name__ == "__main__":
    main()
