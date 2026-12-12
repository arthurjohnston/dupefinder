"""Leads page: General Index pairs scored likely by gi_lead_score.py that nobody has read in full, usually because
one article is paywalled. Written for people with access to check them, not as findings.

Reads data/score_pool/scores_<pct>.tsv (gi_score_pool.py score). A pair is listed when:
  - its probability is at least --min-p (default 0.5),
  - it isn't excluded (hub DOI, or a shared author on OpenAlex's bylines),
  - OpenAlex's bylines share nobody, or one is missing (listed, marked 'authors checked: no': self-reuse is
    ~15% of the pairs where the check could run, so those need a look at the bylines first),
  - it isn't one work under two identifiers (same_work()),
  - it has no full-text verdict in gi.sqlite3 (a measured pair is a case or a dismissal, not a lead).

No author names: the evidence is the index's word n-grams only, until both articles are read.

Writes OUT_DIR/leads.html and OUT_DIR/leads.csv (default example_output/general_index/). Publishing is
gi_publish_site.py's job; this script only writes the files.

Usage: gi_leads_page.py [--pct 40] [--min-p 0.5] [--out-dir DIR]
"""
import argparse
import csv
import html
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gi_db  # noqa: E402
import gi_filters  # noqa: E402
import gi_preprints as gp  # noqa: E402
import gi_site_index  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "example_output" / "general_index"

INTRO = """<p>Pairs of articles that the <a href="https://archive.org/details/GeneralIndex">General Index</a>
(word n-grams from over 100 million articles) shows sharing a large share of their text, and that have not been
read in full, usually because one of them is paywalled. <strong>These are leads, not findings.</strong> The
overlap is measured by the index, not verified against the articles; it may be quoted with attribution, a
translation, a corrected version, or shared boilerplate.</p>
<p>"Likelihood" is a model's estimate that reading both articles would show substantial uncredited reuse
(calibrated against {n_train:,} pairs reviewed by hand). As a check, of the {n_check} pairs scoring {min_p}+ whose
articles could both be downloaded, {real_pct}% showed real text overlap. Pairs with an author in common are
not listed. "Authors checked" is "no" for the {n_unchecked:,} pairs where one article's author list was not
available, so the same authors reusing their own work can't be ruled out; check the bylines first. Authors are not
named here.</p>
<p>"Index share" is the larger of the two articles' shares of indexed n-grams found in the other. The later article is listed
first; where the years are equal or missing, the order means nothing. {n_nodoi:,} pairs have an article with no
DOI (the index found it as a PDF on the web); its title is as the index extracted it, so search for it by title. {count:,} pairs;
<a href="leads.csv">CSV</a>.</p>"""


def records(db, dois):
    out = {}
    dois = sorted(set(dois))
    for i in range(0, len(dois), 500):
        chunk = dois[i:i + 500]
        for doi, raw in db.execute(f"select doi, raw from oa_work_records where doi in ({','.join('?' * len(chunk))})",
                                   chunk):
            out[doi] = json.loads(raw) if raw else {}
    return out


def info(w):
    src = (w.get("primary_location") or {}).get("source") or {}
    topic = w.get("primary_topic") or {}
    return {"title": (w.get("title") or "").strip(), "year": w.get("publication_year") or "",
            "venue": src.get("display_name") or "", "field": (topic.get("field") or {}).get("display_name") or ""}


def measured(db, pair_ids):
    """pair_ids with a full-text verdict."""
    done = set()
    ids = sorted(pair_ids)
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        done.update(r[0] for r in db.execute(
            f"""select l.pair_id from leads l join fulltext f using (pair_lo, pair_hi)
                where f.ft_verdict is not null and l.pair_id in ({','.join('?' * len(chunk))})""", chunk))
    return done


def select(scores, min_p):
    return [r for r in csv.DictReader(open(scores), delimiter="\t")
            if not r["excluded"] and r["shared_author"] in ("no", "unknown") and float(r["probability"]) >= min_p]


def gi_titles(db, pair_ids):
    """{doi or gi: key: (title, year)} from the index's own metadata, for papers OpenAlex has no record of
    (most are text-extracted documents with no DOI, known only by a gi: key)."""
    out = {}
    ids = sorted(pair_ids)
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        for da, db_, ta, tb, ya, yb in db.execute(
                f"""select doi_a, doi_b, title_a, title_b, year_a, year_b from lead_details
                    where pair_id in ({','.join('?' * len(chunk))})""", chunk):
            out[str(da).lower()] = ((ta or "").strip(), ya or "")
            out[str(db_).lower()] = ((tb or "").strip(), yb or "")
    return out


def suffix(doi):
    return doi.lower().split("/", 1)[-1] if doi.startswith("10.") else None


def same_work(doi_a, doi_b):
    """One work under two identifiers: a preprint server copy, or the same DOI suffix under two prefixes (a
    journal that moved publisher). The index counts these as overlap; they aren't leads."""
    if gp.is_preprint_doi(doi_a) or gp.is_preprint_doi(doi_b):
        return True
    return suffix(doi_a) is not None and suffix(doi_a) == suffix(doi_b)


def rows_for(db, picked):
    recs = records(db, [r["doi_a"].lower() for r in picked] + [r["doi_b"].lower() for r in picked])
    gi = gi_titles(db, [int(r["pair_id"]) for r in picked])
    out = []
    for r in picked:
        if same_work(r["doi_a"], r["doi_b"]):
            continue
        a, b = info(recs.get(r["doi_a"].lower(), {})), info(recs.get(r["doi_b"].lower(), {}))
        for side, doi in ((a, r["doi_a"]), (b, r["doi_b"])):
            if not side["title"]:
                side["title"], side["year"] = gi.get(doi.lower(), ("", ""))
                side["year"] = side["year"] or ""
        # the same title in the same year (or a year missing): one work, e.g. a reissued DOI
        if (gi_filters.norm_title(a["title"]) == gi_filters.norm_title(b["title"])
                and (not a["year"] or not b["year"] or str(a["year"]) == str(b["year"]))):
            continue
        later = "a" if gp.earlier_by_year(a["year"], b["year"]) == "b" else "b"
        known = gp.earlier_by_year(a["year"], b["year"]) is not None
        L, E = (a, b) if later == "a" else (b, a)
        dl, de = (r["doi_a"], r["doi_b"]) if later == "a" else (r["doi_b"], r["doi_a"])
        out.append({"likelihood": round(float(r["probability"]), 2), "order_known": int(known),
                    "later_doi": dl, "later_title": L["title"], "later_year": L["year"], "later_venue": L["venue"],
                    "earlier_doi": de, "earlier_title": E["title"], "earlier_year": E["year"],
                    "earlier_venue": E["venue"], "field": L["field"] or E["field"],
                    "index_share": r["gi_pct"], "authors_checked": "yes" if r["shared_author"] == "no" else "no",
                    "pair_id": r["pair_id"]})
    out.sort(key=lambda o: -o["likelihood"])
    return out


def cell(title, doi, year, venue):
    e = html.escape
    t = e(title) or "(untitled)"
    link = f'<a href="https://doi.org/{e(doi)}">{t}</a>' if doi.startswith("10.") else t
    meta = " · ".join(e(str(x)) for x in (venue, year) if x)
    return f'<td class="art">{link}<br><small>{meta}</small></td>'


def doi_cell(doi):
    e = html.escape(doi)
    return f'<td class="num"><a href="https://doi.org/{e}">{e}</a></td>' if doi.startswith("10.") else "<td>none</td>"


def page(rows, intro):
    body = "\n".join(
        f'<tr><td class="num">{o["likelihood"]:.2f}</td>'
        f'{cell(o["later_title"], o["later_doi"], o["later_year"], o["later_venue"])}'
        f'{cell(o["earlier_title"], o["earlier_doi"], o["earlier_year"], o["earlier_venue"])}'
        f'<td class="num">{html.escape(str(o["index_share"]))}%</td><td>{html.escape(o["field"])}</td>'
        f'<td>{o["authors_checked"]}</td>{doi_cell(o["later_doi"])}{doi_cell(o["earlier_doi"])}</tr>'
        for o in rows)
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>General Index: leads not yet read in full</title><style>{gi_site_index.INDEX_STYLE}</style></head>
<body><main>
<p><a href="index.html">General Index cases</a></p>
<h1>Leads not yet read in full</h1>
{intro}
<div class="table-wrap"><table>
<thead><tr><th>Likelihood</th><th>Later article</th><th>Earlier article</th><th>Index share</th><th>Field</th><th>Authors checked</th>
<th>Later DOI</th><th>Earlier DOI</th></tr></thead>
<tbody>
{body}
</tbody></table></div>
</main></body></html>
"""


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pct", type=int, default=40)
    ap.add_argument("--min-p", type=float, default=0.5)
    ap.add_argument("--out-dir", default=str(SITE))
    ap.add_argument("--check-run", default="pool40_p03",
                    help="full-text run whose real-overlap rate at --min-p+ the intro quotes")
    ap.add_argument("--n-train", type=int, default=4075)
    args = ap.parse_args()
    db = sqlite3.connect(f"file:{gi_db.DB_PATH}?mode=ro", uri=True)
    picked = select(gi_db.DATA / "score_pool" / f"scores_{args.pct}.tsv", args.min_p)
    done = measured(db, [int(r["pair_id"]) for r in picked])
    picked = [r for r in picked if int(r["pair_id"]) not in done]
    rows = rows_for(db, picked)

    probs = {int(r["pair_id"]): float(r["probability"])
             for r in csv.DictReader(open(gi_db.DATA / "score_pool" / f"scores_{args.pct}.tsv"), delimiter="\t")
             if r["probability"]}
    checked = [(pid, v) for pid, v in db.execute(
        """select l.pair_id, f.ft_verdict from fulltext f join leads l using (pair_lo, pair_hi)
           where f.run = ? and f.retrieved = 'AB' and f.ft_verdict != 'wrong pdf'""", (args.check_run,))
        if probs.get(pid, 0) >= args.min_p]
    real = sum(v in gi_db.CASE_VERDICTS for _, v in checked)
    intro = INTRO.format(n_train=args.n_train, n_check=len(checked), min_p=args.min_p,
                         real_pct=round(100 * real / len(checked)) if checked else "?", count=len(rows),
                         n_unchecked=sum(o["authors_checked"] == "no" for o in rows),
                         n_nodoi=sum(not (o["later_doi"].startswith("10.") and o["earlier_doi"].startswith("10."))
                                     for o in rows))

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "leads.html").write_text(page(rows, intro), encoding="utf-8")
    with open(out / "leads.csv", "w", newline="") as f:
        w = csv.DictWriter(f, list(rows[0]) if rows else ["pair_id"])
        w.writeheader()
        w.writerows(rows)
    print(f"{len(rows)} leads (p >= {args.min_p}; {len(done)} already measured left out) -> {out}/leads.html, "
          f"leads.csv; check: {real} of {len(checked)} real overlap")


if __name__ == "__main__":
    main()
