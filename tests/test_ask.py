"""Small decisions around the model's answers (del_fi/core/ask.py), and
where each visitor is (del_fi/core/session.py)."""

import unittest

from del_fi.core.ask import _said_enough, clean_answer, is_not_here
from del_fi.core.session import Sessions


class TestAnswers(unittest.TestCase):
    def test_not_here(self):
        for text in ("I don't have that here.", "The pages do not mention parking.",
                     "There is no information about that."):
            self.assertTrue(is_not_here(text), text)
        for text in ("No dogs are allowed.", "You don't need a permit.", "No, it is closed.",
                     "I don't have the exact time, but the gate closes at sunset."):
            self.assertFalse(is_not_here(text), text)

    def test_clean(self):
        self.assertEqual(clean_answer('Answer:  It is **0.8** miles.\n'), "It is 0.8 miles.")
        self.assertEqual(clean_answer('"Yes."'), "Yes.")
        self.assertEqual(clean_answer(""), "")

    def test_stops_after_a_full_answer(self):
        self.assertFalse(_said_enough("It is 0.8 miles long. Dogs"))
        self.assertTrue(_said_enough("It is quite a long way. " * 7 + "And"))


class TestSessions(unittest.TestCase):
    def test_forgotten_after_a_while(self):
        now = [0.0]
        sessions = Sessions(60, clock=lambda: now[0])
        sessions.get("!a").place = "x"
        now[0] = 50
        self.assertEqual(sessions.get("!a").place, "x")
        now[0] = 200
        self.assertEqual(sessions.get("!a").place, "")

    def test_number_of_sessions_is_bounded(self):
        sessions = Sessions(60)
        for i in range(700):
            sessions.get(f"!{i}")
        self.assertEqual(len(sessions), 500)


if __name__ == "__main__":
    unittest.main()
