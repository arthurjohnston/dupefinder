"""Likely cases by university or field: an index over every pair that could be a case, built from the cached
OpenAlex / ORCID / author-check data, so "the most likely cases at university X" or "in field Y" is one query.

Which pairs, and how likely (tier; lower first, then severity, then the number in brackets):
  1  you: problem          reviews.decision 'problem' or verdict 'copying'           (severity)
  2  AI: problem           the latest agent review says 'problem', you haven't        (severity)
  3  measured, unreviewed  full-text verdict real / data overlap, no decision yet    (larger coverage %)
  4  unsure                the latest AI review, or you, said unsure                 (coverage %)
  5  no full text          the unobtainable pool (a side has no reachable copy), not ruled out by
                           OpenAlex (same author, co-authors, ...): unobtainable_openalex_screen.tsv   (model p)
A pair you or the AI decided is not a problem is left out (yours wins over the AI's).

University: every place the copying paper's authors are tied to, each with where it comes from --
  byline          the institution printed on the paper (OpenAlex), and its parent institutions (lineage)
  byline text     a raw affiliation string naming a university that OpenAlex didn't match to an institution
  OpenAlex now    the author's last known institutions;  OpenAlex past: their affiliation history, with years
  ORCID           employments (now / past), educations, qualifications, invited positions, ...
  check           an author check's now_at (confirmed / moved)
The copying paper is the later one (agent review's earlier_paper, else the comparison page's order, else
years); with the order unknown both papers count. An author check that disowns a university (elsewhere, name
only, different person, not on byline: gi_affiliations.NOT_THEIRS) hides that place, and 'on earlier paper'
hides the author, unless --include-disowned. Byline places are never disowned: they are printed on the paper.
By default a place counts when it ties the author to it when the paper came out or later: the byline, where
they are now, or a stay that ended in or after the paper's year (--any-time: also stays that ended before;
--now: only where they are now).

Field: OpenAlex's primary topic with its subfield, field and domain (e.g. "Medicine", "Psychiatry and Mental
health"), its other topics, keywords, and Crossref's subjects; either paper counts. Matches on the primary
topic rank first.

Names match case- and accent-insensitively as substrings ("stanford", "univ of toronto" won't: use "toronto");
an OpenAlex institution id (I97018004) or ROR id (00f54p054) matches exactly.

Usage:
  gi_case_index.py build                                     (re-run after new reviews, fetches or measures)
  gi_case_index.py find --university "Stanford" [--field psychology] [--tiers 1 2 3] [--type cross]
                        [--now | --byline-or-now | --any-time] [--unreported] [--country US] [--any-side] [--include-disowned] [--limit 40]
                        [--csv FILE]
  gi_case_index.py top universities|fields|countries [--field Y] [--university X] [--tiers 1 2] [--limit 40]
  Unreported US cases: find --country US --tiers 1 2 --byline-or-now --unreported --limit 1000 --csv FILE
  (more in NEXT_STEPS.md, "Unreported cases at US (or any) institutions")
Index: data/case_index.sqlite3 (rebuilt whole by build; gi.sqlite3 is only read).
"""
import argparse
import csv
import json
import logging
import re
import sqlite3
import sys
import time
import unicodedata

import gi_affiliations as ga
import gi_db
import gi_metadata

log = logging.getLogger("gi_case_index")
INDEX_PATH = gi_db.DATA / "case_index.sqlite3"
UNOBTAINABLE_TSV = gi_db.DATA / "unobtainable_openalex_screen.tsv"
SEVERITY = {"high": 0, "medium": 1, "medium-unlikely": 2, "low": 3}
TIER_LABEL = {1: "you: problem", 2: "AI: problem", 3: "measured, unreviewed", 4: "unsure", 5: "no full text"}

SCHEMA = """
drop table if exists cases; drop table if exists case_dois; drop table if exists names;
drop table if exists places; drop table if exists fields; drop table if exists places_view;
create table cases (
    pair text primary key,        -- pair_lo|pair_hi
    gi integer,                   -- GI-NN page number, when there is a page
    pair_id integer,              -- leads.pair_id (no-full-text pairs)
    doi_a text, doi_b text, title_a text, title_b text, year_a text, year_b text,
    copying text,                 -- 'a' / 'b': the later paper; null: order unknown (both count)
    tier integer, severity text, type text, score real, sort_key real, basis text);
create table case_dois (pair text, side text, doi text,   -- doi lower case
    copying integer);             -- 1: this side is the copying paper, or the order is unknown
create table names (name_id integer primary key, place text unique, place_key text);
create table places (             -- per paper (DOI) and author, not per pair: a paper is in many pairs
    doi text, author text, position integer, name_id integer,
    inst_id text, ror text, country text, source text, years text,
    now integer,                  -- 1: where the author is now (OpenAlex last known, current ORCID job, a check)
    since_paper integer,          -- 1: on the byline, now, or a stay that ended in/after the paper's year
    disowned text);               -- the author check that disowns it, '' when none
create table fields (doi text, name text, name_key text, level text, primary_topic integer);
"""


def fold(s):
    s = unicodedata.normalize("NFKD", s or "")
    return " ".join("".join(c for c in s if not unicodedata.combining(c)).lower().replace("\u2013", "-").split())


def short_id(x):
    return (x or "").rstrip("/").rsplit("/", 1)[-1] or None


# ---- which pairs
def latest_agent(db):
    """{pair: agent_reviews row} -- the latest review of each pair."""
    out = {}
    for r in db.execute("select * from agent_reviews order by agent_review_id"):
        out[f"{r['pair_lo']}|{r['pair_hi']}"] = r
    return out


def side_of(doi, doi_a, doi_b):
    d = (doi or "").lower()
    return "a" if d and d == (doi_a or "").lower() else "b" if d and d == (doi_b or "").lower() else None


def by_year(ya, yb):
    try:
        ya, yb = int(str(ya)[:4]), int(str(yb)[:4])
    except (TypeError, ValueError):
        return None
    return "b" if ya < yb else "a" if yb < ya else None      # the copying (later) side


def collect_pairs(db):
    """{pair: case dict} for every pair in tiers 1-5."""
    import gi_write_pages
    agent = latest_agent(db)
    human = {f"{r['pair_lo']}|{r['pair_hi']}": r for r in db.execute("select * from reviews")}
    ft = {f"{r['pair_lo']}|{r['pair_hi']}": r for r in db.execute(
        f"select * from fulltext where ft_verdict in {gi_db.CASE_VERDICTS_SQL}")}
    cases = {}

    def base(key, doi_a, doi_b):
        return cases.setdefault(key, {"pair": key, "gi": None, "pair_id": None, "doi_a": doi_a, "doi_b": doi_b,
                                      "title_a": None, "title_b": None, "year_a": None, "year_b": None,
                                      "copying": None, "tier": None, "severity": None, "type": None,
                                      "score": None, "basis": ""})

    keys = set(ft) | set(human) | {k for k, r in agent.items() if r["decision"] in ("problem", "unsure")}
    for key in keys:
        h, a, f = human.get(key), agent.get(key), ft.get(key)
        src = f or a or h
        c = base(key, src["doi_a"], src["doi_b"])
        hd = h and (h["decision"] or {"copying": "problem", "unsure": "unsure"}.get(h["verdict"], "no problem"))
        ad = a and a["decision"]
        if hd == "problem":
            c.update(tier=1, severity=h["severity"] or (a["severity"] if ad == "problem" else None),
                     type=h["type"] or (a["type"] if a else None))
        elif hd and hd != "unsure":
            del cases[key]
            continue
        elif ad == "problem":
            c.update(tier=2, severity=a["severity"], type=a["type"])
        elif ad == "no problem":
            del cases[key]
            continue
        elif f and not (hd or ad):
            c.update(tier=3)
        elif hd == "unsure" or ad == "unsure":
            c.update(tier=4, severity=a["severity"] if a else None, type=a["type"] if a else None)
        else:
            del cases[key]
            continue
        if f:
            c.update(gi=f["page_number"], year_a=f["year_a"], year_b=f["year_b"],
                     score=max(f["ft_pct_a"] or 0, f["ft_pct_b"] or 0))
        # the copying side: the agent read both papers; else the page's order; else years
        if a and a["earlier_paper"] in ("A", "B"):
            earlier_doi = a["doi_a"] if a["earlier_paper"] == "A" else a["doi_b"]
            e = side_of(earlier_doi, c["doi_a"], c["doi_b"])
            c["copying"], c["basis"] = {"a": "b", "b": "a"}.get(e), "agent review"
        if not c["copying"] and f:
            e = gi_write_pages.earlier_side(f)
            c["copying"], c["basis"] = {"a": "b", "b": "a"}.get(e), "page order"
        if not c["copying"]:
            c["copying"], c["basis"] = by_year(c["year_a"], c["year_b"]), "year"
    n = len(cases)
    if UNOBTAINABLE_TSV.exists():
        with open(UNOBTAINABLE_TSV, newline="", encoding="utf-8") as fh:
            for r in csv.DictReader(fh, delimiter="\t"):
                if r["eliminated"] == "1":
                    continue
                lo, hi = gi_db.pair_lo_hi(r["doi_a"], r["doi_b"])
                key = f"{lo}|{hi}"
                if key in cases or key in human or (key in agent and agent[key]["decision"] == "no problem"):
                    continue
                c = base(key, r["doi_a"], r["doi_b"])
                c.update(tier=5, pair_id=int(r["pair_id"]), score=float(r["p"] or 0), year_a=r["year_a"],
                         year_b=r["year_b"], title_a=r["title_a"].strip() or None, title_b=r["title_b"].strip() or None)
                c["copying"], c["basis"] = by_year(r["year_a"], r["year_b"]), "year"
    log.info("%d reviewed / measured pairs, %d no-full-text pairs", n, len(cases) - n)
    for c in cases.values():
        c["sort_key"] = c["tier"] * 10 + SEVERITY.get(c["severity"] or "", 4) - (c["score"] or 0) / 1000
    return cases


# ---- places
def inst_names(db):
    """{OpenAlex institution id: (name, country, ror)} for lineage lookups."""
    return {r[0]: (r[1], r[2], r[3]) for r in db.execute("select inst_id, name, country, ror from oa_institutions")}


def _inst_places(insts, names, source, years=""):
    """Places from OpenAlex institution dicts, parents (lineage) included as '<source> (parent)'."""
    out, seen = [], set()
    for i in insts or []:
        iid = short_id(i.get("id"))
        if iid in seen:
            continue
        seen.add(iid)
        out.append((i.get("display_name") or i.get("name"), iid, short_id(i.get("ror")),
                    i.get("country_code") or i.get("country"), source, years))
        for p in i.get("lineage") or []:
            pid = short_id(p)
            if pid in seen or pid not in names:
                continue
            seen.add(pid)
            nm, cc, ror = names[pid]
            out.append((nm, pid, ror, cc, source + " (parent)", years))
    return out


def _years(ys):
    ys = sorted(y for y in ys or [] if y)
    return "" if not ys else str(ys[0]) if ys[0] == ys[-1] else f"{ys[0]}-{ys[-1]}"


def author_places(row, names):
    """[(place, inst_id, ror, country, source, years, now)] for one authorship row."""
    out = []
    raw = json.loads(row["sraw"]) if row["sraw"] else {}
    if raw.get("institutions"):
        out += [(*p, 0) for p in _inst_places(raw["institutions"], names, "byline")]
    else:
        out += [(i.get("name"), i.get("id"), i.get("ror"), i.get("country"), "byline", "", 0)
                for i in json.loads(row["byline"] or "[]")]
    if row["raw_university"]:
        out.append((row["raw_university"], None, None, None, "byline text", "", 0))
    au = json.loads(row["araw"]) if row["araw"] else {}
    if au:
        out += [(*p, 1) for p in _inst_places(au.get("last_known_institutions"), names, "OpenAlex now")]
        for a in au.get("affiliations") or []:
            out += [(*p, 0) for p in _inst_places([a.get("institution") or {}], names, "OpenAlex past",
                                                   _years(a.get("years")))]
    elif row["ainst"]:
        out += [(i.get("name"), i.get("id"), i.get("ror"), i.get("country"), "OpenAlex now", "", 1)
                for i in json.loads(row["ainst"])]
    if row["orcid"]:
        if row["orec"]:
            for sec, org, role, start, end, cc in gi_metadata.orcid_affiliations(json.loads(row["orec"])):
                y = f"{(start or '?')[:4]}-{(end or '')[:4] or 'now'}" if start or end else ""
                current = int(sec == "employments" and not end)
                out.append((org, None, None, cc, f"ORCID {sec[:-1]}" + (f" ({role})" if role else ""), y, current))
        elif row["oemp"]:
            for e in json.loads(row["oemp"]):
                out.append((e.get("name"), None, None, e.get("country"), "ORCID employment", "",
                            int(not e.get("end"))))
    return out


def since_paper(source, years, now, paper_year):
    """1 when the place ties the author to it at the paper's time or later: the byline, a current place, a stay
    with an end year in or after the paper's year, or no dates / no paper year to compare (can't tell)."""
    if now or source.startswith(("byline", "check")):
        return 1
    m = re.findall(r"\d{4}|now", years or "")
    if not m or not paper_year:
        return 1
    return int(m[-1] == "now" or int(m[-1]) >= paper_year)


def paper_years(db, cases):
    """{doi (lower): publication year}: OpenAlex's, else the year the case row gives."""
    out = {}
    for c in cases.values():
        for s in ("a", "b"):
            d, y = (c[f"doi_{s}"] or "").lower(), str(c[f"year_{s}"] or "")[:4]
            if d and y.isdigit():
                out.setdefault(d, int(y))
    dois = sorted(out.keys() | {(c[f"doi_{s}"] or "").lower() for c in cases.values() for s in "ab"})
    for i in range(0, len(dois), ga.CHUNK):
        chunk = dois[i:i + ga.CHUNK]
        for d, y in db.execute(f"""select doi, json_extract(raw, '$.publication_year') from oa_work_records
                                   where raw is not null and doi in ({ga._qs(chunk)})""", chunk):
            if y:
                out[d] = int(y)
    return out


def build_places(db, idx, dois, years, names):
    log.info("places for %d DOIs", len(dois))
    name_ids = {}
    t0 = time.time()
    for i in range(0, len(dois), 2000):
        chunk = dois[i:i + 2000]
        checks = ga.load_author_checks(db, chunk)
        rows = db.execute(f"""select s.doi, s.position, coalesce(s.name, au.name) name, s.institutions byline,
                                     s.raw sraw, s.raw_university, au.raw araw, au.institutions ainst, au.orcid,
                                     r.raw orec, e.raw oemp
                              from oa_authorships s left join oa_authors au using (author_id)
                              left join orcid_records r on r.orcid = au.orcid
                              left join orcid_employments e on e.orcid = au.orcid
                              where s.doi in ({ga._qs(chunk)}) order by s.doi, s.position""", chunk).fetchall()
        by_doi = {}
        for r in rows:
            by_doi.setdefault(r["doi"], []).append(r)
        out = []
        for d, authors in by_doi.items():
            assigned = ga.assign_checks(checks.get(d, []), [a["name"] or "" for a in authors])
            for k, a in enumerate(authors):
                cs = assigned.get(k, [])
                wide = ga.pick_check(cs, "")
                earlier = next((c for c in cs if c["verdict"] == "on earlier paper"), None)
                places = author_places(a, names)
                for c in cs:
                    if c["verdict"] in ("confirmed", "moved") and (c["now_at"] or c["university"]):
                        places.append((c["now_at"] or c["university"], None, None, c["now_country"],
                                       f"check ({c['checked_by']}: {c['verdict']})", "", 1))
                seen = set()
                for place, iid, ror, cc, source, yrs, now in places:
                    if not place or (place, source, yrs) in seen:
                        continue
                    seen.add((place, source, yrs))
                    why = ""
                    if earlier:
                        why = f"on earlier paper ({earlier['checked_by']})"
                    elif not source.startswith(("byline", "check")):
                        c = ga.pick_check(cs, place)
                        if c is not None and c["university"] and c["verdict"] in ga.NOT_THEIRS:
                            why = f"{c['verdict']} ({c['checked_by']})"
                        elif wide and wide["verdict"] in ga.NOT_THEIRS:
                            why = f"{wide['verdict']} ({wide['checked_by']})"
                    if place not in name_ids:
                        name_ids[place] = len(name_ids) + 1
                    out.append((d, a["name"], a["position"], name_ids[place], iid, ror, (cc or "").upper() or None,
                                source, yrs, now, since_paper(source, yrs, now, years.get(d)), why))
        idx.executemany("insert into places values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", out)
        idx.commit()
        if (i // 2000) % 10 == 9 or i + 2000 >= len(dois):
            log.info("  %d/%d DOIs, %.0f s", min(i + 2000, len(dois)), len(dois), time.time() - t0)
    idx.executemany("insert into names values (?, ?, ?)", [(n, p, fold(p)) for p, n in name_ids.items()])
    idx.commit()


def build_fields(db, idx, dois, cases):
    titles = {}
    for i in range(0, len(dois), ga.CHUNK):
        chunk = dois[i:i + ga.CHUNK]
        out = []
        for d, raw in db.execute(f"select doi, raw from oa_work_records where doi in ({ga._qs(chunk)})", chunk):
            w = json.loads(raw) if raw else {}
            if not w:
                continue
            titles[d] = w.get("title") or w.get("display_name")
            rows = []
            pt = w.get("primary_topic") or {}
            if pt:
                rows.append((pt.get("display_name"), "topic", 1))
                for lvl in ("subfield", "field", "domain"):
                    rows.append(((pt.get(lvl) or {}).get("display_name"), lvl, 1))
            for t in w.get("topics") or []:
                if t.get("id") == pt.get("id"):
                    continue
                rows.append((t.get("display_name"), "topic", 0))
                for lvl in ("subfield", "field"):
                    rows.append(((t.get(lvl) or {}).get("display_name"), lvl, 0))
            rows += [(k.get("display_name"), "keyword", 0) for k in w.get("keywords") or []]
            best = {}
            for n, lvl, p in rows:                        # one row per name and level, primary if either is
                if n:
                    best[(n, lvl)] = max(best.get((n, lvl), 0), p)
            out += [(d, n, fold(n), lvl, p) for (n, lvl), p in best.items()]
        for d, raw in db.execute(f"select doi, raw from crossref_works where doi in ({ga._qs(chunk)})", chunk):
            for subj in dict.fromkeys((json.loads(raw).get("subject") or []) if raw else []):
                out.append((d, subj, fold(subj), "crossref subject", 0))
        idx.executemany("insert into fields values (?, ?, ?, ?, ?)", out)
        idx.commit()
    # titles: OpenAlex, else what the case row already has, else the index's own metadata
    for c in cases.values():
        for s in ("a", "b"):
            d = (c[f"doi_{s}"] or "").lower()
            c[f"title_{s}"] = titles.get(d) or c[f"title_{s}"]
            if not c[f"title_{s}"] and d:
                r = db.execute("select title from documents where lower(doi) = ? or dkey = ? limit 1",
                               (d, d.removeprefix("gi:"))).fetchone()
                c[f"title_{s}"] = r[0] if r else None


def cmd_build(args):
    db = gi_db.connect()
    idx = sqlite3.connect(args.index)
    idx.executescript(SCHEMA)
    cases = collect_pairs(db)
    years = paper_years(db, cases)
    for c in cases.values():
        for s in ("a", "b"):
            c[f"doi_{s}"] = (c[f"doi_{s}"] or "").lower() or None
            if not c[f"year_{s}"] and c[f"doi_{s}"] in years:
                c[f"year_{s}"] = str(years[c[f"doi_{s}"]])
    idx.executemany("insert into case_dois values (?, ?, ?, ?)",
                    [(c["pair"], s, c[f"doi_{s}"], int(c["copying"] in (None, s)))
                     for c in cases.values() for s in ("a", "b") if c[f"doi_{s}"]])
    dois = sorted({c[f"doi_{s}"] for c in cases.values() for s in ("a", "b")
                   if (c[f"doi_{s}"] or "").startswith("10.")})
    build_places(db, idx, dois, years, inst_names(db))
    build_fields(db, idx, dois, cases)
    cols = ["pair", "gi", "pair_id", "doi_a", "doi_b", "title_a", "title_b", "year_a", "year_b", "copying", "tier",
            "severity", "type", "score", "sort_key", "basis"]
    idx.executemany(f"insert into cases values ({', '.join('?' * len(cols))})",
                    [tuple(c[k] for k in cols) for c in cases.values()])
    idx.executescript("""
        create index case_dois_pair on case_dois(pair); create index case_dois_doi on case_dois(doi);
        create index places_doi on places(doi); create index places_name on places(name_id);
        create index places_inst on places(inst_id); create index places_ror on places(ror);
        create index fields_doi on fields(doi); create index fields_key on fields(name_key);
        create index cases_sort on cases(sort_key);""")
    idx.commit()
    for t, n in idx.execute("select tier, count(*) from cases group by 1"):
        log.info("tier %d %-22s %6d pairs", t, TIER_LABEL[t], n)
    q = lambda sql: idx.execute(sql).fetchone()[0]
    log.info("%d papers: %d with places, %d with fields; %d place rows, %d names -> %s", len(dois),
             q("select count(distinct doi) from places"), q("select count(distinct doi) from fields"),
             q("select count(*) from places"), q("select count(*) from names"), args.index)


# ---- queries
def place_filter(args):
    """(sql, params) on places p: the query's university / country / now / time / disowned options."""
    where, params = [], []
    if args.university:
        u = args.university.strip()
        if re.fullmatch(r"[Ii]\d+", u):
            where.append("p.inst_id = ?")
            params.append(u.upper())
        elif re.fullmatch(r"0[a-z0-9]{8}", u):
            where.append("p.ror = ?")
            params.append(u)
        else:
            where.append("p.name_id in (select name_id from names where place_key like ?)")
            params.append(f"%{fold(u)}%")
    if args.country:
        where.append(f"p.country in ({ga._qs(args.country)})")
        params += [c.upper() for c in args.country]
    if args.now:
        where.append("p.now = 1")
    elif args.byline_or_now:
        where.append("(p.now = 1 or p.source like 'byline%')")
    elif not args.any_time:
        where.append("p.since_paper = 1")
    if not args.include_disowned:
        where.append("p.disowned = ''")
    return " and ".join(where) or "1", params


def side_sql(args):
    return "1" if args.any_side else "cd.copying = 1"


def reported_gi():
    """GI numbers of every case already reported (gi_western_csv.reported_cases: the site's cases.json
    'reported' date, or a send / noted audience in gi_reports.py's case_reports, as of its last sync)."""
    import gi_western_csv
    db = sqlite3.connect(f"file:{gi_db.DB_PATH}?mode=ro", uri=True)
    return {int(m.group(1)) for c in gi_western_csv.reported_cases(db)
            if (m := re.fullmatch(r"GI-(\d+)", c.strip(), re.I))}


def matching_cases(args):
    """('cases c where ...', params): the cases matching every filter given."""
    where, params = [f"c.tier in ({ga._qs(args.tiers)})"], list(args.tiers)
    if args.unreported:
        rep = reported_gi()
        if rep:
            where.append(f"(c.gi is null or c.gi not in ({ga._qs(rep)}))")
            params += sorted(rep)
    if args.type:
        where.append("lower(coalesce(c.type, '')) like ?")
        params.append(f"%{args.type.lower()}%")
    if args.university or args.country:
        pw, pp = place_filter(args)
        where.append(f"""exists (select 1 from case_dois cd join places p on p.doi = cd.doi
                                 where cd.pair = c.pair and {side_sql(args)} and {pw})""")
        params += pp
    if args.field:
        where.append("""exists (select 1 from case_dois cd join fields f on f.doi = cd.doi
                                where cd.pair = c.pair and f.name_key like ?)""")
        params.append(f"%{fold(args.field)}%")
    return "cases c where " + " and ".join(where), params


def cmd_find(args):
    if not (args.university or args.field or args.country):
        sys.exit("find: give --university, --field or --country")
    idx = sqlite3.connect(f"file:{args.index}?mode=ro", uri=True)
    idx.row_factory = sqlite3.Row
    sql, params = matching_cases(args)
    order, oparams = "c.sort_key", []
    if args.field:      # within a tier, a match on the primary topic first
        order = """c.tier, (select max(f.primary_topic) from case_dois cd join fields f on f.doi = cd.doi
                            where cd.pair = c.pair and f.name_key like ?) desc, c.sort_key"""
        oparams = [f"%{fold(args.field)}%"]
    rows = idx.execute(f"select c.* from {sql} order by {order} limit ?", (*params, *oparams, args.limit)).fetchall()
    total = idx.execute(f"select count(*) from {sql}", params).fetchone()[0]
    out = []
    for c in rows:
        places = []
        if args.university or args.country:
            pw, pp = place_filter(args)
            places = idx.execute(f"""select cd.side, p.*, n.place from case_dois cd join places p on p.doi = cd.doi
                                     join names n using (name_id) where cd.pair = ? and {side_sql(args)} and {pw}
                                     order by cd.side, p.position, p.now desc""", (c["pair"], *pp)).fetchall()
        flds = idx.execute("""select f.name, f.level, max(f.primary_topic) primary_topic from case_dois cd
                              join fields f on f.doi = cd.doi where cd.pair = ? and f.name_key like ?
                              group by f.name, f.level order by 3 desc""",
                           (c["pair"], f"%{fold(args.field)}%")).fetchall() if args.field else []
        out.append((c, places, flds))
    if args.csv:
        write_csv(args.csv, out)
        print(f"{len(out)} of {total} matching pairs -> {args.csv}")
        return
    print(f"{total} pairs match; the {len(out)} most likely first\n")
    for n, (c, places, flds) in enumerate(out, 1):
        print_case(n, c, places, flds)


def label(c):
    who = f"GI-{c['gi']}" if c["gi"] else f"pair {c['pair_id']}" if c["pair_id"] else c["pair"]
    extra = ", ".join(x for x in (c["type"], c["severity"]) if x)
    score = (f"model p={c['score']:.2f}" if c["tier"] == 5 else f"{c['score']:.0f}% shared") if c["score"] else ""
    return f"{who}  [{TIER_LABEL[c['tier']]}{'; ' + extra if extra else ''}{'; ' + score if score else ''}]"


def place_lines(places):
    """One line per author and place: 'Name: Place (CC) -- source years; source years'."""
    grouped = {}
    for p in places:
        g = grouped.setdefault((p["author"], p["place"]), [p["country"], [], p["disowned"]])
        g[0] = g[0] or p["country"]
        g[1].append(f"{p['source']}{' ' + p['years'] if p['years'] else ''}")
    return [f"{who}: {place} ({cc or '?'}) -- {'; '.join(dict.fromkeys(srcs))}"
            + (f"  [disowned: {dis}]" if dis else "") for (who, place), (cc, srcs, dis) in grouped.items()]


def print_case(n, c, places, flds):
    print(f"{n:3}. {label(c)}")
    for s in ("a", "b"):
        role = "copying" if c["copying"] == s else "earlier" if c["copying"] else "?"
        print(f"     {role:8} {c[f'year_{s}'] or '----'}  {(c[f'title_{s}'] or '(no title)')[:100]}  "
              f"doi:{c[f'doi_{s}']}")
    for line in place_lines(places)[:8]:
        print(f"       {line}")
    if flds:
        print("       field: " + "; ".join(f"{f['name']} ({f['level']}{', primary' if f['primary_topic'] else ''})"
                                         for f in flds[:4]))
    print()


def write_csv(path, out):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["rank", "case", "tier", "type", "severity", "score", "copying_doi", "copying_title",
                    "copying_year", "earlier_doi", "earlier_title", "earlier_year", "order_known", "matched_places",
                    "fields"])
        for n, (c, places, flds) in enumerate(out, 1):
            cs = c["copying"] or "b"
            es = {"a": "b", "b": "a"}[cs]
            w.writerow([n, f"GI-{c['gi']}" if c["gi"] else c["pair_id"] or c["pair"], TIER_LABEL[c["tier"]],
                        c["type"], c["severity"], c["score"], c[f"doi_{cs}"], c[f"title_{cs}"], c[f"year_{cs}"],
                        c[f"doi_{es}"], c[f"title_{es}"], c[f"year_{es}"], int(bool(c["copying"])),
                        " | ".join(place_lines(places)), "; ".join(f["name"] for f in flds)])


def cmd_top(args):
    """Universities / countries / fields by the number of matching pairs, and of tier 1-2 pairs among them."""
    idx = sqlite3.connect(f"file:{args.index}?mode=ro", uri=True)
    sql, params = matching_cases(args)
    if args.what in ("universities", "countries"):
        pw, pp = place_filter(args)
        col = "p.country" if args.what == "countries" else "n.place"
        q = f"""select {col}, count(distinct c.pair), count(distinct case when c.tier <= 2 then c.pair end)
                from {sql.replace('cases c where', f'''cases c join case_dois cd on cd.pair = c.pair and {side_sql(args)}
                      join places p on p.doi = cd.doi join names n using (name_id) where {pw} and''', 1)}
                and {col} is not null group by {col} order by 2 desc, 3 desc limit ?"""
        rows = idx.execute(q, (*pp, *params, args.limit)).fetchall()
    else:
        q = f"""select f.name, count(distinct c.pair), count(distinct case when c.tier <= 2 then c.pair end)
                from {sql.replace('cases c where', '''cases c join case_dois cd on cd.pair = c.pair
                      join fields f on f.doi = cd.doi where f.level = ? and''', 1)}
                group by f.name order by 2 desc, 3 desc limit ?"""
        rows = idx.execute(q, (args.level, *params, args.limit)).fetchall()
    head = {"universities": "university", "countries": "country", "fields": args.level}[args.what]
    print(f"{'pairs':>6} {'tier 1-2':>8}  {head}")
    for name, n, n12 in rows:
        print(f"{n:6} {n12:8}  {name}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--index", default=str(INDEX_PATH))
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("build")
    for name in ("find", "top"):
        p = sub.add_parser(name)
        if name == "top":
            p.add_argument("what", choices=["universities", "fields", "countries"])
            p.add_argument("--level", default="field", choices=["topic", "subfield", "field", "domain", "keyword",
                                                                 "crossref subject"], help="top fields: which level")
        p.add_argument("--university", help="name substring, OpenAlex institution id (I...) or ROR id")
        p.add_argument("--field", help="topic / subfield / field / domain / keyword / subject substring")
        p.add_argument("--country", nargs="+", help="two-letter codes of the matched place")
        p.add_argument("--tiers", nargs="+", type=int, default=[1, 2, 3, 4, 5])
        p.add_argument("--type", help="substring of the review type: cross, data, recycling, duplicate")
        p.add_argument("--now", action="store_true",
                       help="only where the author is now (OpenAlex last known, current ORCID job, a check)")
        p.add_argument("--byline-or-now", action="store_true",
                       help="only the byline, or where the author is now (no past stays)")
        p.add_argument("--unreported", action="store_true",
                       help="leave out cases already reported (site cases.json, gi_reports.py's case_reports)")
        p.add_argument("--any-time", action="store_true",
                       help="also places the author had left before the paper came out")
        p.add_argument("--any-side", action="store_true", help="match the earlier paper's authors too")
        p.add_argument("--include-disowned", action="store_true")
        p.add_argument("--limit", type=int, default=40)
        if name == "find":
            p.add_argument("--csv", help="write the results here instead of printing")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    {"build": cmd_build, "find": cmd_find, "top": cmd_top}[args.command](args)


if __name__ == "__main__":
    main()
