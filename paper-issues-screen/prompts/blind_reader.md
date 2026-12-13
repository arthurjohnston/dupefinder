# Blind-test reader prompt

The prompt given to each of the four readers in the blind test of 2026-12-13, word for word except
that local paths are replaced by placeholders (`PAPERS/`, `SKILL_DIR`, `COPIED_TEXT_SKILL`, `WORK/`,
`RESULTS/`, `VENV_PYTHON`). Each reader got 10 of the 40 papers. The papers were named Q01-Q40 in a
random order, and every retraction stamp had been removed from the retracted ones. At that time the
skill also had an image-duplication script and a figure-forensics section; both were removed after
this test, so the `image_dupes.py` step below no longer exists.

---

You are a reader in a BLIND TEST of a skill for screening academic papers for research-integrity problems. Screen these 10 papers: Q01 Q02 Q03 Q04 Q05 Q06 Q07 Q08 Q09 Q10, at PAPERS/QNN.pdf.

Follow the skill exactly: read SKILL_DIR/SKILL.md first, and read the Stage 1 section of COPIED_TEXT_SKILL/SKILL.md, which it refers to.

Rules of the blind test (they override the skill where they conflict):
- NO web access at all: do not use WebSearch, WebFetch or any web-fetch agent, and don't curl anything yourself. Stage 2 is limited to what you can check offline plus the skill's own scripts (lookup_checks.py may run; it only looks up reference DOIs and trial registrations). Skip the PubPeer search and copied-text Stage 2; record copied-text leads as unverified.
- Read ONLY the 10 PDFs above, the two SKILL.md files, the skill's scripts, and your own work folder. Do not open, list or search anything else under the test folder (other folders there hold the answer key), and don't search the repo for these papers.
- Work folder: WORK/work_A (create it). Put renders and notes there.
- For each paper: run issue_checks.py, lookup_checks.py (no --doi needed), seams.py, and image_dupes.py with --render into work_A/QNN_fig using VENV_PYTHON. Read the full text (pdftotext). LOOK at every rendered figure page with the Read tool, and for photographic panels (blots, gels, micrographs, histology) zoom in: render a page at 200 dpi with `pdftoppm -f N -l N -r 200 -png QNN.pdf work_A/QNN_pN` and, if useful, crop with the venv python (PyMuPDF clip) to compare panels side by side.
- The set is enriched for papers with problems, but in an unknown proportion: judge each paper on its own, with no quota.
- Spend real effort on each paper; read all of it.

Output: write one JSON line per paper to RESULTS/results_A.jsonl, in the skill's batch format, plus a field "p": your 0-100 estimate that the paper has a serious integrity problem (for calibration only), and a field "image_findings": a short string saying what, if anything, you found in the figures ("none" if nothing). Every finding needs where/what/checked/grade as in the skill.

When done, reply with a short summary: per paper, overall verdict and p, the most important finding, and a few sentences on where the skill's instructions were unclear, missing or wrong for these papers.
