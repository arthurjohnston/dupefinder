"""Which unobtained lead pairs could be completed from OpenAlex's own PDF cache (content.openalex.org).

OpenAlex keeps a PDF (and a GROBID TEI parse) for ~70M open-access works, and its work records say so in
has_content. This looks up both sides of every pair in the big-7 list (top7_unobtained_scored_*.csv: the later
paper from Elsevier, IOP, PLOS, SAGE, Springer Nature, Taylor & Francis or Wiley) and the Western list
(unobtainable_western_*.csv: a Western academic on the copying paper), 50 DOIs per filter call (1 credit, $0.0001),
and writes one row per pair with whether OpenAlex holds each side's PDF. Downloading a PDF is a separate content
call at $0.01 a file; gi_manual_import.py then matches, extracts and measures them like any hand download.

Tested 2026-12-18 on 25 pairs already measured from this project's own PDFs: OpenAlex's PDFs gave the same
shared-text figures within 1 point (see todo.md / CLAUDE.md for the write-up).

With --pool it checks the whole scored pool instead (score_pool/scores_40.tsv: every lead pair with 40%+ shared
text), keeping pairs that aren't excluded, aren't known to share an author (most have no author data: "unknown") and score --min-score or more, minus pairs already in
--skip (an earlier run's output) and pairs gi.sqlite3 has already measured. Run 2026-12-21 on the ~42,000 pairs
scoring 0.1+ outside the two lists.

Usage: gi_openalex_content.py [--top7 CSV] [--western CSV] [--out CSV] [--max-calls 2000]
       gi_openalex_content.py --pool [--min-score 0.1] [--skip CSV ...] [--out CSV] [--max-calls 2000]
The API key comes from $OPENALEX_API_KEY or ~/.config/dupefinder/openalex_api_key.
"""
import argparse
import csv
import os
import sys
import time
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gi_db  # noqa: E402

DATA = gi_db.DATA
BATCH = 50


def api_key():
    key = os.environ.get("OPENALEX_API_KEY")
    if key:
        return key.strip()
    f = Path.home() / ".config/dupefinder/openalex_api_key"
    return f.read_text().strip() if f.exists() else None


def lookup(dois, key, max_calls):
    """{doi: (openalex id, has pdf, has grobid xml)} for the DOIs OpenAlex knows. A batch OpenAlex rejects (one
    malformed DOI spoils all 50) is split in halves until the bad DOI is alone."""
    out, calls, cost = {}, 0, 0.0
    session = requests.Session()
    todo = [dois[i:i + BATCH] for i in range(0, len(dois), BATCH)]
    while todo:
        if calls >= max_calls:
            print(f"stopped at --max-calls {max_calls}; {sum(map(len, todo))} DOIs not looked up", file=sys.stderr)
            break
        batch = todo.pop()
        params = {"filter": "doi:" + "|".join(batch), "select": "id,doi,has_content", "per-page": BATCH}
        if key:
            params["api_key"] = key
        for attempt in range(5):
            r = session.get("https://api.openalex.org/works", params=params, timeout=60)
            if r.status_code != 429 and r.status_code < 500:
                break
            time.sleep(min(60, 2 ** attempt * 5))
        calls += 1
        cost += float(r.headers.get("x-ratelimit-cost-usd") or 0)
        if r.status_code == 400 and len(batch) > 1:
            todo += [batch[:len(batch) // 2], batch[len(batch) // 2:]]
            continue
        if not r.ok:
            continue
        for w in r.json()["results"]:
            d = (w.get("doi") or "").lower().replace("https://doi.org/", "")
            hc = w.get("has_content") or {}
            out[d] = (w["id"].rsplit("/", 1)[-1], bool(hc.get("pdf")), bool(hc.get("grobid_xml")))
        if calls % 100 == 0:
            print(f"  {calls} calls, {len(out):,} works, ${cost:.3f}", file=sys.stderr)
    print(f"{calls} calls, ${cost:.3f}", file=sys.stderr)
    return out


def latest(pattern):
    files = sorted(DATA.glob(pattern))
    return files[-1] if files else None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--top7", type=Path, default=latest("top7_unobtained_scored_*.csv"))
    ap.add_argument("--western", type=Path, default=DATA / "unobtainable_western_2026-10-30.csv")
    ap.add_argument("--out", type=Path, default=DATA / f"openalex_content_{time.strftime('%Y-%m-%d')}.csv")
    ap.add_argument("--max-calls", type=int, default=2000)
    ap.add_argument("--pool", action="store_true", help="check the scored pool, not the two lists")
    ap.add_argument("--min-score", type=float, default=0.1)
    ap.add_argument("--skip", type=Path, nargs="*", default=[], help="earlier outputs whose pairs to leave out")
    args = ap.parse_args()

    pairs = pool_pairs(args) if args.pool else list_pairs(args)
    run(pairs, args)


def pool_pairs(args):
    """{pair_id: pair} from score_pool/scores_40.tsv: not excluded, no shared author, score >= --min-score, not in
    --skip and not already measured in gi.sqlite3."""
    import sqlite3
    skip = set()
    for f in args.skip:
        skip |= {r["pair_id"] for r in csv.DictReader(open(f, newline="", encoding="utf-8"))}
    db = sqlite3.connect(f"file:{DATA / 'gi.sqlite3'}?mode=ro", uri=True)
    measured = {(lo.lower(), hi.lower()) for lo, hi in db.execute("select pair_lo, pair_hi from fulltext")}
    pairs, n_meas = {}, 0
    for r in csv.DictReader(open(DATA / "score_pool/scores_40.tsv", newline="", encoding="utf-8"), delimiter="\t"):
        if r["excluded"] or r["shared_author"] == "yes" or not r["probability"]:
            continue
        if float(r["probability"]) < args.min_score or r["pair_id"] in skip:
            continue
        a, b = r["doi_a"].lower(), r["doi_b"].lower()
        if (min(a, b), max(a, b)) in measured:
            n_meas += 1
            continue
        pairs[r["pair_id"]] = {"pair_id": r["pair_id"], "lists": {"pool"}, "probability": r["probability"],
                               "side_1": a, "side_2": b, "publisher": r["pub_group"]}
    print(f"pool: {len(pairs):,} pairs to check ({len(skip):,} skipped as already checked, {n_meas:,} already measured)",
          file=sys.stderr)
    return pairs


def list_pairs(args):
    pairs = {}
    for r in csv.DictReader(open(args.top7, newline="", encoding="utf-8")):
        p = pairs.setdefault(r["pair_id"], {"pair_id": r["pair_id"], "lists": set()})
        p["lists"].add("big7")
        p.update(copying_doi=r["copying_doi"].lower(), copied_doi=r["copied_doi"].lower(),
                 copying_title=r["copying_title"], copying_year=r["copying_year"], publisher=r["publisher"],
                 field=r["field"], probability=r["probability"])
    csv.field_size_limit(10 ** 9)
    for r in csv.DictReader(open(args.western, newline="", encoding="utf-8")):
        p = pairs.setdefault(r["pair_id"], {"pair_id": r["pair_id"], "lists": set()})
        p["lists"].add("western")
        p.setdefault("doi_a", r["doi_a"].lower())
        p.setdefault("doi_b", r["doi_b"].lower())
        p.setdefault("model_score", r["model_score"])
        p.setdefault("copying_title", r["title"])
        p.setdefault("field", r["subject"])
        p.setdefault("western_author", f'{r["author"]} ({r["university"]}, {r["country"]})')
    for p in pairs.values():
        a = p.get("copying_doi") or p.get("doi_a") or ""
        b = p.get("copied_doi") or p.get("doi_b") or ""
        p["side_1"], p["side_2"] = a, b
    return pairs


def run(pairs, args):
    dois = sorted({d for p in pairs.values() for d in (p["side_1"], p["side_2"])
                   if d.startswith("10.") and not any(c in d for c in "|,")})
    print(f"{len(pairs):,} pairs, {len(dois):,} DOIs", file=sys.stderr)
    found = lookup(dois, api_key(), args.max_calls)

    rows = []
    for p in pairs.values():
        s1, s2 = found.get(p["side_1"]), found.get(p["side_2"])
        rows.append({
            "pair_id": p["pair_id"], "lists": "+".join(sorted(p["lists"])),
            "score": p.get("probability") or p.get("model_score") or "",
            "both_pdfs": "yes" if (s1 and s1[1] and s2 and s2[1]) else "no",
            "side_1_doi": p["side_1"], "side_1_openalex": s1[0] if s1 else "", "side_1_pdf": "yes" if s1 and s1[1] else "no",
            "side_2_doi": p["side_2"], "side_2_openalex": s2[0] if s2 else "", "side_2_pdf": "yes" if s2 and s2[1] else "no",
            "publisher": p.get("publisher", ""), "western_author": p.get("western_author", ""),
            "field": p.get("field", ""), "copying_title": p.get("copying_title", ""),
        })
    rows.sort(key=lambda r: (r["both_pdfs"] != "yes", -float(r["score"] or 0)))
    with open(args.out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    both = [r for r in rows if r["both_pdfs"] == "yes"]
    print(f"wrote {args.out}: {len(both):,} of {len(rows):,} pairs have both PDFs in OpenAlex "
          f"(big7 {sum('big7' in r['lists'] for r in both):,}, western {sum('western' in r['lists'] for r in both):,})",
          file=sys.stderr)


if __name__ == "__main__":
    main()
