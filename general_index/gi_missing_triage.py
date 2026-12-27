"""Which missing papers are worth getting by hand: likely real cases with a Western copying author, checked by code
and then by an agent, ranked into a download worklist.

Getting a paper we don't hold (one side held, or neither) is slow hand work, so it is worth it only when the
copying (later) paper's author is at a US -- or at least Western -- university and we are confident the case is
real. MISSING_PAPERS_PRIORITY.md has the rules this follows; in short: Western = gi_affiliations.TARGET_COUNTRIES
on the byline, or verified now (an author check), never a bare OpenAlex name match; leave out retracted pairs,
shared-author pairs and hubs; rank non-surveys before surveys.

Steps (each resumable; files under data/missing_triage/, results in data/missing_triage/triage.sqlite3):

  select    the scored pool (score_pool/scores_40.tsv, probability >= --min-p) minus excluded / shared-author /
            retracted / already measured pairs and pairs we hold both PDFs of; no-DOI sides resolved through
            gi_meta.sqlite3 meta_alt. Per pair, from the cache (code, no network):
              copying side   the later paper by year (OpenAlex, else the index); unknown -> both sides count
              western        byline (a Western institution printed for an author on the copying paper) >
                             verified (an author check: confirmed / moved, now in the West) > possible (OpenAlex /
                             ORCID say a Western university now, unverified: OpenAlex merges namesakes) > unknown
                             (no author data) > none. US first within each.
              survey         OpenAlex type 'review' or a survey/review/overview... title, either side
              shared_name    the two sides share an author by surname + first initial (OpenAlex or the index's
                             own author list): probably self-reuse the pool's id check missed; ranked last
            -> candidates.tsv in priority order: western level (US first), one paper held (a single download
            completes the pair, and the text check can run), order known, not near-identical
            titles (probably one work twice), non-survey, probability in 0.1 bands, big-7 copying publisher.
            Pairs with no Western link are kept at the end (--western-only drops them).
  evidence  for the first --limit candidates without a packet: one evidence packet each (packets/<pair_id>.json):
              both papers' metadata (OpenAlex, Crossref, the index's own record, and how well the index's title
              matches the DOI's: a wrong DOI mapping shows up here), abstracts and the abstract check;
              for a held paper, the text check: the 5-grams the index says the two documents share (its sampled
              hashes, read from the shard samples) are looked up in the held PDF's text, lemmatized the index's
              way (spaCy, experiments/gi_emulate.py rules), giving where in the paper they fall (passages with
              their text, how many in the references) and own_match (the held PDF's own index samples found in
              its text: near 0 means the PDF isn't the index's document).
  review    a sub-agent (claude -p, your claude.ai subscription only, never an API key) reads each packet and
            answers in JSON: is the shared text real prose (not references, boilerplate, tables), does the missing
            paper's metadata make sense, is either side a survey, is the Western author really on the copying
            paper (it may web-check), and should the user get the missing paper(s). --limit, --parallel, --model.
  worklist  the ranked download list -> worklist.csv + .xlsx (UNOBTAINABLE_WORKLIST.md format: doi / copied_doi
            blank when held, so the non-blank cells are the PDFs to get; clickable links in the .xlsx). Order:
            agent says get (high confidence first), then western level, non-survey, big-7, probability; pairs
            the agent said skip go last, or are left out with --drop-skipped.

Usage (from general_index/):
  gi_missing_triage.py select [--min-p 0.1] [--held one|neither|any] [--western-only]
  gi_missing_triage.py evidence [--limit 50] [--held one|neither] [--western byline verified] [--skip-shared-name]
  gi_missing_triage.py review [--limit 20] [--parallel 3] [--model sonnet] [--dry-run] (same filters; exit 3:
                            the subscription's usage limit was hit, the batch stopped)
  gi_missing_triage.py worklist [--drop-skipped] [--reviewed-only] [--limit N]
  gi_missing_triage.py show PAIR_ID          (a pair's candidate row, packet summary and agent verdict)
"""
import argparse
import csv
import datetime
import difflib
import hashlib
import json
import logging
import re
import sqlite3
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import numpy as np

import gi_affiliations as ga
import gi_db

log = logging.getLogger("gi_missing_triage")
OUT = gi_db.DATA / "missing_triage"
TRIAGE_DB = OUT / "triage.sqlite3"
CANDIDATES = OUT / "candidates.tsv"
PACKETS = OUT / "packets"
SAMPLES = OUT / "samples"                 # per-dkey index samples (npy), read once from the shards
POOL = gi_db.DATA / "score_pool" / "scores_40.tsv"
META_DB = gi_db.DATA / "gi_meta.sqlite3"
RATE = 8                                  # every shard sample is 1 in 8 (gi_db.shard_dir)
REC = np.dtype([("h", "<u8"), ("d", "<u4")])
WEST_LEVELS = ["byline", "verified", "possible", "unknown", "none"]
SURVEY = re.compile(r"\b(survey|review|overview|state[- ]of[- ]the[- ]art|meta-?analys[ie]s|bibliometric|tutorial|"
                    r"scoping|literature)\b", re.I)
REFS_HEADING = re.compile(r"^\s*(?:\d+\.?\s*)?(references|bibliography|literature cited|works cited|reference list)"
                          r"\s*:?\s*$", re.I | re.M)
MERGE_GAP = 40                            # tokens between two shared 5-grams still in one passage
MAX_PASSAGES = 12
SAME_TITLE = 0.9                          # titles this alike: probably one work twice (preprint / version)

CAND_FIELDS = ["rank", "pair_id", "probability", "gi_pct", "abstracts", "pub_group", "doi_a", "doi_b", "dkey_a",
               "dkey_b", "title_a", "title_b", "year_a", "year_b", "copying", "held", "western", "west_country",
               "west_detail", "survey_a", "survey_b", "same_title", "shared_name", "big7", "n_authors"]


def ro_db():
    db = sqlite3.connect(f"file:{gi_db.DB_PATH}?mode=ro", uri=True, timeout=300)
    db.row_factory = sqlite3.Row
    return db


def triage_db():
    OUT.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(TRIAGE_DB, timeout=60)
    db.row_factory = sqlite3.Row
    db.executescript("""create table if not exists agent_triage (
        pair_id integer primary key, model text, get text, confidence text, real_text text, metadata_ok text,
        western text, survey text, reason text, verdict text, cost_usd real, seconds real, created_at text)""")
    return db


def qs(items):
    return ",".join("?" * len(items))


def chunks(items, n=5000):
    items = list(items)
    for i in range(0, len(items), n):
        yield items[i:i + n]


def clean(t):
    return " ".join(re.sub(r"<[^>]+>", " ", str(t or "")).split())


# ---------------------------------------------------------------- select
def doc_rows(db, dkeys):
    out = {}
    for ch in chunks(dkeys):
        for r in db.execute(f"select * from documents where dkey in ({qs(ch)})", ch):
            out[r["dkey"]] = r
    return out


def resolved_dois(dkeys):
    """{dkey: resolved DOI} for no-DOI index documents whose title resolved (meta_alt, score >= 0.95)."""
    if not META_DB.exists():
        return {}
    m = sqlite3.connect(f"file:{META_DB}?mode=ro", uri=True)
    out = {}
    for ch in chunks(dkeys):
        for dk, doi, sc in m.execute(f"select dkey, resolved_doi, resolved_score from meta_alt where dkey in "
                                     f"({qs(ch)}) and resolved_doi is not null", ch):
            if (sc or 0) >= 0.95:
                out[dk] = doi.lower()
    return out


def work_records(db, dois):
    out = {}
    for ch in chunks([d for d in dois if d and d.startswith("10.")]):
        for d, raw in db.execute(f"select doi, raw from oa_work_records where raw is not null and doi in ({qs(ch)})",
                                 ch):
            out[d] = json.loads(raw)
    return out


def year_of(work, doc):
    if work and work.get("publication_year"):
        return int(work["publication_year"])
    m = re.match(r"(\d{4})", (doc["pub_date"] if doc else "") or "")
    return int(m.group(1)) if m else None


def title_similarity(a, b):
    norm = lambda t: " ".join(re.findall(r"[a-z0-9]+", (t or "").lower()))
    a, b = norm(a), norm(b)
    return difflib.SequenceMatcher(None, a, b).ratio() if a and b else 0.0


def name_keys(work, doc):
    """{(surname, first initial)} for a paper's authors: OpenAlex's, plus the index record's ('A; B; C')."""
    names = [(a.get("author") or {}).get("display_name") for a in (work or {}).get("authorships") or []]
    if doc and doc["author"]:
        names += [n for n in doc["author"].split(";") if n.strip() and n.strip().lower() != "blank"]
    out = set()
    for n in names:
        w = ga.name_key(n)
        if len(w) >= 2 and len(w[-1]) >= 2:
            out.add((w[-1], w[0][0]))
    return out


def shared_name(wa, wb, da, db_):
    """1 when the two papers share an author by surname and first initial (self-reuse, not a lead), 0 when
    both have names and none match, '' when a side has no names."""
    a, b = name_keys(wa, da), name_keys(wb, db_)
    return "" if not (a and b) else int(bool(a & b))


def is_survey(work, title):
    return int(bool((work or {}).get("type") == "review" or SURVEY.search(title or "")))


def western_evidence(db, dois):
    """{doi: (level, country, detail)} for copying papers: the best Western tie of any author (WEST_LEVELS)."""
    dois = sorted({d for d in dois if d and d.startswith("10.")})
    checks = ga.load_author_checks(db, dois)
    rows = {}
    for ch in chunks(dois):
        for r in db.execute(f"""select s.doi, s.position, coalesce(s.name, au.name) sname, s.institutions byline,
                                       au.*, o.current from oa_authorships s
                                left join oa_authors au using (author_id)
                                left join orcid_employments o on o.orcid = au.orcid
                                where s.doi in ({qs(ch)}) order by s.doi, s.position""", ch):
            rows.setdefault(r["doi"], []).append(r)
    out = {}
    for d in dois:
        authors = rows.get(d, [])
        if not authors:
            out[d] = ("unknown", "", "no OpenAlex authorships")
            continue
        assigned = ga.assign_checks(checks.get(d, []), [a["sname"] or "" for a in authors])
        best = (len(WEST_LEVELS) - 1, 1, "", "")          # (level index, not-US, country, detail)
        for i, a in enumerate(authors):
            cs = assigned.get(i, [])
            if any(c["verdict"] == "on earlier paper" for c in cs):
                continue
            ties = []
            for inst in json.loads(a["byline"] or "[]"):
                cc = (inst.get("country") or "").upper()
                if cc in ga.TARGET_COUNTRIES:
                    ties.append((0, cc, f"{a['sname']}: {inst.get('name')} ({cc}) on the byline"))
            for c in cs:
                cc = (c["now_country"] or "").upper()
                if c["verdict"] in ("confirmed", "moved") and cc in ga.TARGET_COUNTRIES:
                    ties.append((1, cc, f"{a['sname']}: now at {c['now_at'] or c['university']} ({cc}), "
                                        f"{c['checked_by']} check '{c['verdict']}'"))
            if a["author_id"]:
                jobs = json.loads(a["current"]) if a["current"] is not None else None
                for uni, cc, src, chk, counts in ga.western_universities(a, jobs, cs):
                    if counts and src != ga.CHECK_SRC:
                        ties.append((2, (cc or "").upper(), f"{a['sname']}: {uni} ({cc}), {src}, unverified"))
            for lvl, cc, det in ties:
                key = (lvl, int(cc != "US"), cc, det)
                if key < best:
                    best = key
        lvl = best[0] if best[3] else WEST_LEVELS.index("none")
        out[d] = (WEST_LEVELS[lvl], best[2], best[3])
    return out


def pool_rows(min_p):
    with open(POOL, newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            if r["excluded"] or r["shared_author"] in ("id", "name") or not r["probability"]:
                continue
            if float(r["probability"]) >= min_p:
                yield r


def cmd_select(args):
    import gi_unobtainable_sort as gus
    db = ro_db()
    pool = list(pool_rows(args.min_p))
    log.info("%d pool pairs at p >= %s (not excluded, no shared author)", len(pool), args.min_p)
    ids = [int(r["pair_id"]) for r in pool]
    lead = {}
    for ch in chunks(ids, 900):
        for r in db.execute(f"""select l.pair_id, l.tier, l.retraction_watch, p.dkey_a, p.dkey_b from leads l
                                join pairs p using (pair_id) where l.pair_id in ({qs(ch)})""", ch):
            lead[r["pair_id"]] = r
    dkeys = {k for r in lead.values() for k in (r["dkey_a"], r["dkey_b"])}
    docs, resolved = doc_rows(db, dkeys), resolved_dois(dkeys)
    have = gus.held_dois(db)
    measured = {(a, b) for a, b in db.execute("select pair_lo, pair_hi from fulltext where ft_verdict is not null")}
    sides = {}
    for dk in dkeys:
        d = docs.get(dk)
        doi = ((d["doi"] or "").lower() if d else "") or resolved.get(dk) or f"gi:{dk}"
        sides[dk] = doi
    works = work_records(db, [d for d in sides.values()])
    cands, skipped = [], {"retracted": 0, "measured": 0, "both held": 0, "no lead row": 0, "held filter": 0}
    for r in pool:
        L = lead.get(int(r["pair_id"]))
        if not L:
            skipped["no lead row"] += 1
            continue
        if L["tier"] in (1, 3) or (L["retraction_watch"] or "").strip():
            skipped["retracted"] += 1
            continue
        da, db_ = sides[L["dkey_a"]], sides[L["dkey_b"]]
        if tuple(sorted((da, db_))) in measured:
            skipped["measured"] += 1
            continue
        ha = da in have or f"gi:{L['dkey_a']}" in have
        hb = db_ in have or f"gi:{L['dkey_b']}" in have
        if ha and hb:
            skipped["both held"] += 1
            continue
        held = "a" if ha else "b" if hb else ""
        if (args.held == "one" and not held) or (args.held == "neither" and held):
            skipped["held filter"] += 1
            continue
        wa, wb = works.get(da), works.get(db_)
        ta = clean((wa or {}).get("title") or (docs.get(L["dkey_a"]) or {"title": ""})["title"])
        tb = clean((wb or {}).get("title") or (docs.get(L["dkey_b"]) or {"title": ""})["title"])
        ya, yb = year_of(wa, docs.get(L["dkey_a"])), year_of(wb, docs.get(L["dkey_b"]))
        copying = "b" if ya and yb and ya < yb else "a" if ya and yb and yb < ya else ""
        cands.append({"pair_id": int(r["pair_id"]), "probability": float(r["probability"]), "gi_pct": r["gi_pct"],
                      "abstracts": r["abstracts"], "pub_group": r["pub_group"], "doi_a": da, "doi_b": db_,
                      "dkey_a": L["dkey_a"], "dkey_b": L["dkey_b"], "title_a": ta, "title_b": tb,
                      "year_a": ya or "", "year_b": yb or "", "copying": copying, "held": held,
                      "survey_a": is_survey(wa, ta), "survey_b": is_survey(wb, tb),
                      "shared_name": shared_name(wa, wb, docs.get(L["dkey_a"]), docs.get(L["dkey_b"]))})
    log.info("kept %d; left out: %s", len(cands), ", ".join(f"{k} {v}" for k, v in skipped.items() if v))
    copying_dois = {c[f"doi_{s}"] for c in cands for s in ("a", "b") if c["copying"] in ("", s)}
    west = western_evidence(db, copying_dois)
    nauth = {}
    for ch in chunks(sorted(d for d in copying_dois if d.startswith("10."))):
        nauth.update(db.execute(f"select doi, count(*) from oa_authorships where doi in ({qs(ch)}) group by doi",
                                ch).fetchall())
    for c in cands:
        best = (len(WEST_LEVELS), 1, "", "", 0)
        for s in ("a", "b"):
            if c["copying"] in ("", s):
                lvl, cc, det = west.get(c[f"doi_{s}"], ("unknown", "", "no DOI: no author data"))
                key = (WEST_LEVELS.index(lvl), int(cc != "US"), cc, det, nauth.get(c[f"doi_{s}"], 0))
                best = min(best, key)
        c["western"], c["west_country"], c["west_detail"], c["n_authors"] = (WEST_LEVELS[best[0]], best[2],
                                                                             best[3], best[4])
        if not c["copying"]:
            c["west_detail"] += " (order unknown: both sides counted)"
        c["big7"] = int(c["pub_group"] == "top")
        c["same_title"] = int(title_similarity(c["title_a"], c["title_b"]) >= SAME_TITLE)
        c["_key"] = (c["shared_name"] == 1, best[0], best[1], int(not c["held"]), int(not c["copying"]),
                     c["same_title"],
                     int(bool(c["survey_a"] or c["survey_b"])), -int(c["probability"] * 10),
                     int(c["pub_group"] != "top"), -c["probability"])
    if args.western_only:
        cands = [c for c in cands if c["western"] in ("byline", "verified", "possible")]
    cands.sort(key=lambda c: c["_key"])
    OUT.mkdir(parents=True, exist_ok=True)
    with open(CANDIDATES, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=CAND_FIELDS, delimiter="\t", extrasaction="ignore")
        w.writeheader()
        for n, c in enumerate(cands, 1):
            w.writerow({**c, "rank": n})
    counts = {}
    for c in cands:
        k = (c["western"], "US" if c["west_country"] == "US" else "")
        counts[k] = counts.get(k, 0) + 1
    for lvl in WEST_LEVELS:
        log.info("  %-9s US %6d  other %6d", lvl, counts.get((lvl, "US"), 0), counts.get((lvl, ""), 0))
    log.info("held: one %d, neither %d; surveys (either side) %d -> %s", sum(1 for c in cands if c["held"]),
             sum(1 for c in cands if not c["held"]), sum(1 for c in cands if c["survey_a"] or c["survey_b"]),
             CANDIDATES)


def load_candidates():
    if not CANDIDATES.exists():
        sys.exit(f"no {CANDIDATES}: run select first")
    with open(CANDIDATES, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


# ---------------------------------------------------------------- evidence
def index_samples(dkeys, docs):
    """{dkey: np.array of the index's sampled 5-gram hashes}, cached in SAMPLES/; one pass over the shards that
    hold the documents not cached yet."""
    SAMPLES.mkdir(parents=True, exist_ok=True)
    out, need = {}, {}
    for dk in dkeys:
        f = SAMPLES / f"{dk}.npy"
        if f.exists():
            out[dk] = np.load(f)
        elif docs.get(dk) is not None and docs[dk]["slice"] is not None:
            need.setdefault(int(docs[dk]["slice"]), []).append(dk)
    for shard, dks in sorted(need.items()):
        d = gi_db.shard_dir(shard)
        names = np.load(d / "docs_dkey.npy", mmap_mode="r")
        want = np.array([k.encode() for k in dks], dtype=names.dtype)
        ids = np.nonzero(np.isin(names, want))[0]
        id_to_dk = {int(i): names[i].decode() for i in ids}
        idarr = np.array(sorted(id_to_dk), dtype=np.uint32)
        found = {k: [] for k in dks}
        t0 = time.time()
        for part in sorted(d.glob("part_*.bin")):
            a = np.fromfile(part, dtype=REC)
            m = a[np.isin(a["d"], idarr)]
            for doc_id in np.unique(m["d"]):
                found[id_to_dk[int(doc_id)]].append(m["h"][m["d"] == doc_id])
        for k, parts in found.items():
            arr = np.unique(np.concatenate(parts)) if parts else np.zeros(0, dtype=np.uint64)
            np.save(SAMPLES / f"{k}.npy", arr)
            out[k] = arr
        log.info("  shard %d: %d documents' samples read in %.0f s", shard, len(dks), time.time() - t0)
    return out


_NLP = None


def nlp():
    global _NLP
    if _NLP is None:
        import spacy
        _NLP = spacy.load("en_core_web_sm", disable=["parser", "ner"])
        _NLP.max_length = 5_000_000
    return _NLP


def pdf_text(path):
    import pymupdf as fitz
    with fitz.open(path) as doc:
        return "\n".join(p.get_text() for p in doc)


def gi_grams(text):
    """(tokens, {hash: [token index]}) for the text's sampled 5-grams, made the index's way (gi_emulate.py): spaCy
    lemma, lower case, no punctuation inside, first and last token not a stopword; kept when hash % RATE == 0."""
    doc = nlp()(text)
    toks = [(t.lemma_.lower().strip(), t.is_stop, t.is_punct or t.is_space or not t.lemma_.strip(), t.idx,
             t.idx + len(t.text)) for t in doc]
    pos = {}
    for i in range(len(toks) - 4):
        span = toks[i:i + 5]
        if any(t[2] for t in span) or span[0][1] or span[-1][1]:
            continue
        h = int.from_bytes(hashlib.blake2b(" ".join(t[0] for t in span).encode(), digest_size=8).digest(), "little")
        if h % RATE == 0:
            pos.setdefault(h, []).append(i)
    return toks, pos


def text_check(path, own, shared):
    """The held paper's text check: where the index's shared 5-grams fall in it (passages), and own_match."""
    text = pdf_text(path)
    if len(text.split()) < 200:
        return {"error": f"the PDF has {len(text.split())} words of text (scanned?)"}
    toks, pos = gi_grams(text)
    mid = len(text) * 0.4
    refs = [m.start() for m in REFS_HEADING.finditer(text) if m.start() >= mid]
    refs_at = refs[-1] if refs else None
    hits = sorted(i for h in shared if h in pos for i in pos[h])
    found = sum(1 for h in shared if h in pos)
    passages = []
    for i in hits:
        if passages and i - passages[-1]["last"] <= MERGE_GAP:
            passages[-1]["last"], passages[-1]["hits"] = i, passages[-1]["hits"] + 1
        else:
            passages.append({"first": i, "last": i, "hits": 1})
    out_p = []
    for p in passages:
        a, b = toks[p["first"]][3], toks[min(p["last"] + 4, len(toks) - 1)][4]
        ctx_a, ctx_b = max(0, a - 200), min(len(text), b + 200)
        out_p.append({"hits": p["hits"], "words": len(text[a:b].split()), "at_pct": round(100 * a / len(text)),
                      "in_references": bool(refs_at is not None and a >= refs_at),
                      "text": " ".join(text[a:b].split())[:1500],
                      "context_before": " ".join(text[ctx_a:a].split()), "context_after": " ".join(text[b:ctx_b].split())})
    total = sum(p["hits"] for p in out_p) or 1
    out_p.sort(key=lambda p: -p["hits"])
    return {"words": len(text.split()), "references_heading_at_pct": round(100 * refs_at / len(text)) if refs_at else None,
            "index_shared_samples": len(shared), "found_in_held_text": found,
            "found_pct": round(100 * found / len(shared), 1) if shared else None,
            "own_match_pct": round(100 * sum(1 for h in own if h in pos) / len(own), 1) if len(own) else None,
            "hits_in_references_pct": round(100 * sum(p["hits"] for p in out_p if p["in_references"]) / total),
            "passages_total": len(out_p), "passages": out_p[:MAX_PASSAGES],
            "page1": " ".join(text[:2500].split())}


def held_path(db, dkey, doi):
    r = db.execute("select local_path from local_pdfs where dkey = ?", (dkey,)).fetchone()
    if not r and doi and doi.startswith("10."):
        r = db.execute("select local_path from local_pdfs where lower(doi) = ?", (doi,)).fetchone()
    if r and Path(r[0]).exists():
        return r[0]
    for f in db.execute("select * from fulltext where (lower(doi_a) = ? or lower(doi_b) = ?) and library is not null",
                        (doi, doi)):
        side = "a" if (f["doi_a"] or "").lower() == doi else "b"
        if not f[f"paper_{side}"] or not Path(f["library"]).exists():
            continue
        lib = sqlite3.connect(f"file:{f['library']}?mode=ro", uri=True)
        p = lib.execute("select file_path from papers where id = ?", (f[f"paper_{side}"],)).fetchone()
        if p:
            fp = Path(p[0]) if Path(p[0]).is_absolute() else Path(f["library"]).parent / p[0]
            if fp.exists():
                return str(fp)
    return None


def side_meta(db, doi, doc, work):
    m = {"doi": doi, "index_record": {k: clean(doc[k]) for k in ("title", "author", "journal", "pub_date",
                                                                  "meta_source")} if doc else None}
    if work:
        loc = (work.get("primary_location") or {}).get("source") or {}
        m["openalex"] = {
            "title": clean(work.get("title")), "year": work.get("publication_year"), "type": work.get("type"),
            "language": work.get("language"), "venue": loc.get("display_name"),
            "publisher": loc.get("host_organization_name"), "is_retracted": work.get("is_retracted"),
            "cited_by": work.get("cited_by_count"),
            "topic": ((work.get("primary_topic") or {}).get("display_name")),
            "field": (((work.get("primary_topic") or {}).get("field") or {}).get("display_name")),
            "authors": [{"name": (a.get("author") or {}).get("display_name"),
                         "institutions": [f"{i.get('display_name')} ({i.get('country_code')})"
                                          for i in a.get("institutions") or []]}
                        for a in (work.get("authorships") or [])[:15]],
            "n_authors": len(work.get("authorships") or [])}
        if doc and doc["title"]:
            m["index_title_vs_doi_title"] = round(difflib.SequenceMatcher(
                None, clean(doc["title"]).lower(), clean(work.get("title")).lower()).ratio(), 2)
    elif doi.startswith("10."):
        m["openalex"] = "no OpenAlex record cached"
    cr = db.execute("select raw from crossref_works where doi = ?", (doi,)).fetchone()
    if cr and cr[0]:
        c = json.loads(cr[0])
        m["crossref"] = {"type": c.get("type"), "container": (c.get("container-title") or [None])[0],
                         "publisher": c.get("publisher"), "updates": [u.get("type") for u in c.get("update-to") or []],
                         "subject": c.get("subject")}
    ab = db.execute("select abstract from abstracts where doi = ?", (doi,)).fetchone()
    m["abstract"] = clean(ab[0])[:3000] if ab and ab[0] else None
    return m


def wanted(c, args):
    """The --held / --western / --skip-shared-name filters of evidence and review."""
    if args.held == "one" and not c["held"] or args.held == "neither" and c["held"]:
        return False
    if args.western and c["western"] not in args.western:
        return False
    return not (args.skip_shared_name and c["shared_name"] == "1")


def cmd_evidence(args):
    db = ro_db()
    cands = load_candidates()
    PACKETS.mkdir(parents=True, exist_ok=True)
    todo = [c for c in cands if wanted(c, args) and not (PACKETS / f"{c['pair_id']}.json").exists()][:args.limit]
    if not todo:
        log.info("every candidate in the first --limit already has a packet")
        return
    dkeys = {c[k] for c in todo for k in ("dkey_a", "dkey_b")}
    docs = doc_rows(db, dkeys)
    works = work_records(db, [c[f"doi_{s}"] for c in todo for s in "ab"])
    log.info("%d packets to build; reading index samples", len(todo))
    samples = index_samples(dkeys, docs)
    for n, c in enumerate(todo, 1):
        sa, sb = samples.get(c["dkey_a"], np.zeros(0, np.uint64)), samples.get(c["dkey_b"], np.zeros(0, np.uint64))
        shared = set(np.intersect1d(sa, sb).tolist())
        pk = {"pair_id": int(c["pair_id"]), "candidate": {k: c[k] for k in CAND_FIELDS if k in c},
              "index": {"samples_a": len(sa), "samples_b": len(sb), "shared_samples": len(shared),
                        "gi_pct": c["gi_pct"], "probability": c["probability"]},
              "abstract_check": None, "a": side_meta(db, c["doi_a"], docs.get(c["dkey_a"]), works.get(c["doi_a"])),
              "b": side_meta(db, c["doi_b"], docs.get(c["dkey_b"]), works.get(c["doi_b"])), "held_text": None}
        lo, hi = sorted((c["doi_a"], c["doi_b"]))
        ac = db.execute("select verdict, longest_run, containment5 from abstract_checks where pair_lo = ? and "
                        "pair_hi = ?", (lo, hi)).fetchone()
        pk["abstract_check"] = dict(ac) if ac else None
        if c["held"]:
            s = c["held"]
            path = held_path(db, c[f"dkey_{s}"], c[f"doi_{s}"])
            if path:
                own = samples.get(c[f"dkey_{s}"], np.zeros(0, np.uint64))
                try:
                    pk["held_text"] = {"side": s, **text_check(path, set(own.tolist()), shared)}
                except Exception as exc:                  # a broken PDF shouldn't stop the batch
                    pk["held_text"] = {"side": s, "error": f"{type(exc).__name__}: {exc}"}
            else:
                pk["held_text"] = {"side": s, "error": "held, but no PDF path found"}
        (PACKETS / f"{c['pair_id']}.json").write_text(json.dumps(pk, ensure_ascii=False, indent=1), encoding="utf-8")
        ht = pk["held_text"] or {}
        log.info("  %d/%d pair %s: shared %d, held %s found %s%%, own %s%%, refs %s%%", n, len(todo), c["pair_id"],
                 len(shared), ht.get("side", "-"), ht.get("found_pct"), ht.get("own_match_pct"),
                 ht.get("hits_in_references_pct"))


# ---------------------------------------------------------------- review (sub-agents)
PROMPT = """You are triaging a possible case of copied text between two academic papers, to decide whether the user
should spend effort getting a paper we do not have (paywalled: by library or browser, by hand). The user only wants
cases worth that effort: the copying (later) paper's author really at a US or other Western university (Europe,
US, Canada, Japan, Australia, New Zealand), and a case that is likely real. Below is an evidence packet built by
code. Read it critically; you may use WebSearch / WebFetch to check a paper's landing page, its abstract, or an
author's institution, but keep it short (a few lookups at most). Do not try to download papers.

How to read the packet:
- "index" is the General Index's own evidence: both documents' sampled 5-grams (lemmatized: "is applied" -> "be
  apply"), how many they share, and gi_pct (the larger share of a document's sampled 5-grams found in the other).
- "held_text" (when we hold one PDF) shows where the shared 5-grams fall in the held paper: passages with their
  text, hits per passage, whether they are in the references. found_pct is how many of the shared samples were
  found in the held text (lemmatization differences keep it below 100 even for a perfect match; compare it with
  own_match_pct, the held paper's own samples found in its own text). own_match_pct near 0 means the PDF we hold
  is not the document the index has; found_pct far below own_match_pct means the shared text is mostly not in
  this PDF.
- "a"/"b": each paper's metadata from OpenAlex, Crossref and the index's own record. index_title_vs_doi_title
  well below 1 can mean the index attached the wrong DOI to its document.
- "candidate.copying" is the later paper ('a'/'b'; empty: unknown order). "candidate.western" is code's best
  guess at a Western tie of a copying-side author: byline (institution printed on the paper) > verified (an
  author check) > possible (OpenAlex/ORCID current institution, often a different person with the same name) >
  unknown > none, with "west_detail".

Judge:
1. real_text: are the shared passages real prose of the paper (introduction, methods, results, discussion
   text that someone wrote) as opposed to references, standard boilerplate (licence, ethics, funding,
   copyright, journal furniture), tables / numbers, or very common phrasing? Values: "real prose", "mixed",
   "references", "boilerplate", "tables", "can't tell" (e.g. neither paper held: then judge from abstracts,
   titles and the index numbers, and say so).
2. metadata_ok: does the missing paper's metadata make sense for this pair: a real paper with a plausible venue
   and year, a title and abstract on the same topic as the shared passages / the other paper, the index's
   record agreeing with the DOI's record, not a retraction notice / erratum / book front matter / conference
   proceedings volume. "yes", "no" or "unsure", with why.
3. survey: is either paper a survey, review, overview or tutorial? ("a", "b", "both", "neither")
4. western: is a copying-side author really at a Western institution? "confirmed" (on the byline, or you verified
   the person), "likely", "no", "unknown". Name the author and institution. A "possible" tie needs checking: is
   this the same person (field, co-authors, publication history), or a namesake?
5. shared_authors: compare every author name on the two papers (OpenAlex lists, the index's own author lists,
   the held paper's byline on page 1), surnames and initials. Name any person on both. The user leaves out
   pairs whose two papers share an author: that is reuse of one's own work, a different question.
6. get: should the user get the missing paper(s)? "yes" (likely a real case, Western copying author, no shared
   author), "maybe", or "no" (and always "no" when the papers share an author). confidence: "high", "medium"
   or "low" that this is a real case of copying by different authors.

End your reply with ONLY one JSON object, no code fence:
{{"real_text": "...", "metadata_ok": "...", "survey": "...", "western": "...", "western_who": "author, institution (country), basis",
"shared_authors": "names, or none", "get": "...", "confidence": "...", "copying_side": "a|b|unknown", "reason": "two or three sentences a person can act on",
"checks_done": "what you looked up, if anything"}}

Packet:
{packet}
"""


LIMIT_HIT = re.compile(r"usage limit|limit reached|rate.?limit|hit your limit|out of extra usage", re.I)


def verdict_from(text):
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return None
    for end in range(len(m.group(0)), 0, -1):            # tolerate trailing text after the object
        try:
            return json.loads(m.group(0)[:end])
        except ValueError:
            continue
    return None


def run_agent(pair_id, model, claude="claude"):
    import gi_review_cli
    packet = (PACKETS / f"{pair_id}.json").read_text(encoding="utf-8")
    cmd = [claude, "-p", PROMPT.format(packet=packet), "--model", model, "--output-format", "json",
           "--permission-mode", "dontAsk", "--allowedTools", "WebSearch", "WebFetch"]
    t0 = time.time()
    res = subprocess.run(cmd, capture_output=True, text=True, env=gi_review_cli.agent_env(), timeout=1800,
                         cwd=OUT)
    try:
        out = json.loads(res.stdout)
    except ValueError:
        return pair_id, None, f"no JSON from claude (exit {res.returncode}): {res.stderr[-400:]}", 0, time.time() - t0
    if out.get("is_error") or LIMIT_HIT.search(str(out.get("result") or "")[:300]):
        return pair_id, None, f"claude error: {str(out.get('result'))[:400]}", out.get("total_cost_usd") or 0, \
            time.time() - t0
    return pair_id, verdict_from(out.get("result")), out.get("result"), out.get("total_cost_usd") or 0, \
        time.time() - t0


def cmd_review(args):
    import gi_review_cli
    tdb = triage_db()
    done = {r[0] for r in tdb.execute("select pair_id from agent_triage")}
    todo = [int(c["pair_id"]) for c in load_candidates()
            if wanted(c, args) and (PACKETS / f"{c['pair_id']}.json").exists() and int(c["pair_id"]) not in done
            ][:args.limit]
    log.info("%d packets to review (model %s, %d at a time)", len(todo), args.model, args.parallel)
    if args.dry_run:
        if todo:
            print(PROMPT.format(packet=(PACKETS / f"{todo[0]}.json").read_text(encoding="utf-8"))[:6000])
        return
    if not todo:
        return
    why = gi_review_cli.subscription_problem()
    if why:
        sys.exit(f"not starting agents: {why}")
    total, stopped = 0.0, False
    with ThreadPoolExecutor(args.parallel) as pool:
        futs = [pool.submit(run_agent, p, args.model) for p in todo]
        for f in as_completed(futs):
            pid, v, raw, cost, secs = f.result()
            if v is None and LIMIT_HIT.search(raw or ""):
                log.error("usage limit reached (%s): stopping; finished pairs are kept", (raw or "")[:200])
                for g in futs:
                    g.cancel()
                stopped = True
                continue
            total += cost
            if v is None:
                log.warning("pair %s: no verdict (%s)", pid, (raw or "")[:300])
                continue
            tdb.execute("insert or replace into agent_triage values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (pid, args.model, v.get("get"), v.get("confidence"), v.get("real_text"), v.get("metadata_ok"),
                         v.get("western"), v.get("survey"), v.get("reason"), json.dumps(v, ensure_ascii=False), cost,
                         round(secs), datetime.datetime.now().isoformat(timespec="seconds")))
            tdb.commit()
            log.info("pair %s: get %s (%s), text %s, western %s, $%.2f, %.0fs", pid, v.get("get"), v.get("confidence"),
                     v.get("real_text"), v.get("western"), cost, secs)
    log.info("done: %d reviewed, $%.2f API-equivalent (claude.ai subscription usage, not billed)", len(todo), total)
    if stopped:
        sys.exit(3)


# ---------------------------------------------------------------- worklist
GET_RANK = {"yes": 0, "maybe": 1, None: 2, "": 2, "no": 3}
CONF_RANK = {"high": 0, "medium": 1, "low": 2}


def write_xlsx(path, fields, rows):
    """The worklist as .xlsx, each row's "_links" ({column: url}) as real hyperlinks (gi_unobtainable_sort.py's
    layout, with this list's columns)."""
    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook()
    ws = wb.active
    ws.title = "worklist"
    ws.append(fields)
    ws.freeze_panes = "A2"
    link = Font(color="0563C1", underline="single")
    col = {f: i + 1 for i, f in enumerate(fields)}
    for n, r in enumerate(rows, 2):
        ws.append([r.get(f, "") for f in fields])
        for f, url in r["_links"].items():
            c = ws.cell(row=n, column=col[f])
            c.hyperlink, c.font = url, link
    for f, w in (("doi", 28), ("copied_doi", 28), ("title", 50), ("copied_title", 50), ("western_detail", 45),
                 ("agent_reason", 70)):
        ws.column_dimensions[ws.cell(row=1, column=col[f]).column_letter].width = w
    wb.save(path)


def cmd_worklist(args):
    import gi_unobtainable_sort as gus
    db = ro_db()
    have = gus.held_dois(db)
    tdb = triage_db()
    verdicts = {r["pair_id"]: r for r in tdb.execute("select * from agent_triage")}
    rows = []
    for c in load_candidates():
        v = verdicts.get(int(c["pair_id"]))
        if args.drop_skipped and v and v["get"] == "no":
            continue
        if args.reviewed_only and not v:
            continue
        cs = c["copying"] or "b"
        es = "a" if cs == "b" else "b"
        need = {s: not (c[f"doi_{s}"] in have or f"gi:{c[f'dkey_{s}']}" in have) for s in "ab"}
        held = c["held"]
        r = {"doi": c[f"doi_{cs}"] if need[cs] else "", "copied_doi": c[f"doi_{es}"] if need[es] else "",
             "agent_get": v["get"] if v else "", "agent_confidence": v["confidence"] if v else "",
             "real_text": v["real_text"] if v else "", "metadata_ok": v["metadata_ok"] if v else "",
             "western": (v["western"] if v else "") or "", "western_code": c["western"],
             "country": c["west_country"], "western_detail": c["west_detail"],
             "survey": "yes" if c["survey_a"] == "1" or c["survey_b"] == "1" else "",
             "big7": "yes" if c["big7"] == "1" else "", "score": c["probability"],
             "title": c[f"title_{cs}"], "copied_title": c[f"title_{es}"],
             "year": c[f"year_{cs}"], "copied_year": c[f"year_{es}"],
             "order_known": "yes" if c["copying"] else "no", "have_pdf": {"": "neither", cs: "copying",
                                                                          es: "copied"}.get(held, held),
             "agent_reason": v["reason"] if v else "", "pair_id": c["pair_id"], "_links": {}}
        for f, s in (("doi", cs), ("copied_doi", es)):
            if r[f]:
                url = gus.doi_url(r[f])
                if url:
                    r["_links"][f] = url
        for f, s in (("title", cs), ("copied_title", es)):
            if need[s] and r[f]:
                r["_links"][f] = gus.google_url(r[f])
        r["_key"] = (GET_RANK.get(r["agent_get"], 2), CONF_RANK.get(r["agent_confidence"], 3),
                     c.get("shared_name") == "1",
                     WEST_LEVELS.index(c["western"]), int(c["west_country"] != "US"), int(not c["held"]),
                     int(not c["copying"]),
                     int(c.get("same_title") == "1"), int(bool(r["survey"])), -int(float(c["probability"]) * 10),
                     int(not r["big7"]), -float(c["probability"]))
        rows.append(r)
    rows.sort(key=lambda r: r["_key"])
    if args.limit:
        rows = rows[:args.limit]
    fields = [k for k in rows[0] if not k.startswith("_")] if rows else []
    out = OUT / "worklist.csv"
    with open(out, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    write_xlsx(out.with_suffix(".xlsx"), fields, rows)
    by = {}
    for r in rows:
        by[r["agent_get"] or "not reviewed"] = by.get(r["agent_get"] or "not reviewed", 0) + 1
    log.info("%d rows (%s) -> %s (+ .xlsx)", len(rows), ", ".join(f"{k} {n}" for k, n in by.items()), out)


def cmd_show(args):
    c = next((c for c in load_candidates() if c["pair_id"] == str(args.pair_id)), None)
    if not c:
        sys.exit(f"pair {args.pair_id} is not a candidate")
    for k in CAND_FIELDS:
        print(f"{k:14} {c.get(k)}")
    f = PACKETS / f"{args.pair_id}.json"
    if f.exists():
        pk = json.loads(f.read_text(encoding="utf-8"))
        print("\nindex:", pk["index"], "\nabstract check:", pk["abstract_check"])
        ht = pk.get("held_text") or {}
        print("held text:", {k: v for k, v in ht.items() if k not in ("passages", "page1")})
        for p in ht.get("passages", [])[:5]:
            print(f"  [{p['hits']} hits, {p['words']} words, at {p['at_pct']}%{', refs' if p['in_references'] else ''}]"
                  f" {p['text'][:300]}")
    v = triage_db().execute("select * from agent_triage where pair_id = ?", (args.pair_id,)).fetchone()
    if v:
        print("\nagent:", json.dumps(json.loads(v["verdict"]), indent=1, ensure_ascii=False))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="command", required=True)
    p = sub.add_parser("select")
    p.add_argument("--min-p", type=float, default=0.1)
    p.add_argument("--held", choices=["one", "neither", "any"], default="any")
    p.add_argument("--western-only", action="store_true")
    filters = argparse.ArgumentParser(add_help=False)
    filters.add_argument("--held", choices=["one", "neither", "any"], default="any")
    filters.add_argument("--western", nargs="+", choices=WEST_LEVELS, help="only these western levels")
    filters.add_argument("--skip-shared-name", action="store_true", help="leave out pairs with a surname match")
    p = sub.add_parser("evidence", parents=[filters])
    p.add_argument("--limit", type=int, default=50)
    p = sub.add_parser("review", parents=[filters])
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--parallel", type=int, default=3)
    p.add_argument("--model", default="sonnet")
    p.add_argument("--dry-run", action="store_true")
    p = sub.add_parser("worklist")
    p.add_argument("--drop-skipped", action="store_true", help="leave out pairs the agent said not to get")
    p.add_argument("--reviewed-only", action="store_true")
    p.add_argument("--limit", type=int, default=0, help="only the first N rows (0: all)")
    p = sub.add_parser("show")
    p.add_argument("pair_id", type=int)
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    {"select": cmd_select, "evidence": cmd_evidence, "review": cmd_review, "worklist": cmd_worklist,
     "show": cmd_show}[args.command](args)


if __name__ == "__main__":
    main()
