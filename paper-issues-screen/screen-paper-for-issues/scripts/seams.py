#!/usr/bin/env python3
"""List mechanical seams in a paper before reading it: the leftovers Stage 1 looks for that a regex can find.

Everything printed is a place to look, not evidence. Each line gives the page and a short quote. Most hits
have innocent explanations: a working-paper version says "this paper"; an author reusing their own
dissertation says "this chapter"; a reference manager drops an entry. Read the passage before you count it.
In the pilot on 60 heterodox economics papers, every one of these that fired traced to the authors' own
earlier work, not to someone else's.

Checks:
  leftover     "this chapter/dissertation/policy brief", "in this thesis/book/report", and the same in
               pt/es/de/fr; Wikipedia residue ("Jump up", "Retrieved from", "[citation needed]"); URLs
               "accessed" 3+ years before the paper's own year (--year)
  xref         Figure/Table N referred to when no caption N exists; equation numbers like (2.1) (book or
               thesis numbering) in an article; "equation (N)" beyond the highest numbered equation
  citations    numeric [N] beyond the reference list; author-year citations whose surname+year isn't in
               the reference list, and year suffixes (2014a) cited but not listed
  repeats      a sentence of 15+ words printed twice

  python3 -I seams.py paper.pdf [--year 2023]
"""
import argparse
import re
import subprocess
import sys
import unicodedata
from collections import defaultdict

LEFTOVER = re.compile(
    r"\b(?:this|the present|our|in the (?:next|previous|following|remainder of (?:this|the))) "
    r"(?:chapter|dissertation|policy brief|monograph|volume|lecture|blog post)\b"
    r"|\bin this (?:thesis|book|report)\b"
    r"|\b(?:este|neste|deste|nesta|desta|esta) (?:cap[ií]tulo|tese|disserta[cç][aã]o|livro|relat[oó]rio|tesis)\b"
    r"|\b(?:dieses|diesem|dieser) (?:Kapitel|Dissertation|Arbeit|Buch|Bericht)\b"
    r"|\b(?:ce|cette) (?:chapitre|th[eè]se|m[eé]moire|ouvrage)\b"
    r"|Jump up|Retrieved from|\[citation needed\]|\[edit\]",
    re.I)
STALE = re.compile(r"\b(?:accessed|retrieved|consultado|acesso em|abgerufen)\b[^.\n]{0,40}?\b((?:19|20)\d\d)\b", re.I)
REFS_HEAD = re.compile(r"^\s*(?:references|bibliography|works cited|literature cited|refer[eê]ncias"
                       r"(?: bibliogr[aá]ficas)?|referencias|bibliograf[ií]a|literatur(?:verzeichnis)?|bibliographie)\s*$",
                       re.I | re.M)
CAPTION = re.compile(r"(?:^\s*|INSERT\s+)(Figure|Fig\.|Table|Tabela|Tabla|Gr[aá]fico|Abbildung|Tabelle)\s+(\d+)"
                     r"|\b(FIGURE|TABLE|Figure|Table|Tabela|Tabla|Gr[aá]fico|Abbildung|Tabelle)\s+(\d+)\s*:", re.M)
XREF = re.compile(r"\b(Figures?|Fig\.|Tables?|Tabela|Tabla|Gr[aá]fico|Abbildung|Tabelle)\s+(\d+)", re.I)
DOTTED_EQ = re.compile(r"\((\d{1,2}\.\d{1,2})\)\s*$", re.M)
EQ_REF = re.compile(r"\b(?:equations?|eqs?\.|eq\.)\s*\(?(\d+)\)?", re.I)
EQ_NUM = re.compile(r"\((\d{1,3})\)\s*$", re.M)
NUM_CITE = re.compile(r"\[(\d+(?:\s*[-–,]\s*\d+)*)\]")
# Author-year citations in their two printed forms: "Name (2014a" and inside a parenthesis "(Name, 2014a".
AY_NARR = re.compile(r"\b([A-Z][\w\-]+)(?:\s+(?:and|&)\s+[A-Z][\w\-]+|\s+et al\.?)?\s+\(((?:19|20)\d\d)([a-z]?)[,;)]")
AY_PAREN = re.compile(r"\(([^()]{4,250})\)")
AY_IN = re.compile(r"\b([A-Z][\w\-]+)(?:\s+(?:and|&)\s+[A-Z][\w\-]+|\s+et al\.?)?,?\s+((?:19|20)\d\d)([a-z]?)\b")
FAMILY = {"FIGURE": "Figure", "FIGURES": "Figure", "FIG.": "Figure", "GRAFICO": "Figure", "GRÁFICO": "Figure",
          "ABBILDUNG": "Figure", "TABLE": "Table", "TABLES": "Table", "TABELA": "Table", "TABLA": "Table",
          "TABELLE": "Table"}
NOT_NAMES = frozenset("""In The See And From Since Until By For Of On At To As After Before During Between Figure
    Table Section Chapter Fig Eq Equation January February March April May June July August September October
    November December Vol No Source Note Notes Data World Bank Census Report Q1 Q2 Q3 Q4""".split())


def plain(t):
    return unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().lower()


def page_of(text, pos):
    return text.count("\f", 0, pos) + 1


def quote(text, pos, width=70):
    s = text[max(0, pos - width // 2): pos + width].replace("\n", " ").replace("\f", " ")
    return re.sub(r"\s+", " ", s).strip()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pdf")
    ap.add_argument("--year", type=int, help="the paper's publication year, for stale-date checks")
    args = ap.parse_args()
    out = subprocess.run(["pdftotext", "-q", args.pdf, "-"], capture_output=True, text=True, timeout=180)
    text = out.stdout
    if not text.strip():
        sys.exit("no text layer")
    heads = [m for m in REFS_HEAD.finditer(text) if m.start() > len(text) * 0.4]
    split = heads[-1].start() if heads else len(text)
    body, refs = text[:split], text[split:]
    hits = defaultdict(list)

    for m in LEFTOVER.finditer(body):
        hits["leftover"].append((page_of(text, m.start()), quote(text, m.start())))
    if args.year:
        for m in STALE.finditer(body):
            if int(m.group(1)) <= args.year - 3:
                hits["leftover"].append((page_of(text, m.start()), f"date {m.group(1)} in a {args.year} paper: "
                                         + quote(text, m.start())))

    captions = defaultdict(set)
    for m in CAPTION.finditer(body):
        word, num = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
        captions[FAMILY.get(word.upper(), word.title())].add(int(num))
    for m in XREF.finditer(body):
        fam, n = FAMILY.get(m.group(1).upper(), m.group(1).title()), int(m.group(2))
        if captions[fam] and n > max(captions[fam]):
            hits["xref"].append((page_of(text, m.start()),
                                 f"{fam} {n} referred to, highest caption is {max(captions[fam])}: "
                                 + quote(text, m.start())))
    dotted = DOTTED_EQ.findall(body)
    if len(dotted) >= 3:
        m = DOTTED_EQ.search(body)
        hits["xref"].append((page_of(text, m.start()), f"{len(dotted)} chapter-style equation numbers like "
                             f"({dotted[0]}): numbering from a book or thesis? " + quote(text, m.start())))
    eqs = {int(x) for x in EQ_NUM.findall(body)}
    if eqs:
        for m in EQ_REF.finditer(body):
            if int(m.group(1)) > max(eqs) + 1:
                hits["xref"].append((page_of(text, m.start()),
                                     f"equation {m.group(1)} referred to, highest numbered is {max(eqs)}: "
                                     + quote(text, m.start())))

    if refs:
        nref = len(re.findall(r"^\s*\[?\d{1,3}[\].]\s+\S", refs, re.M))
        cited = set()
        for m in NUM_CITE.finditer(body):
            for part in re.split(r"\s*,\s*", m.group(1)):
                a, _, b = part.partition("-") if "-" in part else part.partition("–")
                if a.strip().isdigit():
                    lo = int(a)
                    hi = int(b) if b.strip().isdigit() else lo
                    cited.update(range(lo, min(hi, lo + 50) + 1))
        if nref >= 5 and cited and max(cited) > nref:
            hits["citations"].append(("-", f"numeric citations reach [{max(cited)}] but the list has about "
                                      f"{nref} numbered entries"))
        prefs = plain(refs)
        missing, suffix = [], []
        found = [(m.start(), m.group(1), m.group(2), m.group(3)) for m in AY_NARR.finditer(body)]
        for pm in AY_PAREN.finditer(body):
            found += [(pm.start(), m.group(1), m.group(2), m.group(3)) for m in AY_IN.finditer(pm.group(1))]
        for pos, first, year, sfx in found:
            if first in NOT_NAMES or len(first) < 3:
                continue
            key = plain(first)
            near = [mm.start() for mm in re.finditer(re.escape(key), prefs)]
            if not near:
                missing.append((page_of(text, pos), f"{first} {year}{sfx}"))
            elif sfx and not any(year + sfx in prefs[p:p + 400] for p in near):
                suffix.append((page_of(text, pos), f"{first} {year}{sfx} cited, no {year}{sfx} in the list"))
        seen = set()
        for pg, label in suffix:
            if label not in seen:
                seen.add(label)
                hits["citations"].append((pg, label))
        names = sorted({label for _, label in missing})
        if names:
            hits["citations"].append(("-", f"{len(names)} author-year citations whose surname isn't in the "
                                      f"list (ordinary sloppiness unless many cluster in one section): "
                                      + "; ".join(names[:8]) + (" ..." if len(names) > 8 else "")))
    else:
        hits["citations"].append(("-", "no reference-list heading found: footnote style, or the list is missing"))

    sents = defaultdict(list)
    for m in re.finditer(r"[^.!?]{60,}?[.!?]", body.replace("\n", " ")):
        s = re.sub(r"\s+", " ", m.group(0)).strip()
        if len(s.split()) >= 15:
            sents[plain(s)].append(m.start())
    for s, where in sents.items():
        if len(where) > 1:
            hits["repeats"].append(("-", f"printed {len(where)} times: " + s[:110]))

    if not any(hits.values()):
        print("no mechanical seams found")
    for kind in ("leftover", "xref", "citations", "repeats"):
        rows = hits.get(kind) or []
        if rows:
            print(f"{kind} ({len(rows)}):")
            for pg, label in rows[:25]:
                print(f"  p.{pg}  {label}")
            if len(rows) > 25:
                print(f"  ... {len(rows) - 25} more")


if __name__ == "__main__":
    main()
