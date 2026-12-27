"""Web-check whether a case's copying-paper authors really are tied to a US (or other) institution.

Input: a gi_case_index.py find CSV (its matched_places column names the author / place / source the index
found). One agent per case (`claude -p`, claude.ai subscription only, WebSearch + WebFetch) looks each listed
author up -- the paper's own byline, institutional staff pages, ORCID, Google Scholar, LinkedIn, lab pages --
and says whether the person on THIS paper is (or was, when it came out) at that institution, or is a namesake
OpenAlex merged in. Results go to data/case_index_reports/web_author_checks.sqlite3 (table checks, one row per
case and author); a case already checked is skipped, so re-running resumes. Stops on a usage-limit message.

Usage (from general_index/):
  gi_web_author_check.py run data/case_index_reports/us_ai_only_tier2_2026-12-26.csv [--parallel 3] [--limit N]
  gi_web_author_check.py report [--csv FILE]          # one row per case and author, verdicts first
  gi_web_author_check.py load                         # into gi.sqlite3 author_checks (checked_by 'web'), then
                                                      #   gi_case_index.py build
Verdicts per author: confirmed_now (at a US institution now), confirmed_then (there when the paper came out,
not now / unknown now), byline_only (printed on the paper, no trace beyond it), namesake (the US record is a
different person), not_us (the author is elsewhere), untraced.
"""
import argparse
import csv
import json
import logging
import re
import sqlite3
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import gi_db

HERE = Path(__file__).resolve().parent
OUT = HERE / "data" / "case_index_reports"
DB = OUT / "web_author_checks.sqlite3"
LIMIT_HIT = re.compile(r"usage limit|limit reached|rate.?limit|hit your limit|out of extra usage", re.I)
log = logging.getLogger("web_author_check")

PROMPT = """You are checking where the authors of an academic paper really work, for a research-integrity
project. The paper below has been flagged as copying an earlier paper by other authors. Our metadata (OpenAlex,
ORCID) ties some of its authors to a US institution, but OpenAlex often merges different people who share a
name. Establish, with web searches, whether each LISTED AUTHOR of THIS paper really is tied to the listed US
institution.

Paper (the copying one):
{paper}

All authors on its byline, with the affiliations printed on the paper (from OpenAlex; may be incomplete):
{byline}

Authors to check, with the US places our data ties them to and where each tie comes from (byline = printed
on the paper; OpenAlex now = OpenAlex's last-known institution, which can be a merged namesake; ORCID
employment = the person's own ORCID record):
{places}

For each author to check: find the paper's own landing page or PDF if you can and read the byline and author
notes; search for the person with their field and the institution (staff/faculty pages, lab pages, ORCID,
Google Scholar, ResearchGate, LinkedIn, PubMed author lists, theses). Tie the person to the paper by field,
co-authors, country, or the paper itself being listed on their profile -- a matching name alone is not enough.
Don't contact anyone and don't log in anywhere.

Answer with ONLY a JSON object, no other text:
{{"authors": [{{"author": "<name as listed>", "verdict": "confirmed_now|confirmed_then|byline_only|namesake|not_us|untraced",
   "institution": "<the US institution established, or where they actually are>", "country": "<2-letter>",
   "position": "<role if found, e.g. assistant professor, PhD student>",
   "evidence": "<what links this person to the paper and to the institution, with URLs>",
   "confidence": "high|medium|low"}}],
 "case_summary": "<one sentence: is any author of this paper really at a US institution?>"}}
verdict: confirmed_now = this paper's author is at the US institution now; confirmed_then = was there when the
paper came out but not now or now unknown; byline_only = printed on the paper but nothing else found;
namesake = the US record belongs to someone else; not_us = the author is at a non-US institution;
untraced = can't tell."""


def tdb():
    OUT.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB)
    db.execute("""create table if not exists checks (case_key text, author text, verdict text, institution text,
                  country text, position text, evidence text, confidence text, primary key (case_key, author))""")
    db.execute("""create table if not exists runs (case_key text primary key, doi text, title text,
                  summary text, raw text, cost_usd real, seconds real, created_at text)""")
    return db


def load_cases(path):
    rows = list(csv.DictReader(open(path, encoding="utf-8")))
    for r in rows:
        r["places"] = [p.strip() for p in (r.get("matched_places") or "").split(" | ") if p.strip()]
    return rows


def byline(gdb, doi):
    out = []
    for pos, name, insts, raw in gdb.execute(
            "select position, name, institutions, raw from oa_authorships where doi = ? order by position",
            (doi.lower(),)):
        try:
            names = "; ".join(f"{i.get('name')} ({i.get('country') or '?'})" for i in json.loads(insts or "[]"))
        except ValueError:
            names = ""
        out.append(f"  {pos + 1}. {name}: {names or raw or '(no affiliation recorded)'}")
    return "\n".join(out) or "  (no authorship record cached)"


def prompt_for(gdb, c):
    paper = (f"  title: {c['copying_title']}\n  year: {c['copying_year']}\n  DOI: {c['copying_doi']}"
             f" (https://doi.org/{c['copying_doi']})\n  the earlier paper it copies: {c['earlier_title']}"
             f" ({c['earlier_year'] or 'n.d.'})")
    return PROMPT.format(paper=paper, byline=byline(gdb, c["copying_doi"]),
                         places="\n".join(f"  - {p}" for p in c["places"]))


def parse(text):
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return None
    for end in range(len(m.group(0)), 0, -1):
        try:
            return json.loads(m.group(0)[:end])
        except ValueError:
            continue
    return None


def run_one(c, prompt, model):
    import gi_review_cli
    cmd = ["claude", "-p", prompt, "--model", model, "--output-format", "json",
           "--permission-mode", "dontAsk", "--allowedTools", "WebSearch", "WebFetch"]
    t0 = time.time()
    res = subprocess.run(cmd, capture_output=True, text=True, env=gi_review_cli.agent_env(), timeout=1800, cwd=OUT)
    try:
        out = json.loads(res.stdout)
    except ValueError:
        return c, None, f"no JSON from claude (exit {res.returncode}): {res.stderr[-400:]}", 0, time.time() - t0
    raw = str(out.get("result") or "")
    if out.get("is_error") or LIMIT_HIT.search(raw[:300]):
        return c, None, f"claude error: {raw[:400]}", out.get("total_cost_usd") or 0, time.time() - t0
    return c, parse(raw), raw, out.get("total_cost_usd") or 0, time.time() - t0


def cmd_run(args):
    import gi_review_cli
    db, gdb = tdb(), sqlite3.connect(f"file:{gi_db.DB_PATH}?mode=ro", uri=True)
    done = {r[0] for r in db.execute("select case_key from runs")}
    todo = [c for c in load_cases(args.csv) if c["case"] not in done and c["places"]][:args.limit]
    log.info("%d cases to check (model %s, %d at a time)", len(todo), args.model, args.parallel)
    if args.dry_run:
        if todo:
            print(prompt_for(gdb, todo[0]))
        return
    if not todo:
        return
    why = gi_review_cli.subscription_problem()
    if why:
        sys.exit(f"not starting agents: {why}")
    total, n = 0.0, 0
    with ThreadPoolExecutor(args.parallel) as pool:
        futs = [pool.submit(run_one, c, prompt_for(gdb, c), args.model) for c in todo]
        for f in as_completed(futs):
            c, v, raw, cost, secs = f.result()
            total += cost
            if v is None:
                log.error("%s: %s", c["case"], (raw or "")[:300])
                if LIMIT_HIT.search(raw or ""):
                    log.error("usage limit reached: stopping; finished cases are kept")
                    for g in futs:
                        g.cancel()
                    sys.exit(3)
                continue
            n += 1
            for a in v.get("authors") or []:
                db.execute("insert or replace into checks values (?, ?, ?, ?, ?, ?, ?, ?)",
                           (c["case"], a.get("author"), a.get("verdict"), a.get("institution"), a.get("country"),
                            a.get("position"), a.get("evidence"), a.get("confidence")))
            db.execute("insert or replace into runs values (?, ?, ?, ?, ?, ?, ?, datetime('now'))",
                       (c["case"], c["copying_doi"], c["copying_title"], v.get("case_summary"), raw, cost, secs))
            db.commit()
            log.info("%s: %s ($%.2f, %.0fs)", c["case"],
                     ", ".join(f"{a.get('author')}={a.get('verdict')}" for a in v.get("authors") or []), cost, secs)
    log.info("done: %d cases, $%.2f API-equivalent", n, total)


ORDER = {"confirmed_now": 0, "confirmed_then": 1, "byline_only": 2, "untraced": 3, "namesake": 4, "not_us": 5}


def cmd_report(args):
    db = tdb()
    rows = db.execute("""select k.case_key, r.title, r.doi, k.author, k.verdict, k.institution, k.country,
                         k.position, k.confidence, k.evidence, r.summary from checks k join runs r using (case_key)
                         """).fetchall()
    rows.sort(key=lambda r: (ORDER.get(r[4], 9), r[0]))
    head = ["case", "title", "doi", "author", "verdict", "institution", "country", "position", "confidence",
            "evidence", "case_summary"]
    if args.csv:
        with open(args.csv, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(head)
            w.writerows(rows)
        print(f"{len(rows)} rows -> {args.csv}")
    counts = {}
    for r in rows:
        counts[r[4]] = counts.get(r[4], 0) + 1
    cases = {}
    for r in rows:
        cases[r[0]] = min(cases.get(r[0], 9), ORDER.get(r[4], 9))
    print("authors:", counts)
    print("cases by best author verdict:",
          {v: sum(1 for x in cases.values() if x == i) for v, i in ORDER.items()})


WEB_TO_CHECK = {"confirmed_now": "confirmed", "confirmed_then": "byline", "byline_only": "byline",
                "namesake": "different person", "untraced": "untraced"}      # not_us: elsewhere / moved


def cmd_load(args):
    """Every web check into gi.sqlite3's author_checks as checked_by 'web' (author-wide, university ''):
    gi_affiliations' sync of the case agents' files only rewrites 'agent' rows, so these stay; yours still win."""
    import gi_affiliations as ga
    db = tdb()
    gdb = sqlite3.connect(gi_db.DB_PATH)
    ga.ensure_tables(gdb)
    rows = db.execute("""select k.case_key, r.doi, k.author, k.verdict, k.institution, k.country, k.evidence,
                         k.confidence from checks k join runs r using (case_key)""").fetchall()
    out = []
    for case, doi, author, verdict, inst, country, evidence, conf in rows:
        cc = (country or "").upper()
        v = WEB_TO_CHECK.get(verdict) or ("moved" if cc in ga.TARGET_COUNTRIES else "elsewhere")
        now_at = inst if verdict in ("confirmed_now", "not_us") else ""
        out.append(((doi or "").lower(), author, "", v, now_at, cc if now_at else "",
                    f"web check ({verdict}, {conf}): {evidence}", case if str(case).startswith("GI-") else None,
                    "web", time.strftime("%Y-%m-%d %H:%M:%S")))
    gdb.execute("delete from author_checks where checked_by = 'web'")
    gdb.executemany("insert or replace into author_checks values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", out)
    gdb.commit()
    print(f"{len(out)} web checks -> author_checks (checked_by 'web'); now run gi_case_index.py build")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="command", required=True)
    p = sub.add_parser("run")
    p.add_argument("csv")
    p.add_argument("--parallel", type=int, default=3)
    p.add_argument("--limit", type=int, default=10_000)
    p.add_argument("--model", default="sonnet")
    p.add_argument("--dry-run", action="store_true")
    sub.add_parser("load")
    p = sub.add_parser("report")
    p.add_argument("--csv")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    {"run": cmd_run, "report": cmd_report, "load": cmd_load}[args.command](args)


if __name__ == "__main__":
    main()
