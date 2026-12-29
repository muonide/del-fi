"""Finding pages (del_fi/library/search.py)."""

import threading
import unittest
from array import array

from del_fi.library.library import Library
from del_fi.library.search import Index, VectorStore, quote
from del_fi.llm.http import LLMError
from tests._support import TempDirTest, make_config


class FakeEmbedder:
    """Three dimensions: walking, water, time."""

    model = "fake"
    available = True

    def __init__(self):
        self.read = 0
        self.fails = False

    def _vector(self, text):
        text = text.lower()
        row = [sum(w in text for w in words) + 0.01 for words in (
            ("trail", "loop", "boardwalk", "stroll"), ("water", "bleach", "thirsty"), ("gate", "sunset", "late"))]
        size = sum(x * x for x in row) ** 0.5
        return array("f", (x / size for x in row))

    def query(self, text):
        return self._vector(text)

    def pages(self, pages):
        if self.fails:
            raise LLMError("unavailable")
        self.read += len(pages)
        return [self._vector(f"{title} {text}") for title, text in pages]


class TestSearch(TempDirTest):
    def setUp(self):
        super().setUp()
        self.library = Library(make_config(self.tmp))
        self.library.refresh()

    def best(self, index, question, context=""):
        return index.search(question, context)[0].node.label

    def test_by_words(self):
        index = Index(self.library.tree)
        self.assertEqual(self.best(index, "how many drops of bleach?"), "Bleach")
        self.assertEqual(self.best(index, "is the boardwalk step-free"), "Marsh Boardwalk")
        self.assertEqual(index.search("quantum chromodynamics"), [])

    def test_what_came_before_decides_a_follow_up(self):
        index = Index(self.library.tree)
        self.assertEqual(self.best(index, "how long is it?", "Cedar Trail loop"), "Cedar Trail loop")
        self.assertEqual(self.best(index, "how long is it?", "Creek Loop"), "Creek Loop")

    def test_a_new_subject_wins_over_what_came_before(self):
        index = Index(self.library.tree)
        self.assertEqual(self.best(index, "how much bleach per gallon of water?", "Cedar Trail loop"), "Bleach")

    def test_by_meaning(self):
        store = VectorStore(FakeEmbedder(), self.tmp)
        index = Index(self.library.tree, store)
        self.assertEqual(index.search("anywhere for a stroll"), [])     # no vectors yet: words
        self.assertTrue(store.fill(index, threading.Event()))
        self.assertIn(self.best(index, "anywhere for a stroll"),
                      ("Creek Loop", "Cedar Trail loop", "Marsh Boardwalk"))
        self.assertEqual(len({h.node.id for h in index.search("trail", limit=9)}), len(index.search("trail", limit=9)))

    def test_vectors_are_kept_and_only_new_pages_read(self):
        embedder = FakeEmbedder()
        store = VectorStore(embedder, self.tmp)
        index = Index(self.library.tree, store)
        store.fill(index, threading.Event())
        self.assertEqual(embedder.read, len(index.chunks))
        again = VectorStore(embedder, self.tmp)
        self.assertEqual(again.missing(index), 0)

    def test_failing_search_model_falls_back_to_words(self):
        embedder = FakeEmbedder()
        embedder.fails = True
        store = VectorStore(embedder, self.tmp)
        index = Index(self.library.tree, store)
        with self.assertLogs("del_fi", "WARNING"):
            self.assertFalse(store.fill(index, threading.Event()))
        self.assertEqual(self.best(index, "bleach"), "Bleach")


class TestQuote(unittest.TestCase):
    def test_picks_the_sentence_that_matches(self):
        text = "Open all year. Dogs are not allowed. Bring boots."
        self.assertEqual(quote(text, "are dogs allowed", 25), "Dogs are not allowed.")
        self.assertEqual(quote("", "x", 100), "")


if __name__ == "__main__":
    unittest.main()
