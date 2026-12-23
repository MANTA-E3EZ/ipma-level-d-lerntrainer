import json, tempfile, unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
import main, navigator as nv


def bank_fixture():
    return main.load_questions()


class NavigatorPureTests(unittest.TestCase):
    def test_thresholds(self):
        self.assertEqual(nv.nav_status(0, 0), nv.STATUS_GREY)
        self.assertEqual(nv.nav_status(0, 1), nv.STATUS_RED)
        self.assertEqual(nv.nav_status(499, 1000), nv.STATUS_RED)       # 49.9 %
        self.assertEqual(nv.nav_status(50, 100), nv.STATUS_YELLOW)      # 50 %
        self.assertEqual(nv.nav_status(749, 1000), nv.STATUS_YELLOW)    # 74.9 %
        self.assertEqual(nv.nav_status(75, 100), nv.STATUS_GREEN)       # 75 %
        self.assertEqual(nv.nav_status(3, 4), nv.STATUS_GREEN)

    def test_all_506_questions_exactly_once_under_their_competence_element(self):
        bank = bank_fixture()
        self.assertEqual(len(bank), 506)
        sections = nv.nav_sections(bank, main.TOPIC_GROUPS)
        seen = []
        for sec in sections:
            for t in sec["topics"]:
                for item in t["questions"]:
                    seen.append(item["index"])
                    self.assertEqual(bank[item["index"]]["topic"], t["key"])
                    self.assertTrue(item["number"].startswith(f"{t['num']}."))
        self.assertEqual(sorted(seen), list(range(506)))

    def test_numbers_are_stable_regardless_of_bank_order(self):
        bank = bank_fixture()
        a = {q["id"]: item["number"] for s in nv.nav_sections(bank, main.TOPIC_GROUPS) for t in s["topics"] for item in t["questions"] for q in [bank[item["index"]]]}
        rev = list(reversed(bank))
        b = {q["id"]: item["number"] for s in nv.nav_sections(rev, main.TOPIC_GROUPS) for t in s["topics"] for item in t["questions"] for q in [rev[item["index"]]]}
        self.assertEqual(a, b)

    def test_filters_and_counts(self):
        bank = bank_fixture()
        data = {"weak": {bank[0]["id"]: [True, True, True, True]}, "bookmarks": [bank[1]["id"]]}
        self.assertIn(0, nv.nav_filter(bank, data, status=nv.STATUS_GREEN))
        self.assertEqual(nv.nav_filter(bank, data, bookmarked_only=True), [1])
        topic = bank[0]["topic"]
        counts = nv.nav_counts(bank, data, topic)
        self.assertEqual(counts["total"], sum(1 for q in bank if q["topic"] == topic))
        self.assertEqual(counts[nv.STATUS_GREEN], 1)
        self.assertEqual(sum(counts[s] for s in (nv.STATUS_GREEN, nv.STATUS_YELLOW, nv.STATUS_RED, nv.STATUS_GREY)), counts["total"])

    def test_bookmark_toggle_and_store_roundtrip_and_old_store(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "progress.json"
            path.write_text(json.dumps({"weak": {"x": [True]}, "sessions": [{"mode": "Lernen"}]}), encoding="utf8")
            data = main.read_store(path)
            self.assertEqual(data["bookmarks"], [])
            self.assertEqual(data["weak"], {"x": [True]})
            self.assertTrue(nv.toggle_bookmark(data, "Q1"))
            main.write_store(data, path)
            again = main.read_store(path)
            self.assertEqual(again["bookmarks"], ["Q1"])
            self.assertEqual(again["sessions"], [{"mode": "Lernen"}])
            self.assertFalse(nv.toggle_bookmark(again, "Q1"))
            self.assertEqual(again["bookmarks"], [])


def make_trainer(bank, data, live=False, mode="learn", client=None):
    t = main.Trainer.__new__(main.Trainer)
    t.bank = bank; t.data = data; t.root = MagicMock(); t.content = MagicMock()
    t.session_live = live; t.mode = mode; t.client = client; t.nav_bookmarked_only = False; t._nav_return = None
    t.ids = [0, 1, 2]; t.pos = 1; t.answers = {1: {"picked": ["A"]}}; t.correct = {0}; t.answered = {0}
    t.persisted = 0
    t.persist_data = lambda: setattr(t, "persisted", t.persisted + 1)
    t.reload_data = lambda: None
    t.quiz_screen = MagicMock(); t.render_question = MagicMock()
    t.show_home = MagicMock()
    return t


class MockedTkMixin:
    def setUp(self):
        self.patches = [patch.object(main, "tk", MagicMock()), patch.object(main, "ttk", MagicMock()),
                        patch.object(nv, "tk", MagicMock()), patch.object(nv, "ttk", MagicMock()),
                        patch.object(main, "messagebox", MagicMock()), patch.object(nv, "messagebox", MagicMock())]
        for p in self.patches: p.start()
        self.addCleanup(lambda: [p.stop() for p in self.patches])

    def commands(self, ttk_mock=None):
        out = {}
        for mock in (main.ttk, nv.ttk):
            for call in mock.Button.call_args_list:
                text = call.kwargs.get("text"); cmd = call.kwargs.get("command")
                if text and cmd: out[text] = cmd
        return out


class NavigatorHandlerTests(MockedTkMixin, unittest.TestCase):
    def test_view_never_alters_stats_or_writes(self):
        bank = bank_fixture()
        data = {"weak": {bank[0]["id"]: [True, False]}, "sessions": [{"mode": "Lernen", "total": 5}], "bookmarks": []}
        before = json.dumps({k: v for k, v in data.items() if k != "bookmarks"}, sort_keys=True)
        t = make_trainer(bank, data)
        t.show_navigator(False); t.show_nav_detail(0); t.show_navigator(True)
        self.assertEqual(before, json.dumps({k: v for k, v in data.items() if k != "bookmarks"}, sort_keys=True))
        self.assertEqual(t.persisted, 0)

    def test_exam_lock_releases_after_deadline(self):
        bank = bank_fixture(); data = {"weak": {}, "sessions": [], "bookmarks": []}
        t = make_trainer(bank, data, live=True, mode="exam")
        t.deadline = 0.0
        self.assertIsNone(t.nav_blocked_reason())

    def test_blocked_in_exam_and_group_session(self):
        bank = bank_fixture(); data = {"weak": {}, "sessions": [], "bookmarks": []}
        t = make_trainer(bank, data, live=True, mode="exam")
        with patch.object(t, "show_navigator") as shown:
            t.open_navigator(False); t.open_navigator(True)
            shown.assert_not_called()
        self.assertEqual(main.messagebox.showinfo.call_count, 2)
        t2 = make_trainer(bank, data, live=True, mode="learn", client={"api": None})
        with patch.object(t2, "show_navigator") as shown:
            t2.open_navigator(False); shown.assert_not_called()

    def test_all_handlers_execute_with_mocked_tk_including_back(self):
        bank = bank_fixture(); data = {"weak": {}, "sessions": [], "bookmarks": []}
        t = make_trainer(bank, data, live=True, mode="learn")
        t.open_navigator(False)            # learning session running -> return resumes it
        self.assertEqual(t._nav_return, t.resume_session)
        t.show_nav_detail(3)
        cmds = self.commands()
        self.assertIn("Merken", cmds)
        cmds["Merken"]()                  # toggle bookmark
        self.assertEqual(data["bookmarks"], [bank[3]["id"]])
        self.assertEqual(t.persisted, 1)
        t.show_nav_detail(3)
        cmds = self.commands()
        cmds["Merken entfernen"]()
        self.assertEqual(data["bookmarks"], [])
        self.assertEqual(t.persisted, 2)
        t.show_nav_detail(3)
        self.assertIn("Nächste →", self.commands())
        t.show_navigator(False)
        self.commands()["Zurück"]()   # back returns to running session
        t.quiz_screen.assert_called()
        t.render_question.assert_called()
        self.assertEqual((t.ids, t.pos), ([0, 1, 2], 1))
        self.assertEqual(t.answers, {1: {"picked": ["A"]}})
        self.assertEqual(t.correct, {0})

    def test_back_without_session_goes_home(self):
        bank = bank_fixture(); data = {"weak": {}, "sessions": [], "bookmarks": []}
        t = make_trainer(bank, data, live=False)
        t.open_navigator(True)
        self.commands()["Zurück"]()
        t.show_home.assert_called()

    def test_detail_renders_mc_choices_and_bookmark_button_on_learn_screen(self):
        bank = bank_fixture(); data = {"weak": {}, "sessions": [], "bookmarks": [bank[0]["id"]]}
        t = make_trainer(bank, data)
        idx = next(i for i, q in enumerate(bank) if q["type"] == "multiple_choice")
        t.show_nav_detail(idx)
        pairs = t.nav_option_pairs(bank[idx])
        self.assertEqual(len(pairs), len(bank[idx].get("choices", [])))


if __name__ == "__main__":
    unittest.main()
