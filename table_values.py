#!/usr/bin/env python3
"""Find tables two PDFs share by their VALUES, not their words.

The shingle matcher (compare_two_papers.find_shingle_matches()) finds a copied table only when ten
consecutive words of it come out of extraction the same on both sides. A results table rarely does:
"6.1 ± 3.8" sits between numbers that differ, and a table copied with its values re-rounded
(150.07 ± 34.353 -> 150.1 (34.3), GI-971) or with a new n has no run at all. GI-660 and GI-971 both
had their data findings established by hand, and neither page showed the table.

So this module reads every "mean ± SD" / "mean (SD)" pair off each PDF page, with the word boxes it was
printed in, and counts the pairs two pages print the same. Two pairs are the same when BOTH numbers agree
once the more precise one is rounded to the other's decimals (rounding_equal()), so a re-rounded table
still matches. A single number is useless as evidence (an unrelated pair of clinical papers shares
dozens of "1.9"s and "0.05"s); a mean and its SD together almost never coincide by chance. On the two
real cases and two crossed controls: GI-660 4 (Table 2) and 3 (Table 1), GI-971 5 (Table 1), controls
at most 1. MIN_PAIRS = 3 is set from that, and is the thing to re-check as more cases come through.

What it can't see: values converted to other units (GI-971's creatinine in mg/dl), one-off values with
no SD, a scanned table. For those the case's tables.json names the pages by hand (load_tables_json());
those tables are shown whatever the count.

    python3 table_values.py EARLIER.pdf LATER.pdf        # the page pairs and their matched values
"""

import json
import re
import sys
from decimal import Decimal, ROUND_DOWN, ROUND_HALF_EVEN, ROUND_HALF_UP
from pathlib import Path
from typing import NamedTuple

MIN_PAIRS = 3     # distinct matched mean/SD pairs for a page pair to count as a shared table
MIN_DECIMALS = 1  # both numbers of a pair need a decimal place: "3 (2)" is a count, and coincides constantly

# a mean, then "±" / "+/-" / "(" and the SD; an optional % after the mean, never after the SD ("21 (52.5%)" is
# n and a percentage). Matched on the page's words
# joined by single spaces, so "6.1±3.8", "6.1 ± 3.8" and "150.1 (34.3)" all read the same.
NUM = r"\d+(?:[.·]\d+)?"
PAIR_RE = re.compile(rf"(?<![\w.·])({NUM})\s?%?\s?(?:±|\+/-|\+-|\(\s?)\s?({NUM})(?![\d.·]|\s?%)")


class ValuePair(NamedTuple):
    mean: str
    sd: str
    rects: tuple   # the word boxes it's printed in, PDF points


class TableMatch(NamedTuple):
    page_a: int        # 0-based
    page_b: int
    pairs: list        # [(ValuePair on a, ValuePair on b)], one per distinct matched value
    label: str = ""    # from tables.json
    manual: bool = False


def _norm_num(s):
    return s.replace("·", ".")


def decimals(s):
    s = _norm_num(s)
    return len(s.split(".")[1]) if "." in s else 0


def rounding_equal(x, y):
    """Whether x and y (numeric strings) are the same value once the more precise is cut to the other's
    decimals -- rounded half up, half to even, or truncated, since copiers do all three (GI-971's later
    article truncates: 34.353 -> 34.3, 86.85 -> 86.8). 150.07 and 150.1 are, 150.07 and 150.2 aren't."""
    x, y = _norm_num(x), _norm_num(y)
    if decimals(x) < decimals(y):
        x, y = y, x   # x the more precise
    q = Decimal(1).scaleb(-decimals(y))
    return Decimal(y) in {Decimal(x).quantize(q, mode) for mode in (ROUND_HALF_UP, ROUND_HALF_EVEN, ROUND_DOWN)}


def pair_equal(a, b):
    """Whether two ValuePairs print the same mean and SD (rounding_equal() on both)."""
    if min(decimals(a.mean), decimals(b.mean)) < MIN_DECIMALS or min(decimals(a.sd), decimals(b.sd)) < MIN_DECIMALS:
        return False
    return rounding_equal(a.mean, b.mean) and rounding_equal(a.sd, b.sd)


def page_value_pairs(words):
    """The mean/SD pairs printed on a page. words: PyMuPDF page.get_text("words") tuples
    (x0, y0, x1, y1, text, ...), in reading order."""
    text, spans = [], []
    pos = 0
    for w in words:
        t = w[4]
        spans.append((pos, pos + len(t), tuple(w[:4])))
        text.append(t)
        pos += len(t) + 1
    joined = " ".join(text)
    out = []
    for m in PAIR_RE.finditer(joined):
        rects = tuple(r for s, e, r in spans
                      if s < m.end(2) and m.start(1) < e)
        out.append(ValuePair(_norm_num(m.group(1)), _norm_num(m.group(2)), rects))
    return out


def doc_value_pairs(doc):
    """{page index: [ValuePair]} for every page of an open PyMuPDF document."""
    return {i: page_value_pairs(page.get_text("words", sort=True)) for i, page in enumerate(doc)}


def match_pages(pairs_a, pairs_b):
    """[(ValuePair a, ValuePair b)] the two pages print the same, one per distinct value on side a (a value
    printed twice on one page counts once, but every printing of it is highlighted: see all_matched())."""
    out, seen = [], set()
    for a in pairs_a:
        key = (a.mean, a.sd)
        if key in seen:
            continue
        b = next((b for b in pairs_b if pair_equal(a, b)), None)
        if b is not None:
            seen.add(key)
            out.append((a, b))
    return out


def all_matched(pairs_a, pairs_b):
    """Every ValuePair on each page that has an equal on the other (for highlighting). Returns (a list, b list)."""
    return ([a for a in pairs_a if any(pair_equal(a, b) for b in pairs_b)],
            [b for b in pairs_b if any(pair_equal(a, b) for a in pairs_a)])


def shared_tables(doc_a, doc_b, min_pairs=MIN_PAIRS):
    """The page pairs of two open documents that print at least `min_pairs` of the same mean/SD pairs, most
    first; each page in at most one pair (the best), so one table isn't shown against several pages."""
    va, vb = doc_value_pairs(doc_a), doc_value_pairs(doc_b)
    cands = []
    for pa, xa in va.items():
        if len(xa) < min_pairs:
            continue
        for pb, xb in vb.items():
            if len(xb) < min_pairs:
                continue
            m = match_pages(xa, xb)
            if len(m) >= min_pairs:
                cands.append(TableMatch(pa, pb, m))
    cands.sort(key=lambda t: (-len(t.pairs), t.page_a, t.page_b))
    used_a, used_b, out = set(), set(), []
    for t in cands:
        if t.page_a in used_a or t.page_b in used_b:
            continue
        used_a.add(t.page_a)
        used_b.add(t.page_b)
        out.append(t)
    return out


def load_tables_json(path):
    """A case's hand-listed shared tables: [{"label": "Table 1", "earlier_page": 509, "later_page": 32}], pages
    as printed in the PDF viewer (1-based, the PDF's own page index, not the journal's page number). For a pair
    whose order isn't known, "a_page"/"b_page" (paper A = the lower paper id). [] when there's no file."""
    p = Path(path) if path else None
    if not p or not p.exists():
        return []
    data = json.loads(p.read_text(encoding="utf-8"))
    return data if isinstance(data, list) else data.get("tables", [])


def manual_tables(entries, doc_a, doc_b, a_is_earlier=True):
    """TableMatch for each tables.json entry (doc_a / doc_b being the documents its pages refer to as
    earlier/later, or as A/B), with whatever values the two pages do share filled in for highlighting.
    An entry naming a page the PDF doesn't have is skipped."""
    out = []
    for e in entries:
        first = e.get("earlier_page", e.get("a_page"))
        second = e.get("later_page", e.get("b_page"))
        if first is None or second is None:
            continue
        pa, pb = (int(first) - 1, int(second) - 1) if a_is_earlier else (int(second) - 1, int(first) - 1)
        if not (0 <= pa < len(doc_a) and 0 <= pb < len(doc_b)):
            continue
        xa = page_value_pairs(doc_a[pa].get_text("words", sort=True))
        xb = page_value_pairs(doc_b[pb].get_text("words", sort=True))
        out.append(TableMatch(pa, pb, match_pages(xa, xb), label=e.get("label", ""), manual=True))
    return out


def table_clip(page, rects, pad=8):
    """The part of a page to show for a shared table: the PyMuPDF-detected table(s) holding the matched values
    (`rects`), with their caption if it sits just above; without a detected table, the band of the page from
    the first to the last matched value, full width; with no matched values (a hand-listed table whose values
    were converted), every table on the page, else the whole page."""
    pr = page.rect
    try:
        boxes = [tuple(t.bbox) for t in page.find_tables().tables]
    except Exception:
        boxes = []

    def inside(r, b):
        cx, cy = (r[0] + r[2]) / 2, (r[1] + r[3]) / 2
        return b[0] - 2 <= cx <= b[2] + 2 and b[1] - 2 <= cy <= b[3] + 2

    hit = [b for b in boxes if any(inside(r, b) for r in rects)] if rects else boxes
    if hit:
        x0, y0 = min(b[0] for b in hit), min(b[1] for b in hit)
        x1, y1 = max(b[2] for b in hit), max(b[3] for b in hit)
    elif rects:
        x0, x1 = pr.x0, pr.x1
        y0, y1 = min(r[1] for r in rects) - 40, max(r[3] for r in rects) + 10
    else:
        return tuple(pr)
    # the caption ("Table 2 ...") within 60pt above, every word of it (a caption runs wider than its table)
    words = page.get_text("words")
    top = y0
    for w in words:
        if w[4].lower().startswith("table") and top - 60 <= w[1] < top and w[0] < x1 and w[2] > x0:
            y0 = min(y0, w[1])
    if y0 < top:
        for w in words:
            if y0 - 1 <= w[1] and w[3] <= top + 1:
                x0, x1 = min(x0, w[0]), max(x1, w[2])
    # anything still uncovered (values outside the detected table)
    for r in rects:
        x0, y0, x1, y1 = min(x0, r[0]), min(y0, r[1]), max(x1, r[2]), max(y1, r[3])
    # a line the edge cuts through (a caption the detected table's box starts inside of): its whole width
    for w in words:
        cy = (w[1] + w[3]) / 2
        if y0 <= cy <= y1 and (w[0] < x0 < w[2] or w[0] < x1 < w[2]):
            x0, x1 = min(x0, w[0]), max(x1, w[2])
    return (max(pr.x0, x0 - pad), max(pr.y0, y0 - pad), min(pr.x1, x1 + pad), min(pr.y1, y1 + pad))


def main():
    import pymupdf
    a, b = pymupdf.open(sys.argv[1]), pymupdf.open(sys.argv[2])
    found = shared_tables(a, b)
    if not found:
        print("no shared tables")
    for t in found:
        print(f"p. {t.page_a + 1} <-> p. {t.page_b + 1}: {len(t.pairs)} matched mean/SD pairs")
        for x, y in t.pairs:
            print(f"   {x.mean} ± {x.sd}   {y.mean} ± {y.sd}")


if __name__ == "__main__":
    main()
