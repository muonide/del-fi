"""PDFs as topics and pages (del_fi/library/pdf.py). Skipped without PyMuPDF."""

import unittest
import unittest.mock
from pathlib import Path

from del_fi.library import pdf
from del_fi.library.library import Library
from del_fi.library.markdown import parse
from tests._support import TempDirTest, make_config

BODY = ("Store at least one gallon of water per person per day. Keep enough for three days. "
        "Rotate the supply every six months and label each container with the date. ")


def make_pdf(path, bookmarks=False, header=True, columns=False):
    import pymupdf
    doc = pymupdf.open()
    for i, (title, word) in enumerate([("Water", "water"), ("Food", "food"), ("Shelter", "shelter")]):
        page = doc.new_page(width=612, height=792)
        if header:
            page.insert_text((72, 40), "County Handbook 2024", fontsize=9)
            page.insert_text((300, 770), str(i + 1), fontsize=9)
        page.insert_text((72, 100), title, fontsize=11 if bookmarks else 20, fontname="helv" if bookmarks else "hebo")
        text = BODY.replace("water", word) * 3
        if columns:
            page.insert_textbox((72, 130, 290, 700), "Left column first. " + text, fontsize=11)
            page.insert_textbox((320, 130, 540, 700), "Right column second. " + text, fontsize=11)
        else:
            page.insert_textbox((72, 130, 540, 700), text, fontsize=11)
    if bookmarks:
        doc.set_toc([[1, "Water", 1], [1, "Food", 2], [1, "Shelter", 3]])
    doc.save(path)
    doc.close()


@unittest.skipUnless(pdf.available(), "PyMuPDF not installed")
class TestPdf(TempDirTest):
    def extract(self, **kw):
        path = str(Path(self.tmp) / "book.pdf")
        make_pdf(path, **kw)
        found = pdf.extract(path)
        return found, parse(found.markdown)

    def headings(self, doc):
        return [s.title for s in doc.root.children]

    def test_headings_from_letter_size(self):
        found, doc = self.extract()
        self.assertEqual(self.headings(doc), ["Water", "Food", "Shelter"])
        self.assertIn("one gallon", doc.root.children[0].text)

    def test_bookmarks_find_headings_set_like_body_text(self):
        found, doc = self.extract(bookmarks=True)
        self.assertEqual(found.method, "bookmarks")
        self.assertEqual(self.headings(doc), ["Water", "Food", "Shelter"])

    def test_running_headers_and_page_numbers_go(self):
        found, _ = self.extract()
        self.assertNotIn("County Handbook", found.markdown)

    def test_columns_are_read_one_after_the_other(self):
        found, _ = self.extract(columns=True)
        text = found.markdown
        self.assertLess(text.index("Left column"), text.index("Right column"))
        self.assertNotIn("Left column first. Right", text)
        self.assertGreater(text.index("Right column"), text.index("label each"))

    def test_scan_is_explained(self):
        import pymupdf
        path = str(Path(self.tmp) / "scan.pdf")
        doc = pymupdf.open()
        for _ in range(3):
            page = doc.new_page()
            pix = pymupdf.Pixmap(pymupdf.csGRAY, pymupdf.IRect(0, 0, 50, 50))
            pix.clear_with(200)
            page.insert_image(page.rect, pixmap=pix)
        doc.save(path)
        with self.assertRaisesRegex(pdf.PdfError, "ocrmypdf"):
            pdf.extract(path)

    def test_password_is_explained(self):
        import pymupdf
        path = str(Path(self.tmp) / "locked.pdf")
        doc = pymupdf.open()
        doc.new_page().insert_text((72, 72), "secret")
        doc.save(path, encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="a", user_pw="b")
        with self.assertRaisesRegex(pdf.PdfError, "(?i)password"):
            pdf.extract(path)

    def test_in_the_library_with_a_corrected_text(self):
        cfg = make_config(self.tmp, {})
        folder = Path(cfg["knowledge_folder"])
        folder.mkdir(exist_ok=True)
        make_pdf(str(folder / "book.pdf"))
        library = Library(cfg)
        library.refresh()
        book = library.tree.root.children[0]
        self.assertEqual([c.label for c in book.children], ["Water", "Food", "Shelter"])

        with unittest.mock.patch.object(pdf, "extract", side_effect=AssertionError("read twice")):
            again = Library(cfg)
            again.refresh()                       # from the cache
            self.assertEqual(again.tree.version, library.tree.version)

        text = library.pdf_text("book.pdf").replace("Shelter", "Staying dry")
        library.save_pdf_text("book.pdf", text)
        self.assertEqual(library.tree.root.children[0].children[2].label, "Staying dry")
        self.assertTrue(library.tree.reports[0].edited)
        library.save_pdf_text("book.pdf", None)
        self.assertEqual(library.tree.root.children[0].children[2].label, "Shelter")


class TestWithoutPyMuPDF(TempDirTest):
    def test_owner_is_told_what_to_install(self):
        cfg = make_config(self.tmp, {"a.md": "fine", "b.pdf": "x"})
        with unittest.mock.patch.object(pdf, "_pymupdf", side_effect=pdf.PdfError("Reading PDFs needs PyMuPDF")), \
                self.assertLogs("del_fi", "WARNING"):
            library = Library(cfg)
            library.refresh()
        self.assertEqual(len(library.tree.pages), 1)
        self.assertIn("PyMuPDF", {r.name: r.error for r in library.tree.reports}["b.pdf"])


if __name__ == "__main__":
    unittest.main()
