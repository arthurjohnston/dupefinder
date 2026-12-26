"""The General Index tables of the project site, from example_output/general_index/cases.json.

Used by gi_report_case.py (general_index/index.html, rewritten whenever a case is recorded) and by
.github/scripts/build_pages_site.py (the site's front page and general_index/index.html again, on every
deploy), so both show the same tables. Standard library only: the Pages workflow installs nothing but
`markdown`.

Tables (INDEX_GROUPS): copied data, then the reported cases, then those not reported in two (nobody expected to act on
it, or too minor: cases.json "unreported", gi_report_case.UNREPORTED_REASONS), then any not reported without a
reason, each sorted by the larger of the two shared-text shares.
"""
import csv
import html
import json
from pathlib import Path

INDEX_GROUPS = (
    ("data", "Shared data", "Results data in common (table values, patient numbers), not just text."),
    ("reported", "Reported: shared text", "Reported to the journal."),
    ("unlikely", "Not reported: substantial overlap",
     "Public, but not reported to the journal: a report was not expected to lead to any action."),
    ("minor", "Not reported: limited overlap",
     "Public, but not reported to the journal: the overlap is limited."),
    ("unreported", "Not reported", "Public, but not reported to the journal."),
)
# cases.json "unreported" -> its table (the values are gi_report_case.UNLIKELY / MINOR)
UNREPORTED_GROUPS = {"won't be acted on": "unlikely", "too minor": "minor"}


SITE_DIR = Path(__file__).resolve().parent.parent / "example_output" / "general_index"


def leads_counts(site_dir=SITE_DIR):
    """(agent-reviewed leads, leads not yet read in full), counted from the published files; None where missing."""
    site_dir = Path(site_dir)
    agent = site_dir / "agent_reviewed_leads.html"
    leads = site_dir / "leads.csv"
    n_agent = agent.read_text(encoding="utf-8").count('href="agent_reviewed/') if agent.exists() else None
    if leads.exists():
        with open(leads, newline="", encoding="utf-8") as f:
            n_leads = sum(1 for _ in csv.DictReader(f))
    else:
        n_leads = None
    return n_agent, n_leads


def leads_html(prefix="", site_dir=SITE_DIR):
    """Pointer to gi_ai_leads_page.py's agent-reviewed leads and gi_leads_page.py's list of pairs not yet read in
    full (leads.html/.csv), with how many each lists."""
    n_agent, n_leads = leads_counts(site_dir)
    count = lambda n: f"{n:,} pairs" if n is not None else ""
    return (f'<p>Leads: unverified, not findings, and not accusations against anyone:</p>\n<ul>\n'
            f'<li><a href="{prefix}agent_reviewed_leads.html">Agent-reviewed leads</a>'
            f'{" (" + count(n_agent) + ")" if n_agent is not None else ""}: pairs whose'
            " full text an AI reviewer judged to be copying, not yet reviewed by a person.</li>\n"
            f'<li><a href="{prefix}leads.html">Leads not yet read in full</a>'
            f' ({count(n_leads) + "; " if n_leads is not None else ""}<a href="{prefix}leads.csv">CSV</a>):'
            " pairs the index shows sharing a large share of text that have not been checked against the articles,"
            " usually because one is paywalled.</li>\n"
            + (f'<li><a href="{prefix}openalex_run_2026-12.html">The OpenAlex full-text run, December 2026</a>:'
               " what opening paywalled pairs through OpenAlex found, and what was reported.</li>\n"
               if (Path(site_dir) / "openalex_run_2026-12.html").exists() else "")
            + "</ul>")

ISSUES_URL = "https://github.com/arthurjohnston/dupefinder/issues"

# Why shared text is not proof of wrongdoing, said once and reused on every page that lists or shows a pair.
INNOCENT_EXPLANATIONS = ("the same authors publishing under different name forms or affiliations, an earlier or "
                         "later version of the same work, reuse the publisher or authors permitted, quotation with a "
                         "citation, a shared template or standard text, or an error in the index, in the metadata "
                         "or in which PDF was retrieved")

CORRECTIONS = (f'If you are an author of a listed article and it is listed in error, or this page leaves out '
               f'context that matters, please <a href="{ISSUES_URL}">open an issue</a> and it will be corrected or '
               f'removed.')

NOTICE_STYLE = ("border:2px solid #b5651d;border-radius:6px;padding:.8rem 1rem;margin:1rem 0 1.5rem;"
                "background:rgba(181,101,29,.08);line-height:1.5")


def notice_html(lead, unchecked=True):
    """A boxed notice for the top of a page: `lead` (HTML) says what the page is; the rest says what it is not."""
    checked = ("No person has checked it, the AI and the measurements can both be wrong, and the authors have not "
               "been asked for their side. " if unchecked else
               "The authors have not necessarily been asked for their side. ")
    return (f'<div class="notice" role="note" style="{NOTICE_STYLE}"><p style="margin:0 0 .5rem">'
            f'<strong>Not an accusation.</strong> {lead}</p><p style="margin:0 0 .5rem">{checked}Text in common '
            f'between two articles has many legitimate explanations: {INNOCENT_EXPLANATIONS}. Nothing here says or '
            f'implies that any author, editor, journal or publisher did anything wrong, and nothing here should be '
            f'cited as evidence that they did without reading both articles in full.</p>'
            f'<p style="margin:0">{CORRECTIONS}</p></div>')


INTRO_HTML = notice_html("These pages measure the text two articles have in common. They say nothing about how "
                         "it came to be shared or who, if anyone, is responsible.", unchecked=False) + """
<p>Found by scanning the <a href="https://archive.org/details/GeneralIndex">General Index</a>
(word n-grams from over 100 million articles), then checked against both articles' full text. Each page shows
the shared passages as printed in both articles. "Shared text" is the share of each article's words inside a
run of 10+ matching words.</p>
<p>The later article is listed first; where the years are the same, the order means nothing. Tables are sorted
by the larger shared-text figure.</p>"""

INDEX_STYLE = """
:root {
  --bg: #f2f4ef; --surface: #ffffff; --ink: #1a1f1a; --ink-muted: #565f57;
  --border: #d7dbd0; --accent-strong: #7c4a15;
  --font-display: "Source Serif 4", Georgia, "Times New Roman", serif;
  --font-body: "Source Sans 3", -apple-system, "Segoe UI", sans-serif;
}
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) {
    --bg: #14170f; --surface: #1c2016; --ink: #e9ede4; --ink-muted: #a2ab98;
    --border: #333a29; --accent-strong: #f0b46a;
  }
}
:root[data-theme="dark"] {
  --bg: #14170f; --surface: #1c2016; --ink: #e9ede4; --ink-muted: #a2ab98;
  --border: #333a29; --accent-strong: #f0b46a;
}
* { box-sizing: border-box; }
body { margin: 0; background: var(--bg); color: var(--ink); font: 16px/1.6 var(--font-body); }
main { max-width: 1300px; margin: 0 auto; padding: 2.5rem 16px 5rem; }
main > p { max-width: 78ch; }
h1, h2 { font-family: var(--font-display); line-height: 1.2; }
h1 { font-size: 2.2rem; margin: 0 0 1rem; }
h2 { font-size: 1.4rem; margin: 2.5rem 0 0.5rem; border-bottom: 1px solid var(--border); padding-bottom: .3rem; }
a { color: var(--accent-strong); }
.table-wrap { overflow-x: auto; background: var(--surface); border: 1px solid var(--border); border-radius: 6px; }
table { border-collapse: collapse; width: 100%; font-size: .9rem; }
th, td { text-align: left; padding: .45rem .7rem; border-bottom: 1px solid var(--border); vertical-align: top; }
th { color: var(--ink-muted); font-weight: 600; white-space: nowrap; }
td.num { white-space: nowrap; font-variant-numeric: tabular-nums; }
td.rep { min-width: 12em; font-variant-numeric: tabular-nums; }
td.art { min-width: 18rem; }
"""


def case_key(case):
    """GI-235 sorts as 235, after GI-80."""
    tail = case.rsplit("-", 1)[-1]
    return (0, int(tail), case) if tail.isdigit() else (1, 0, case)


def pct(v):
    return "?" if v is None else f"{v:.0f}%"


def doi_url(doi):
    return f"https://doi.org/{doi}" if doi and doi.startswith("10.") else None


def load_cases(site_dir):
    path = Path(site_dir) / "cases.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def index_group(c):
    """Which INDEX_GROUPS table a cases.json entry goes in."""
    if c.get("data"):
        return "data"
    if c.get("reported"):
        return "reported"
    return UNREPORTED_GROUPS.get(c.get("unreported"), "unreported")


def share_key(item):
    """Largest shared-text share (of either article) first; ties by case number."""
    case, c = item
    return (-max(c["later"].get("pct") or 0, c["earlier"].get("pct") or 0), case_key(case))


def _article(p):
    title = html.escape((p["title"] or p["doi"] or "").replace("*", ""))
    doi = p["doi"] or ""
    link = doi_url(doi)
    year = f" ({p['year']})" if p["year"] else ""
    if p.get("journal"):
        year += f", <i>{html.escape(p['journal'])}</i>"
    return f'{title}{year}<br><a href="{html.escape(link)}">doi:{html.escape(doi)}</a>' if link else title + year


def _union(c):
    """The note for a case with other sources (gi_sources): the share found in all of them."""
    if not c.get("union_pct"):
        return ""
    return f"<br><small>{c['union_pct']:.0f}% in {c['sources']} earlier works</small>"


def _words(c):
    """Words of the later article found in the earlier one (and, with other sources, in all of them)."""
    n = c.get("matched_words")
    out = f"{n:,}" if n is not None else "?"
    if c.get("union_words"):
        out += f"<br><small>{c['union_words']:,} in all</small>"
    return out


def _reported(c):
    """The Reported column: 'Reported to <publisher> and <institution> <date>' (cases.json "reported_to": who the
    report emails went to, from Gmail Sent Mail, publisher first), the date alone when that isn't recorded, else
    'not reported'."""
    when, to = c.get("reported"), c.get("reported_to") or []
    if not when:
        return "not reported"
    if not to:
        return when
    names = to[0] if len(to) == 1 else ", ".join(to[:-1]) + " and " + to[-1]
    return f"Reported to {names} {when}"


def _row(case, c, prefix=""):
    later, earlier = c["later"], c["earlier"]
    return f"""<tr><td class="num"><a href="{html.escape(prefix + c['file'])}">{html.escape(case)}</a></td>
<td class="art">{_article(later)}</td><td class="art">{_article(earlier)}</td>
<td class="num">{pct(later['pct'])} / {pct(earlier['pct'])}{_union(c)}</td>
<td class="num">{_words(c)}</td><td class="rep">{html.escape(_reported(c))}</td></tr>"""


def tables_html(cases, prefix="", level=2):
    """The INDEX_GROUPS tables, each under an <h{level}> with its count. prefix goes before each page's file name
    (the front page links into general_index/)."""
    out = []
    for key, heading, about in INDEX_GROUPS:
        group = sorted(((k, c) for k, c in cases.items() if index_group(c) == key), key=share_key)
        if not group:
            continue
        rows = "\n".join(_row(k, c, prefix) for k, c in group)
        out.append(f"""<h{level} id="{key}">{html.escape(heading)} ({len(group)})</h{level}>
<p>{html.escape(about)}</p>
<div class="table-wrap"><table>
<thead><tr><th>Case</th><th>Later article</th><th>Earlier article</th><th>Shared text (later / earlier)</th>
<th>Words shared</th><th>Reported</th></tr></thead>
<tbody>
{rows}
</tbody>
</table></div>""")
    return "\n".join(out)


def index_page(cases):
    """general_index/index.html: the intro and the tables, linking back to the front page."""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>General Index: checked pairs</title>
<style>{INDEX_STYLE}</style>
</head>
<body>
<main>
<h1>General Index: checked pairs</h1>
{INTRO_HTML}
{leads_html()}
{tables_html(cases)}
<p><a href="../">All results</a></p>
</main>
</body>
</html>
"""


def write_index(site_dir):
    """Rewrite site_dir/index.html from site_dir/cases.json; returns its path."""
    path = Path(site_dir) / "index.html"
    path.write_text(index_page(load_cases(site_dir)), encoding="utf-8")
    return path
