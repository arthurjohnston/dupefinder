"""A shareable page per result pair, for posting a finding on PubPeer.

For a full-text-checked pair (gi.sqlite3 fulltext, one GI-NN result page), writes OUT_DIR/GI-NN-<slug>.html:
one self-contained file (a few hundred KB) with
  - a PubPeer box at the top: a link to the later (copying) article on PubPeer (pubpeer.com/search?q=DOI,
    which opens the article's page when PubPeer has one), a link to the earlier one, and the findings as
    Markdown in a text box with a Copy button, ready to paste into a PubPeer comment;
  - the title and byline of both papers as printed (images from the PDFs);
  - the shared passages as text diffs (write_dupe_reports_screenshots.py --text-exhibits), not crops;
  - the comment's images: PASSAGE_IMAGES passages as printed in both PDFs, side by side. For a case of copied
    results data (a ticked [data] finding), the shared tables first, each an image of the whole table, then
    the longest passages of text.

The Markdown states only what was measured: how much of the later article's text is in the earlier one
(and the reverse), whether the author lists share a name, whether the later article's references appear
to cite the earlier one, and the TOP_PASSAGES (30) longest shared passages with their length and an excerpt. Which
article is later comes from the publication years as on the result page (gi_write_pages.earlier_paper());
when that isn't known (same year), the text says so and makes no claim about direction.

gi_review_cli.py writes this page when you save a problem verdict, and on t at its prompt.

It also has what gi_report_case.py (everything for reporting a case) builds on: findings() and publisher_page(), the
comparison page for the journal and the project site. The emails are gi_contact.py.

Usage: gi_pubpeer.py GI_NUMBER [GI_NUMBER ...] [--problems] [--out-dir data/pubpeer_pages] [--db data/gi.sqlite3]
       --problems: every pair you've reviewed as a problem
"""
import argparse
import base64
import html
import json
import re
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote

import gi_db
import gi_share_pages
import gi_write_pages

ROOT = Path(__file__).resolve().parent.parent
PY = sys.executable
OUT_DIR = gi_db.DATA / "pubpeer_pages"
TOP_PASSAGES = 30   # passages findings() keeps (the emails quote a few)
TEXT_PASSAGES = 10   # extracts in the comment when there are no passage images
PASSAGE_IMAGES = 5   # passages (tables first, for copied data) shown side by side as images in the comment
WHOLE_DOCUMENT_PCT = 90  # above this share of either article, the comparison page is one interleaved diff
EXCERPT_HEAD, EXCERPT_TAIL = 30, 10   # words quoted from the start and end of a long passage


def near_values_phrase(n, near, short=False):
    """What a table's N close-but-not-equal matches are called (table_values.near_values() or a tables.json
    "values" list; near = the largest relative difference among them): "the 24 values, each within 3% of the
    value in the same place in the other table". Never "the same": they aren't."""
    pct = f"{near * 100:.1f}".rstrip("0").rstrip(".") + "%"
    if short:
        return f"{n} value{'s' if n > 1 else ''} within {pct} of each other"
    return (f"the {n} values, each within {pct} of the value in the same place in the other table," if n > 1 else
            f"the value within {pct} of the value in the same place in the other table,")


def value_pairs_phrase(n, loose=0, short=False):
    """What a value-found table's N matches are called: "the 4 means and standard deviations" when every one
    was printed as a mean and its SD ("±" or "("); "the 4 pairs of values" when some were two numbers side by
    side in a row (table_values.loose_pairs()), which may be other columns than a mean and its SD."""
    if loose:
        return (f"{n} value pair{'s' if n > 1 else ''}" if short else
                f"the {n} pairs of values" if n > 1 else "the pair of values")
    if short:
        return f"{n} mean{'s' if n > 1 else ''} and SD{'s' if n > 1 else ''}"
    return f"the {n} means and standard deviations" if n > 1 else "the mean and standard deviation"


def pubpeer_url(doi):
    """PubPeer's search for a DOI, which goes to the article's page when PubPeer knows it. None for an
    index-only id (gi:...) that has no DOI."""
    if not doi or not doi.startswith("10."):
        return None
    return "https://pubpeer.com/search?q=" + quote(doi, safe="/")


def doi_url(doi):
    return f"https://doi.org/{doi}" if doi and doi.startswith("10.") else None


def excerpt(text, head=EXCERPT_HEAD, tail=EXCERPT_TAIL):
    words = text.split()
    if len(words) <= head + tail + 5:
        return " ".join(words)
    return " ".join(words[:head]) + " … " + " ".join(words[-tail:])


def clean_title(title):
    """Whitespace collapsed, and a title the metadata repeats after a quotation mark cut back to its first
    copy: 'STUDY OF SKIN STAPLES ... TRIAL "Study of Skin Staples ... Control' -> 'STUDY OF SKIN STAPLES ...
    TRIAL'. Italic markup from the metadata (<i>, <em>) becomes Markdown italics, other tags are dropped."""
    title = re.sub(r"\s*<(i|em)>\s*(.*?)\s*</\1>\s*", r" *\2* ", title or "", flags=re.IGNORECASE)
    title = html.unescape(re.sub(r"<[^>]+>", "", title))
    title = " ".join(title.split())
    for q in ('"', "\u201c"):
        head, sep, rest = title.partition(" " + q)
        if sep and len(head) >= 20 and rest.lower().startswith(head[:20].lower()):
            return head
    return title


def findings(db, f):
    """What the Markdown reports, for one fulltext row: the two papers as earlier/later (or first/second
    when the order is unknown), the coverage figures, the byline and citation checks, the longest runs."""
    sys.path.insert(0, str(ROOT))
    import compare_two_papers as ctp
    from gi_agent_review import citation_check, paper_meta

    lib_path, a, b = f["library"], f["paper_a"], f["paper_b"]
    lib = sqlite3.connect(f"file:{lib_path}?mode=ro", uri=True)
    try:
        earlier = gi_write_pages.earlier_paper(lib_path, a, b)
        words = {a: ctp.load_paper_words(lib, a), b: ctp.load_paper_words(lib, b)}
        runs = ctp.find_shingle_matches(words[a], words[b], shingle_size=10, x_drop=3)
        first, second = (b, a) if earlier == b else (a, b)   # first = earlier, when known
        side = {a: "a", b: "b"}
        papers = {}
        for pid in (first, second):
            m = paper_meta(lib, pid)
            doi = f[f"doi_{side[pid]}"]
            papers[pid] = {"title": clean_title(m["title"]), "year": m["year"] or f[f"year_{side[pid]}"],
                           "doi": doi, "words": len(words[pid]), "authors": m["authors_metadata"],
                           "pct": f[f"ft_pct_{side[pid]}"]}
        cites = citation_check(lib, papers[first]["title"], second)["cites_other_by_title"] if earlier else None
    finally:
        lib.close()

    def text_of(r, pid):
        return r.text_a if pid == a else r.text_b

    passages, seen = [], set()
    for r in sorted(runs, key=lambda r: -max(r.length, len(r.text_b.split()))):
        text = text_of(r, second)
        key = " ".join(re.sub(r"[^\w\s]", "", text.lower()).split())
        if key in seen:   # a sentence the paper prints several times: one run per repeat
            continue
        seen.add(key)
        passages.append({"words": len(text.split()), "excerpt": excerpt(text)})
        if len(passages) == TOP_PASSAGES:
            break
    return {"earlier_known": earlier is not None, "first": papers[first], "second": papers[second],
            "matched_words": f["ft_matched_words"], "runs": len(runs), "byline": f["byline"],
            "later_cites_earlier": cites, "passages": passages}


def cites_clause(share, cites, which, known):
    """The share line with whether `which` ("this article", "the later article") cites the other one joined on
    as its last clause, so the overlap and the citation read as one point; unchanged when that's unknown."""
    if cites is None:
        return share
    other = "it" if known else "the other article"
    does = "does appear to cite" if cites else "does not appear to cite"
    return f"{share.rstrip('.')}, and {which}'s reference list {does} {other}."


def _cite(p):
    """[Title](https://doi.org/...) (Year; doi:...) for the Markdown. (The index has no journal names.)"""
    title = (p["title"] or p["doi"] or "").replace("[", "(").replace("]", ")")
    link = doi_url(p["doi"])
    head = f"[{title}]({link})" if link else f"*{title}*"
    year = f"{p['year']}; " if p["year"] else ""
    return head + (f" ({year}doi:{p['doi']})" if link else f" ({p['year']})" if p["year"] else "")


def pct(v):
    return "?" if v is None else f"{v:.0f}%"


def _same_doi(a, b):
    return bool(a and b) and a.lower() == b.lower()


NUMBER_WORDS = ("no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten")


def count_word(n):
    return NUMBER_WORDS[n] if 0 <= n < len(NUMBER_WORDS) else str(n)


def multi(fd):
    """fd["multi"] (gi_sources.summary(): the later article's other text sources, measured) when it has at
    least one source besides the paired article, else None: the case is then reported as several sources."""
    m = fd.get("multi")
    return m if m and m.get("sources") else None


def multi_count(fd):
    """How many earlier works the later article's measured text is found in: the paired article and its sources."""
    return 1 + len(multi(fd)["sources"])


def _cited_sentence(cited, this, heuristic):
    """' This article cites it.' -- for the paired article (heuristic: the reference-list check) 'appears to'."""
    if cited is None:
        return ""
    if heuristic:
        return f" {this[0].upper()}{this[1:]}'s reference list {'does' if cited else 'does not'} appear to cite it."
    return f" {this[0].upper()}{this[1:]} {'cites' if cited else 'does not cite'} it."


def multi_lines(fd, cite, this="this article", bold="**", indent="    "):
    """The share findings of a several-source case, for the PubPeer Markdown (cite=_cite) and the emails
    (cite=gi_contact's plain citation, bold=""): the union first, then one sub-item per work (its share, how it
    is cited, what is shared), then a line per references-only source the agent counted (sources.json "refs":
    {"later": "3-22", "count": 20, "order": ...}). Replaces the single-pair share line."""
    m, first = multi(fd), fd["first"]
    b = (lambda t: f"{bold}{t}{bold}") if bold else (lambda t: t)
    n = multi_count(fd)
    overlap = (f"the {count_word(n)} don't overlap" if not m["overlap"] else
               f"{m['overlap']:,} of those words are in more than one of them, counted once")
    lines = [f"- About {b(pct(m['union_pct']))} of {this}'s text ({m['union_words']:,} of its about {m['words']:,} "
             f"words) is also found in {count_word(n)} earlier articles ({overlap}):"]
    p = m["paired"]
    lines.append(f"{indent}- {b(pct(p['pct']))} in {cite(first)}: {p['matched']:,} matched words in {p['runs']} "
                 f"passages, the longest {p['longest']} words."
                 + _cited_sentence(fd.get("later_cites_earlier"), this, heuristic=True)
                 + (f" That is {pct(first['pct'])} of that article's text." if first.get("pct") is not None else ""))
    for s in m["sources"]:
        shared = (s.get("shared") or "").strip()
        lines.append(f"{indent}- {b(pct(s['pct']))} in {cite(s)}: {s['matched']:,} matched words in {s['runs']} "
                     f"passages, the longest {s['longest']} words."
                     + (f" Shared: {shared[0].lower()}{shared[1:].rstrip('.')}." if shared else "")
                     # the agent's "shared" sentence usually says how it is cited already
                     + ("" if re.search(r"\bcit", shared, re.I) else _cited_sentence(s.get("cited"), this, False))
                     + (f" That is {pct(s['own_pct'])} of that article's text." if s.get("own_pct") is not None else ""))
    lines.append(f"{indent}A passage is a run of at least ten consecutive words in common, allowing isolated "
                 f"single-word differences; reworded text isn't counted, so these are minimums.")
    for s in m.get("other") or []:
        refs = s.get("refs")
        if isinstance(refs, dict) and refs.get("count") and refs.get("later"):
            order = f", {refs['order']}" if refs.get("order") else ""
            lines.append(f"- {count_word(refs['count']).capitalize() if refs['count'] <= 10 else refs['count']} of "
                         f"{this}'s references (refs {refs['later']}) are in the reference list of {cite(s)}{order}.")
    return lines


def markdown(fd):
    """The PubPeer comment. The findings, as in the emails: the text share (with whether this article cites
    the other) first, then your [data] findings and your other ticked findings. Then, when there
    are images (fd["images"], write_page()), PASSAGE_IMAGES passages side by side -- the tables first for copied
    data, each with where it is in both PDFs, the passages of text each with a short excerpt of both articles --
    each caption followed by where you upload that image (PubPeer wants copy and source side by side, marked
    up; no placeholder line to delete first); without images, extracts of the longest passages. With
    fd["stitched"] (stitch()'s file name) one line at the end introduces that single image instead."""
    first, second = fd["first"], fd["second"]
    known = fd["earlier_known"]
    lines = []
    if known and multi(fd):   # sources.json: the paired article and the other sources together
        n = count_word(multi_count(fd))
        share = multi(fd)["union_pct"] or 0
        verb = ("to reuse results data and text from" if fd.get("data_extra") else
                "to be largely made up of text from" if share >= 50 else "to reuse substantial text from")
        lines.append(f"This article appears {verb} {n} earlier articles.")
        share_line = multi_lines(fd, _cite)
    elif known:
        share = second["pct"] or 0
        verb = "to be largely a duplicate of" if share >= 50 else "to reuse substantial text from"
        if fd.get("data_extra"):
            verb = "to report the same results data as"
        lines.append(f"This article appears {verb} an earlier article: {_cite(first)}.")
        share_line = [f"- About **{pct(second['pct'])}** of this article's text is also found in the earlier "
                      f"article ({fd['matched_words'] or 0:,} matched words in {fd['runs']} passages; this article "
                      f"has about {second['words']:,} words). That is {pct(first['pct'])} of the earlier article's text."]
    else:
        lines.append(f"This article shares extensive text with another article published the same year: "
                     f"{_cite(first)}. Which one came first can't be told from the publication years.")
        share_line = [f"- About **{pct(second['pct'])}** of this article's text is also found in the other article, "
                      f"and {pct(first['pct'])} of the other article's text in this one "
                      f"({fd['matched_words'] or 0:,} matched words in {fd['runs']} passages)."]
    lines.append("")
    # the byline check (fd["byline"]) still picks the queue and the wording, but isn't stated in the post
    if not (known and multi(fd)):
        share_line = [cites_clause(share_line[0], fd["later_cites_earlier"], "this article", known)]
    data = [f"- {t}" for t in fd.get("data_extra", ())]   # the findings you ticked (gi_case_findings.py)
    extra = [f"- {t}" for t in fd.get("extra", ())]
    lines += share_line + data + extra   # the share (and whether it's cited) always leads
    images = fd.get("images") or []
    other_name = "Earlier article" if known else "Other article"
    for im in images:
        lines.append("")
        if im["kind"] == "titles":
            lines.append(f"Titles and author lists as printed ({'earlier article left, this article right' if known else 'the two articles side by side'}):")
        else:
            sides = {("this" if _same_doi(im[k]["doi"], second["doi"]) else "other"): im[k] for k in ("left", "right")}
            where = ", ".join(f"{label} PDF p. {'-'.join(str(x) for x in sorted({min(s['pages']), max(s['pages'])}))}"
                              for label, s in ((other_name.lower(), sides.get("other")), ("this article", sides.get("this")))
                              if s and s["pages"])
        if im["kind"] == "table" and im.get("values") is not None:   # found by its values (table_values.py)
            n = im["values"]
            if im.get("near"):
                same = (near_values_phrase(n, im["near"]) + " are highlighted yellow") if n else ""
            else:
                same = ((value_pairs_phrase(n, im.get("loose")) + " the two print the same") +
                        " (to the precision of the less precise) are highlighted yellow" if n else "")
            lines.append(f"**Shared table {im['n']}** ({where}), as printed in both articles"
                         + (f"; {same}:" if same else ":"))
        elif im["kind"] == "table":
            lines.append(f"**Shared table {im['n']}** ({where}), as printed in both articles. Shared words and values are "
                         f"highlighted yellow, those that differ pink:")
        elif im["kind"] == "passage":
            lines.append(f"**Passage {im['n']}**, {im['words']:,} words ({where}). Shared words are highlighted "
                         f"yellow, words that differ pink:")
            lines.append("")
            quotes = [f"- {label}: \"{excerpt(sides[k]['text'], 20, 8).replace(chr(34), chr(39))}\""
                      for label, k in ((other_name, "other"), ("This article", "this")) if sides.get(k)]
            lines.append("\n\n".join(quotes))   # a blank line between the two, so they don't run together
    if images and fd.get("stitched"):
        kinds = {im["kind"] for im in images}
        what = " and the ".join(w for k, w in (("titles", "titles"), ("table", "tables"), ("passage", "passages"))
                                if k in kinds)
        lines.append("")
        lines.append(f"The {what}, in the order above, top to bottom:")
    if not any(im["kind"] == "passage" for im in images) and fd["passages"]:
        shown = fd["passages"][:TEXT_PASSAGES]
        n = len(shown)
        lines.append("")
        with_first = f" with the {first['year']} article" if known and multi(fd) and first.get("year") else ""
        lines.append(f"The {'longest shared passage' if n == 1 else f'{n} longest shared passages'}{with_first} "
                     f"(word counts in this article):")
        lines.append("")
        for i, p in enumerate(shown, 1):
            text = p["excerpt"].replace('"', "'")
            lines.append(f"{i}. **{p['words']:,} words**: \"{text}\"")
    return "\n".join(lines)


COPY_JS = """<script>
function ppCopy() {
  var t = document.getElementById("pp-md"), done = document.getElementById("pp-copied");
  function ok() { done.textContent = "Copied"; setTimeout(function () { done.textContent = ""; }, 2000); }
  if (navigator.clipboard && window.isSecureContext) {
    navigator.clipboard.writeText(t.value).then(ok, function () { t.select(); document.execCommand("copy"); ok(); });
  } else { t.select(); document.execCommand("copy"); ok(); }
}
</script>"""

BOX_STYLE = """<style>
.pubpeer-box { border: 2px solid var(--accent, #2b6cb0); border-radius: 8px; padding: 12px 16px; margin: 16px auto;
  max-width: 760px; box-sizing: border-box; }
.pubpeer-box h3 { margin: 0 0 6px; }
.pubpeer-box p { margin: 4px 0; }
.pubpeer-box textarea { width: 100%; box-sizing: border-box; min-height: 16em; font: 13px/1.4 ui-monospace, monospace;
  background: inherit; color: inherit; border: 1px solid #8888; border-radius: 4px; padding: 8px; }
.pubpeer-box button { margin-top: 6px; padding: 6px 14px; font-size: 14px; cursor: pointer; }
.pubpeer-box #pp-copied { margin-left: 8px; }
.pubpeer-box .pp-shot { display: block; max-width: 100%; height: auto; margin-top: 6px; border: 1px solid #8888;
  background: #fff; }
</style>"""


def jpeg_uri(data):
    return "data:image/jpeg;base64," + base64.b64encode(data).decode("ascii")


STITCH_GAP, STITCH_LABEL, STITCH_FONT = 28, 48, 26   # pixels between images, label band height, label size


def stitch(images):
    """The comment's images as one JPEG, top to bottom, each under a label ("Shared table 1", "Passage 1, 81 words"), at their own resolution (none is scaled, so PubPeer's zoom still reads), left
    aligned on a white sheet as wide as the widest. images: write_page()'s list, with JPEG bytes."""
    import pymupdf
    pix = [pymupdf.Pixmap(im["jpeg"]) for im in images]
    width = max(p.width for p in pix) + 2 * STITCH_GAP
    height = sum(p.height + STITCH_LABEL for p in pix) + (len(pix) + 1) * STITCH_GAP
    doc = pymupdf.open()
    page = doc.new_page(width=width, height=height)   # one point per pixel at 72 dpi
    page.draw_rect(page.rect, color=None, fill=(1, 1, 1))
    y = STITCH_GAP
    for im, p in zip(images, pix):
        label = ("Titles and author lists" if im["kind"] == "titles" else f"Shared table {im['n']}" if im["kind"] == "table"
                 else f"Passage {im['n']}" + (f", {im['words']:,} words" if im.get("words") else ""))
        page.insert_text((STITCH_GAP, y + STITCH_LABEL - 14), label, fontsize=STITCH_FONT, fontname="hebo")
        y += STITCH_LABEL
        page.insert_image(pymupdf.Rect(STITCH_GAP, y, STITCH_GAP + p.width, y + p.height), pixmap=p)
        y += p.height + STITCH_GAP
    return page.get_pixmap(dpi=72).tobytes("jpeg", jpg_quality=88)


def images_html(images):
    """The comment's images (write_page()'s fd["images"], each with its JPEG bytes) in the box, in order, each
    with a link that saves it (data: URIs, so the page stays one file). One image (stitch()) is uploaded at
    the end of the comment."""
    if not images:
        return ""
    out = ['<p><b>Image</b>: save it and upload it with PubPeer\'s image button at the end of the '
           'comment.</p>' if len(images) == 1 else
           '<p><b>Images</b>: save each one and upload it with PubPeer\'s image button after its caption '
           'in the comment.</p>']
    for im in images:
        uri = jpeg_uri(im["jpeg"])
        name = html.escape(im["name"], quote=True)
        out.append(f'<p><a download="{name}" href="{uri}">save {name}</a></p>\n  '
                   f'<img class="pp-shot" src="{uri}" alt="{name}">')
    return "\n  ".join(out)


def box_html(fd, md, images=()):
    first, second = fd["first"], fd["second"]
    links = []
    for p, label in ((second, "this article (the later one)" if fd["earlier_known"] else "this article"),
                     (first, "the earlier article" if fd["earlier_known"] else "the other article")):
        url = pubpeer_url(p["doi"])
        doi = html.escape(p["doi"] or "")
        links.append(f'<a href="{url}">PubPeer: {label}</a> ({doi})' if url else f"{label}: no DOI, not on PubPeer")
    where = ("Post it on the later article." if fd["earlier_known"] else
             "The order is unknown: consider posting on both, and say so.")
    return f"""{BOX_STYLE}
<section class="pubpeer-box">
  <h3>For PubPeer</h3>
  <p>{' &middot; '.join(links)}</p>
  <p>{where} The text below is Markdown, which PubPeer comments accept; check it against the passages below before posting.</p>
  <textarea id="pp-md" readonly>{html.escape(md)}</textarea>
  <button type="button" onclick="ppCopy()">Copy Markdown</button><span id="pp-copied"></span>
  {images_html(images)}
</section>
{COPY_JS}"""


def insert_box(page_html, box):
    """The box goes above the title images (the first exhibit section), else right after the header."""
    i = page_html.find('<section class="exhibit title-shots">')
    if i < 0:
        m = re.search(r"</header>", page_html)
        i = m.end() if m else 0
    return page_html[:i] + box + "\n" + page_html[i:]


def case_name(f):
    n = f["page_number"]
    return f"GI-{n:02d}" if n is not None else f"{f['paper_a']}-{f['paper_b']}"


def render(f, case, title_shots=True, whole_document=False, tables_first=False, text_exhibits=True):
    """Run the page writer for one fulltext row in a scratch directory: every shared passage (the page writer's default), or with
    `whole_document` both papers end to end as one interleaved diff. Returns (page, filename, shots): the
    page with its images inlined, the writer's file name for it (GI-NN-<slug>.html), and
    {"passages": [(passages.json entry, JPEG bytes)]}: PASSAGE_IMAGES passages side by side (the longest of
    running text, no repeats; with tables_first the shared tables before them, entry["table"]; [] when neither
    PDF could be used). title_shots: the page shows both titles and bylines as printed. text_exhibits=False:
    every passage as cropped from both PDFs instead of as a text diff (the project site's pages; whole_document
    has no image form, so it's ignored then)."""
    # the case's hand-listed shared tables (table_values.py): ones the value matcher can't see, e.g. converted units
    tables_json = gi_db.DATA / "dupe_publisher" / case / "tables.json"
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        shots_dir = d / "passages"
        p = subprocess.run([PY, str(ROOT / "write_dupe_reports_screenshots.py"), "--library-db", f["library"],
                            "--paper-ids", f"{f['paper_a']},{f['paper_b']}", "--out-dir", str(d), "--neutral",
                            "--shingle-size", "10", "--x-drop", "3", "--case-number", case,
                            "--min-shingle-matches", "0", "--found-by", "", "--embed-images",
                            *(["--text-exhibits"] if text_exhibits else []),
                            "--passage-shots", str(shots_dir), "--passage-count", str(PASSAGE_IMAGES),
                            *([] if title_shots else ["--no-title-shots"]),
                            *(["--tables-first"] if tables_first else []),
                            *(["--tables-json", str(tables_json)] if tables_json.exists() else []),
                            *(["--whole-document"] if whole_document else [])],
                           capture_output=True, text=True)
        pages = sorted(d.glob("*.html"))
        if p.returncode != 0 or not pages:
            raise RuntimeError(f"{case}: page writer failed: {(p.stderr or p.stdout)[-300:]}")
        page, _ = gi_share_pages.shareable(pages[0].read_text(encoding="utf-8").replace("\x00", ""), d)
        meta = shots_dir / "passages.json"
        passages = [(e, (shots_dir / e["file"]).read_bytes()) for e in json.loads(meta.read_text())] \
            if meta.exists() else []
        return page, pages[0].name, {"passages": passages}


def overlap_html(fd):
    """The shared-text figures for the page's summary bar (the page writer itself reports only the run
    count)."""
    first, second = fd["first"], fd["second"]
    if fd["earlier_known"]:
        names = (f"the later article ({second['year']})", f"the earlier ({first['year']})")
    else:
        names = (f"doi:{second['doi']}", f"doi:{first['doi']}")
    return (f'<span>shared text <strong>{pct(second["pct"])}</strong> of {html.escape(names[0])} &middot; '
            f'<strong>{pct(first["pct"])}</strong> of {html.escape(names[1])}</span> '
            f'<span>matched words <strong>{fd["matched_words"] or 0:,}</strong></span> ')


def add_overlap(page, fd):
    bar = '<div class="summary-bar">'
    return page.replace(bar, bar + overlap_html(fd), 1)


def write_page(db, f, out_dir=OUT_DIR, fd=None, name=None):
    """Write the PubPeer page for one fulltext row (as `name`, default the writer's GI-NN-<slug>.html) and the
    comment's images to out_dir: GI-NN-table-K.jpg (copied data: the shared tables, largest first) and
    GI-NN-passage-K.jpg (render()), all of them as one GI-NN-images.jpg (stitch(): the one the comment and the
    box use, so a post is one paste and one upload), and the longest passage of text again as GI-NN-longest.jpg,
    which the emails attach. Returns (path, markdown)."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    case = case_name(f)
    fd = fd or findings(db, f)
    page, slug_name, shots = render(f, case, tables_first=bool(fd.get("data_extra")))
    for old in [*out_dir.glob(f"{case}-passage-*.jpg"), *out_dir.glob(f"{case}-table-*.jpg"),
                out_dir / f"{case}-titles.jpg", out_dir / f"{case}-longest.jpg", out_dir / f"{case}-images.jpg"]:
        old.unlink(missing_ok=True)   # a re-run may find fewer
    images, count = [], {"table": 0, "passage": 0}
    for entry, jpeg in shots["passages"]:
        kind = "table" if entry.get("table") else "passage"
        count[kind] += 1
        images.append({**entry, "kind": kind, "n": count[kind], "name": f"{case}-{kind}-{count[kind]}.jpg",
                       "jpeg": jpeg})
    for im in images:
        (out_dir / im["name"]).write_bytes(im["jpeg"])
    longest = next((im["jpeg"] for im in images if im["kind"] == "passage"), None)
    if longest:
        (out_dir / f"{case}-longest.jpg").write_bytes(longest)
    fd["images"] = [{k: v for k, v in im.items() if k != "jpeg"} for im in images]
    shown = images
    if len(images) > 1:
        fd["stitched"] = f"{case}-images.jpg"
        shown = [{"name": fd["stitched"], "jpeg": stitch(images)}]
        (out_dir / fd["stitched"]).write_bytes(shown[0]["jpeg"])
    md = markdown(fd)
    page = insert_box(add_overlap(page, fd), box_html(fd, md, shown))
    if name is None:   # a re-run replaces the case's old page, whose slug may have changed
        for old in out_dir.glob(f"{case}-*shingle-matches.html"):
            old.unlink()
    path = out_dir / (name or slug_name)
    path.write_text(page, encoding="utf-8")
    return path, md


def shot_section(shot, earlier_known=True, table=False, heading=None):
    """The longest passage's image (JPEG bytes), or with `table` a shared table's, as an exhibit of its
    own, for the publisher's page. heading: instead of the default "Largest shared table"."""
    sides = "earlier article left, later right" if earlier_known else "order unknown"
    what, alt = (((heading or "Largest shared table"), "A shared table") if table else
                 ("Longest shared passage of running text", "The longest shared passage"))
    return f"""{BOX_STYLE}
<section class="exhibit">
  <div class="exhibit-head"><h3>{what}, as printed ({sides})</h3></div>
  <img class="pp-shot" style="max-width:100%;height:auto" src="{jpeg_uri(shot)}" alt="{alt} in both PDFs, the shared words highlighted">
</section>"""


def whole_document(fd):
    """Whether the comparison page should be one interleaved diff of both articles: more than
    WHOLE_DOCUMENT_PCT of either one is shared, so the finding is one document, not many passages."""
    return max(fd["first"]["pct"] or 0, fd["second"]["pct"] or 0) > WHOLE_DOCUMENT_PCT


def publisher_page(f, fd, images=False):
    """The comparison page for the journal (and the project site): no PubPeer box, no title images, the
    shared-text figures in the summary bar and, above the matches, the largest shared table's image (copied
    data: a ticked [data] finding) and the longest passage's. Every shared passage, or (whole_document(fd)) both
    articles end to end as one diff. images: every passage as printed in both PDFs instead of as text (the
    project site's page; never one interleaved diff then). Returns (page html, longest passage JPEG bytes or None,
    largest table JPEG bytes or None)."""
    data = bool(fd.get("data_extra"))
    page, _, shots = render(f, case_name(f), title_shots=False, whole_document=whole_document(fd), tables_first=data,
                            text_exhibits=not images)
    shot = next((j for e, j in shots["passages"] if not e.get("table")), None)
    tables = [(e, j) for e, j in shots["passages"] if e.get("table")]
    table = tables[0][1] if tables else None
    page = add_overlap(page, fd)
    # every table found by its values (table_values.py: the copied results), else the largest found by its words
    shown = [t for t in tables if t[0].get("values") is not None] or tables[:1]
    sections = [shot_section(j, fd["earlier_known"], table=True,
                             heading=(f"Shared table {k}" + (f" ({e['label']})" if e.get("label") else "")
                                      + ((f", {near_values_phrase(e['values'], e['near'], short=True)}" if e.get("near") else
                                          f", {value_pairs_phrase(e['values'], e.get('loose'), short=True)} the same in both")
                                         if e.get("values") else "")) if e.get("values") is not None else None)
                for k, (e, j) in enumerate(shown, 1)] + \
               ([shot_section(shot, fd["earlier_known"])] if shot else [])
    if sections:
        # above the list of matches (its heading), after the papers and the summary figures
        i = next((j for j in (page.find('<div class="exhibit-head"'), page.find('<section class="exhibit"'))
                  if j >= 0), 0)
        page = page[:i] + "\n".join(sections) + "\n" + page[i:]
    return page, shot, table


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("gi", nargs="*", type=int, help="GI page numbers")
    ap.add_argument("--problems", action="store_true", help="every pair you've reviewed as a problem")
    ap.add_argument("--out-dir", default=str(OUT_DIR))
    ap.add_argument("--db", default=str(gi_db.DB_PATH))
    args = ap.parse_args()
    db = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True, timeout=300)
    db.row_factory = sqlite3.Row
    rows = [db.execute("select * from fulltext where page_number = ?", (n,)).fetchone() or n for n in args.gi]
    if args.problems:
        rows += db.execute("""select f.* from fulltext f join reviews r using (pair_lo, pair_hi)
                              where r.decision = 'problem' and f.page_number is not null
                              order by f.page_number""").fetchall()
    if not rows:
        ap.error("name some GI numbers, or --problems")
    for f in rows:
        if isinstance(f, int):
            print(f"GI-{f}: no such page", file=sys.stderr)
            continue
        try:
            path, _ = write_page(db, f, args.out_dir)
            print(f"{path}  {path.stat().st_size / 1e3:.0f} KB")
        except Exception as e:  # one pair failing shouldn't stop a batch
            print(f"GI-{f['page_number']}: {e}", file=sys.stderr)


if __name__ == "__main__":
    main()
