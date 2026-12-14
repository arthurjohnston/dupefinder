"""Step 4: full-text check of chosen leads, into the `fulltext` table (gi.sqlite3).

  select   picks leads (by tier; one row per DOI pair, primary_pair = 1; partner-unidentified and
           identical-abstract artifacts left out; pairs already in `fulltext` skipped), adds them to
           `fulltext` under --run with no verdict yet, and writes the retrieval list
           data/<run>.starting.json (retrieve_papers.py input format). A side with no DOI is included
           and retrieved by its title.
  paths    after retrieval, records each downloaded PDF in `local_pdfs` (document key -> local_path),
           so a document has its local path whether or not it has a DOI.
  load-text  puts the extracted paragraphs' text into the library (no embeddings: measure doesn't use
           them).
  move     after measuring, moves the PDFs from the internal disk to the external drive and updates
           state.sqlite3, the library and local_pdfs to the new paths.
  measure  after gi_verify.sh has retrieved, extracted and embedded the papers into an isolated
           library, fills each of the run's rows: retrieved ('AB', 'A-', '-B', '--'); for pairs with both
           papers, rank_paper_pairs.text_check() (10-word exact shingles, lockstep X-drop 3) ->
           ft_pct_a/ft_pct_b (% of each paper's words inside a shared run), ft_matched_words,
           ft_longest, ft_runs; wrong_pdf_side(); the verdict ('real overlap' at >= --min-words matched
           words; 'data overlap' when there's less but the pair has a data_evidence row, a case opened on copied
           data; else 'no real overlap'; 'wrong pdf'); and a byline check (byline_check(): any author surname
           of one side in the first paragraphs of the other's text, or in a collaboration paper's full
           text, or the same collaboration named on both page 1s). --fix-years replaces the library's years (taken
           from the index's metadata, often a PDF date) with OpenAlex's publication_year first.

Usage:
  gi_verify.py select --run NAME [--tiers 1 2] [--limit N] [--order affiliation [--pool N]] [--db data/gi.sqlite3]
  gi_verify.py select --run NAME --pairs FILE   (a hand-made list of pair_ids)
  gi_verify.py select --run NAME --per-band N [--seed 1]   (stratified by index overlap, see stratified())
  gi_verify.py paths --run NAME --state WORKDIR/state.sqlite3
  gi_verify.py load-text --run NAME --library WORKDIR/library.sqlite3 --paragraphs-file WORKDIR/paragraphs.jsonl
  gi_verify.py move --run NAME --state WORKDIR/state.sqlite3 --library WORKDIR/library.sqlite3 --dest DIR
  gi_verify.py measure --run NAME --library WORKDIR/library.sqlite3 [--min-words 300] [--fix-years]
  gi_verify.py epoch-years --library WORKDIR/library.sqlite3 [--state WORKDIR/state.sqlite3] [--dry-run]
           (a year of 1970 from a 1970-01-01 "no date" -> the index's real year, or empty; see epoch_years())
gi_verify.sh NAME runs select -> retrieve -> paths -> extract -> load-text -> measure -> move.
"""
import argparse
import html
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
import unicodedata
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import compare_two_papers as ctp  # noqa: E402
import rank_paper_pairs as rpp  # noqa: E402
import retrieve_papers as rp  # noqa: E402

import gi_db  # noqa: E402

PLAIN = lambda t: unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode().lower()


def select(db, args):
    """A side with no DOI (doi "gi:<dkey>": a 2022-update title, no DOI) is included and retrieved by
    title (retrieve_papers.py resolves it through Crossref). data/<run>.keys.json maps each
    retrieval entry's state key to the document key(s) it stands for, for the paths step."""
    if args.per_band:
        rows = stratified(db, args)
    elif args.pairs:
        rows = listed(db, args)
    else:
        rows = ranked(db, args)
    write_selection(db, args, rows)


def listed(db, args):
    """--pairs FILE: the pair_ids in FILE (one per line, '#' comments allowed), in the file's order, for a
    hand-made shortlist (2026-10-21: pairs with an active top-30-university author on the copying side).
    Pairs already in fulltext, in a retraction tier (1, 3) or with a side lacking a title are skipped."""
    ids = [int(t.split("#")[0]) for t in open(args.pairs) if t.split("#")[0].strip()]
    found = {}
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        for r in db.execute(f"""select ld.*, p.dkey_a, p.dkey_b from lead_details ld join pairs p using (pair_id)
                                where ld.pair_id in ({','.join('?' * len(chunk))})
                                and coalesce(ld.tier, 0) not in (1, 3)
                                and coalesce(ld.title_a, '') != '' and coalesce(ld.title_b, '') != ''
                                and not exists (select 1 from fulltext f where f.pair_lo = ld.pair_lo
                                                and f.pair_hi = ld.pair_hi)""", chunk):
            found.setdefault(r["pair_id"], r)
    rows, seen = [], set()
    for i in ids:
        r = found.get(i)
        if r is not None and (r["pair_lo"], r["pair_hi"]) not in seen:
            seen.add((r["pair_lo"], r["pair_hi"]))
            rows.append(r)
    rows = rows[:args.limit] if args.limit else rows
    print(f"--pairs: {len(rows)} of {len(ids)} listed pairs selected (the rest already checked, "
          f"a retraction tier or untitled)")
    return rows


STRATA = [(5, 15), (15, 30), (30, 50), (50, 70), (70, 90), (90, 101)]


def stratified(db, args):
    """--per-band N random cross-author leads in each band of the larger side's index overlap (STRATA),
    for calibrating index overlap against full-text overlap. Kept leads only (no filter reason), no
    shared author, not a retraction tier (1, 3), both sides with a title; one per DOI pair. Draws random
    pair_ids until every band is full, so rare bands (90%+) cost more draws but no full scan.
    --strat-tiers limits it to those tiers instead (5 admits only the "near-identical copy" kind: the
    other kind has a side with no metadata at all, so nothing to retrieve it by); --min-band drops the
    bands below it (tiers 2-5 hold only pairs at 15%+, gi_rank_leads.py --min-pct)."""
    import random
    rng = random.Random(args.seed)
    lo, hi = db.execute("select min(pair_id), max(pair_id) from pairs").fetchone()
    need = {b: (args.per_band if b[0] >= args.min_band else 0) for b in STRATA}
    if args.strat_tiers:
        tier_sql = f"ld.tier in ({','.join(str(int(t)) for t in args.strat_tiers)})"
    else:
        tier_sql = "coalesce(ld.tier, 0) not in (1, 3)"
    unidentified_ok = "partner unidentified (near-identical copy)" if 5 in (args.strat_tiers or []) else ""
    seen, chosen, draws = set(), [], 0
    done = {(r[0], r[1]) for r in db.execute("select pair_lo, pair_hi from fulltext")}
    while any(need.values()) and draws < args.max_draws:
        draws += 5000
        # band from pairs alone (one cheap lookup); full details only for bands still short
        ids = sorted({rng.randint(lo, hi) for _ in range(5000)})
        ids = [i for i, a, b in db.execute(f"select pair_id, pct_a, pct_b from pairs where pair_id in "
                                           f"({','.join('?' * len(ids))})", ids)
               if any(need[x] and x[0] <= max(a, b) < x[1] for x in STRATA)]
        if not ids:
            continue
        for r in db.execute(f"""select ld.*, p.dkey_a, p.dkey_b from lead_details ld join pairs p using (pair_id)
                                where ld.pair_id in ({','.join('?' * len(ids))}) and coalesce(ld.reason, '') = ''
                                and ld.authors = 'no shared author' and {tier_sql}
                                and (coalesce(ld.abstracts, '') not like 'partner unidentified%'
                                     or ld.abstracts = ?)
                                and coalesce(ld.abstracts, '') != 'identical (artifact)'
                                and coalesce(ld.title_a, '') != '' and coalesce(ld.title_b, '') != ''""", (*ids, unidentified_ok)):
            mx = max(r["pct_a"], r["pct_b"])
            band = next((b for b in STRATA if b[0] <= mx < b[1]), None)
            key = (r["pair_lo"], r["pair_hi"])
            if band and need[band] and key not in seen and key not in done:
                seen.add(key)
                need[band] -= 1
                chosen.append(r)
    print(f"{draws:,} pair_ids drawn; per band: " + ", ".join(
        f"{a}-{b if b <= 100 else ''}%: {args.per_band - need[(a, b)]}" for a, b in STRATA if a >= args.min_band))
    return chosen


def ranked(db, args):
    """--band LO HI keeps leads whose larger side's index overlap is in [LO, HI), --shape one kind
    (two-sided / one-sided), --no-shared-author only 'no shared author' pairs. For tier 4 these matter: in
    the strat4_s16 sample its 70%+ two-sided pairs (the top of lead_rank) were nearly all index artifacts,
    and real overlap came from the two-sided 15-50% band."""
    tiers = ",".join(str(int(t)) for t in args.tiers)
    extra, params = "", []
    if args.band:
        extra += " and max(ld.pct_a, ld.pct_b) >= ? and max(ld.pct_a, ld.pct_b) < ?"
        params += args.band
    if args.shape:
        extra += " and ld.shape = ?"
        params.append(args.shape)
    if args.no_shared_author:
        extra += " and ld.authors = 'no shared author'"
    # lead_rank is already in (tier, priority) order (gi_rank_leads.py sorts by both first), so --limit can
    # stop the query early instead of reading every row of a big tier into memory. --order affiliation reorders
    # by the authors, which lead_rank knows nothing of, so it reads a pool (--pool, default 5 x --limit) of the
    # best-ranked leads and picks --limit from that
    affiliation = getattr(args, "order", "rank") == "affiliation"
    pool = (args.pool or 5 * args.limit) if affiliation and args.limit else args.limit
    limit = f" limit {int(pool)}" if pool else ""
    rows = db.execute(f"""select ld.*, p.dkey_a, p.dkey_b from lead_details ld join pairs p using (pair_id)
                          where ld.tier in ({tiers}) and ld.primary_pair = 1{extra}
                          and ld.abstracts not like 'partner unidentified%' and ld.abstracts != 'identical (artifact)'
                          and coalesce(ld.title_a, '') != '' and coalesce(ld.title_b, '') != ''
                          and not exists (select 1 from fulltext f where f.pair_lo = ld.pair_lo
                                          and f.pair_hi = ld.pair_hi)
                          order by ld.lead_rank{limit}""", params).fetchall()
    # Within a tier, by gi_preprints.pair_priority(): a later (copying) paper from a major publisher first (a
    # copy in a major journal is the most consequential finding), order unknown with one side major next; copying
    # BY a preprint/repository upload last, "possibly by" one just before -- those are most often the authors'
    # own or an aggregator's copy. So a --limit batch spends its retrievals on the promoted pairs first. Stable:
    # lead_rank order holds otherwise. (stratified() is a calibration sample and is deliberately left unsorted.)
    # --order affiliation: within a tier, by who the later paper's authors are now (gi_affiliations.py: still
    # publishing at a Western university first), the publisher order then holding within each rank. Ahead of
    # that, complete() leads: a real DOI and a year on both sides. Without them the author data, the shared-author
    # check and which paper came first are all guesses, and most of the noise in a batch was those leads.
    import gi_preprints
    aff = {}
    if affiliation:
        import gi_affiliations
        # leads gi_affiliations.py leads already ranked (pair_affiliation) are taken as they are
        aff = gi_affiliations.stored_ranks(db, [r["pair_id"] for r in rows])
        rest = [r for r in rows if r["pair_id"] not in aff]
        print(f"affiliations: {len(aff)} of {len(rows)} leads already ranked")
        dois = [d for r in rest for d in (r["doi_a"], r["doi_b"])]
        if rest:
            print(gi_affiliations.Fetcher(db, args.max_calls).ensure(dois))
        scores = gi_affiliations.doi_scores(db, dois)
        aff.update({r["pair_id"]: gi_affiliations.pair_rank(scores, r["doi_a"], r["doi_b"],
                    gi_preprints.earlier_by_year(r["year_a"], r["year_b"]))[0] for r in rest})
    rows.sort(key=lambda r: (r["tier"], affiliation and not complete(r), aff.get(r["pair_id"], 0),
                             gi_preprints.pair_priority(r["doi_a"], r["doi_b"], gi_preprints.earlier_by_year(
                                 r["year_a"], r["year_b"]))[0]))
    rows = rows[:args.limit] if args.limit else rows
    if aff:
        tally = {}
        for r in rows:
            tally[aff[r["pair_id"]]] = tally.get(aff[r["pair_id"]], 0) + 1
        print("selected by the later paper's authors: " + ", ".join(
            f"{gi_affiliations.LABELS[k]} {v}" for k, v in sorted(tally.items())))
        print(f"with a DOI and a year on both sides: {sum(map(complete, rows))} of {len(rows)}")
    return rows


def complete(r):
    """Both sides have a real DOI (not a 'gi:' key) and a year."""
    import gi_affiliations
    return all(gi_affiliations.queryable(r[f"doi_{s}"]) and str(r[f"year_{s}"] or "").isdigit() for s in "ab")


def write_selection(db, args, rows):
    want, keys = {}, {}
    for r in rows:
        db.execute("insert into fulltext (pair_lo, pair_hi, doi_a, doi_b, run) values (?,?,?,?,?)",
                   (r["pair_lo"], r["pair_hi"], r["doi_a"], r["doi_b"], args.run))
        for side in ("a", "b"):
            y, doi = r[f"year_{side}"], r[f"doi_{side}"].lower()
            entry = want.setdefault(doi, {
                "title": html.unescape(r[f"title_{side}"] or ""),
                "authors": [s.strip() for s in (r[f"author_{side}"] or "").split(";") if s.strip()],
                "year": int(y) if (y or "").isdigit() else None,
                **({} if doi.startswith("gi:") else {"doi": doi})})
            ks = keys.setdefault(rp.make_key(entry), [])
            if r[f"dkey_{side}"] not in ks:
                ks.append(r[f"dkey_{side}"])
    db.commit()
    out = gi_db.DATA / f"{args.run}.starting.json"
    out.write_text(json.dumps(list(want.values()), indent=1, ensure_ascii=False))
    (gi_db.DATA / f"{args.run}.keys.json").write_text(json.dumps(keys, indent=1))
    no_doi = sum(d.startswith("gi:") for d in want)
    print(f"run {args.run}: {len(rows)} pairs, {len(want)} papers ({no_doi} without a DOI) -> {out}")


def paths(db, args):
    """Record every PDF the run's retrieval downloaded in local_pdfs, by document key. A state row is
    matched to its documents through data/<run>.keys.json (written by select), or, for runs from before
    that file existed, by DOI."""
    kf = gi_db.DATA / f"{args.run}.keys.json"
    keys = json.loads(kf.read_text()) if kf.exists() else {}
    st = sqlite3.connect(args.state)
    st.row_factory = sqlite3.Row
    n_files = n_docs = 0
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    for r in st.execute("select key, doi, file_path from papers where status = 'downloaded' and file_path is not null"):
        path = str((Path(args.state).resolve().parent / r["file_path"]).resolve())  # relative = to the workdir
        if not Path(path).exists():
            continue
        dkeys = keys.get(r["key"]) or ([d for (d,) in db.execute("select dkey from documents where lower(doi) = ?",
                                                                (r["doi"].lower(),))] if r["doi"] else [])
        for dk in dkeys:
            db.execute("insert or replace into local_pdfs values (?,?,?,?,?)", (dk, r["doi"], path, args.run, now))
        n_files += 1
        n_docs += len(dkeys)
    db.commit()
    print(f"run {args.run}: {n_files} PDFs recorded in local_pdfs for {n_docs} documents")


def load_text(args):
    """Put extract_papers.py's paragraphs (paragraphs.jsonl) into the library's paragraphs table as text
    only, no embedding. measure, the byline check and the HTML pages read the text; nothing here uses the
    vectors, and embed_paragraphs.py (which is what otherwise stores the text) spends ~10-15 min of CPU
    per batch computing them. Same table, same columns (embedding left null, model 'text-only'), so a
    later embed_paragraphs.py run on this library still works. Per paper: its rows are replaced."""
    lib = sqlite3.connect(args.library)
    lib.execute("""CREATE TABLE IF NOT EXISTS paragraphs (
        id INTEGER PRIMARY KEY, paper_id INTEGER NOT NULL REFERENCES papers(id), para_index INTEGER NOT NULL,
        text TEXT NOT NULL, embedding BLOB, embedding_dim INTEGER, model TEXT, UNIQUE(paper_id, para_index))""")
    pid = dict(lib.execute("select file_path, id from papers"))
    by_paper, unknown = {}, 0
    with open(args.paragraphs_file) as f:
        for line in f:
            r = json.loads(line)
            if r["file_path"] in pid:
                by_paper.setdefault(pid[r["file_path"]], {})[r["para_index"]] = r["text"]
            else:
                unknown += 1
    for p, paras in by_paper.items():
        lib.execute("delete from paragraphs where paper_id = ?", (p,))
        lib.executemany("insert into paragraphs (paper_id, para_index, text, model) values (?, ?, ?, 'text-only')",
                        [(p, i, t) for i, t in sorted(paras.items())])
    lib.commit()
    print(f"run {args.run}: text of {sum(map(len, by_paper.values()))} paragraphs for {len(by_paper)} papers "
          f"loaded{f'; {unknown} lines for papers not in the library skipped' if unknown else ''}")


def move(db, args):
    """Move the run's downloaded PDFs to --dest, and point every record at the new place: state.sqlite3 and the library's
    papers.file_path (the same string, which is how extract_papers.py matches a paper) and local_pdfs.
    Each file is copied, its size checked, the records updated and committed, and only then the original
    deleted, so an interrupted move (the drive dropping off USB) leaves every record pointing at a file
    that exists. Rerunnable: files already under --dest are skipped."""
    import shutil
    dest = Path(args.dest).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    workdir = Path(args.state).resolve().parent
    st, lib = sqlite3.connect(args.state), sqlite3.connect(args.library)
    moved = skipped = 0
    for old, in st.execute("select file_path from papers where status = 'downloaded' and file_path is not null").fetchall():
        src = (workdir / old).resolve()
        if src.parent == dest or not src.exists():
            skipped += 1
            continue
        new = dest / src.name
        if not (new.exists() and new.stat().st_size == src.stat().st_size):  # a same-size copy already there: reuse it
            shutil.copy2(src, new)
        if new.stat().st_size != src.stat().st_size:
            raise OSError(f"copy of {src} to {new} is the wrong size")
        st.execute("update papers set file_path = ? where file_path = ?", (str(new), old))
        lib.execute("update papers set file_path = ? where file_path = ?", (str(new), old))
        db.execute("update local_pdfs set local_path = ? where local_path = ?", (str(new), str(src)))
        st.commit(); lib.commit(); db.commit()
        src.unlink()
        moved += 1
    print(f"run {args.run}: {moved} PDFs moved to {dest}, {skipped} already there or missing")


def fix_years(lib):
    key = os.environ.get("OPENALEX_API_KEY")
    rows = lib.execute("select id, doi, year from papers where doi is not null").fetchall()
    dois, years = [r[1].lower() for r in rows], {}
    for i in range(0, len(dois), 50):
        params = {"filter": "doi:" + "|".join(dois[i:i + 50]), "per-page": 50,
                  "select": "doi,publication_year,publication_date"}
        if key:
            params["api_key"] = key
        resp = requests.get("https://api.openalex.org/works", params=params, timeout=60)
        if resp.status_code == 200:
            for w in resp.json().get("results", []):
                # OpenAlex gives 1970-01-01 for a work with no date: that's no year, keep the library's
                if gi_db.pub_year(w.get("publication_date") or w.get("publication_year")):
                    years[(w.get("doi") or "").replace("https://doi.org/", "").lower()] = w.get("publication_year")
    n = 0
    for pid, doi, y in rows:
        oy = years.get(doi.lower())
        if oy and str(oy) != str(y):
            lib.execute("update papers set year = ? where id = ?", (oy, pid))
            n += 1
    lib.commit()
    print(f"years corrected from OpenAlex: {n} of {len(rows)}")


def epoch_years(db, args):
    """Undo the epoch: a library year of 1970 that came from a 1970-01-01 date (gi_db.EPOCH_DATE, "no date"
    in the index's metadata and in OpenAlex) becomes the index's real year for that DOI when it has one, else
    empty. Fixes the library, the run's state.sqlite3 (--state) and the fulltext rows that copied the year.
    --dry-run only prints."""
    lib = sqlite3.connect(args.library)
    st = sqlite3.connect(args.state) if args.state else None
    changes = []
    for pid, doi in lib.execute("select id, doi from papers where year = 1970").fetchall():
        dates = [d for (d,) in db.execute("select pub_date from documents where lower(doi) = ?", ((doi or "").lower(),))]
        years = sorted({gi_db.pub_year(d) for d in dates} - {None})
        if any(str(d or "").startswith("1970") and not str(d).startswith(gi_db.EPOCH_DATE) for d in dates):
            continue   # the index has a real 1970 date (not the epoch): leave it
        new = int(years[0]) if years else None
        changes.append((pid, doi, new))
        print(f"  {doi}: 1970 -> {new or 'none'}  (index dates: {', '.join(map(str, dates)) or 'none'})")
    if args.dry_run:
        print(f"{args.library}: {len(changes)} epoch years (dry run, nothing written)")
        return
    for pid, doi, new in changes:
        lib.execute("update papers set year = ? where id = ?", (new, pid))
        if st:
            st.execute("update papers set year = ? where lower(doi) = ? and year = 1970", (new, (doi or "").lower()))
        for side in ("a", "b"):
            db.execute(f"update fulltext set year_{side} = ? where library = ? and paper_{side} = ?",
                       (str(new) if new else None, str(args.library), pid))
    lib.commit()
    if st:
        st.commit()
    db.commit()
    print(f"{args.library}: {len(changes)} epoch years fixed")


def surnames(lib, pid):
    out = set()
    for (n,) in lib.execute("select a.name from paper_authors pa join authors a on a.id = pa.author_id "
                            "where pa.paper_id = ?", (pid,)):
        n = PLAIN(n)
        last = n.split(",")[0] if "," in n else (n.split() or [""])[-1]
        # each part of a multi-word surname on its own: "Le Moal" -> "moal" (joined into "lemoal"
        # it could never match the text, which keeps the space)
        out.update(tok for tok in re.findall(r"[a-z]+", last) if len(tok) >= 4)
    return out


def short_surnames(lib, pid):
    """{(surname, given name)} for the authors whose surname is a single word of 2-3 letters (Li, Wu, Xu, Lee,
    Kim) -- the ones surnames() leaves out because as a bare word they match too much text. They are looked for
    only as a name (short_name_rx()), so an author with no given name on file is skipped. Parts of a multi-word
    surname ("Le" in "Le Moal", "de", "van") stay out: surnames() has the other part. GI-823 (2026-11-24) was a
    self-reuse pair bylined "G. Li" on both sides that reached the queue as "no byline overlap"."""
    out = set()
    for (n,) in lib.execute("select a.name from paper_authors pa join authors a on a.id = pa.author_id "
                            "where pa.paper_id = ?", (pid,)):
        n = PLAIN(n)
        last, given = (n.split(",", 1) if "," in n else
                       (n.rsplit(None, 1)[::-1] if len(n.split()) > 1 else (n, "")))
        last, given = re.findall(r"[a-z]+", last), re.findall(r"[a-z]+", given)
        if len(last) == 1 and 2 <= len(last[0]) <= 3 and given:
            out.add((last[0], given[0]))
    return out


def short_name_rx(surname, given):
    """A short surname as a byline prints it, next to the author's own initial or given name: "g. li", "g li",
    "g.-h. li", "gang li", "li, g.", "li gang", "li, gang". Not a bare "li", not a citation ("g. li et al."),
    and not just any word starting with the initial: "The, Bertram" is not in "the best", nor LIGO's "De, S"
    in "de souza"."""
    i, g = re.escape(given[0]), re.escape(given)
    first = r"(?:{i}(?![a-z])\.?|{g})(?:\s*-?\s*[a-z]\.)*\s+{s}".format(i=i, g=g, s=surname)
    last = r"{s}(?:,\s*{i}(?![a-z])\.?|,?\s+{g})".format(i=i, g=g, s=surname)
    return re.compile(r"\b(?:{}|{})(?![a-z])(?!\s*,?\s*et\s+al\b)".format(first, last))


def pdf_text(lib, pid, last_page=None):
    """The retrieved PDF's text (pdftotext), up to last_page (None: all of it), "" if unavailable."""
    row = lib.execute("select file_path from papers where id = ?", (pid,)).fetchone()
    db_file = lib.execute("pragma database_list").fetchone()[2]
    if not row or not row[0] or not db_file:
        return ""
    path = Path(row[0]) if Path(row[0]).is_absolute() else Path(db_file).parent / row[0]
    try:
        return subprocess.run(["pdftotext", *(["-l", str(last_page)] if last_page else []), str(path), "-"],
                              capture_output=True, text=True, timeout=120).stdout if path.exists() else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def pdf_page1(lib, pid):
    """Page 1 of the retrieved PDF itself (pdftotext), "" if unavailable."""
    return pdf_text(lib, pid, last_page=1)


# A large collaboration's paper (CMS, ATLAS, BaBar, Pierre Auger, ...) is bylined "The CMS collaboration" on
# page 1 and lists its thousands of authors in an appendix; the catalogue keeps only the first few names. Its
# members' own conference write-ups say "on behalf of the CMS collaboration". GI-213 and GI-242 (2026-11-06)
# were both that pair -- a member's proceedings of the collaboration's paper -- and both came out "no byline
# overlap", since the speaker's name is on page 31 of 45, so both were taken for cross-author copying.
_COLLAB_NAME = r"([a-z0-9][a-z0-9 .\-]{0,40}?)\s+collaborations?\b"
COLLAB_ON_BEHALF = re.compile(r"\b(?:on\s+behalf\s+of|for)\s+the\s+" + _COLLAB_NAME)
COLLAB_BYLINE = re.compile(r"^[ \t]*(?:the[ \t]+)?" + _COLLAB_NAME + r"[ \t]*[*\d,]*[ \t]*$", re.M)


# a surname as an author list prints it: after an initial ("d. moran", "d. lopes pegna"), and not a citation
# ("m. wurm et al." -- "[wurm et al. 2012]" and "wurm, m., et al." have no initial before it)
AUTHOR_LIST_NAME = r"\b[a-z]\.(?:\s?-?[a-z]\.)*\s+(?:[a-z]+\s+){{0,2}}{}\b(?!\s*,?\s*et\s+al\b)"


def collaborations(page1):
    """The collaborations page 1 names as its byline: {name's last word: 'author' | 'member'}. 'author' is a
    line that is nothing but "The X collaboration" (the collaboration is the author, its names come later);
    'member' is "on behalf of / for the X collaboration" (one member writing for it). The last word, so "Pierre
    Auger Collaboration" and "for the Auger Collaboration" are the same one. A sentence that mentions a
    collaboration ("the ATLAS collaboration has carried out ...") is neither."""
    text = PLAIN(page1)
    out = {}
    for kind, rx in (("author", COLLAB_BYLINE), ("member", COLLAB_ON_BEHALF)):   # author wins: JHEP prints both
        for m in rx.finditer(text):
            words = re.findall(r"[a-z0-9]+", m.group(1))
            if kind == "author" and {"behalf", "for", "benefit"} & set(words):   # a member's line, whole
                continue
            if words and words[-1] not in ("the", "a", "an", "of", "and", "international", "scientific"):
                out.setdefault(words[-1], kind)
    return out


def byline_check(lib, a, b):
    """fulltext.byline for a pair: "byline overlap: <names>" or "no byline overlap". A shared name is an author
    surname of one side in the opening (first paragraphs and page 1) of the other, or -- where a side is a
    collaboration's paper (collaborations()) -- anywhere in that side's full text, where its author list is;
    or both sides naming the same collaboration on page 1 ("cms collaboration")."""
    oa, ob, sa, sb = opening(lib, a), opening(lib, b), surnames(lib, a), surnames(lib, b)
    hit = {s for s in sa if re.search(r"\b" + s + r"\b", ob)} | {s for s in sb if re.search(r"\b" + s + r"\b", oa)}
    # 2-3 letter surnames (surnames() drops them), only where printed as a name with the author's initial
    hit |= {s for s, i in short_surnames(lib, a) if short_name_rx(s, i).search(ob)}
    hit |= {s for s, i in short_surnames(lib, b) if short_name_rx(s, i).search(oa)}
    ca, cb = collaborations(pdf_page1(lib, a)), collaborations(pdf_page1(lib, b))
    hit |= {f"{c} collaboration" for c in set(ca) & set(cb)}
    for collab, own, other in ((ca, a, sb), (cb, b, sa)):
        if "author" in collab.values() and other and not hit:
            full = PLAIN(pdf_text(lib, own))
            hit |= {s for s in other if re.search(AUTHOR_LIST_NAME.format(s), full)}
    return "byline overlap: " + ",".join(sorted(hit)) if hit else "no byline overlap"


def opening(lib, pid, n=6):
    """The text a byline should be in: the first n extracted paragraphs AND page 1 of the PDF.
    extract_papers.py can drop the title/byline block as a header fragment -- in GI-13 (2026-10-07)
    neither paper's author list survived extraction, so the paragraphs alone could never match."""
    paras = " ".join(r[0] for r in lib.execute(
        "select text from paragraphs where paper_id = ? order by para_index limit ?", (pid, n)))
    return PLAIN(paras + " " + pdf_page1(lib, pid))


def measure(db, args):
    lib = sqlite3.connect(args.library)
    if args.fix_years:
        fix_years(lib)
    by_doi = {d.lower(): i for i, d in lib.execute("select id, doi from papers where doi is not null")}
    libdir = Path(args.library).resolve().parent
    by_path = {str((libdir / f).resolve()): i for i, f in lib.execute("select id, file_path from papers")}

    def paper_id(side):
        """The library paper for a fulltext side ("gi:<dkey>" or a DOI), through local_pdfs first, so a
        side with no DOI is found by its document key; by DOI for runs from before local_pdfs."""
        q, key = (("select local_path from local_pdfs where dkey = ?", side[3:]) if side.startswith("gi:") else
                  ("select local_path from local_pdfs where lower(doi) = ?", side.lower()))
        for (path,) in db.execute(q, (key,)):
            if path in by_path:
                return by_path[path]
        return by_doi.get(side.lower())
    year = lambda pid: (lib.execute("select year from papers where id = ?", (pid,)).fetchone() or [None])[0]
    check_args = argparse.Namespace(min_doc_words=300, shingle_size=10, x_drop=3, gap_open=None,
                                    gap_extend=ctp.DEFAULT_GAP_EXTEND, max_gap=ctp.DEFAULT_MAX_GAP,
                                    strip_page_furniture=False)   # the check every run so far was measured with
    rows = db.execute("select * from fulltext where run = ?", (args.run,)).fetchall()
    data_cases = {(lo, hi) for lo, hi in db.execute("select pair_lo, pair_hi from data_evidence")}
    counts = {}
    for r in rows:
        a, b = paper_id(r["doi_a"]), paper_id(r["doi_b"])
        upd = {"retrieved": f"{'A' if a else '-'}{'B' if b else '-'}", "paper_a": a, "paper_b": b,
               "library": str(args.library), "year_a": str(year(a)) if a and year(a) else None,
               "year_b": str(year(b)) if b and year(b) else None, "ft_verdict": None, "ft_pct_a": None,
               "ft_pct_b": None, "ft_matched_words": None, "ft_longest": None, "ft_runs": None,
               "wrong_pdf": None, "byline": None}
        if a and b:
            stats = rpp.text_check(lib, (a, b), check_args)
            upd["wrong_pdf"] = rpp.wrong_pdf_side(lib, a, b) or None
            words = stats["matched_words"] if stats else 0
            if stats:
                upd.update(ft_pct_a=round(stats["pct_a"]), ft_pct_b=round(stats["pct_b"]),
                           ft_matched_words=words, ft_longest=stats["longest"], ft_runs=stats["runs"])
            else:
                upd.update(ft_pct_a=0, ft_pct_b=0, ft_matched_words=0, ft_longest=0, ft_runs=0)
            upd["ft_verdict"] = ("wrong pdf" if upd["wrong_pdf"] else
                                 "real overlap" if words >= args.min_words else
                                 # too little shared text, but opened as a case on its data (data_evidence)
                                 "data overlap" if (r["pair_lo"], r["pair_hi"]) in data_cases else
                                 "no real overlap")
            upd["byline"] = byline_check(lib, a, b)
        counts[upd["ft_verdict"] or f"not both retrieved"] = counts.get(upd["ft_verdict"] or "not both retrieved", 0) + 1
        db.execute("update fulltext set " + ", ".join(f"{k} = :{k}" for k in upd) +
                   " where pair_lo = :lo and pair_hi = :hi", {**upd, "lo": r["pair_lo"], "hi": r["pair_hi"]})
    db.commit()
    print(f"run {args.run}: {len(rows)} pairs: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=["select", "paths", "load-text", "measure", "move", "epoch-years"])
    ap.add_argument("--run", required=True)
    ap.add_argument("--db", default=str(gi_db.DB_PATH))
    ap.add_argument("--tiers", nargs="+", type=int, default=[1, 2])
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--band", nargs=2, type=float, metavar=("LO", "HI"),
                    help="select (ranked): the larger side's index overlap in [LO, HI) %%")
    ap.add_argument("--shape", choices=["two-sided", "one-sided"], help="select (ranked): only this lead shape")
    ap.add_argument("--no-shared-author", action="store_true", help="select (ranked): only 'no shared author' leads")
    ap.add_argument("--order", choices=["rank", "affiliation"], default="rank",
                    help="select (ranked): lead_rank and publisher (default), or affiliation: within a tier, "
                         "leads with a DOI and a year on both sides first, then those whose later paper has an "
                         "author still at a Western university "
                         "(fetches OpenAlex/ORCID author data, gi_affiliations.py)")
    ap.add_argument("--pool", type=int, default=0,
                    help="select --order affiliation: how many top-ranked leads to choose --limit from "
                         "(default 5 x --limit; with no --limit, all of them). Once gi_affiliations.py leads has "
                         "ranked them, a big pool (--pool 2000000: every lead) costs nothing")
    ap.add_argument("--max-calls", type=int, default=3000,
                    help="select --order affiliation: OpenAlex calls at most (free: 10,000/day)")
    ap.add_argument("--pairs", help="select: the pair_ids listed in this file (one per line), in its order")
    ap.add_argument("--per-band", type=int, default=0,
                    help="select: N random cross-author leads per index-overlap band instead of by rank")
    ap.add_argument("--strat-tiers", nargs="+", type=int,
                    help="--per-band: only these tiers (default: every tier but the retraction tiers 1 and 3)")
    ap.add_argument("--min-band", type=int, default=5, help="--per-band: skip bands starting below this %%")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--max-draws", type=int, default=5_000_000)
    ap.add_argument("--library")
    ap.add_argument("--state", help="paths, move: the run's retrieval state.sqlite3")
    ap.add_argument("--dest", help="move: where the PDFs go (the external drive)")
    ap.add_argument("--paragraphs-file", help="load-text: extract_papers.py's paragraphs.jsonl")
    ap.add_argument("--min-words", type=int, default=300)
    ap.add_argument("--fix-years", action="store_true")
    ap.add_argument("--dry-run", action="store_true", help="epoch-years: print the changes, write nothing")
    args = ap.parse_args()
    if args.command == "epoch-years" and args.dry_run:   # a dry run doesn't touch gi.sqlite3 at all
        db = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True, timeout=300)
        db.row_factory = sqlite3.Row
    else:
        db = gi_db.connect(args.db)
    if args.command == "select":
        select(db, args)
    elif args.command == "load-text":
        if not (args.library and args.paragraphs_file):
            ap.error("load-text needs --library and --paragraphs-file")
        load_text(args)
    elif args.command == "move":
        if not (args.state and args.library and args.dest):
            ap.error("move needs --state, --library and --dest")
        move(db, args)
    elif args.command == "epoch-years":
        if not args.library:
            ap.error("epoch-years needs --library (and --state for the run's state.sqlite3)")
        epoch_years(db, args)
    elif args.command == "paths":
        if not args.state:
            ap.error("paths needs --state")
        paths(db, args)
    else:
        if not args.library:
            ap.error("measure needs --library")
        measure(db, args)


if __name__ == "__main__":
    main()
