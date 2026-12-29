"""Menus and pages as messages (del_fi/core/screens.py)."""

import re
import unittest

from del_fi.core.formatter import byte_len
from del_fi.core.screens import answer_parts, menu_screen, pack, page_parts
from del_fi.library.library import Node
from del_fi.mesh import airtime

LIMIT = 200


def menu(count, label="Topic number {}"):
    root = Node("", "NODE", "NODE")
    root.children = [Node(str(i), label.format(i), label.format(i), "text", parent=root) for i in range(1, count + 1)]
    return root


class TestMenus(unittest.TestCase):
    def test_every_line_appears_once_in_order(self):
        for count in (1, 7, 8, 30, 120):
            root, start, numbers = menu(count), 0, []
            while True:
                text, start = menu_screen(root, start, LIMIT)
                self.assertLessEqual(byte_len(text), LIMIT)
                self.assertEqual("M more" in text, bool(start))
                numbers += [int(n) for n in re.findall(r"^(\d+) Topic", text, re.M)]
                if not start:
                    break
            self.assertEqual(numbers, list(range(1, count + 1)))

    def test_back_only_below_the_top(self):
        root = menu(3)
        self.assertNotIn("0 back", menu_screen(root, 0, LIMIT)[0])
        root.children[0].children = menu(2).children
        self.assertTrue(menu_screen(root.children[0], 0, LIMIT)[0].endswith("0 back"))


class TestPages(unittest.TestCase):
    def page(self, text):
        root = Node("", "NODE", "NODE")
        return Node("p", "Safe water", "Safe water", text, parent=root)

    def test_parts_fit_and_lose_nothing(self):
        texts = ["Short.", "One sentence here. " * 60, "word " * 300, "é" * 900, "- item\n" * 90, "x" * 700]
        for text in texts:
            for limit in (80, 200, 220):
                parts = page_parts(self.page(text), limit)
                self.assertTrue(all(byte_len(p) <= limit for p in parts), (text[:10], limit))
                body = [re.sub(r"\n(?:M more \d+/\d+, )?0 back$", "", p) for p in parts]
                joined = "".join("".join(body).removeprefix("SAFE WATER").split())
                self.assertEqual(joined, "".join(text.split()))

    def test_page_that_just_fits_stays_whole(self):
        head, foot = byte_len("SAFE WATER\n"), byte_len("\n0 back")
        self.assertEqual(len(page_parts(self.page("x" * (LIMIT - head - foot)), LIMIT)), 1)
        self.assertEqual(len(page_parts(self.page("x" * (LIMIT - head - foot + 1)), LIMIT)), 2)

    def test_ends_at_a_sentence(self):
        first = page_parts(self.page("This is a sentence of some length here. " * 12), LIMIT)[0]
        self.assertTrue(first.split("\nM more")[0].endswith("."))

    def test_pack_of_nothing(self):
        self.assertEqual(pack("", 100), [""])


class TestAnswers(unittest.TestCase):
    def test_offers_only_what_fits(self):
        pages = menu(3, "A fairly long page name {}").children
        parts, offered = answer_parts("Yes. " + "x" * 120, pages, LIMIT)
        self.assertLessEqual(byte_len(parts[0]), LIMIT)
        self.assertEqual(offered, 2)
        self.assertIn("\nSee: 1 A fairly long page name 1, 2 ", parts[0])
        parts, offered = answer_parts("x" * 195, pages, LIMIT)
        self.assertEqual((len(parts), offered), (1, 0))


class TestAirtime(unittest.TestCase):
    def test_long_messages_take_about_two_seconds(self):
        self.assertAlmostEqual(airtime.seconds(200), 1.9, delta=0.2)
        self.assertLess(airtime.seconds(200, airtime.MEDIUM_FAST), 0.7)


if __name__ == "__main__":
    unittest.main()
