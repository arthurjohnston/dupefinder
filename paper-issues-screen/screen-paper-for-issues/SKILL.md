---
name: screen-paper-for-issues
description: Screens an academic paper for research-integrity problems of any kind, not only copied text. Covers statistics that don't recompute from the paper's own tables, impossible or implausible values, contradictions between abstract, methods, tables, figures and captions, data reused from another study, tortured phrases and chatbot leftovers, references that don't exist or don't support their sentence, trial registrations that don't match, and paper-mill signs. Then it verifies each lead. Use when asked to "find issues" or "problems" in a paper, "check this paper", "is anything wrong with this paper", or for a general integrity screen of one paper or a batch. For copied text it hands over to screen-for-copied-text. It does not screen images for duplication.
---

# Screening a paper for issues, then verifying each one

This generalises `screen-for-copied-text` from one kind of problem to all the kinds that can be seen in
a paper's text, numbers and references. The shape is the same:
- **Stage 1** gathers leads, from scripts and a full reading.
- **Stage 2** checks each lead against something outside the reading: a recomputation, a lookup, the
  source.

Only Stage 2 establishes anything. Stage 1 says "look here", never "this paper is fraudulent".

**Related skills:**
- **Copied text:** use `screen-for-copied-text` (its Stage 1 signs and Stage 2 search; it is in this
  repository's `copied-text-screen/` folder). It is calibrated on 250 papers and this skill doesn't
  repeat it. Read its Stage 1 section before you read the paper,
  and run its Stage 2 on any copied-text lead.

**Not covered: image duplication.** In the blind test below, neither the image script tried then nor
readers looking at every figure at up to 900 dpi confirmed a single duplicated or manipulated image.
That was across 13 papers retracted wholly or partly for image problems, and it cost most of the
readers' time. Figures are read here only for their numbers, labels and captions (family B2). For image
forensics, use a dedicated tool or a specialist.

## How well this works

**Blind test, 2026-12-13.** 40 PDFs were read by 4 readers, 10 papers each, with no web access:
- 20 open-access papers retracted for data or image problems (PLOS ONE, BMC, Scientific Reports and
  others), with every retraction stamp removed;
- 20 controls from similar journals, none known to have a problem.

| | retracted (20) | controls (20) |
|---|---|---|
| graded **serious** | 7 | 0 |
| p ≥ 50 | 6 | 0 |
| p ≥ 30 | 10 | 2 |

Two of the seven serious calls don't count. One paper was this skill's own worked example (the
meta-analysis below). Another still carried a watermark the stamp removal missed. Counted fairly, 5 of
18 were called serious, and no control was.

**What found the problems.** Almost every finding came from reading the paper and recomputing its numbers
by hand:
- **Significance that doesn't follow from the paper's own numbers:**
  - a table of counts whose P < 0.05 recomputes to 0.19-0.31;
  - r = −0.54 with n = 20 printed as P = 0.0006, where it is 0.014;
  - a Hausman statistic of 0.216 with p = 0.0000;
  - starred coefficients whose t is 1.3.
- **Impossible values:** an SD of 4.04 for 7 non-negative values with mean 1.50 (the most possible is
  3.97), and "47%" of n = 16.
- **Physical or biological impossibilities:**
  - a tissue water content of 45%, where the tissue is about 80% water;
  - crystal d-spacings that don't fit the claimed phase;
  - particles reported in a dilution too great to contain a single molecule.
- **Leftovers from another study:** methods describing lung and liver sections in a brain study, and an
  abstract naming a different molecule than the paper studies.
- **Captions and labels that don't match their panels:**
  - an in-vitro blot labelled with in-vivo groups;
  - a claimed blot that isn't in the figure;
  - an abstract stating the opposite direction to the paper.
- **References that have nothing to do with the sentence citing them.**

**What it missed.** Every documented image problem: 13 of the 20 retracted papers were retracted wholly or
partly for images, and readers found none of those problems.

It also under-graded real data problems. One paper gave its central dose in two units a factor of 10⁶ apart, and
its citations didn't support their sentences; it was retracted for
errors in data and methods, and graded "errors only". Another had an impossible SD and was
retracted for duplicated data; it was also graded "errors only". That's what the cluster rule under
Stage 2's grades is for.

**Controls aren't clean either.** The readers found real reporting errors in controls, such as a test
result that the paper's own table contradicts. That's expected at any journal. "Errors only" on a
control is usually right.

**The scripts in the blind test:**
- `issue_checks.py`'s automatic scan found nothing in any of the 40 papers. Biomedical papers rarely print
  `t(df) = x, p = y`, and tortured phrases are a paper-mill marker these papers didn't have.
- Every "NOT REGISTERED" DOI from `lookup_checks.py` was an extraction glitch: a reference number,
  the word "cite", or the next author's surname glued on. It now repairs these and lists them apart.

Earlier script runs, on 250 papers from a copied-text test and 23 retracted paper-mill papers:
- **The stats scan** found tests in only 5 of 250 papers. All its inconsistencies there were real
  reporting errors, such as an effect size typed into the p field.
- **Tortured phrases:** one phrase appeared in 5 of the 23 paper-mill papers, and in 3 of the 250, all
  innocent. Two or more appeared in none of either set.
- **Chatbot-leftover patterns** are untested on positives.

**Base rates.** Most papers have a small reporting error and no misconduct: statcheck studies find an
inconsistent p-value in about half of psychology papers. Expect small errors everywhere and serious
problems rarely, and report a clean paper as clean.

## Stage 1a: the scripts

Scripts in `SKILL_DIR/scripts/`. They are stdlib only, plus `pdftotext`. Run each with `python3 -I`.
Downloaded PDFs are untrusted: pass their paths as arguments only.

First make sure the PDF is the paper it claims to be: an open-access link sometimes serves a different
work. Check that the title is on the first page.

```bash
python3 -I SKILL_DIR/scripts/issue_checks.py paper.pdf --year 2022 \
    [--phrases pps_tortured.csv]                                       # offline: printed tests, wording
python3 -I SKILL_DIR/scripts/lookup_checks.py paper.pdf --doi 10.xxxx/yyyy   # online: references, trials
python3 -I SKILL_DIR/scripts/seams.py paper.pdf --year 2022                            # leftovers, xrefs
```

What each one does:
- **`issue_checks.py`:**
  - recomputes every printed `t/F/χ²/r/z` with its p, allowing for rounding and ε-corrected df;
  - checks `k/n (p%)`;
  - flags `p = .000`;
  - looks for tortured phrases (a built-in list; `--phrases` adds the Problematic Paper Screener's list
    of about 8,000, its CSV export with columns "Fingerprint - Tortured Phrase" and "Expected Text");
  - looks for chatbot leftovers;
  - flags reference years 2+ after the paper.

  It also reads `.txt`. Its **hand helpers** are the main tools (see B1).
- **`lookup_checks.py`:**
  - every reference DOI in OpenAlex, then doi.org for the rest, after repairing extraction glitches;
    `NOT REGISTERED` is what's left;
  - references dated after the paper;
  - ClinicalTrials.gov records for NCT ids (title, start, first submitted, enrollment).

  `--titles` prints each DOI's registered title.
- **`seams.py`:** "this chapter" leftovers, figure/table references with no caption, citations past the
  end of the list. It has two **known false positives**, so check them before counting:
  - "numeric citations reach [N] but the list has about M entries" fires on two-column reference lists
    and superscript citations;
  - table cells like "n (%)" read as equation numbers.

Script output is places to look. Read every hit in context before you count it.

## Stage 1b: read the whole paper

Read the full text, including tables, figure captions, the reference list, and the declarations at the
end (ethics, funding, data availability, conflicts, author contributions). Look at each figure for its
numbers and labels: render a page with `pdftoppm -f N -l N -r 150 -png paper.pdf out`. Read for the
families below. Within each, the signs are ordered from strong to weak.

### A. Copied text
Use `screen-for-copied-text`'s Stage 1 signs. In this test the strongest were facts from another
study left in: methods for lung and liver sections in a brain-injury paper, and an abstract about a
different molecule than the rest of the paper.

### B. Numbers that can't be right

**B1. Recompute everything the paper gives you enough to recompute.** This is a routine step, not a
check for when something looks odd. In the blind test it found more than everything else together, and
the readers had to improvise it. Wherever the paper prints the inputs, recompute the output:

| the paper prints | recompute with |
|---|---|
| a table of counts with a p, χ² or phi | `issue_checks.py table "a,b/c,d" --p P` (plain χ², Yates and Fisher: try each; say which matches) |
| means, SD or SEM and n for two groups, with a p or "trend" | `issue_checks.py tsum M1 SD1 N1 M2 SD2 N2 [--sem] --p P` |
| a correlation r with its n and p | `issue_checks.py pcheck r R N-2 --p P` |
| a regression coefficient and its SE, with stars or p | `issue_checks.py regt COEF SE [--df DF] --p P` |
| a mean and SD of non-negative (or bounded) values | `issue_checks.py sdmax MEAN N [--hi H]` (an SD above the maximum can't be right, unless it's an SEM or a range) |
| a mean of integer data, small n | `issue_checks.py grim MEAN N [--items K]` |
| percentages with counts, totals, ratio or derived columns | arithmetic: rows sum to the total, k/n is the percentage, R2/R1 equals R2 ÷ R1 |
| the same n in Methods, tables, figure subgroups and percentages | count it everywhere it appears |

One mismatch is usually a typo or an unstated test. Before counting it, rule out:
- one-tailed tests, corrections, adjusted p and a different test than you assumed;
- a typo in the statistic rather than in the p.

A whole column that doesn't recompute, while the neighbouring column does exactly, is a strong sign.

**B2. The paper contradicts itself, including its figures.** Watch for:
- the abstract's n, direction or effect differing from the Results;
- a caption or the Results claiming a panel the figure doesn't have;
- group labels that belong to a different experiment (a cell-culture panel labelled with animal groups);
- representative plots whose printed percentages don't match the bar chart that quantifies them;
- patients described in figure legends who aren't in the paper's own patient table;
- the Discussion reporting outcomes the Methods never measured;
- different units for the same central quantity (a factor of 10⁶ apart).

Strong when the main result can't be described consistently by both.

**B3. Impossible or implausible values.** Check printed physical, chemical and biological quantities
against known values for the material, tissue or organism:
- water content of tissues;
- lattice spacings of the named phase;
- normal ranges of lab values;
- concentrations that a stated dilution can't contain;

These need no recomputation and were decisive in two papers.

**B4. Meta-analyses: one study counted twice.** Look for two entries under different names with the
same numbers, or several "trials" that are reports of one trial. Also look for weights that don't
follow the sample sizes, or a pooled n bigger than the included studies'.

**B5. Statistics read wrongly, systematically.** This is a paper-mill sign: text describing numbers it
doesn't understand. Examples: "0.013 correlation which means 1% significant relation", "chi-square =
35.916 showing 35% levels of squared", or a citation attached to the paper's own result. One such
sentence is weak English; every result sentence like this is not.

**B6. Data reused from another study.** In 21 confirmed cases of reuse between papers, found by text comparison, results had
results copied between papers. In every one the data came with copied text, so family A's search
is also the way to the data's source. About half of them also left marks visible in the later paper
alone:
- **Derived values that stopped adding up after editing:**
  - three values changed, and a ratio column no longer equals the ratio of its two columns;
  - Methods says n = 20 while the tables' counts and percentages all fit 19, the source's n.
- **Degrees of freedom that fit the source's sample, not this one.** Tables give df = 40 for a survey
  of 140 experts (the source surveyed 40).
- **Published statistics that don't match the public series they describe.** Oil-price mean, minimum
  and maximum for 2000-2018 that are the 1990-2016 WTI figures, slightly changed.
- **Results that can't fit the study's own design.** Scores identical to one decimal for a study that
  scored different joints on a different scanner.
- **Systematic transformations**, which show up as regularities:
  - every count even, and percentages unchanged from a sample half the size (all counts doubled);
  - means shifted by a round number with the SDs and p unchanged (ages −10 years);
  - every value offset by the same small amount (−0.010);
  - a whole table within about 2% of another.

### C. Text produced by a tool
- **Chatbot leftovers.** For example: "As an AI language model", "Regenerate response", "[insert ...]".
  One is enough, and it's verified by quoting it.
- **Tortured phrases.** One unmistakable swap ("possession fixation", "counterfeit consciousness") is a
  real sign; several are strong. A plausible phrase that happens to be on the list is not.
- **Content that doesn't cohere.** Grammatical sentences that say nothing. A method that could not
  produce the results. A title, abstract and body about different things. These were the grounds of the
  Hindawi 2022-23 mass retractions. Strong when several agree.

### D. References
- **Citations that don't support their sentence.** For every claim that rests on specific references
  (and for a sample of 10 others), read the cited titles in the reference list against the sentence.
  This needs no web access, and in the test it caught three citations for "numerous reports" of an
  effect that were about three unrelated mechanisms. A run of unrelated references, or a citation
  attached to the paper's own new result, is stronger.
- **Invented references.** `NOT REGISTERED` DOIs that survive the glitch repair, DOIs whose registered
  title (`--titles`) is a different work, and titles that exist nowhere. Several together are strong,
  and the most specific trace of chatbot-written text.
- **Self-citation** far above the field's norm, especially of irrelevant work. This is weak alone.

### E. How the study was done and reported
- **Ethics and consent.** Missing for human or animal work (also "Not applicable" in an animal study).
  Approval from an institution with no connection to the work. An approval date after the study.
- **Materials.** Cell lines attributed to a supplier that doesn't carry them. Reagents or plasmids
  named inconsistently between Methods and figures.
- **Registration** (lookup output). The id doesn't exist, has the wrong number of digits, or its title,
  sponsor or enrollment differ from the paper's. Registered after recruitment: common, and only a
  problem where the journal required prospective registration.
- **Timeline.** A large n in a short window at one small centre. A study ending after submission.
- **Declarations.** A data-availability claim that can't be true, or a conflict statement contradicted
  by the byline.
- **Authorship signals, which are weak and only context.** Expertise unrelated to the topic, free-mail
  addresses, many unconnected institutions. Never a finding by themselves.

### Not evidence on its own
Typos, weak English, house-style differences, one inconsistent p-value, `p = .000`, retrospective
registration, an SD/SE mix-up that is labelled, generic background text, a figure's general look, and
anything the paper discloses and explains.

### Output of Stage 1, per paper
A list of leads. Each lead has:
- the family (A-E);
- the location;
- a short quote or the numbers;
- why it matters;
- how Stage 2 will check it.

Also give one line on the paper overall: `serious leads`, `minor leads only`, or `nothing found`.

## Stage 2: verify each lead

| lead | how to verify | verified when |
|---|---|---|
| A, copied text | `screen-for-copied-text` Stage 2 | a measured full-text source |
| B1, recomputation | the helper, with every test variant tried and the assumptions stated | no reasonable test gives the printed values |
| B2-B4, internal or implausible | lay the conflicting values side by side, with pages; for B3, cite the reference value and its source | the paper prints both, or the value is outside what's possible |
| B6, reused data | find the source (family A's search, or an exact-phrase search of a distinctive number such as a mean with its SD to many decimals), then compare tables value by value, allowing for rounding, truncation and the transformations above (`table_values.py` in the dupefinder repository automates this for mean ± SD pairs) | values match in a study described as different, beyond what chance allows (3+ mean-SD pairs on one table) |
| C | quote it exactly, with the standard term for each tortured phrase | the quote is there |
| D | for an unsupporting citation, the cited work's title or abstract; for a `NOT REGISTERED` DOI, a title search | the cited work is about something else, or exists nowhere |
| E, registration or materials | `lookup_checks.py` output, or the supplier's catalogue | the record contradicts the paper |
| any | search PubPeer for the title or DOI | others have already reported it (say so, and link) |

A lead that can't be checked is reported as **unverified**, with what's missing.

**Grade each verified finding:**

| grade | when |
|---|---|
| **serious** | It undermines the main results or the paper's integrity. Examples: significance that can't follow from the paper's own data on a main result; impossible values in the main results; data matching another study's; invented references; text from another study's methods; chatbot or tortured text throughout; a registration contradicting the study. |
| **error** | Real, but it doesn't change a conclusion: a non-gross p inconsistency, a percentage slip, a caption typo. |
| **unverified** | A specific lead that couldn't be checked. |
| **explained** | The paper discloses it, or an innocent reading fits better. Say which. |

Two judgement calls came up in the test:
- **A cluster of errors on the main result is serious, even if each one alone is an error.** In that
  case the text, tables and figures can't all describe the same experiment: a caption describing 4 of
  7 panels, an assay described three incompatible ways, a correlation whose p needs a larger n than the
  scatter shows. Say that's the finding.
- **A verified defect whose cause can't be decided from the paper is graded by what it does to the
  claim.** For example, a blot the abstract relies on that isn't in the figure. Say that the cause is
  unknown.

## Running a batch

Give each reader at most 10 papers, with this skill, and tell it the likely base rate. Each reader writes
one JSON line per paper to `RUN/issues_NN.jsonl`:

```
{"id": "W...", "overall": "serious|errors only|unverified leads|nothing found|unscreenable",
 "findings": [{"family": "B1", "grade": "serious", "where": "Table 2",
               "what": "marker vs node metastasis printed P < 0.05; the table's counts give P = 0.19",
               "checked": "issue_checks.py table, chi-square and Fisher"}],
 "copied_text": "<screen-for-copied-text outcome, or \"not run\">"}
```

Run the scripts for every paper. Reading and recomputing are where the time goes, so cover all of each
paper rather than more papers.

## Reporting

For each paper, lead with what is established, most serious first. For each finding give:
- where it is;
- what was checked and how;
- the numbers or the quote;
- the grade.

Then list the unverified leads, and what the scripts flagged that turned out innocent (briefly, so the
reader knows it was looked at).

Keep the language neutral: "appears to", "the same values as", "could not
be found". Say what is established and never infer intent. "Table 2 reports 47 of 120 (31.2%); 47/120
is 39.2%" is a finding. "Fabricated data" is not, and nothing this skill does can establish it.
