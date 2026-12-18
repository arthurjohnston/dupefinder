#!/usr/bin/env python3
"""Unit tests for extract_papers.py's references-section split: every heading shape here was found on a real
paper whose reference list the old exact-word match missed (tested against OpenAlex's GROBID parses, 2026-12-18)."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

import extract_papers as ep  # noqa: E402

BODY = ["Introduction", "Some body text about the study.", "More body text.", "Results were good.",
        "Discussion of the results.", "Conclusion line."]
REFS = ["[1] A. Smith, J. Phys. 1, 2 (2001).", "[2] B. Jones, Nature 3, 4 (2002).", "[3] C. Lee, Science 5, 6 (2003)."]


def split(lines):
    i = ep.find_references_split(lines)
    return None if i is None else lines[ep.ref_start(lines, i):]


class TestReferencesHeading(unittest.TestCase):
    def test_bare_heading(self):
        self.assertEqual(split(BODY + ["References"] + REFS), REFS)

    def test_heading_shapes_found_on_real_papers(self):
        for h in ("8. References", "7. REFERENCES", "VII. REFERENCES", "References:", "References:-",
                  "Literature Cited", "R E F E R E N C E S", "Referências", "Bibliografía"):
            with self.subTest(heading=h):
                self.assertEqual(split(BODY + [h] + REFS), REFS)

    def test_heading_wrapped_onto_two_lines(self):
        self.assertEqual(split(BODY + ["Literature", " Cited"] + REFS), REFS)

    def test_last_heading_wins(self):
        lines = ["References"] + BODY + ["References"] + REFS
        self.assertEqual(split(lines), REFS)

    def test_heading_words_inside_a_line_do_not_split(self):
        for line in ("2.1. Reference Fixed Relative to the Rotating Field", "see references above",
                     "Reference", "References to earlier work are given below."):
            with self.subTest(line=line):
                self.assertIsNone(ep.find_references_split(BODY + [line] + BODY))


class TestUnheadedNumberedList(unittest.TestCase):
    def test_list_with_no_heading_keeps_its_first_entry(self):
        self.assertEqual(split(BODY + REFS), REFS)

    def test_needs_2_and_3_after_1(self):
        self.assertIsNone(ep.find_references_split(BODY + ["[1] showed that this works."] + BODY))

    def test_not_in_first_half(self):
        lines = REFS + BODY * 3
        self.assertIsNone(ep.find_references_split(lines))


if __name__ == "__main__":
    unittest.main()
