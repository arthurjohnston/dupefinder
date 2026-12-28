"""general_index/gi_review_cli.py: the menu, the note, and what gets saved to `reviews`."""
import json
import sqlite3
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "general_index"))

import gi_review_cli as cli  # noqa: E402


def review_db():
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.executescript("""
        create table reviews (review_id integer primary key, doi_a text, doi_b text, pair_lo text, pair_hi text,
            verdict text, note text, reviewed_at text, decision text, type text, severity text,
            unique (pair_lo, pair_hi));
        create table agent_reviews (decision text, type text);""")
    db.executescript(cli.FLAGS_DDL)
    return db


PAIR = {"doi_a": "10.1/A", "doi_b": "10.1/b", "pair_lo": "10.1/a", "pair_hi": "10.1/b"}


class TestVerdict(unittest.TestCase):
    def test_matches_gi_review(self):
        self.assertEqual(cli.verdict_for("cross-author copying"), "copying")
        self.assertEqual(cli.verdict_for("text recycling"), "copying")
        self.assertEqual(cli.verdict_for("same paper"), "same paper")
        self.assertEqual(cli.verdict_for("legitimate reuse"), "legitimate reuse")
        self.assertEqual(cli.verdict_for("boilerplate"), "not copying")
        self.assertEqual(cli.verdict_for("unsure"), "unsure")


class TestMenu(unittest.TestCase):
    def test_most_common_first_counting_both_tables(self):
        db = review_db()
        db.executemany("insert into agent_reviews values (?, ?)", [("no problem", "boilerplate")] * 3)
        db.executemany("insert into reviews (decision, type, pair_lo, pair_hi) values (?, ?, ?, ?)",
                       [("unsure", "unsure", str(i), "x") for i in range(2)])
        choices, counts = cli.ordered_choices(db)
        self.assertEqual(choices[0][:2], ("no problem", "boilerplate"))
        self.assertEqual(choices[1][:2], ("unsure", "unsure"))
        self.assertEqual(choices[2], cli.CHOICES[0])  # unused ones keep the documented order
        self.assertEqual(len(choices), len(cli.CHOICES))

    def test_parse_picks(self):
        self.assertEqual(cli.parse_picks("1 3", 4), [0, 2])
        self.assertEqual(cli.parse_picks("2,2", 4), [1])
        self.assertEqual(cli.parse_picks("", 4), [])
        self.assertIsNone(cli.parse_picks("5", 4))
        self.assertIsNone(cli.parse_picks("x", 4))

    def test_quick_verdict_is_valid(self):
        decision, type_, severity, reason = cli.QUICK
        self.assertIn((decision, type_), [c[:2] for c in cli.CHOICES])
        self.assertIn(severity, cli.SEVERITIES.values())
        self.assertIn(reason, cli.REASONS[decision])

    def test_type_reasons_are_valid(self):
        for type_, reason in cli.TYPE_REASON.items():
            self.assertIn(("no problem", type_), [c[:2] for c in cli.CHOICES])
            self.assertIn(reason, cli.REASONS["no problem"])

    def test_type_is_its_own_reason(self):
        answers = iter(["9"])   # no problem: boilerplate; nothing else may be asked
        saved = cli.ask
        cli.ask = lambda prompt: next(answers)
        try:
            out = cli.review_one({"ai_decision": None, "year_a": 2016, "year_b": 2017}, cli.CHOICES, {})
        finally:
            cli.ask = saved
        self.assertEqual(out, ("no problem", "boilerplate", "none",
                               "the shared text is boilerplate or references", [], False))

    def test_no_reasons_step(self):
        answers = iter(["1", ""])   # problem: cross-author copying, Enter for medium; nothing else may be asked
        saved = cli.ask
        cli.ask = lambda prompt: next(answers)
        try:
            out = cli.review_one({"ai_decision": None, "ai_severity": None, "year_a": 2016, "year_b": 2017},
                                 cli.CHOICES, {})
        finally:
            cli.ask = saved
        self.assertEqual(out, ("problem", "cross-author copying", "medium", "", [], False))

    def _one_key(self, key, pair):
        answers = iter([key])   # one key; nothing else may be asked
        saved = cli.ask
        cli.ask = lambda prompt: next(answers)
        try:
            return cli.review_one(pair, cli.CHOICES, {})
        finally:
            cli.ask = saved

    def test_wont_be_acted_on_key(self):
        out = self._one_key("w", {"ai_decision": None, "year_a": 2016, "year_b": 2017})
        self.assertEqual(out, ("problem", "cross-author copying", "medium", "", ["won't be acted on"], False))
        # the agent's problem type is kept, as with r
        out = self._one_key("w", {"ai_decision": "problem", "ai_type": "data copying", "year_a": 2016, "year_b": 2017})
        self.assertEqual(out[1], "data copying")

    def test_too_minor_key(self):
        out = self._one_key("i", {"ai_decision": None, "year_a": 2016, "year_b": 2017})
        self.assertEqual(out, ("problem", "cross-author copying", "low", "", ["too minor"], False))
        for k in cli.UNREPORTED_KEYS:
            self.assertIn(cli.UNREPORTED_SEVERITY[k], cli.SEVERITIES.values())
        self.assertEqual(cli.unreported_flag(["paper mill", "too minor"]), "too minor")
        self.assertIsNone(cli.unreported_flag(["paper mill"]))
        import gi_report_case
        self.assertEqual({cli.FLAGS[k][0] for k in cli.UNREPORTED_KEYS}, set(gi_report_case.UNREPORTED_REASONS))

    def test_note(self):
        self.assertEqual(cli.build_note(["the later paper doesn't cite the earlier one"], "  saw it  "),
                         "the later paper doesn't cite the earlier one; saw it")
        self.assertEqual(cli.build_note([], ""), "")

    def test_same_year(self):
        self.assertEqual(cli.same_year({"year_a": 2017, "year_b": 2017}), 2017)
        self.assertIsNone(cli.same_year({"year_a": 2016, "year_b": 2017}))
        self.assertIsNone(cli.same_year({"year_a": None, "year_b": None}))
        self.assertIn("2017", cli.same_year_reason(2017))


def order_library(year_1, year_2):
    """A temp verification library with papers 1 and 2, and a fulltext-like row for the pair."""
    import tempfile
    path = Path(tempfile.mkdtemp()) / "library.sqlite3"
    conn = sqlite3.connect(path)
    conn.executescript("create table papers (id integer primary key, doi text, title text, year integer);")
    conn.executemany("insert into papers values (?, ?, ?, ?)",
                     [(1, "10.1/one", "One", year_1), (2, "10.1/two", "Two", year_2)])
    conn.commit()
    conn.close()
    return {"library": str(path), "paper_a": 1, "paper_b": 2, "doi_a": "10.1/one", "doi_b": "10.1/two",
            "year_a": year_1, "year_b": year_2, "ft_pct_a": 50.0, "ft_pct_b": 40.0}


class TestSelfSeverity(unittest.TestCase):
    def test_enter_defaults_to_low_for_self_types(self):
        saved = cli.ask
        cli.ask = lambda prompt: ""
        try:
            pair = {"ai_severity": None}
            self.assertEqual(cli.ask_severity(pair, "problem", "text recycling"), "low")
            self.assertEqual(cli.ask_severity(pair, "problem", "duplicate publication"), "low")
            self.assertEqual(cli.ask_severity(pair, "problem", "cross-author copying"), cli.DEFAULT_SEVERITY)
        finally:
            cli.ask = saved


class TestPublisherFilter(unittest.TestCase):
    def test_major_and_top(self):
        import gi_preprints as gp
        self.assertIsNone(cli.publisher_priorities())
        self.assertEqual(cli.publisher_priorities(major=True), {gp.TOP, gp.PROMOTED})
        self.assertEqual(cli.publisher_priorities(top=True), {gp.TOP})
        self.assertEqual(cli.publisher_priorities(major=True, top=True), {gp.TOP})


class TestOrder(unittest.TestCase):
    def test_same_year_set_by_hand_then_cleared(self):
        pair = order_library(2017, 2017)
        shown = cli.orient(pair)
        self.assertIsNone(shown["earlier"])
        cli.set_earlier(shown, "b")          # paper 2 first: it becomes A, the page's left paper
        shown = cli.orient(pair)
        self.assertEqual((shown["paper_a"], shown["earlier"], shown["swapped"]), (2, "a", True))
        self.assertEqual(shown["doi_a"], "10.1/two")
        cli.set_earlier(shown, "-")
        self.assertIsNone(cli.orient(pair)["earlier"])

    def test_wrong_order_by_the_years(self):
        pair = order_library(2010, 2015)
        shown = cli.orient(pair)
        self.assertEqual((shown["paper_a"], shown["earlier"]), (1, "a"))
        cli.set_earlier(shown, "b")          # the years have it the wrong way round
        self.assertEqual((cli.orient(pair)["paper_a"], cli.orient(pair)["earlier"]), (2, "a"))
        cli.set_earlier(cli.orient(pair), "u")   # can't tell, whatever the years say
        self.assertIsNone(cli.orient(pair)["earlier"])

    def test_resolve_earlier_id_without_overrides_table(self):
        sys.path.insert(0, str(ROOT))
        from write_dupe_reports_html import resolve_earlier_id
        pair = order_library(2010, 2015)
        conn = sqlite3.connect(pair["library"])
        self.assertEqual(resolve_earlier_id(conn, 1, 2, []), 1)
        self.assertIsNone(resolve_earlier_id(sqlite3.connect(order_library(2017, 2017)["library"]), 1, 2, []))

    def run_review(self, answers, set_to):
        pair = {"ai_decision": None, "ai_severity": None, "year_a": 2017, "year_b": 2017}
        shown = {"earlier": None, "year_a": 2017, "year_b": 2017}
        asked = []
        answers = iter(answers)
        saved = cli.ask
        cli.ask = lambda prompt: (asked.append(prompt), next(answers))[1]
        try:
            return cli.review_one(pair, cli.CHOICES, {}, shown=shown,
                                  set_order=lambda ans: {**shown, "earlier": set_to}), asked
        finally:
            cli.ask = saved

    def test_problem_same_year_asks_the_order(self):
        out, asked = self.run_review(["1", "b", ""], "a")   # cross-author copying; B first; Enter for medium
        self.assertEqual(out, ("problem", "cross-author copying", "medium", "", [], False))
        self.assertTrue(asked[1].startswith("Which came first"))

    def test_problem_same_year_cant_tell_is_unsure(self):
        out, _ = self.run_review(["1", "", "", ""], None)    # Enter: can't tell; then severity and flags
        self.assertEqual(out[:3], ("unsure", "cross-author copying", "medium"))
        self.assertIn("2017", out[3])


class TestSave(unittest.TestCase):
    def test_insert_then_replace(self):
        db = review_db()
        cli.save_review(db, PAIR, "problem", "data copying", "high", "first")
        cli.save_review(db, PAIR, "no problem", "same paper", "none", "second")
        rows = db.execute("select * from reviews").fetchall()
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual((r["verdict"], r["decision"], r["type"], r["severity"], r["note"]),
                         ("same paper", "no problem", "same paper", "none", "second"))
        self.assertEqual((r["pair_lo"], r["pair_hi"], r["doi_a"]), ("10.1/a", "10.1/b", "10.1/A"))
        self.assertIsNotNone(r["reviewed_at"])

    def test_flags_saved_and_replaced(self):
        db = review_db()
        cli.save_review(db, PAIR, "problem", "data copying", "high", "", ["paper mill"])
        self.assertEqual(cli.pair_flags(db, PAIR), ["paper mill"])
        cli.save_review(db, PAIR, "problem", "data copying", "high", "", [])
        self.assertEqual(cli.pair_flags(db, PAIR), [])

    def test_parse_flags(self):
        self.assertEqual(cli.parse_flags("m"), ["paper mill"])
        self.assertEqual(cli.parse_flags("M, m"), ["paper mill"])
        self.assertIsNone(cli.parse_flags("x"))
        self.assertEqual(cli.parse_flags("e m"), ["not qualified", "paper mill"])


class TestPaperMill(unittest.TestCase):
    """' m' on a verdict flags a paper mill; one whose later authors aren't Western isn't reported."""

    def test_suffixes(self):
        self.assertEqual(cli.split_suffixes("2 m"), ("2", False, True))
        self.assertEqual(cli.split_suffixes("c m n"), ("c", True, True))
        self.assertEqual(cli.split_suffixes("c n m"), ("c", True, True))
        self.assertEqual(cli.split_suffixes("3"), ("3", False, False))
        self.assertEqual(cli.split_suffixes("m"), ("m", False, False))   # a lone key is never a suffix
        self.assertEqual(cli.split_note_suffix("3 m n"), ("3", True))

    def test_not_reported_only_when_later_authors_not_western(self):
        import gi_affiliations as ga
        shown = {"doi_a": "10.1/early", "doi_b": "10.1/late", "earlier": "a"}
        flags = ["paper mill"]
        def scores(rank_b, rank_a=ga.TARGET):
            return {"10.1/early": (rank_a, [("x", "s", "r")]), "10.1/late": (rank_b, [("y", "s", "r")])}
        self.assertIn("academic elsewhere", cli.mill_outside_west(scores(ga.ACADEMIC), shown, flags))
        self.assertIsNotNone(cli.mill_outside_west(scores(ga.OTHER), shown, flags))
        self.assertIsNone(cli.mill_outside_west(scores(ga.TARGET, ga.ACADEMIC), shown, flags))
        self.assertIsNone(cli.mill_outside_west(scores(ga.UNKNOWN), shown, flags))   # no data: your call
        self.assertIsNone(cli.mill_outside_west(scores(ga.ACADEMIC), shown, []))    # not flagged
        # order unknown: reported if either side is Western
        unknown = dict(shown, earlier=None)
        self.assertIsNone(cli.mill_outside_west(scores(ga.ACADEMIC, ga.TARGET), unknown, flags))
        self.assertIsNotNone(cli.mill_outside_west(scores(ga.ACADEMIC, ga.OTHER), unknown, flags))


class TestReportFlow(unittest.TestCase):
    """report_flow(): report files, agent, ticking, PubPeer link, drafts, all in the one tool."""

    def setUp(self):
        import tempfile
        import gi_case_findings
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.cf = gi_case_findings
        self.saved = (gi_case_findings.REPORT_DIR, cli.ask, cli.pubpeer_page, cli.run_agent)
        self.calls = []
        import gi_report_case   # never start Thunderbird: tests that check the drafts replace this themselves
        real_open, gi_report_case.open_drafts = gi_report_case.open_drafts, lambda emls: None
        self.addCleanup(setattr, gi_report_case, "open_drafts", real_open)
        for fn in ("findings_path", "pubpeer_url_path"):   # point the defaults at the temp dir
            orig = getattr(gi_case_findings, fn)
            setattr(self, "_" + fn, orig)
            setattr(gi_case_findings, fn, lambda case, report_dir=None, o=orig: o(case, self.dir))
        real_saved, cli.session_saved = cli.session_saved, lambda sid: bool(sid)   # fake IDs count as kept
        self.addCleanup(setattr, cli, "session_saved", real_saved)
        self.site = False   # pubpeer_page() reports a site page, so the push runs
        self.extra = {}   # more paths pubpeer_page() reports
        (self.dir / "GI-07-email-authors.eml").write_text("To: me@x.org\nCc: earlier@uni.edu\nSubject: s\n\nb\n")
        (self.dir / "GI-07-email-publisher.eml").write_text("To: editor@journal.org\nSubject: s\n\nb\n")
        cli.pubpeer_page = lambda db, pair, open_it=True, severity=None, authors_only=False, site=True: (
            self.calls.append(("report", open_it) + (("authors only",) if authors_only else ())
                              + (() if site else ("no site",))) or
            ({"email authors": self.dir / "GI-07-email-authors.eml"} if authors_only else
             {"pubpeer": self.dir / "p.html", "email publisher": self.dir / "GI-07-email-publisher.eml",
              **({"site": self.dir / "s.html"} if self.site else {}), **self.extra}))

        def agent(case):
            self.calls.append(("agent", case))
            (self.dir / case).mkdir(exist_ok=True)
            (self.dir / case / "findings.md").write_text("## Findings\n- [ ] One.\n- [ ] Two.\n")
            return True
        cli.run_agent = agent

    def tearDown(self):
        gi_case_findings = self.cf
        gi_case_findings.REPORT_DIR, cli.ask, cli.pubpeer_page, cli.run_agent = self.saved
        gi_case_findings.findings_path = self._findings_path
        gi_case_findings.pubpeer_url_path = self._pubpeer_url_path
        self.tmp.cleanup()

    def run_flow(self, answers):
        it = iter(answers)
        cli.ask = lambda prompt: next(it)
        import gi_report_case
        opened = []
        orig = gi_report_case.open_drafts
        gi_report_case.open_drafts = lambda emls: opened.append(emls)
        try:
            cli.report_flow(None, {"page_number": 7}, open_it=True)
        finally:
            gi_report_case.open_drafts = orig
        return opened

    def test_site_pushed_before_drafts(self):
        """The site push starts as soon as the files are written, and nothing asks for the PubPeer post's
        address: the files are written once."""
        import threading
        self.site = True
        started = threading.Event()
        orig = cli.publish_site_message

        def push(case):
            started.set()
            return "  site: pushed abc to main"
        cli.publish_site_message = push
        prompts = []
        answers = iter(["", "y", "n"])

        def ask(prompt):
            prompts.append(prompt)
            return next(answers, "s")
        try:
            cli.ask = ask
            cli.report_flow(None, {"page_number": 7}, open_it=True)
        finally:
            cli.publish_site_message = orig
        self.assertTrue(started.is_set())
        self.assertFalse([p for p in prompts if "PubPeer" in p])
        self.assertEqual(self.calls, [("agent", "GI-07"), ("report", True)])

    def test_whole_flow(self):
        opened = self.run_flow(["", "y", "n", ""])
        # the agent, then the files written and the PubPeer page opened once
        self.assertEqual(self.calls, [("agent", "GI-07"), ("report", True)])
        self.assertEqual(self.cf.included("GI-07", self.dir), ["One."])
        self.assertIsNone(self.cf.pubpeer_url("GI-07", self.dir))
        self.assertEqual(opened, [[self.dir / "GI-07-email-publisher.eml"]])

    def test_draft_without_contact_not_opened(self):
        """A journal draft with no To (no address found for it) is written but not opened."""
        (self.dir / "GI-07-email-source-publisher.eml").write_text("From: me@x.org\nSubject: s\n\nb\n")
        (self.dir / "GI-07-email-institution.eml").write_text("To: me@x.org\nSubject: s\n\nb\n")
        self.extra = {"email source-publisher": self.dir / "GI-07-email-source-publisher.eml",
                      "email institution": self.dir / "GI-07-email-institution.eml",
                      "page source-publisher": "https://journal.example/contact"}
        opened = self.run_flow(["", "y", "n", ""])
        self.assertEqual(opened, [[self.dir / "GI-07-email-publisher.eml"]])

    def test_bcc_only_draft_opened(self):
        (self.dir / "GI-07-email-publisher.eml").write_text("Bcc: editor@journal.org\nSubject: s\n\nb\n")
        (self.dir / "GI-07-email-institution.eml").write_text("To: me@x.org\nBcc: ri@uni.edu\nSubject: s\n\nb\n")
        self.extra = {"email institution": self.dir / "GI-07-email-institution.eml"}
        opened = self.run_flow(["", "y", "n", ""])
        self.assertEqual(opened, [[self.dir / "GI-07-email-publisher.eml", self.dir / "GI-07-email-institution.eml"]])

    def test_no_drafts_with_contacts_no_prompt(self):
        (self.dir / "GI-07-email-publisher.eml").write_text("Subject: s\n\nb\n")
        opened = self.run_flow(["", "y", "n"])   # a fourth ask would raise StopIteration
        self.assertEqual(opened, [])

    def test_skip_everything(self):
        opened = self.run_flow(["s", "s"])
        self.assertEqual(self.calls, [("report", True)])
        self.assertEqual(opened, [])

    def test_authors_only_asks_no_pubpeer_post(self):
        it = iter(["", "y", "n", "o"])   # agent, the two findings, then open the drafts: no PubPeer address asked
        cli.ask = lambda prompt: next(it)
        import gi_report_case
        opened, orig = [], gi_report_case.open_drafts
        gi_report_case.open_drafts = lambda emls: opened.append(emls)
        try:
            cli.report_flow(None, {"page_number": 7}, open_it=True, authors_only=True)
        finally:
            gi_report_case.open_drafts = orig
        self.assertEqual(self.calls, [("agent", "GI-07"), ("report", True, "authors only")])
        self.assertEqual(opened, [[self.dir / "GI-07-email-authors.eml"]])
        self.assertIsNone(self.cf.pubpeer_url("GI-07", self.dir))

    def test_agent_stopped_reports_without_it(self):
        class Stopped:   # Ctrl-C while waiting
            earlier = False

            def wait(self):
                return False
        it = iter(["", "s"])
        cli.ask = lambda prompt: next(it)
        cli.report_flow(None, {"page_number": 7}, open_it=True, prep=Stopped())
        self.assertEqual(self.calls, [("report", True)])   # no offer to open the agent instead

    def finished(self, tmp):
        class Finished:   # the agent's run, done
            earlier, claude, dir = False, "claude", tmp

            def wait(self):
                return True

            def result(self):
                return {"result": "2 findings proposed", "session_id": "s1"}
        return Finished()

    def test_change_verdict_after_summary(self):
        it = iter(["v"])
        cli.ask = lambda prompt: next(it)
        self.assertEqual(cli.report_flow(None, {"page_number": 7}, prep=self.finished(self.dir)), "verdict")
        self.assertEqual(self.calls, [])   # nothing written

    def test_stop_after_discussing(self):
        import subprocess
        runs = []
        orig = subprocess.run
        subprocess.run = lambda cmd, **kw: runs.append(cmd)
        it = iter(["d", "s"])
        cli.ask = lambda prompt: next(it)
        try:
            out = cli.report_flow(None, {"page_number": 7}, prep=self.finished(self.dir))
        finally:
            subprocess.run = orig
        self.assertEqual(out, "stopped")
        self.assertIn("--resume", runs[0])
        self.assertEqual(self.calls, [])

    def test_go_on_after_discussing(self):
        import subprocess
        orig = subprocess.run
        subprocess.run = lambda cmd, **kw: None
        it = iter(["d", "", "", "s"])
        cli.ask = lambda prompt: next(it)
        try:
            self.assertIsNone(cli.report_flow(None, {"page_number": 7}, prep=self.finished(self.dir)))
        finally:
            subprocess.run = orig
        self.assertEqual(self.calls, [("report", True)])

    def test_findings_already_there_no_agent_prompt(self):
        (self.dir / "GI-07").mkdir()
        (self.dir / "GI-07" / "findings.md").write_text("## Findings\n- [ ] One.\n")
        self.run_flow(["y", "", ""])
        self.assertEqual(self.calls, [("report", True)])
        self.assertEqual(self.cf.included("GI-07", self.dir), ["One."])


class TestDiscuss(unittest.TestCase):
    """d at the menu: the agent's session resumed, or a new conversation from findings.md, or prepping it."""

    def setUp(self):
        TestReportFlow.setUp(self)   # the same temp case dir and patches
        import subprocess
        self.runs = []
        self._run, self._sub = subprocess.run, cli.subscription_problem
        subprocess.run = lambda cmd, **kw: self.runs.append(cmd)
        cli.subscription_problem = lambda claude="claude": None

    def tearDown(self):
        import subprocess
        subprocess.run, cli.subscription_problem = self._run, self._sub
        TestReportFlow.tearDown(self)

    def prep(self, running=False, sid="s1"):
        class Prep:
            stopped = False

            def running(self):
                return running and not self.stopped

            def status(self):
                return "agent: working on GI-07"

            def wait(self):
                return True

            def stop(self):
                self.stopped = True

            def result(self):
                return {"session_id": sid} if sid else {}
        return Prep()

    def test_resumes_the_session(self):
        self.assertTrue(cli.discuss("GI-07", self.prep()))
        self.assertEqual(self.runs[0][1:3], ["--resume", "s1"])

    def test_deleted_session_starts_a_new_one(self):
        # Claude Code deletes sessions after 30 days: --resume on one prepped earlier fails
        # ("No conversation found with session ID"), so a new conversation starts from findings.md.
        (self.dir / "GI-07").mkdir()
        (self.dir / "GI-07" / "findings.md").write_text("## Findings\n- [ ] One.\n")
        cli.session_saved = lambda sid: False
        self.assertTrue(cli.discuss("GI-07", self.prep()))
        self.assertNotIn("--resume", self.runs[0])
        self.assertIn("findings.md", self.runs[0][-1])

    def test_new_conversation_from_findings(self):
        (self.dir / "GI-07").mkdir()
        (self.dir / "GI-07" / "findings.md").write_text("## Findings\n- [ ] One.\n")
        self.assertTrue(cli.discuss("GI-07", None))
        self.assertNotIn("--resume", self.runs[0])
        self.assertIn("findings.md", self.runs[0][-1])

    def test_nothing_yet_preps_it(self):
        cli.run_agent = lambda case, claude="claude": self.calls.append(("agent", case)) or True
        self.assertTrue(cli.discuss("GI-07", self.prep(sid=None)))
        self.assertEqual(self.calls, [("agent", "GI-07")])
        self.assertEqual(self.runs, [])

    def test_running_asks_first(self):
        cli.ask = lambda prompt: ""
        self.assertFalse(cli.discuss("GI-07", self.prep(running=True)))   # Enter: back, nothing opened
        self.assertEqual(self.runs, [])
        prep = self.prep(running=True)
        cli.ask = lambda prompt: "x"
        self.assertTrue(cli.discuss("GI-07", prep))   # stopped, then its session resumed
        self.assertTrue(prep.stopped)
        self.assertIn("--resume", self.runs[0])

    def test_menu_key(self):
        cli.ask = lambda prompt: "d"
        out = cli.review_one({"ai_decision": None, "year_a": 2016, "year_b": 2017}, cli.CHOICES, {}, case="GI-07")
        self.assertEqual(out, "discuss")

    def test_between_cases_talks_again_then_goes_on(self):
        it = iter(["d", "d", ""])
        cli.ask = lambda prompt: next(it)
        self.assertTrue(cli.between_cases("GI-07", self.prep(), "GI-08"))
        self.assertEqual([r[1:3] for r in self.runs], [["--resume", "s1"]] * 2)

    def test_between_cases_quit(self):
        cli.ask = lambda prompt: "q"
        self.assertFalse(cli.between_cases("GI-07", self.prep(), "GI-08"))
        self.assertEqual(self.runs, [])

    def test_between_cases_after_the_run_was_dropped(self):
        """prep gone (reported, or stopped without a result): a new conversation from findings.md."""
        (self.dir / "GI-07").mkdir()
        (self.dir / "GI-07" / "findings.md").write_text("## Findings\n")
        it = iter(["d", ""])
        cli.ask = lambda prompt: next(it)
        self.assertTrue(cli.between_cases("GI-07", None))
        self.assertNotIn("--resume", self.runs[0])


class TestAgentEnv(unittest.TestCase):
    def test_api_keys_removed(self):
        import os
        os.environ["ANTHROPIC_API_KEY"] = "sk-test"
        try:
            self.assertNotIn("ANTHROPIC_API_KEY", cli.agent_env())
        finally:
            del os.environ["ANTHROPIC_API_KEY"]

    def test_not_on_path(self):
        self.assertIn("isn't on PATH", cli.subscription_problem("no-such-claude-binary"))


class TestBackgroundPrep(unittest.TestCase):
    """BackgroundPrep against a fake claude: started, finished with a result, or stopped."""

    def setUp(self):
        import tempfile
        import gi_case_findings
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.orig = gi_case_findings.case_dir
        gi_case_findings.case_dir = lambda case, report_dir=None: self.dir / case
        self.cf = gi_case_findings

    def tearDown(self):
        self.cf.case_dir = self.orig
        self.tmp.cleanup()

    def fake(self, body, method="claude.ai"):
        p = self.dir / "claude"
        p.write_text("#!/bin/sh\nif [ \"$1\" = auth ]; then echo '{\"loggedIn\": true, \"authMethod\": \"%s\"}'; "
                     "exit 0; fi\n%s\n" % (method, body))
        p.chmod(0o755)
        return str(p)

    def test_finishes(self):
        prep = cli.BackgroundPrep("GI-07", claude=self.fake("echo '{\"type\": \"result\", \"result\": \"3 findings\", \"session_id\": \"s1\"}'"))
        self.assertTrue(prep.start())
        self.assertTrue(prep.wait())
        self.assertEqual(prep.result()["session_id"], "s1")

    def test_progress(self):
        ev = ('{"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Read", '
              '"input": {"file_path": "/x/a.pdf"}}]}}')
        prep = cli.BackgroundPrep("GI-07", claude=self.fake("echo '%s'; sleep 30" % ev))
        prep.start()
        import time
        for _ in range(50):
            if prep.tool_calls():
                break
            time.sleep(0.1)
        self.assertEqual(prep.tool_calls(), ["Read  /x/a.pdf"])
        self.assertIn("working on GI-07", prep.status())
        prep.stop()

    def test_stop(self):
        prep = cli.BackgroundPrep("GI-07", claude=self.fake("sleep 30"))
        prep.start()
        self.assertTrue(prep.running())
        prep.stop()
        self.assertFalse(prep.running())
        self.assertEqual(prep.result(), {})

    def test_previous_run(self):
        self.assertIsNone(cli.BackgroundPrep.previous("GI-07"))
        (self.dir / "GI-07").mkdir()
        (self.dir / "GI-07" / "prep-stream.jsonl").write_text(
            '{"type": "result", "result": "Read both.\\n5 findings proposed", "session_id": "s9"}\n')
        prep = cli.BackgroundPrep.previous("GI-07")
        self.assertTrue(prep.wait())
        self.assertFalse(prep.running())
        self.assertIn("prepped GI-07 on", prep.status())
        self.assertIn("5 findings proposed", prep.status())
        self.assertEqual(prep.result()["session_id"], "s9")
        prep.stop()   # nothing to stop

    def test_next_to_prep(self):
        orig = self.cf.findings_path
        self.cf.findings_path = lambda case, report_dir=None: self.dir / case / "findings.md"
        try:
            (self.dir / "GI-08").mkdir()
            (self.dir / "GI-08" / "findings.md").write_text("")
            rest = [{"page_number": n, "ai_type": "cross-author copying"} for n in (8, 9, 10)]
            self.assertEqual(cli.next_to_prep(rest), "GI-09")   # GI-08 is prepped already
            rest[1]["ai_type"] = "text recycling"   # self-author copying isn't reported by default
            self.assertEqual(cli.next_to_prep(rest), "GI-10")
            self.assertIsNone(cli.next_to_prep(rest[:1]))
            self.assertIsNone(cli.next_to_prep([]))
        finally:
            self.cf.findings_path = orig

    def test_api_login_refused(self):
        prep = cli.BackgroundPrep("GI-07", claude=self.fake("echo ran", method="console"))
        self.assertFalse(prep.start())
        self.assertIsNone(prep.proc)


class TestCheckFindings(unittest.TestCase):
    """f at the menu: the case on screen first, the others only if asked; reports rewritten only once reported."""

    def setUp(self):
        import tempfile
        import gi_case_findings
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.cf = gi_case_findings
        self.saved = (gi_case_findings.pending_cases, gi_case_findings.case_dir, gi_case_findings.findings_path,
                      cli.ask, cli.pubpeer_page)
        case_dir, findings_path, pending = (gi_case_findings.case_dir, gi_case_findings.findings_path,
                                            gi_case_findings.pending_cases)
        gi_case_findings.pending_cases = lambda report_dir=None: pending(self.dir)
        gi_case_findings.case_dir = lambda case, report_dir=None: case_dir(case, self.dir)
        gi_case_findings.findings_path = lambda case, report_dir=None: findings_path(case, self.dir)
        self.reports = []
        cli.pubpeer_page = lambda db, f, open_it=True, severity=None, authors_only=False: \
            self.reports.append(f["page_number"])
        for case, text in (("GI-07", "- [ ] Seven."), ("GI-100", "- [ ] Hundred."), ("GI-12", "- [x] Done.")):
            (self.dir / case).mkdir()
            (self.dir / case / "findings.md").write_text(f"## Findings\n{text}\n")
        import sqlite3
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.db.execute("create table fulltext (page_number integer)")
        self.db.executemany("insert into fulltext values (?)", [(7,), (12,), (100,)])

    def tearDown(self):
        (self.cf.pending_cases, self.cf.case_dir, self.cf.findings_path, cli.ask, cli.pubpeer_page) = self.saved
        self.tmp.cleanup()

    def run_f(self, case, answers, prep=None):
        it = iter(answers)
        prompts = []
        cli.ask = lambda prompt: prompts.append(prompt) or next(it)
        cli.check_findings(self.db, case, open_it=False, prep=prep)
        return prompts

    def test_numeric_case_order(self):
        self.assertEqual([c for c, _ in self.cf.pending_cases()], ["GI-07", "GI-100"])

    def test_current_case_first_and_only(self):
        prompts = self.run_f("GI-100", ["y", ""])
        self.assertEqual(self.cf.included("GI-100", self.dir), ["Hundred."])
        self.assertEqual(self.cf.included("GI-07", self.dir), [])   # the other case offered, not entered
        self.assertIn("GI-07 1", prompts[-1])
        self.assertEqual(self.reports, [])   # not reported: no report files written

    def test_all_decided_shows_them_again(self):
        self.run_f("GI-12", ["n", ""])
        self.assertEqual(self.cf.included("GI-12", self.dir), [])

    def test_reported_case_rewritten(self):
        (self.dir / "GI-07" / "GI-07-pubpeer.html").write_text("x")
        self.run_f("GI-07", ["y", "o", "y"])   # this case, then the others too
        self.assertEqual(self.reports, [7])   # GI-100 isn't reported
        self.assertEqual(self.cf.included("GI-100", self.dir), ["Hundred."])

    def test_agent_still_running(self):
        class Running:
            def running(self):
                return True

            def status(self):
                return "agent: working"
        self.run_f("GI-07", [""], prep=Running())
        self.assertEqual(self.cf.included("GI-07", self.dir), [])


class TestTakeDown(unittest.TestCase):
    def test_take_down(self):
        import json
        import tempfile
        import gi_report_case
        with tempfile.TemporaryDirectory() as t:
            site, rep = Path(t) / "site", Path(t) / "rep"
            site.mkdir()
            (rep / "GI-07" / "compose").mkdir(parents=True)
            entry = {"file": "x", "reported": "2026-10-20", "published": "2026-10-20", "later": {}, "earlier": {}}
            (site / "cases.json").write_text(json.dumps({"GI-07": entry, "GI-08": entry}))
            (site / "GI-07.html").write_text("x")
            for name in ("GI-07-pubpeer.html", "GI-07-email-publisher.eml", "findings.md", "contacts.json"):
                (rep / "GI-07" / name).write_text("x")
            orig = gi_report_case.write_index
            gi_report_case.write_index = lambda d: None
            try:
                self.assertEqual(gi_report_case.is_reported("GI-07", site), "2026-10-20")
                moved = gi_report_case.take_down("GI-07", site, rep)
            finally:
                gi_report_case.write_index = orig
            self.assertEqual(len(moved), 3)
            self.assertIsNone(gi_report_case.is_reported("GI-07", site))
            self.assertEqual(gi_report_case.is_reported("GI-08", site), "2026-10-20")
            self.assertFalse((site / "GI-07.html").exists())
            self.assertEqual(sorted(p.name for p in (rep / "GI-07").iterdir()),
                             ["contacts.json", "findings.md", "withdrawn"])


class TestLaterPaperGroups(unittest.TestCase):
    """later_paper_groups(): pages sharing a later (copying) paper are grouped, an order-unknown page joins
    through either of its papers; keep_groups_together() pulls a group up to where its first member falls."""

    @staticmethod
    def row(n, a, b, earlier):
        lo, hi = sorted((a.lower(), b.lower()))
        return {"page_number": n, "doi_a": a, "doi_b": b, "pair_lo": lo, "pair_hi": hi, "earlier": earlier}

    def groups(self, rows):
        return cli.later_paper_groups(None, rows, earlier=lambda r: r["earlier"])

    def test_shared_later_paper(self):
        rows = [self.row(1, "10.1/E1", "10.1/L", "a"), self.row(2, "10.1/l", "10.1/E2", "b"),
                self.row(3, "10.1/E1", "10.1/other", "a")]   # shares only the earlier paper: not grouped
        g = self.groups(rows)
        self.assertEqual(g[cli.pair_key(rows[0])], [1, 2])
        self.assertNotIn(cli.pair_key(rows[2]), g)

    def test_unknown_order_joins_and_merges(self):
        rows = [self.row(1, "10.1/E1", "10.1/L1", "a"), self.row(2, "10.1/E2", "10.1/L1", "a"),
                self.row(3, "10.1/E3", "10.1/L2", "a"), self.row(4, "10.1/E4", "10.1/L2", "a"),
                self.row(5, "10.1/L1", "10.1/L2", None), self.row(6, "10.1/X", "10.1/Y", None)]
        g = self.groups(rows)
        self.assertEqual(g[cli.pair_key(rows[0])], [1, 2, 3, 4, 5])
        self.assertNotIn(cli.pair_key(rows[5]), g)

    def test_kept_together(self):
        rows = [self.row(1, "10.1/E1", "10.1/L", "a"), self.row(2, "10.1/x", "10.1/y", "a"),
                self.row(3, "10.1/E3", "10.1/z", "a"), self.row(4, "10.1/E2", "10.1/L", "a")]
        queue = [rows[1], rows[3], rows[2], rows[0]]
        got = [r["page_number"] for r in cli.keep_groups_together(queue, self.groups(rows))]
        self.assertEqual(got, [2, 4, 1, 3])


class TestMedicalPairs(unittest.TestCase):
    """medical_pairs(): a pair is medical when either paper's OpenAlex primary topic is in Health Sciences;
    a paper with no cached record, or no topic, doesn't make it one."""

    def test_either_side(self):
        db = sqlite3.connect(":memory:")
        db.execute("create table oa_work_records (doi text primary key, raw text, fetched_at text)")
        topic = lambda d: json.dumps({"primary_topic": {"domain": {"display_name": d}}})
        db.executemany("insert into oa_work_records values (?, ?, '')",
                       [("10.1/med", topic("Health Sciences")), ("10.1/cs", topic("Physical Sciences")),
                        ("10.1/none", json.dumps({"primary_topic": None}))])
        rows = [{"doi_a": a, "doi_b": b, "pair_lo": a, "pair_hi": b} for a, b in
                [("10.1/cs", "10.1/med"), ("10.1/cs", "10.1/none"), ("10.1/cs", "10.1/uncached")]]
        self.assertEqual(cli.medical_pairs(db, rows), {("10.1/cs", "10.1/med")})

    def test_no_table(self):
        self.assertEqual(cli.medical_pairs(sqlite3.connect(":memory:"), [PAIR]), set())


if __name__ == "__main__":
    unittest.main()


class TestRedoDrafts(unittest.TestCase):
    """Setting the order after the drafts exist rewrites them (GI-1397: drafts kept the old order)."""

    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.calls = []
        real, cli.pubpeer_page = cli.pubpeer_page, lambda db, pair, open_it=True, **kw: self.calls.append(open_it)
        self.addCleanup(setattr, cli, "pubpeer_page", real)

    def test_rewrites_and_keeps_the_old_ones(self):
        (self.dir / "GI-07").mkdir()
        (self.dir / "GI-07" / "GI-07-email-publisher.eml").write_text("To: wrong@journal.org\n\nb\n")
        self.assertTrue(cli.redo_drafts(None, {}, "GI-07", report_dir=self.dir))
        self.assertEqual(self.calls, [False])
        self.assertFalse((self.dir / "GI-07" / "GI-07-email-publisher.eml").exists())
        old = list((self.dir / "GI-07" / "old").glob("GI-07-email-publisher-before-order-*.eml"))
        self.assertEqual(len(old), 1)

    def test_no_drafts_nothing_written(self):
        (self.dir / "GI-07").mkdir()
        self.assertFalse(cli.redo_drafts(None, {}, "GI-07", report_dir=self.dir))
        self.assertEqual(self.calls, [])
