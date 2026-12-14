"""Which GI cases were funded by a research agency -- the cases that may need reporting to a funder, not just a
journal. No agents and no API calls: everything comes from metadata gi_metadata.py already cached in gi.sqlite3
and from the later (copying) paper's own PDF.

Pairs covered:
  human      reviews.verdict = 'copying'
  ai         agent_reviews.decision = 'problem' (any prompt version)
  potential  fulltext verdict in CASE_VERDICTS (real/data overlap), not reviewed as not copying / same paper /
             legitimate reuse, with the later paper's PDF on disk
The later paper is the one an agency would care about (its grant paid for the copying). Which side is later:
the AI review's earlier_paper when there is one, else the comparison page's rule (gi_write_pages.earlier_side()).
When neither says, both sides are checked and the row says "later unknown".

Funding evidence for the later paper, per source:
  openalex   oa_work_records awards[] / funders[]       (funder name, award id)
  crossref   crossref_works funder[]                   (as the publisher deposited it)
  epmc       epmc_works grantsList.grant[]             (PubMed grants, NIH etc.)
  pdf        sentences of the PDF that state funding ("supported by", "grant no.", "funded by", ...)
Each funder name / statement is matched against AGENCIES (government and large charitable research funders
with a misconduct-reporting route). An agency hit is a lead to check by hand, not a finding: metadata funders
are sometimes wrong, and a grant acknowledged in the PDF may have paid for other work.

Usage:
  gi_grants.py [--out data/grants] [--no-pdf] [--limit N]
Writes OUT/case_funding.csv (one row per pair) and OUT/agency_cases.md (pairs with an agency hit, Western
agencies first).
"""
import argparse
import csv
import json
import re
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import gi_db  # noqa: E402

# (pattern, agency, country, western, reporting route). Patterns are matched case-sensitively where an
# acronym would otherwise hit ordinary words; full names are case-insensitive ((?i) inline).
AGENCIES = [
    # United States
    (r"\bNIH\b|(?i:national institutes? of health)|\bN[CIHL]{1,2}[A-Z]{0,3} NIH HHS\b|(?i:national (cancer|heart|eye|library of medicine|human genome) institute)"
     r"|(?i:national institutes? (of|on) (allergy|arthritis|biomedical|child health|deafness|dental|diabetes|drug abuse"
     r"|environmental health|general medical|mental health|minority|neurological|nursing|aging|alcohol|health and human"
     r"|neurological))|\bNI[A-Z]{1,4}\b(?= HHS)", "NIH", "US", 1, "HHS Office of Research Integrity (ORI) / NIH"),
    (r"\b(AHRQ|CDC|HRSA|SAMHSA|FDA)\b(?:.{0,10}HHS)?|(?i:agency for healthcare research|centers? for disease control)",
     "HHS (other PHS)", "US", 1, "HHS Office of Research Integrity (ORI)"),
    (r"(?i:national science foundation)(?!.{0,15}of china)|\bNSF\b(?!C)(?! of China)", "NSF", "US", 1, "NSF Office of Inspector General"),
    (r"(?i:department of energy)|\bDOE\b|\bDE-[A-Z]{2}\d{2}-\d|(?i:(sandia|los alamos|lawrence (livermore|berkeley)|argonne|oak ridge"
     r"|brookhaven|pacific northwest|idaho|renewable energy) national laborator)|(?i:fermilab|fermi national accelerator)", "DOE", "US", 1, "DOE Office of Inspector General"),
    (r"(?i:department of defense)|\bDoD\b|\bDARPA\b|(?i:office of naval research)|\bONR\b|\bAFOSR\b|\bARO\b|(?i:army research)",
     "DoD", "US", 1, "DoD Office of Inspector General"),
    (r"\bNASA\b|(?i:national aeronautics and space)", "NASA", "US", 1, "NASA Office of Inspector General"),
    (r"\bUSDA\b|(?i:department of agriculture)(?=.{0,40}(united states|u\.s\.|usda|nifa))|\bNIFA\b", "USDA", "US", 1,
     "USDA Office of Inspector General"),
    (r"(?i:veterans affairs)|\bVA\b(?= (merit|grant|award|health))", "VA", "US", 1, "VA Office of Research Oversight"),
    (r"\bNEH\b|(?i:national endowment for the humanities)", "NEH", "US", 1, "NEH Office of Inspector General"),
    (r"\bEPA\b|(?i:environmental protection agency)", "EPA", "US", 1, "EPA Office of Inspector General"),
    (r"\bNIST\b|\bNOAA\b|(?i:national institute of standards)|(?i:national oceanic)", "Commerce (NIST/NOAA)", "US", 1,
     "Commerce Office of Inspector General"),
    (r"(?i:department of education)(?=.{0,40}(u\.s\.|united states|IES))|\bIES\b(?= grant)", "US Dept of Education", "US", 1,
     "ED Office of Inspector General"),
    (r"\bUSAID\b", "USAID", "US", 1, "USAID Office of Inspector General"),
    (r"(?i:howard hughes)|\bHHMI\b|(?i:gates foundation)|(?i:robert wood johnson)", "US private foundation", "US", 1,
     "funder's grants office"),
    # United Kingdom / Ireland
    (r"\bUKRI\b|\b(EPSRC|BBSRC|MRC|ESRC|AHRC|NERC|STFC)\b|(?i:research council)(?=.{0,30}(uk|united kingdom))|\bInnovate UK\b|\bPPARC\b|\bSERC\b",
     "UKRI", "UK", 1, "UKRI research integrity team"),
    (r"\bNIHR\b|(?i:national institute for health (and care )?research)", "NIHR", "UK", 1, "NIHR research integrity"),
    (r"(?i:wellcome)", "Wellcome Trust", "UK", 1, "Wellcome research integrity"),
    (r"(?i:leverhulme)|(?i:british academy)|(?i:royal society)(?! of chemistry)", "UK charity/academy", "UK", 1,
     "funder's grants office"),
    (r"(?i:science foundation ireland)|\bSFI\b|(?i:health research board)|(?i:irish research council)", "Ireland (SFI/HRB/IRC)",
     "IE", 1, "funder's grants office"),
    # Europe
    (r"\bERC\b|(?i:european research council)", "ERC", "EU", 1, "ERC Executive Agency / European Commission"),
    (r"(?i:horizon 2020|horizon europe)|\bH2020\b|(?i:seventh framework programme)|\bFP7\b|(?i:marie (sk[lł]odowska-)?curie)"
     r"|(?i:european commission)|\bEC (project|contract|grant)|\bFP[56]\b|(?i:framework programme)|\bTMR\b|\bCOST action\b"
     r"|(?i:european cooperation in science)|(?i:european union)(?=.{0,40}(grant|fund|programme|program))", "European Commission", "EU", 1,
     "European Commission / OLAF"),
    (r"\bDFG\b|(?i:deutsche forschungsgemeinschaft)|(?i:german research foundation)|\bBMBF\b|(?i:bundes-? ?ministerium)", "Germany (DFG/BMBF)", "DE", 1,
     "DFG Ombudsman / funder"),
    (r"\bANR\b|(?i:agence nationale de la recherche)", "France (ANR)", "FR", 1, "ANR / OFIS"),
    (r"\bNWO\b|\bZonMw\b|(?i:netherlands organi[sz]ation for scientific)", "Netherlands (NWO)", "NL", 1, "NWO / LOWI"),
    (r"\bSNSF\b|(?i:swiss national science foundation)|\bSNF\b", "Switzerland (SNSF)", "CH", 1, "SNSF"),
    (r"(?i:vetenskapsr[aå]det|swedish research council)|\bFORMAS\b|\bVinnova\b", "Sweden (VR)", "SE", 1, "Npof / funder"),
    (r"(?i:research council of norway)|(?i:norges forskningsr[aå]d)", "Norway (RCN)", "NO", 1, "funder"),
    (r"(?i:academy of finland|research council of finland)", "Finland", "FI", 1, "TENK / funder"),
    (r"(?i:independent research fund denmark|danish national research foundation|novo nordisk foundation)", "Denmark", "DK", 1,
     "funder"),
    (r"\bFWF\b|(?i:austrian science fund)", "Austria (FWF)", "AT", 1, "funder"),
    (r"\bFWO\b|\bFNRS\b|(?i:research foundation.{0,3}flanders)|(?i:fund for scientific research)", "Belgium (FWO/FNRS)", "BE", 1, "funder"),
    (r"(?i:ministerio de ciencia)|\bMINECO\b|\bMICINN\b|(?i:agencia estatal de investigaci)", "Spain (AEI/MICINN)", "ES", 1, "funder"),
    (r"\bPRIN\b|\bMIUR\b|(?i:ministero dell.universit)", "Italy (MIUR/PRIN)", "IT", 1, "funder"),
    (r"\bFCT\b|(?i:funda[cç][aã]o para a ci[eê]ncia)", "Portugal (FCT)", "PT", 1, "funder"),
    (r"\bGA[CČ]R\b|(?i:grantov[aá] agentura|czech science foundation)", "Czechia (GAČR)", "CZ", 1, "funder"),
    (r"\bNCN\b|(?i:national science cent(er|re))(?=.{0,20}poland)|(?i:polish (national science|ministry))", "Poland (NCN/Ministry)",
     "PL", 1, "funder"),
    # Canada / Australia / NZ
    (r"\bNSERC\b|\bCIHR\b|\bSSHRC\b|(?i:natural sciences and engineering research council|canadian institutes of health"
     r"|social sciences and humanities research council)|(?i:canada foundation for innovation)", "Canada (Tri-Agency)", "CA", 1,
     "Secretariat on Responsible Conduct of Research (SRCR)"),
    (r"\bNHMRC\b|(?i:national health and medical research council)|\bARC\b(?= (discovery|linkage|future|centre|grant|DP|LP|FT|DE))"
     r"|(?i:australian research council)", "Australia (ARC/NHMRC)", "AU", 1, "ARIC (Australian Research Integrity Committee)"),
    (r"(?i:marsden fund)|(?i:health research council of new zealand)", "New Zealand", "NZ", 1, "funder"),
    # Rest of world (lower priority: memory 'paper-mills-non-western')
    (r"\bNSFC\b|(?i:national natural science foundation of china)|(?i:national science foundation of china)|\bNSF of China\b", "China (NSFC)", "CN", 0,
     "NSFC Supervision Committee"),
    (r"(?i:national key r ?& ?d program)|(?i:ministry of science and technology of (the people.s republic of )?china)", "China (MOST)",
     "CN", 0, "MOST"),
    (r"\bJSPS\b|\bKAKENHI\b|(?i:japan society for the promotion of science)|\bAMED\b|\bJST\b", "Japan (JSPS/JST/AMED)", "JP", 0, "funder"),
    (r"(?i:national research foundation of korea)|\bNRF\b(?=.{0,30}korea)", "Korea (NRF)", "KR", 0, "funder"),
    (r"\bCNPq\b|\bCAPES\b|\bFAPESP\b|\bFAPERJ\b|\bFAPEMIG\b", "Brazil (CNPq/CAPES/FAP)", "BR", 0, "funder"),
    (r"\bCONACYT\b|\bCONAHCYT\b", "Mexico (CONACYT)", "MX", 0, "funder"),
    (r"\bTÜBİTAK\b|\bTUBITAK\b", "Turkey (TÜBİTAK)", "TR", 0, "funder"),
    (r"\bDST\b(?=.{0,30}(india|SERB|INSPIRE))|\bSERB\b|\bICMR\b|\bCSIR\b|\bUGC\b|\bDBT\b(?=.{0,30}india)|\bAICTE\b",
     "India (DST/SERB/ICMR/CSIR/UGC)", "IN", 0, "funder"),
    (r"(?i:higher education commission)(?=.{0,30}pakistan)|\bHEC\b(?=.{0,30}pakistan)", "Pakistan (HEC)", "PK", 0, "funder"),
    (r"(?i:national research foundation)(?=.{0,30}south africa)", "South Africa (NRF)", "ZA", 0, "funder"),
    (r"(?i:deanship of scientific research)|(?i:king abdulaziz city)|\bKACST\b", "Saudi Arabia (DSR/KACST)", "SA", 0, "funder"),
    (r"(?i:ministry of science and technology)(?=.{0,30}taiwan)|\bMOST\b(?= \d{2,3}-\d)", "Taiwan (MOST/NSTC)", "TW", 0, "funder"),
    (r"(?i:russian (science|foundation for basic research))|\bRFBR\b|\bRSF\b", "Russia (RSF/RFBR)", "RU", 0, "funder"),
    (r"(?i:iran national science foundation)|\bINSF\b", "Iran (INSF)", "IR", 0, "funder"),
]
AGENCY_RX = [(re.compile(p), name, cc, w, route) for p, name, cc, w, route in AGENCIES]

# A sentence that states funding. Kept to funding verbs/nouns so a funder named in a reference or the body
# text doesn't count.
FUNDING_RX = re.compile(
    r"(funded by|supported (in part |partly |partially |financially )?by|financial(ly)? support|financed by|sponsored by"
    r"|grant (no|number|agreement|#)|grant[s]? from|under grant|award (no|number)|funding (was|from|for|by|source|statement)"
    r"|this (work|research|study|project) (was|is|has been) (funded|supported|financed)|thanks? .{0,40} for (the )?(financial|funding))",
    re.I)
NO_FUNDING_RX = re.compile(
    r"(did not receive any (specific )?(grant|funding)|no (specific |external )?funding|received no (specific |external )?"
    r"(grant|funding)|not (to have )?(receive|received) (any )?(financial support|funding)|this research received no|funding:? (none|not applicable|n/?a)\b)",
    re.I)
# ...and also names a funding body or instrument: "supported by numerical simulations" is not a funding statement
FUNDER_NOUN_RX = re.compile(
    r"(grant|fund|foundation|council|agency|ministry|ministerium|contract|award|fellowship|scholarship|studentship"
    r"|programme|program\b|project|national|department|office|institute|\b[A-Z]{3,}\b)")
SENT_SPLIT = re.compile(r"(?<=[.;])\s+(?=[A-Z])")


def match_agencies(text):
    out = []
    for rx, name, cc, w, route in AGENCY_RX:
        if rx.search(text):
            out.append((name, cc, w, route))
    return out


def metadata_funders(db, doi):
    """[(source, funder name, award id)] for a DOI from the cached OpenAlex / Crossref / Europe PMC records."""
    out = []
    d = (doi or "").lower()
    if not d:
        return out
    r = db.execute("select raw from oa_work_records where doi = ?", (d,)).fetchone()
    if r and r[0]:
        w = json.loads(r[0])
        seen = set()
        for a in w.get("awards") or w.get("grants") or []:
            name = a.get("funder_display_name")
            out.append(("openalex", name, a.get("funder_award_id") or a.get("award_id")))
            seen.add(name)
        for f in w.get("funders") or []:
            if f.get("display_name") not in seen:
                out.append(("openalex", f.get("display_name"), None))
    r = db.execute("select raw from crossref_works where doi = ? and found = 1", (d,)).fetchone()
    if r and r[0]:
        for f in json.loads(r[0]).get("funder") or []:
            out.append(("crossref", f.get("name"), "; ".join(f.get("award") or []) or None))
    r = db.execute("select raw from epmc_works where doi = ? and found = 1", (d,)).fetchone()
    if r and r[0]:
        for g in (json.loads(r[0]).get("grantsList") or {}).get("grant") or []:
            out.append(("epmc", g.get("agency"), g.get("grantId")))
    return [(s, n, a) for s, n, a in out if n]


def pdf_text(path):
    import fitz
    with fitz.open(path) as doc:
        return "\n".join(page.get_text() for page in doc)


def words(text):
    return re.findall(r"[a-z0-9]+", text.lower())


def shingles(text, k=8):
    w = words(text)
    return {" ".join(w[i:i + k]) for i in range(max(0, len(w) - k + 1))}


def copied_from(sentence, earlier_shingles, k=8):
    """True when the funding sentence shares an 8-word run with the earlier paper: an acknowledgment copied along
    with the text is the source's funding, not the copier's."""
    return bool(earlier_shingles) and bool(shingles(sentence, k) & earlier_shingles)


def pdf_funding(path):
    """(funding sentences, explicit 'no funding' statement or None) from a PDF's text."""
    try:
        text = pdf_text(path)
    except Exception as e:  # noqa: BLE001 -- unreadable PDF: say so in the row
        return None, f"unreadable: {e}"
    text = re.sub(r"-\n(?=[a-z])", "", text)
    text = re.sub(r"\s+", " ", text)
    # cut the reference list: a funder named in a cited title isn't this paper's funding
    m = None
    for m in re.finditer(r"\b(References|REFERENCES|Bibliography|BIBLIOGRAPHY|Literature Cited)\b", text):
        pass
    body = text[: m.start()] if m and m.start() > len(text) * 0.5 else text
    sents = [s for s in SENT_SPLIT.split(body) if FUNDING_RX.search(s) and FUNDER_NOUN_RX.search(s) and not NO_FUNDING_RX.search(s) and len(s) < 800]
    nof = NO_FUNDING_RX.search(body)
    # acknowledgement/funding sections sometimes sit after the references: look there for funding sentences too
    if body is not text:
        sents += [s for s in SENT_SPLIT.split(text[len(body):]) if FUNDING_RX.search(s) and len(s) < 400
                  and match_agencies(s) and re.search(r"(grant|fund|support)", s, re.I)
                  and not re.search(r"\b(19|20)\d{2}\b.{0,80}\b(journal|vol|pp)\b", s, re.I)]
    return sents, (nof.group(0) if nof else None)


def target_pairs(db):
    """{(pair_lo, pair_hi): set of why} -- see module docstring."""
    pairs = {}
    for lo, hi in db.execute("select pair_lo, pair_hi from reviews where verdict = 'copying'"):
        pairs.setdefault((lo, hi), set()).add("human")
    for lo, hi in db.execute("select pair_lo, pair_hi from agent_reviews where decision = 'problem'"):
        pairs.setdefault((lo, hi), set()).add("ai")
    dismissed = set(db.execute("select pair_lo, pair_hi from reviews "
                               "where verdict in ('not copying', 'same paper', 'legitimate reuse')"))
    for lo, hi in db.execute(f"select pair_lo, pair_hi from fulltext where ft_verdict in {gi_db.CASE_VERDICTS_SQL}"):
        if (lo, hi) not in dismissed:
            pairs.setdefault((lo, hi), set()).add("potential")
    return pairs


def ai_later(db, lo, hi):
    """The later DOI per the newest AI review that names an earlier paper, else None."""
    r = db.execute("select doi_a, doi_b, earlier_paper from agent_reviews where pair_lo = ? and pair_hi = ? "
                   "and earlier_paper in ('A', 'B') order by agent_review_id desc limit 1", (lo, hi)).fetchone()
    if not r:
        return None
    return r[1] if r[2] == "A" else r[0]


def pdf_path(f, side):
    lib, pid = f["library"], f[f"paper_{side}"]
    if not (lib and pid and Path(lib).exists()):
        return None
    c = sqlite3.connect(f"file:{lib}?mode=ro", uri=True)
    try:
        r = c.execute("select file_path from papers where id = ?", (pid,)).fetchone()
    finally:
        c.close()
    if not r:
        return None
    p = Path(r[0])
    for cand in (p, Path(lib).parent / p, gi_db.ROOT / p):
        if cand.is_file():
            return cand
    return None


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--db", default=str(gi_db.DB_PATH))
    ap.add_argument("--out", default=str(HERE / "data" / "grants"))
    ap.add_argument("--no-pdf", action="store_true", help="metadata only, don't read PDFs")
    ap.add_argument("--limit", type=int, help="first N pairs only (testing)")
    args = ap.parse_args()

    import gi_write_pages
    db = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True, timeout=60)
    db.row_factory = sqlite3.Row
    pairs = target_pairs(db)
    reported = {r[0] for r in db.execute("select case_name from case_reports where sends > 0")}
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    items = sorted(pairs.items())[: args.limit] if args.limit else sorted(pairs.items())
    for n, ((lo, hi), why) in enumerate(items, 1):
        f = db.execute("select * from fulltext where pair_lo = ? and pair_hi = ?", (lo, hi)).fetchone()
        if f is None:
            continue
        later = ai_later(db, lo, hi)
        how = "ai review"
        if later is None:
            side = gi_write_pages.earlier_side(f)
            if side:
                later = f["doi_b"] if side == "a" else f["doi_a"]
                how = "page rule"
        sides = [later] if later else [f["doi_a"], f["doi_b"]]
        later_side = None if not later else ("a" if later == f["doi_a"] else "b")
        pdf = pdf_path(f, later_side) if later_side else None
        if why == {"potential"} and later_side and pdf is None:
            continue   # potential case without the later paper on disk: out of scope
        meta = [x for d in sides for x in metadata_funders(db, d)]
        has_meta = any(db.execute("select 1 from oa_work_records where doi = ?", ((d or "").lower(),)).fetchone()
                       for d in sides)
        sents, nofund = ([], None)
        if not args.no_pdf:
            paths = [pdf] if later_side else [pdf_path(f, s) for s in ("a", "b")]
            for p in filter(None, paths):
                s, nf = pdf_funding(p)
                sents += s or []
                nofund = nofund or nf
        # what the earlier paper itself was funded by, and its text: a later paper's funding that is really the
        # earlier paper's (copied acknowledgment, or OpenAlex carrying a funder across) isn't the copier's grant
        earlier_doi = (f["doi_b"] if later_side == "a" else f["doi_a"]) if later_side else None
        earlier_agencies = {a for _, nm, _ in metadata_funders(db, earlier_doi) for a in match_agencies(nm)} \
            if earlier_doi else set()
        earlier_sh = set()
        if later_side and not args.no_pdf and sents:
            ep = pdf_path(f, "b" if later_side == "a" else "a")
            if ep:
                try:
                    earlier_sh = shingles(pdf_text(ep))
                except Exception:  # noqa: BLE001
                    pass
        hits = {}   # agency -> [(evidence, independent)]
        nsfc_awards = {award for _, name, award in meta if award and re.search(r"(?i)china|NSFC", name)}
        for src, name, award in meta:
            for a in match_agencies(name):
                if a[0] == "NSF" and (award in nsfc_awards or (award and re.fullmatch(r"[1-9]\d{7},?", award))):
                    continue   # OpenAlex files NSFC grant numbers under the US NSF
                shared = a in earlier_agencies
                hits.setdefault(a, []).append((f"{src}: {name}" + (f" [{award}]" if award else "")
                                               + (" (EARLIER PAPER HAS THE SAME FUNDER)" if shared else ""), not shared))
        for s in sents:
            cp = copied_from(s, earlier_sh)
            for a in match_agencies(s):
                hits.setdefault(a, []).append(("pdf: " + s[:300] + (" (ALSO IN EARLIER PAPER: COPIED ACKNOWLEDGMENT?)"
                                                                    if cp else ""), not cp))
        indep = {a for a, ev in hits.items() if any(ok for _, ok in ev)}
        case = f"GI-{f['page_number']}" if f["page_number"] else ""
        rows.append({
            "case": case, "pair_lo": lo, "pair_hi": hi, "why": "+".join(sorted(why)),
            "ai_verdict": (db.execute("select verdict from agent_reviews where pair_lo=? and pair_hi=? "
                                      "order by agent_review_id desc limit 1", (lo, hi)).fetchone() or [""])[0],
            "human_verdict": (db.execute("select verdict from reviews where pair_lo=? and pair_hi=?", (lo, hi)).fetchone()
                              or [""])[0],
            "later_doi": later or "", "later_by": how if later else "later unknown",
            "ft_pct_later": f[f"ft_pct_{later_side}"] if later_side else "",
            "already_reported": "yes" if case and case in reported else "",
            "agencies": "; ".join(sorted({a[0] for a in indep})),
            "western_agency": "yes" if any(a[2] for a in indep) else "",
            "routes": "; ".join(sorted({a[3] for a in indep})),
            "agencies_only_via_earlier": "; ".join(sorted({a[0] for a in hits} - {a[0] for a in indep})),
            "metadata_funders": "; ".join(sorted({f"{n}" + (f" [{w}]" if w else "") for _, n, w in meta})),
            "pdf_funding": " || ".join(dict.fromkeys(s[:300] for s in sents)),
            "no_funding_statement": nofund or "",
            "metadata_cached": "yes" if has_meta else "no",
            "pdf": str(pdf or ""),
            "_evidence": hits,
        })
        if n % 100 == 0:
            print(f"{n}/{len(items)} pairs", file=sys.stderr)

    cols = [k for k in rows[0] if not k.startswith("_")] if rows else []
    with open(out_dir / "case_funding.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)

    hit_rows = [r for r in rows if r["agencies"]]
    hit_rows.sort(key=lambda r: (r["western_agency"] != "yes", "human" not in r["why"], "ai" not in r["why"],
                                 -(r["ft_pct_later"] or 0)))
    with open(out_dir / "agency_cases.md", "w") as fh:
        fh.write(f"# GI pairs whose later paper names a research-agency funder\n\n"
                 f"{len(rows)} pairs checked; {len(hit_rows)} with an agency hit "
                 f"({sum(r['western_agency'] == 'yes' for r in hit_rows)} Western). "
                 f"Generated by gi_grants.py: leads to check by hand, not findings.\n\n")
        for r in hit_rows:
            fh.write(f"## {r['case'] or '(no page)'} {r['pair_lo']} / {r['pair_hi']}\n"
                     f"- why: {r['why']}; human: {r['human_verdict'] or '-'}; AI: {r['ai_verdict'] or '-'}; "
                     f"already reported: {r['already_reported'] or 'no'}\n"
                     f"- later: {r['later_doi'] or 'unknown'} ({r['later_by']}), {r['ft_pct_later']}% shared\n"
                     f"- agencies: {r['agencies']}\n- report to: {r['routes']}\n")
            if r["agencies_only_via_earlier"]:
                fh.write(f"- only via the earlier paper (ignored): {r['agencies_only_via_earlier']}\n")
            for (name, *_), ev in sorted(r["_evidence"].items()):
                for e in dict.fromkeys(e for e, _ in ev):
                    fh.write(f"  - {name} <- {e}\n")
            fh.write("\n")
        other = [r for r in rows if not r["agencies"] and (r["metadata_funders"] or r["pdf_funding"])]
        via = [r for r in rows if not r["agencies"] and r["agencies_only_via_earlier"]]
        fh.write(f"# Agency funding that is the earlier paper's, not the copier's ({len(via)})\n\n"
                 "The agency appears only in a funding sentence also found in the earlier paper (a copied "
                 "acknowledgment) or in metadata the earlier paper shares. Not reportable as the copier's grant, but "
                 "a copied acknowledgment falsely claims that funder's support.\n\n")
        for r in via:
            fh.write(f"- {r['case'] or '(no page)'} later {r['later_doi']} ({r['why']}): {r['agencies_only_via_earlier']}\n")
        fh.write("\n")
        fh.write(f"# Funding stated, no agency recognised ({len(other)})\n\n"
                 "University/company funds, smaller national funders not in AGENCIES, or a funding sentence that isn't "
                 "one. Worth a skim for agencies the patterns miss.\n\n")
        for r in other:
            fh.write(f"- {r['case'] or '(no page)'} later {r['later_doi'] or '?'} ({r['why']}): "
                     f"{(r['metadata_funders'] + ' | ' + r['pdf_funding'])[:400]}\n")
    print(f"{len(rows)} pairs, {len(hit_rows)} with an agency funder "
          f"({sum(r['western_agency'] == 'yes' for r in hit_rows)} Western) -> {out_dir}")


if __name__ == "__main__":
    main()
