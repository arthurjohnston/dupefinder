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

Not every table prints the "±": a PDF's text layer can drop the glyph (GI-23), and Mean and SD are often
separate columns (GI-438, GI-120). So on a page that says it reports SDs anywhere, every two bare numbers
side by side on a row are also read as a pair (loose_pairs()); such a match needs 2 significant digits in
both numbers, since "0.3 0.3" is just two small numbers. Over the 1,059 GI pairs (2026-11-18) that took
pairs with a shared table from 34 to 48, and 1,059 shifted plus 1,500 crossed table-rich unrelated
pairings stay where printed pairs alone had them (one crossed pairing at 3, from three "0.9 ± 0.7"-sized
printed pairs). A loose match may be two columns other than a mean and its SD; the captions then say
"pairs of values".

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
# loose_pairs(): a word that is only a number (significance marks after it allowed), on a page that says it
# reports SDs somewhere (a header "Mean ± SD", "Std. deviation", a footnote "values are mean ± S.E.M")
BARE_NUM_RE = re.compile(rf"^({NUM})[*§†‡¶#]*$")
SD_PAGE_RE = re.compile(r"±|\bS\.?\s?D\b|\bStd\b|standard deviation|\bS\.?E\.?M\b", re.I)
ROW_OVERLAP = 0.4
MIN_SIG_LOOSE = 2
STRICT_SIG = False   # True would hold printed pairs to MIN_SIG_LOOSE too: drops GI-242/550's chance-sized
                     # matches but also GI-994 and GI-76 (2026-11-18), so off


class ValuePair(NamedTuple):
    mean: str
    sd: str
    rects: tuple   # the word boxes it's printed in, PDF points
    loose: bool = False   # two bare numbers side by side on a row (loose_pairs()), not a printed "±" / "("
    near: bool = False    # one number (sd ""), matched to a close one by near_values(), not an equal pair


class TableMatch(NamedTuple):
    page_a: int        # 0-based
    page_b: int
    pairs: list        # [(ValuePair on a, ValuePair on b)], one per distinct matched value
    label: str = ""    # from tables.json
    manual: bool = False
    tolerance: float = 0.0   # > 0: pairs are near_values() matches within this relative distance, not equal pairs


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


def sig_digits(s):
    """Significant digits as printed: "0.03" 1, "9.0" 2, "24.84" 4."""
    return len(_norm_num(s).replace(".", "").lstrip("0"))


def pair_equal(a, b):
    """Whether two ValuePairs print the same mean and SD (rounding_equal() on both). When either is a
    loose_pairs() pair, both numbers also need MIN_SIG_LOOSE significant digits on the less precise side:
    without a "±" saying these are a mean and its SD, "0.3 0.3" against "0.27 0.27" is just two small numbers."""
    if min(decimals(a.mean), decimals(b.mean)) < MIN_DECIMALS or min(decimals(a.sd), decimals(b.sd)) < MIN_DECIMALS:
        return False
    if (a.loose or b.loose or STRICT_SIG) and min(sig_digits(a.mean), sig_digits(b.mean), sig_digits(a.sd), sig_digits(b.sd)) < MIN_SIG_LOOSE:
        return False
    return rounding_equal(a.mean, b.mean) and rounding_equal(a.sd, b.sd)


def page_value_pairs(words, loose=True):
    """The mean/SD pairs printed on a page. words: PyMuPDF page.get_text("words") tuples
    (x0, y0, x1, y1, text, ...), in reading order. With `loose`, also loose_pairs() on a page that says
    it reports SDs."""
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
    if loose and SD_PAGE_RE.search(joined):
        taken = {r for v in out for r in v.rects}
        out += loose_pairs([w for w in words if tuple(w[:4]) not in taken])
    return out


def loose_pairs(words):
    """Mean/SD pairs printed without a "±" or "(" between them: every two bare numbers next to each other on a
    table row. Two shapes need this: a "±" the PDF's text layer drops (GI-23's later article extracts
    "11.8  0.12"), and Mean and SD as separate columns (GI-438's "Mean  Std. deviation" columns, GI-120's
    "± SD" only in the header). Rows are found by geometry, not reading order (a number centred in a merged
    cell sits half a line off its row, GI-120); a word joins a row when it overlaps the row's first word by
    ROW_OVERLAP of its height. Overlapping pairs are all returned ("36.9 3.1 69.9" gives 36.9/3.1 and
    3.1/69.9); match_pages() never uses a word twice, so only one of them can count.

    The height is taken from the number's width, not its box: some fonts declare boxes five times the text
    (GI-566's earlier PDF under PyMuPDF 2.x: 10pt digits in 56pt boxes, rows 14pt apart), which would make
    every row of a table one row. A digit is about half an em wide, so 2.4 x width / characters is a little
    over the font size; the box's own centre is kept, and its height when that's smaller."""
    nums = []
    for w in words:
        m = BARE_NUM_RE.match(w[4])
        if m:
            cy, h = (w[1] + w[3]) / 2, w[3] - w[1]
            h = min(h, 2.4 * (w[2] - w[0]) / max(1, len(w[4])))
            nums.append((w, _norm_num(m.group(1)), (cy - h / 2, cy + h / 2)))
    nums.sort(key=lambda x: (x[2][0], x[0][0]))
    rows = []   # [anchor (y0, y1), [(word, number)]]
    for w, n, (y0, y1) in nums:
        h = y1 - y0
        for anchor, members in reversed(rows[-6:]):
            ov = min(y1, anchor[1]) - max(y0, anchor[0])
            if h > 0 and ov >= ROW_OVERLAP * min(h, anchor[1] - anchor[0]):
                members.append((w, n))
                break
        else:
            rows.append([(y0, y1), [(w, n)]])
    out = []
    for _, members in rows:
        members.sort(key=lambda x: x[0][0])
        for (w1, n1), (w2, n2) in zip(members, members[1:]):
            out.append(ValuePair(n1, n2, (tuple(w1[:4]), tuple(w2[:4])), loose=True))
    return out


def doc_value_pairs(doc):
    """{page index: [ValuePair]} for every page of an open PyMuPDF document."""
    return {i: page_value_pairs(page.get_text("words", sort=True)) for i, page in enumerate(doc)}


def match_pages(pairs_a, pairs_b):
    """[(ValuePair a, ValuePair b)] the two pages print the same, one per distinct value on side a (a value
    printed twice on one page counts once, but every printing of it is highlighted: see all_matched()). No
    word is used in two matches, so of loose_pairs()' overlapping pairs on a row only one counts."""
    out, seen, used_a, used_b = [], set(), set(), set()
    for a in pairs_a:
        key = (a.mean, a.sd)
        if key in seen or used_a.intersection(a.rects):
            continue
        b = next((b for b in pairs_b if not used_b.intersection(b.rects) and pair_equal(a, b)), None)
        if b is not None:
            seen.add(key)
            used_a.update(a.rects)
            used_b.update(b.rects)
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


# near_values(): a number with a decimal point (so not a year, a count or a page number) and at least 3
# significant digits; a sign ("-", "−", "–") and thousands commas allowed
NEAR_NUM_RE = re.compile(r"^([-−–]?)(\d{1,3}(?:,\d{3})+\.\d+|\d+\.\d+)[*§†‡¶#]*$")
MIN_SIG_NEAR = 3


def norm_value(s):
    """A printed number as float() reads it: "−1.30" -> "-1.30", "11,817.6" -> "11817.6", stars dropped."""
    return re.sub(r"[*§†‡¶#]+$", "", _norm_num(s).replace("−", "-").replace("–", "-").replace(",", ""))


def page_numbers(words):
    """[(number string, word box)] for every near_values()-sized number on a page (PyMuPDF words)."""
    out = []
    for w in words:
        m = NEAR_NUM_RE.match(_norm_num(w[4]))
        if m and sig_digits(m.group(2).replace(",", "")) >= MIN_SIG_NEAR:
            out.append(("-" * bool(m.group(1)) + m.group(2).replace(",", ""), tuple(w[:4])))
    return out


def near_values(words_a, words_b, tolerance):
    """[(ValuePair a, ValuePair b)]: single numbers on two pages within `tolerance` of each other (relative to
    the larger), one to one, closest first. For a hand-listed table (tables.json "tolerance") whose values were
    changed a little rather than re-rounded -- Xinmin et al. 2022's Table 1 against Kahia et al. 2021's, 115.43
    / 16.820 / 83.714 against 115.441 / 16.803 / 83.677 -- which rounding_equal() can't see. Single numbers
    coincide far more easily than mean/SD pairs, so this is never used to FIND a table, only to highlight the
    values of one a person has already named, and the caption says "within N%", not "the same"."""
    na, nb = page_numbers(words_a), page_numbers(words_b)
    cands = []
    for i, (x, _) in enumerate(na):
        fx = float(x)
        for j, (y, _) in enumerate(nb):
            fy = float(y)
            if fx and fy and (fx < 0) == (fy < 0):
                d = abs(fx - fy) / max(abs(fx), abs(fy))
                if d <= tolerance:
                    cands.append((d, i, j))
    cands.sort()
    used_a, used_b, out = set(), set(), []
    for _, i, j in cands:
        if i in used_a or j in used_b:
            continue
        used_a.add(i)
        used_b.add(j)
        out.append((ValuePair(na[i][0], "", (na[i][1],), near=True), ValuePair(nb[j][0], "", (nb[j][1],), near=True)))
    return out


def listed_values(words_a, words_b, values):
    """[(ValuePair a, ValuePair b)] for a hand-listed table's "values": [[as printed on a, as printed on b], ...],
    each found on its page by its printed text (trailing significance stars and punctuation ignored), the next
    unused printing in reading order -- so list them row by row. The way to show values matched BY POSITION (the
    same cell of the same table), which near_values() can't promise: in a dense correlation matrix the nearest
    value is often another cell's. A listed value a page doesn't print is skipped."""
    def norm(s):
        return _norm_num(s).replace("−", "-").replace("–", "-").rstrip("*§†‡¶#,;")

    def printings(words):
        out = {}
        for w in words:
            out.setdefault(norm(w[4]), []).append(tuple(w[:4]))
        return out
    pa, pb = printings(words_a), printings(words_b)
    out = []
    for va, vb in values:
        ra, rb = pa.get(norm(str(va))), pb.get(norm(str(vb)))
        if ra and rb:
            out.append((ValuePair(str(va), "", (ra.pop(0),), near=True), ValuePair(str(vb), "", (rb.pop(0),), near=True)))
    return out


def load_tables_json(path):
    """A case's hand-listed shared tables: [{"label": "Table 1", "earlier_page": 509, "later_page": 32}], pages
    as printed in the PDF viewer (1-based, the PDF's own page index, not the journal's page number). For a pair
    whose order isn't known, "a_page"/"b_page" (paper A = the lower paper id). An entry's "tolerance" (e.g.
    0.02) highlights single values within that relative distance instead of equal mean/SD pairs
    (near_values()): for values altered slightly rather than re-rounded. Better, for a report: "values":
    [[earlier, later], ...], each cell's value as printed on both sides (listed_values()), so only values in
    the same cell are paired; the caption then gives the largest relative difference among them. [] when
    there's no file."""
    p = Path(path) if path else None
    if not p or not p.exists():
        return []
    data = json.loads(p.read_text(encoding="utf-8"))
    return data if isinstance(data, list) else data.get("tables", [])


def value_tables_off(path):
    """Why the automatic value matching is switched off for this case, or None: tables.json as an object with
    "no_value_tables": "<reason>" (and optionally "tables": [...], still shown). For a pair whose shared values
    are not copied results, e.g. both printing the same public statistics, or the later article quoting the
    earlier's figures with a citation -- shown under "Shared table" they would read as evidence of copying."""
    p = Path(path) if path else None
    if not p or not p.exists():
        return None
    data = json.loads(p.read_text(encoding="utf-8"))
    return (data.get("no_value_tables") or None) if isinstance(data, dict) else None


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
        wa, wb = doc_a[pa].get_text("words", sort=True), doc_b[pb].get_text("words", sort=True)
        tol = float(e.get("tolerance") or 0)
        if e.get("values"):   # listed by hand, cell for cell: [[earlier, later], ...] (A, B when unordered)
            listed = e["values"] if a_is_earlier else [[y, x] for x, y in e["values"]]
            pairs = listed_values(wa, wb, listed)
            tol = tol or max((abs(float(norm_value(x.mean)) - float(norm_value(y.mean)))
                              / max(abs(float(norm_value(x.mean))), abs(float(norm_value(y.mean))), 1e-9)
                              for x, y in pairs), default=0) or 1e-9
        elif tol > 0:
            pairs = near_values(wa, wb, tol)
        else:
            pairs = match_pages(page_value_pairs(wa), page_value_pairs(wb))
        out.append(TableMatch(pa, pb, pairs, label=e.get("label", ""), manual=True, tolerance=tol))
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
