# Funder reporting: which GI cases should go to a funding agency (2026-12-05)

Question: of the cases we've judged to be copying, which were paid for by a research grant, so that the
funding agency should hear about them as well as the journal and the institution?

**Answer: none at present.** One case is a maybe (GI-941, Swiss National Science Foundation), and four or five
older NIH cases would have qualified if we had found them within ORI's six-year limit. The main lesson for the
future is to run the funder check as soon as a case is confirmed, because timing is what decides most cases.

Per-case write-ups and the data live in `data/grants/` (git-ignored): `verify/<case>.md`, `verify_results.tsv`,
`case_funding.csv`, `agency_cases.md`.

## Method

### Step 1: a program finds the funders (`gi_grants.py`, about 45 s, no agents and no API calls)

The program covered 1,604 pairs:
- 253 pairs a human marked `copying`
- every pair an AI review marked `decision='problem'`
- every real-overlap or data-overlap pair not yet dismissed whose later PDF is on disk

For each pair it takes the later (copying) paper's funders from four sources, and matches them against a list
of agencies that have a misconduct-reporting route:
- OpenAlex awards and funders
- Crossref `funder`
- Europe PMC `grantsList`
- the funding sentences in the PDF

It discounts two things that aren't the copier's own grant:
- a funding sentence that shares an 8-word run with the earlier paper, which is a copied acknowledgment. There
  were 62 such pairs.
- a funder that the earlier paper's metadata also lists.

Result: 145 pairs name an agency, 104 of them Western. 46 of those 104 were human-confirmed or AI-flagged, and
the other 58 were potential cases only.

### Step 2: checking the 46 flagged pairs

Twenty-seven were checked by `gi-cases` agents, one agent at a time, five to seven cases per batch, so other
work could carry on. The brief is in `data/grants/VERIFY_BRIEF.md`. For each case the agent:
1. found which paper is later
2. checked the time limit
3. checked that the grant is real and belongs to the later paper's authors, using RePORTER, NSF awards, OSTI,
   data.snf.ch and so on
4. checked whether this kind of misconduct falls within the agency's remit
5. judged how significant the copying is

The other 19 were closed by rule once the agent results showed the pattern. Each is marked "Rule-based" in
`verify_results.tsv`:
- NIH papers older than six years
- authors reusing their own text, with only US funders named
- own-text reuse with Spanish, EU or old DFG funding

## Results

There are 45 NO verdicts and 1 MAYBE.

**MAYBE: GI-941, SNSF.**
- Grant 406740_145086 is confirmed: same title as the paper, held by three of its authors, 2013–2016.
- SNSF's 2025 rules name this pattern as plagiarism and set no time limit.
- The institution acts first, though, and we wrote to Geneva on 2026-10-27.
- If Geneva doesn't reply, send the SNSF a short note.

### Why cases fell out

| Reason | Cases |
|---|---|
| Past ORI's 6-year limit (42 CFR 93.105), no exception | GI-259, GI-725, GI-898, GI-945, plus the rule-based NIH cases GI-905, GI-921, GI-953 |
| Funder metadata wrong | GI-232 (CDC staff only thanked), GI-825 and GI-82 (China's NSFC tagged as US NSF), GI-898 (a placeholder code Europe PMC uses for NIH's own staff), GI-950 (the PDF says *not* NIH-funded) |
| Award made up | GI-144, GI-160 and GI-163 (one paper-mill article citing NSF DMS-0913205, which doesn't exist; retracted 2020) |
| Same authors or same collaboration, outside US agency definitions | GI-798, GI-800, GI-823, GI-915, GI-785, GI-621, GI-878, GI-806, and the own-text recycling pairs |
| Funder has no misconduct procedure, so it goes to the institution | Spain (MICINN/AEI; ISCIII excludes university projects): GI-1024, GI-875. Italy: GI-840. EU/OLAF handles fraud only: GI-541. British Academy: GI-1032. Poland's NCN only covers calls from 2016 on: GI-1029 |
| Grant not tied to the work, or reuse attributed or minor | GI-976 (a DFG instrument grant), GI-853 (DOE; the reuse is credited), GI-875 |

### What each funder actually does

| Funder | Time limit | Who investigates |
|---|---|---|
| ORI (NIH and other US Public Health Service funding) | 6 years from the misconduct. Exceptions: continued use of the copied text, or a health or safety risk. | Plagiarism of other people's work. Self-plagiarism is outside it. |
| NSF OIG (45 CFR 689), DOE (10 CFR 733) | None for making an allegation | Plagiarism of other people's work |
| DFG | 10 years, unless the case is serious | Investigates itself, but only conduct tied to DFG funding |
| SNSF | None | The institution acts first |
| Canada's federal research agencies (CIHR, NSERC, SSHRC) | None | Their framework counts redundant publication (self-plagiarism) as a breach, but only covers holders of their funding |
| Spain, Italy, the EU, the British Academy | — | No procedure of their own; reports go to the institution |

## If we had found them in time

Five cases would have been worth sending to ORI or NIH if we had caught them within six years of publication.
Each one has the three things an agency needs: copying of other people's work, a later paper that credits a
real NIH grant, and copying that is substantial.

How sure each part is:
- **The grant details** come from NIH RePORTER (api.reporter.nih.gov, looked up 2026-12-05).
- **The copying details** come from each case's prep in `data/dupe_publisher/GI-NN/findings.md` and `notes.md`.
- **The agent funder checks** went further for GI-259 than for the others. GI-259's check looked up the award
  and judged the copying. GI-898's and GI-725's checks stopped at the date. GI-905, GI-921 and GI-953 were
  closed by rule, so no agent checked their funding; their grant facts below come only from the RePORTER
  lookups.

### GI-905: the strongest

**The pair.** Later: Front Biosci 2008;13:3714-3734, doi:10.2741/2961, Meharry Medical College (US). Earlier:
a 2006 single-author review in An Acad Bras Cienc, doi:10.1590/s0001-37652006000100010 (Brazil). No shared
authors. The later article's 156 references don't include the earlier review.

**Grants.** The PDF's acknowledgment reads "supported in part by NIH grants SC1 GM 081168, GM 008037, AI 007281
and HL 007737". In RePORTER:

| Award | What it is | Covers the 2008 paper? |
|---|---|---|
| SC1 GM081168 | "Molecular Analysis of Trypanosome Infection", Meharry. The PI is the later article's corresponding author. | Yes: 2007-09 to 2011-08, and it is the subject of the paper |
| S06 GM008037 | Meharry's SCORE programme | Last fiscal year 2007, so probably only just |
| T32 AI007281 | Meharry training grant (microbial pathogenesis) | Yes |
| T32 HL007737 | Meharry training grant (cardiovascular biology) | Yes |

SC1 GM081168 is a project grant held by the corresponding author on the paper's own topic. That is the
clearest PHS support of any case in this set.

**What was copied** (findings.md; the first two findings ticked by you):
- Eight sections follow the earlier review's pp. 98-103 sentence by sentence and in the same order, reworded,
  with author-year citations turned into numbered ones: trans-sialidase, penetrin, PPIase, the 67-kDa lectin,
  proteases 4.1-4.4, cytokeratin 18, fibronectin, and most of section 9 on signalling.
- It repeats the earlier review's own judgements, not just the findings it summarises. "Penetrin has not been
  further characterized and its structure remains undefined" becomes "... its molecular structure remains
  unknown".
- It carries over the earlier review's misspellings "isopreternol" and "sinaptotagmin".
- The tool measures 8–10% of the paper, an underestimate because most of the copying is reworded.

**Status.** Case prep rated it medium. A draft publisher email exists but hasn't been sent.

**If timely.** ORI is the route: plagiarism of another group's work under the corresponding author's own NIH
project grant. ORI's window closed in 2014.

### GI-259 and GI-921: one later article, two uncited sources

**The pair.** Later: Front Oncol 2012;2:191, doi:10.3389/fonc.2012.00191, Morehouse School of Medicine
(received Aug 2012, published Dec 2012). Earlier:
- GI-259: J Mammary Gland Biol Neoplasia 2010, doi:10.1007/s10911-010-9194-9.
- GI-921: Clin Dev Immunol 2011, doi:10.1155/2011/439752.

The four papers share no authors, and the later article cites neither earlier review.

**Grants.**
- The PDF credits "NIH grant RO1CA91889 (to [the senior author])".
- RePORTER: R01 CA091889, "Circulating HSP70 in Hyperthermia and Cancer Therapy", with the senior author as PI,
  at Boston University and then Scott & White. It ran from 2003-03 to 2008-02.
- The acknowledgment is the authors' own, not copied: the earlier review thanks NIH/NCI and DoD with no R01
  number.
- The other funders named are the authors' earlier institutions (Scott & White, Texas A&M), a VA hospital with
  no award number, and a private foundation.

**What was copied:**
- **From the 2010 review** (23% of the later article): the second and third sentences of its Abstract, plus
  immune-cell, cytokine and immunogenic-cell-death passages.
- **From the 2011 review** (11%): "Radiobiologic Considerations", tumour stroma, the radiation–immune
  interaction, mechanisms, and the last three sentences of the Conclusions.
- **Together** they account for about 34% of the later article. That figure is an estimate: the overlap
  between the two sources hasn't been measured.
- **Signs of copying without reading the sources:**
  - Two attributed positions (Brenner; Kirkpatrick and colleagues) appear with the attributions dropped,
    leaving "they cited several examples including Leith et al." with no "they".
  - A sentence about Park et al.'s survival curve is re-cited to Guerrero and Li.
  - The earlier review's grammatical error "to promotes greater infiltration" is carried over unchanged.
  - "Fuks and colleagues demonstrated ..." is turned into a bare causal claim.
- Weighing rated it high (you rated GI-259 high on 2026-11-01). Several further sections remain untraced.

**Status.** GI-259 was sent to the authors, institution and publisher on 2026-11-01. GI-921 is to go in the
same report.

**If timely.** It fits ORI's definition of plagiarism. The weakness is jurisdiction: the R01 ended in 2008,
four years before the paper, and the paper is on a different topic from the grant's. An acknowledgment of an
expired grant is weak grounds for PHS support, so ORI might have declined even in time. ORI's window closed in
Dec 2018.

### GI-953

**The pair.** Later: World J Hepatol 2014;6(4):217, doi:10.4254/wjh.v6.i4.217 (received Oct 2013). The
corresponding author was at Yale. Earlier: Ital J Pediatr 2012;38:55, doi:10.1186/1824-7288-38-55 (Salerno and
Naples). No shared authors. The later article's 76 references don't include the earlier one, though they cite
two other papers by its group.

**Grants.** The PDF credits three:
- American Heart Association 13SDG14640038
- a 2012 Yale Center for Clinical Investigation scholar award to the corresponding author
- "CTSA Grant Number UL1 RR024139 from NCATS ... NIH". In RePORTER this is Yale's Clinical and Translational
  Science Award, PI the CTSA director, 2006-09 to 2016-06. It covers the paper.

The YCCI scholar award is paid from that CTSA, so the NIH link runs through an institutional programme rather
than a project grant on this topic.

**What was copied:**
- Almost all of the later article's "Future directions" (pp. 6-7: microbiota and bacterial overgrowth,
  probiotics, omega-3/DHA, TNF-α/pentoxifylline, FXR agonists, TLR modifiers, GLP-1/DPP-4) is the earlier
  article's "Innovative drugs" section. It follows sentence by sentence, with light edits.
- The 14 references in that section (refs 63-76) are the earlier article's references for the same sentences,
  in the same order.
- Its "Treatments" section closely paraphrases the earlier article's Results.
- The earlier article's slips are carried over: "an healthy benefit", "Glucagon-like peptid-1".
- The tool measures 12–16%. Weighing rated it medium.

**Status.** Prepped and weighed; no email drafted, nothing sent.

**If timely.** It would be a maybe for ORI: real plagiarism and NIH money behind the author's position, but
through an institutional award. ORI's window closed in 2020. An AHA report would go to the institution.

### GI-898: weaker

**The pair.** Later: Curr Med Chem 2009, doi:10.2174/092986709788803204, part II of a ginseng review series.
Earlier: J Pharmacol Sci 2006;100:175, doi:10.1254/jphs.crj05010x. No shared authors.

**Grants.** The PDF has no funding statement. The "grant" is a placeholder code Europe PMC gives to NIH staff.
The corresponding author's address is the NCI Developmental Therapeutics Program in Rockville. So the route
would have been NIH's own office for staff misconduct, not ORI's grant route.

**What was copied:**
- Most of the cardiovascular, cognitive and Parkinson's sections follow the earlier review, with its
  citations sentence by sentence and its reference-list errors (wrong volumes for four entries).
- The earlier review is cited once, for one sentence.
- A Parkinson's sentence drops the earlier review's caveat and reverses its point.
- About 3% comes from the 2008 Wikipedia "Ginseng" article and a little from an American Family Physician
  article, neither cited. All three sources together make up about 17% of the paper.

Weighing rated it medium; you rated it low.

**If timely.** It is a weaker case: the overlap is modest and the federal link is the author's employer, not a
grant. The window closed in 2015.

### GI-725: weakest

**The pair.** Later: Malar J 2013;12:335, doi:10.1186/1475-2875-12-335 (Tulane and Bamako). Earlier: Malar J
2009;8:267. No shared authors.

**Grants.**
- The PDF says "funded by the Mali-Tulane Tropical Research Centre ... NIH-extramural research programme
  (NIAID P50 AI 39469)".
- RePORTER's records for that number run from 1996 to 2001, a centre grant with Bamako as a site.
- The study used slides collected in 1996-97, so the grant paid for the data, not for writing the 2013 paper.

**What was copied.** 14% of the later article. It cites the earlier one in the Discussion. Nobody has checked
whether the shared passages are attributed, and there is no case prep. You rated it low.

**If timely.** It probably wouldn't have been reported: the overlap is small, the earlier paper is cited, and
the grant had ended a decade earlier.

### Summary

| Case | Copying | NIH link | Would an agency have acted? |
|---|---|---|---|
| GI-905 | Eight sections reworded from an uncited review, with its errors | The corresponding author's own SC1 project grant on the paper's topic, active | Likely |
| GI-259 + GI-921 | About 34% from two uncited reviews, attributions dropped | An R01 that ended four years before the paper | Possible; jurisdiction weak |
| GI-953 | A whole section and its 14 references from an uncited review | Yale CTSA (institutional) | Possible |
| GI-898 | Three sections and their references; the source cited once | The author was NIH staff; no grant | Unlikely |
| GI-725 | 14%, cited | A centre grant that ended in 2001 | No |

## Problems found along the way

**The "no byline overlap" flag was wrong for six cases reviewed as `copying`:** GI-798, GI-915, GI-823, GI-785,
GI-621 and GI-878. The same people wrote both papers, but the flag missed it because:
- the case's library stored only first authors, or listed the volume editors as authors
- a name was printed in two forms ("G Li" / "Li, G.")
- the authors belong to the same physics collaboration

None of the six was published or sent. Their verdicts need correcting. The byline check is probably wrong
elsewhere too.

**OpenAlex funder data is unreliable.** It files NSFC grant numbers under the US NSF and tags thanked
organisations as funders. `gi_grants.py` drops the NSF/NSFC confusion; anything else needs reading in the PDF.

**Two leads for journals rather than funders:**
- **Pair 10.1007/s10900-011-9414-2:** possibly the same data reused, with the kappa values altered
  (-0.97 vs -0.097), and the earlier paper uncited. It would go to BMC Health Services Research and J Community
  Health.
- **GI-1029:** the later paper copies the earlier one's summary of results almost word for word.

## Going forward

1. Run `gi_grants.py` after each batch of confirmed cases.
2. Look first at cases that meet all of these:
   - the later paper is less than six years old (no limit at all for NSF or DOE)
   - the PDF itself credits a US or SNSF grant
   - the copying is of other people's work
3. Report those to the agency at the same time as the journal. Waiting for the journal first is what let every
   NIH case here run out of time.
4. The 58 potential-only pairs with Western funders haven't been checked. Check them once they are confirmed as
   copying.
