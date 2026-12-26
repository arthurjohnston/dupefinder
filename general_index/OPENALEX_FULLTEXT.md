# OpenAlex full-text batches: how they were run (December 2026)

OpenAlex sells cached PDFs (`https://content.openalex.org/works/W….pdf?api_key=…`, about $0.01 a file) for works
whose `has_content.pdf` is true. Most of the papers our own retrieval couldn't get are free to read but sit behind
publisher bot checks (Elsevier, Wiley, T&F, SAGE answer a script with 403); OpenAlex has them. This is the
procedure used for the pilot and batches 4-6. Results and costs: `data/openalex_run_2026-12.md` (private) and the
published `example_output/general_index/openalex_run_2026-12.html`.

Key: `~/.config/dupefinder/openalex_api_key`. Read the `X-RateLimit-*` cost headers before quoting a bulk run
(a filter call is $0.0001, a search $0.001, a PDF about $0.01).

## 1. Which pairs have both PDFs

`gi_openalex_content.py` asks OpenAlex, 50 DOIs a call, whether it holds each side's PDF:

    ../.venv/bin/python3 gi_openalex_content.py                       # the Western and big-7 lists (pilot)
    ../.venv/bin/python3 gi_openalex_content.py --pool --min-score 0.1 \
        --skip data/openalex_content_2026-12-18.csv --out data/openalex_content_pool_DATE.csv   # the scored pool

Output CSV: `pair_id, lists, score, both_pdfs, side_N_doi, side_N_openalex, side_N_pdf, publisher,
western_author, field, copying_title`. Pairs with a side known only by a `gi:` key (no DOI) go to
`…_unknown_….csv`: see step 1b. Cost for 44k pairs: $0.05.

### 1b. Sides with no DOI

`gi_resolve_titles.py` resolves the extracted titles into `data/gi_meta.sqlite3 meta_alt` (`resolved_doi`,
`resolved_score`, and with OpenAlex also `resolved_openalex_id`, `resolved_pdf`, `resolved_source`):

    ../.venv/bin/python3 gi_resolve_titles.py data/gi_meta.sqlite3 --source openalex --dkeys data/nodoi_pool_dkeys_2026-12-21.json --workers 6
    ../.venv/bin/python3 gi_resolve_titles_fallback.py data/gi_meta.sqlite3 --email ADDRESS \
        --dkeys data/nodoi_pool_dkeys_2026-12-21.json --sources crossref,europepmc     # titles OpenAlex gave no DOI for

OpenAlex title search: about $0.001 a title, ~400 a minute, ~12% resolved. Crossref: free, ~4 s a search. The
fallback keeps only DOIs that resolve at doi.org (Semantic Scholar invents some; DBLP blocks scripts; Semantic
Scholar without a key is too slow to be worth it). Use `resolved_score >= 0.95` for pairing. A side OpenAlex matched
with a PDF but no DOI can still be downloaded by its work id (batch 6 did this). Generic titles ("The Great
Gatsby") match the wrong work; the import's page-1 title check rejects those PDFs.

On 48,680 no-DOI papers (2026-12-21 to 23): 4,959 got a DOI at 0.95+, ~4,700 an OpenAlex work without a DOI;
2,213 of 37,641 pairs got DOIs on both sides, 679 of them with both PDFs (batches 5, 5b), and 288 more pairs had
OpenAlex PDFs by work id (batch 6).

## 2. The batch lists

For the chosen pairs write, in `data/`:
- `openalex_NAME_pairs.csv`: a `pair_id` header, then one `lead_details.pair_id` a line. Leave out particle
  physics (huge collaborations; not useful), same-author pairs, and retracted pairs (test sets only).
- `openalex_NAME_downloads.tsv`: `OpenAlex work id <TAB> file name` for every side not already held. Get the
  sides with `gi_manual_import.load_needs(db, [Path(pairs_csv)])`, skip those `gi_manual_import.held_path()`
  finds. Name each file by its DOI with `/` as `_` (`10.1016_j.ejrnm.2015.06.017`) or, for a
  no-DOI side, `gi_<dkey>`, as in `data/openalex_batch4_downloads.tsv`.

## 3. Download, import, measure, quick review

    general_index/gi_openalex_batch.sh NAME 40        # run from the repo root; 40 = API cap for the reviews, dollars

It downloads (skipping files already there), runs `gi_manual_import.py` (matches each PDF to its paper by the
title on page 1, measures the pair as `gi_verify.py measure` does, makes the GI page), lists the
`real overlap` pairs, and runs `gi_agent_review.py` on them (about $0.075 a pair, billed to the API key). Logs:
`data/openalex_logs/`. Typical yield: ~60-80% of pairs get both PDFs matched, ~35-90% of those measure as real
overlap, ~60-80% of those the AI calls cross-author or data copying.

Batch 6's variant (no DOI, work ids from `meta_alt.resolved_openalex_id`) is the same script with that list.

## 4. Full prep of the copying cases

List the GI numbers of pairs whose latest `agent_reviews` row is `decision='problem'` and type
`cross-author copying` or `data copying` (pair -> GI via `fulltext.page_number`; skip pairs with no GI page and
retracted ones), big-7 and Western first, copied data next, then severity. Then copy the newest loop script,
`data/prep_batch/openalex_b5_2026-12-23.sh`, change LIST/OUT/incomplete names, and start it:

    (setsid nohup data/prep_batch/openalex_bN_DATE.sh > /dev/null 2>&1 &)

The loop runs `gi_prep_batch.py --parallel 4 --window-budget 85` (Claude plan, about $2.50 API-equivalent a
case), a second contact round (`contacts_round2_2026-12-18.py`) between passes, and when every case is prepped
`check_prep_2026-12-18.py --out …_incomplete_….txt`. The plan's own 5-hour limit can stop a pass before the
budget does; don't restart after a limit reset without asking.

## 5. Publish

    ../.venv/bin/python3 gi_ai_leads_page.py                     # agent-reviewed leads page
    ../.venv/bin/python3 -c "import gi_site_index as s; s.write_index(s.SITE_DIR)"
    ../.venv/bin/python3 gi_publish_site.py                      # pushes the site to main
