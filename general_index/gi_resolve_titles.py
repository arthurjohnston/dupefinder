"""Look up DOIs for title-only General Index documents, with retrieve_papers.resolve_doi().

Documents with no slice metadata but a title (and often authors) in the 2022 update sit in
meta_alt with no DOI (gi_load_meta_alt.py). This runs retrieve_papers.py's own Crossref
bibliographic search on their title + authors, accepted only at title similarity >=
--title-match-threshold (0.82, the same bar retrieve_papers.py uses), and stores the result in
meta_alt.resolved_doi / resolved_score.

--controls N first runs the same lookup on N documents whose DOI the slice metadata already has,
and reports how often the lookup returns that DOI. Optimistic: those titles are the cleaner
publisher titles, not the text-extracted ones meta_alt holds.

--workers N (default 2; 4 drew steady 429s from Crossref on 2026-12-21) runs that many --dkeys lookups at once, each thread with its own session, all
through one shared RateLimiter, so Crossref still sees at most one request per --interval. A lookup is
slow (about 4s of Crossref search time), so one at a time ran at about 9 a minute; the database is only
written from the main thread.

--source openalex searches OpenAlex's title index instead (`/works?filter=title.search:`, $0.001 a call with
OPENALEX_API_KEY set; no email needed), keeping the best of 5 results by the same title-similarity bar. Much faster
than Crossref (whose search takes ~4s and rate-limits past 2 at a time), it also covers arXiv/DataCite/repository
records, and it stores whether OpenAlex holds the matched work's PDF in meta_alt.resolved_pdf (1/0), which is the
availability check gi_openalex_content.py would otherwise make. --max-cost (default $35) stops it before it spends
more. resolved_source records which service gave the answer. resolved_openalex_id is the matched OpenAlex work, kept
also when it has NO DOI (resolved_doi then stays null): OpenAlex often holds a work, sometimes with its PDF, that no
DOI is registered for or that it hasn't linked to one. Those rows are the ones to check on Crossref or elsewhere.

Usage: gi_resolve_titles.py META_DB [--source crossref|openalex] [--email ADDR] (--dkeys DKEYS_JSON | --controls N) [--interval 0.3] [--workers 2]
"""
import argparse
import json
import logging
import os
import re
import sqlite3
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import retrieve_papers as rp  # noqa: E402


def lookup(session, limiter, args, logger, title, author):
    authors = [a.strip() for a in (author or "").replace(" and ", ";").split(";") if a.strip()][:3]
    try:
        return rp.resolve_doi(session, {"title": title, "authors": authors}, limiter, args, logger)
    except rp.RetrievalError as exc:
        logger.warning("lookup failed for %r: %s", title[:60], exc)
        return None, None


OPENALEX_WORKS = "https://api.openalex.org/works"
OPENALEX_SEARCH_COST = 0.001


def lookup_openalex(session, limiter, args, logger, title, author):
    """(doi, score, has_pdf, openalex_id) for the best OpenAlex title match. A match without a DOI gives
    (None, score, has_pdf, openalex_id); no match gives (None, score, None, None); a failed call gives all None, so
    the caller leaves the row for a re-run."""
    q = re.sub(r"[,|:!()\[\]{}\"*]+", " ", title)
    q = re.sub(r"\s+", " ", q).strip()[:300]
    if not q:
        return None, 0.0, None, None
    params = {"filter": f"title.search:{q}", "select": "id,doi,title,has_content", "per-page": 5,
              "api_key": os.environ.get("OPENALEX_API_KEY", "")}
    try:
        resp = rp.http_get(session, OPENALEX_WORKS, params, rate_limiter=limiter, max_retries=args.max_retries,
                           timeout=args.timeout, logger=logger)
        if resp.status_code != 200:
            raise rp.RetrievalError(f"openalex search failed: HTTP {resp.status_code}")
        items = resp.json().get("results", [])
    except (rp.RetrievalError, ValueError, requests.RequestException) as exc:
        logger.warning("lookup failed for %r: %s", title[:60], exc)
        return None, None, None, None
    best, best_score = None, 0.0
    for item in items:  # ties go to the first item with a DOI
        score = SequenceMatcher(None, title.lower(), (item.get("title") or "").lower()).ratio()
        if score > best_score or (score == best_score and best is not None and item.get("doi") and not best.get("doi")):
            best, best_score = item, score
    if best and best_score >= args.title_match_threshold:
        doi = (best.get("doi") or "").replace("https://doi.org/", "") or None
        return (doi, best_score, int(bool((best.get("has_content") or {}).get("pdf"))),
                best["id"].replace("https://openalex.org/", ""))
    return None, best_score, None, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("meta_db")
    ap.add_argument("--email", help="contact address for Crossref's polite pool (--source crossref only)")
    ap.add_argument("--source", choices=["crossref", "openalex"], default="crossref")
    ap.add_argument("--max-cost", type=float, default=35.0, help="--source openalex: stop past this many dollars")
    ap.add_argument("--dkeys", help="JSON list of dkeys to resolve (must be in meta_alt)")
    ap.add_argument("--controls", type=int, default=0)
    ap.add_argument("--interval", type=float, default=0.3)
    ap.add_argument("--title-match-threshold", type=float, default=0.82)
    ap.add_argument("--workers", type=int, default=2)
    args = ap.parse_args()
    if args.source == "crossref" and not args.email:
        ap.error("--email is required with --source crossref")
    if args.source == "openalex" and not os.environ.get("OPENALEX_API_KEY"):
        ap.error("--source openalex needs OPENALEX_API_KEY set")
    args.max_retries, args.timeout = 3, 60
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s")
    logger = logging.getLogger("gi_resolve_titles")
    db = sqlite3.connect(args.meta_db, timeout=120)
    session, limiter = requests.Session(), rp.RateLimiter(args.interval)

    if args.controls:
        rows = db.execute("select doi, title, author from meta where doi is not null and title is not null "
                          "and length(title) > 25 and title not like '%[%' and title not like '%||%' "
                          "order by random() limit ?", (args.controls,)).fetchall()
        found = correct = 0
        for i, (doi, title, author) in enumerate(rows, 1):
            got, _ = lookup(session, limiter, args, logger, title, author)
            found += bool(got)
            correct += bool(got) and got.lower() == doi.lower()
            if i % 50 == 0:
                print(f"{i} controls: {found} resolved, {correct} correct", flush=True)
        print(f"controls: {len(rows)} looked up, {found} resolved, {correct} correct "
              f"(precision {100 * correct / max(found, 1):.0f}%, recall {100 * correct / max(len(rows), 1):.0f}%)")
        return

    # Only here, not for --controls: adding columns while gi_load_meta_alt.py is still inserting
    # 6-value rows into meta_alt would break its inserts.
    for col in ("resolved_doi text", "resolved_score real", "resolved_pdf integer", "resolved_source text",
                "resolved_openalex_id text"):
        try:
            db.execute(f"alter table meta_alt add column {col}")
        except sqlite3.OperationalError:
            pass
    dkeys = json.load(open(args.dkeys))
    todo = []
    for k in dkeys:
        row = db.execute("select title, author from meta_alt where dkey = ? and resolved_score is null",
                         (k,)).fetchone()
        if row and row[0]:
            todo.append((k, row[0], row[1]))
    print(f"{len(todo):,} to look up, {args.workers} at a time", flush=True)
    local = threading.local()

    def work(item):
        if not hasattr(local, "session"):
            local.session = requests.Session()
        k, title, author = item
        if args.source == "openalex":
            return k, *lookup_openalex(local.session, limiter, args, logger, title, author)
        return k, *lookup(local.session, limiter, args, logger, title, author), None, None

    if args.source == "openalex":
        cap = int(args.max_cost / OPENALEX_SEARCH_COST)
        if len(todo) > cap:
            print(f"--max-cost ${args.max_cost:.2f} covers {cap:,} searches; looking up the first {cap:,}", flush=True)
            todo = todo[:cap]
    done = resolved = failed = 0
    with ThreadPoolExecutor(args.workers) as pool:
        for k, got, score, pdf, oa_id in pool.map(work, todo):
            if score is None:  # the search failed (e.g. rate limited): leave it for the next run
                failed += 1
                continue
            db.execute("update meta_alt set resolved_doi = ?, resolved_score = ?, resolved_pdf = ?, resolved_source = ?, "
                       "resolved_openalex_id = ? where dkey = ?",
                       (got.lower() if got else None, score, pdf, args.source, oa_id, k))
            done += 1
            resolved += bool(got)
            if done % 100 == 0:
                db.commit()
                print(f"{done:,} looked up, {resolved:,} resolved, {failed:,} failed", flush=True)
    db.commit()
    print(f"done: {done:,} looked up, {resolved:,} resolved, {failed:,} failed (left for a re-run)")


if __name__ == "__main__":
    main()
