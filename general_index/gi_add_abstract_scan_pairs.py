"""Pairs found by ../abstract_scan.py (not by the General Index) -> the GI full-text check -> GI-NN comparison pages.

Reads abstract_scan_cases.tsv (field, later, earlier, later_pdf, earlier_pdf, note: OpenAlex work ids, PDF paths
relative to the repo root; optional data_evidence: what copied data makes the pair a case when it shares too
little text for 'real overlap' -- recorded in gi.sqlite3's data_evidence, so measure gives it 'data overlap' and
it gets a page like any other case). Each paper's title, byline and year come from abstract_scan/<field>/scan.sqlite3.
Then the same steps as gi_manual_import.py, in their own run, abstract_scan:
  - the PDFs are copied into data/verify_abstract_scan/papers/ and listed in that run's state.sqlite3;
  - local_pdfs gets a row per paper (dkey = the DOI, or "openalex:W..." for a paper with no DOI; such a side
    is "gi:openalex:W..." in fulltext, so gi_verify.py measure finds it by dkey like any no-DOI document);
  - a fulltext row per pair (doi_a = earlier, doi_b = later), run abstract_scan, unless the pair is already there;
  - extract_papers.py, gi_verify.py load-text and measure --fix-years, gi_write_pages.py --run abstract_scan.
There is no leads row for these pairs, so their pages carry the full-text evidence only, and the evidence note
says where the pair came from (gi_write_pages.evidence_note()).

Idempotent: a PDF already in the run is not copied again, an existing fulltext row is left alone, and re-running
only re-measures.

Usage: gi_add_abstract_scan_pairs.py [--cases FILE] [--no-pages] [--dry-run]
"""
import argparse
import csv
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
import retrieve_papers as rp  # noqa: E402

import gi_db  # noqa: E402

RUN = "abstract_scan"
WORK = gi_db.DATA / f"verify_{RUN}"
PAGES_DIR = gi_db.DATA / "fulltext_pages_s16"
PY = str(ROOT / ".venv" / "bin" / "python3")


def work_meta(field, wid):
    db = sqlite3.connect(f"file:{ROOT / 'abstract_scan' / field / 'scan.sqlite3'}?mode=ro", uri=True)
    doi, title, year, authors = db.execute("select doi, title, year, authors from works where id = ?",
                                           (wid,)).fetchone()
    return {"doi": doi.lower() if doi else None, "title": title, "year": year,
            "authors": [a[1] for a in json.loads(authors or "[]") if a[1]]}


def side_key(m, wid):
    return m["doi"] or f"gi:openalex:{wid}"


def run(cmd, cwd):
    print("$ " + " ".join(str(c) for c in cmd))
    subprocess.run([str(c) for c in cmd], cwd=cwd, check=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", type=Path, default=HERE / "abstract_scan_cases.tsv")
    ap.add_argument("--no-pages", action="store_true")
    ap.add_argument("--dry-run", action="store_true", help="print what would be added; write nothing")
    args = ap.parse_args()
    cases = list(csv.DictReader(open(args.cases), delimiter="\t"))
    db = gi_db.connect()   # applies the schema (data_evidence)
    store = None if args.dry_run else rp.PaperStore((WORK.mkdir(parents=True, exist_ok=True), WORK)[1] / "state.sqlite3")
    (WORK / "papers").mkdir(parents=True, exist_ok=True)
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    added = 0
    for c in cases:
        keys = []
        for wid, pdf in ((c["earlier"], c["earlier_pdf"]), (c["later"], c["later_pdf"])):
            m = work_meta(c["field"], wid)
            key = side_key(m, wid)
            keys.append(key)
            src = ROOT / pdf
            dest = WORK / "papers" / (rp.slugify(m["title"], 100) + "-" + rp.slugify(m["doi"] or wid, 80) + ".pdf")
            print(f"  {key}: {m['year']} {m['title'][:80]}")
            if args.dry_run:
                continue
            if not dest.exists():
                shutil.copy2(src, dest)
            skey = "doi:" + m["doi"] if m["doi"] else f"openalex:{wid}"
            store.upsert(skey, title=m["title"], authors=json.dumps(m["authors"]), year=m["year"], doi=m["doi"],
                         status="downloaded", oa_status="manual", pdf_url=None,
                         file_path=str(dest.relative_to(WORK)), error=None)
            dkey = m["doi"] or f"openalex:{wid}"
            db.execute("insert or ignore into local_pdfs values (?,?,?,?,?)",
                       (dkey, m["doi"], str(dest.resolve()), RUN, now))
        lo, hi = sorted(keys)
        if (c.get("data_evidence") or "").strip() and not args.dry_run:   # a case on its data, whatever the text
            db.execute("insert or replace into data_evidence values (?,?,?,?)",
                       (lo, hi, c["data_evidence"].strip(), now))
        if db.execute("select 1 from fulltext where pair_lo = ? and pair_hi = ?", (lo, hi)).fetchone():
            print(f"    already in fulltext: {lo} / {hi}")
            continue
        added += 1
        if not args.dry_run:
            db.execute("insert into fulltext (pair_lo, pair_hi, doi_a, doi_b, run) values (?,?,?,?,?)",
                       (lo, hi, keys[0], keys[1], RUN))
    if args.dry_run:
        print(f"{added} pairs would be added")
        return
    db.commit()
    db.close()
    print(f"{added} pairs added to run {RUN}")
    keyf = Path.home() / ".config" / "dupefinder" / "openalex_api_key"
    if keyf.exists():
        os.environ["OPENALEX_API_KEY"] = keyf.read_text().strip()
    run([PY, ROOT / "extract_papers.py", "--state-db", "state.sqlite3", "--library-db", "library.sqlite3",
         "--paragraphs-file", "paragraphs.jsonl"], WORK)
    run([PY, HERE / "gi_verify.py", "load-text", "--run", RUN, "--library", WORK / "library.sqlite3",
         "--paragraphs-file", WORK / "paragraphs.jsonl"], HERE)
    run([PY, HERE / "gi_verify.py", "measure", "--run", RUN, "--library", WORK / "library.sqlite3", "--fix-years"],
        HERE)
    if not args.no_pages:
        run([PY, HERE / "gi_write_pages.py", PAGES_DIR, "--sample-rate", "8", "--run", RUN], HERE)
    db = sqlite3.connect(f"file:{gi_db.DB_PATH}?mode=ro", uri=True)
    for lo, hi, page, verdict, byline, pa, pb, words in db.execute(
            """select pair_lo, pair_hi, page_number, ft_verdict, byline, ft_pct_a, ft_pct_b, ft_matched_words
               from fulltext where run = ? order by page_number""", (RUN,)):
        label = f"GI-{page}" if page else "no page"
        print(f"  {label}: {lo} / {hi}: {verdict}, {byline}, {pa}% / {pb}%, {words} words")


if __name__ == "__main__":
    main()
