#!/usr/bin/env python3
"""Find copying leads in a whole field from abstracts alone: no index, no PDFs needed to find them.

The General Index pilot showed the abstract check is the strongest single signal for whether an overlapping
pair is a real copying case (general_index/gi_lead_score.py: among full-text-checked GI pairs, 53% of pairs
whose abstracts share a 20+ word verbatim run were medium/high-severity copying, vs 6% without). There the
pairs came from the index's 5-grams and the abstracts only scored them. This turns it around: harvest every
abstract OpenAlex has for a field, find the pairs whose abstracts share a 20+ word verbatim run, drop the
pairs that are one work twice or a shared author's own reuse, and check what can be fetched in full text.

  harvest   OpenAlex works for --filter (repeatable; has_abstract:true is added), 200 a page by cursor, into
            `works`: title, year, type, venue, publisher, authorships (author id, name, countries,
            institutions), OA PDF/landing URLs, retraction flag and the abstract. Resumable per filter.
            ~1 credit ($0.0001) per 200 works.
  pairs     every pair of works whose abstracts share a run of >= --min-run (20) words, into `pairs`:
            longest run, 5-gram containment of the shorter abstract, and the flags that sort out the
            uninteresting ones (see classify()). Candidate generation: sampled 8-word shingles (1 in 4 by a
            fixed hash, so runs repeat; a 20-word run has 13 of them, so a miss is ~2%) in a sorted array, shingles in more than
            --max-postings abstracts skipped as stock phrasing, then each candidate measured with difflib.
  fulltext  for 'lead' pairs with an OA copy of both sides: download both PDFs, extract with
            extract_papers.pdf_to_text(), and measure as gi_verify.py measure does (10-word exact shingles,
            lockstep X-drop 3; 'real overlap' at >= 300 matched words). Into `fulltext`.
  report    worklist CSV (copying side's country first: US, then Europe, then other Western, then the rest)
            and counts, under abstract_scan/<field>/.

Pair classes (classify()):
  same work     titles >= 0.82 similar (retrieve_papers.py's Crossref title-match threshold), a preprint DOI
                prefix on one side (general_index/preprint_doi_prefixes.tsv), or one side an erratum /
                retraction / paratext record
  shared author an OpenAlex author id, or a surname + first initial, on both bylines
  metadata error  OpenAlex attached one work's abstract to another: one side's title has no words in common with
                its abstract while the other's fits, or the abstracts are 90%+ the same on two works from one
                publisher (old BMJ items carrying modern JME abstracts)
  same venue    one journal / book on both sides: mostly a series or book description used as every chapter's
                abstract
  book review   one side is a review of a book (OpenAlex type, or a citation-shaped title): it quotes the book's
                description
  repository copy  one side is a repository, preprint server or index record (SSRN, PubMed, DigitalGeorgetown,
                an institutional archive): almost always the same work again
  hub           a lead whose work is in --hub (5)+ lead/same-venue pairs: it carries stock text
  lead          everything else

Usage:
  abstract_scan.py harvest --field bioethics --filter topics.id:T13147|T14307 --filter concepts.id:C188084074
  abstract_scan.py pairs --field bioethics
  abstract_scan.py fulltext --field bioethics [--limit N]
  abstract_scan.py report --field bioethics
OPENALEX_API_KEY is read from the environment (see retrieve_papers.py).
"""
import argparse
import csv
import difflib
import hashlib
import json
import logging
import os
import re
import sqlite3
import sys
import time
import unicodedata
from collections import Counter
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import requests

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "general_index"))
import text_overlap as to  # noqa: E402

log = logging.getLogger("abstract_scan")
OPENALEX = "https://api.openalex.org/works"
SELECT = ("id,doi,title,publication_year,type,primary_location,authorships,best_oa_location,locations,"
          "is_retracted,abstract_inverted_index,primary_topic,language")
SHINGLE = 8
SAMPLE = 4
TITLE_SAME = 0.82
NOT_A_PAPER = {"erratum", "retraction", "paratext", "editorial", "letter", "peer-review", "other"}
EUROPE = frozenset("""AD AL AT BA BE BG BY CH CY CZ DE DK EE ES FI FO FR GB GI GR HR HU IE IM IS IT LI LT LU LV
                      MC MD ME MK MT NL NO PL PT RO RS SE SI SK SM UA VA XK""".split())
OTHER_WEST = {"CA", "JP", "AU", "NZ"}   # general_index/gi_affiliations.TARGET_COUNTRIES = EUROPE | these | US


def field_dir(field):
    d = ROOT / "abstract_scan" / field
    d.mkdir(parents=True, exist_ok=True)
    return d


def connect(field):
    db = sqlite3.connect(field_dir(field) / "scan.sqlite3")
    db.executescript("""
    create table if not exists works (
        id text primary key, doi text, title text, year integer, type text, venue text, issn text,
        publisher text, authors text, oa_pdf text, oa_landing text, is_retracted integer, topic text,
        abstract text, words integer, language text);
    create table if not exists harvest_state (filter text primary key, cursor text, done integer, n integer);
    create table if not exists pairs (
        a text, b text, longest integer, cont5 real, words_a integer, words_b integer, title_sim real,
        cls text, why text, later text, later_countries text, primary key (a, b));
    create table if not exists fulltext (
        a text, b text, got text, pct_a real, pct_b real, matched integer, longest integer, runs integer,
        verdict text, longest_text text, checked text, primary key (a, b));
    """)
    if "language" not in [c[1] for c in db.execute("pragma table_info(works)")]:
        db.execute("alter table works add column language text")
    return db


def abstract_text(inv):
    if not inv:
        return ""
    pos = {}
    for w, idxs in inv.items():
        for i in idxs:
            pos[i] = w
    return " ".join(pos[i] for i in sorted(pos))


def work_row(w):
    pl = w.get("primary_location") or {}
    src = pl.get("source") or {}
    oa = w.get("best_oa_location") or {}
    pdf = oa.get("pdf_url")
    landing = oa.get("landing_page_url")
    if not pdf:   # another OA location may have a direct PDF
        for loc in w.get("locations") or []:
            if loc.get("is_oa") and loc.get("pdf_url"):
                pdf = loc["pdf_url"]
                break
    authors = []
    for a in w.get("authorships") or []:
        au = a.get("author") or {}
        insts = a.get("institutions") or []
        authors.append([au.get("id"), au.get("display_name"),
                        sorted({c for c in (a.get("countries") or []) if c}),
                        [i.get("display_name") for i in insts if i.get("display_name")]])
    ab = abstract_text(w.get("abstract_inverted_index"))
    return (w["id"].rsplit("/", 1)[-1], (w.get("doi") or "").replace("https://doi.org/", "").lower() or None,
            w.get("title"), w.get("publication_year"), w.get("type"), src.get("display_name"),
            src.get("issn_l"), src.get("host_organization_name"), json.dumps(authors), pdf, landing,
            int(bool(w.get("is_retracted"))), ((w.get("primary_topic") or {}).get("display_name")),
            ab, len(to.words(ab)), w.get("language"))


def harvest(db, args):
    key = os.environ.get("OPENALEX_API_KEY")
    s = requests.Session()
    s.headers["User-Agent"] = "dupefinder-abstract-scan/1.0"
    for flt in args.filter:
        full = flt + ",has_abstract:true"
        row = db.execute("select cursor, done, n from harvest_state where filter = ?", (full,)).fetchone()
        if row and row[1]:
            log.info("%s: already harvested (%d works)", full, row[2])
            continue
        cursor, n = (row[0], row[2]) if row else ("*", 0)
        while cursor:
            p = {"filter": full, "per_page": 200, "cursor": cursor, "select": SELECT}
            if key:
                p["api_key"] = key
            for attempt in range(5):
                r = s.get(OPENALEX, params=p, timeout=120)
                if r.status_code == 200:
                    break
                if r.status_code == 429:
                    sys.exit(f"429 from OpenAlex; stopping (resume later). {r.headers.get('Retry-After')}")
                time.sleep(5 * (attempt + 1))
            else:
                sys.exit(f"OpenAlex kept failing: {r.status_code} {r.text[:200]}")
            j = r.json()
            rows = [work_row(w) for w in j["results"]]
            db.executemany("insert or replace into works values (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
            n += len(rows)
            cursor = j["meta"].get("next_cursor")
            db.execute("insert or replace into harvest_state values (?,?,?,?)", (full, cursor, int(not cursor), n))
            db.commit()
            if n % 10000 < 200:
                log.info("%s: %d / %d  (cost so far today: %s remaining %s)", full, n, j["meta"]["count"],
                         r.headers.get("X-RateLimit-Credits-Used"), r.headers.get("X-RateLimit-Remaining-USD"))
        log.info("%s: done, %d works", full, n)
    log.info("works in db: %d", db.execute("select count(*) from works").fetchone()[0])


def plain(t):
    return unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode().lower()


def norm_title(t):
    return " ".join(re.findall(r"[a-z0-9]+", plain(t)))


def name_keys(authors):
    """'surname f' for each author; a 'Last, First' name (repository records) is flipped first."""
    keys = set()
    for _, name, _, _ in authors:
        name = plain(name)
        if "," in name:
            last, first = name.split(",", 1)
            name = first + " " + last
        parts = re.findall(r"[a-z]+", name)
        if len(parts) >= 2:
            keys.add(parts[-1] + " " + parts[0][0])
    return keys


def publisher_key(p):
    """First significant word of a publisher name, so 'BMJ' and 'BMJ Publishing Group', or 'Wiley' and
    'Wiley-Blackwell', compare equal."""
    words = [w for w in re.findall(r"[a-z]+", plain(p)) if w not in ("the", "of")]
    return words[0] if words else None


def preprint_prefixes():
    p = ROOT / "general_index" / "preprint_doi_prefixes.tsv"
    with open(p, newline="") as f:
        return {r["prefix"] for r in csv.DictReader(f, delimiter="\t")}


# a repository / preprint / index record of a work published elsewhere, by its OpenAlex source name
REPOSITORY = re.compile(r"repositor|archive|ssrn|arxiv|zenodo|researchgate|digital ?commons|scholarworks|"
                        r"dspace|eprints|digitalgeorgetown|pubmed|europe pmc|philsci|hal\b|riunb|dialnet|"
                        r"\bdoaj\b|redalyc|la referencia|irdb|figshare|osf|preprints", re.I)
# a review of a book, which quotes the book's own description: "Name. Title. Publisher, 2014", "Title, by X",
# "(ed.)", "(Hg.)", "Name (2020): Title", "Name, 2020: Title"
BOOK_REVIEW = re.compile(r"(?i:\((?:eds?|hg|hrsg|dir)\.?\))|\b[Bb]y [A-Z][a-z]+|^[A-Z][^:.]{2,40}[.,] ?\(?(?:19|20)\d\d\)?[:.]|"
                         r"(?i:\b(?:press|verlag|éditions|editions|publishing|publishers),? (?:19|20)\d\d)|"
                         r"(?i:^review of\b|^book review)")
# Publisher stock sentences that ride along in OpenAlex abstracts; removed before matching so two articles from
# one publisher don't pair on them.
STOCK = re.compile(r"supplemental digital content|direct url citations|declares? no (?:competing|conflicts?)|"
                   r"no conflicts? of interest|protected by copyright|all rights reserved|copyright ©|©|"
                   r"this is an open access article|creative commons", re.I)
SENTENCE = re.compile(r"(?<=[.!?])\s+")


def strip_stock(text):
    return " ".join(x for x in SENTENCE.split(text) if not STOCK.search(x))
STOP = set("""the and for with from into this that their between among within about after under over towards toward
              what when where which while does should could would study case analysis review approach""".split())


def title_in_abstract(title, abstract):
    """Share of the title's content words (4+ letters, not stopwords) found in the work's own abstract."""
    tw = {w for w in re.findall(r"[a-z]{4,}", plain(title)) if w not in STOP}
    if len(tw) < 2:
        return None
    aw = set(re.findall(r"[a-z]{4,}", plain(abstract)))
    stems = {w[:6] for w in aw}
    return sum(w in aw or w[:6] in stems for w in tw) / len(tw)


def classify(wa, wb, title_sim, preprints, cont):
    """('same work' | 'shared author' | 'metadata error' | 'same venue' | 'lead', why). 'hub' is set afterwards."""
    if title_sim >= TITLE_SAME:
        return "same work", f"titles {title_sim:.2f} similar"
    ta, tb = norm_title(wa["title"]), norm_title(wb["title"])
    short, long_ = sorted((ta, tb), key=len)
    if len(short.split()) >= 4 and short in long_:
        return "same work", "one title contains the other"
    if wa.get("language") and wb.get("language") and wa["language"] != wb["language"]:
        return "same work", f"translation? ({wa['language']} / {wb['language']})"
    for w in (wa, wb):
        if w["doi"] and w["doi"].split("/")[0] in preprints:
            return "same work", f"preprint DOI {w['doi']}"
        if w["type"] in NOT_A_PAPER:
            return "same work", f"{w['type']} record"
    ida = {a[0] for a in wa["authors"] if a[0]}
    idb = {a[0] for a in wb["authors"] if a[0]}
    if ida & idb:
        return "shared author", "same OpenAlex author"
    common = name_keys(wa["authors"]) & name_keys(wb["authors"])
    if common:
        return "shared author", "same name: " + ", ".join(sorted(common))
    # An abstract OpenAlex attached to the wrong work: one side's title has nothing to do with the abstract it
    # carries while the other's fits (a 2014 JME paper with a 1953 BMJ item's abstract). A retitled copy still
    # has a title about its own abstract, so it isn't caught here.
    fa, fb = title_in_abstract(wa["title"], wa["abstract"]), title_in_abstract(wb["title"], wb["abstract"])
    if fa is not None and fb is not None and min(fa, fb) <= 0.15 and max(fa, fb) >= 0.5:
        return "metadata error", f"title fits its abstract {fa:.2f} / {fb:.2f}"
    if cont >= 0.9 and publisher_key(wa["publisher"]) and publisher_key(wa["publisher"]) == publisher_key(wb["publisher"]):
        return "metadata error", f"same abstract on two {wa['publisher']} works"
    if wa["venue"] and wa["venue"] == wb["venue"]:
        return "same venue", wa["venue"]
    for w in (wa, wb):
        if w["type"] == "book-review" or BOOK_REVIEW.search(w["title"] or ""):
            return "book review", (w["title"] or "")[:80]
    for w in (wa, wb):
        if w["venue"] and REPOSITORY.search(w["venue"]):
            return "repository copy", w["venue"]
    if not wa["authors"] or not wb["authors"]:
        return "lead", "a byline is missing: shared author unknown"
    return "lead", ""


def candidate_pairs(ids, texts, max_postings):
    """Pairs (i, j) sharing at least one sampled 8-word shingle, from a sorted (hash, doc) array."""
    hs, ds = [], []
    for i, t in enumerate(texts):
        w = to.words(t)
        seen = set()
        for k in range(len(w) - SHINGLE + 1):
            h = int.from_bytes(hashlib.blake2b(" ".join(w[k:k + SHINGLE]).encode(), digest_size=8).digest(),
                               "little", signed=True)
            if h % SAMPLE == 0 and h not in seen:
                seen.add(h)
                hs.append(h)
                ds.append(i)
    h = np.array(hs, dtype=np.int64)
    d = np.array(ds, dtype=np.int32)
    del hs, ds
    order = np.argsort(h, kind="stable")
    h, d = h[order], d[order]
    bounds = np.flatnonzero(np.diff(h)) + 1
    starts = np.concatenate(([0], bounds))
    ends = np.concatenate((bounds, [len(h)]))
    sizes = ends - starts
    pairs = Counter()
    skipped = 0
    for s, e, n in zip(starts, ends, sizes):
        if n < 2:
            continue
        if n > max_postings:
            skipped += 1
            continue
        docs = sorted(set(d[s:e].tolist()))
        for x in range(len(docs)):
            for y in range(x + 1, len(docs)):
                pairs[(docs[x], docs[y])] += 1
    log.info("%d sampled shingles, %d shared, %d skipped as stock phrasing (> %d abstracts); %d candidate pairs",
             len(h), int((sizes >= 2).sum()), skipped, max_postings, len(pairs))
    return pairs


def load_works(db, ids=None, abstracts=False):
    q = ("select id, doi, title, year, type, venue, publisher, authors, oa_pdf, oa_landing, is_retracted, language"
         + (", abstract" if abstracts else "") + " from works")
    out = {}
    for r in db.execute(q):
        if ids is not None and r[0] not in ids:
            continue
        out[r[0]] = {"id": r[0], "doi": r[1], "title": r[2], "year": r[3], "type": r[4], "venue": r[5],
                     "publisher": r[6], "authors": json.loads(r[7]), "oa_pdf": r[8], "oa_landing": r[9],
                     "retracted": r[10], "language": r[11], "abstract": r[12] if abstracts else None}
    return out


def backfill_language(db, ids):
    """OpenAlex's language for works harvested before it was selected: 50 ids a filter call."""
    todo = [i for i in ids if db.execute("select language is null from works where id = ?", (i,)).fetchone()[0]]
    key = os.environ.get("OPENALEX_API_KEY")
    log.info("language backfill: %d works (%d calls)", len(todo), -(-len(todo) // 50))
    for k in range(0, len(todo), 50):
        p = {"filter": "openalex:" + "|".join(todo[k:k + 50]), "per_page": 50, "select": "id,language"}
        if key:
            p["api_key"] = key
        for attempt in range(6):
            try:
                r = requests.get(OPENALEX, params=p, timeout=90)
                if r.status_code == 200:
                    break
                if r.status_code == 429:
                    sys.exit("429 from OpenAlex during language backfill; re-run later")
            except requests.RequestException as e:
                log.warning("retrying: %s", e)
            time.sleep(5 * (attempt + 1))
        else:
            sys.exit("OpenAlex kept failing during language backfill")
        if k % 5000 == 0:
            log.info("language backfill %d / %d", k, len(todo))
        for w in r.json()["results"]:
            db.execute("update works set language = ? where id = ?",
                       (w.get("language") or "", w["id"].rsplit("/", 1)[-1]))
        db.commit()


def pairs_cmd(db, args):
    rows = db.execute("select id, abstract from works where words >= ?", (args.min_words,)).fetchall()
    ids = [r[0] for r in rows]
    texts = [strip_stock(r[1]) for r in rows]
    log.info("%d abstracts of >= %d words", len(ids), args.min_words)
    cands = candidate_pairs(ids, texts, args.max_postings)
    preprints = preprint_prefixes()
    hits = []
    for n, (i, j) in enumerate(cands):
        wa, wb = to.words(texts[i]), to.words(texts[j])
        run = difflib.SequenceMatcher(None, wa, wb, autojunk=False).find_longest_match(0, len(wa), 0, len(wb)).size
        if run >= args.min_run:
            hits.append((i, j, run, wa, wb))
        if n % 200000 == 0 and n:
            log.info("measured %d / %d candidates, %d hits", n, len(cands), len(hits))
    hit_ids = {ids[i] for i, *_ in hits} | {ids[j] for _, j, *_ in hits}
    backfill_language(db, hit_ids)
    works = load_works(db, hit_ids, abstracts=True)
    out = []
    for i, j, run, wa, wb in hits:
        a, b = ids[i], ids[j]
        A, B = works[a], works[b]
        ga = {tuple(wa[k:k + 5]) for k in range(len(wa) - 4)}
        gb = {tuple(wb[k:k + 5]) for k in range(len(wb) - 4)}
        small = ga if len(ga) <= len(gb) else gb
        cont = len(ga & gb) / max(len(small), 1)
        ts = difflib.SequenceMatcher(None, norm_title(A["title"]), norm_title(B["title"])).ratio()
        cls, why = classify(A, B, ts, preprints, cont)
        later = None
        if A["year"] and B["year"] and A["year"] != B["year"]:
            later = a if A["year"] > B["year"] else b
        lc = ""
        if later:
            lc = " ".join(sorted({c for au in works[later]["authors"] for c in au[2]}))
        out.append((a, b, run, round(cont, 3), len(wa), len(wb), round(ts, 3), cls, why, later, lc))
    # A work whose abstract matches many others' is carrying stock text (a declaration, a series blurb, a
    # publisher's standard abstract), not its own: its remaining pairs are 'hub'.
    deg = Counter()
    for r in out:
        if r[7] in ("lead", "same venue"):
            deg[r[0]] += 1
            deg[r[1]] += 1
    out = [r[:7] + (("hub", f"abstract matches {max(deg[r[0]], deg[r[1]])} others") + r[9:]
                    if r[7] == "lead" and max(deg[r[0]], deg[r[1]]) >= args.hub else r[7:]) for r in out]
    db.execute("delete from pairs")
    db.executemany("insert into pairs values (?,?,?,?,?,?,?,?,?,?,?)", out)
    db.commit()
    c = Counter(r[7] for r in out)
    log.info("%d pairs share a %d+ word run: %s", len(out), args.min_run, dict(c))


def country_tier(countries):
    cs = set((countries or "").split())
    if "US" in cs:
        return 0, "US"
    if cs & EUROPE:
        return 1, "Europe"
    if cs & OTHER_WEST:
        return 2, "other Western"
    if cs:
        return 3, "non-Western"
    return 4, "unknown"


def fetch_pdf(session, w, dest, args):
    import retrieve_papers as rp
    if dest.exists():
        return True
    ns = SimpleNamespace(max_retries=1, timeout=60)
    rl = rp.RateLimiter(1.0)
    for url in (w["oa_pdf"], w["oa_landing"]):
        if not url:
            continue
        try:
            ok, _ = rp.download_with_landing_page_fallback(session, url, dest, rl, ns, log)
            if ok:
                return True
        except Exception as e:  # a dead link is an ordinary outcome here
            log.debug("%s: %s", url, e)
    return False


def pdf_words(path):
    """[(word, para_index)] of the body text (references split off), as extract_papers.py would store it and
    compare_two_papers.load_paper_words() reads it back."""
    import compare_two_papers as ctp
    import extract_papers as ep
    try:
        paragraphs, _, _ = ep.extract_paper(path)
    except Exception as e:
        log.warning("%s: %s", path, e)
        return []
    return [(w, i) for i, p in enumerate(paragraphs) for w in ctp._WORD_RE.findall(p)]


def fulltext(db, args):
    import compare_two_papers as ctp
    pdir = field_dir(args.field) / "pdfs"
    pdir.mkdir(exist_ok=True)
    s = requests.Session()
    s.headers["User-Agent"] = "dupefinder-paper-fetcher/1.0"
    rows = db.execute("""select p.a, p.b, p.later_countries, p.longest from pairs p
                         left join fulltext f on f.a = p.a and f.b = p.b
                         where p.cls = 'lead' and f.a is null""").fetchall()
    works = load_works(db, {r[0] for r in rows} | {r[1] for r in rows})
    rows = [r for r in rows if all(works[x]["oa_pdf"] or works[x]["oa_landing"] for x in r[:2])]
    rows.sort(key=lambda r: (country_tier(r[2])[0], -r[3]))
    if args.limit:
        rows = rows[:args.limit]
    log.info("%d lead pairs with an OA location on both sides to check", len(rows))
    for n, (a, b, _, _) in enumerate(rows, 1):
        got = "".join(x if fetch_pdf(s, works[y], pdir / f"{y}.pdf", args) else "-" for x, y in (("A", a), ("B", b)))
        res = (None,) * 6 + ("not retrieved",)
        if got == "AB" and (pdir / f"{a}.pdf").read_bytes() == (pdir / f"{b}.pdf").read_bytes():
            res = (None,) * 6 + ("same pdf",)   # one file served for both works (a proceedings volume, a
            # bilingual record): retrieval, not copying
        elif got == "AB":
            wa, wb = pdf_words(pdir / f"{a}.pdf"), pdf_words(pdir / f"{b}.pdf")
            if len(wa) < 300 or len(wb) < 300:
                res = (None,) * 6 + ("no text",)
            else:
                runs = ctp.find_shingle_matches(wa, wb, shingle_size=10, x_drop=3)
                ca, cb = set(), set()
                for r in runs:
                    ca.update(range(r[5], r[6]))
                    cb.update(range(r[7], r[8]))
                verdict = "real overlap" if len(ca) >= args.min_words else "no real overlap"
                res = (round(100 * len(ca) / len(wa), 1), round(100 * len(cb) / len(wb), 1), len(ca),
                       runs[0][0] if runs else 0, len(runs),
                       " ".join(runs[0][3].split())[:300] if runs else "", verdict)
        db.execute("insert or replace into fulltext values (?,?,?,?,?,?,?,?,?,?,?)",
                   (a, b, got, res[0], res[1], res[2], res[3], res[4], res[6], res[5],
                    datetime.now().isoformat(timespec="seconds")))
        db.commit()
        log.info("[%d/%d] %s %s %s %s", n, len(rows), a, b, got, res[6])


def report(db, args):
    d = field_dir(args.field)
    works = load_works(db)
    q = """select p.*, f.got, f.pct_a, f.pct_b, f.matched, f.verdict from pairs p
           left join fulltext f on f.a = p.a and f.b = p.b"""
    cols = [c[0] for c in db.execute(q).description]
    rows = [dict(zip(cols, r)) for r in db.execute(q)]
    leads = [r for r in rows if r["cls"] == "lead"]
    for r in leads:
        r["tier"], r["region"] = country_tier(r["later_countries"])
    leads.sort(key=lambda r: (r["tier"], -(r["longest"] or 0)))
    out = d / "leads.csv"
    with open(out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["later_region", "later_countries", "longest_run", "abstract_cont5", "fulltext", "ft_pct_later",
                    "ft_pct_earlier", "need_pdf", "year_a", "doi_a", "title_a", "venue_a", "authors_a",
                    "year_b", "doi_b", "title_b", "venue_b", "authors_b", "a", "b"])
        for r in leads:
            A, B = works[r["a"]], works[r["b"]]
            need = " ".join(x["doi"] or x["id"] for x in (A, B) if not (x["oa_pdf"] or x["oa_landing"]))
            pl, pe = (r["pct_a"], r["pct_b"]) if r["later"] == r["a"] else (r["pct_b"], r["pct_a"])
            w.writerow([r["region"] if r["later"] else "order unknown", r["later_countries"], r["longest"],
                        r["cont5"], r["verdict"] or "", pl, pe, need,
                        A["year"], A["doi"], A["title"], A["venue"], "; ".join(a[1] or "" for a in A["authors"]),
                        B["year"], B["doi"], B["title"], B["venue"], "; ".join(a[1] or "" for a in B["authors"]),
                        r["a"], r["b"]])
    print(f"works: {len(works)}   pairs with a shared {args.min_run}+ word abstract run: {len(rows)}")
    print("by class:", dict(Counter(r["cls"] for r in rows)))
    print("leads by copying side:", dict(Counter(r["region"] if r["later"] else "order unknown" for r in leads)))
    ft = Counter((r["got"] or "unchecked", r["verdict"] or "") for r in leads)
    print("leads full-text:", dict(ft))
    print("wrote", out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["harvest", "pairs", "fulltext", "report"])
    ap.add_argument("--field", required=True)
    ap.add_argument("--filter", action="append", default=[])
    ap.add_argument("--min-words", type=int, default=30)
    ap.add_argument("--min-run", type=int, default=20)
    ap.add_argument("--max-postings", type=int, default=50)
    ap.add_argument("--hub", type=int, default=5, help="a work in this many lead/same-venue pairs is a hub")
    ap.add_argument("--limit", type=int)
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    db = connect(args.field)
    if args.cmd == "harvest":
        if not args.filter:
            ap.error("harvest needs --filter")
        harvest(db, args)
    elif args.cmd == "pairs":
        pairs_cmd(db, args)
    elif args.cmd == "fulltext":
        args.min_words = 300
        fulltext(db, args)
    else:
        report(db, args)


if __name__ == "__main__":
    main()
