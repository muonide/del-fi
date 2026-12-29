"""Folders of documents as menus and pages (del_fi/library/library.py)."""

import os
import threading
import time
import unittest
from pathlib import Path

from del_fi.library.library import (
    LABEL_CHARS, PAGE_CHARS, Library, find_by_name, short_label, split_text, title_from_name,
)
from tests._support import TempDirTest, make_config, write_files


class LibraryTest(TempDirTest):
    def library(self, files=None) -> Library:
        self.cfg = make_config(self.tmp, files)
        library = Library(self.cfg)
        library.refresh()
        return library

    def labels(self, node) -> list[str]:
        return [c.label for c in node.children]

    def write(self, name, text):
        write_files(self.cfg["knowledge_folder"], {name: text})


class TestTree(LibraryTest):
    def test_folder_file_heading(self):
        root = self.library().tree.root
        self.assertEqual(self.labels(root), ["Trails", "Visiting", "Safe water"])
        self.assertEqual(self.labels(root.children[0]), ["Creek Loop", "Cedar Trail loop", "Marsh Boardwalk"])

    def test_menu_with_one_line_is_skipped(self):
        visiting = self.library().tree.root.children[1]
        self.assertIn("opens at 7", visiting.text)
        self.assertEqual(visiting.children, [])

    def test_every_node_is_a_menu_or_a_page(self):
        tree = self.library({"a.md": "# A\nIntro text.\n## One\n1\n## Two\n2\n", "b/c.md": "x"}).tree
        for node in tree.root.walk():
            self.assertNotEqual(bool(node.text), bool(node.children), node.id)
            for child in node.children:
                self.assertIs(child.parent, node)

    def test_numbered_names_set_the_order(self):
        root = self.library({"10_z.md": "z", "2_a.md": "a", "1-m.md": "m"}).tree.root
        self.assertEqual(self.labels(root), ["M", "A", "Z"])

    def test_hidden_and_foreign_files_are_left_out(self):
        root = self.library({"a.md": "a", ".secret.md": "s", "_draft.md": "d", "pic.jpg": "x"}).tree.root
        self.assertEqual(self.labels(root), ["A"])

    def test_same_heading_twice_can_be_told_apart(self):
        root = self.library({"a.md": "## Notes\none\n## Notes\ntwo\n"}).tree.root
        first, second = root.children[0].children
        self.assertNotEqual(first.id, second.id)
        self.assertEqual([first.label, second.label], ["Notes", "Notes (2)"])

    def test_long_text_without_headings_is_cut_and_marked(self):
        text = "\n".join(f"Paragraph {i} says something of its own. " + "word " * 30 for i in range(40))
        node = self.library({"long.txt": text}).tree.root.children[0]
        self.assertTrue(node.children)
        self.assertTrue(all(c.draft for c in node.children))
        kept = "".join(p.text for p in node.walk())
        self.assertEqual("".join(kept.split()), "".join(text.split()))
        self.assertTrue(all(len(p.text) <= PAGE_CHARS for p in node.walk()))

    def test_unreadable_file_does_not_take_the_rest_down(self):
        library = self.library({"good.md": "fine", "bad.pdf": "this is no pdf"})
        self.assertEqual(self.labels(library.tree.root), ["Good"])
        report = {r.name: r for r in library.tree.reports}["bad.pdf"]
        self.assertTrue(report.error)

    def test_empty_folder(self):
        self.assertEqual(self.library({}).tree.pages, [])


class TestChanges(LibraryTest):
    def test_refresh_only_reports_real_changes(self):
        library = self.library()
        seen = []
        library.on_change(seen.append)
        self.assertFalse(library.refresh())
        self.write("new.md", "Something new.")
        self.assertTrue(library.refresh())
        self.assertEqual(len(seen), 1)
        self.assertIn("New", self.labels(library.tree.root))
        os.remove(Path(self.cfg["knowledge_folder"]) / "new.md")
        library.refresh()
        self.assertNotIn("New", self.labels(library.tree.root))

    def test_watch_picks_up_a_new_file(self):
        library = self.library()
        changed, stop = threading.Event(), threading.Event()
        self.addCleanup(stop.set)
        library.on_change(lambda tree: changed.set())
        library.watch(0.02, stop)
        self.write("new.md", "Something new.")
        self.assertTrue(changed.wait(5))

    def test_rename_hide_and_order_leave_the_documents_alone(self):
        library = self.library()
        path = Path(self.cfg["knowledge_folder"]) / "trails.md"
        before = path.read_text(encoding="utf-8")
        cedar, creek = "trails.md#cedar-trail-loop", "trails.md#creek-loop"
        library.change_page(cedar, label="Quiet cedar walk")
        library.change_page("trails.md#marsh-boardwalk", hide=True)
        library.reorder("trails.md", [cedar, creek])
        self.assertEqual(self.labels(library.tree.get("trails.md")), ["Quiet cedar walk", "Creek Loop"])
        self.assertEqual(path.read_text(encoding="utf-8"), before)

        again = Library(self.cfg)                # and they last
        again.refresh()
        self.assertEqual(again.tree.version, library.tree.version)
        library.change_page(cedar, label="")     # empty: the original name
        self.assertEqual(library.tree.get(cedar).label, "Cedar Trail loop")

    def test_broken_menu_file_is_ignored(self):
        library = self.library()
        for text in ("{{{", "- a list", "pages: 3\norder: x\n", "pages:\n  a: b\n"):
            library.menu_file.write_text(text, encoding="utf-8")
            library.refresh()
            self.assertEqual(len(library.tree.root.children), 3, text)

    def test_files_outside_the_folder_are_refused(self):
        library = self.library()
        for name in ("../config.yaml", "/etc/passwd", "nope.pdf"):
            with self.assertRaises(FileNotFoundError):
                library.save_pdf_text(name, "x")


class TestNames(LibraryTest):
    def test_title_from_name(self):
        self.assertEqual(title_from_name("02_cedar-loop.md"), "Cedar loop")
        self.assertEqual(title_from_name("2024.pdf"), "2024")

    def test_short_label(self):
        self.assertEqual(short_label("Chapter 3: Water"), "Water")
        self.assertEqual(short_label("SAFE WATER"), "Safe water")
        self.assertEqual(short_label("Boiling: the surest way to make water safe"), "Boiling")
        for title in ("x" * 90, "How to make sure that the water you have is safe to drink"):
            self.assertLessEqual(len(short_label(title)), LABEL_CHARS + 1)

    def test_split_text_keeps_everything(self):
        """The last short piece once went to the wrong place."""
        for size in range(1, 60, 7):
            text = "\n".join(f"Line {i} is here." for i in range(size))
            pieces = split_text(text, 100)
            self.assertEqual("\n".join(pieces), text)
        self.assertEqual("".join(split_text("a" * 250, 100)), "a" * 250)

    def test_find_by_name(self):
        tree = self.library().tree
        self.assertEqual([n.label for n in find_by_name(tree, "cedar trail")], ["Cedar Trail loop"])
        self.assertEqual([n.label for n in find_by_name(tree, "trails")], ["Trails"])
        self.assertEqual([n.label for n in find_by_name(tree, "boil")], ["Boiling"])
        self.assertEqual(find_by_name(tree, "dragons"), [])


if __name__ == "__main__":
    unittest.main()
