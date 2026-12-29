"""What each message means and what goes back (del_fi/core/router.py)."""

import unittest

from del_fi.core.formatter import byte_len
from del_fi.library.library import Library
from del_fi.llm.http import LLMError
from tests._support import FakeEngine, TempDirTest, make_router, write_files


class RouterTest(TempDirTest):
    def start(self, engine=None, **kw):
        self.router = make_router(self.tmp, engine, **kw)

    def say(self, text, sender="!a"):
        """One message, one reply. Checks that everything sent fits."""
        replies = self.router.respond(sender, text)
        self.assertEqual(len(replies), 1, replies)
        self.assertLessEqual(byte_len(replies[0]), self.router.limit, replies[0])
        return replies[0]


class TestBrowsing(RouterTest):
    def setUp(self):
        super().setUp()
        self.start()

    def test_menu_page_and_back(self):
        self.assertIn("1 Trails", self.say("hi"))
        self.assertIn("2 Cedar Trail loop", self.say("1"))
        self.assertIn("No dogs.", self.say("2"))
        self.assertIn("1 Creek Loop", self.say("0"))
        self.assertIn("1 Trails", self.say("0"))
        self.assertIn("1 Trails", self.say("0"))      # already at the top

    def test_people_write_numbers_in_many_ways(self):
        for text in ("1", " 1 ", "#1", "!1", "1.", "1)"):
            self.say("menu")
            self.assertIn("Creek Loop", self.say(text), text)

    def test_number_that_is_not_there(self):
        self.say("menu")
        self.assertIn("Pick 1 to 3", self.say("9"))
        self.assertIn("Creek Loop", self.say("1"))   # and the menu still counts

    def test_number_out_of_the_blue_shows_the_menu(self):
        self.assertIn("1 Trails", self.say("2"))

    def test_a_name_jumps(self):
        self.assertIn("No dogs.", self.say("cedar"))
        self.assertIn("rolling boil", self.say("show me boiling"))
        self.assertIn("1 Creek Loop", self.say("trails"))

    def test_ambiguous_name_asks_which(self):
        self.start(files={"a.md": "## Red owl\nHoots.\n## Grey owl\nWhistles.\n"})
        reply = self.say("owl")
        self.assertIn("Which one?", reply)
        self.assertIn("Whistles", self.say("2"))

    def test_more_goes_through_a_long_page(self):
        text = " ".join(f"This is sentence number {i} of the page." for i in range(30))
        self.start(files={"long.md": text, "b.md": "b"})
        self.say("menu")
        seen = self.say("2")
        for _ in range(20):
            if "M more" not in seen.rpartition("\n")[2]:
                break
            seen += "\n" + self.say("m")
            if "0 back" == seen.rpartition("\n")[2]:
                break
        for i in range(30):
            self.assertIn(f"number {i} of", seen)
        self.assertIn("That's all", self.say("more"))

    def test_more_goes_through_a_long_menu(self):
        self.start(files={f"topic-{i:02d}.md": "x" for i in range(30)})
        self.say("hi")
        self.say("m")
        self.assertIn("0 start", self.say("m"))

    def test_page_that_disappears(self):
        self.say("menu")
        self.router._library_changed(Library(self.router.cfg).tree)      # everything is gone
        self.assertIn("nothing to read yet", self.say("1"))

    def test_changed_document_is_served_at_once(self):
        self.say("cedar")
        write_files(self.router.cfg["knowledge_folder"], {"trails.md": "## Cedar Trail loop\nClosed.\n## B\nb\n"})
        self.router.library.refresh()
        self.assertIn("Closed.", self.say("cedar"))

    def test_visitors_do_not_disturb_each_other(self):
        self.say("menu", "!a")
        self.say("menu", "!b")
        self.say("1", "!a")
        self.assertIn("Bleach", self.say("3", "!b"))
        self.assertIn("gravel", self.say("1", "!a"))

    def test_small_talk_and_help(self):
        self.assertIn("0", self.say("?"))
        self.assertIn("TEST-NODE", self.say("who are you?"))
        for text in ("thanks!", "ok thanks", "bye", "how are you?", "test", "never mind"):
            self.assertIsNotNone(self.router.quick("!a", text), text)

    def test_empty_library(self):
        self.router.library.folder = self.router.library.folder / "nowhere"
        self.router.library.refresh()
        self.assertIn("nothing to read yet", self.say("hi"))

    def test_unknown_command(self):
        self.assertIn("!frobnicate", self.say("!frobnicate now"))

    def test_status(self):
        self.assertIn("6 pages", self.say("!status"))


class TestQuestionsWithoutAModel(RouterTest):
    def test_best_page_is_quoted_and_offered(self):
        self.start()
        reply = self.say("how much bleach do I add to a gallon?")
        self.assertIn("8 drops", reply)
        self.assertIn("1 Bleach", reply)
        self.assertIn("Wait 30 minutes", self.say("1"))

    def test_the_open_page_comes_first(self):
        self.start()
        self.say("cedar")
        self.assertIn("No dogs", self.say("can I bring my dog?"))
        self.assertIn("0.8 miles", self.say("how long is it?"))
        self.assertIn("8 drops", self.say("how much bleach per gallon of water?"))

    def test_follow_up_stays_with_the_page_quoted(self):
        self.start()
        self.say("which trail is quietest?")
        self.assertIn("From Cedar Trail loop: 0.8 miles", self.say("how long is it?"))

    def test_nothing_matches(self):
        self.start()
        self.assertIn("don't have anything", self.say("who won the football?"))
        self.start(fallback_message="Ask Sam at the gate.")
        self.assertIn("Ask Sam", self.say("who won the football?"))


class TestQuestions(RouterTest):
    def test_open_page_is_what_the_model_reads(self):
        engine = FakeEngine()
        self.start(engine)
        self.say("cedar")
        self.assertIn("0.8 miles", self.say("how long is it?"))
        self.assertIn("Quietest trail", engine.calls[-1][1]["content"])

    def test_reading_ahead_saves_the_page(self):
        engine = FakeEngine()
        self.start(engine)
        self.say("cedar")
        self.assertTrue(self.router.prepare_next())
        self.assertFalse(self.router.prepare_next())
        self.say("how long is it?")
        ahead, asked = engine.calls
        self.assertEqual(asked[: len(ahead)], ahead)         # nothing read twice

    def test_conversation_only_grows(self):
        engine = FakeEngine(lambda m: f"Answer {len(m)}.")
        self.start(engine)
        self.say("cedar")
        self.router.prepare_next()
        for question in ("how long is it?", "are dogs allowed?", "is it busy?"):
            self.say(question)
        for earlier, later in zip(engine.calls, engine.calls[1:]):
            self.assertEqual(later[: len(earlier)], earlier)

    def test_long_conversations_start_over_with_the_page(self):
        engine = FakeEngine(lambda m: f"Answer {len(m)}.")
        self.start(engine)
        self.say("cedar")
        for i in range(12):
            self.say(f"what about thing {i}, is it busy?")
        self.assertLess(max(len(c) for c in engine.calls), 14)
        self.assertIn("Quietest trail", engine.calls[-1][1]["content"])

    def test_page_from_elsewhere_is_added_and_offered(self):
        engine = FakeEngine("Add 8 drops per gallon.")
        self.start(engine)
        self.say("cedar")
        reply = self.say("how much bleach per gallon of water?")
        self.assertIn("8 drops of household bleach", engine.last)
        self.assertIn("Bleach", reply)

    def test_same_question_again_is_answered_from_memory(self):
        engine = FakeEngine("At 7 in the morning.")
        self.start(engine)
        first = self.say("when does the gate open?", "!a")
        again = self.say("When does the gate open", "!b")
        self.assertEqual(first, again)
        self.assertEqual(len(engine.calls), 1)
        self.say("!retry", "!b")
        self.assertEqual(len(engine.calls), 2)

    def test_not_here_is_said_and_not_remembered(self):
        engine = FakeEngine("I don't have that here.")
        self.start(engine, fallback_message="Try the visitor desk.")
        self.say("when does the gate open for wizards?")
        self.say("when does the gate open for wizards?", "!b")
        self.assertEqual(len(engine.calls), 2)

    def test_model_failure_falls_back_to_the_page(self):
        self.start(FakeEngine(LLMError("timeout", "too slow")))
        with self.assertLogs("del_fi", "WARNING"):
            self.assertIn("8 drops", self.say("how much bleach do I add?"))

    def test_long_answer_continues_with_m(self):
        self.start(FakeEngine("The trail is long and winding. " * 14))
        self.assertIn("M more", self.say("how long is the cedar trail?"))
        self.assertIn("winding", self.say("m"))

    def test_moving_on_during_an_answer_is_respected(self):
        def reply(messages):
            self.router.quick("!a", "menu")            # they gave up waiting
            return "0.8 miles."
        self.start(FakeEngine(reply))
        self.say("cedar")
        self.say("how long is it?")
        self.assertIsNone(self.router.sessions.get("!a").talk)

    def test_notice_offers_pages_already_found(self):
        notices = []

        def reply(messages):
            notices.append(self.router.notice("!a"))
            return "8 drops."
        self.start(FakeEngine(reply))
        self.say("how much bleach do I add?")
        self.assertIn("one moment", notices[0])
        self.assertIn("1 Bleach", notices[0])

    def test_forget(self):
        engine = FakeEngine()
        self.start(engine)
        self.say("cedar")
        self.say("how long is it?")
        self.say("!forget")
        self.say("how long is it?")
        self.assertNotIn("0.8 miles long", str(engine.calls[-1]))


class TestVisits(RouterTest):
    """Whole visits, the way people write."""

    def visit(self, script):
        for said, expected in script:
            with self.subTest(said=said):
                self.assertIn(expected, self.say(said))

    def test_newcomer_reads_then_asks(self):
        def reply(messages):
            question = messages[-1]["content"].rpartition("Question")[2]
            return "No, dogs aren't allowed." if "dog" in question else "It is 0.8 miles long."
        self.start(FakeEngine(reply))
        self.visit([
            ("Hello!", "TEST-NODE"), ("1", "Cedar"), ("2", "0.8 miles"),
            ("can I bring my dog?", "No"), ("how long is it", "0.8"), ("thanks", ""),
            ("0", "Cedar Trail loop"), ("3", "step-free"), ("MENU", "Safe water")])

    def test_visit_without_any_model(self):
        self.start()
        self.visit([
            ("hey there", "1 Trails"), ("water", "Boiling"), ("2", "8 drops"), ("back", "Boiling"),
            ("are dogs welcome on the creek loop?", "Dogs on a leash"), ("1", "CREEK LOOP"), ("home", "Trails")])


class TestExtras(RouterTest):
    def test_board(self):
        self.start(board_enabled=True)
        self.say("!post Bridge is out on the creek loop")
        self.assertIn("Bridge is out", self.say("!board", "!b"))
        self.assertIn("!board", self.say("?"))

    def test_no_board(self):
        self.start()
        self.assertIn("no message board", self.say("!board"))

    def test_announcements_get_no_reply(self):
        self.start()
        self.assertEqual(self.router.quick("!c", "DEL-FI:1:ANNOUNCE:OTHER:x"), [])

    def test_first_visit_is_remembered(self):
        self.start()
        self.assertIn("this is TEST-NODE", self.say("hi"))
        self.start()
        self.assertNotIn("this is", self.say("hi"))


if __name__ == "__main__":
    unittest.main()
