# General Index pilot: state and next steps

Handoff for the next session, written 2026-10-06 ~05:30 after the overnight run. The full record
(every measurement, each filter rule and why it exists, dead ends) is in `PILOT_FINDINGS.md`; this
file is the short version.

## In progress: metadata for every likely case, and cases by university / field (2026-12-24)

`gi_metadata.py fetch --dois-file data/metadata_dois/all.txt` (log data/meta_fetch.log, started 09:17) fills the
OpenAlex / Crossref / Europe PMC / ORCID gaps for the AI-confirmed, AI-unsure and human-copying pairs plus the
unobtainable (no open access) pool: 107,546 DOIs, ~100k ORCID records. Resumable (nothing is refetched).
`gi_metadata.py` now takes its contact address from `$GI_CONTACT_EMAIL` (no address in the file) and lists of DOIs
with `--dois-file`.

When it finishes: `gi_case_index.py build` (~3 min) -> data/case_index.sqlite3, then e.g.
`gi_case_index.py find --university stanford --tiers 1 2`, `find --field psychiatry`,
`top universities --tiers 1 2 --country US`, `top fields`. Ranking: your problem verdict, AI problem (by
severity), measured-but-unreviewed, unsure, then no-full-text pairs by model score. A test build on the partial
data (2026-12-24 09:35) had 1,912 tier 1-2 pairs and answered queries in under a second. Rebuild after new
reviews or fetches.

**Unreported cases at US (or any) institutions** -- the standing query, from general_index/ with
`../.venv/bin/python3`:

    gi_case_index.py build                       # first, if reviews/fetches/sends changed (~3 min)
    gi_case_index.py find --country US --tiers 1 2 --byline-or-now --unreported --limit 1000 \
        --csv data/case_index_reports/us_unreported_YYYY-MM-DD.csv

- `--tiers 1 2`: you said problem (1) or the AI did and you haven't decided (2). `--tiers 2` = AI-only.
- `--byline-or-now`: the US place is printed on the copying paper's byline, or is where an author is now
  (current ORCID job, OpenAlex last-known institution, an author check). Without it past stays count too.
- `--unreported`: drops cases with a 'reported' date in the site's cases.json or a send / noted audience in
  case_reports (`gi_reports.py` sync -- run it first if you've sent mail since).
- ORCID/OpenAlex links our author checks judged to be someone else are left out (`--include-disowned` keeps
  them). OpenAlex "now" can still be a merged namesake: check the source column before writing to anyone.
- Other countries: `--country GB CA AU ...`; one university: `--university harvard`; counts per university:
  `top universities --country US --tiers 1 2 --byline-or-now --unreported`.

2026-12-26 (after the reviewed-pairs ORCID rerun, 99% of their ORCIDs have a full record): 1,912 tier 1-2
cases, 119 reported. Unreported with a US tie: 98 (37 yours, 61 AI-only; 77 on the byline, 38 current ORCID
job, 81 OpenAlex now; 37 have no GI page). data/case_index_reports/us_unreported_tier1-2_2026-12-26.csv,
us_ai_only_tier2_2026-12-26.csv; per-institution counts us_institutions_tier1-2.csv.

Web check of the 61 AI-only US cases (2026-12-26, `gi_web_author_check.py run CSV`, then `load` into author_checks
as checked_by 'web', then `gi_case_index.py build`; $22): 28 have an author at a US institution now. 20 of those 28
are shared-author pairs (text recycling / duplicate publication, no GI page) -- the user said leave them out;
add `--type cross` to `find` to skip self-reuse. Of the 8 with pages, GI-48 and GI-1335 are already retracted;
GI-1299, 1322, 1353, 224, 42, 600 are prepped for review. Results:
data/case_index_reports/us_ai_only_web_checks_2026-12-26.csv.

State 13:45: everything but ORCID fetched (33 Crossref batches failed: rerun). ORCID rate-limited us (429) from
~11:55 after ~24k records at 6 workers; 30k of 120k done, 5,192 gave up. Rerun with `--workers 2`, reviewed pairs
first (`--dois-file data/metadata_dois/reviewed.txt`, 3,966 DOIs, regenerated 13:45), then all.txt. Index built
13:45 on that data (data/case_index.sqlite3); rebuild after the ORCID rerun.

## Done: DOIs for the no-DOI pool papers (2026-12-22 to 24)

Finished; results and the whole OpenAlex full-text procedure are in OPENALEX_FULLTEXT.md. The notes below are
the plan as it was run.

37,641 of the 44,235 pool pairs scoring 0.1+ have a side known only by an extracted title (48,680 papers,
`data/nodoi_pool_dkeys_2026-12-21.json`). `gi_resolve_titles.py` resolves them into gi_meta.sqlite3 meta_alt:
Crossref did the first 14,900 (6.5% resolved, ~4s a search, rate-limits past 2 at a time); `--source openalex`
does the rest ($0.001 a search, ~400 a minute, ~14% resolved), also storing `resolved_pdf` and
`resolved_openalex_id`. Plan once it finishes:
1. Running (queued after the OpenAlex pass, 2026-12-22): `gi_resolve_titles_fallback.py` tries every title
   OpenAlex gave no DOI for on Crossref, Europe PMC, DataCite and (only for works OpenAlex holds without a DOI,
   which go first) Semantic Scholar, keeping only DOIs that resolve at doi.org: Semantic Scholar gave
   10.14708/cm.v51i2.5318 for "The hat problem on a union of disjoint graphs", which doi.org and Crossref don't
   know. DBLP is out: its API now answers scripts with a bot check. Marks `fallback_checked`.
2. Those with `resolved_pdf = 1` don't need a DOI to be fetched: OpenAlex serves the PDF by work ID, and
   gi_manual_import.py matches a PDF by its page-1 title. Worth running even if no DOI turns up.
3. Re-pair: pairs with a DOI (or a PDF) on both sides go through the OpenAlex availability check, then the
   batch-4 steps (download, import/measure, quick AI review).
4. Generic titles ("The Great Gatsby", "Reviews and Notices of Books") match the wrong work at 1.0; the import's
   page-1 title check catches them, but count them before quoting a resolution rate.

## In progress: score every lead without the PDFs (2026-12-10)

Goal (the user): publish potential cases worth someone looking into even where the articles are paywalled.
`gi_lead_score.py` is now a calibrated probability by publisher group and metadata source (its docstring has
the measurements; top-7 pairs are ~3% hits, so a top-7 score of 0.3 is a rough figure). `gi_score_pool.py`
runs it over the pool: `select` (tiers 2/4, GI share >= --min-pct, no full-text verdict) -> `works` (OpenAlex
records, $0.94 for the 40% pool, $3 for every lead at 15%) -> `abstracts [--fill]` -> `score` -> `oa`. Files
in data/score_pool/. Started on the 40% pool (~570k pairs) on 2026-12-10.

Before publishing: (1) run full-text retrieval first on `oa_pairs_40.txt` (both papers open access) with
`gi_verify.py select --pairs` + gi_verify.sh; a measured overlap beats a prediction. (2) Shared-author pairs
(OpenAlex bylines) are excluded, never scored: the model has not seen one. (3) Publish as "text overlap
measured by the index, not verified", without author names until both papers are read.

Done 2026-12-11: 40% pool scored (512,861 leads, ~19k expected medium/high cases, 80% of them outside top-7/major
publishers). Full-text run `pool40_p03` (961 likeliest both-OA pairs; 335 had already failed retrieval, 626 tried):
both PDFs for only 175; 135 real overlap (74% / 80% / 86% at p 0.3-0.4 / 0.4-0.5 / 0.5+). 122 pages written for
review (13 skipped as byline overlap, several of them misparsed bylines). Published `gi_leads_page.py` ->
example_output/general_index/leads.html + leads.csv (3,973 pairs at p >= 0.5, unread; 2,672 marked 'authors
checked: no'; same-work pairs dropped), linked from the GI index and front page. AI reviews of the 135 ($10.52):
113 cross-author/data copying. Published `gi_ai_leads_page.py` -> agent_reviewed_leads.html + agent_reviewed/GI-NN.html
(711 pairs the agent called cross-author or data copying, no human review yet; text pages, ~44 MB). Re-run both
page scripts after reviewing: reviewed pairs drop off. 2026-12-12: both lists split into order-known / order-unknown
(Article A/B, no direction) tables; leads page has an abstracts column and DOIs found by Crossref title match
(gi_resolve_titles.py on the 3,739 no-DOI sides -> gi_meta.sqlite3 meta_alt.resolved_doi; shown at score >= 0.95,
199 found; spot-check 14/15 right at 0.9+). Main-page bullets show each list's count (gi_site_index.leads_counts). NB gi_write_pages.py's default out_dir is the old
fulltext_pages_s0123; the review CLI reads data/fulltext_pages_s16 (pass it, with --sample-rate 8). Next: review the 122; once
reviewed, compare their verdicts with the scores (first out-of-sample calibration check).

The top-7 sheet the user asked for: data/top7_unobtained_scored_2026-12-10.xlsx (publisher, journal, subject,
probability, hubs left out); it covers all top-7 unobtained pairs at any GI share, so scores_40.tsv is a subset.

## Done: funder-reporting check (2026-12-05)

`gi_grants.py` + agent verification of the 46 flagged cases with Western agency funders: none reportable to a funder
now (GI-941/SNSF a maybe), mostly because ORI's 6-year limit has passed. Six `copying` reviews are the same authors
(byline flag wrong). Full write-up: `FUNDER_REPORTING.md`.

## In progress: settle every case for a "cases to investigate" list (2026-11-16)

Goal (the user): every case checked by an agent for (1) real plagiarism vs false positive and (2) Western or not,
then published as "cases to investigate". `gi_case_status.py` writes data/case_status.csv: one row per case, with
verdict (real / false positive / unsettled), who decided it (you > the case agent's weigh-case recommendation),
level, Western / non-Western / unknown, and notes where you and the agent disagree. On 2026-11-16: 626 real, 155
false positive, 278 unsettled (80 never prepped, 168 prepped before weigh-case existed, 30 you marked unsure).

`data/prep_batch/settle_all_2026-11-16.sh` (started 2026-11-16) waits for continuous_2026-11-07.sh to finish, then
preps the cases still without an agent and runs `gi_prep_batch.py --weigh` (new: weigh-case plus
author_checks.json on an old prep, no contacts; $0.70 on the GI-993 test) on the 167 left, at $12/5h, then rewrites
the CSV. Log: data/prep_batch/run_2026-11-16_settle_all.out. Not covered: the 30 you marked unsure.

## Done: one source of truth for who is Western (2026-11-08)

`author_checks` in gi.sqlite3 holds what a case check established about a copying paper's authors (merge,
move, byline outside the West, ...), on top of the OpenAlex/ORCID cache. `gi_affiliations.western_universities()`
is the one rule, applied by `doi_scores()`, so the review tool's `--western-only` and order, the paper-mill
rule and `gi_western_csv.py` all agree: `gi_review_cli.py --western-only --ai-decision problem --ai-type
cross-author,data` shows exactly the cases list's cases, in its order. The case agent writes
`data/dupe_publisher/GI-NN/author_checks.json` (prep step 3 in gi-cases.md); the agent's rows mirror those
files (synced when the review tool or the CSV starts, or `gi_affiliations.py checks`). Your own:
`gi_affiliations.py check GI-NN "Author" VERDICT ...`, which win over the agent's. The old
data/western_author_checks.json was written out as 117 case files and removed; "looked at" is now a review
flag (`gi_review_cli.py --looked-at GI-NN`; GI-921 moved over, western_cases_looked_at.txt removed).

## Done: emails to the later authors' current institutions (2026-10-26 to 2026-10-28)

Institution emails now go to both the institution on the copying article's byline and each later author's
current institution where it differs (the gi-cases agent's Contacts section; `"current": true` entries in
contacts.json, only on evidence tied to that person). An institution with no integrity-office address gets a
fallback address, and its email asks to be forwarded (gi_contact.integrity_office()). Medium cases email the
institutions only when more than 20% of the later article is shared (gi_report_case.MEDIUM_INSTITUTION_PCT; 50%+
until 2026-11-09); high
cases email everyone. Subjects read "Research integrity concern: a paper you published / a paper by someone
associated with your institution". The 71 older cases were backfilled with gi_backfill_current.py, and on
2026-10-28 the user reported every draft sent; each case's notes.md `## Sent` lists them. For later cases
this happens during normal prep; `gi_backfill_current.py --review` rebuilds the checking list and the
links page if they're needed again.

Reported cases are queryable in gi.sqlite3 (`gi_reports.py`, 2026-11-01): `report_sends` (one row per case per
email, read from Gmail's Sent Mail as Thunderbird keeps it on disk: date, audience from the subject, To/Cc/Bcc),
`case_reports` and view `case_report_status` (with cases.json's reported date and your review). Every run
rebuilds them (~7 s). `gi_reports.py status` lists where Gmail, cases.json and notes.md disagree. The
2026-10-28 note "the user reports every draft sent" was wrong for most of the 71 cases it was written into
(no publisher email went out for 48 of them); `gi_reports.py fix-notes` replaced it in each notes.md with what
Gmail shows. Sends by web form aren't in Gmail: add a dated line to the case's ## Sent.

## Affiliation coverage: state and how to continue (2026-10-28)

Goal: know which leads' papers have a university behind them. `../.venv/bin/python3 gi_affiliations.py coverage`
(offline, ~6 min) prints the current table. As of 2026-10-28 the later (ranked) paper of the 1.85M scored leads
has a university for 67.0%: 54.1% on its OpenAlex byline, 2.4% only in a raw affiliation string, 10.5% only as an
author's last known institution; 26.8% have no OpenAlex record at all. Either side of the pair: 74.6%. Write-up
and spot-checks: PILOT_FINDINGS.md, after the gi_resolve_titles note. Everything is in data/gi.sqlite3.

What was done, all in gi_affiliations.py (its docstring has the details):
- `raw-strings`: oa_authorships.raw_university, a raw affiliation string naming a university where OpenAlex
  matched no education institution. Offline; already run on every row, and filled automatically for new rows.
  Rerun with `--all` only after changing UNIVERSITY_NAME. It is where the paper was written, so the rank ignores it.
- `titles`: no-DOI ('gi:') later papers looked up by OpenAlex title search; a hit is accepted only with a shared
  author surname and a close title, and stored under the gi: key so ranking reads it like a DOI. 160,481 searched
  (best-ranked first), 36,407 matched, their 92,014 leads rescored. ~141K lower-ranked papers are unsearched.
  Every search, matched or not, is in oa_title_matches and is never repeated; log in data/affiliations_titles.log.

**Cost -- read before any OpenAlex run.** A title search is 10 credits, $0.001; a filter call (DOIs, authors) is
1 credit. The free 10,000 credits a day are 1,000 searches, which is `titles`' default --max-calls, so nothing paid
happens unless asked for. The prepaid balance was $8.57 on 2026-10-28 (header X-RateLimit-Prepaid-Remaining-USD on
any response). Before proposing a paid run, make one call, read X-RateLimit-Cost-USD, and quote calls x cost; get
the user's OK on the dollar figure. The first run here was quoted at $30 from filter-call pricing and cost ~$155.

To continue:
- More titles: `gi_affiliations.py titles --max-calls N` resumes where it stopped (N searches, $N/1000). The rest
  would be ~$141 for roughly 2 more points of coverage, at ~20-25% matched. A 429 or 5xx burst stops it; rerun.
- If a run stops before its rescore finishes: `gi_affiliations.py titles --limit 0` searches nothing and rescores
  every match so far (author lookups are filter calls, cheap).
- Not tried yet, each a possible next step: Crossref title search for the titles OpenAlex missed (catches titles
  wrapped in extraction junk; ~10 more of 100 in the spot-check; free); Crossref's affiliation field for later
  papers that have a DOI but no OpenAlex institution; showing raw_university in `gi_affiliations.py show`.

## Rules carried over from the user

- **Do not start any more n-gram slice downloads** until the user says so. Slices 0-3 are the working
  set. (Metadata/keyword downloads serving slices 0-3 are fine.)
- **OpenAlex API key** is in `~/.config/dupefinder/openalex_api_key` (outside the repo, mode 600),
  exported as `OPENALEX_API_KEY` by `~/.bashrc`. Never copy it into the repo, a command line, a log or
  a commit. Free budget $1/day (10,000 filter calls, resets midnight UTC); the account also holds a
  prepaid balance (~$81) drawn only past the free $1. Keep a day's runs under the free budget, and ask
  before any bulk *search* calls ($1 per 1,000).
- **Contact email** for Crossref/Unpaywall/OpenAlex in this pilot: arthur.j.johnston@gmail.com
  (approved by the user).
- **Files under `general_index/data/` name authors in unverified suspicions.** Same rule as
  `private/`: never copy them anywhere committed. `general_index/` as a whole is gitignored by the
  root `/*/` rule; nothing in it is committed. To commit the scripts later, add `!/general_index/`
  and `/general_index/data/` to `.gitignore` (it has the user's uncommitted edits; ask first).

## Where things stand (slices 0-3)

| | |
|---|---|
| Documents with 5-gram data | 26,268,878 (about 1/4 of the index's 107M) |
| ...with a DOI | 20,028,283 (76%): 17.8M slice metadata + 2.2M 2022 update |
| ...title only / nothing | 3,728,901 (14%) / 2,511,694 (10%) |
| Candidate pairs (>= 10 shared samples) | 6,734,753 |
| Cross-author leads at >= 15% (tiers 1-5) | 259,080, mostly unverified and noisy |
| Tier 1 (a Retraction Watch plagiarism retraction on one side) | 124 |
| Tier 2 (both abstracts share a 20+ word verbatim run) | 1,823 |
| Tier 1-2 pairs with both PDFs retrievable | 85 (456 of 3,367 papers downloaded; most are paywalled) |
| **...real shared text in the full text** | **68 distinct pairs** (+ 5 wrong-PDF, 6 no real overlap) |
| **...of which no author overlap in either PDF's opening text** | **44 distinct pairs** |
| Retraction Watch recall | 80 of 697 known plagiarism papers in slices 0-3 (~45% of cases whose source is in the index at all; crude) |

(Earlier messages said 74 and 47. Those counted a few pairs twice: the index holds some PDFs twice
under one DOI, so one DOI pair appears as two document pairs. 68 and 44 are distinct DOI pairs.)

**Review status:** 1 of the 44 reviewed so far. GI-01 is the same paper (AIRCC conference and journal
versions; the journal record's "title" is the journal name), so its page is removed and it is
recorded in the `reviews` table. **43 left, none read by hand.** They are leads, not cases.

## Known data caveat: dates from the 2022 update are PDF dates

A 2022-update (meta_alt) pub_date is the PDF's download/creation date, not the publication date: a 2006
PLoS Medicine paper came through as 2017-10-14. **277 of the 456 papers in the slice 0-3 verification
library had a wrong year** (corrected from OpenAlex on 2026-10-06). gi_report.py now prefers the
publisher record for any DOI the slice metadata also has, and leaves a 2022-update date blank
otherwise. Anything computed before that (earlier/later direction in old leads files) may be wrong.

## The workflow: one database, a table per step (since 2026-10-06)

Everything after streaming lives in **`data/gi.sqlite3`** (~12 GB for slices 0-3). Each script reads
the previous step's table and rebuilds only its own; `reviews` is never rebuilt.

| step | script | reads | writes |
|---|---|---|---|
| 1 stream + sample a slice | `gi_sample_5grams.py` | the archive.org zip | `slice*/part_XX.bin` + `docs.tsv` (files: ~1B rows/slice, read sequentially) |
| 1b metadata | `gi_db.py import-documents` | `slice*/docs.tsv`, `gi_meta.sqlite3` (meta + meta_alt) | `documents` (26,268,878), `update_dois` |
| 2 count pairs | `gi_blocks.py run / common / clusters / finalize` (see "Step 2 at 16 shards") | `slice*/part_XX.bin` | `pairs` (6,734,753 for 0-3 at 1-in-4, cap 20; + `shared_common`), `pair_blocks`, `common_phrases`, `phrase_clusters`, `phrase_cluster_summary` |
| 3a metadata join + filters | `gi_report.py` | `pairs`, `documents`, `reviews` | `leads` (reason, authors, band; one row per pair, 6,734,753) |
| 3b abstracts | `gi_abstract_check.py --email ...` | `leads`, `abstracts` cache | `abstracts` (per DOI), `abstract_checks` (17,293 pairs) |
| 3c ranking | `gi_rank_leads.py` | `leads`, `pairs`, `abstract_checks`, `retraction_watch` | `leads` tier/shape/lead_rank/primary_pair |
| 4 full text | `gi_verify.sh RUN EMAIL [--tiers 1 2 --limit N]` (= `gi_verify.py select` -> retrieve -> `gi_verify.py paths` -> extract -> embed -> `gi_verify.py measure`) | `lead_details`, `fulltext` | `fulltext`, `local_pdfs` |

PDFs (from run leads12_s16a, 2026-10-09) go to the external drive, `/mnt/papers/general_index/<run>/`
(`udisksctl mount -b /dev/sda1` if it isn't mounted; `PDF_ROOT=...` to put them elsewhere). Every
downloaded PDF's path is in `local_pdfs`, keyed by the index's document key (dkey), so a document with
no DOI has one too; `select` now includes no-DOI sides that have a title (retrieved by title through
Crossref), and `measure` finds each side's paper through `local_pdfs`. The 4-shard run's 456 PDFs are
backfilled there (they stay in data/verify_leads12_s0123/papers).
| 4b pages | `gi_write_pages.py [OUT_DIR]` | `fulltext`, `leads`, `pairs`, `reviews` | HTML pages, `fulltext.page`, `_index.tsv` |
| 5 your review | by hand: `insert into reviews (doi_a, doi_b, pair_lo, pair_hi, verdict, note, reviewed_at) ...` | | **`reviews`** (editable) |
| 6 Retraction Watch | `gi_db.py import-rw`, `gi_recall.py [--list]` | `../retraction_watch.csv`, `leads` | `retraction_watch`, view `rw_recall` |

`run_gi.sh [SHARDS] [RATE] [CAP] [DB]` (defaults `0-15 8 100 gi.sqlite3`) chains steps 2-3 and the recall
check. Full text (step 4) is run deliberately, on a chosen batch.

## Step 2 at 16 shards (gi_blocks.py, 2026-10-06)

`gi_pairs.py` paired all shards in one run: RAM and spill grow with the square of the corpus, so 16
shards don't fit. `gi_blocks.py` replaces it (gi_pairs.py is kept, unused):

- **Shard-pair blocks**: one combination of shards at a time (i <= j; 136 for 16), each reading only its
  two shards. A pair belongs to exactly one block, so the threshold is exact per block. Results go to
  `blocks_r{rate}_c{cap}[_m{min}]/pairs/block_i_j.npz` and `pair_blocks` (what's done, timings).
  Resumable and incremental: a shard still streaming is skipped, and the next `run` adds only the new
  blocks. Blocks made under an older frequency pass (a different shard set) are redone.
- **Global frequency pass** first: per hash partition, how many documents each sampled 5-gram is in,
  across every shard in the run, so a group-size rule means the same in every block.
- **Nothing is thrown away for being common** (the user's rule): phrases in 2..100 documents (was 20)
  are expanded into pairs; phrases in more than 100 go to the common-phrase store
  (`common/part_XX_*.npy`: hash, count, document list up to 1000 documents, a 100-document sample above),
  summarised in `common_phrases`. `common` adds `shared_common` per pair; `clusters` finds template
  families (common phrases whose document sets are >= 80% the same, MinHash-proposed, exactly checked)
  -> `phrase_clusters` / `phrase_cluster_summary`. Both stream one partition at a time.
- **Numpy document tables** (`docs_dkey.npy`, `docs_sampled.npy` per shard) instead of Python dicts.
- **Thresholds follow the sampling rate**: min shared samples 10 at 1-in-4, 5 at 1-in-8; `gi_report.py
  --min-samples` 50 at 1-in-4, 25 at 1-in-8 (run_gi.sh passes 200/rate). With the 1-in-4 thresholds,
  1-in-8 lost a third of the confirmed pairs (36 of 68) and recall fell to 75.

Measured on shards 0-3 (production `pairs`/`leads` in gi.sqlite3 are still the 1-in-4 / cap 20 run):

| run | pairs | ranked tiers 1/2/3 | RW recall | confirmed pairs ranked | time |
|---|---|---|---|---|---|
| 1-in-4, cap 20 (= old gi_pairs, **identical**: 6,734,753 pairs, same counts) | 6.73M | 110 / 1,639 / 129 | 80 / 697 | 65 / 68 | 4.0 h before the sort fix |
| 1-in-4, cap 100 | 10.22M | 137 / 1,656 / 205 | 92 (none of the 80 lost) | 65 / 68 | 49 min |
| 1-in-8, cap 100, thresholds 5 / 25 | 11.37M | 146 / 1,548 / 222 | 94 (18 gained, 4 lost vs cap 20) | 61 / 68 | 22 min |

Tier 2 for the new pairs is understated: the abstract check wasn't rerun on them (OpenAlex). The 4
Retraction Watch papers lost at 1-in-8 each sit on a threshold (a 14.3% share against the 15% floor,
24 samples against 25, a partner pair that no longer pairs): sampling noise, net +14. Experiment DBs:
`data/gi_exp_r4c100.sqlite3`, `data/gi_exp_r8c100m5.sqlite3` (slim copies: pairs/leads + small tables).

Cost per block, 1-in-8: self 3 min, cross 6.5 min, ~1 GB RAM, spill <= 4.6 GB (deleted after). The
frequency pass merges every shard per partition (~2.6 GB per worker at 4 shards, ~10.5 GB at 16, so it
runs 1 worker there, ~50 min). **All 16 shards: ~5 h of blocks (136 blocks, 3 workers)**, plus
`common`/`clusters`/`finalize`. Step 3 is parallel now (2026-10-06): `gi_report.py` splits pair_id
ranges across `--workers` processes (default cores - 4), 33 min -> 4 min 40 s on shards 0-3 with
identical output, so ~150M pairs should take ~1.5 h. `gi_rank_leads.py` takes ~30 s at 4 shards.

**Disk** for 16 shards at 1-in-8: samples ~6.4 GB per shard (~103 GB), blocks' spill ~14 GB at a time,
plus pairs/leads in gi.sqlite3. The 1-in-4 originals of shards 0-3 (`slice0..3`, ~52 GB) are now
redundant with `slice0_s8..slice3_s8` but kept until the user agrees to delete them; without that the
remaining downloads leave almost no free space.

**Views:** `lead_details` (leads + pairs + both documents' metadata), `to_review` (real overlap, no
byline overlap, no review yet, most overlap first: 43 rows now), `rw_recall`.

**Keys:** `pairs`/`leads` are per *document* pair (`pair_id`); the index holds some PDFs twice, so one
DOI pair can be several. DOI-level tables (`abstract_checks`, `fulltext`, `reviews`) carry `pair_lo`,
`pair_hi` = the two lowercased DOIs sorted. Count DOI pairs with `leads.primary_pair = 1`.

**Reviewing:** a `reviews` row with verdict `same paper` makes `gi_report.py` give that pair reason
`same work (reviewed)`; any review takes the pair out of `to_review`. Verdict vocabulary: `same paper`,
`copying`, `not copying`, `legitimate reuse`, `unsure`. Example:

```sql
insert into reviews (doi_a, doi_b, pair_lo, pair_hi, verdict, note, reviewed_at)
values ('10.x/a', '10.y/b', min(lower('10.x/a'), lower('10.y/b')), max(lower('10.x/a'), lower('10.y/b')),
        'copying', 'methods and results copied verbatim; bylines checked on both PDFs', date('now'));

select title_a, year_a, title_b, year_b, ft_pct_a, ft_pct_b, ft_matched_words   -- what's left to review
from to_review join lead_details l using (pair_lo, pair_hi) where l.primary_pair = 1;
```

The old TSVs (`report_s0123_alt.tsv`, `leads_ranked_s0123_alt.tsv`, `*.abstracts.tsv`, ...) are kept;
`gi_report.py --tsv` / `gi_rank_leads.py --tsv` still write that format. `reviewed_pairs.tsv` and
`gi_results.sqlite3` are retired (imported into gi.sqlite3; `gi_results_db.py`, which pointed here, removed 2026-10-22).

## Step 4.5: agent review (before the human)

`gi_agent_review.py` reads every full-text pair with real shared text that has no human verdict yet,
builds an evidence packet (metadata, both papers' opening text with the bylines, full-text and index
overlap figures, the 6 longest shared passages) and asks Claude (Opus 5.5, effort high, structured
output) for a triage verdict: likely_copying / same_authors_or_group / legitimate_reuse /
shared_third_source / artifact / unsure, plus confidence, which paper looks earlier, reasons, red
flags, and checks for the human. Results go to `agent_reviews`, keyed by prompt version.
**It never writes `reviews`**; `to_review_agent` shows pairs still awaiting a human with the agent's
latest verdict beside them, and a pair leaves it as soon as a human reviews it.

Follows REVIEWING.md: verdicts carry their REVIEWING.md agent equivalent (agent_decided_*), bylines
are read from page 1 of both actual PDFs (pdftotext) with every name compared, each title checked
against its own content, the 60 words before each shared passage shown for the third-party-quotation
check, each passage run through classify_dupes.classify_text, later-cites-earlier checked, and new
boilerplate shapes reported (not added) in possible_new_text_patterns. The non-optional steps are
enforced: a likely_copying verdict that skipped or failed one is stored as unsure, with the reason in
precondition_failures and the model's own answer in raw_verdict. Prompt version v2.

Needs an Anthropic credential: ANTHROPIC_API_KEY, `ant auth login`, or a key in
`~/.config/dupefinder/anthropic_api_key` (mode 600, outside the repo). `--dry-run` builds packets
and estimates cost with no billable call (67 pending pairs: about $5-6 in all with the v2 packets); `--max-cost` (default
$10) stops a run; `--show-packet` prints what the model sees. The SDK (`anthropic` 1.11) is installed
in .venv but not listed in requirements.txt.

## Where the 44 are

**Start at `data/fulltext_pages_s0123/index.html`**: every page ranked by the averaged overlap score
((ft_pct_a + ft_pct_b) / 2), with the type/severity/AI/human decisions from `results`; reviewed
same-paper pairs (GI-01) are listed separately without a page. Each page's evidence block now starts
with relative links to the local PDFs of both papers (the verification library's copies), so both
work opened from disk. Regenerate with `gi_write_pages.py` (`--no-db-writes` for a read-only run,
`--index-only` for just the index).

- **`to_review` view in `data/gi.sqlite3`** — the 43 still unreviewed (GI-01 is reviewed: same
  paper), with full-text % per side, matched words, longest run, page file. `fulltext` holds all 74
  measured pairs, `lead_details` the index evidence for any of them.
- `data/fulltext_pages_s0123/` — **one neutral HTML comparison page per pair** (GI-02 ... GI-47; the
  three duplicates GI-05, GI-14, GI-22 and the reviewed same-paper GI-01 removed), made by
  `gi_write_pages.py` from the database: `write_dupe_reports_html.py --paper-ids A,B --neutral
  --shingle-size 10 --x-drop 3` plus an "Overlap evidence" block (full text, then the index's
  evidence). Years are OpenAlex's, corrected. `_index.tsv` lists them. Not published: they name
  people over unverified suspicions.
- `data/leads_s0123_fulltext_report.txt` — rank_paper_pairs text report with a
  `compare_two_papers.py` rerun command per pair (library: `data/verify_leads12_s0123/library.sqlite3`).

## Queued full-text batches (2026-10-10)

The user doesn't want pairs where one paper is already retracted (tiers 1 and 3), except as test sets.
Three chained scripts, each waiting for the one before:

1. `run_qwen_eval_after_batch.sh`: the 56-pair local-model evaluation on Qwen3-30B, compared with Opus
   (`data/compare_qwen_vs_opus.tsv`). gpt-oss-20b's result: decision agrees 40/56, but it called 11 pairs
   "cross-author copying" that Opus didn't call a problem.
2. `run_next_batch_after_qwen.sh` (run `leads12_s16c`): every remaining tier 1-2 lead by rank. Tier 1
   is exhausted, so this is the 12,356 tier-2 pairs.
3. `run_tier45_sample_after_batch.sh`: random samples, stratified by the larger side's index overlap
   (`gi_verify.py select --per-band N --strat-tiers T --min-band B`):
   - `strat4_s16`: tier 4, 1,000 per band (15-30/30-50/50-70/70-90/90+), 5,000 pairs. Tier 4 holds
     1.87M DOI pairs: 1.56M with no abstract to check, 308k whose abstracts share no 20-word run.
   - `strat5_s16`: tier 5's "near-identical copy" kind (35k pairs, all at 70%+), 300 per band, 600
     pairs. Expected to be mostly the index holding one PDF twice; this measures it. The other kind (1.93M
     pairs) has a side with no metadata at all, so it can't be retrieved.
   - then `gi_check_index_text.py` over both (`data/index_text_check_tier45.tsv`): in the last random
     batch (strat_s16a) 12 of 16 measured 50%+ pairs were the index's wrong-DOI error, not overlap.

What to expect from strat_s16a's rates: about 4% of selected pairs end with both PDFs, so ~200 measured
tier-4 pairs, ~40 per band. Its yield by band (all tiers but 1 and 3): 50%+ 4 real of 16, 15-50% 6 of
11, 5-15% 2 of 12. Use the result to decide whether ranked tier-4 batches are worth it and from which band.

How a pair becomes a lead (the 5-gram thresholds, the tiers) and the current estimates per tier:
HOW_LEADS_ARE_FLAGGED.md.

## Next steps, in priority order

1. **Review the remaining 43 by hand** (REVIEWING.md). Record every verdict in
   the `reviews` table of `data/gi.sqlite3` (see "The workflow" above); a "same paper" verdict makes
   `gi_report.py` report that pair as "same work (reviewed)" on every rerun, so it isn't proposed
   again, and any verdict takes the pair out of the `to_review` view. Check the bylines on the PDFs themselves (the author
   metadata here comes from the index, which is noisy), that each PDF matches its own title (5 wrong
   PDFs already turned up), and whether the shared text is a common third source (a standard
   protocol, a guideline, a template). Known legitimate families to discard: USGS flood-inundation and
   geologic-map series (templated government reports), review/encyclopedia chapters by a paper's own
   authors under a book DOI. A pair that survives goes into `private/FLAGGED_CASES_INDEX.txt` like any
   other case.
2. **Deduplicate leads by DOI pair** in `gi_rank_leads.py`, and in `gi_report.py`'s output. The
   index's duplicate PDFs (same DOI, two dkeys) inflate every count by a few percent and produced
   duplicate pages.
3. **Get more full text for tier 1-2.** Only 13.5% of their papers downloaded. Things to try:
   OpenAlex OA locations (`query_openalex_batch()`, now affordable with the key) before Unpaywall; the
   landing-page `citation_pdf_url` fallback (`download_with_landing_page_fallback()`, which
   `retrieve_papers.py`'s plain path doesn't use); `rescue_via_europepmc.py` for biomedical papers.
   `list_manual_downloads.py` for the paywalled remainder, if the user wants to fetch any by hand.
   **JSTOR experiment (2026-10-19, `data/jstor_experiment/README.md`):** JSTOR Text Analysis Support
   (Constellate's successor; full-text OCR as JSON for an item-ID list, no n-grams any more) for the
   `10.2307/` sides. Tier 2 has 36 such DOI pairs, none full-text checked; JSTOR alone completes only 6
   (the other side is paywalled elsewhere in 29), so the test request is 7 items. Waiting on the user
   to submit it; then find out what the terms allow quoting on the comparison pages before going larger.
4. **Tier 4 (104,948, index evidence only)** is the biggest unexplored pool. Its top (sorted two-sided
   first) holds real-looking republications among artifacts. Options: an abstract check where
   abstracts exist (already done for all tier 4 pairs with DOIs; the rest lack abstracts), or
   full-text retrieval of a stratified sample to measure its precision before going further.
5. **Tier 5 (152,049, partner unidentified)** and the 424,151 pairs with neither side identified: the
   documents with no metadata at all (10%). Title -> DOI lookup by `gi_resolve_titles.py` (Crossref,
   `retrieve_papers.resolve_doi()`) measured 96% precision / 80% recall on clean titles but **has not
   been run** on the 2022 update's text-extracted titles. Spot-check it on those first. (Keyword ->
   title identification, `gi_identify.py`, failed: about 50% precision at best. Don't reuse it; it and
   `gi_keywords.py` were removed 2026-10-22, see git history.)
6. **Only then decide on more slices.** The user wants slices 0-3 worked through first. Lessons for
   any future streaming: run two or three slices in parallel (one stream is about 10-13 MB/s, two
   together about 24 MB/s); 1-in-8 sampling matches 1-in-4 at half the disk
   (`BUCKETING_IDEAS.md`); add the tortured-phrase lookup to `gi_sample_5grams.py` before streaming
   (todo.md, "Look up commonly known tortured phrases").
7. **Tortured phrases** (todo.md entry): collect the known catalogues. The index's 2-4-gram rows can
   be matched against them while a slice streams.
8. **PubPeer: images of the tables and figures behind a `[data]` finding.** PubPeer refused the GI-235
   comment (text extracts only, one side). Its FAQ wants copy and source "side by side and marked up",
   and tables and figures as screenshots with their captions. Since 2026-10-22 the comment has a
   title/byline image and `gi_pubpeer.PASSAGE_IMAGES` (4) side-by-side passage images
   (`write_dupe_reports_screenshots.py --passage-shots/--title-shot`), so text overlap is covered. Still
   missing: the tables and figures a `[data]` finding is about, which the matcher can't place. Plan: the
   gi-cases agent adds an evidence line under the finding, `- image: earlier p. 3 "Table 1" | later p. 3
   "Table 1"`. Code finds that caption on that page and crops from it to the next large gap or caption,
   writing one side-by-side `GI-NN-data-K.jpg` that the Markdown places under the finding. The agent
   checks the crop, and can give a box in PDF points if the auto-crop is wrong. GI-235 has no `[data]`
   finding, so it can be resubmitted with the new comment as it stands; whether it's accepted shows if
   the passage images were the missing piece.

## How to rerun the pipeline (slices 0-3)

```bash
cd general_index
./run_gi.sh slice0 slice1 slice2 slice3      # pairs (~60 min, 12 GB RAM) -> report (~17 min) -> abstracts -> ranking -> recall
./gi_verify.sh tier12_batch2 arthur.j.johnston@gmail.com --tiers 1 2 --limit 500   # full text for a new batch
./gi_verify.sh tier24_aff_batch arthur.j.johnston@gmail.com --tiers 2 4 --limit 500 --order affiliation   # the same, leads with a DOI and a year on both sides first, then authors still at a US/European university (gi_affiliations.py; picks from the top 5 x --limit, --pool to change)
../.venv/bin/python3 gi_affiliations.py backfill --orcid   # refetch the whole OpenAlex/ORCID records (raw columns: affiliation history, ROR ids, raw affiliation strings, past ORCID jobs) for rows cached before they were kept; resumable, ~52k calls for the 2026-10-18 cache
./run_top30_batch.sh top30_s16   # 2026-10-21: full-text check of the top-30-university shortlist (data/top30_pairs.txt, gitignored: 600 pair_ids with an active top-30 author on the copying side, ranked by a model trained on checked pairs; 509 not yet checked). gi_verify.py select --pairs FILE takes any such list
#   then: 64 of its unchecked pairs need only PDFs a browser can usually get (publisher 403s, landing pages): data/verify_top30_s16/manual_downloads/_pending.md (+ .html, _manifest.json). Save them there, run ../../../.venv/bin/python3 ../../../import_manual_downloads.py in data/verify_top30_s16, then the paths/extract/load-text/measure/pages steps of run_top30_batch.sh (from "cd $W" on)
#   2026-10-21 hand round: 14 pairs downloaded by the user; real top-30-linked copying: GI-809 (#258) and GI-813 (#119, eosinophilic colitis); real copying but name-merged "top-30" authors: GI-810, GI-811; the rest self-reuse/collaborators/no overlap. Every pair on the list with different authors has now been tried (paywalled.txt). Gotcha: PDFs saved from Wiley Online Library (incl. Hindawi) carry a per-page "Downloaded from ... Terms and Conditions" stamp that matches between two such PDFs (GI-812 inflated by it) -- not stripped yet
./run_useu_batch.sh useu_s16   # 2026-10-22: more US/European cases: data/useu_pairs.txt = tier-4 leads whose copying paper prints a US/European university on its own byline (cached OpenAlex authorships, not name matching), no shared author id/surname, no co-authorship between the sides (one free OpenAlex call per pair), best model score first, 3,000. 82,604 such leads exist in all
./run_useu_loop.sh 48   # 2026-10-22: after useu_s16, rounds useu2_s16, useu3_s16, ... for 48 hours or until a round finds no real cross-author overlap (log data/useu_loop.log). Scripts in affiliation_hunt/ (README there), data in data/affiliation_hunt/. Also scoring tier 4's other 823k no-shared-author leads (gi_affiliations.py leads --sets rest4, paid credit, log data/affiliations_rest4.log); the loop rebuilds the list when that finishes
# 2026-10-24: stopped by hand after round 5 (user asked). Real cross-author overlap per round: useu_s16 28, useu2 9, useu3 22 (9,000 pairs), useu4 10, useu5 2 -- pages 814-884. Hand-download list for blocked pairs: affiliation_hunt/useu_manual.py -> data/useu_manual_downloads/ (top 300 of 3,974 completable pairs, all needing one PDF).
# 2026-10-25: ./run_archive_rescue.sh useu_s16 useu2_s16 useu3_s16 useu4_s16 useu5_s16 (log data/archive_rescue.log; counts before in data/archive_rescue_before.txt): gi_rescue_pdfs.py --archives-only gets missing papers from the Wayback Machine (raw snapshot of the failed URL, title checked) and PMC (article page text written into a <name>-pmc.pdf -- the page images for those sides are our rendering, not the publisher PDF). 60-paper pilot: ~15% of all missing sides incl. no_oa. Then measure + pages.
# 2026-10-25: gi_metadata.py fetch (log data/metadata_fetch.log): whole OpenAlex/Crossref/Europe PMC records for the 39,230 DOIs of the useu/top30 runs + every real-overlap pair, OpenAlex author and institution records, and ~78k ORCID records (employments, educations, ...). gi_metadata.py show GI-N | pair_id | DOI prints it per paper and author, and whether either side cites the other.
# 2026-10-27: the unobtainable pool (62,237 attempted pairs whose missing side has no reachable copy) screened from OpenAlex alone: affiliation_hunt/unobtainable_{fetch,screen,coauthors}.py (README there) -> data/unobtainable_openalex_screen.tsv. Before the co-author check: of 11,227 pairs scoring >= 0.3, 2,496 eliminated (same author, incl. name-order variants OpenAlex splits; or a JPT synopsis), 0 of 793 confirmed cross-author cases lost in calibration. 340 high-scoring pairs share a TITLE but not authors: some are whole papers republished under other names (IEEE 2016 vs IJARCCE 2017 'Efficient Digital Baseband Encoder'; INFOCOM 2004 vs IJCES 'Efficient String Matching'), so read those as leads. Co-author check done (22,741 calls, paid credit; log data/unobtainable_coauthors.log): 3,044 of 39,814 survivors have 2+ joint works (621 of them scoring >= 0.3). Final: 3,117 of 11,227 pairs scoring >= 0.3 eliminated (28%), 13,409 of 62,237 overall. The co-author signal is not calibrated against confirmed cases yet (~800 calls would do it).
../.venv/bin/python3 gi_write_pages.py      # pages for full-text-confirmed, unreviewed pairs
# 2026-11-10: hand downloads for the unobtainable list (data/unobtainable_western_2026-10-30.csv; data/unobtainable_western_2026-10-30_by_band_prestige.csv is
#   gi_unobtainable_sort.py's worklist (UNOBTAINABLE_WORKLIST.md): copying papers with 6+ authors left out, ordered by gi_lead_score.py's score, then the copying side's best university (OpenAlex institution h-index); --top30 --min-score 0.5 for the short list;
#   doi/copied_doi first, blank where we hold that PDF -- re-run it after importing). Open the .xlsx beside it: DOIs and still-needed titles are clickable links.
#   Save PDFs under any name in data/unobtainable_downloads/, then:
../.venv/bin/python3 gi_manual_import.py    # match each PDF to a needed paper (DOI, else title near the top of page 1 + an author), import, measure every pair that now has both PDFs (run manual_s16), write their pages. Unmatched files stay put, listed in _unmatched.md. --dry-run to preview
#   Matching measured on 300 held PDFs among the 38,682 needed papers: 253 right, 45 left for you, 2 wrong (a same-author near-identical title; a held PDF that was itself the wrong paper)
```

After changing `gi_filters.py`, rerun from `gi_report.py` (then `gi_rank_leads.py`, `gi_recall.py`) so a
new rule can't quietly hide known cases: recall must stay at 80 of 697 for slices 0-3 unless the change
is meant to move it. Twice in the pilot a rule that looked right hid a known plagiarism pair.

## Scripts (all in general_index/)

| script | does |
|---|---|
| `gi_sample_5grams.py` | streams one n-gram slice zip, keeps a 1-in-N hash sample of 5-grams |
| `gi_blocks.py` | step 2 at scale: shard-pair blocks, global frequency pass, common-phrase store, shared_common, phrase clusters, finalize -> `pairs` |
| `gi_pairs.py` | the old single-run step 2 (superseded by gi_blocks.py; kept) |
| `gi_load_meta.py` / `gi_load_meta_alt.py` | slice metadata / 2022-update metadata into `gi_meta.sqlite3` |
| `gi_filters.py` | why a pair is not worth checking (same work, shared pages, one file twice, ...) |
| `gi_report.py` | metadata + filters + bands per pair -> `leads` |
| `gi_abstract_check.py` | OpenAlex abstracts for both sides, shared-run verdict |
| `gi_rank_leads.py` | tiers 1-5, two-sided before one-sided |
| `gi_verify.sh` / `gi_verify.py` | select -> retrieve -> extract -> embed -> measure, into `fulltext` |
| `gi_unobtainable_sort.py` / `gi_lead_score.py` | the unobtainable list as a scored download worklist (.csv + .xlsx with links); see UNOBTAINABLE_WORKLIST.md |
| (handoff) | which missing papers to get, by institution: pools, rules, data gaps; see MISSING_PAPERS_PRIORITY.md |
| `gi_manual_import.py` | hand-downloaded PDFs (any filename) -> matched to the unobtainable list's needed papers -> run `manual_s16` -> measure -> pages |
| `gi_resolve_titles.py` | title -> DOI via Crossref (not yet run on text-extracted titles) |
| `gi_db.py` | the database: schema, views, `import-documents`, `import-rw`, `migrate` (one-off from the TSV era) |
| `gi_recall.py` | Retraction Watch recall from the `rw_recall` view |
| `gi_write_pages.py` | HTML comparison pages from `fulltext` (overlap-evidence block: full text, then index) |
| `run_gi.sh` | chains steps 2-3 + recall into the database |
| `gi_tortured.py` | tortured phrases: count them in the 5-grams, undo them, look for new pairs (none found: TORTURED_PHRASES.md) |

The one-off launchers of finished batches (`run_full16.sh`, `run_tortured.sh`, the local-model and tier 4/5
sample chains, ...) were removed 2026-10-22; their logs are in `data/`, the scripts in git history.
`run_band4_batch.sh` stays as the template for new batches.

Disk: `general_index/data/` is about 64 GB (the slice samples are 4 x ~13 GB). 145 GB free.
