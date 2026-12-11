"""Score General Index leads by how likely they are to become a medium/high-severity copying case, from the
index's own numbers plus the abstract check -- for leads whose full text we don't have (the unobtainable list).

Training set (export): every tier 2/4 lead checked in full text with both PDFs ('real overlap' / 'no real
overlap'). A hit is a real overlap with no byline overlap whose decision is 'problem' at severity medium or
high -- your review where there is one, the case agent's otherwise (results view). Real overlaps decided
'unsure' are left out. Written to data/lead_score_training.tsv; the export reads ~4,000 pairs through the
leads table and takes several minutes, so re-run it only when there are many new checked/reviewed pairs.

Features (features(), inputs from pair_rows() for training and scoring alike): the larger and smaller GI
5-gram share of the two documents, log shared sampled 5-grams, log of the smaller and larger document's
5-gram total, the share of shared 5-grams that are common phrases, the abstract check ('shared text' / 'no
shared text' / not checked), the copying (later) paper's publisher group (top: gi_preprints.TOP_PUBLISHERS /
another promoting major publisher / neither; the more prestigious side's when the order is unknown), whether
either side is a book or chapter (OpenAlex type or book-series source from gi_metadata.py's cached
oa_work_records, an ISBN-like DOI without one), and five from the index's own records (documents, leads):
how many leads the busier paper is in (hub), the gap between the two publication years, same journal, title
similarity, and whether either side's metadata is the text-extracted 2022 update. Model: scikit-learn
gradient-boosted trees (depth 3, 300 rounds, learning rate 0.05).

Hubs (is_hub()): a pair where either paper is in more than HUB_MAX (50) leads is left out of training and
scoring. Such a paper is a template, compilation, protocol or boilerplate: 0 hits in 76 training pairs
(2026-12-10), against 2.3% at 11-50 leads and 18-24% at 1-10. About 2% of the 40%-and-over pool. The count
comes from DEGREE_DB (`gi_lead_score.py degree`, rebuilt after gi_rank_leads.py rewrites leads).

Publisher group and book (added 2026-12-10): without them the score was a probability for ordinary journals
but not for top publishers. On the top-7 training pairs the old model predicted 8.8% hits against 2.8% real,
and its 0.5-0.7 band was 16% real: copying found in top-7 journals is mostly low severity (41 of 62 of your
non-retracted top-7 'copying' verdicts), and many high-scoring top-7 pairs were protocol volumes and eBook
chapters. With both features (5-fold CV, 4,151 pairs, 724 hits): AUC 0.906, was 0.892; top-7 predicted 3.2%
vs 2.8% real. Within top-7 the bands are thin (27 hits), so read a top-7 score as a rough probability. Current
figures by group are below.

The index features (added 2026-12-10, same day): each alone added 0.004-0.007 AUC; together 0.906 -> 0.921
and top-300 precision 72% -> 78%. With hubs then left out and group() fixed to agree with pair_priority()
(it had counted the 'debatable' publishers -- MDPI, Frontiers, Hindawi -- as major): 4,075 pairs, AUC 0.924,
top 100 81%, top 300 78%; by group, predicted vs real: top-7 3.4% vs 3.0%, other major 0.7% vs 0.5% (3 hits in
634), neither 26.8% vs 27.4%, books 11.3% vs 11.1%, 2022-update 45.7% vs 46.6%, publisher metadata 7.4% vs 7.3%. Same-year pairs were 3.5% hits and pairs 11+ years apart 3.9%, against
~8% between. The metadata source mattered for calibration: without it, publisher-metadata pairs scored 0.6+
were 52% real against 72% predicted, and 2022-update pairs were under-predicted (47% real vs 41%). 63% of the
40%-and-over pool has 2022-update metadata against 26% of training, so `cv` reports both groups.

Measured 2026-11-11 by 5-fold cross-validation on 4,143 pairs (739 hits, 18%): AUC 0.886, precision 75% in
the top 100, 71% top 300, 64% top 500, 54% top 1,000. For comparison, the abstract check x 20%-overlap-band
table: AUC 0.850; the index's numbers without the abstract check: AUC 0.771. Without the abstract check, high
index overlap mostly means a dud (60%+ with no shared abstract text: 1 real in 828); with it, high overlap
means the most severe cases (your graded 60%+ pairs: ~60% high severity, vs 9% under 20%).

The checked pairs were chosen by earlier runs (tiers, affiliation, stratified samples), not at random from
the unobtainable pool. Overall and per group the score matches the real rate in cross-validation (`cv`), but
the unobtainable pool may differ from the pairs we could fetch (paywalled vs open access), so it is a
probability for pairs like the training set, not a guarantee for the pool.

'not checked' (no abstract verdict, usually a missing abstract) is a category of its own and scores a little
below 'no shared text'. That looks like penalising missing data, but it is what the outcomes say. Tested
2026-12-10: an n-gram-only model for those pairs (trained on every pair, abstract columns dropped) predicted
14.1% hits on the 744 'not checked' training pairs against 3.9% real (the one model: 5.1%), and ranked them
worse (AUC 0.72 vs 0.78). A pair whose abstract is missing behaves like one whose abstracts share nothing, not
like an unknown, so don't route those pairs to a separate model. The fix for them is getting the abstract
(gi_abstract_fill.py), not rescoring.

Usage: gi_lead_score.py degree      (writes DEGREE_DB, leads per DOI; a few minutes)
       gi_lead_score.py export      (writes data/lead_score_training.tsv; needs DEGREE_DB)
       gi_lead_score.py cv          (cross-validated metrics, and calibration by group)
       in code: score(list(pair_rows(db, pair_ids).values())) -> a probability per pair, None for a hub
"""
import argparse
import csv
import difflib
import json
import math
import re
import sqlite3
import sys
from datetime import datetime, timezone

import numpy as np

import gi_db
import gi_preprints

TRAIN = gi_db.DATA / "lead_score_training.tsv"
# leads per DOI (build_degree()): a separate file, so gi.sqlite3 (live WAL readers and writers) is only read
DEGREE_DB = gi_db.DATA / "lead_degree.sqlite3"
# what pair_rows() gives and features() reads, as written to the training file (plus pair_id, tier, hit)
INPUTS = ["abstracts", "pct_a", "pct_b", "shared", "shared_common", "tot_a", "tot_b", "pub_group", "book",
          "hub", "year_gap", "same_journal", "title_sim", "meta_2022"]
COLS = ["pair_id", "tier"] + INPUTS + ["hit"]
ABSTRACTS = ("shared text", "not checked", "no shared text")
BOOK_TYPES = ("book", "book-chapter", "monograph", "reference-entry", "edited-book")
# a book DOI when there is no OpenAlex record: an ISBN in the suffix (978-..., 0-306-..., 1-59259-...:page) or
# Springer's Lecture Notes 'bfb'. Catches about 40% of books alone; the OpenAlex type is the real signal.
BOOK_DOI = re.compile(r"/(b?97[89]|isbn|\d{1,5}-\d+-\d+-[\dx]|bfb)", re.I)
HUB_MAX = 50
YEAR = re.compile(r"(1[89]|20)\d\d")


def doc_info(db, dois):
    """{doi (lower): (year or None, is_book)} from cached OpenAlex work records (gi_metadata.py), the DOI
    pattern where there is no record."""
    dois = sorted({d.lower() for d in dois if d})
    out = {d: (None, bool(BOOK_DOI.search(d))) for d in dois}
    for i in range(0, len(dois), 900):
        ch = dois[i:i + 900]
        for d, raw in db.execute(f"select doi, raw from oa_work_records where raw is not null and doi in "
                                 f"({','.join('?' * len(ch))})", ch):
            w = json.loads(raw)
            src = ((w.get("primary_location") or {}).get("source") or {})
            book = (w.get("type") in BOOK_TYPES or src.get("type") == "book series"
                    or (src.get("display_name") or "").endswith("eBooks"))
            out[d] = (w.get("publication_year"), book)
    return out


def group(doi):
    """'top' (gi_preprints.TOP_PUBLISHERS), 'major' (another promoting major publisher) or '' -- by
    gi_preprints.pair_priority()'s rule: a venue excluded there (promote=no) or a 'debatable' publisher (MDPI,
    Frontiers, Hindawi, ...: not in ENABLED_GROUPS) is neither."""
    pub = gi_preprints.major_publisher(doi)
    if not pub or not pub.promote or pub.group not in gi_preprints.ENABLED_GROUPS:
        return ""
    return "top" if pub.name in gi_preprints.TOP_PUBLISHERS else "major"


def pair_extra(info, doi_a, doi_b, year_a=None, year_b=None):
    """{'pub_group', 'book'} for a pair (info: doc_info()): the copying (later) paper's publisher group -- by
    OpenAlex's years, the given ones where it has none; with the order unknown, the more prestigious side's --
    and whether either side is a book or chapter."""
    (ya, ba) = info.get((doi_a or "").lower(), (None, False))
    (yb, bb) = info.get((doi_b or "").lower(), (None, False))
    earlier = gi_preprints.earlier_by_year(ya or year_a, yb or year_b)
    ga, gb = group(doi_a), group(doi_b)
    rank = {"top": 2, "major": 1, "": 0}
    g = gb if earlier == "a" else ga if earlier == "b" else max(ga, gb, key=rank.get)
    return {"pub_group": g, "book": int(ba or bb)}


def build_degree(db):
    """Write DEGREE_DB: how many ranked leads (primary pairs, every tier) each DOI is in. One pass over leads."""
    from collections import Counter
    deg = Counter()
    for a, b in db.execute("select lower(doi_a), lower(doi_b) from leads where primary_pair = 1"):
        deg[a] += 1
        deg[b] += 1
    DEGREE_DB.unlink(missing_ok=True)
    out = sqlite3.connect(DEGREE_DB)
    out.execute("create table degree (doi text primary key, leads integer)")
    out.executemany("insert into degree values (?, ?)", deg.items())
    out.execute("create table build_info (key text primary key, value text)")
    out.execute("insert into build_info values ('built_at', ?)", (datetime.now(timezone.utc).isoformat(),))
    out.commit()
    print(f"{len(deg):,} DOIs -> {DEGREE_DB}")


def degrees(dois):
    """{doi (lower): leads it is in} from DEGREE_DB."""
    if not DEGREE_DB.exists():
        raise SystemExit(f"{DEGREE_DB} is missing: run gi_lead_score.py degree first")
    ddb = sqlite3.connect(f"file:{DEGREE_DB}?mode=ro", uri=True)
    dois = sorted({d.lower() for d in dois if d})
    out = {}
    for i in range(0, len(dois), 900):
        ch = dois[i:i + 900]
        out.update(ddb.execute(f"select doi, leads from degree where doi in ({','.join('?' * len(ch))})", ch))
    return out


def _norm(t):
    return re.sub(r"[^a-z0-9 ]", "", (t or "").lower()).strip()


def _year(d):
    m = YEAR.search(d or "")
    return int(m.group()) if m else None


PAIR_SQL = """select l.pair_id, l.tier, case when l.abstracts = 'not checked' then coalesce(ac.verdict, l.abstracts)
                     else l.abstracts end, p.pct_a, p.pct_b, p.shared, p.shared_common,
                     da.total_5grams, db.total_5grams, l.doi_a, l.doi_b, da.journal, db.journal,
                     da.pub_date, db.pub_date, da.meta_source, db.meta_source, da.title, db.title
              from leads l join pairs p using (pair_id)
              left join abstract_checks ac on ac.doi_a = lower(l.doi_a) and ac.doi_b = lower(l.doi_b)
              left join documents da on da.dkey = p.dkey_a left join documents db on db.dkey = p.dkey_b
              where l.pair_id in ({})"""


def pair_rows(db, pair_ids):
    """pair_id -> {'tier', 'doi_a', 'doi_b', and every name in INPUTS}: what features() needs, for training and
    scoring alike. The abstract verdict is abstract_checks' (gi_abstract_fill.py) where leads still says 'not
    checked'; journal, dates, titles and metadata source are the index's own (documents)."""
    raw = {}
    ids = sorted(pair_ids)
    for i in range(0, len(ids), 900):
        ch = ids[i:i + 900]
        for r in db.execute(PAIR_SQL.format(",".join("?" * len(ch))), ch):
            raw[r[0]] = r[1:]
    dois = [d for r in raw.values() for d in r[8:10]]
    info, deg = doc_info(db, dois), degrees(dois)
    out = {}
    for pid, (tier, abst, pa, pb, sh, shc, ta, tb, doi_a, doi_b, ja, jb, da, dbb, ma, mb, ti_a, ti_b) in raw.items():
        ya, yb = _year(da), _year(dbb)
        na, nb = _norm(ja), _norm(jb)
        row = {"tier": tier, "doi_a": doi_a, "doi_b": doi_b, "abstracts": abst, "pct_a": pa, "pct_b": pb,
               "shared": sh, "shared_common": shc, "tot_a": ta, "tot_b": tb,
               "hub": max(deg.get((doi_a or "").lower(), 0), deg.get((doi_b or "").lower(), 0)),
               "year_gap": "" if ya is None or yb is None else abs(ya - yb),
               "same_journal": "" if not (na and nb) else int(na == nb),
               "title_sim": (round(difflib.SequenceMatcher(None, _norm(ti_a), _norm(ti_b)).ratio(), 3)
                             if ti_a and ti_b else ""),
               "meta_2022": int("2022" in (ma or "") or "2022" in (mb or ""))}
        row.update(pair_extra(info, doi_a, doi_b, ya, yb))
        out[pid] = row
    return out


def is_hub(row):
    """Left out of training and scoring: either paper is in more than HUB_MAX leads."""
    return int(row["hub"] or 0) > HUB_MAX


def features(rows):
    """rows: dicts with every name in INPUTS (pair_rows(), or the training file's rows)."""
    def num(v):
        return -1.0 if v in ("", None) else float(v)
    out = []
    for r in rows:
        pa, pb = float(r["pct_a"] or 0), float(r["pct_b"] or 0)
        sh = float(r["shared"] or 0)
        ta, tb = float(r["tot_a"] or 1), float(r["tot_b"] or 1)
        out.append([max(pa, pb), min(pa, pb), math.log1p(sh), math.log1p(min(ta, tb)), math.log1p(max(ta, tb)),
                    float(r["shared_common"] or 0) / max(sh, 1),
                    r["abstracts"] == "shared text", r["abstracts"] == "no shared text",
                    r["pub_group"] == "top", r["pub_group"] == "major", int(r["book"] or 0),
                    math.log1p(float(r["hub"] or 0)), num(r["year_gap"]), num(r["same_journal"]),
                    num(r["title_sim"]), int(r["meta_2022"] or 0)])
    return np.array(out, dtype=float)


def model():
    from sklearn.ensemble import HistGradientBoostingClassifier
    return HistGradientBoostingClassifier(max_depth=3, learning_rate=0.05, max_iter=300, random_state=1)


def load_training():
    """The training file, hubs (is_hub()) left out as they are when scoring."""
    with open(TRAIN, newline="") as f:
        rows = [r for r in csv.DictReader(f, delimiter="\t") if not is_hub(r)]
    return rows, np.array([int(r["hit"]) for r in rows])


def fit():
    rows, y = load_training()
    return model().fit(features(rows), y)


def score(rows, fitted=None):
    """A probability for each pair_rows() dict; None for a hub (is_hub()), which is left out."""
    m = fitted or fit()
    keep = [i for i, r in enumerate(rows) if not is_hub(r)]
    out = [None] * len(rows)
    if keep:
        for i, p in zip(keep, m.predict_proba(features([rows[i] for i in keep]))[:, 1]):
            out[i] = float(p)
    return out


def export(db):
    db.execute("""create temp table ft as select pair_lo, pair_hi, ft_verdict, byline from fulltext
                  where retrieved = 'AB' and ft_verdict in ('real overlap', 'no real overlap')""")
    db.execute("create index temp.ft_key on ft(pair_lo, pair_hi)")
    q = """select l.pair_id, ft.ft_verdict, ft.byline,
                  coalesce(r.human_decision, r.ai_decision), coalesce(r.human_severity, r.ai_severity)
           from ft join leads l on l.pair_lo = ft.pair_lo and l.pair_hi = ft.pair_hi and l.primary_pair = 1
           left join results r on r.pair_lo = ft.pair_lo and r.pair_hi = ft.pair_hi
           where l.tier in (2, 4)"""
    outcomes = {pid: rest for pid, *rest in db.execute(q)}
    rows = pair_rows(db, outcomes)
    out = []
    for pid, (verdict, byline, dec, sev) in sorted(outcomes.items()):
        r = rows.get(pid)
        if not r or r["abstracts"] not in ABSTRACTS:
            continue
        real = verdict == "real overlap" and byline == "no byline overlap"
        if real and dec == "unsure":
            continue
        out.append([pid, r["tier"]] + [r[c] for c in INPUTS]
                   + [int(real and dec == "problem" and sev in ("medium", "high"))])
    with open(TRAIN, "w", newline="") as f:
        w = csv.writer(f, delimiter="\t")
        w.writerow(COLS)
        w.writerows(out)
    print(f"{len(out)} pairs, {sum(r[-1] for r in out)} hits -> {TRAIN}")


def cv():
    """Cross-validated metrics, and predicted against real hit rates by publisher group and metadata source."""
    from sklearn.metrics import average_precision_score, roc_auc_score
    from sklearn.model_selection import StratifiedKFold, cross_val_predict
    rows, y = load_training()
    p = cross_val_predict(model(), features(rows), y, method="predict_proba",
                          cv=StratifiedKFold(5, shuffle=True, random_state=1))[:, 1]
    order = np.argsort(-p)
    print(f"{len(y)} pairs (hubs left out), {y.sum()} hits: AUC {roc_auc_score(y, p):.3f}, "
          f"AP {average_precision_score(y, p):.3f}, "
          + ", ".join(f"top {k} {y[order[:k]].mean():.0%}" for k in (100, 300, 500, 1000)))
    col = lambda c: np.array([str(r[c]) for r in rows])
    for name, m in [("top-7 publisher", col("pub_group") == "top"), ("other major", col("pub_group") == "major"),
                    ("neither", col("pub_group") == ""), ("book", col("book") == "1"),
                    ("2022-update metadata", col("meta_2022") == "1"), ("publisher metadata", col("meta_2022") != "1")]:
        print(f"\n{name}: {m.sum()} pairs, {y[m].sum()} hits, predicted {p[m].mean():.1%}, real {y[m].mean():.1%}")
        for lo, hi in ((0, .1), (.1, .3), (.3, .6), (.6, 1.01)):
            k = m & (p >= lo) & (p < hi)
            if k.sum():
                print(f"  {lo:.1f}-{min(hi, 1):.1f}: {k.sum():5d} pairs, {y[k].sum():4d} hits, "
                      f"predicted {p[k].mean():5.1%}, real {y[k].mean():5.1%}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=["degree", "export", "cv"])
    args = ap.parse_args()
    if args.command == "cv":
        return cv()
    db = sqlite3.connect(f"file:{gi_db.DB_PATH}?mode=ro", uri=True, timeout=300)
    if args.command == "degree":
        build_degree(db)
    else:
        export(db)


if __name__ == "__main__":
    sys.exit(main())
