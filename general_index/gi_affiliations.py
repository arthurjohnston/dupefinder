"""Who the authors are now: OpenAlex (and ORCID) author data for case and lead DOIs, and a rank for targeting.

The point is to spend review and download effort on cases whose authors are still in academia, at a Western
university first (the US, Canada, Europe west of Russia, Japan, Australia and New Zealand: TARGET_COUNTRIES).
For each DOI, OpenAlex's work record gives its authors (disambiguated author ids); each author's record gives the
years they published in (counts_by_year) and their last known institutions (with ROR type and country); an
author with an ORCID also has ORCID's employment list, whose entries with no end date are current jobs. An author is:
  target    active (a work in ACTIVE_SINCE or later, or a current ORCID job) and at an academic institution
            (OpenAlex type 'education', or a current ORCID job whose name looks academic) in TARGET_COUNTRIES
  academic  active and at an academic institution elsewhere
  known     has an OpenAlex record but is neither (stopped publishing, or not at a university)
  unknown   no record, or a record with no institution and recent works (can't tell)
A DOI takes its best author: rank TARGET (0) if any author is target, ACADEMIC (1) if any is academic, UNKNOWN
(2) if any is unknown or the DOI has no OpenAlex record, OTHER (3) when every author is known and neither. A
pair takes the rank of its later (copying) paper; with the order unknown, the better of the two sides.

Caveats: OpenAlex merges some same-name people into one author (a common name can look active when it isn't;
the ORCID check helps where there is one), and ~45% of authorships carry no institution at all. Both make
UNKNOWN common, and it ranks above OTHER on purpose: no data is not evidence against.

Cached in gi.sqlite3 (oa_works, oa_authorships, oa_authors, orcid_employments); nothing is refetched once
stored. Each row also keeps the whole record it came from (`raw`: raw affiliation strings, institution ids and
ROR ids, an author's affiliation history with years, citation counts, ORCID's past employments), beyond the few
fields the ranking reads, so later targeting can use it without refetching. OpenAlex calls are filter calls (1
per 50 DOIs / 50 authors), so the free daily budget (10,000) covers tens of thousands of DOIs; --max-calls caps a run, and a 429 stops OpenAlex fetching for the run (the rest stay
unknown and are fetched next time). The key comes from $OPENALEX_API_KEY only.

Usage:
  gi_affiliations.py fetch [--max-calls 3000] [--no-orcid]   (every full-text-checked pair's DOIs)
  gi_affiliations.py leads [--sets tier2 band4 rest4] [--max-calls 400000] [--orcid] [--rescore]
      (the leads download batches draw from -- LEAD_SETS, ~1.08M pairs -- in lead_rank order, into
      pair_affiliation; resumable: already scored leads are skipped. ORCID off by default: a request per author
      is days at this size. Past the free 10,000 calls a day, OpenAlex draws on the prepaid balance)
  gi_affiliations.py backfill [--max-calls 400000] [--orcid]  (refetch rows cached before `raw` was kept)
  gi_affiliations.py show GI-12 [GI-40 ...]                  (each side's authors and why they rank as they do)
  gi_affiliations.py summary                                 (unreviewed result pages by rank)
  gi_affiliations.py raw-strings [--all]                     (oa_authorships.raw_university, offline: see below)
  gi_affiliations.py titles [--max-calls 1000] [--workers 4] [--limit N]   (no-DOI papers: see below)
  gi_affiliations.py coverage                                (how many leads' papers have a university, offline)
  gi_affiliations.py checks [GI-NN ...]                      (sync the agent's author checks, then list them)
  gi_affiliations.py check GI-NN "Author" VERDICT [--university U] [--now-at X --now-country CC] [--basis ...]
                                                             (record your own check of one author)

Author checks (author_checks): the cache says who an author probably is; reading a case can establish otherwise
(the Western university is an OpenAlex merge, the author moved, the byline is somewhere else entirely). A check
is per copying paper and author (optionally one of the author's universities), by the case agent or by you, and
it overrides the cache for that paper: western_universities() is the one rule for who is Western, and
doi_scores() applies it, so every rank -- the review tool's --western-only and order, gi_western_csv.py, the
paper-mill rule -- agrees. The agent can't write gi.sqlite3: it writes data/dupe_publisher/GI-NN/
author_checks.json, which sync_agent_checks() loads (the review tool, gi_prep_batch.py and gi_western_csv.py
run it); `check` records yours, which win over the agent's.

raw_university: ~9% of the leads' later papers print an affiliation OpenAlex never matched to an institution
(raw_affiliation_strings only). For an authorship with no institution typed 'education', it holds the first raw
string naming a university or degree-granting college (UNIVERSITY_NAME: stricter than ACADEMIC_NAME, which takes
any "Institut"/"Academy" and so research institutes and companies), '' when none does, NULL when not yet checked.
Filled as authorships are stored, and for rows stored before by `raw-strings`. It says where the paper was written,
not where the author is now, so the ranking does not read it.

titles: ~300K scored leads' ranked (later) side is a 'gi:' document, with a title (often text-extracted) and no
DOI, so OpenAlex was never asked about it. `titles` looks each one up with OpenAlex title search
(clean_title(): mastheads, doubled titles and "Title:" prefixes off) and accepts the best of the top 5 only with
an author surname in common AND a close title (similarity >= TITLE_MATCH, or OpenAlex's title, 4+ words,
inside ours). A match's authorships are stored under the gi: key itself (oa_works / oa_authorships), so doi_scores()
and everything downstream read it like any DOI; oa_title_matches keeps what matched (and the work's DOI, when it
has one). The leads touched are then rescored. Spot-check (PILOT_FINDINGS.md, 2026-10-26): 30 of 100 found, none
wrong at this rule; ~11 of 100 carry a university. One OpenAlex call per title, and a search call costs 10x a
filter call: 10 credits, $0.001, so the free 10,000 credits a day are 1,000 searches -- the default --max-calls, so
a run past it is always asked for. Documents already in oa_title_matches are never searched again. The 2026-10-26/27
runs did the best-ranked 160K (36.4K matched, ~25%; ~$155) and left ~141K, lower-ranked, unsearched.

coverage: for the scored leads (pair_affiliation) and the full-text-checked pairs, which papers have a university:
on the byline, only in a raw affiliation string, only as an author's last known institution, or none.
gi_review_cli.py --order affiliation / --western-only and gi_verify.py select --order affiliation use it.
"""
import argparse
import html
import json
import logging
import os
import re
import sqlite3
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from difflib import SequenceMatcher
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import retrieve_papers as rp  # noqa: E402

import gi_db  # noqa: E402

DDL = """
create table if not exists oa_works (doi text primary key, found integer, fetched_at text);
create table if not exists oa_authorships (   -- one row per author of a work, in byline order
    doi text, position integer, author_id text, name text,
    institutions text,          -- json [{name, country, type, id, ror}] as printed on that paper
    raw text,                   -- json: OpenAlex's whole authorship (raw affiliation strings, lineage, ...)
    raw_university text,        -- a raw affiliation string naming a university, when no institution is one ('' none)
    primary key (doi, position));
create index if not exists idx_oa_authorships_author on oa_authorships(author_id);
create table if not exists oa_authors (
    author_id text primary key, name text, orcid text, works_count integer,
    last_year integer,          -- latest year with a work (counts_by_year: the last ~10 years only)
    institutions text,          -- json [{name, country, type, id, ror}]: last_known_institutions
    fetched_at text,
    raw text);                  -- json: the whole author record as fetched (AUTHOR_FIELDS: affiliation history
                                --   with years, citation counts, name variants, ...)
create table if not exists pair_affiliation (   -- `leads`: a lead's rank, from the cache above
    pair_id integer primary key, pair_lo text, pair_hi text, tier integer, lead_rank integer,
    rank integer,               -- TARGET 0 / ACADEMIC 1 / UNKNOWN 2 / OTHER 3
    side text,                  -- 'a' / 'b': the side the rank is from (the later paper, or the better side)
    scored_at text);
create table if not exists oa_title_matches (   -- `titles`: an OpenAlex work found for a no-DOI document
    key text primary key,       -- the 'gi:' key, as in leads.doi_a / doi_b
    query text, n_results integer,
    matched integer,            -- 1: accepted (its authorships are in oa_authorships under `key`), 0: not
    oa_id text, oa_doi text, oa_title text, similarity real, fetched_at text);
create table if not exists author_checks (   -- what a check of a case established about a copying paper's
                                            --   author: corrections on top of the cache above, never rebuilt
    doi text not null,          -- the copying (later) paper, lower case; both papers' when the order is unknown
    author text not null,       -- as printed (matched to oa_authorships by name: same_name())
    university text not null default '',   -- '' the author as a whole, or one university the cache lists
    verdict text not null,      -- CHECK_VERDICTS
    now_at text, now_country text, basis text,
    case_name text,             -- GI-NN it was checked for
    checked_by text not null,   -- 'agent' (synced from the case folder's author_checks.json) or 'you'
    checked_at text,
    primary key (doi, author, university, checked_by));
create table if not exists orcid_employments (
    orcid text primary key,
    current text,               -- json [{name, country}]: employments with no end date
    fetched_at text,
    raw text);                  -- json: every employment, past ones too (orcid_all)
"""

# columns added after the tables first held data (`backfill` fills them in for rows fetched before)
MIGRATIONS = {"oa_authorships": ["raw", "raw_university"], "oa_authors": ["raw"], "orcid_employments": ["raw"]}

TARGET, ACADEMIC, UNKNOWN, OTHER = 0, 1, 2, 3
LABELS = {TARGET: "Western academic", ACADEMIC: "academic elsewhere", UNKNOWN: "unknown",
          OTHER: "not active in academia"}

# "Western": the US, Canada, Japan, Australia, New Zealand, and Europe west of Russia: Russia itself, Turkey and
# the Caucasus are left out, Belarus, Ukraine and Moldova are in. ISO 3166-1 alpha-2, as OpenAlex and ORCID give them (XK: Kosovo).
EUROPE = frozenset("""AD AL AT BA BE BG BY CH CY CZ DE DK EE ES FI FO FR GB GI GR HR HU IE IM IS IT LI LT LU LV
                      MC MD ME MK MT NL NO PL PT RO RS SE SI SK SM UA VA XK""".split())
TARGET_COUNTRIES = EUROPE | {"US", "CA", "JP", "AU", "NZ"}
ACADEMIC_TYPES = frozenset({"education"})       # OpenAlex / ROR institution types
ACTIVE_SINCE = date.today().year - 2             # a work in this year or later is "still publishing"
# An ORCID employer has no type: a current job counts as academic when its name looks like a university's
ACADEMIC_NAME = re.compile(r"univ|college|hochschule|polytechn|politecnic|école|ecole|escuela|institut|"
                           r"academ|faculty|school of|universidad|università|universit|uniwersytet|egyetem|"
                           r"yliopisto|högskola|hogskole|eth zurich|epfl|\bkth\b|\bmit\b", re.I)
# a teaching post, from an ORCID job's role title (English, German, Dutch/Nordic, Romance spellings); an
# emeritus / retired / former one is no longer working
PROFESSOR_ROLE = re.compile(r"\bprof|lecturer|\breader\b|dozent|docent|catedr|ma[iî]tre de conf", re.I)
NOT_WORKING = re.compile(r"emerit|retired|former|honorary|visiting", re.I)

# Author checks (author_checks): what reading a case established about one of the copying paper's authors, which
# overrides the cache for that paper. A row names one university the cache lists, or none (the author as a whole);
# the more specific row wins, and yours over the agent's.
CHECK_VERDICTS = {
    "confirmed": "the author, at a Western university now (now_at / now_country when not the listed one)",
    "byline": "there on the article; where they are now unknown",
    "moved": "the author, now at now_at, now_country",
    "untraced": "nothing established either way",
    "elsewhere": "the author is at another, non-Western institution: the listed one is an OpenAlex merge",
    "name only": "a namesake at the listed university, nothing linking them to the author",
    "on earlier paper": "the order reads the other way: a source author, not a copying one",
    "different person": "the listed record is someone else",
    "not on byline": "every byline institution is outside TARGET_COUNTRIES, nothing links the author to the listed one",
}
NOT_WESTERN = ("elsewhere", "name only", "on earlier paper", "different person", "not on byline")
# the status an author takes when checks leave them no Western university
DROPPED_STATUS = {"elsewhere": "academic", "not on byline": "academic", "moved": "academic"}
ORCID_SRC, OPENALEX_SRC, CHECK_SRC = "ORCID current job", "OpenAlex last known", "author check"
CHECKS_FILE = "author_checks.json"     # the case agent's hand-off, in data/dupe_publisher/GI-NN/
# a university or degree-granting college in a raw affiliation string (raw_university). Checked by hand on samples
# of the unmatched strings: research institutes, academies of sciences, learned colleges ("College of Physicians")
# and street names ("College St") stay out; Indian engineering/pharmacy institutes and a professor's or student's
# title come in.
UNIVERSITY_NAME = re.compile(
    r"univ|universit|universidad|uniwersytet|egyetem|yliopisto|högskola|hogskol|hochschule|polytechn|politecnic|"
    r"politécnic|escuela|\bcolleg(e|io)\b(?! (st|street|rd|road|ave|avenue)\b)(?! of (physicians|surgeons|"
    r"general practitioners|american pathologists|cardiology|obstetricians|psychiatrists|anaesthetists|"
    r"radiologists)\b)|\bfaculty\b|facult[ée] de|fakult|medical school|graduate school|"
    r"\bschool of (medicine|engineering|dentistry|pharmacy|law|nursing|public health|business|management|economics|"
    r"education|sciences?|computing|computer|informatics|arts|social|graduate|medical|veterinary|mathematics|physics|"
    r"chemistry|biological|life|natural|electrical|mechanical|civil|architecture)|"
    r"institute of (technology|higher education|engineering|pharmac|medical sciences|management|science and tech)|"
    r"technological institute|\b[ée]cole (normale|polytechnique|centrale|des mines|nationale sup|sup[ée]rieure|"
    r"pratique des hautes)|\b(eth|epfl|kth|mit|ucla|ucl|lse|ntnu|dtu|kaist|iit|nit)\b|"
    r"\b(assistant |associate )?professor\b|\blecturer\b|research scholar|\bph\.? ?d\.? (student|candidate)", re.I)

AUTHORS_API = "https://api.openalex.org/authors"
ORCID_API = "https://pub.orcid.org/v3.0/{}/employments"
# everything an author record has on who they are and where they've been; `raw` keeps all of it
AUTHOR_FIELDS = ("id,display_name,display_name_alternatives,orcid,works_count,cited_by_count,summary_stats,"
                 "counts_by_year,affiliations,last_known_institutions")
BATCH = rp.OPENALEX_BATCH_SIZE
CHUNK = 5000      # ids per SQL "in (...)" lookup: SQLite allows 32,766 variables in a query
log = logging.getLogger("gi_affiliations")


def ensure_tables(db):
    db.executescript(DDL)
    for table, cols in MIGRATIONS.items():
        have = {r[1] for r in db.execute(f"pragma table_info({table})")}
        for c in cols:
            if c not in have:
                db.execute(f"alter table {table} add column {c} text")
    db.commit()


def _now():
    return f"{datetime.now():%Y-%m-%d %H:%M}"


def _short(openalex_id):
    return (openalex_id or "").rsplit("/", 1)[-1] or None


def _insts(raw):
    return [{"name": i.get("display_name"), "country": i.get("country_code"), "type": i.get("type"),
             "id": _short(i.get("id")), "ror": _short(i.get("ror"))}
            for i in raw or [] if i.get("display_name") or i.get("country_code")]


def raw_university(institutions, raw_strings):
    """raw_university for one authorship: '' when an institution is typed 'education' or no raw string names a
    university, else the first one that does."""
    if any(i.get("type") in ACADEMIC_TYPES for i in institutions):
        return ""
    return next((s for s in raw_strings or [] if s and UNIVERSITY_NAME.search(s)), "")


# `titles`: accepting an OpenAlex title-search hit for a no-DOI document (module docstring)
TITLE_MATCH = 0.82          # retrieve_papers.py's Crossref title bar
TITLE_RESULTS = 5
MASTHEAD = re.compile(r"^(title|titre)\s*:\s*|^.*\bcc[ -]by(-[a-z]{2})*\b\s*|"
                      r"^.*\bauthors and editors from top 500 universities\s*\d*\s*|"
                      r"^(dissertation|thesis|research article|original article|review article)\s*:?\s+", re.I)
TITLE_TAIL = re.compile(r"\s*(submitted by|a dissertation|a thesis)\b.*$|[\s*\d†‡]+$", re.I)


def clean_title(title):
    """A text-extracted title without the commonest junk: masthead or licence text before it, a "Title:" prefix,
    the title printed twice at the end ("X X", "X 23 23 X", "Author X X"), and footnote marks or a "Submitted by"
    tail after it."""
    t = html.unescape(title or "").strip()
    t = MASTHEAD.sub("", t, count=1)
    words = t.split()
    low = [w.lower() for w in words]
    # the title printed twice: its last L words (L >= 3) also just before them, maybe with a page number between
    n = len(low)
    cut = next((n - L - g for L in range(n // 2, 2, -1) for g in range(3) if 2 * L + g <= n
                and low[n - L:] == low[n - 2 * L - g:n - L - g]), n)
    words = words[:cut]
    return TITLE_TAIL.sub("", " ".join(words)).strip()


def title_query(title):
    """clean_title() as OpenAlex filter text: punctuation (',' '|' ':' break a filter) to spaces."""
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s-]|_", " ", clean_title(title))).strip()[:250]


def _surnames(names):
    return {w.lower() for n in names for w in re.findall(r"[^\W\d_]{3,}", n or "")}


def best_title_match(title, authors, results):
    """(work, similarity, accepted) for the best of OpenAlex's title-search results, or (None, 0, False)."""
    t, mine = clean_title(title).lower().rstrip("."), _surnames(authors)
    best = (None, 0.0, False)
    for w in results:
        ot = (w.get("display_name") or "").lower().rstrip(".")
        sim = SequenceMatcher(None, t, ot).ratio()
        # OpenAlex's title inside ours (junk around ours); not ours inside a longer one: a short generic title
        # ("Mouth Dissolving Tablet: An Overview") sits inside many
        inside = len(ot.split()) >= 4 and ot in t
        theirs = _surnames((a.get("author") or {}).get("display_name") for a in w.get("authorships") or [])
        ok = bool(mine & theirs) and (sim >= TITLE_MATCH or inside)
        if (ok, sim) > (best[2], best[1]):
            best = (w, sim, ok)
    return best


def _json(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def queryable(doi):
    """A real DOI OpenAlex's doi filter can take ('gi:' keys have none; ',' and '|' would break the filter)."""
    d = (doi or "").lower()
    return d.startswith("10.") and not any(c in d for c in ",|")


class Fetcher:
    """OpenAlex batches under a call budget, and ORCID one id at a time. A 429 (or the budget running out)
    stops OpenAlex fetching for the rest of the run; what's left stays unfetched, so ranks as unknown. A batch
    OpenAlex rejects (HTTP 400: one malformed DOI spoils all 50) is split in halves until the bad DOI is alone,
    and that one is recorded as not found."""

    def __init__(self, db, max_calls=3000, orcid=True, session=None):
        self.db, self.max_calls, self.orcid = db, max_calls, orcid
        self.session = session or requests.Session()
        self.orcid_session = requests.Session()
        self.orcid_session.headers["Accept"] = "application/json"   # ORCID answers XML otherwise
        self.limiter = rp.RateLimiter(0.11)
        self.calls, self.stopped, self.status = 0, None, None
        ensure_tables(db)

    def _openalex(self, url, filt, select):
        self.status = None
        if self.stopped:
            return None
        if self.calls >= self.max_calls:
            self.stopped = f"--max-calls {self.max_calls} reached"
            return None
        params = {"filter": filt, "per-page": BATCH, "select": select}
        key = os.environ.get(rp.OPENALEX_API_KEY_ENV_VAR)
        if key:
            params["api_key"] = key
        self.calls += 1
        try:
            resp = rp.http_get(self.session, url, params, rate_limiter=self.limiter, max_retries=0, timeout=60,
                               logger=log)
        except rp.RateLimited:
            self.stopped = "OpenAlex rate limit (429)"
            return None
        except rp.RetrievalError as exc:
            log.warning("OpenAlex request failed: %s", exc)
            return None
        self.status = resp.status_code
        if resp.status_code == 429:
            self.stopped = "OpenAlex rate limit (429)"
            return None
        if resp.status_code != 200:
            log.warning("OpenAlex HTTP %d (%d ids)", resp.status_code, filt.count("|") + 1)
            return None
        return resp.json().get("results", [])

    def _store_works(self, batch, got):
        _retry_locked(self.db, self._write_works, batch, got)

    def _write_works(self, batch, got):
        now = _now()
        for d in batch:
            self.db.execute("insert or replace into oa_works values (?, ?, ?)", (d, int(d in got), now))
            self.db.execute("delete from oa_authorships where doi = ?", (d,))
            _insert_authorships(self.db, d, got.get(d, []))
        self.db.commit()

    def _works_batch(self, batch):
        res = self._openalex(rp.OPENALEX_API, "doi:" + "|".join(batch), "doi,authorships")
        if res is None:
            if self.status == 400:
                if len(batch) == 1:
                    log.warning("OpenAlex rejects DOI %r: recorded as not found", batch[0])
                    self._store_works(batch, {})
                else:
                    self._works_batch(batch[:len(batch) // 2])
                    self._works_batch(batch[len(batch) // 2:])
            return            # otherwise a failed batch: left unfetched, retried next run
        got = {}
        for w in res:
            d = (rp.normalize_doi(w.get("doi")) or "").lower()
            if d:
                got[d] = w.get("authorships") or []
        self._store_works(batch, got)

    def works(self, dois):
        """dois: lowercased, at most CHUNK of them."""
        have = {r[0] for r in self.db.execute(f"select doi from oa_works where doi in ({_qs(dois)})", dois)}
        need = sorted({d for d in dois if queryable(d)} - have)
        for i in range(0, len(need), BATCH):
            self._works_batch(need[i:i + BATCH])
            if self.stopped:
                break
        return len(need)

    def _authors_batch(self, batch):
        res = self._openalex(AUTHORS_API, "openalex:" + "|".join(batch), AUTHOR_FIELDS)
        if res is None:
            if self.status == 400 and len(batch) > 1:
                self._authors_batch(batch[:len(batch) // 2])
                self._authors_batch(batch[len(batch) // 2:])
            return
        _retry_locked(self.db, self._write_authors, res)

    def _write_authors(self, res):
        now = _now()
        for a in res:
            years = [c["year"] for c in a.get("counts_by_year") or [] if c.get("works_count")]
            self.db.execute("insert or replace into oa_authors values (?, ?, ?, ?, ?, ?, ?, ?)", (
                _short(a.get("id")), a.get("display_name"), _short(a.get("orcid")), a.get("works_count"),
                max(years) if years else None,
                json.dumps(_insts(a.get("last_known_institutions")), ensure_ascii=False), now, _json(a)))
        self.db.commit()

    def authors(self, dois):
        rows = self.db.execute(f"""select distinct author_id from oa_authorships
                                   where author_id is not null and doi in ({_qs(dois)})
                                   and author_id not in (select author_id from oa_authors)""", dois).fetchall()
        need = sorted(r[0] for r in rows)
        for i in range(0, len(need), BATCH):
            self._authors_batch(need[i:i + BATCH])
            if self.stopped:
                break
        return len(need)

    def orcids(self, dois):
        """ORCID jobs for every author of these DOIs with an ORCID: current ones for the rank, and the role titles
        (professor_job) even for authors OpenAlex alone already ranks target."""
        if not self.orcid:
            return 0
        rows = self.db.execute(f"""select distinct au.* from oa_authorships s join oa_authors au using (author_id)
                                   where s.doi in ({_qs(dois)}) and au.orcid is not null
                                   and au.orcid not in (select orcid from orcid_employments)""", dois).fetchall()
        need = [r["orcid"] for r in rows]
        self.fetch_orcids(need)
        return len(need)

    def fetch_orcids(self, need):
        limiter = rp.RateLimiter(0.1)
        for n, orcid in enumerate(need, 1):
            try:
                resp = rp.http_get(self.orcid_session, ORCID_API.format(orcid), None, rate_limiter=limiter,
                                   max_retries=2, timeout=30, logger=log)
            except rp.RetrievalError as exc:
                log.warning("ORCID %s: %s", orcid, exc)
                continue
            if resp.status_code not in (200, 404):
                continue
            body = resp.json() if resp.status_code == 200 else {}
            self.db.execute("insert or replace into orcid_employments values (?, ?, ?, ?)",
                            (orcid, json.dumps(orcid_current(body), ensure_ascii=False), _now(),
                             _json(orcid_all(body))))
            if n % 50 == 0:
                self.db.commit()
                log.info("ORCID %d/%d", n, len(need))
        self.db.commit()

    def backfill(self, orcid=False):
        """Refetch rows stored before `raw` existed, so every cached work and author keeps the whole record:
        works first, then authors, then (with orcid) ORCID employment histories. Resumable, under the budget."""
        got = {"works": 0}
        works = [r[0] for r in self.db.execute(
            "select distinct doi from oa_authorships where raw is null and doi is not null")]
        log.info("works without the whole record: %d", len(works))
        for i in range(0, len(works), CHUNK):
            chunk = [d for d in works[i:i + CHUNK] if queryable(d)]
            for j in range(0, len(chunk), BATCH):
                self._works_batch(chunk[j:j + BATCH])
                if self.stopped:
                    break
            got["works"] += len(chunk)
            log.info("works %d/%d (%d calls)", min(i + CHUNK, len(works)), len(works), self.calls)
            if self.stopped:
                return got
        authors = [r[0] for r in self.db.execute("select author_id from oa_authors where raw is null")]
        log.info("authors without the whole record: %d", len(authors))
        for i in range(0, len(authors), BATCH):
            self._authors_batch(authors[i:i + BATCH])
            if self.stopped:
                return got
            if (i // BATCH) % 200 == 0:
                log.info("authors %d/%d (%d calls)", i + BATCH, len(authors), self.calls)
        got["authors"] = len(authors)
        if orcid:
            need = [r[0] for r in self.db.execute("select orcid from orcid_employments where raw is null")]
            log.info("ORCID records without the history: %d", len(need))
            self.fetch_orcids(need)
            got["orcid"] = len(need)
        return got

    def ensure(self, dois):
        """Fetch whatever these DOIs still lack, CHUNK at a time; returns a one-line report."""
        dois = sorted({d.lower() for d in dois if d})
        w = a = o = 0
        for i in range(0, len(dois), CHUNK):
            chunk = dois[i:i + CHUNK]
            w += self.works(chunk)
            a += self.authors(chunk)
            o += self.orcids(chunk)
            if self.stopped:
                break
        msg = f"affiliations: fetched {w} works, {a} authors, {o} ORCID records ({self.calls} OpenAlex calls)"
        return msg + (f"; stopped early: {self.stopped}" if self.stopped else "")


def _insert_authorships(db, key, authorships):
    """oa_authorships rows for one work (key: its DOI, or the gi: key `titles` matched it to)."""
    rows = []
    for n, a in enumerate(authorships):
        insts = _insts(a.get("institutions"))
        rows.append((key, n, _short((a.get("author") or {}).get("id")), (a.get("author") or {}).get("display_name")
                     or a.get("raw_author_name"), json.dumps(insts, ensure_ascii=False), _json(a),
                     raw_university(insts, a.get("raw_affiliation_strings"))))
    db.executemany("insert into oa_authorships (doi, position, author_id, name, institutions, raw, raw_university) "
                   "values (?, ?, ?, ?, ?, ?, ?)", rows)


def _qs(items):
    return ",".join("?" * len(items)) or "null"


def orcid_current(employments):
    """[{name, country}] of the employments with no end date, from ORCID's /employments JSON."""
    out = []
    for g in employments.get("affiliation-group") or []:
        for s in g.get("summaries") or []:
            e = s.get("employment-summary") or {}
            if e.get("end-date") is None and e.get("organization"):
                org = e["organization"]
                out.append({"name": org.get("name"), "country": (org.get("address") or {}).get("country")})
    return out


def orcid_all(employments):
    """Every employment in ORCID's /employments JSON, past ones too: [{name, country, city, department, role,
    start, end, org_id}] (start/end as 'YYYY[-MM]', end None for a current job)."""
    def when(d):
        d = d or {}
        parts = [(d.get(k) or {}).get("value") for k in ("year", "month")]
        return "-".join(x for x in parts if x) or None
    out = []
    for g in employments.get("affiliation-group") or []:
        for s in g.get("summaries") or []:
            e = s.get("employment-summary") or {}
            org = e.get("organization") or {}
            addr = org.get("address") or {}
            dis = org.get("disambiguated-organization") or {}
            out.append({"name": org.get("name"), "country": addr.get("country"), "city": addr.get("city"),
                        "department": e.get("department-name"), "role": e.get("role-title"),
                        "start": when(e.get("start-date")), "end": when(e.get("end-date")),
                        "org_id": " ".join(x for x in (dis.get("disambiguation-source"),
                                                       dis.get("disambiguated-organization-identifier")) if x)
                        or None})
    return out


def professor_job(jobs):
    """The first current ORCID job (orcid_all) that is a working professor/lecturer post in TARGET_COUNTRIES,
    or None."""
    for j in jobs or []:
        role = j.get("role") or ""
        if (j.get("end") is None and PROFESSOR_ROLE.search(role) and not NOT_WORKING.search(role)
                and (j.get("country") or "").upper() in TARGET_COUNTRIES):
            return j
    return None


def doi_professors(db, dois):
    """{doi (lower): [(name, 'role, institution, country')]}: the DOI's authors whose ORCID lists a current
    professor/lecturer post at a Western institution (professor_job). Cache only; ORCID records are
    fetched by `fetch` (case DOIs) and `backfill --orcid`, so leads without them simply have none."""
    ensure_tables(db)
    dois = sorted({(d or "").lower() for d in dois if d})
    out = {}
    for i in range(0, len(dois), CHUNK):
        chunk = dois[i:i + CHUNK]
        for d, name, raw in db.execute(f"""select s.doi, coalesce(s.name, au.name), o.raw
                                           from oa_authorships s join oa_authors au using (author_id)
                                           join orcid_employments o on o.orcid = au.orcid
                                           where o.raw is not null and s.doi in ({_qs(chunk)})
                                           order by s.doi, s.position""", chunk):
            j = professor_job(json.loads(raw))
            if j:
                out.setdefault(d, []).append((name or "?", f"{j['role'].strip()}, {j.get('name') or '?'}, "
                                                          f"{j.get('country') or '?'}"))
    return out


def pair_professors(profs, doi_a, doi_b, earlier):
    """The later paper's Western professors (both papers' when the order is unknown)."""
    get = lambda d: profs.get((d or "").lower(), [])
    if earlier == "a":
        return get(doi_b)
    if earlier == "b":
        return get(doi_a)
    return get(doi_a) + get(doi_b)


def author_status(author, current_jobs):
    """(status, reason) for an oa_authors row; current_jobs: its ORCID current employments, or None when there
    is no ORCID record. status: 'target', 'academic', 'known', 'unknown' (module docstring)."""
    insts = json.loads(author["institutions"] or "[]")
    jobs = current_jobs or []
    active = (author["last_year"] or 0) >= ACTIVE_SINCE or bool(jobs)
    academic = [i for i in insts if i.get("type") in ACADEMIC_TYPES]
    academic += [{**j, "type": "orcid"} for j in jobs if ACADEMIC_NAME.search(j.get("name") or "")]
    year = f"last published {author['last_year']}" if author["last_year"] else "no works in the last 10 years"
    if active and academic:
        where = [i for i in academic if (i.get("country") or "").upper() in TARGET_COUNTRIES]
        pick = (where or academic)[0]
        why = f"{pick['name']}, {pick.get('country') or '?'}" + (" (ORCID, current)" if pick["type"] == "orcid"
                                                                  else "") + f"; {year}"
        return ("target" if where else "academic"), why
    if not active:
        return "known", year
    if not insts and not jobs:
        return "unknown", f"no institution on record; {year}"
    names = ", ".join(i["name"] for i in (insts or jobs) if i.get("name"))
    return "known", f"{names} (not typed a university by OpenAlex/ROR); {year}"


STATUS_RANK = {"target": TARGET, "academic": ACADEMIC, "unknown": UNKNOWN, "known": OTHER}


def name_key(name):
    """A name's words, lower case, accents off, "Last, First" flipped: 'Rahérison, Chantal' -> ['chantal', 'raherison']."""
    import unicodedata
    s = "".join(ch for ch in unicodedata.normalize("NFKD", name or "") if not unicodedata.combining(ch)).lower()
    if "," in s:
        last, _, first = s.partition(",")
        s = f"{first} {last}"
    return re.findall(r"[a-z]+", s)


def same_name(a, b, loose=True):
    """The same words; loose: or the same surname and first initial ('M. V. Lapresa-Alcalde')."""
    ka, kb = name_key(a), name_key(b)
    if not ka or not kb:
        return False
    return ka == kb or (loose and ka[-1] == kb[-1] and ka[0][0] == kb[0][0])


def assign_checks(checks, names):
    """{index into names: [checks]}: each check goes to the author of that name -- exact matches, else loose ones
    (same_name()). OpenAlex sometimes lists one person twice on a paper, so every match takes it as long as the
    matches are all one name; a check that matches no one, or two different names loosely, is left out."""
    out = {}
    for c in checks:
        hits = [i for i, n in enumerate(names) if same_name(c["author"], n, loose=False)]
        if not hits:
            hits = [i for i, n in enumerate(names) if same_name(c["author"], n)]
        if len({tuple(name_key(names[i])) for i in hits}) == 1:
            for i in hits:
                out.setdefault(i, []).append(c)
    return out


def pick_check(checks, university):
    """The check that applies to one university: the one naming it, else the author-wide one; yours first. An
    'untraced' check (nothing established) gives way to any other verdict, e.g. byline_checks()' author-wide one."""
    for traced in (True, False):
        for want in (university, ""):
            rows = [c for c in checks if (c["university"] or "") == want and (c["verdict"] != "untraced") == traced]
            if rows:
                return min(rows, key=lambda c: c["checked_by"] != "you")
    return None


def check_counts(check):
    """Whether a university still counts as Western under its check (None: no check, it does)."""
    if check is None:
        return True
    if check["verdict"] in NOT_WESTERN:
        return False
    if check["verdict"] == "moved":
        return (check["now_country"] or "").upper() in TARGET_COUNTRIES
    return True


def western_universities(author, jobs, checks=()):
    """[(university, country, source, check, counts)] for one author: each Western university the cache gives
    them (an active academic: author_status() 'target'; OpenAlex last known institutions typed education, and
    current ORCID jobs with an academic name; one from both sources is "OpenAlex last known + ORCID current
    job"), with the check that applies (pick_check()) and whether it still counts (check_counts()). When none
    counts and a check confirms the author at a Western university (confirmed / moved with now_country in
    TARGET_COUNTRIES), that one is added. This is the one rule for who is Western: doi_scores() (so every rank,
    the review tool's --western-only and its order) and gi_western_csv.py both use it."""
    unis = {}
    if author_status(author, jobs)[0] == "target":
        insts = [(i, OPENALEX_SRC) for i in json.loads(author["institutions"] or "[]")
                 if i.get("type") in ACADEMIC_TYPES]
        insts += [(j, ORCID_SRC) for j in jobs or [] if ACADEMIC_NAME.search(j.get("name") or "")]
        for i, src in insts:
            if (i.get("country") or "").upper() not in TARGET_COUNTRIES:
                continue
            if i["name"] not in unis:
                unis[i["name"]] = [i.get("country"), src]
            elif src not in unis[i["name"]][1]:
                unis[i["name"]][1] += " + " + src
    out = []
    for name, (country, src) in unis.items():
        c = pick_check(checks, name)
        out.append((name, country, src, c, check_counts(c)))
    if not any(u[4] for u in out):
        for c in sorted(checks, key=lambda c: c["checked_by"] != "you"):
            country = (c["now_country"] or "").upper()
            if c["verdict"] in ("confirmed", "moved") and country in TARGET_COUNTRIES:
                out.append((c["now_at"] or c["university"] or "?", country, CHECK_SRC, c, True))
                break
    return out


def load_author_checks(db, dois, auto=True):
    """{doi (lower): [author_checks rows]}. auto: plus byline_checks() for every author none of those rows covers."""
    ensure_tables(db)
    dois = sorted({(d or "").lower() for d in dois if d})
    out = {}
    for i in range(0, len(dois), CHUNK):
        chunk = dois[i:i + CHUNK]
        for r in db.execute(f"select * from author_checks where doi in ({_qs(chunk)})", chunk):
            out.setdefault(r["doi"], []).append(r)
    if auto:
        for d, cs in byline_checks(db, dois, out).items():
            out.setdefault(d, []).extend(cs)
    return out


def org_key(name):
    return " ".join((name or "").lower().replace("\u2013", "-").split())


def orcid_history(db, orcid):
    """[(section, organisation, role, country, end)] from the cached ORCID record (employments, educations,
    ...), else the cached employments; None when neither is cached. end '' = current."""
    import gi_metadata
    has_records = db.execute("select 1 from sqlite_master where name = 'orcid_records'").fetchone()
    rec = db.execute("select raw from orcid_records where orcid = ?", (orcid,)).fetchone() if has_records else None
    if rec and rec[0]:
        return [(sec, org, role or "", (country or "").upper(), end or "") for sec, org, role, _, end, country in
                gi_metadata.orcid_affiliations(json.loads(rec[0]))]
    if rec:
        return []                                       # fetched: no public record
    emp = db.execute("select raw from orcid_employments where orcid = ?", (orcid,)).fetchone()
    if emp and emp[0]:
        return [("employments", e.get("name"), e.get("role") or "", (e.get("country") or "").upper(),
                 e.get("end") or "") for e in json.loads(emp[0])]
    return None


def moved_to_west(history, byline_orgs):
    """The current Western job (organisation, country) when an ORCID history lists one of the paper's byline
    institutions (a job or a degree) AND a current job in TARGET_COUNTRIES that isn't visiting / emeritus /
    honorary, at an academic-sounding organisation (ACADEMIC_NAME): the paper's author, since moved to the West. None otherwise. Matching the byline's country instead
    of the institution lets namesakes through: most Chinese-born Western academics list a Chinese degree."""
    if not history or not ({org_key(o) for o in byline_orgs} & {org_key(h[1]) for h in history}):
        return None
    return next(((org, c) for sec, org, role, c, end in history if sec == "employments" and not end
                 and c in TARGET_COUNTRIES and not NOT_WORKING.search(role) and ACADEMIC_NAME.search(org or "")),
                None)


def byline_checks(db, dois, checks=None):
    """{doi (lower): [check dicts, checked_by 'auto']} -- the automatic author check, for authors no author_checks
    row covers but 'untraced' (checks: load_author_checks(auto=False) for these DOIs). An author whose institutions on this
    paper (oa_authorships.institutions) all have a country, and none in TARGET_COUNTRIES, gets 'not on byline'
    (author-wide): their current Western university is a namesake merged in by OpenAlex, or a later move. A move
    is told apart by moved_to_west() and gets 'moved' with now_country instead. Measured against the case
    agent's checks (683): where this says 'not on byline' the agent found the author not Western 215 times in 234.
    An author with no institution on the paper gets 'name only' when no other author on it has a Western one:
    the Western university comes from OpenAlex matching the name alone. Measured the same way: 99 of 99 such
    authors the agent checked were not Western (84 on papers with no institutions at all, 15 with only
    non-Western ones), while 7 of the 11 with a Western co-author were Western -- those are left alone."""
    dois = sorted({(d or "").lower() for d in dois if d})
    if checks is None:
        checks = load_author_checks(db, dois, auto=False)
    rows = []
    for i in range(0, len(dois), CHUNK):
        chunk = dois[i:i + CHUNK]
        rows += db.execute(f"""select s.doi, s.position, coalesce(s.name, au.name) name, s.institutions, au.orcid
                               from oa_authorships s left join oa_authors au using (author_id)
                               where s.doi in ({_qs(chunk)}) order by s.doi, s.position""", chunk).fetchall()
    by_doi = {}
    for r in rows:
        by_doi.setdefault(r[0], []).append(r)
    out, histories = {}, {}
    for d, authors in by_doi.items():
        covered = assign_checks([c for c in checks.get(d, []) if c["verdict"] != "untraced"],
                                [a[2] or "" for a in authors])
        bylines = [json.loads(a[3] or "[]") for a in authors]
        countries_of = [{(x.get("country") or "").upper() for x in b} - {""} for b in bylines]
        for i, (_, _, name, _, orcid) in enumerate(authors):
            insts, countries = bylines[i], countries_of[i]
            if i in covered or not name or countries & TARGET_COUNTRIES:
                continue
            check = {"doi": d, "author": name, "university": "", "verdict": "not on byline", "now_at": None,
                     "now_country": None, "case_name": None, "checked_by": "auto", "checked_at": None,
                     "basis": "byline: " + "; ".join(dict.fromkeys(f"{x.get('name')} ({x.get('country')})"
                                                                   for x in insts))}
            if not countries:
                if any(c & TARGET_COUNTRIES for j, c in enumerate(countries_of)
                       if j != i and not same_name(authors[j][2] or "", name)):
                    continue
                check.update(verdict="name only", basis="no institution on the paper, none Western for a co-author")
            elif orcid:
                if orcid not in histories:
                    histories[orcid] = orcid_history(db, orcid)
                now = moved_to_west(histories[orcid], [x.get("name") for x in insts])
                if now:
                    check.update(verdict="moved", now_at=now[0], now_country=now[1],
                                 basis=check["basis"] + f"; ORCID lists it and a current job at {now[0]}")
            out.setdefault(d, []).append(check)
    return out


def checked_status(author, jobs, status, why, checks):
    """(status, reason) after an author's checks: 'target' when a university still counts (western_universities()),
    else, for an author the cache had as target, DROPPED_STATUS for the verdict ('known' by default)."""
    if not checks:
        return status, why
    unis = western_universities(author, jobs, checks)
    keep = [u for u in unis if u[4]]
    if keep:
        name, country, src, c, _ = keep[0]
        if status == "target" and src != CHECK_SRC:
            return status, why
        return "target", f"author check: {c['verdict']}, {name}, {country}" + (f" ({c['basis']})" if c["basis"] else "")
    if status != "target":
        return status, why
    c = next((u[3] for u in unis if u[3]), None) or checks[0]
    return (DROPPED_STATUS.get(c["verdict"], "known"),
            f"author check: {c['verdict']}" + (f", now {c['now_at']}" if c["now_at"] else "")
            + (f" ({c['basis']})" if c["basis"] else "") + f"; cache had {why}")


def western_academics(db, doi, checks=None):
    """[(name, last_year, [western_universities() tuples])] for each author of doi with any row (counting or not;
    callers filter on counts), in byline order. checks: load_author_checks() for doi, loaded when not given."""
    doi = (doi or "").lower()
    if checks is None:
        checks = load_author_checks(db, [doi]).get(doi, [])
    rows = db.execute("""select coalesce(s.name, au.name) name, au.*, o.current from oa_authorships s
                         join oa_authors au using (author_id) left join orcid_employments o on o.orcid = au.orcid
                         where s.doi = ? order by s.position""", (doi,)).fetchall()
    assigned = assign_checks(checks, [r["name"] for r in rows])
    out = []
    for i, a in enumerate(rows):
        jobs = json.loads(a["current"]) if a["current"] is not None else None
        unis = western_universities(a, jobs, assigned.get(i, []))
        if unis:
            out.append((a["name"], a["last_year"], unis))
    return out


def case_copying_dois(db, case):
    """(page row, [copying paper DOI(s), lower case]) for GI-NN: the later paper's, both with the order unknown."""
    import gi_write_pages
    n = int(case.upper().removeprefix("GI-"))
    f = db.execute("select * from fulltext where page_number = ?", (n,)).fetchone()
    if not f:
        return None, []
    earlier = gi_write_pages.earlier_side(f)
    sides = {"a": ["b"], "b": ["a"]}.get(earlier, ["a", "b"])
    return f, [(f[f"doi_{s}"] or "").lower() for s in sides if f[f"doi_{s}"]]


def check_doi(db, dois, author):
    """The copying DOI an author's check belongs under: the one whose byline has that name, else every one."""
    for loose in (False, True):
        hits = [d for d in dois if any(same_name(author, n, loose) for (n,) in db.execute(
            "select coalesce(s.name, au.name) from oa_authorships s left join oa_authors au using (author_id) "
            "where s.doi = ?", (d,)))]
        if hits:
            return hits
    return dois


def check_rows(db, case, entries):
    """({(doi, author, university): (verdict, now_at, now_country, basis)}, [problems]) for case's entries
    ([{author, university?, verdict, now_at?, now_country?, basis?}]), each under its copying DOI (check_doi())."""
    _, dois = case_copying_dois(db, case)
    if not dois:
        return {}, [f"{case}: no result page with a DOI"]
    rows, problems = {}, []
    for e in entries:
        if not isinstance(e, dict) or not (e.get("author") or "").strip():
            problems.append(f"{case}: an entry with no author: {e!r}")
            continue
        if e.get("verdict") not in CHECK_VERDICTS:
            problems.append(f"{case}: {e['author']}: unknown verdict {e.get('verdict')!r}")
            continue
        for d in check_doi(db, dois, e["author"]):
            rows[(d, e["author"].strip(), (e.get("university") or "").strip())] = (
                e["verdict"], e.get("now_at") or "", (e.get("now_country") or "").upper(), e.get("basis") or "")
    return rows, problems


def sync_agent_checks(db, report_dir=None):
    """Make author_checks' agent rows exactly what the case folders' author_checks.json files say (the case
    agent's hand-off: it can't write gi.sqlite3). A paper shared by two cases takes the first case's entry. Your
    rows are never touched. Writes only what changed, so it's cheap to run every time. Returns the problems."""
    import gi_case_findings
    ensure_tables(db)
    base = Path(report_dir or gi_case_findings.REPORT_DIR)
    want, problems = {}, []
    for path in sorted(base.glob(f"GI-*/{CHECKS_FILE}")):
        try:
            entries = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            problems.append(f"{path}: {exc}")
            continue
        if not isinstance(entries, list):
            problems.append(f"{path}: not a list")
            continue
        rows, probs = check_rows(db, path.parent.name, entries)
        problems += probs
        for k, v in rows.items():
            want.setdefault(k, (*v, path.parent.name))
    have = {tuple(r[:3]): tuple(r[3:]) for r in db.execute(
        "select doi, author, university, verdict, now_at, now_country, basis, case_name from author_checks "
        "where checked_by = 'agent'")}
    gone = [k for k in have if k not in want]
    new = [(*k, *v[:4], v[4], "agent", _now()) for k, v in want.items() if have.get(k) != v]
    if gone or new:
        db.executemany("delete from author_checks where doi = ? and author = ? and university = ? "
                       "and checked_by = 'agent'", gone)
        db.executemany("insert or replace into author_checks values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", new)
        db.commit()
    return problems


def case_checks(db, case):
    """author_checks rows for case's copying paper(s), whichever case they were recorded under."""
    ensure_tables(db)
    _, dois = case_copying_dois(db, case)
    return db.execute(f"select * from author_checks where doi in ({_qs(dois)}) order by author, university, "
                      f"checked_by", dois).fetchall() if dois else []


def doi_scores(db, dois):
    """{doi (lower): (rank, [(name, status, reason)])} for the given DOIs, from the cache, with the author checks
    applied (checked_status())."""
    ensure_tables(db)
    dois = sorted({(d or "").lower() for d in dois if d})
    out = {d: (UNKNOWN, []) for d in dois}
    if not dois:
        return out
    found, rows = {}, []
    for i in range(0, len(dois), CHUNK):
        chunk = dois[i:i + CHUNK]
        found.update(db.execute(f"select doi, found from oa_works where doi in ({_qs(chunk)})", chunk).fetchall())
        rows += db.execute(f"""select s.doi, s.position, s.name sname, au.* , o.current
                               from oa_authorships s left join oa_authors au using (author_id)
                               left join orcid_employments o on o.orcid = au.orcid
                               where s.doi in ({_qs(chunk)}) order by s.doi, s.position""", chunk).fetchall()
    checks = load_author_checks(db, dois)
    assigned = {}
    for d, cs in checks.items():
        names = [r["sname"] or r["name"] for r in rows if r["doi"] == d]
        positions = [r["position"] for r in rows if r["doi"] == d]
        assigned.update({(d, positions[i]): c for i, c in assign_checks(cs, names).items()})
    by_doi = {}
    for r in rows:
        if r["author_id"] is None:
            st, why = "unknown", "no OpenAlex author record"
        else:
            jobs = json.loads(r["current"]) if r["current"] is not None else None
            st, why = author_status(r, jobs)
            st, why = checked_status(r, jobs, st, why, assigned.get((r["doi"], r["position"]), []))
        by_doi.setdefault(r["doi"], []).append((r["sname"] or r["name"] or "?", st, why))
    for d in dois:
        authors = by_doi.get(d, [])
        if not found.get(d) or not authors:
            out[d] = (UNKNOWN, authors)
        else:
            out[d] = (min(STATUS_RANK[a[1]] for a in authors), authors)
    return out


# checks that take an author's listed university (or, author-wide, the author) away from them for doi_countries()
NOT_THEIRS = ("elsewhere", "name only", "different person", "not on byline")


def doi_countries(db, dois):
    """{doi (lower): {country code}} for the given DOIs: the countries of every institution on the paper's byline
    (oa_authorships.institutions), of each author's current academic institutions (OpenAlex last known typed
    education, ORCID current jobs with an academic name -- whether or not the author is still publishing), and of
    a confirmed / moved author check's now_country. A university an author check disowns (NOT_THEIRS) doesn't
    count; an author checked 'on earlier paper' (not a copying author) counts for nothing. Cache only; a DOI with
    no data maps to an empty set. Country codes are ISO 3166-1 alpha-2, upper case."""
    ensure_tables(db)
    dois = sorted({(d or "").lower() for d in dois if d})
    out = {d: set() for d in dois}
    rows = []
    for i in range(0, len(dois), CHUNK):
        chunk = dois[i:i + CHUNK]
        rows += db.execute(f"""select s.doi, s.position, coalesce(s.name, au.name) name,
                                      s.institutions byline, au.institutions, o.current
                               from oa_authorships s left join oa_authors au using (author_id)
                               left join orcid_employments o on o.orcid = au.orcid
                               where s.doi in ({_qs(chunk)}) order by s.doi, s.position""", chunk).fetchall()
    checks = load_author_checks(db, dois)
    by_doi = {}
    for r in rows:
        by_doi.setdefault(r["doi"], []).append(r)
    for d, authors in by_doi.items():
        assigned = assign_checks(checks.get(d, []), [a["name"] or "" for a in authors])
        for i, a in enumerate(authors):
            cs = assigned.get(i, [])
            wide = pick_check(cs, "")
            if any(c["verdict"] == "on earlier paper" for c in cs):     # about the person, whatever university it names
                continue
            places = list(json.loads(a["byline"] or "[]"))
            if not (wide and wide["verdict"] in NOT_THEIRS):
                places += [x for x in json.loads(a["institutions"] or "[]") if x.get("type") in ACADEMIC_TYPES]
                places += [j for j in json.loads(a["current"] or "[]") if ACADEMIC_NAME.search(j.get("name") or "")]
            for p in places:
                c = pick_check(cs, p.get("name") or "")
                if c is not None and c["university"] and c["verdict"] in NOT_THEIRS:
                    continue
                if p.get("country"):
                    out[d].add(p["country"].upper())
            for c in cs:
                if c["verdict"] in ("confirmed", "moved") and c["now_country"]:
                    out[d].add(c["now_country"].upper())
    return out


def pair_countries(countries, doi_a, doi_b, earlier):
    """The later paper's countries (doi_countries()), both papers' when the order is unknown."""
    get = lambda d: countries.get((d or "").lower(), set())
    if earlier == "a":
        return get(doi_b)
    if earlier == "b":
        return get(doi_a)
    return get(doi_a) | get(doi_b)


def parse_countries(spec):
    """'IN,pk, west' -> {'IN', 'PK', *TARGET_COUNTRIES}: ISO alpha-2 codes, plus 'west' for TARGET_COUNTRIES.
    Raises ValueError on anything else."""
    out = set()
    for part in (p.strip() for p in spec.split(",")):
        if not part:
            continue
        if part.lower() in ("west", "western"):
            out |= TARGET_COUNTRIES
        elif re.fullmatch(r"[A-Za-z]{2}", part):
            out.add(part.upper())
        else:
            raise ValueError(f"{part!r}: use two-letter country codes (IN, CN, US, ...) or 'west'")
    return out


def pair_rank(scores, doi_a, doi_b, earlier):
    """(rank, side) for a pair: its later paper's rank ('a'/'b'), or with earlier None the better side's."""
    get = lambda d: scores.get((d or "").lower(), (UNKNOWN, []))[0]
    if earlier == "a":
        return get(doi_b), "b"
    if earlier == "b":
        return get(doi_a), "a"
    ra, rb = get(doi_a), get(doi_b)
    return (ra, "a") if ra <= rb else (rb, "b")


def describe(scores, doi, limit=3):
    """One line: the DOI's rank and its best few authors."""
    rank, authors = scores.get((doi or "").lower(), (UNKNOWN, []))
    best = sorted(authors, key=lambda a: STATUS_RANK[a[1]])[:limit]
    who = "; ".join(f"{n} ({why})" for n, st, why in best if STATUS_RANK[st] == rank) if best else ""
    return f"{LABELS[rank]}" + (f" -- {who}" if who else "") + (" (no OpenAlex data)" if not authors else "")


def case_dois(db):
    return [d for r in db.execute("select doi_a, doi_b from fulltext where ft_verdict in ('real overlap', 'data overlap')")
            for d in r]


def cmd_fetch(db, args):
    print(Fetcher(db, args.max_calls, not args.no_orcid).ensure(case_dois(db)))


# `leads`: which leads to score, in lead_rank order -- what download batches draw from. tier2: every tier-2 lead
# (both abstracts share a 20+ word run); band4: tier 4's two-sided, no-shared-author 15-50% band, where the
# strat4_s16 sample found real overlap (run_band4_batch.sh). No retraction tiers (1, 3).
LEAD_SETS = {
    "tier2": "l.tier = 2",
    "band4": """l.tier = 4 and l.shape = 'two-sided' and l.authors = 'no shared author'
                and max(p.pct_a, p.pct_b) >= 15 and max(p.pct_a, p.pct_b) < 50""",
    # 2026-10-22: the rest of tier 4's no-shared-author leads (one-sided, or two-sided outside band4), so the
    # US/European search (affiliation_hunt/useu_find.py) can draw on them; paid OpenAlex credit
    "rest4": """l.tier = 4 and l.authors = 'no shared author' and not (l.shape = 'two-sided'
                and max(p.pct_a, p.pct_b) >= 15 and max(p.pct_a, p.pct_b) < 50)""",
}


def _retry_locked(db, fn, *a):
    """fn(*a), waiting out a database another job holds (gi_write_pages.py can for minutes)."""
    for attempt in range(60):
        try:
            return fn(*a)
        except sqlite3.OperationalError as exc:
            if "locked" not in str(exc) or attempt == 59:
                raise
            db.rollback()
            log.warning("database locked, retrying in 60s")
            time.sleep(60)


def lead_rows(db, sets):
    """(pair_id, pair_lo, pair_hi, doi_a, doi_b, tier, lead_rank, year_a, year_b) for the given LEAD_SETS, in
    lead_rank order: primary pairs that gi_verify.py select could pick (titles on both sides, not a
    partner-unidentified or identical-abstract artifact, not already full-text checked)."""
    cond = " or ".join(f"({LEAD_SETS[k]})" for k in sets)
    return db.execute(f"""select l.pair_id, l.pair_lo, l.pair_hi, l.doi_a, l.doi_b, l.tier, l.lead_rank,
                                 {gi_db.year_sql("da.pub_date")}, {gi_db.year_sql("db.pub_date")}
                          from leads l join pairs p using (pair_id)
                          left join documents da on da.dkey = p.dkey_a left join documents db on db.dkey = p.dkey_b
                          where l.primary_pair = 1 and ({cond})
                          and l.abstracts not like 'partner unidentified%' and l.abstracts != 'identical (artifact)'
                          and coalesce(da.title, '') != '' and coalesce(db.title, '') != ''
                          and not exists (select 1 from fulltext f where f.pair_lo = l.pair_lo
                                          and f.pair_hi = l.pair_hi)
                          order by l.lead_rank""").fetchall()


def stored_ranks(db, pair_ids):
    """{pair_id: rank} from pair_affiliation."""
    ensure_tables(db)
    out = {}
    for i in range(0, len(pair_ids), CHUNK):
        chunk = list(pair_ids[i:i + CHUNK])
        out.update(db.execute(f"select pair_id, rank from pair_affiliation where pair_id in ({_qs(chunk)})",
                              chunk).fetchall())
    return out


def score_pairs(db, fetcher, rows):
    """Fetch what these lead rows' DOIs lack, then store each pair's rank. Returns the ranks, or None when the
    fetcher stopped (budget / 429) before finishing, so nothing is stored for them."""
    import gi_preprints
    dois = [d for r in rows for d in (r[3], r[4])]
    report = fetcher.ensure(dois)
    if fetcher.stopped:
        log.info(report)
        return None
    scores = doi_scores(db, dois)
    now, out = _now(), []
    for pid, lo, hi, da, dbb, tier, lrank, ya, yb in rows:
        rank, side = pair_rank(scores, da, dbb, gi_preprints.earlier_by_year(ya, yb))
        out.append((pid, lo, hi, tier, lrank, rank, side, now))
    db.executemany("insert or replace into pair_affiliation values (?, ?, ?, ?, ?, ?, ?, ?)", out)
    db.commit()
    return out


def cmd_leads(db, args):
    """Score the leads download batches draw from, in lead_rank order, resuming where a previous run stopped."""
    ensure_tables(db)
    t0 = time.time()
    log.info("reading leads (%s) ...", ", ".join(args.sets))
    rows = _retry_locked(db, lead_rows, db, args.sets)
    done = {r[0] for r in db.execute("select pair_id from pair_affiliation")} if not args.rescore else set()
    todo = [r for r in rows if r[0] not in done]
    log.info("%d leads, %d already scored, %d to go", len(rows), len(rows) - len(todo), len(todo))
    fetcher = Fetcher(db, args.max_calls, args.orcid)
    tally, n = {}, 0
    for i in range(0, len(todo), args.chunk_pairs):
        out = _retry_locked(db, score_pairs, db, fetcher, todo[i:i + args.chunk_pairs])
        if out is None:
            break
        n += len(out)
        for r in out:
            tally[r[5]] = tally.get(r[5], 0) + 1
        mins = (time.time() - t0) / 60
        log.info("%d/%d scored, %d OpenAlex calls, %.0f min; so far: %s", n, len(todo), fetcher.calls, mins,
                 ", ".join(f"{LABELS[k]} {v}" for k, v in sorted(tally.items())))
    log.info("done: %d scored this run, %d OpenAlex calls%s", n, fetcher.calls,
             f"; stopped early: {fetcher.stopped} (run it again to go on)" if fetcher.stopped else "")


def cmd_show(db, args):
    import gi_write_pages
    for case in args.cases:
        n = int(case.upper().removeprefix("GI-"))
        f = db.execute("select * from fulltext where page_number = ?", (n,)).fetchone()
        if not f:
            print(f"{case}: no result page")
            continue
        earlier = gi_write_pages.earlier_side(f)
        scores = doi_scores(db, [f["doi_a"], f["doi_b"]])
        rank, side = pair_rank(scores, f["doi_a"], f["doi_b"], earlier)
        print(f"GI-{n:02d}: {LABELS[rank]} (later paper: {earlier and {'a': 'B', 'b': 'A'}[earlier] or 'unknown'})")
        for s in "ab":
            r, authors = scores[f[f"doi_{s}"].lower()]
            print(f"  {s.upper()} {f[f'doi_{s}']}: {LABELS[r]}")
            for name, st, why in authors or [("(no OpenAlex record)", "", "")]:
                print(f"     {st:9} {name}" + (f" -- {why}" if why else ""))


def cmd_summary(db, args):
    import gi_write_pages
    rows = db.execute("""select f.* from fulltext f where f.ft_verdict in ('real overlap', 'data overlap')
                         and f.byline = 'no byline overlap' and f.page_number is not null
                         and not exists (select 1 from reviews r where r.pair_lo = f.pair_lo
                                         and r.pair_hi = f.pair_hi and r.decision is not null)""").fetchall()
    scores = doi_scores(db, [d for r in rows for d in (r["doi_a"], r["doi_b"])])
    tally = {}
    for r in rows:
        k = pair_rank(scores, r["doi_a"], r["doi_b"], gi_write_pages.earlier_side(r))[0]
        tally[k] = tally.get(k, 0) + 1
    print(f"{len(rows)} unreviewed result pages, by the later paper's authors (active since {ACTIVE_SINCE}):")
    for k in sorted(tally):
        print(f"  {LABELS[k]:24} {tally[k]}")
    ensure_tables(db)
    leads = db.execute("select tier, rank, count(*) from pair_affiliation group by 1, 2").fetchall()
    if leads:
        print("scored leads (gi_affiliations.py leads), by tier:")
        for tier in sorted({r[0] for r in leads}):
            print(f"  tier {tier}: " + ", ".join(f"{LABELS[r[1]]} {r[2]:,}" for r in leads if r[0] == tier))


def title_candidates(db):
    """[(key, title, author)]: the gi: keys on the ranked side of scored leads not yet looked up by title, best
    lead first."""
    return db.execute("""select k, d.title, d.author from (
                             select case pa.side when 'a' then l.doi_a else l.doi_b end k, min(l.lead_rank) r
                             from pair_affiliation pa join leads l using (pair_id) where k like 'gi:%' group by k) c
                         join documents d on d.dkey = substr(c.k, 4)
                         where not exists (select 1 from oa_title_matches m where m.key = c.k)
                         order by c.r""").fetchall()


class TitleSearch:
    """OpenAlex title searches from a few threads, one shared rate limit and call budget; a 429 stops the run."""

    def __init__(self, max_calls, workers, session_factory=requests.Session, interval=0.11):
        self.max_calls, self.workers, self.session_factory = max_calls, workers, session_factory
        self.limiter, self.local = rp.RateLimiter(interval), threading.local()
        self.calls, self.stopped, self.lock = 0, None, threading.Lock()

    def one(self, query):
        """OpenAlex's top results for a title, or None when not asked / failed (left for the next run)."""
        with self.lock:
            if self.stopped or self.calls >= self.max_calls:
                self.stopped = self.stopped or f"--max-calls {self.max_calls} reached"
                return None
            self.calls += 1
        if not hasattr(self.local, "session"):
            self.local.session = self.session_factory()
        params = {"filter": f"title.search:{query}", "per-page": TITLE_RESULTS,
                  "select": "id,doi,display_name,publication_year,type,authorships"}
        key = os.environ.get(rp.OPENALEX_API_KEY_ENV_VAR)
        if key:
            params["api_key"] = key
        try:
            resp = rp.http_get(self.local.session, rp.OPENALEX_API, params, rate_limiter=self.limiter,
                               max_retries=0, timeout=60, logger=log)
        except rp.RateLimited:
            self.stopped = "OpenAlex rate limit (429)"
            return None
        except rp.RetrievalError as exc:
            log.warning("OpenAlex title search failed: %s", exc)
            return None
        if resp.status_code == 429:
            self.stopped = "OpenAlex rate limit (429)"
            return None
        if resp.status_code != 200:
            log.warning("OpenAlex HTTP %d for title %r", resp.status_code, query[:60])
            return [] if resp.status_code == 400 else None     # a query OpenAlex rejects: recorded as no match
        return resp.json().get("results", [])

    def many(self, queries):
        with ThreadPoolExecutor(self.workers) as pool:
            return list(pool.map(self.one, queries))


def store_title_matches(db, rows, found):
    """rows: [(key, title, author, query)]; found: OpenAlex results per row (None: not asked). Returns the keys
    matched."""
    now, out, matched = _now(), [], []
    for (key, title, author, query), res in zip(rows, found):
        if res is None and query:
            continue
        w, sim, ok = best_title_match(title, (author or "").split(";"), res or [])
        out.append((key, query, None if res is None else len(res), int(ok), w and _short(w.get("id")),
                    w and rp.normalize_doi(w.get("doi")), w and w.get("display_name"), round(sim, 3), now))
        if ok:
            matched.append(key)
            db.execute("insert or replace into oa_works values (?, 1, ?)", (key, now))
            db.execute("delete from oa_authorships where doi = ?", (key,))
            _insert_authorships(db, key, w.get("authorships") or [])
    db.executemany("insert or replace into oa_title_matches values (?, ?, ?, ?, ?, ?, ?, ?, ?)", out)
    db.commit()
    return matched


def cmd_titles(db, args):
    """Look up the no-DOI ranked sides of scored leads by title, store what matches, rescore the leads they're on."""
    ensure_tables(db)
    cands = title_candidates(db)
    if args.limit is not None:
        cands = cands[:args.limit]
    log.info("%d no-DOI documents to look up by title", len(cands))
    search, t0, matched, done = TitleSearch(args.max_calls, args.workers), time.time(), [], 0
    for i in range(0, len(cands), args.chunk_pairs):
        rows = [(k, t, a, title_query(t)) for k, t, a in cands[i:i + args.chunk_pairs]]
        rows = [(k, t, a, q if len(q.split()) >= 3 else "") for k, t, a, q in rows]   # too short to search on
        found = search.many([q for *_, q in rows if q])
        it = iter(found)
        found = [next(it) if q else [] for *_, q in rows]
        matched += _retry_locked(db, store_title_matches, db, rows, found)
        done += sum(1 for (*_, q), f in zip(rows, found) if f is not None or not q)
        log.info("%d/%d looked up, %d matched, %d calls, %.0f min", done, len(cands), len(matched), search.calls,
                 (time.time() - t0) / 60)
        if search.stopped:
            log.info("stopped early: %s (run it again to go on)", search.stopped)
            break
    # every match so far, not just this run's: a run stopped before its rescore is caught up by the next one
    rescore_keys(db, {r[0] for r in db.execute("select key from oa_title_matches where matched = 1")}, args)


def rescore_keys(db, keys, args):
    """Rescore the scored leads with one of these keys on either side (fetching their authors' records)."""
    if not keys:
        return
    rows = [r for r in _retry_locked(db, lead_rows, db, list(LEAD_SETS)) if r[3] in keys or r[4] in keys]
    log.info("rescoring %d leads on %d newly matched documents", len(rows), len(keys))
    fetcher, tally = Fetcher(db, args.max_calls, orcid=False), {}
    for i in range(0, len(rows), 2000):
        out = _retry_locked(db, score_pairs, db, fetcher, rows[i:i + 2000])
        if out is None:
            log.info("rescoring stopped: %s (run `leads --rescore` to finish)", fetcher.stopped)
            break
        for r in out:
            tally[r[5]] = tally.get(r[5], 0) + 1
    log.info("rescored: %s", ", ".join(f"{LABELS[k]} {v:,}" for k, v in sorted(tally.items())))


def cmd_raw_strings(db, args):
    """Fill oa_authorships.raw_university for rows stored before it existed (--all: every row, after changing
    UNIVERSITY_NAME). Offline."""
    ensure_tables(db)
    cond = "" if args.all else "and raw_university is null"
    top = db.execute("select max(rowid) from oa_authorships").fetchone()[0] or 0
    checked = found = 0
    for lo in range(0, top + 1, 100_000):      # in rowid ranges: `raw` is a whole OpenAlex record per row
        out = [(raw_university(json.loads(i or "[]"), (json.loads(r) if r else {}).get("raw_affiliation_strings")),
                rowid) for rowid, i, r in db.execute(f"""select rowid, institutions, raw from oa_authorships
                                                         where rowid > ? and rowid <= ? {cond}""", (lo, lo + 100_000))]
        _retry_locked(db, _update_raw_university, db, out)
        checked, found = checked + len(out), found + sum(1 for u, _ in out if u)
    log.info("raw-strings: %d authorships checked, %d name a university OpenAlex did not match", checked, found)


def _update_raw_university(db, rows):
    db.executemany("update oa_authorships set raw_university = ? where rowid = ?", rows)
    db.commit()


COVERAGE = ["uni on paper", "uni raw string only", "uni last-known only", "non-uni inst only", "no institution",
            "no record"]


def coverage_classes(db):
    """Each cached key's COVERAGE class (lowercased key -> class); a key not in the dict has no record."""
    found = {d for d, f in db.execute("select lower(doi), found from oa_works") if f}
    on_paper, raw, last, any_inst = set(), set(), set(), set()
    for key, inst, last_inst, ru in db.execute("""select lower(s.doi), s.institutions, a.institutions, s.raw_university
                                                  from oa_authorships s left join oa_authors a using (author_id)"""):
        inst = json.loads(inst or "[]")
        if inst:
            any_inst.add(key)
        if any(i.get("type") in ACADEMIC_TYPES for i in inst):
            on_paper.add(key)
        elif ru:
            raw.add(key)
        if any(i.get("type") in ACADEMIC_TYPES for i in json.loads(last_inst or "[]")):
            last.add(key)
    sets = list(zip(COVERAGE, (on_paper, raw, last, any_inst)))
    return {k: next((c for c, keys in sets if k in keys), "no institution") for k in found}


def cmd_coverage(db, args):
    classes = coverage_classes(db)
    cls = lambda k: classes.get((k or "").lower(), "no record")
    for name, sql in (("scored leads (pair_affiliation)", """select l.doi_a, l.doi_b, pa.side from pair_affiliation pa
                                                              join leads l using (pair_id)"""),
                      ("full-text-checked pairs (fulltext)", "select doi_a, doi_b, null from fulltext")):
        either, later, n = {}, {}, 0
        for a, b, side in db.execute(sql):
            n += 1
            ca, cb = cls(a), cls(b)
            best = min(ca, cb, key=COVERAGE.index)
            either[best] = either.get(best, 0) + 1
            if side:
                c = ca if side == "a" else cb
                later[c] = later.get(c, 0) + 1
        print(f"\n{name}: {n:,} pairs")
        for label, tally in (("either side", either), ("later (ranked) side", later)):
            if tally:
                print(f"  {label}:")
                for c in COVERAGE:
                    print(f"    {c:22} {tally.get(c, 0):>10,}  {100 * tally.get(c, 0) / max(n, 1):5.1f}%")


def cmd_backfill(db, args):
    fetcher = Fetcher(db, args.max_calls, args.orcid)
    got = fetcher.backfill(args.orcid)
    log.info("backfill: %s; %d OpenAlex calls%s", got, fetcher.calls,
             f"; stopped: {fetcher.stopped} (rerun to continue)" if fetcher.stopped else "")


def cmd_checks(db, args):
    """Sync the agent's author_checks.json files, then list the checks (for the given cases, or a count by verdict)."""
    for p in sync_agent_checks(db):
        print(f"  ! {p}")
    if not args.cases:
        for v, by, n in db.execute("select verdict, checked_by, count(*) from author_checks group by 1, 2 "
                                   "order by 2, 3 desc"):
            print(f"  {by:5} {v:17} {n}")
        return
    for case in args.cases:
        case = f"GI-{int(case.upper().removeprefix('GI-')):02d}"
        print(case)
        for r in case_checks(db, case):
            now = ", ".join(x for x in (r["now_at"], r["now_country"]) if x)
            print(f"  {r['checked_by']:5} {r['verdict']:17} {r['author']}" + (f" @ {r['university']}" if r["university"]
                  else "") + (f" -> now {now}" if now else "") + (f" -- {r['basis']}" if r["basis"] else ""))


def cmd_check(db, args):
    """Record your own check of one author and university (replacing your earlier one for them)."""
    if len(args.cases) != 3:
        sys.exit('usage: gi_affiliations.py check GI-NN "Author Name" VERDICT [--university U] [--now-at X '
                 '--now-country CC] [--basis "..."]   (VERDICT: ' + ", ".join(CHECK_VERDICTS) + ")")
    case, name, verdict = args.cases
    case = f"GI-{int(case.upper().removeprefix('GI-')):02d}"
    ensure_tables(db)
    rows, problems = check_rows(db, case, [dict(author=name, university=args.university, verdict=verdict,
                                                now_at=args.now_at, now_country=args.now_country, basis=args.basis)])
    if problems:
        sys.exit("\n".join(problems))
    db.executemany("insert or replace into author_checks values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                   [(*k, *v, case, "you", _now()) for k, v in rows.items()])
    db.commit()
    args.cases = [case]
    cmd_checks(db, args)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("command", choices=["fetch", "leads", "backfill", "show", "summary", "raw-strings", "titles",
                                        "coverage", "checks", "check"])
    ap.add_argument("cases", nargs="*", help="show / checks: GI-NN ...; check: GI-NN AUTHOR VERDICT")
    ap.add_argument("--university", help="check: the one university (as the cache names it) the verdict is about")
    ap.add_argument("--now-at", help="check: where the author is now (confirmed / moved)")
    ap.add_argument("--now-country", help="check: its ISO country code (confirmed / moved)")
    ap.add_argument("--basis", help="check: the evidence")
    ap.add_argument("--db", default=str(gi_db.DB_PATH))
    ap.add_argument("--max-calls", type=int, default=3000,
                    help="fetch / leads / backfill / titles: OpenAlex calls at most (free: 10,000 credits a day; "
                         "leads and backfill default to 400,000 filter calls, titles to 1,000 searches -- a search "
                         "is 10 credits, $0.001)")
    ap.add_argument("--no-orcid", action="store_true", help="fetch: skip the ORCID employment lookups")
    ap.add_argument("--sets", nargs="+", choices=list(LEAD_SETS), default=list(LEAD_SETS),
                    help="leads: which leads to score (default both)")
    ap.add_argument("--chunk-pairs", type=int, default=2000, help="leads: pairs per fetch-and-store step; titles: documents per step")
    ap.add_argument("--orcid", action="store_true",
                    help="leads: also look up ORCID employments (off: ~1 request per author, days at this size); "
                         "backfill: also refetch stored ORCID records for the full employment history")
    ap.add_argument("--rescore", action="store_true", help="leads: re-rank already scored leads from the cache")
    ap.add_argument("--workers", type=int, default=4, help="titles: parallel OpenAlex searches")
    ap.add_argument("--limit", type=int, help="titles: look up at most this many documents")
    ap.add_argument("--all", action="store_true", help="raw-strings: recheck every row, not just unchecked ones")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    db = sqlite3.connect(args.db, timeout=300)
    db.row_factory = sqlite3.Row
    if args.command in ("leads", "backfill") and args.max_calls == 3000:
        args.max_calls = 400_000      # about $40 past the free 10,000/day
    if args.command == "titles" and args.max_calls == 3000:
        args.max_calls = 1000         # the free day; each search is $0.001 past it
    {"fetch": cmd_fetch, "leads": cmd_leads, "backfill": cmd_backfill, "show": cmd_show,
     "summary": cmd_summary, "raw-strings": cmd_raw_strings, "titles": cmd_titles,
     "coverage": cmd_coverage, "checks": cmd_checks, "check": cmd_check}[args.command](db, args)


if __name__ == "__main__":
    main()
