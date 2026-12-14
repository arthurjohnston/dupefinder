"""Score every General Index lead above an overlap floor that we have no full-text verdict for, without the PDFs:
OpenAlex work records, abstracts, the abstract check, a shared-author check, then gi_lead_score.py's probability.

The aim is a list of likely cases that is worth publishing as leads even where the articles are paywalled.
Everything is cached in gi.sqlite3 and each step skips what is already done, so steps can be re-run or run apart.
Files go to data/score_pool/ (git-ignored with data/).

  select     the pool: primary leads in tiers 2 and 4 (tier 5 has an unidentified side; 1 and 3 are already
             retracted) whose larger GI 5-gram share is at least --min-pct, minus pairs with a full-text verdict
             -> pool_<pct>.tsv
  works      OpenAlex work records (gi_metadata.py: type, year, topics, abstract, authorships, OA locations) for
             every pool DOI without one, 50 a call at ~$0.0001 (9,417 calls for the 40% pool on 2026-12-10).
             --max-calls caps a run; the free daily allowance is 10,000.
  abstracts  copies the abstracts in those records into the abstracts cache; with --fill also asks Europe PMC,
             Crossref and Semantic Scholar for the rest (free, slow: hours for hundreds of thousands of DOIs);
             then the abstract check for every pair with both abstracts and no verdict yet (gi_abstract_fill.py)
  score      gi_lead_score.py's probability for every pair (None for hubs), plus shared_author from OpenAlex's
             bylines -> scores_<pct>.tsv, most likely first, and a summary. A shared-author pair is reuse of
             one's own work, not a lead: the model never saw one (its training pairs have no byline overlap),
             so their probability means nothing. 'id' is a shared OpenAlex author id; 'name' the same full name
             under two ids (OpenAlex splits people; in a 2,000-pair sample all 6 looked like one person)
  oa         after score: the scored leads (hubs and shared-author pairs left out) whose two papers both have
             an open-access copy per OpenAlex -> oa_pairs_<pct>.txt, likeliest first, one pair_id a line, for
             `gi_verify.py select --run NAME --pairs FILE` (then gi_verify.sh): measuring those is better
             evidence than any prediction. About 14% of the 40% pool in a sample.

Usage: gi_score_pool.py select [--min-pct 40]
       gi_score_pool.py works [--min-pct 40] [--max-calls 10000]
       gi_score_pool.py abstracts [--min-pct 40] [--fill]
       gi_score_pool.py score [--min-pct 40]
       gi_score_pool.py oa [--min-pct 40]
"""
import argparse
import csv
import json
import logging
import re
import sqlite3
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime

import gi_abstract_check as gac
import gi_abstract_fill
import gi_db
import gi_lead_score
import gi_metadata

log = logging.getLogger("gi_score_pool")
OUT = gi_db.DATA / "score_pool"
TIERS = (2, 4)


def pool_path(pct):
    return OUT / f"pool_{pct:g}.tsv"


def load_pool(pct):
    with open(pool_path(pct), newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def pool_dois(pool):
    return sorted({d for r in pool for d in (r["doi_a"], r["doi_b"]) if d.startswith("10.")})


def chunks(seq, n=900):
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def cmd_select(db, args):
    done = {(a, b) for a, b in db.execute("select pair_lo, pair_hi from fulltext where ft_verdict is not null")}
    rows = db.execute(f"""select l.pair_id, l.tier, lower(l.doi_a), lower(l.doi_b), l.pair_lo, l.pair_hi,
                                 max(p.pct_a, p.pct_b)
                          from leads l join pairs p using (pair_id)
                          where l.primary_pair = 1 and l.tier in ({','.join('?' * len(TIERS))})
                            and max(p.pct_a, p.pct_b) >= ?""", (*TIERS, args.min_pct)).fetchall()
    keep = [r for r in rows if (r[4], r[5]) not in done]
    OUT.mkdir(parents=True, exist_ok=True)
    with open(pool_path(args.min_pct), "w", newline="") as f:
        w = csv.writer(f, delimiter="\t")
        w.writerow(["pair_id", "tier", "doi_a", "doi_b", "pair_lo", "pair_hi", "gi_pct"])
        w.writerows(keep)
    print(f"{len(rows):,} leads at >= {args.min_pct:g}% in tiers {TIERS}; {len(rows) - len(keep):,} have a full-text "
          f"verdict; {len(keep):,} -> {pool_path(args.min_pct)}")


def cmd_works(db, args):
    dois = pool_dois(load_pool(args.min_pct))
    meta = gi_metadata.Metadata(db, argparse.Namespace(max_calls=args.max_calls, workers=4,
                                                       email=gi_metadata.CONTACT_EMAIL))
    meta.works(dois)
    print(f"{len(dois):,} pool DOIs; {meta.oa.calls:,} OpenAlex calls this run (cap {args.max_calls:,})")


def records(db, dois):
    """Yields (doi, record) for the DOIs with a cached OpenAlex work record."""
    for ch in chunks(dois):
        for d, raw in db.execute(f"select doi, raw from oa_work_records where raw is not null and doi in "
                                 f"({','.join('?' * len(ch))})", ch):
            yield d, json.loads(raw)


def cmd_abstracts(db, args):
    pool = load_pool(args.min_pct)
    dois = pool_dois(pool)
    gi_abstract_fill.ensure_source_column(db)
    have = set(gi_abstract_fill.have(db, dois))
    copied = {}
    for d, w in records(db, [d for d in dois if d not in have]):
        t = gac.abstract_text(w.get("abstract_inverted_index"))
        if len(gac.to.words(t)) >= gac.MIN_WORDS:
            copied[d] = t
    gi_abstract_fill.store(db, copied, "openalex record")
    if args.fill:
        need = [d for d in dois if d not in have and d not in copied]
        # OpenAlex has already answered for every DOI with a work record row (found or not): ask it only about
        # DOIs `works` hasn't reached, else it re-asks every record that simply has no abstract
        recorded = set()
        for ch in chunks(need):
            recorded.update(r[0] for r in db.execute(
                f"select doi from oa_work_records where doi in ({','.join('?' * len(ch))})", ch))
        gi_abstract_fill.openalex(db, [d for d in need if d not in recorded])
        gi_abstract_fill.fill(db, need, ask_openalex=False)
    checked = {(a, b) for a, b in db.execute("select pair_lo, pair_hi from abstract_checks")}
    leads = {}
    for ch in chunks([int(r["pair_id"]) for r in pool]):
        leads.update(db.execute(f"select pair_id, abstracts from leads where pair_id in ({','.join('?' * len(ch))})", ch))
    todo = [(r["doi_a"], r["doi_b"]) for r in pool
            if leads.get(int(r["pair_id"])) == "not checked" and (r["pair_lo"], r["pair_hi"]) not in checked
            and r["doi_a"].startswith("10.") and r["doi_b"].startswith("10.")]
    tally = gi_abstract_fill.check_pairs(db, todo, f"score_pool {datetime.now():%Y-%m-%d}")
    print(f"{len(copied):,} abstracts copied from OpenAlex records; {len(todo):,} pairs to check: "
          + ", ".join(f"{k} {v:,}" for k, v in tally.items()))


def oa_url(w):
    """A PDF or landing-page URL of an open-access copy from an OpenAlex record, or ''."""
    best = w.get("best_oa_location") or {}
    if best.get("pdf_url") or best.get("landing_page_url"):
        return best.get("pdf_url") or best.get("landing_page_url")
    if (w.get("open_access") or {}).get("is_oa"):
        return (w.get("open_access") or {}).get("oa_url") or ""
    return ""


def cmd_oa(db, args):
    """Run after `score`: the list leaves out hubs and shared-author pairs and puts the likeliest cases first,
    since there are far more open-access pairs than one retrieval run should take."""
    pool = load_pool(args.min_pct)
    scores = OUT / f"scores_{args.min_pct:g}.tsv"
    if not scores.exists():
        raise SystemExit(f"{scores} is missing: run `score` first")
    with open(scores, newline="") as f:
        ranked = [r for r in csv.DictReader(f, delimiter="\t") if not r["excluded"]]   # most likely first
    oa = {d for d, w in records(db, pool_dois(pool)) if oa_url(w)}
    both = [r for r in ranked if r["doi_a"] in oa and r["doi_b"] in oa]
    one = sum(1 for r in ranked if (r["doi_a"] in oa) != (r["doi_b"] in oa))
    path = OUT / f"oa_pairs_{args.min_pct:g}.txt"
    path.write_text("".join(f"{r['pair_id']}  # p={r['probability']}\n" for r in both))
    print(f"{len(ranked):,} scored leads: both papers open access {len(both):,} -> {path} (likeliest first); "
          f"one side only {one:,}")
    for t in (0.5, 0.3, 0.1):
        s = [float(r["probability"]) for r in both if float(r["probability"]) >= t]
        print(f"  both open access, p >= {t}: {len(s):,} pairs, expected cases {sum(s):,.0f}")


def norm_name(n):
    n = unicodedata.normalize("NFKD", n or "").encode("ascii", "ignore").decode().lower()
    return " ".join(re.sub(r"[^a-z ]", " ", n).split())


def bylines(db, dois):
    """{doi: (set of OpenAlex author ids, set of normalized full names of 2+ words)}."""
    out = defaultdict(lambda: (set(), set()))
    for ch in chunks(dois):
        for d, aid, name in db.execute(f"select doi, author_id, name from oa_authorships where doi in "
                                       f"({','.join('?' * len(ch))})", ch):
            ids, names = out[d]
            if aid:
                ids.add(aid)
            n = norm_name(name)
            if len(n.split()) >= 2:
                names.add(n)
    return out


def shared_author(by, a, b):
    """'id' / 'name' when the two papers' OpenAlex bylines share an author id / an exact full name, '' when
    not, None when either byline is missing."""
    if a not in by or b not in by:
        return None
    (ia, na), (ib, nb) = by[a], by[b]
    return "id" if ia & ib else "name" if na & nb else ""


def cmd_score(db, args):
    pool = load_pool(args.min_pct)
    ids = [int(r["pair_id"]) for r in pool]
    log.info("building inputs for %d pairs", len(ids))
    rows = gi_lead_score.pair_rows(db, ids)
    order = sorted(rows)
    probs = dict(zip(order, gi_lead_score.score([rows[i] for i in order])))
    by = bylines(db, pool_dois(pool))
    out = []
    for r in pool:
        pid = int(r["pair_id"])
        x = rows.get(pid)
        if not x:
            continue
        sa = shared_author(by, r["doi_a"], r["doi_b"])
        out.append({"probability": "" if probs[pid] is None else f"{probs[pid]:.3f}",
                    "excluded": "hub" if probs[pid] is None else "shared author" if sa else "",
                    "shared_author": {None: "unknown", "": "no"}.get(sa, sa), "pair_id": pid, "tier": r["tier"],
                    "gi_pct": r["gi_pct"], "abstracts": x["abstracts"], "pub_group": x["pub_group"],
                    "book": x["book"], "doi_a": r["doi_a"], "doi_b": r["doi_b"]})
    out.sort(key=lambda o: (o["excluded"] != "", -float(o["probability"] or 0)))
    path = OUT / f"scores_{args.min_pct:g}.tsv"
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, list(out[0]), delimiter="\t")
        w.writeheader()
        w.writerows(out)
    leads = [float(o["probability"]) for o in out if not o["excluded"]]
    print(f"{len(out):,} pairs -> {path}")
    print("excluded:", dict(Counter(o["excluded"] for o in out if o["excluded"])),
          "| shared author unknown (no OpenAlex byline):", sum(o["shared_author"] == "unknown" for o in out))
    print(f"leads: {len(leads):,}, expected medium/high cases {sum(leads):,.0f}")
    for t in (0.6, 0.5, 0.4, 0.3, 0.2, 0.1):
        s = [p for p in leads if p >= t]
        print(f"  >= {t}: {len(s):,} pairs, expected cases {sum(s):,.0f}")
    print("abstract check:", dict(Counter(o["abstracts"] for o in out if not o["excluded"])))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("command", choices=["select", "works", "abstracts", "oa", "score"])
    ap.add_argument("--min-pct", type=float, default=40)
    ap.add_argument("--max-calls", type=int, default=10_000, help="works: OpenAlex calls at most this run")
    ap.add_argument("--fill", action="store_true", help="abstracts: also ask Europe PMC, Crossref, Semantic Scholar")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    ro = args.command in ("select", "oa", "score")
    db = sqlite3.connect(f"file:{gi_db.DB_PATH}?mode=ro", uri=True, timeout=300) if ro else gi_db.connect()
    {"select": cmd_select, "works": cmd_works, "abstracts": cmd_abstracts, "oa": cmd_oa,
     "score": cmd_score}[args.command](db, args)


if __name__ == "__main__":
    sys.exit(main())
