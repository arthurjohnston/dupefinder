"""gi_lead_score.py's inputs (publisher group, copying side, book DOIs, hubs, missing values) and gi_score_pool.py's
shared-author and open-access checks: the parts that silently change a probability if they go wrong."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "general_index"))
import gi_lead_score as g  # noqa: E402
import gi_score_pool as sp  # noqa: E402

TOP = "10.1016/j.cell.2011.02.013"        # Elsevier: one of the top 7
MAJOR = "10.1021/ja000001"                # ACS: a major publisher, not top 7
MDPI = "10.3390/su12010001"               # 'debatable': not major (gi_preprints.ENABLED_GROUPS)
EXCLUDED = "10.1016/j.matpr.2020.01.001"  # Materials Today: Proceedings, promote=no
OTHER = "10.9999/x"


def row(**kw):
    base = {"abstracts": "not checked", "pct_a": 50, "pct_b": 20, "shared": 100, "shared_common": 10, "tot_a": 1000,
            "tot_b": 2000, "pub_group": "", "book": 0, "hub": 3, "year_gap": 2, "same_journal": 0, "title_sim": 0.4,
            "meta_2022": 0}
    base.update(kw)
    return base


class TestGroup(unittest.TestCase):
    def test_groups(self):
        self.assertEqual(g.group(TOP), "top")
        self.assertEqual(g.group(MAJOR), "major")
        self.assertEqual(g.group(OTHER), "")

    def test_debatable_publisher_is_not_major(self):
        # pair_priority() leaves MDPI, Frontiers, Hindawi out; the score has to agree
        self.assertEqual(g.group(MDPI), "")

    def test_excluded_venue_is_neither(self):
        self.assertEqual(g.group(EXCLUDED), "")


class TestPairExtra(unittest.TestCase):
    def test_copying_side_is_the_later_paper(self):
        info = {TOP.lower(): (2010, False), OTHER: (2015, False)}
        self.assertEqual(g.pair_extra(info, TOP, OTHER)["pub_group"], "")      # OTHER is later
        info = {TOP.lower(): (2015, False), OTHER: (2010, False)}
        self.assertEqual(g.pair_extra(info, TOP, OTHER)["pub_group"], "top")

    def test_order_unknown_takes_the_more_prestigious_side(self):
        info = {MAJOR: (2012, False), TOP.lower(): (2012, False)}
        self.assertEqual(g.pair_extra(info, MAJOR, TOP)["pub_group"], "top")

    def test_given_years_fill_in_for_missing_openalex_years(self):
        self.assertEqual(g.pair_extra({}, TOP, OTHER, 2015, 2010)["pub_group"], "top")

    def test_book_on_either_side(self):
        info = {TOP.lower(): (2010, False), OTHER: (2015, True)}
        self.assertEqual(g.pair_extra(info, TOP, OTHER)["book"], 1)


class TestBookDoi(unittest.TestCase):
    def test_isbn_like_dois(self):
        for d in ("10.1007/978-3-540-1_2", "10.1385/1-59259-169-8:945", "10.1007/bfb0118026",
                  "10.1007/0-306-47114-0_32", "10.1002/9783527621385.ch8"):
            self.assertTrue(g.BOOK_DOI.search(d), d)

    def test_journal_doi(self):
        self.assertFalse(g.BOOK_DOI.search(TOP))


class TestHubAndFeatures(unittest.TestCase):
    def test_hub_cutoff(self):
        self.assertFalse(g.is_hub(row(hub=g.HUB_MAX)))
        self.assertTrue(g.is_hub(row(hub=g.HUB_MAX + 1)))
        self.assertFalse(g.is_hub(row(hub="")))

    def test_training_file_strings_and_dicts_give_the_same_features(self):
        as_text = {k: str(v) for k, v in row().items()}
        self.assertEqual(g.features([row()]).tolist(), g.features([as_text]).tolist())

    def test_missing_values_are_minus_one_not_zero(self):
        # 0 is a real year gap and a real "not the same journal"
        f = g.features([row(year_gap="", same_journal="", title_sim="")])[0]
        self.assertEqual(list(f[12:15]), [-1.0, -1.0, -1.0])
        f = g.features([row(year_gap=0, same_journal=0)])[0]
        self.assertEqual(list(f[12:14]), [0.0, 0.0])

    def test_score_leaves_hubs_out(self):
        class Fitted:
            def predict_proba(self, X):
                import numpy as np
                return np.tile([0.7, 0.3], (len(X), 1))
        self.assertEqual(g.score([row(), row(hub=500), row()], Fitted()), [0.3, None, 0.3])


class TestSharedAuthor(unittest.TestCase):
    def by(self, **papers):
        return {d: (set(ids), {sp.norm_name(n) for n in names if len(sp.norm_name(n).split()) >= 2})
                for d, (ids, names) in papers.items()}

    def test_shared_id(self):
        by = self.by(a=(["A1", "A2"], ["Ann Lee"]), b=(["A2"], ["Bo Kim"]))
        self.assertEqual(sp.shared_author(by, "a", "b"), "id")

    def test_same_name_under_two_ids(self):
        by = self.by(a=(["A1"], ["José Núñez"]), b=(["B9"], ["jose nunez"]))
        self.assertEqual(sp.shared_author(by, "a", "b"), "name")

    def test_none_shared(self):
        by = self.by(a=(["A1"], ["Ann Lee"]), b=(["B1"], ["Bo Kim"]))
        self.assertEqual(sp.shared_author(by, "a", "b"), "")

    def test_missing_byline_is_unknown_not_no(self):
        by = self.by(a=(["A1"], ["Ann Lee"]))
        self.assertIsNone(sp.shared_author(by, "a", "b"))


class TestOaUrl(unittest.TestCase):
    def test_best_location(self):
        self.assertEqual(sp.oa_url({"best_oa_location": {"pdf_url": "p", "landing_page_url": "l"}}), "p")
        self.assertEqual(sp.oa_url({"best_oa_location": {"landing_page_url": "l"}}), "l")

    def test_open_access_block(self):
        self.assertEqual(sp.oa_url({"best_oa_location": None, "open_access": {"is_oa": True, "oa_url": "u"}}), "u")

    def test_closed(self):
        self.assertEqual(sp.oa_url({"best_oa_location": None, "open_access": {"is_oa": False, "oa_url": None}}), "")
        self.assertEqual(sp.oa_url({}), "")


if __name__ == "__main__":
    unittest.main()
