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
- Madathil et al. 2023 (above): the publisher's PDF is no longer reachable (2026-11-27).

Western leads from screening the ~220 untriaged Western leads with no full text, both fields (2026-11-27; the
abstract run named is the longest shared one):
- Akinrele 2025 (Mercer University, US), *World J Adv Res Rev* (10.30574/wjarr.2025.28.2.3710) ← Ridzuan et al.
  2024, *Information* (MDPI; 10.3390/info15080432; Universiti Brunei Darussalam): 76 words of the earlier paper's
  findings and recommendations. Measured 2026-11-27 (both PDFs in `abstract_scan/computer_ethics/pdfs/`): 196
  words in 7 runs, 3% of the later paper / 1%; the longest (114) is in Akinrele's abstract. Ridzuan is cited in
  the body and listed in the references. Abstract-level reuse of a cited source, too minor to report.
- Bomiņš 2019 (Turība University, LV), *Administrative and Criminal Justice* (10.17770/acj.v3i84.3655) ← Politou
  et al. 2018, *J Cybersecurity* (10.1093/cybsec/tyy001; Piraeus): 64 words, including "In this work, we firstly
  review...". Measured 2026-11-27: 91 words in 7 runs, 2% of the later paper / 1%, all in Bomiņš's abstract;
  no Politou/Patsakis in Bomiņš's text. Too minor to report.
- Priescu et al. 2009 (Titu Maiorescu University, RO), ICFCC (10.1109/icfcc.2009.43) ← Raisinghani 2004, IGI
  chapter (10.4018/978-1-59140-241-1.ch008): 54 words. Weaker.
- Spânu 2014 (Romanian police academy), Cybersecurity conference (10.19107/cybercon.2014.08) ← Senbagavalli 2013,
  *CiiT* (no DOI; OpenAlex W2584155424): 34 words. Weaker.
- Singh et al. 2020 (Chandigarh University, with an ELTE Budapest co-author), *J Phys Conf Ser*
  (10.1088/1742-6596/1706/1/012142) ← Abrahim 2018, *IJBMR* (10.37391/ijbmr.060401): 39 words. Weaker, mostly Indian.
Screened out: OpenAlex records carrying another work's abstract (Lally 2011, Kumar 2016, Nor & Pearson 2007,
Kotalik 2012), ACM page text scraped as an abstract (Rothschild 2022, Grudin 2007, Neumann 2017), reprints and
shared quotations (Dickenson 2010 reprinting Dubler; Helsinki, Nuremberg, Asimov), French book-review roundups,
IEEE "Notice of Violation" records, Katfi 2026 / Meena 2025 (both Mohammed V University). The rest are short
(20-30 word) runs of common phrasing.

Unknown-country and order-unknown leads, both fields (2026-11-27; 1,100 screened, 499 after dropping name overlap,
same book, junk titles and runs under 35 words with low abstract overlap). Mostly Indian low-tier journals reusing
older IEEE/ACM abstracts (copying side non-Western), OpenAlex records carrying another work's abstract, and
proceedings/edited volumes whose every chapter has the volume blurb. Leads with a Western side:
- Sun 2010, University of Southern Queensland PhD thesis (10.26192/q0x8v; AU) ← LeFevre 2007, Wisconsin PhD thesis
  "Anonymity in data publishing and distribution" (DeWitt advisor; no DOI): 51 words of the earlier thesis's
  abstract, including "This thesis presents an extensive study of this problem. We focus primarily on notions
  of anonymity...". Thesis-to-thesis.
- Charandabi (Drexel) & Ghanadiof (Central Missouri) 2022, *J Bus Manag Stud* (10.32996/jbms.2022.4.1.4,
  downloaded) and Dehghani Filabadi 2022, *Academia Letters* (10.20935/al4775): the same 151-word abstract, same
  year, no shared author. Order unknown.
- Chintoh, Segun-Falade, Odionu et al. 2025, *Asian Res J Arts Soc Sci* (10.9734/arjass/2025/v23i3644; TD Bank,
  McKesson US) and Iziduh, Adeyelu, Okesiji 2025, *IJSRSET* (10.32628/ijsrset25121187, downloaded): identical
  182-word abstracts, different bylines. Paper-mill shape.
- Casella, Capasso, Bianco 2020, *Perinatal Journal* (10.2399/prn.20.0283007; Naples, IT) ← Selinger 2013, *J Med
  Ethics* (10.1136/medethics-2013-101558): 43 words of the earlier abstract, including its framing sentence.
- Richards 2021, *Academia Letters* (10.20935/al2840) ← Kobyliński 2020, *Studia Ecologiae et Bioethicae*
  (10.21697/seb.2020.18.3.05, downloaded; Warsaw): 42-word run, abstracts of 225 and 224 words.
Weaker: Papanicolaou, Diba, Antonopoulos 2021, Edward Elgar chapter ← Molnar 2019 (41 words, likely quoted);
Schwartz 2009 ← Lindemann Nelson 2002 (54 of a 74-word abstract; no DOI on the later side).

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

# Heterodox economics and political economy (2026-11-27 to 2026-12-02)

**Question.** Does the abstract sweep, plus a full-text screen of named faculty, find copying in heterodox economics
(Marxian, post-Keynesian, development and degrowth economics), preferably by Western authors?

**Answer.** No copying by or of the seeded heterodox faculty (UMass Amherst, The New School, SOAS, Isabella Weber).
One Western finding, Powell's duplicate publication (self-reuse, a co-author dropped). The strongest finding is
GI-1079, a paper presenting another country's statistics, altered slightly, as its own, which no verbatim measure
in the project could see; the GI flow was extended to take cases like it. Everything else is the usual non-Western
yield: 16 GI cases (GI-1064 to GI-1079), 7 recommended high.

Filters: `topics.id:T11743|T11742|T13360` (Political Economy and Marxism; Economic Theory and Policy, i.e.
post-Keynesian; Economic and Social Issues, i.e. degrowth and anti-imperialism). T10785 was left out: it is Austrian
and institutional economics. The topics are broad: "Economic Theory and Policy" and "Economic and Social Issues"
take in much mainstream applied econometrics (energy, growth and CO2 panels), and most of the real overlaps below
sit there rather than in political economy. Data in `abstract_scan/left_economics/`; leads triaged by hand in
`verify_leads_report.md`.

## Abstract sweep

| step | numbers |
|---|---|
| harvest | 552,948 works (about $0.25 of credit) |
| pairs | 116,024 share a 20+ word run: same work 52,989 · shared author 28,827 · metadata error 14,916 · hub 9,263 · same venue 6,783 · book review 1,012 · repository copy 787 · **lead 1,447** |
| full text | 376 checked (every lead with OA links on both sides): 272 not retrieved, 12 no text, 6 same PDF; **35 of 86 measured show real overlap (41%)** |
| GI flow | all 35 through `gi_add_abstract_scan_pairs.py`: 15 pages (GI-1064 to GI-1078), 15 shared byline (self-reuse, no page), 5 below GI's real-overlap bar |
| hand reading | 68 strong Western leads: mostly metadata errors, boilerplate, quotations; 2 checked in full (below) |

All 35 real overlaps are non-Western copying or self-reuse. Abdullah 2010 / Shahrestani 2007 measures 507 words
here and 0 in GI, probably an extraction failure on one side. The two Western leads checked in full:

- **Powell (GB): one co-authored paper republished under one name, twice.** Powell & Chen 2012, "Globalization
  and Global Welfare: A Critical Excursion", *Fast Capitalism* → Powell 2015, "Governing Globalization and
  Justice", *ILSHS* (10.18052/www.scipress.com/ilshs.48.52): 89% of the 2015 paper in shared runs, longest 653
  words, reference list included → Powell 2023, "Understanding Global Shifts, Social Welfare, and Development",
  *Social Development Issues* 45(3) (10.3998/sdi.4486): 72% of the 2023 paper shared with 2012 (82% of it), 73%
  with 2015, longest run 257 words; about 27% of the 2023 paper is new. Neither later paper cites an earlier
  version, and Chen is on neither; the 2015 abstract still says "the authors argue". Duplicate publication plus an
  authorship question (whether Chen agreed; asking Chen settles it). A 2013 Powell-only version (ChesterRep
  10034/611357, EBSCO) carries the same abstract and is unmeasured. The Chinese He 2011 paper the lead paired it
  with is an authorised translation of Chen & Powell. Not a GI case (self-reuse): sources in `verify/powell/`.
- **Barros & Ortega 2019**: the Dassios group's stock introduction (about 19% of the body); self-reuse.
  Kalogeropoulos is on the arXiv preprint's byline and not on the published one. Sources in `verify/barros_ortega/`.

## Seed: heterodox faculty, full-text screen

Seed: Isabella Weber (`authorships.author.id:A5019761427`) and economics works with a UMass Amherst, New School
or SOAS author (`authorships.institutions.id:I24603500|I102179633|I31575130,primary_topic.field.id:20`): 2,212
works, 1,350 with a PDF link, 290 downloaded. 260 screened with the screen-for-copied-text skill (a 60-paper pilot
and 200 more) in `seed/screen/` (`batch_N_report.md`, `batch_7..26.jsonl`). Scripts in `seed/scripts/` (listing,
download order Weber → core topics → newest, the 200-paper pick); Stage 2 sources in `seed/sources/`.

Nothing was found in the core heterodox faculty's own work, Weber's included, and the abstract sweep found no one
copying them. What the screen found is in co-authored papers whose SOAS/UMass/New School link is one author:

- **Xinmin, Iqbal & Wang 2022 ← Kahia, Omri & Jarraya 2021: GI-1079** (below).
- Copied: Leroy Johnson 2022, *IJSRM* (Sierra Leone), about 177 uncredited words with abstracts pasted
  unquoted; Mubashir, Meraj & Ijaz 2026, *SSRA* (Pakistan), a 335-word close paraphrase of Park & Kim 2020.
- Minor: Silva & Marques 2022; Machado & Coleman 2023. Self-reuse: Onumadu et al. 2026 (33.5%).
- Unverified: Iqbal, Hassan, Wang et al. 2022 (probably self-reuse); not found: Sakariyahu et al. 2023. Two
  downloads were the wrong PDF (Taylor 2017 → Summers; an SFI chapter).

## GI-1079: Saudi statistics presented as China's

**Xinmin, Iqbal & Wang 2022**, "Energy Use Greenization, Carbon Dioxide Emissions, and Economic Growth: An Empirical
Analysis Based in China", *Frontiers in Environmental Science* (10.3389/fenvs.2022.871001; received 7 February
2022) ← **Kahia, Omri & Jarraya 2021**, "Green Energy, Economic Growth and Environmental Quality Nexus in Saudi
Arabia", *Sustainability* (10.3390/su13031264; published 26 January 2021), Saudi Arabia 1990–2016. Kahia is not
cited.

- **Prose:** paraphrased sentence by sentence in the literature review, only 1.3% verbatim (e.g. "Some
  researchers suggest that both key macro-variables and economic growth are the most important pillars of energy
  use" / "Some investigators point out that..."). This is why every text measure missed it.
- **Table 2 (correlations)** is Kahia's correlation matrix (in its Table 1) with every value nudged: all 55
  off-diagonal cells within 0.025 of Kahia's value in the same cell, with the same significance stars in all 55.
  Xinmin redefines the stars as p < 0.05/0.01/0.001, where Kahia's are 10/5/1%. One cell is misprinted "0633".
- **Table 1 (descriptives)** has Kahia's 11 variables in Kahia's order; six columns (FD, F, T, K, OP, EU) track
  the Saudi values, 17 cells within 3% (EU mean/SD/min 115.43/16.820/83.714 vs 115.441/16.803/83.677). The prep
  agent counted five such variables; check on review.
- **Table 3 (GMM estimates)**, found by the prep agent, is Kahia's Table 2: the same three equations, regressors
  and diagnostics, every value close (capital 0.416/0.412, constants 7.148/7.211, Hansen 12.429/13.216, DWH
  4.817/5.001), two p-values differing.
- The screening agent had flagged it first from the paper alone: Table 1's values fit Saudi Arabia, not China.

How it got into the flow: `abstract_scan_cases.tsv`'s new `data_evidence` column → gi.sqlite3 `data_evidence` →
`gi_verify.py measure` verdict `data overlap` → page and review queue like any case. Its `tables.json` lists the
matched cells by position (54 correlation cells, the misprinted one left out; the 17 descriptive cells; and 22
GMM cells, added by the prep agent), so the case pages highlight exactly those, captioned "each within N% of the
value in the same place". Prep (gi-cases agent, $3.84): **high**, `[data]`. Sources in `abstract_scan/left_economics/verify/
xinmin_kahia/`.

## GI cases from this run (prepped 2026-11-29 to 2026-12-02)

All prepped with `gi_prep_batch.py` (16 cases, about $48 API-equivalent on the subscription); findings, contacts
and draft emails in `general_index/data/dupe_publisher/GI-NN/`. None has a Western later author.

| case | pair | shared (later / earlier) | prep recommends |
|---|---|---|---|
| GI-1079 | Xinmin et al. 2022 ← Kahia et al. 2021 | data (three tables) | **high** |
| GI-1073 | Batta / Sidhu 2024 (India) | 96% / 96% | **high**; read first: the byline is a school, the author may be a minor |
| GI-1078 | Al-Afeef et al. 2015 (Jordan) ← Ogbokor et al. 2014 | 8% / 13% | **high** (12 findings; Uma et al. also involved) |
| GI-1074 | Quinhentos 2023 ← Bruna 2017 *Revista NERA* | 72% of later | **high** |
| GI-1064 | Chhetri 2022 ← Khanal 2020 (Nepal) | 55% / 60% | **high** |
| GI-1066 | Abba et al. 2024 ← Abdullahi et al. 2021 (Nigeria) | 40% / 42% | **high** |
| GI-1071 | Nurafni et al. 2026 ← Hariadi et al. 2025 (Indonesia) | 20% / 25%, 517 words | **high**; check it holds at this size |
| GI-1076 | Singh 2025 (India) ← Segrillo 2012 *Braz Polit Sci Rev* | 22% / 22% | medium |
| GI-1068, GI-1069 | Vasconcelos & Araújo 2015, 2016 ← Neder & Ribeiro 2010 | 14% / 19%, 14% / 17% | low (one pattern) |
| GI-1072 | Ifionu & Akinpelumi 2015 ← Usman & Adejare 2014 | 7% / 13% | low |
| GI-1075 | Uzbekistan pair, both 2023 | 64% / 48% | low (order unsettled) |
| GI-1077 | Adesoye 2015 ← Orji 2012 | 7% / 18% | low (maybe a common source, Uremadu 2007) |
| GI-1067 | Spaho 2025 ← Jadoon & Ali 2018 | 43% / 26% | none as indexed (below) |
| GI-1065 | ENEI papers (Brazil) | 32% / 28% | none (self-reuse) |
| GI-1070 | Mustafa ← Akarca (Turkey) | 8% / 9% | none (page furniture) |

GI-1067 is not what the index paired: the shared text is Spaho's own 2015 article, which predates both. Spaho 2025
reuses it undisclosed in *Economicus*, which he edits (low at most); Jadoon & Ali 2018 probably reproduces Spaho
2015 and is the real copier, not yet a GI case.

## Pipeline changes

- **Data-only cases:** gi.sqlite3 `data_evidence` table; `gi_verify.py measure` gives such a pair `data overlap`;
  `gi_db.CASE_VERDICTS` takes it everywhere a pair counts as a case (pages, review queue, prep, affiliations,
  metadata, agent review); `gi_add_abstract_scan_pairs.py` reads `data_evidence` from the case list (and now
  opens gi.sqlite3 through `gi_db.connect()`, which applies the schema).
- **Close values:** `table_values.py` `listed_values()` (a hand-listed table's `"values"`, cell for cell) and
  `near_values()` (`"tolerance"`); the renderer highlights exactly those cells and `gi_pubpeer.near_values_phrase()`
  captions them as "within N%", never "the same". Unit tests added; 1,007 pass. Documented in CLAUDE.md.

## Open

- About 240 leads with an OA copy on one side only, about 830 with none, and 272 whose OA links failed to
  download: unchecked, not clean.
- GI-1079: check the five/six column count on review.
- Jadoon & Ali 2018 ← Spaho 2015: measure and add as a case.
- Powell: measure the 2013 ChesterRep/EBSCO version; decide whether to report (duplicate publication is a
  journal matter whatever Chen says).
- Abdullah / Shahrestani: find why GI extracts no shared text.

Lessons: precision depends on the base rate, which is low for Western faculty, so a seed screen mostly turns up
their non-Western co-authors' papers. Copying that changes the numbers rather than the words is invisible to
every verbatim measure; GI-1079 was caught only because a screening agent read Table 1 and noticed the values
didn't fit China. Reading the tables, not just measuring the text, is worth keeping in the screen.
