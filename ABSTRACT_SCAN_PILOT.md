# Abstract-only discovery: pilot in bioethics and computer ethics (2026-11-16)

**Question.** The General Index (GI) lead score's strongest signal is the abstract check: two abstracts sharing a
20+ word verbatim run. Among GI pairs checked in full text, 53% of "shared text" pairs were medium/high-severity
copying, against 6% without it (`general_index/data/lead_score_training.tsv`). Can abstracts alone *find* pairs,
with no index and no PDFs, across a whole field? And does that reach Western (US, then European) copiers?

## Findings

1. **It works mechanically and is cheap.** About $0.15–0.20 of OpenAlex credit and a few minutes of compute per
   300k-work field. 98–99% of abstract matches are not copying (duplicate records, translations, preprints,
   OpenAlex attaching one work's abstract to another, a book's blurb on every chapter, shared authors); the
   classifier removes most of that, leaving ~700–900 leads per field.
2. **Precision is near GI's.** Where both PDFs could be fetched automatically, 30% (bioethics) and 44% (computer
   ethics) of leads share real body text (300+ matched words), against 53% for GI's tier 2.
3. **It finds pairs GI doesn't have.** Only 9 of 463 DOI-both bioethics leads are GI leads.
4. **It is weak for Western copiers.** Across 620k works, five pairs with a Western copying side were confirmed
   (four cases, below). The yield is otherwise GI's: near-total copies in predatory and regional journals by
   non-Western authors.
5. **It cannot see the Western case that matters most.** An author who reuses body text but writes their own
   abstract is invisible by construction. McCullagh (below) was caught only because a stretch of the abstract
   happened to match too.
6. **The Western end needs reading by hand.** The strong Western leads are mostly OpenAlex metadata errors,
   quotations of source texts (the Nuremberg Code, Helsinki, WHO guidelines), self-reuse under a reordered
   name, and same-author records with a missing byline.

Recommendation: run it occasionally per field as a cheap feeder (mostly for the non-Western queue, with the odd
Western find). To target Western copiers, go the other way: start from Western-authored papers in a field and
check their full text, not their abstracts.

## Cases (imported into the GI flow as GI-1059 to GI-1063)

`general_index/gi_add_abstract_scan_pairs.py` reads `general_index/abstract_scan_cases.tsv`, copies the PDFs into
run `abstract_scan` (`general_index/data/verify_abstract_scan/`), measures them with `gi_verify.py measure` and
writes pages with `gi_write_pages.py` into `data/fulltext_pages_s16/`. The pages say the pair came from
abstract_scan.py, not the index (there is no `leads` row).

| GI | later (copying) side | earlier side | full text (GI setting) | notes |
|---|---|---|---|---|
| GI-1061 | D'Souza 2017, *Global Bioethics Enquiry* 5(3) (10.38020/gbe.5.3.2017.126-129); UNESCO Chair in Bioethics, Haifa | Clayton 2003, *NEJM* (10.1056/nejmra012577) | 1,380 words, **72% of the later** / 36%; longest 118 | Clayton's review taken in order (BNSF case, duty-to-warn case, public health, conclusion). The reference list is Clayton's first 7 references, with her 2003 access dates. Clayton not cited. |
| GI-1060 | D'Souza & De Sousa 2018, *Global Bioethics Enquiry* 6(1), "Editorial" (10.38020/gbe.6.1.2018.1-4); D'Souza now UNESCO Chair, Melbourne, Australia | Clayton 2003, *NEJM* | 1,389 words, **77% of the later** / 37% | 94% the same text as D'Souza 2017: duplicate publication with a co-author added. |
| GI-1059 | Akinloye 2026, *Journal International Review of Research Studies* (10.66104/7k305450); Texas Tech University, US | Alfeir 2024, *Frontiers in AI* (10.3389/frai.2024.1398960); King Abdulaziz University | 5,884 words, **94% / 90%** | The same study (300 participants, the same p-values, rounded less) under a new title and a single different author. Alfeir not cited. |
| GI-1062 | McCullagh 2008, *Information & Communications Technology Law* (10.1080/13600830801886984); University of Salford, GB | Goldie 2003, University of Calgary MA thesis (10.11575/prism/19797) | 1,050 words, 10% of the later / 2%; 53 runs | Goldie's own prose on expressive privacy and Giddens, including her first-person example ("a well-adjusted and happy family lawyer who is up for partnership"); some runs are quotations both use (Westin). Goldie not cited. Thesis-to-journal, the Saxby/Taro shape. |
| GI-1063 | Tănase et al. 2024, *Rom J Oral Rehabil* 16(1) (10.62610/rjor.2024.1.16.27); "Victor Babeş" University, Timișoara, RO | Nnebue 2010, *Afrimedic Journal* (no DOI; OpenAlex W1545151610) | 416 words, 12% / 11%; longest 116 | The abstract is Nnebue's, including "Literature search was done using Google search engine", in a paper on retrospective experimental studies; plus consent-procedure passages. Nnebue not in its 25 references. Lower severity. |

D'Souza is the strongest: one text published twice (2017, 2018), three-quarters of each an uncited NEJM review.

Still waiting on manual downloads (not imported):
- Orlova et al. 2023, *J Forensic Sci Med* (10.4103/jfsm.jfsm_99_21; UA) ← Dei et al. 2021, *Pol Ann Med* (10.29089/2021.21.00195, downloaded).
- Madathil, Gur, D'Souza et al. 2023, *Global Bioethics Enquiry* (10.38020/gbe.11.1.2023.58-64) ← Fayemi 2014,
  *Bangladesh J Bioethics* (10.3329/bioethics.v5i2.19618): the abstract opens with Fayemi's verbatim. D'Souza again.
- Supiot 2021, *J int de bioéthique* (10.3917/jibes.322.0085) ← Noiville 2019, *Droit Santé et Société*
  (10.54695/dsso.061.0077): near-identical French abstracts, no common author; may be one research project.
To add any of them: put both PDFs under `abstract_scan/<field>/`, add a row to `abstract_scan_cases.tsv`, re-run
`gi_add_abstract_scan_pairs.py`.

Ruled out on reading: Alekseenko 2020 ← IJRTE 2019 (the IJRTE byline is the same author); Johri & Ubel 2003
(a commentary reprinting the abstract it discusses); Wilkinson 2003 / McLachlan & Swales 2001 (OpenAlex metadata
error); Schouler-Ocak 2017, Rogozea 2009 (one paraphrased sentence).

# Bioethics

**Script.** `abstract_scan.py`:
- `harvest`: OpenAlex abstracts for a field.
- `pairs`: pairs whose abstracts share a 20+ word run, then classified.
- `fulltext`: OA PDFs for both sides, measured as `gi_verify.py measure` does.
- `report`: the worklist CSV.

The data is in `abstract_scan/<field>/` (git-ignored).

## Run

| step | numbers |
|---|---|
| harvest | OpenAlex `topics.id:T13147\|T14307` (Ethics and bioethics in healthcare; Bioethics and Human Rights) + `concepts.id:C188084074` (Bioethics), `has_abstract:true`: **278,798 works**, 1,500 filter calls, about $0.15 (inside the free daily credits), 35 min |
| pairs | 253,520 abstracts of 30+ words; 11.5M sampled 8-word shingles; 133k candidate pairs; **46,946 pairs share a 20+ word run**; 80 s |
| classes | same work 19,173 · shared author 9,158 · same venue 7,823 · metadata error 7,365 · hub 1,857 · repository copy 463 · book review 408 · **lead 699** |
| leads by copying (later) side | US 58 · Europe 62 · other Western 15 · non-Western 119 · year order unknown 149 · no country on the byline 296 |

98.5% of abstract matches are not copying. That noise is the main finding about the method; see "Noise" below.

## Full-text check (leads with an OA location on both sides)

| | count |
|---|---|
| leads with an OA URL on both sides | 214 |
| both PDFs actually downloaded | 57 (27%: dead links, bot blocks, landing pages) |
| same PDF served for both works (artifact) | 3–4 |
| measured | 47 |
| **real overlap (300+ matched words)** | **14 of 47 (30%)** |
| of which strong abstract overlap (run ≥ 40 or 5-gram containment ≥ 0.3) | 9 of 26 (35%); 8 cover ≥ 15% of one paper |
| of which weak abstract overlap | 5 of 21 (24%) |

The confirmed overlaps include:
- an *Advances in Pharmacology* 2018 paper (Cameroon) at 69%/79% against a *Journal of Blood Medicine* 2012 paper;
- two 2026 REST-publisher gene-editing papers at 64%/59%;
- two later Latin American papers each taking ~18% of a 2002 *Acta bioethica* paper;
- Indian living-will and egg-donation papers;
- a Brazilian 2023 paper that is 45% one 2018 thesis.

**None of the 14 has a Western copying side** (the cases above were found by hand afterwards). Only 4 US-later leads had OA copies of both sides, and none of
those downloaded.

So, compared with GI: abstract-only discovery reaches about 30–35% precision once the noise classes are removed
and the full text can be fetched. GI's tier 2 reaches 53%, because the index has already required body overlap.
The method finds pairs GI doesn't have: only 9 of 463 DOI-both leads are GI leads.

## Western leads (`abstract_scan/bioethics/western_strong_leads.csv`, 64 rows)

These are strong-overlap leads with a US, European or other Western later side. Read by eye, most are still noise
the classifier misses: misattached abstracts (an old item carrying a modern abstract), quotation of a source text
(the Nuremberg Code, the Declaration of Helsinki), introductions quoting the book they introduce, and translations
/ chapter splits of one book. The ones worth fetching by hand:

| later side | pair | why |
|---|---|---|
| RO | Tănase et al. 2024, *Rom J Oral Rehabil* (10.62610/rjor.2024.1.16.27) ← Nnebue 2010, *Afrimedic J* (no DOI) | 86-word shared run, abstracts 88% the same, no common author |
| FR/IN (D'Souza) | D'Souza 2017 & D'Souza/De Sousa 2018, *Global Bioethics Enquiry* (10.38020/gbe.5.3.2017.126-129, 10.38020/gbe.6.1.2018.1-4) ← Clayton 2003, *NEJM* (10.1056/nejmra012577) | 69-word run from an NEJM review, near-identical title |
| UA | Alekseenko 2020 (10.31733/2078-3566-2019-5-66-73) ← IJRTE 2019 (10.35940/ijrte.d1019.1184s19, no byline in OpenAlex) | identical 129-word abstract; **ruled out**: the IJRTE PDF's byline is the same author (Alyeksyenko Iryna) |
| UA | Orlova et al. 2023, *J Forensic Sci Med* (10.4103/jfsm.jfsm_99_21) ← Dei et al. 2021, *Pol Ann Med* (10.29089/2021.21.00195) | 31-word run, containment 0.30 |
| US | Budelier et al. 2026, *JALM* (10.1093/jalm/jfag023) ← Shetty et al. 2022, *Clin Chem* (10.1093/clinchem/hvac008) | 66-word run, low containment: probably a summary of the ISSCR guidance both describe; low priority |

## Noise the classifier handles (classify())

- **same work**: titles ≥ 0.82 similar, one title contains the other, a preprint DOI, an erratum/paratext record,
  or OpenAlex `language` differs (translations).
- **shared author**: OpenAlex author id, or surname + first initial (with "Last, First" flipped).
- **metadata error**: OpenAlex attached one work's abstract to another. Two tests catch it: the title has no words
  in common with its own abstract while the other side's does, or the abstracts are 90%+ the same on two works
  from one publisher (first word of the publisher name). The JME/BMJ archive has thousands of these (a 2014 JME
  paper carrying a 1953 BMJ item's abstract).
- **same venue**: a book's or series' description used as every chapter's abstract (8k pairs).
- **book review**: the review quotes the book's description.
- **repository copy**: one side is SSRN, PubMed-only, an institutional repository, etc.
- **hub**: a work in 5+ lead/same-venue pairs carries stock text.
- Publisher stock sentences ("supplemental digital content is available…", copyright lines) are removed before
  matching.

## Still unhandled

- Misattached abstracts where both titles fit the topic (Merminod 2021 *Patient Educ Couns*, a Swiss study, whose
  abstract OpenAlex shows on a 2016 *Indian J Transplantation* record).
- Shared quotation of a source text (a declaration, a statute, a code of ethics). It looks like a real shared run.
- Surname changes (Weeks → Weeks Leonard) and bylines missing in OpenAlex.
- 296 leads have no byline country in OpenAlex, so the copying side's region is unknown. ORCID or the raw
  affiliation strings would fill some.
- Half the field's works have no OpenAlex abstract. `general_index/gi_abstract_fill.py`'s Europe PMC / Crossref /
  Semantic Scholar fallback would add more, mostly the PubMed-indexed ones.

## Assessment

- Mechanically the method works and is cheap: about $0.15 and two minutes of compute per 280k-work field.
- It finds real copying that GI doesn't.
- Precision after full-text checking is about 30%, near GI's tier 2.
- For the stated priority (US, then European copiers) in bioethics it is weak. Reputable Western bioethics
  rarely copies abstracts verbatim. The strong Western leads are mostly OpenAlex metadata errors and quotations,
  with a handful of real candidates, and those are in Romanian, Ukrainian and Indian-edited venues.
- A body-copying Western author who rewrites the abstract is invisible to this method by construction.
- Expect the same in any field: the copying it finds sits where GI's does, in predatory and regional venues.

Re-running for another field: `abstract_scan.py harvest --field NAME --filter <openalex filter> ...`, then `pairs`,
`fulltext`, `report`. Find topic/concept ids with `https://api.openalex.org/topics?search=...`.

# Computer ethics

Filters: `topics.id:T10883` (Ethics and Social Impacts of AI), `topics.id:T11045` (Privacy, Security and Data
Protection), `concepts.id:C129362959|C93474598|C207665656` (Computer ethics, Information ethics, Ethics of
technology). Data in `abstract_scan/computer_ethics/`.

| step | numbers |
|---|---|
| harvest | 343,466 works |
| pairs | 56,156 share a 20+ word run: same work 35,984 · shared author 7,730 · same venue 5,126 · hub 3,824 · metadata error 1,975 · repository copy 321 · book review 275 · **lead 921** |
| leads by copying side | US 47 · Europe 45 · other Western 14 · non-Western 159 · order unknown 276 · no country 380 |
| full text | 305 leads with OA on both sides; 133 downloaded on both; **56 of 127 measured show real overlap (44%)** |

Higher precision than bioethics: much of this field is in predatory engineering/management journals whose
copies are near-total (90%+ of both papers in over a dozen pairs). Several of the 56 are still noise the
classifier misses: a NIST draft and its final version, NIST handbooks reusing NIST text, and two self-reuse pairs
whose author name is written in a different order (Jassim/Jawad; Surya/Surya Iyer).

Western copying side, checked by hand:
- **Akinloye 2026** (Texas Tech, US), *Journal International Review of Research Studies* (10.66104/7k305450) ←
  **Alfeir 2024**, *Frontiers in AI* (10.3389/frai.2024.1398960, King Abdulaziz University). 94%/90%, 5,884 words.
  The same study (300 participants, the same p-values) under a new title and a different single author; Alfeir
  is not cited. Strong.
- **McCullagh 2008** (Salford, GB), *Information & Communications Technology Law* (10.1080/13600830801886984) ←
  **Goldie 2003**, University of Calgary MA thesis (10.11575/prism/19797). 1,122 words (10% of the article), in
  50+ runs: Goldie's own prose on expressive privacy and Giddens, including her first-person example ("a
  well-adjusted and happy family lawyer who is up for partnership"). Goldie is not cited. Moderate, but a
  thesis-to-journal case of the Saxby/Taro shape.

Western-authored sources copied by non-Western later papers (real overlap, measured): Roth et al. 2024 *AI
Review* (84%/68%), Shokri et al. 2011 IEEE MASS (38%/29%), Nguyen et al. 2022 *Educ Inf Technol* (55% of the
later paper), Xu et al. 2014 *IEEE Access*, Such & Criado 2016 *IEEE TKDE*.
