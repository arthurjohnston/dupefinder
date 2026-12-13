# Screening papers for integrity problems with an AI agent

Can an AI agent read one academic paper and find what is wrong with it: statistics that don't follow
from its own data, impossible values, contradictions between its parts, invented or irrelevant
references? This skill generalises the copied-text screen (`../copied-text-screen/`) from copied text
to the other problems that can be seen in a paper's text, numbers and references.

We tested it blind on 40 papers. The answer is a qualified yes. The agent rarely calls a sound paper
seriously flawed (0 of 20 controls). It catches about a quarter to a third of papers retracted for data
problems, mostly by recomputing their numbers by hand. It does not find image duplication, and the
skill no longer tries.

It needs an agent that can read files and run commands (we used Claude Code), Python 3 with no extra
packages, and `pdftotext` (poppler-utils). `lookup_checks.py` needs network access.

| Path | What it is |
|---|---|
| `screen-paper-for-issues/SKILL.md` | The method, written as an agent skill. Read it as a human too. |
| `screen-paper-for-issues/scripts/issue_checks.py` | Recomputes printed tests; hand helpers for χ²/Fisher from counts, t from summary statistics, the largest possible SD, GRIM, regression t; tortured phrases; chatbot leftovers |
| `screen-paper-for-issues/scripts/lookup_checks.py` | Reference DOIs that don't exist (after repairing extraction glitches), references dated after the paper, ClinicalTrials.gov records |
| `screen-paper-for-issues/scripts/seams.py` | Leftovers from other documents, references to missing figures, citations past the end of the list |
| `prompts/blind_reader.md` | The exact prompt used for the blind test |

**To use it with Claude Code,** copy `screen-paper-for-issues/` and `../copied-text-screen/screen-for-copied-text/`
into `~/.claude/skills/` (or a project's `.claude/skills/`). The first hands copied-text leads to the
second. Then ask, for example, "check this paper for problems". With another agent, give it `SKILL.md`
as instructions.

## How it works

Two stages, as in the copied-text screen:

1. **Read and recompute.** The agent runs three small scripts, then reads the whole paper. It
   recomputes every statistic the paper gives enough to recompute, and lists leads in five families:
   - copied text;
   - numbers that can't be right;
   - text produced by a tool;
   - references;
   - how the study was done and reported.
2. **Verify.** Each lead is checked against something outside the reading: a recomputation with every
   reasonable test tried, the paper's two conflicting values side by side, a known physical value, a
   reference lookup, the source. Findings are graded **serious**, **error**, **unverified** or
   **explained**.

## What found problems

In the blind test, nearly every real finding came from reading and recomputing, not from the automatic
checks:

- **Significance that doesn't follow from the paper's own numbers.** A table of counts whose
  P < 0.05 recomputes to 0.19. A correlation printed as P = 0.0006 that is 0.014 at its stated n. A
  test statistic of 0.216 with p = 0.0000. Starred coefficients whose t is 1.3.
- **Impossible values.** An SD larger than any set of non-negative values with that mean and n can
  have. A percentage no whole count of the sample gives.
- **Physical and biological impossibilities.** A tissue water content far below the tissue's known
  value. Crystal lattice spacings that don't fit the phase named.
- **Leftovers from another study.** Methods for lung and liver sections in a brain study.
- **Captions and labels that don't match their panels.** A blot the abstract relies on that isn't in
  the figure. A cell-culture panel labelled with animal groups.
- **References that don't support their sentence**, found offline by reading the cited titles.

The skill also carries what was learned from 21 confirmed cases of results copied between papers. In
every one the data came with copied text. About half also left marks visible in the later paper
alone: a derived column that stopped adding up after edits, degrees of freedom fitting the source's
sample size, every count even after doubling, public statistics that don't match the public data.

## Results

The blind test was run on 2026-12-13. Four readers each took 10 papers, with no web access:
- **20 positives:** open-access papers retracted for data or image problems (PLOS ONE, BMC, Scientific
  Reports and others), with every retraction stamp removed from the PDF;
- **20 controls:** from similar journals, none known to have a problem.

| | retracted (20) | controls (20) |
|---|---|---|
| graded **serious** | 7 | 0 |
| reader's p ≥ 50 | 6 | 0 |
| reader's p ≥ 30 | 10 | 2 |

Two of the seven serious calls are contaminated. One paper was a worked example in the skill as
tested. One still carried a watermark that the stamp removal missed. Counted fairly, 5 of 18
positives were graded serious, and no control was.

**Images.** 13 of the positives were retracted wholly or partly for image problems. Neither an image
script nor readers comparing every figure at up to 900 dpi confirmed any of the documented image
problems. That work took most of the readers' time, so it was removed from the skill.

**The automatic checks.**
- The scan for printed tests, tortured phrases and chatbot text found nothing in the 40 papers.
  Biomedical papers rarely print `t(df) = x, p = y`. In earlier runs it found tests in 5 of 250
  mixed papers, and each inconsistency there was a real reporting error.
- One tortured phrase turned up in 5 of 23 retracted paper-mill papers, and in 3 of 250 others, all
  innocent.
- Every "DOI not registered" in the test was an extraction glitch. The script now repairs these
  before reporting.

## Limits

- **Recall is low on data problems that need the raw data.** Most retracted papers were retracted on
  evidence (raw images, lab records, investigations) that the PDF doesn't contain.
- **It under-grades.** Two positives had real findings (a central quantity given in two units 10⁶
  apart; an impossible SD) and were graded "errors only". The skill now says that a cluster of errors
  on the main result is serious.
- **Small numbers, one test.** 40 papers, no held-out test yet, and the skill was revised from this
  test's results. The figures above describe the version tested, not the revised one.
- **Controls aren't verified clean.** The readers found ordinary reporting errors in several, which
  is expected.
- **Offline test.** Readers had no web access, so copied-text and reference leads stayed unverified.
  With the web, Stage 2 can settle more of them.
- **Same model throughout.** One model family (Claude) did the screening. The positives were
  established by journals' retractions.
- **Base rate.** Half of this test set was retracted. In ordinary journal output serious problems are
  rare, so read every lead sceptically and report a clean paper as clean.

---

*Run in December 2026. Paper titles and DOIs are left out on purpose: a public document shouldn't
name papers as flawed without the full evidence beside each one.*
