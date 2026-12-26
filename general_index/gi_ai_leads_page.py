"""Agent-reviewed leads page: every full-text-confirmed pair an AI agent has reviewed (gi_agent_review.py) and no human has yet,
with a comparison page for each. A companion to gi_leads_page.py (pairs nobody has read in full).

A pair is listed when it is in gi.sqlite3's to_review_agent view with an agent verdict (so: real or data overlap
measured on both PDFs, no shared byline name, no human review yet), and its agent decision is in --decisions and its type in --types (default: a problem of cross-author or data
copying, i.e. plagiarism; self-reuse is left out). Once
you review a pair it drops off on the next run; if you then report it, its page moves to the main case list.

Each pair's page is gi_pubpeer.publisher_page() as text (the image version is ~2.3 MB a case; text is ~0.3 MB,
which keeps the site under GitHub Pages' 1 GB; the longest passage's image is dropped too, ~0.4 MB): the same neutral "Text-overlap comparison" as a reported case,
bylines included, since both articles have been read. The list itself names no authors.

Writes OUT_DIR/agent_reviewed_leads.html and OUT_DIR/agent_reviewed/GI-NN.html (+ img/GI-NN/), removing pages of pairs no longer
listed. Default OUT_DIR example_output/general_index/. Publishing is gi_publish_site.py's job.

Usage: gi_ai_leads_page.py [--decisions problem] [--types 'cross-author copying' 'data copying'] [--out-dir DIR] [--limit N]
"""
import argparse
import html
import re
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gi_db  # noqa: E402
import gi_leads_page  # noqa: E402
import gi_pubpeer as pp  # noqa: E402
import gi_report_case as rc  # noqa: E402
import gi_site_index  # noqa: E402

# the longest passage's image (~400 KB a case; the same passage is the first text exhibit below it). Shared tables'
# images stay: for copied data they are the evidence.
LONGEST_SHOT = re.compile(r'<section class="exhibit">\s*<div class="exhibit-head"><h3>Longest shared passage.*?</section>',
                          re.S)
DECISION_ORDER = {"problem": 0, "unsure": 1, "no problem": 2}
SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2, "none": 3}

NOTICE = gi_site_index.notice_html(
    "These pairs were flagged by an automated scan and an AI reviewer only. An AI verdict of \"copying\" is a "
    "reason for a person to look, not a conclusion about what happened.")

# Top of every pair page under agent_reviewed/: the page itself is the same neutral comparison as a reported case,
# but a visitor can land on it without seeing the list page's notice.
PAGE_NOTICE = gi_site_index.notice_html(
    "<strong>Unreviewed lead.</strong> An automated scan and an AI reviewer flagged this pair; no person has "
    "reviewed it. This page shows which passages the two articles share, nothing more.")
PAGE_NOTICE_MARK = '<div class="notice"'


def add_page_notice(page):
    """Insert PAGE_NOTICE at the top of a comparison page's body (once)."""
    if PAGE_NOTICE_MARK in page:
        return page
    return page.replace('<div class="page">', '<div class="page">\n' + PAGE_NOTICE, 1)


INTRO = """<p>Pairs of articles whose full text shares substantial passages, that an AI reviewer judged to be
copying from another author's work (text or data) but that <strong>no person has reviewed yet</strong>. Each was found by the <a href="https://archive.org/details/GeneralIndex">General
Index</a> and both articles' PDFs were compared word by word; the AI reviewer then read both and gave its view of
what kind of overlap it is and how serious. <strong>These are leads, not findings</strong>: the AI's verdict is a
triage aid and can be wrong (it may miss a shared author under another name, a permitted reuse, or a citation).
The comparison page for each pair shows the shared passages so you can judge for yourself.</p>
<p>"Shared text" is the share of each article's words inside a run of 10+ matching words, in column order.
"Cites" is whether the first article's reference list appears to include the second. Pairs are in two tables: those
whose publication years show which article came first ({n_known:,}), and those where they don't ({n_unknown:,}),
labelled A and B with no direction implied. {count:,} pairs. See also <a href="leads.html">leads not yet read in full</a> and
the <a href="index.html">checked cases</a>.</p>"""


def pairs(db, decisions, types):
    q = ",".join("?" * len(decisions))
    qt = ",".join("?" * len(types))
    return db.execute(f"""select f.*, t.agent_decision, t.agent_severity, t.agent_type
                          from to_review_agent t join fulltext f using (pair_lo, pair_hi)
                          where t.agent_decision in ({q}) and t.agent_type in ({qt})
                          and f.page_number is not null""", (*decisions, *types)).fetchall()


def side_info(fd_side, rec):
    i = gi_leads_page.info(rec) if rec else {"venue": ""}
    return {"title": fd_side.get("title") or i.get("title") or "", "year": fd_side.get("year") or i.get("year") or "",
            "doi": fd_side.get("doi") or "", "venue": i.get("venue") or ""}


def row_html(o):
    """A table row; o["later"] / o["earlier"] are A / B, in no particular order when o["known"] is false."""
    e = html.escape
    pct = lambda v: "?" if v is None else f"{v:.0f}%"
    verdict = " · ".join(x for x in (o["decision"], o["severity"], o["type"]) if x)
    later, earlier = o["later"], o["earlier"]
    return (f'<tr><td class="num"><a href="agent_reviewed/{e(o["case"])}.html">{e(o["case"])}</a></td>'
            f'<td>{e(verdict)}</td><td class="num">{pct(o["pct_later"])} / {pct(o["pct_earlier"])}</td>'
            f'{gi_leads_page.cell(later["title"], later["doi"], later["year"], later["venue"])}'
            f'{gi_leads_page.cell(earlier["title"], earlier["doi"], earlier["year"], earlier["venue"])}'
            f'<td>{o["cites"]}</td>{gi_leads_page.doi_cell(later["doi"])}{gi_leads_page.doi_cell(earlier["doi"])}</tr>')


def table(rows, known):
    a, b = ("Later", "Earlier") if known else ("Article A", "Article B")
    art = " article" if known else ""
    cites = "Later cites earlier" if known else "A cites B"
    body = "\n".join(row_html(o) for o in rows)
    return f"""<div class="table-wrap"><table>
<thead><tr><th>Pair</th><th>AI verdict</th><th>Shared text ({"later / earlier" if known else "A / B"})</th>
<th>{a}{art}</th><th>{b}{art}</th><th>{cites}</th><th>{a} DOI</th><th>{b} DOI</th></tr></thead>
<tbody>
{body}
</tbody></table></div>"""


def index_page(rows):
    known = [o for o in rows if o["known"]]
    unknown = [o for o in rows if not o["known"]]
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>General Index: agent-reviewed leads</title><style>{gi_site_index.INDEX_STYLE}</style></head>
<body><main>
<p><a href="index.html">General Index cases</a></p>
<h1>Agent-reviewed leads</h1>
{NOTICE}
{INTRO.format(count=len(rows), n_known=len(known), n_unknown=len(unknown))}
<h2>Order known from publication years ({len(known):,})</h2>
{table(known, True)}
<h2>Order unknown ({len(unknown):,})</h2>
<p>The years are equal or missing, so which article came first isn't known: A and B are in no particular order.</p>
{table(unknown, False)}
</main></body></html>
"""


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--decisions", nargs="+", default=["problem"])
    ap.add_argument("--types", nargs="+", default=["cross-author copying", "data copying"])
    ap.add_argument("--out-dir", default=str(gi_leads_page.SITE))
    ap.add_argument("--limit", type=int, help="only the first N pairs (a preview)")
    args = ap.parse_args()
    db = sqlite3.connect(gi_db.DB_PATH)
    db.row_factory = sqlite3.Row
    out = Path(args.out_dir)
    pages = out / "agent_reviewed"
    pages.mkdir(parents=True, exist_ok=True)

    fs = pairs(db, args.decisions, args.types)
    fs.sort(key=lambda f: (DECISION_ORDER.get(f["agent_decision"], 9), SEVERITY_ORDER.get(f["agent_severity"], 9),
                           -max(f["ft_pct_a"] or 0, f["ft_pct_b"] or 0)))
    fs = fs[:args.limit] if args.limit else fs
    fds = {}
    for f in fs:
        fds[pp.case_name(f)] = (f, pp.findings(db, f))
    recs = gi_leads_page.records(db, [fd[s]["doi"].lower() for _, fd in fds.values() for s in ("first", "second")
                                      if fd[s].get("doi")])
    rows, written = [], set()
    for case, (f, fd) in fds.items():
        try:
            page, _, _ = pp.publisher_page(f, fd, images=False)
            page = add_page_notice(LONGEST_SHOT.sub("", page))
        except Exception as ex:  # one broken pair shouldn't stop the page
            print(f"{case}: page failed: {ex}", file=sys.stderr)
            continue
        (pages / f"{case}.html").write_text(rc.externalize_images(page, pages, case), encoding="utf-8")
        written.add(case)
        first, second = (side_info(fd[s], recs.get((fd[s].get("doi") or "").lower())) for s in ("first", "second"))
        words = {s: fd[s].get("words") or 0 for s in ("first", "second")}
        pct = {s: 100 * fd["matched_words"] / words[s] if words[s] else None for s in ("first", "second")}
        rows.append({"case": case, "decision": f["agent_decision"], "severity": f["agent_severity"],
                     "type": f["agent_type"], "later": second, "earlier": first, "known": bool(fd["earlier_known"]),
                     "pct_later": pct["second"], "pct_earlier": pct["first"],
                     "cites": {True: "yes", False: "no"}.get(fd.get("later_cites_earlier"), "?")})
    if not args.limit:   # a full run: drop pages of pairs no longer listed
        for old in pages.glob("GI-*.html"):
            if old.stem not in written:
                old.unlink()
                img = pages / "img" / old.stem
                if img.is_dir():
                    for j in img.glob("*"):
                        j.unlink()
                    img.rmdir()
    (out / "agent_reviewed_leads.html").write_text(index_page(rows), encoding="utf-8")
    print(f"{len(rows)} agent-reviewed leads -> {out / 'agent_reviewed_leads.html'}, pages in {pages}")


if __name__ == "__main__":
    main()
