"""Scripted visits (del_fi/bench.py), with no model."""

import io
import unittest
from pathlib import Path

from del_fi import bench
from tests._support import TempDirTest, make_config

SCRIPT = """
- visit: Reads about water
  messages:
    - say: menu
      expect: Safe water
    - say: how much bleach per gallon?
      expect: 8 drops
      avoid: rolling boil
"""


class TestBench(TempDirTest):
    def run_bench(self, script="", name="visits.yaml"):
        path = ""
        if script:
            path = str(Path(self.tmp) / name)
            Path(path).write_text(script, encoding="utf-8")
        out = io.StringIO()
        code = bench.run(make_config(self.tmp), path, out)
        return code, out.getvalue()

    def test_all_as_expected(self):
        code, out = self.run_bench(SCRIPT)
        self.assertEqual(code, 0, out)
        self.assertIn("2 of 2 replies as expected", out)
        self.assertFalse((Path(self.tmp) / "seen_senders.txt").exists())

    def test_wrong_reply_fails(self):
        code, out = self.run_bench(SCRIPT.replace("8 drops", "9 drops"))
        self.assertEqual(code, 1)
        self.assertIn("NOT AS EXPECTED: 9 drops", out)

    def test_plain_list_of_questions(self):
        code, out = self.run_bench("# comment\nhow long is the creek loop?\n\n", "q.txt")
        self.assertEqual(code, 0)
        self.assertIn("1.2 miles", out)

    def test_without_a_script(self):
        code, out = self.run_bench()
        self.assertEqual(code, 0)
        self.assertIn("5 questions", out)

    def test_bad_script(self):
        for text in ("a: b", "- visit: x", "- messages: [hi]", "["):
            code, out = self.run_bench(text)
            self.assertEqual(code, 1)
            self.assertIn("ERROR", out)


if __name__ == "__main__":
    unittest.main()
