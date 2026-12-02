#!/usr/bin/env python3
"""Unit tests for table_values.py: reading mean/SD pairs off a page's words, the rounding-tolerant
match, and the per-page count that decides a shared table.

The values are GI-660's and GI-971's own (the two cases the module was written for), so the tests pin
the shapes that made those cases invisible to the shingle matcher: the same values with a different n
(GI-660), and values re-rounded or truncated to one decimal and printed "mean (SD)" instead of
"mean ± SD" (GI-971). No PDF is opened; word tuples are built by hand in PyMuPDF's get_text("words")
shape.
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

import table_values as tv  # noqa: E402


def words(*lines):
    """get_text("words") tuples for lines of space-separated words, one line per 12pt, words 30pt apart."""
    out = []
    for y, line in enumerate(lines):
        for x, w in enumerate(line.split()):
            out.append((x * 30.0, y * 12.0, x * 30.0 + 25, y * 12.0 + 10, w, 0, y, x))
    return out


class TestRoundingEqual(unittest.TestCase):
    def test_same(self):
        self.assertTrue(tv.rounding_equal("6.1", "6.1"))

    def test_rounded(self):   # GI-971: 150.07 printed 150.1
        self.assertTrue(tv.rounding_equal("150.07", "150.1"))
        self.assertTrue(tv.rounding_equal("150.1", "150.07"))

    def test_truncated(self):   # GI-971: 34.353 printed 34.3, 86.85 printed 86.8
        self.assertTrue(tv.rounding_equal("34.353", "34.3"))
        self.assertTrue(tv.rounding_equal("86.85", "86.8"))

    def test_different(self):
        self.assertFalse(tv.rounding_equal("150.07", "150.2"))
        self.assertFalse(tv.rounding_equal("6.1", "6.2"))
        self.assertFalse(tv.rounding_equal("34.353", "34.5"))

    def test_middle_dot(self):
        self.assertTrue(tv.rounding_equal("6·1", "6.1"))


class TestPairEqual(unittest.TestCase):
    def test_both_must_match(self):
        a = tv.ValuePair("8.3", "9.4", ())
        self.assertFalse(tv.pair_equal(a, tv.ValuePair("8.3", "6.4", ())))   # GI-660 BME: same mean, other SD
        self.assertTrue(tv.pair_equal(a, tv.ValuePair("8.30", "9.42", ())))

    def test_counts_dont_count(self):   # "3 (2)" is a count and range, coincides constantly
        self.assertFalse(tv.pair_equal(tv.ValuePair("3", "2", ()), tv.ValuePair("3", "2", ())))
        self.assertFalse(tv.pair_equal(tv.ValuePair("3", "2.16", ()), tv.ValuePair("2.9", "2.2", ())))


class TestPageValuePairs(unittest.TestCase):
    def test_plus_minus_and_parentheses(self):
        got = tv.page_value_pairs(words("Synovitis 6.3 ± 3.4 0.71", "Systolic 150.1 (34.3) 0.6913"))
        self.assertEqual([(v.mean, v.sd) for v in got], [("6.3", "3.4"), ("150.1", "34.3")])

    def test_joined_glyphs(self):
        got = tv.page_value_pairs(words("Synovitis 6.3±3.4 0.71"))
        self.assertEqual([(v.mean, v.sd) for v in got], [("6.3", "3.4")])

    def test_rects_are_the_pairs_words(self):
        got = tv.page_value_pairs(words("Synovitis 6.3 ± 3.4 0.71"))
        self.assertEqual(len(got[0].rects), 3)   # "6.3", "±", "3.4", not the label or the P value
        self.assertEqual(got[0].rects[0][0], 30.0)

    def test_percentages_and_p_values_alone_arent_pairs(self):
        got = tv.page_value_pairs(words("Male 21 (52.5%) 0.5491", "P 0.001"))
        self.assertEqual([(v.mean, v.sd) for v in got], [])


class TestLoosePairs(unittest.TestCase):
    def test_lost_plus_minus(self):   # GI-23's later article: the "±" isn't in the text layer
        got = tv.page_value_pairs(words("Values are mean S.E.M", "Hb 11.8 0.12 9.2 0.17*"))
        self.assertEqual([(v.mean, v.sd, v.loose) for v in got],
                         [("11.8", "0.12", True), ("0.12", "9.2", True), ("9.2", "0.17", True)])

    def test_separate_columns(self):   # GI-438: "Mean  Std. deviation" columns, n before them
        got = tv.page_value_pairs(words("Method N Mean Std. deviation", "DHS 15 66.667 13.84437"))
        self.assertIn(("66.667", "13.84437"), [(v.mean, v.sd) for v in got])

    def test_only_on_a_page_that_reports_sds(self):
        self.assertEqual(tv.page_value_pairs(words("Model B 0.784 0.534")), [])

    def test_not_from_a_printed_pairs_words(self):
        got = tv.page_value_pairs(words("Synovitis 6.3 ± 3.4 0.71"))
        self.assertEqual([(v.mean, v.sd, v.loose) for v in got], [("6.3", "3.4", False)])

    def test_rows_by_geometry(self):   # GI-120: a number centred in a merged cell sits half a line low
        ws = [(185, 608.1, 202, 618.6, "36.9"), (269, 602.7, 281, 613.2, "3.1"), (311, 602.7, 325, 613.2, "69.9"),
              (185, 625.0, 202, 635.5, "38.7"), (269, 625.0, 281, 635.5, "3.6")]
        got = tv.loose_pairs(ws)
        self.assertEqual([(v.mean, v.sd) for v in got], [("36.9", "3.1"), ("3.1", "69.9"), ("38.7", "3.6")])

    def test_bloated_boxes(self):   # GI-566 under PyMuPDF 2.x: 10pt digits in 56pt boxes, rows 14pt apart
        ws = [(400, 49.6, 418, 105.4, "2.80"), (512, 49.6, 527, 105.4, "9.4"),
              (400, 63.6, 413, 119.4, "1.2"), (512, 63.6, 531, 119.4, "10.3")]
        self.assertEqual([(v.mean, v.sd) for v in tv.loose_pairs(ws)], [("2.80", "9.4"), ("1.2", "10.3")])

    def test_a_word_counts_once(self):   # "36.9 3.1 69.9 6.7": 36.9/3.1 and 69.9/6.7, not 3.1/69.9 as well
        a = tv.page_value_pairs(words("Mean ± SD", "36.9 3.1 69.9 6.7"))
        b = tv.page_value_pairs(words("Mean ± SD", "36.9 3.1 69.9 6.7"))
        self.assertEqual([(x.mean, x.sd) for x, _ in tv.match_pages(a, b)], [("36.9", "3.1"), ("69.9", "6.7")])

    def test_small_numbers_need_two_significant_digits(self):   # unrelated papers' "0.3 0.3" vs "0.27 0.27"
        loose = lambda m, s: tv.ValuePair(m, s, (), loose=True)
        self.assertFalse(tv.pair_equal(loose("0.3", "0.3"), loose("0.27", "0.27")))
        self.assertFalse(tv.pair_equal(loose("0.32", "0.03"), loose("0.32", "0.03")))
        self.assertTrue(tv.pair_equal(loose("24.84", "0.17"), tv.ValuePair("24.84", "0.17", ())))
        self.assertTrue(tv.pair_equal(tv.ValuePair("0.9", "0.7", ()), tv.ValuePair("0.94", "0.74", ())))   # printed pairs keep 1


class TestMatchPages(unittest.TestCase):
    # GI-660 Table 2's synovitis row: the earlier's values under n = 19/37, the later's under n = 25/51
    EARLIER = words("Synovitis 6.3 ± 3.4 5.9 ± 2.9 0.71 4.6 ± 2.0 3.7 ± 2.6 0.11",
                    "BME 8.3 ± 9.4 3.7 ± 6.1 0.09")
    LATER = words("Synovitis 6.3 ± 3.4 5.9 ± 2.9 0.60 4.6 ± 2.0 3.7 ± 2.6 0.13",
                  "BME 8.3 ± 6.4 3.7 ± 3.1 <0.001")

    def test_counts_matching_pairs_only(self):
        m = tv.match_pages(tv.page_value_pairs(self.EARLIER), tv.page_value_pairs(self.LATER))
        self.assertEqual([(a.mean, a.sd) for a, _ in m], [("6.3", "3.4"), ("5.9", "2.9"), ("4.6", "2.0"), ("3.7", "2.6")])

    def test_a_value_printed_twice_counts_once(self):
        a = tv.page_value_pairs(words("x 6.3 ± 3.4", "y 6.3 ± 3.4"))
        b = tv.page_value_pairs(words("x 6.3 ± 3.4"))
        self.assertEqual(len(tv.match_pages(a, b)), 1)
        self.assertEqual([len(s) for s in tv.all_matched(a, b)], [2, 1])   # both printings highlighted

    def test_rerounded_table(self):   # GI-971 Table 1's vital signs
        earlier = tv.page_value_pairs(words("SBP 150.07 ± 34.353 147.35 ± 30.132", "DBP 77.05 ± 19.462 77.25 ± 18.749",
                                            "HR 86.85 ± 23.205 82.68 ± 19.091"))
        later = tv.page_value_pairs(words("SBP 150.1 (34.3) 147.4 (30.1)", "DBP 77.1 (19.4) 77.3 (18.7)",
                                          "HR 86.8 (23.2) 82.7 (19.1)"))
        self.assertEqual(len(tv.match_pages(earlier, later)), 6)


class FakePage:
    def __init__(self, ws):
        self.ws = ws

    def get_text(self, kind, sort=False):
        return self.ws


class TestSharedTables(unittest.TestCase):
    def test_threshold_and_one_partner_per_page(self):
        table = "Synovitis 6.3 ± 3.4 5.9 ± 2.9 4.6 ± 2.0 3.7 ± 2.6"
        a = [FakePage(words("text only")), FakePage(words(table))]
        b = [FakePage(words(table)), FakePage(words(table)), FakePage(words("Synovitis 6.3 ± 3.4 5.9 ± 2.9"))]
        got = tv.shared_tables(a, b)
        self.assertEqual([(t.page_a, t.page_b, len(t.pairs)) for t in got], [(1, 0, 4)])   # not also (1, 1)

    def test_two_shared_values_arent_a_table(self):
        a = [FakePage(words("Synovitis 6.3 ± 3.4 5.9 ± 2.9 1.1 ± 0.4"))]
        b = [FakePage(words("Synovitis 6.3 ± 3.4 5.9 ± 2.9 7.7 ± 0.9"))]
        self.assertEqual(tv.shared_tables(a, b), [])


class TestLoadTablesJson(unittest.TestCase):
    def test_missing_file(self):
        self.assertEqual(tv.load_tables_json(Path("/nonexistent/tables.json")), [])
        self.assertEqual(tv.load_tables_json(None), [])

    def test_value_tables_off(self):
        import json, tempfile
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "tables.json"
            self.assertIsNone(tv.value_tables_off(p))   # no file
            self.assertIsNone(tv.value_tables_off(None))
            p.write_text(json.dumps([{"earlier_page": 1, "later_page": 2}]))
            self.assertIsNone(tv.value_tables_off(p))   # a plain list: hand-listed tables, matching stays on
            p.write_text(json.dumps({"no_value_tables": "public statistics", "tables": [{"earlier_page": 1,
                                                                                       "later_page": 2}]}))
            self.assertEqual(tv.value_tables_off(p), "public statistics")
            self.assertEqual(len(tv.load_tables_json(p)), 1)   # hand-listed ones still load beside it

    def test_manual_pages_are_one_based(self):
        a = [FakePage(words("x")), FakePage(words("x")), FakePage(words("SBP 150.07 ± 34.353"))]
        b = [FakePage(words("x")), FakePage(words("x")), FakePage(words("x")), FakePage(words("SBP 150.1 (34.3)"))]
        got = tv.manual_tables([{"label": "Table 1", "earlier_page": 3, "later_page": 4},
                                {"earlier_page": 9, "later_page": 1}], a, b)
        self.assertEqual([(t.page_a, t.page_b, len(t.pairs), t.label, t.manual) for t in got],
                         [(2, 3, 1, "Table 1", True)])   # the out-of-range entry is skipped


# Kahia et al. 2021 (Saudi Arabia) against Xinmin et al. 2022 ("China"): values altered slightly, not re-rounded,
# which rounding_equal() can't see. Their own numbers.
KAHIA_EU = "EUt 115.441 16.803 83.677 148.902"
XINMIN_EU = "EUt 115.43 16.820 83.714 149.904"


class TestNearValues(unittest.TestCase):
    def test_close_values_pair_up(self):
        got = tv.near_values(words(KAHIA_EU), words(XINMIN_EU), 0.01)
        self.assertEqual([(a.mean, b.mean) for a, b in got],
                         [("115.441", "115.43"), ("83.677", "83.714"), ("16.803", "16.820"), ("148.902", "149.904")])
        self.assertTrue(all(a.near and b.near for a, b in got))

    def test_tolerance_bounds(self):   # 148.902 / 149.904 is 0.67% apart
        self.assertEqual(len(tv.near_values(words(KAHIA_EU), words(XINMIN_EU), 0.005)), 3)

    def test_years_counts_and_small_numbers_ignored(self):
        # no decimal point (a year, a count) or under 3 significant digits: too easily equal by chance
        self.assertEqual(tv.near_values(words("1990 2016 0.05 1.3"), words("1990 2016 0.05 1.3"), 0.01), [])

    def test_sign_and_thousands(self):
        got = tv.near_values(words("Ft −1.30 Yt 11,817.6"), words("Ft -1.321 Yt 11,820.0"), 0.02)
        self.assertEqual([(a.mean, b.mean) for a, b in got], [("11817.6", "11820.0"), ("-1.30", "-1.321")])

    def test_one_to_one(self):
        self.assertEqual(len(tv.near_values(words("10.50"), words("10.51 10.52"), 0.01)), 1)


class TestListedValues(unittest.TestCase):
    def test_by_position_in_reading_order(self):
        # 0.501 is printed twice on the earlier page: listed in row order, each listing takes the next printing
        a = words("Lt 0.413 0.501", "EUt 0.658 0.501***")
        b = words("Lt 0.420 0.499", "EUt 0.661*** 0.503***")
        got = tv.listed_values(a, b, [["0.413", "0.420"], ["0.501", "0.499"], ["0.658", "0.661"], ["0.501", "0.503"]])
        self.assertEqual(len(got), 4)
        self.assertEqual(got[1][0].rects[0][1], 0.0)    # first 0.501: row 1
        self.assertEqual(got[3][0].rects[0][1], 12.0)   # second: row 2, stars ignored

    def test_unprinted_value_skipped(self):
        self.assertEqual(len(tv.listed_values(words("0.413"), words("0.420"), [["0.413", "0.420"], ["0.9", "0.8"]])), 1)

    def test_manual_tables_values_set_tolerance(self):
        a, b = [FakePage(words(KAHIA_EU))], [FakePage(words(XINMIN_EU))]
        t, = tv.manual_tables([{"label": "Table 1", "earlier_page": 1, "later_page": 1,
                                "values": [["115.441", "115.43"], ["148.902", "149.904"]]}], a, b)
        self.assertEqual(len(t.pairs), 2)
        self.assertAlmostEqual(t.tolerance, (149.904 - 148.902) / 149.904)   # the largest difference listed

    def test_manual_tables_tolerance(self):
        t, = tv.manual_tables([{"earlier_page": 1, "later_page": 1, "tolerance": 0.01}],
                              [FakePage(words(KAHIA_EU))], [FakePage(words(XINMIN_EU))])
        self.assertEqual((len(t.pairs), t.tolerance), (4, 0.01))


if __name__ == "__main__":
    unittest.main()
