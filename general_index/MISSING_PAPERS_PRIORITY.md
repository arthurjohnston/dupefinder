# Prioritizing leads where we hold one paper or neither: a handoff

For an agent picking up "which missing papers should we try to get, ordered by the institutions involved". This page
maps the pools, states the user's priority rules, and says what data exists and where it is thin. The tools have
their own docs, linked rather than repeated. Counts are from 2026-12-26 unless dated.

All commands run from `general_index/` with `../.venv/bin/python3`. Everything reads `data/gi.sqlite3`; open it
read-only (`file:data/gi.sqlite3?mode=ro`) unless a tool's own doc says it writes.

## The user's rules (these are decisions, not defaults)

- **Western first.** Western = `gi_affiliations.TARGET_COUNTRIES`: Europe plus US, CA, JP, AU, NZ. A case is Western
  if a copying-side author's byline institution is Western *or* the author is verifiably at a Western institution
  now (an author check `moved`/`confirmed`, not an OpenAlex name match: common names merge). Code:
  `gi_affiliations.western_universities()`.
- **Big-7 publisher next**: the copying (later) paper in Elsevier, IOP, PLOS, SAGE, Springer Nature, Taylor &
  Francis or Wiley (`gi_preprints.TOP_PUBLISHERS`; DOI prefixes in `major_publisher_doi_prefixes.tsv`).
- **Non-Western cases are still reported**, after the Western ones. Don't drop them from a list, rank them lower.
- **Leave out:** retracted pairs (test sets only), pairs whose two sides share an author (self-reuse is a
  different question), hub papers (in 50+ leads: templates, protocols), and big-collaboration particle physics.
- **Reporting goes to both** the byline institution and the author's current one, so a pair whose author has
  moved to a Western institution counts there.
- **Costs**: get the user's OK on a dollar figure before any paid run. OpenAlex: a filter call $0.0001, a title
  search $0.001, a PDF about $0.01 (read the `X-RateLimit-*` headers on one call first). AI reviews are billed to
  the API key; case prep to the Claude plan. Never send the user's email address to a service without asking.
- **Which side copied is often unknown.** Rank by the later paper when the years are known; with no year on a side,
  both sides' institutions count, and say so. In the December OpenAlex batches the big-7 or Western paper was
  frequently the *source*, not the copier: check before calling a pair Western.

## The pools

The scored pool is every General Index lead where either document has 40%+ of its sampled 5-grams in the other:
`data/score_pool/scores_40.tsv` (569,780 pairs; `probability` from `gi_lead_score.py`, the chance the pair becomes
a medium/high copying case, CV AUC 0.906). Held = a PDF in `local_pdfs` (by dkey, or DOI). No-DOI = the side is a
`gi:<dkey>` in that file: only an extracted title is known.

| p >= 0.1 (53,187 pairs) | pairs |
|---|---|
| left out: shared author | 2,475 |
| measured already (both PDFs) | 1,210 |
| **one paper held** | **3,076** (1,816 with DOIs on both sides; 994 with one no-DOI side; 266 both) |
| **neither held** | **46,396** (8,189 with DOIs on both sides; 13,734 one no-DOI side; 24,473 both) |
| both held but not measured (look into these first: probably a failed import) | 30 |

| p < 0.1 (516,593 pairs) | pairs |
|---|---|
| left out: shared author / hub | 40,435 / 14,009 |
| one paper held | 14,168 |
| neither held | 447,627 |

Below 0.1 the expected yield is low (the model's calibration: about 44% real copying at 0.1-0.3 among pairs that got
both PDFs, more above); spend there only on a strong institution signal.

Other lists built over the same pairs, each a filtered view:
- `data/unobtainable_openalex_screen.tsv`: 62,237 pairs retrieval tried and failed on (no reachable copy of the
  missing side), screened from OpenAlex alone for shared authors, co-authorship, same title, same institution.
  Built by `affiliation_hunt/unobtainable_{fetch,screen,coauthors}.py` (README there).
- `data/unobtainable_western_2026-10-30.csv`: 85,032 rows, copying papers with a Western academic in that pool;
  `gi_unobtainable_sort.py` turns it into the ranked hand-download worklist. **UNOBTAINABLE_WORKLIST.md** is the
  how-to: the sort, the author check (is that Western academic really on the paper?), the score, downloading,
  `gi_manual_import.py`.
- `data/top7_unobtained_scored_2026-12-10.csv` (.xlsx beside it): 12,349 big-7 pairs we don't hold, scored.
- Outside the scored pool: tier 4 (104,948 pairs, index evidence only), tier 5 (152,049, partner unidentified) and
  424,151 pairs with neither document identified (HOW_LEADS_ARE_FLAGGED.md, NEXT_STEPS.md item 5). Not worked yet.

## What has already been tried (don't repeat it)

- Open-access retrieval (Unpaywall/OpenAlex locations, landing-page `citation_pdf_url`), Europe PMC, and the
  Wayback Machine (`gi_rescue_pdfs.py --archives-only`) on the attempted pairs: what failed is the unobtainable pool.
- OpenAlex's cached PDFs (OPENALEX_FULLTEXT.md): every Western/big-7 list pair, every p >= 0.1 pool pair with DOIs
  on both sides, and the no-DOI pairs whose titles resolved. Output CSVs `data/openalex_content*.csv`. A pair that
  is listed there but has a no-DOI side was usually *not* checkable (it went to the `_unknown_` file).
- Title -> DOI for 48,680 no-DOI pool papers: `data/gi_meta.sqlite3 meta_alt` (`resolved_doi`, `resolved_score`
  (use >= 0.95), `resolved_openalex_id`, `resolved_pdf`). 4,959 got a DOI. The pool file's DOI columns predate this,
  so join `meta_alt` before counting no-DOI sides.
- Hand downloads by the user for the Western worklist (`data/unobtainable_downloads/`).
- What remains for most missing papers is paywalled: library access or the user's browser.

## Institution data

- `oa_authorships` (one row per author per DOI: `institutions` JSON with name and country as printed, `raw`,
  `raw_university`), `oa_authors` (last known institutions, affiliation history), `oa_institutions`,
  `orcid_records` / `orcid_employments`, `author_checks` (by-hand or agent checks: `now_at`, confirmed/moved/
  not theirs), `pair_affiliation`. `gi_affiliations.py show GI-N` prints a case's rank and places; `gi_metadata.py show DOI|PAIR_ID|GI-N`
  prints everything cached per paper and author.
- **Coverage** (`gi_affiliations.py coverage`, 2026-10-28): the later paper of the scored leads has a university for
  67%: 54% on the OpenAlex byline, 2% only in a raw affiliation string, 10.5% only as a last known institution;
  27% have no OpenAlex record (mostly no-DOI documents). Either side: 75%. No-DOI sides have no byline data at
  all unless `gi_affiliations.py titles` matched them (`oa_title_matches`).
- **ORCID is incomplete**: the 2026-12-24 `gi_metadata.py fetch` was rate-limited by ORCID after ~24k of ~120k
  records. Rerun with `--workers 2`, reviewed pairs first (NEXT_STEPS.md, "metadata for every likely case").
  The contact address comes from `$GI_CONTACT_EMAIL`.
- `gi_case_index.py` (docstring has the usage) indexes every pair that could be a case by university and field, with
  tier 5 = no full text: `build`, then `find --university X [--country US] [--tiers 5]` or
  `top universities --tiers 5`. Rebuild it after the ORCID rerun.
- Name-matched "current affiliation" is mostly OpenAlex merging people with common names (affiliation_hunt/README.md):
  use the byline, or a verified author check, before calling a pair Western.

## The triage tool: `gi_missing_triage.py` (2026-12-26)

Code plus a sub-agent per pair, for "is this missing paper worth getting by hand" (docstring has the details):
`select` (the p >= 0.1 pool minus excluded / shared-author / retracted / measured / both-held pairs; Western
level from the byline or a verified check, US first; one-held before neither-held; known order; near-identical
titles, surveys and a surname match between the sides ranked down) -> `evidence` (per pair a packet: both
papers' metadata, abstracts, and for a held paper where the index's shared 5-grams fall in its text, lemmatized
the index's way) -> `review` (`claude -p`, Sonnet, subscription only: real prose? metadata sensible? survey?
Western author really on the paper? shared author? get yes/maybe/no) -> `worklist` (.csv/.xlsx in the
UNOBTAINABLE_WORKLIST.md format). Data in data/missing_triage/.

First run, 2026-12-26: 49,466 candidates; Western byline or verified and no surname match: 647 one-held (198 US),
6,113 neither-held (2,891 US). The agent costs about $0.21 API-equivalent a pair (Sonnet, ~12 s). Tested on 3
pairs: it rejected a scatter of generic phrases and caught a shared author the code had missed.

## A sensible order of work

1. The 30 both-held-unmeasured pairs, then the 3,076 one-held pairs at p >= 0.1 with DOIs on both sides (one
   download each completes them), Western copying side first, then big-7, then by probability.
2. Rerun the ORCID fetch and rebuild `gi_case_index.py`; recount Western pairs among the neither-held ones.
3. For neither-held pairs, rank by Western byline (or verified current institution), big-7, then probability;
   skip pairs whose missing sides were all tried by every route above.
4. Hand the ranked list to the user as a `.xlsx` with clickable DOI links in the UNOBTAINABLE_WORKLIST.md format,
   so their downloads go straight through `gi_manual_import.py`.
5. Anything that then has both PDFs: OPENALEX_FULLTEXT.md steps 3-5 (measure, quick AI review, prep, publish).
