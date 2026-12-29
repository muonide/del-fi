"""Radio manners (del_fi/core/dispatcher.py)."""

import threading
import time
import unittest

from del_fi.core.dispatcher import OOPS, Dispatcher


class SlowRouter:
    """Questions end with "?". They wait until let_go is set."""

    def __init__(self):
        self.let_go = threading.Event()
        self.ahead = threading.Event()
        self.answered = []

    def quick(self, sender, text):
        if text == "boom":
            raise RuntimeError("boom")
        return None if text.endswith("?") else [f"menu for {text}"]

    def answer(self, sender, text):
        self.let_go.wait(5)
        if text == "crash?":
            raise RuntimeError("crash")
        self.answered.append(text)
        return [f"answer to {text}"]

    def notice(self, sender, waiting=0):
        return f"one moment ({waiting})"

    def prepare_next(self):
        self.ahead.set()


class DispatcherTest(unittest.TestCase):
    def start(self, **cfg):
        self.router = SlowRouter()
        self.sent = []
        self.now = 0.0
        cfg = {"notice_seconds": 0, **cfg}
        self.d = Dispatcher(cfg, self.router, lambda to, text: self.sent.append((to, text)) or True,
                            clock=lambda: self.now, sleep=lambda s: None)
        self.d.start()
        self.addCleanup(self.d.stop)
        self.addCleanup(self.router.let_go.set)

    def wait(self, condition):
        deadline = time.monotonic() + 5
        while not condition():
            self.assertLess(time.monotonic(), deadline, self.sent)
            time.sleep(0.002)


class TestDispatcher(DispatcherTest):
    def test_menus_work_while_the_model_is_busy(self):
        self.start()
        self.d.handle("!a", "why?")
        self.d.handle("!b", "1")
        self.assertEqual(self.sent, [("!b", "menu for 1")])
        self.router.let_go.set()
        self.wait(lambda: ("!a", "answer to why?") in self.sent)

    def test_follow_ups_are_not_held_back(self):
        self.start()
        self.router.let_go.set()
        for i in range(5):
            self.d.handle("!a", f"{i}?")
            self.wait(lambda: len(self.sent) == i + 1)
        self.assertEqual(self.sent[-1], ("!a", "answer to 4?"))

    def test_flood_is_slowed_and_told_once(self):
        self.start(rate_limit_burst=2, rate_limit_seconds=10)
        self.router.let_go.set()
        for i in range(2):
            self.d.handle("!a", f"{i}?")
            self.wait(lambda: not self.d.busy)
        for _ in range(3):
            self.d.handle("!a", "again?")
        self.assertEqual(sum("lot of questions" in t for _, t in self.sent), 1)
        self.now = 11
        self.d.handle("!a", "later?")
        self.wait(lambda: ("!a", "answer to later?") in self.sent)

    def test_one_person_cannot_fill_the_queue(self):
        self.start()
        for i in range(4):
            self.d.handle("!a", f"{i}?")
        self.assertEqual([t for _, t in self.sent], ["Still working on your last question, one moment."])
        self.d.handle("!b", "mine?")
        self.router.let_go.set()
        self.wait(lambda: ("!b", "answer to mine?") in self.sent)
        self.assertEqual(self.router.answered, ["0?", "1?", "mine?"])

    def test_full_queue(self):
        self.start(query_queue_size=2)
        for sender in ("!a", "!b", "!c"):
            self.d.handle(sender, "x?")
        self.assertEqual([to for to, _ in self.sent], ["!c"])

    def test_notice_once_and_only_when_slow(self):
        self.start(notice_seconds=0.02)
        self.d.handle("!a", "why?")
        self.d.handle("!b", "how?")
        self.wait(lambda: len(self.sent) == 2)
        self.assertEqual(sorted(self.sent), [("!a", "one moment (0)"), ("!b", "one moment (1)")])
        self.router.let_go.set()
        self.wait(lambda: len(self.sent) == 4)

    def test_quick_answer_needs_no_notice(self):
        self.start(notice_seconds=0.05)
        self.router.let_go.set()
        self.d.handle("!a", "why?")
        self.wait(lambda: self.sent)
        time.sleep(0.1)
        self.assertEqual(self.sent, [("!a", "answer to why?")])

    def test_errors_are_answered_and_survived(self):
        self.start()
        self.router.let_go.set()
        with self.assertLogs("del_fi", "ERROR"):
            self.d.handle("!a", "boom")
            self.d.handle("!a", "crash?")
            self.wait(lambda: len(self.sent) == 2)
        self.assertEqual(self.sent, [("!a", OOPS)] * 2)
        self.d.handle("!a", "still there?")
        self.wait(lambda: self.sent[-1] == ("!a", "answer to still there?"))

    def test_reads_ahead_when_idle(self):
        self.start()
        self.d.handle("!a", "1")
        self.assertTrue(self.router.ahead.wait(5))


if __name__ == "__main__":
    unittest.main()
