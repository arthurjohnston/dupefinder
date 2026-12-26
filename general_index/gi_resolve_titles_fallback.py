"""Second pass for gi_resolve_titles.py: find DOIs for the titles OpenAlex couldn't give one for.

Takes the --dkeys rows that `gi_resolve_titles.py --source openalex` has looked up without a DOI
(meta_alt.resolved_source = 'openalex', resolved_doi null) and tries, in order:

  1. Crossref        bibliographic search on title + authors (retrieve_papers.resolve_doi; needs --email)
  2. Europe PMC      TITLE:"..." search (biomedical)
  3. DataCite        titles.title search (theses, datasets, repository items Crossref doesn't hold)
  4. Semantic Scholar  /paper/search/match, only for rows OpenAlex matched to a work without a DOI: without an
                     API key it rate-limits past about one request every 3 seconds (tested 2026-12-22)

DBLP was tried and dropped: since late 2026 its search API answers scripts with a bot-check page (HTTP 202,
"Making sure you're not a bot!").

Each source's best result must clear the same title-similarity bar as the first pass (0.82), and its DOI must
resolve at doi.org (handle API): Semantic Scholar gave 10.14708/cm.v51i2.5318 for "The hat problem on a union
of disjoint graphs", which isn't registered. The first source with a verified DOI wins: resolved_doi,
resolved_score and resolved_source (crossref / europepmc / dblp / datacite / s2) are set. Every row tried gets
meta_alt.fallback_checked (the date), found or not, so a re-run skips it. Only a Crossref failure (rate limit,
server error) leaves a row unchecked for the next run; the other sources are best effort, and a failure there is
logged and skipped.

Rows OpenAlex matched to a work without a DOI (resolved_openalex_id set) go first: those works exist, so a DOI
is likeliest there. --only-matched stops after them.

Usage: gi_resolve_titles_fallback.py META_DB --email ADDR --dkeys DKEYS_JSON [--workers 3] [--only-matched]
       [--sources crossref,europepmc,datacite,s2] [--limit N]
"""
import argparse
import datetime
import json
import logging
import re
import sqlite3
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import retrieve_papers as rp  # noqa: E402

SOURCES = ["crossref", "europepmc", "datacite", "s2"]
INTERVALS = {"api.crossref.org": 0.5, "www.ebi.ac.uk": 0.2, "api.datacite.org": 0.2,
             "api.semanticscholar.org": 3.0, "doi.org": 0.1}


class Failed(Exception):
    """A source couldn't be asked (rate limit, server error): the row stays unchecked."""


class HostLimiter:
    """rp.RateLimiter with a different minimum interval per host."""

    def __init__(self):
        self._limiters = {h: rp.RateLimiter(i) for h, i in INTERVALS.items()}

    def wait(self, host):
        self._limiters.get(host, self._limiters["doi.org"]).wait(host)


def sim(a, b):
    return SequenceMatcher(None, a.lower().strip(" ."), (b or "").lower().strip(" .")).ratio()


def get_json(session, limiter, args, logger, url, params):
    try:
        resp = rp.http_get(session, url, params, rate_limiter=limiter, max_retries=args.max_retries,
                           timeout=args.timeout, logger=logger)
    except (rp.RetrievalError, requests.RequestException) as exc:
        raise Failed(str(exc)) from exc
    if resp.status_code == 404:
        return {}
    if resp.status_code != 200:
        raise Failed(f"HTTP {resp.status_code} from {url}")
    try:
        return resp.json()
    except ValueError as exc:
        raise Failed(f"bad JSON from {url}") from exc


def clean(title):
    return re.sub(r"\s+", " ", re.sub(r'["\[\](){}:|*?]+', " ", title)).strip()[:250]


def best(title, candidates):
    """candidates: (doi, candidate_title). Best by title similarity, with a DOI, above the bar."""
    top = max(((sim(title, t), d) for d, t in candidates if d), default=(0.0, None))
    return top


def from_crossref(session, limiter, args, logger, title, authors):
    try:
        doi, score = rp.resolve_doi(session, {"title": title, "authors": authors}, limiter, args, logger)
    except rp.RetrievalError as exc:
        raise Failed(str(exc)) from exc
    return score, doi


def from_europepmc(session, limiter, args, logger, title, authors):
    j = get_json(session, limiter, args, logger, "https://www.ebi.ac.uk/europepmc/webservices/rest/search",
                 {"query": f'TITLE:"{clean(title)}"', "format": "json", "resultType": "lite", "pageSize": 5})
    return best(title, [(r.get("doi"), r.get("title")) for r in (j.get("resultList") or {}).get("result", [])])


def from_datacite(session, limiter, args, logger, title, authors):
    j = get_json(session, limiter, args, logger, "https://api.datacite.org/dois",
                 {"query": f'titles.title:"{clean(title)}"', "page[size]": 5})
    cands = []
    for d in j.get("data", []):
        a = d.get("attributes") or {}
        cands += [(a.get("doi"), t.get("title")) for t in a.get("titles") or []]
    return best(title, cands)


def from_s2(session, limiter, args, logger, title, authors):
    j = get_json(session, limiter, args, logger, "https://api.semanticscholar.org/graph/v1/paper/search/match",
                 {"query": clean(title), "fields": "title,externalIds"})
    return best(title, [((p.get("externalIds") or {}).get("DOI"), p.get("title")) for p in j.get("data", [])])


FETCH = {"crossref": from_crossref, "europepmc": from_europepmc, "datacite": from_datacite, "s2": from_s2}


def doi_exists(session, limiter, args, logger, doi, cache, lock):
    with lock:
        if doi in cache:
            return cache[doi]
    j = get_json(session, limiter, args, logger, f"https://doi.org/api/handles/{doi}", {})
    ok = j.get("responseCode") == 1
    with lock:
        cache[doi] = ok
    return ok


def resolve(session, limiter, args, logger, title, author, matched, cache, lock):
    """(doi, score, source) for the first source with a verified DOI; (None, None, None) if none had one.
    Raises Failed if Crossref couldn't be asked and no other source found one."""
    authors = [a.strip() for a in (author or "").replace(" and ", ";").split(";") if a.strip()][:3]
    failed = None
    for src in args.sources:
        if src == "s2" and not matched:
            continue
        try:
            score, doi = FETCH[src](session, limiter, args, logger, title, authors)
            if doi and score >= args.title_match_threshold and doi_exists(session, limiter, args, logger,
                                                                          doi.lower(), cache, lock):
                return doi.lower(), score, src
        except Failed as exc:
            logger.warning("%s failed for %r: %s", src, title[:60], exc)
            if src == "crossref":
                failed = exc
    if failed:
        raise failed
    return None, None, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("meta_db")
    ap.add_argument("--email", required=True, help="contact address for Crossref's polite pool")
    ap.add_argument("--dkeys", required=True)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--only-matched", action="store_true", help="only rows OpenAlex matched to a work without a DOI")
    ap.add_argument("--sources", type=lambda v: v.split(","), default=SOURCES)
    ap.add_argument("--limit", type=int)
    ap.add_argument("--title-match-threshold", type=float, default=0.82)
    args = ap.parse_args()
    bad = set(args.sources) - set(SOURCES)
    if bad:
        ap.error(f"unknown sources: {', '.join(sorted(bad))}")
    args.max_retries, args.timeout = 3, 60
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s")
    logger = logging.getLogger("gi_resolve_titles_fallback")
    db = sqlite3.connect(args.meta_db, timeout=300)
    try:
        db.execute("alter table meta_alt add column fallback_checked text")
    except sqlite3.OperationalError:
        pass
    keys = set(json.load(open(args.dkeys)))
    rows = db.execute("select dkey, title, author, resolved_openalex_id is not null from meta_alt "
                      "where resolved_source = 'openalex' and resolved_doi is null and fallback_checked is null "
                      "and title is not null").fetchall()
    todo = sorted((r for r in rows if r[0] in keys), key=lambda r: not r[3])
    if args.only_matched:
        todo = [r for r in todo if r[3]]
    if args.limit:
        todo = todo[:args.limit]
    print(f"{len(todo):,} to check ({sum(r[3] for r in todo):,} matched by OpenAlex without a DOI first), "
          f"sources {','.join(args.sources)}", flush=True)
    limiter, local, cache, lock = HostLimiter(), threading.local(), {}, threading.Lock()

    def work(row):
        if not hasattr(local, "session"):
            local.session = requests.Session()
        try:
            return row[0], *resolve(local.session, limiter, args, logger, row[1], row[2], row[3], cache, lock)
        except Failed:
            return row[0], None, None, "failed"

    today = datetime.date.today().isoformat()
    done = found = failed = 0
    by_source = {}
    with ThreadPoolExecutor(args.workers) as pool:
        for k, doi, score, src in pool.map(work, todo):
            done += 1
            if src == "failed":
                failed += 1
            elif doi:
                found += 1
                by_source[src] = by_source.get(src, 0) + 1
                db.execute("update meta_alt set resolved_doi = ?, resolved_score = ?, resolved_source = ?, "
                           "fallback_checked = ? where dkey = ?", (doi, score, src, today, k))
            else:
                db.execute("update meta_alt set fallback_checked = ? where dkey = ?", (today, k))
            if done % 100 == 0:
                db.commit()
                print(f"{done:,} checked, {found:,} found {by_source}, {failed:,} failed", flush=True)
    db.commit()
    print(f"done: {done:,} checked, {found:,} found {by_source}, {failed:,} failed (left for a re-run)")


if __name__ == "__main__":
    main()
