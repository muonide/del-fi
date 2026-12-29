"""Markdown to plain sections (del_fi/library/markdown.py)."""

import unittest

from del_fi.library.markdown import inline, parse, plain


class TestSections(unittest.TestCase):
    def test_lone_top_heading_is_the_title(self):
        doc = parse("# Trails\nAll about trails.\n## Creek\nFlat.\n### Parking\nSix cars.\n## Cedar\nNo dogs.\n")
        self.assertEqual(doc.title, "Trails")
        self.assertEqual(doc.root.text, "All about trails.")
        self.assertEqual([s.title for s in doc.root.children], ["Creek", "Cedar"])
        self.assertEqual(doc.root.children[0].children[0].text, "Six cars.")

    def test_front_matter_title(self):
        doc = parse("---\ntitle: Field notes\n---\n# One\na\n# Two\nb\n")
        self.assertEqual(doc.title, "Field notes")
        self.assertEqual(len(doc.root.children), 2)

    def test_underlined_headings(self):
        doc = parse("Guide\n=====\nIntro.\n\nWater\n-----\nBoil it.\n")
        self.assertEqual(doc.title, "Guide")
        self.assertEqual(doc.root.children[0].title, "Water")

    def test_hash_in_code_is_not_a_heading(self):
        doc = parse("## Setup\n```\n# a comment\nrun it\n```\n")
        self.assertEqual(len(doc.root.children), 1)
        self.assertEqual(doc.root.children[0].text, "# a comment\nrun it")

    def test_skipped_and_deep_levels(self):
        doc = parse("## A\n#### B\nb\n##### C\nc\n## D\nd\n")
        self.assertEqual([s.title for s in doc.root.children], ["A", "D"])
        self.assertEqual(doc.root.children[0].children[0].text, "b\nC:\nc")

    def test_windows_file_and_empty_file(self):
        self.assertEqual(parse("\ufeff# T\r\n\r\ntext\r\n").root.text, "text")
        self.assertEqual(parse("").root.text, "")


class TestPlainText(unittest.TestCase):
    def test_markup_goes_words_stay(self):
        self.assertEqual(
            inline("**Bold** and *soft*, `code`, [a link](http://x.y), snake_case, 2 * 3 * 4<br>end"),
            "Bold and soft, code, a link, snake_case, 2 * 3 * 4 end")

    def test_wrapped_paragraph_becomes_one_line(self):
        self.assertEqual(plain("one\ntwo\n\nthree"), "one two\nthree")

    def test_lists_and_quotes(self):
        self.assertEqual(plain("* a\n  more\n* b\n1) c\n> quoted"), "- a more\n- b\n1. c quoted")

    def test_two_column_table_needs_no_header(self):
        self.assertEqual(plain("| Trail | Length |\n|---|---|\n| Cedar | 0.8 mi |"), "Cedar: 0.8 mi")

    def test_wide_table_names_its_columns(self):
        table = "| Trail | Miles | Dogs |\n|---|---|---|\n| Cedar | 0.8 | no |\n| Creek | 1.2 | |"
        self.assertEqual(plain(table), "Cedar: Miles 0.8; Dogs no\nCreek: Miles 1.2")


if __name__ == "__main__":
    unittest.main()
