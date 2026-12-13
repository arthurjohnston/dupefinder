#!/usr/bin/env python3
"""Look a paper's reference list and trial registrations up online: references that don't exist,
references dated after the paper, and registered trials.

  python3 -I lookup_checks.py paper.pdf [--doi 10.xxxx/yyyy] [--year 2022]

--doi is the paper's own DOI: it is left out of the reference DOIs (it is printed in page footers).

What it checks:
  references     every DOI printed in the reference list, looked up in OpenAlex in batches of 50:
                 - NOT REGISTERED: neither OpenAlex nor doi.org knows it, even after undoing the usual
                   extraction glitches (a word or reference number glued on, which are listed apart). A typo is the usual reason (a
                   digit dropped, a trailing character); several in one list, or DOIs whose title doesn't
                   fit the citation, is the sign of invented references (chatbot-written text, paper mills).
                 - published after the paper (--year + 2 or later).
                 It also prints each reference DOI's registered title, so you can check, for a sample, that
                 the work cited is the work named in the citation (an invented reference often borrows a
                 real DOI).
  registrations  ClinicalTrials.gov ids (NCT + 8 digits) in the text: title, first submitted, start date,
                 enrollment, status. Not found = a fabricated or mistyped id. Submitted after the start
                 date = registered retrospectively (common, and only a problem where the journal required
                 prospective registration). Compare the registered title, dates and enrollment with the
                 paper. Other registries (ISRCTN, ChiCTR, CTRI, PROSPERO CRD) are listed for a manual look.

Calls: 1 OpenAlex filter call per 50 DOIs (set OPENALEX_API_KEY if you have one), 1 doi.org call per DOI
OpenAlex lacks, 1 ClinicalTrials.gov call per NCT id. Free.
No contact address is sent. Standard library only, plus pdftotext. The PDF is only passed to pdftotext.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

UA = "Mozilla/5.0 (X11; Linux x86_64) paper-issue-screen/1.0"
# old Wiley "SICI" DOIs carry angle brackets: 10.1002/1097-0142(19901101)66:9<1876::aid-cncr2820660903>3.0.co;2-q
DOI = re.compile(r"\b(10\.\d{4,9}/(?:[^\s\"<>]|<[^\s<>]*>)+)", re.I)
REFS_HEAD = re.compile(r"^\s*(?:\d+\.?\s*)?(?:references|bibliography|works cited|literature cited|"
                       r"refer[eê]ncias(?: bibliogr[aá]ficas)?|referencias|bibliograf[ií]a|"
                       r"literatur(?:verzeichnis)?|bibliographie)\s*:?\s*$", re.I | re.M)
NCT = re.compile(r"\bNCT\s?(\d{8})\b")
OTHER_REG = re.compile(r"\b(ISRCTN\s?\d{8}|ChiCTR[-\s]?[A-Z]{0,4}-?\d{6,12}|CTRI/\d{4}/\d{2,3}/\d{5,6}"
                       r"|CRD\s?4\d{10}|IRCT\d{8,}N?\d*|ACTRN\s?\d{14}|DRKS\s?\d{8}|EudraCT\s?\d{4}-\d{6}-\d{2})\b")


def get(url, tries=3):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=40) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if e.code == 429 or e.code >= 500:
                time.sleep(2 * (i + 1))
                continue
            return None
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
            time.sleep(2 * (i + 1))
    return None


def clean_doi(d):
    d = d.rstrip(".,;:)]}>").lower()
    d = re.sub(r"(?:\.?pdf|/full|/abstract|\.html?|pmid|pmcid|pubmed|\[pubmed\]|epub)$", "", d)
    d = d.rstrip(".,;:)]}>")
    return unicodedata.normalize("NFKC", d)


def text_of(pdf):
    out = subprocess.run(["pdftotext", "-q", pdf, "-"], capture_output=True, text=True, timeout=180)
    return out.stdout


def ref_dois(text, own=None):
    """DOIs in the reference list, leaving out the paper's own (printed in page footers and on page 1)."""
    heads = [m for m in REFS_HEAD.finditer(text) if m.start() > len(text) * 0.4]
    refs = text[heads[-1].start():] if heads else ""
    # rejoin DOIs broken across a line end ("10.1016/j.\nneuron.2019")
    flat = re.sub(r"(10\.\d{4,9}/\S*?)[-‐]?\n(\S)", r"\1\2", refs)
    first = text.split("\f", 1)[0]
    seen = {clean_doi(m.group(1)) for m in DOI.finditer(first)}
    if own:
        seen.add(clean_doi(own))
    out = []
    for m in DOI.finditer(flat):
        d = clean_doi(m.group(1))
        if d not in seen:
            seen.add(d)
            out.append(d)
    return out, bool(heads)


def openalex_batch(dois):
    key = os.environ.get("OPENALEX_API_KEY")
    found = {}
    for i in range(0, len(dois), 50):
        chunk = dois[i:i + 50]
        params = {"filter": "doi:" + "|".join(chunk), "per-page": "50",
                  "select": "doi,title,publication_year,type"}
        if key:
            params["api_key"] = key
        j = get("https://api.openalex.org/works?" + urllib.parse.urlencode(params))
        for w in (j or {}).get("results", []):
            if w.get("doi"):
                found[w["doi"].lower().replace("https://doi.org/", "")] = w
    return found


def doi_registered(doi):
    j = get("https://doi.org/api/handles/" + urllib.parse.quote(doi))
    return bool(j and j.get("responseCode") == 1)


def repairs(doi):
    """Ways pdftotext glues text onto a DOI, undone: a trailing word ("cite", "conflict", the next
    reference's surname) and a trailing reference number (".23"). In the blind test every one of 60+
    "NOT REGISTERED" DOIs across 40 papers was one of these, never a real missing DOI."""
    out = []
    a = re.sub(r"(?<=[0-9)])[a-z]{2,}$", "", doi)
    b = re.sub(r"\.\d{1,3}$", "", doi)
    c = re.sub(r"\.\d{1,3}$", "", a)
    d = re.sub(r"\d{1,3}$", "", doi) if re.search(r"[a-z]\d{1,3}$", doi) else doi
    for v in (a, b, c, d):
        if v != doi and v not in out and len(v) > 8:
            out.append(v)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pdf")
    ap.add_argument("--doi", help="the paper's own DOI, left out of the reference list")
    ap.add_argument("--year", type=int, help="the paper's publication year")
    ap.add_argument("--titles", action="store_true", help="print every reference DOI's registered title")
    args = ap.parse_args()
    text = unicodedata.normalize("NFKC", text_of(args.pdf))
    if not text.strip():
        sys.exit("no text layer")
    year = args.year

    dois, has_head = ref_dois(text, args.doi)
    print(f"\n== references: {len(dois)} DOIs" + ("" if has_head else " (no reference heading found)"))
    if dois:
        found = openalex_batch(dois)
        missing = [d for d in dois if d not in found]
        unregistered, glitches = [], []
        own = {clean_doi(args.doi)} if args.doi else set()
        for d in missing:
            if doi_registered(d):
                continue
            fixed = next((v for v in repairs(d) if v in own or v in found or doi_registered(v)), None)
            if fixed:
                glitches.append((d, fixed))
            else:
                unregistered.append(d)
        if glitches:
            print(f"  {len(glitches)} extraction glitches, registered once repaired (not findings): "
                  + ", ".join(f"{d} -> {v}" for d, v in glitches[:5]) + (" ..." if len(glitches) > 5 else ""))
        for d in unregistered:
            print(f"  NOT REGISTERED  {d}")
        if len(unregistered) >= 3:
            print(f"  -> {len(unregistered)} of {len(dois)} DOIs don't exist: check those citations by hand "
                  "(search the title) before calling them invented; a systematic typo looks the same")
        for d in dois:
            w = found.get(d)
            if not w:
                continue
            y = w.get("publication_year")
            if year and y and y >= year + 2:
                print(f"  later than paper {d} ({y} in a {year} paper) {(w.get('title') or '')[:80]}")
            if args.titles:
                print(f"  {d} ({y}) {(w.get('title') or '')[:100]}")
        print(f"  {len(found)} in OpenAlex, {len(missing) - len(unregistered) - len(glitches)} registered elsewhere "
              f"(DataCite etc.), {len(glitches)} glitches, {len(unregistered)} not registered")

    ncts = sorted({"NCT" + m.group(1) for m in NCT.finditer(text)})
    others = sorted({re.sub(r"\s", "", m.group(1)) for m in OTHER_REG.finditer(text)})
    if ncts or others:
        print("\n== registrations")
    for n in ncts:
        j = get(f"https://clinicaltrials.gov/api/v2/studies/{n}?fields=protocolSection.identificationModule,"
                "protocolSection.statusModule,protocolSection.designModule.enrollmentInfo,"
                "protocolSection.sponsorCollaboratorsModule.leadSponsor")
        if not j:
            print(f"  {n}: NOT FOUND on ClinicalTrials.gov")
            continue
        ps = j.get("protocolSection", {})
        st = ps.get("statusModule", {})
        start = (st.get("startDateStruct") or {}).get("date", "?")
        sub = st.get("studyFirstSubmitDate", "?")
        enr = (ps.get("designModule", {}).get("enrollmentInfo") or {})
        retro = " RETROSPECTIVE" if start != "?" and sub != "?" and sub[:7] > start[:7] else ""
        print(f"  {n}: {ps.get('identificationModule', {}).get('briefTitle', '?')[:110]}")
        print(f"     sponsor {(ps.get('sponsorCollaboratorsModule', {}).get('leadSponsor') or {}).get('name', '?')}; "
              f"start {start}, first submitted {sub}{retro}; enrollment {enr.get('count', '?')} "
              f"({enr.get('type', '?').lower()}); {st.get('overallStatus', '?').lower()}")
    for o in others:
        print(f"  {o}: look up by hand (registry has no free API here)")


if __name__ == "__main__":
    main()
