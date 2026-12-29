"""PDF to Markdown, so a PDF gets the same menus and pages as a Markdown file.

A PDF has no headings, only text at positions. This module puts the text
back in reading order (columns, tables), drops running headers and page
numbers, and finds the headings: from the PDF's bookmarks when it has
them, else from lines set larger or bolder than the body text.

The result is ordinary Markdown. When it comes out wrong, the owner can
save it next to the PDF as "name.pdf.md", fix it there, and Del-Fi reads
that instead (see library.py).

Needs PyMuPDF ("pip install 'pymupdf<2'"); without it PDFs are reported
as unreadable and everything else works.
"""

import logging
import re
import statistics
from collections import Counter
from dataclasses import dataclass

log = logging.getLogger("del_fi.library.pdf")

# Bump when the output changes, so cached extractions are redone.
EXTRACTOR_VERSION = 1

MARGIN = 0.09                # top and bottom share of a page where headers live
MIN_PAGE_CHARS = 25          # fewer characters than this: a page without text
MAX_HEADING_CHARS = 110
MAX_HEADING_LEVELS = 3
MIN_TABLE_RULES = 4          # drawn lines on a page before it can hold a table

_LEADER = re.compile(r"(?:\.\s?){4,}\s*\w{0,6}\s*$|\s{3,}\d{1,4}\s*$")
_PAGE_NUMBER = re.compile(r"^(?:page\s*)?[-–|\s]*(?:\d{1,4}|[ivxl]{1,6})(?:\s*(?:/|of)\s*\d+)?[-–|\s]*$", re.I)
_BULLET = re.compile(r"^[•▪●◦‣·\uf0b7\uf0a7o–-]\s+(?=\S)")
_NUMBERED = re.compile(r"^\(?\d{1,2}[.)]\s+\S")
_CHAPTER = re.compile(r"^(?:chapter|part|unit|module|lesson|appendix)\s+(?:\d+|[ivx]+|[a-z])\b", re.I)
_CAPTION = re.compile(r"^(?:fig(?:ure|\.)|table|photo|source|map)\b", re.I)


class PdfError(Exception):
    """A PDF that can't be read, with a message meant for the owner."""


@dataclass
class Extraction:
    markdown: str
    note: str = ""       # what the owner should know, "" when all went well
    method: str = ""     # how headings were found: bookmarks, font, none


@dataclass
class _Line:
    text: str
    size: float
    bold: bool
    x0: float
    y0: float
    x1: float
    y1: float
    level: int = 0       # heading level once known
    table: str = ""      # Markdown table standing in for its lines


def available() -> bool:
    try:
        _pymupdf()
        return True
    except PdfError:
        return False


def _pymupdf():
    try:
        import pymupdf
        if hasattr(pymupdf, "no_recommend_layout"):
            pymupdf.no_recommend_layout()  # it prints an advert on stdout
        return pymupdf
    except ImportError:
        try:
            import fitz  # PyMuPDF before 1.24.3
            return fitz
        except ImportError:
            raise PdfError("Reading PDFs needs PyMuPDF: pip install 'pymupdf<2'") from None


def extract(path: str) -> Extraction:
    """Read a PDF into Markdown. Raises PdfError with a plain explanation."""
    mupdf = _pymupdf()
    try:
        mupdf.TOOLS.mupdf_display_errors(False)
        doc = mupdf.open(path)
    except Exception as e:
        raise PdfError(f"This file isn't a readable PDF ({e}).") from e
    with doc:
        if doc.needs_pass:
            raise PdfError("This PDF is locked with a password. Save an unlocked copy.")
        if not doc.page_count:
            raise PdfError("This PDF has no pages.")
        # Finding tables is slow (0.1 s a page on a PC), so look only where
        # more is drawn than the frame or logo every page of the file carries.
        rules = [len(doc[i].get_cdrawings()) for i in range(doc.page_count)]
        frame = statistics.median(rules) if len(rules) >= 5 else 0
        pages = [
            _page_lines(mupdf, doc[i], rules[i] >= frame + MIN_TABLE_RULES)
            for i in range(doc.page_count)
        ]
        bookmarks = [(lvl, " ".join(t.split()), page) for lvl, t, page, *_ in doc.get_toc()]
        title = " ".join((doc.metadata or {}).get("title", "") .split()) if doc.metadata else ""

    empty = sum(1 for p in pages if sum(len(ln.text) for ln in p) < MIN_PAGE_CHARS)
    if empty >= max(1, 0.7 * len(pages)):
        raise PdfError(
            "This PDF is scanned pictures, so there is no text to read. "
            "Run 'ocrmypdf scan.pdf readable.pdf' on a computer and load the new file."
        )

    _drop_running_lines(pages)
    pages = [p for p in pages if not _is_contents_page(p)]
    lines = [ln for p in pages for ln in p]
    if not lines:
        raise PdfError("No readable text was found in this PDF.")

    method = "none"
    if _mark_from_bookmarks(pages, bookmarks):
        method = "bookmarks"
    elif _mark_from_fonts(pages):
        method = "font"

    if method == "font":
        _promote_chapters(pages)

    notes = []
    if empty > 2 and empty > 0.05 * (len(pages) + empty):
        notes.append(f"{empty} pages have no text (pictures or blank).")
    if method == "none":
        notes.append("No headings were found, so pages are cut by length and need names.")
    markdown = _to_markdown(pages, _usable_title(title))
    return Extraction(markdown, " ".join(notes), method)


# ─────────────────────────── reading a page ───────────────────────────────


def _page_lines(mupdf, page, find_tables: bool) -> list[_Line]:
    """A page's lines in reading order, with tables already as Markdown."""
    height = page.rect.height or 1
    flags = mupdf.TEXT_PRESERVE_LIGATURES | mupdf.TEXT_PRESERVE_WHITESPACE
    flags &= ~mupdf.TEXT_PRESERVE_LIGATURES  # "fi" as two letters: phones search for it
    blocks = []
    for block in page.get_text("dict", flags=flags).get("blocks", []):
        lines = [ln for ln in map(_line, block.get("lines", [])) if ln]
        lines = _join_same_row(lines)
        if lines:
            blocks.append(lines)

    tables = []
    if find_tables and blocks:
        try:
            for t in page.find_tables().tables:
                md = _table_markdown(t.extract())
                if md:
                    x0, y0, x1, y1 = t.bbox
                    tables.append(_Line("", 0, False, x0, y0, x1, y1, table=md))
        except Exception:
            log.debug("table detection failed on a page", exc_info=True)
    if tables:
        blocks = [
            kept for b in blocks
            if (kept := [ln for ln in b if not any(_inside(ln, t) for t in tables)])
        ] + [[t] for t in tables]

    ordered = _reading_order(blocks, page.rect.width or 1)
    for ln in ordered:
        ln.y0, ln.y1 = ln.y0 / height, ln.y1 / height
    return ordered


def _line(raw: dict) -> _Line | None:
    if raw.get("dir", (1, 0))[0] < 0.9:
        return None  # rotated text: margin stamps and chart labels
    spans = [s for s in raw["spans"] if s["text"].strip()]
    if not spans:
        return None
    text = "".join(s["text"] for s in raw["spans"])
    text = " ".join(text.replace("\u00ad", "").replace("\u200b", "").split())
    chars = Counter()
    bold = 0
    for s in spans:
        n = len(s["text"].strip())
        chars[round(s["size"] * 2) / 2] += n
        if s["flags"] & 16 or re.search(r"bold|black|heavy|semib", s["font"], re.I):
            bold += n
    x0, y0, x1, y1 = raw["bbox"]
    return _Line(text, chars.most_common(1)[0][0], bold > 0.9 * sum(chars.values()), x0, y0, x1, y1)


def _join_same_row(lines: list[_Line]) -> list[_Line]:
    """Pieces of one printed line ("1.2" + "Water") come as separate lines."""
    out: list[_Line] = []
    for ln in lines:
        last = out[-1] if out else None
        if last and abs(last.y0 - ln.y0) < 0.4 * (ln.y1 - ln.y0) and last.text != ln.text and 0 <= ln.x0 - last.x1 < 3 * ln.size:
            last.text = f"{last.text} {ln.text}"
            last.x1, last.bold = ln.x1, last.bold and ln.bold
        else:
            out.append(ln)
    return [ln for i, ln in enumerate(out) if not i or not _shadow(out[i - 1], ln)]


def _shadow(a: _Line, b: _Line) -> bool:
    """The same words printed twice, a hair apart, to look bold or shaded."""
    return a.text == b.text and abs(a.y0 - b.y0) < a.size * 0.5 and abs(a.x0 - b.x0) < a.size * 0.5


def _inside(ln: _Line, box: _Line) -> bool:
    cx, cy = (ln.x0 + ln.x1) / 2, (ln.y0 + ln.y1) / 2
    return box.x0 <= cx <= box.x1 and box.y0 <= cy <= box.y1


def _table_markdown(rows) -> str:
    rows = [[" ".join((c or "").split()).replace("|", "/") for c in row] for row in rows or []]
    rows = [r for r in rows if any(r)]
    if len(rows) < 2 or max(map(len, rows)) < 2:
        return ""
    # Boxed paragraphs look like tables; keep those as ordinary text.
    cells = [c for r in rows for c in r]
    if sum(1 for c in cells if c) < 0.5 * len(cells) or max(map(len, cells)) > 400:
        return ""
    head, *body = rows
    return "\n".join(
        ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
        + ["| " + " | ".join(r) + " |" for r in body]
    )


def _reading_order(blocks: list[list[_Line]], width: float) -> list[_Line]:
    """Top to bottom, except that columns are read one after the other.

    Blocks crossing the middle of the page split it into bands; within a
    band the left column comes before the right one.
    """
    if not blocks:
        return []

    def box(b):
        return (min(l.x0 for l in b), min(l.y0 for l in b),
                max(l.x1 for l in b), max(l.y1 for l in b))

    items = sorted(((box(b), b) for b in blocks), key=lambda i: (i[0][1], i[0][0]))
    middle = width / 2
    slack = 0.02 * width

    def side(bx):
        if bx[2] <= middle + slack:
            return "left"
        if bx[0] >= middle - slack:
            return "right"
        return "wide"

    sides = [side(bx) for bx, _ in items]
    left = sum(len(b) for (_, b), s in zip(items, sides) if s == "left")
    right = sum(len(b) for (_, b), s in zip(items, sides) if s == "right")
    if min(left, right) < 4:  # one column
        return [ln for _, b in items for ln in b]

    out: list[_Line] = []
    columns: dict[str, list] = {"left": [], "right": []}

    def flush():
        for name in ("left", "right"):
            for b in columns[name]:
                out.extend(b)
            columns[name] = []

    for (_, b), s in zip(items, sides):
        if s == "wide":
            flush()
            out.extend(b)
        else:
            columns[s].append(b)
    flush()
    return out


# ─────────────────────────── cleaning up ──────────────────────────────────


def _drop_running_lines(pages: list[list[_Line]]) -> None:
    """Remove headers, footers and page numbers."""
    def key(text: str) -> str:
        return re.sub(r"\d+|\b[ivxl]+\b", "#", text.lower()).strip()

    def in_margin(ln: _Line) -> bool:
        return not ln.table and (ln.y1 < MARGIN or ln.y0 > 1 - MARGIN)

    seen: Counter = Counter()
    for p in pages:
        seen.update({key(ln.text) for ln in p if in_margin(ln)})
    enough = max(3, 0.1 * len(pages))
    for p in pages:
        p[:] = [
            ln for ln in p
            if not (in_margin(ln) and (seen[key(ln.text)] >= enough or _PAGE_NUMBER.match(ln.text)))
        ]


def _is_contents_page(lines: list[_Line]) -> bool:
    leaders = sum(1 for ln in lines if _LEADER.search(ln.text))
    return leaders >= 4 and leaders > 0.35 * len(lines)


# ─────────────────────────── finding headings ─────────────────────────────


def _norm(text: str) -> str:
    return re.sub(r"[^\w]+", "", text.lower())


def _mark_from_bookmarks(pages: list[list[_Line]], bookmarks: list) -> bool:
    """Mark the lines the PDF's bookmarks point at. False if few are found."""
    if len(bookmarks) < 3:
        return False
    lines = [ln for p in pages for ln in p if not ln.table]
    keys = [_norm(ln.text) for ln in lines]
    top = min(lvl for lvl, _, _ in bookmarks)
    found = []
    start = 0
    for lvl, title, _ in bookmarks:
        want = _norm(title)
        if not want:
            continue
        hit = _find_title(keys, want, start)
        if hit is None:
            continue
        at, count = hit
        found.append((at, count, min(lvl - top + 1, MAX_HEADING_LEVELS), title))
        start = at + count
    if len(found) < 3 or len(found) < 0.5 * len(bookmarks):
        return False
    for at, count, level, title in found:
        lines[at].level, lines[at].text = level, title
        for extra in lines[at + 1: at + count]:
            extra.text = ""
    return True


def _find_title(keys: list[str], want: str, start: int) -> tuple[int, int] | None:
    """Where a bookmark's title is printed: (first line, how many lines)."""
    for i in range(start, len(keys)):
        if not keys[i]:
            continue
        joined = ""
        for n in range(4):
            if i + n >= len(keys):
                break
            joined += keys[i + n]
            if joined == want or (len(want) > 6 and joined.endswith(want) and len(joined) <= len(want) + 6):
                return i, n + 1
            if not want.startswith(joined):
                break
    return None


def _mark_from_fonts(pages: list[list[_Line]]) -> bool:
    """Mark lines that look like headings: bigger than the body, or bold and alone."""
    text = [ln for p in pages for ln in p if not ln.table]
    page_of = [n for n, p in enumerate(pages) for ln in p if not ln.table]
    sizes: Counter = Counter()
    for ln in text:
        sizes[ln.size] += len(ln.text)
    if not sizes:
        return False
    body = sizes.most_common(1)[0][0]
    bold_share = sum(len(ln.text) for ln in text if ln.bold) / max(1, sum(len(ln.text) for ln in text))

    def style(ln: _Line) -> tuple[float, bool] | None:
        if not 3 <= len(ln.text) <= MAX_HEADING_CHARS or not re.search(r"[^\W\d_]{2}", ln.text):
            return None
        if _CAPTION.match(ln.text) or _BULLET.match(ln.text) or _LEADER.search(ln.text):
            return None
        if ln.text[0].islower() or ln.text.endswith((",", ";")):
            return None
        if ln.size >= body * 1.12:
            return ln.size, ln.bold
        if ln.bold and bold_share < 0.3 and ln.size >= body * 0.95 and not ln.text.endswith("."):
            return ln.size, True
        return None

    styles = [style(ln) for ln in text]
    # A run of more than three heading lines is a cover, a pull quote or a list.
    i = 0
    while i < len(styles):
        j = i
        while j < len(styles) and styles[j] is not None and styles[j] == styles[i]:
            j += 1
        if j - i > 3:
            for k in range(i, j):
                styles[k] = None
        i = max(j, i + 1)

    # Levels go by size, biggest first. A style found on one or two pages of
    # a long document belongs to its cover, not to its outline.
    on_pages: dict = {}
    for s, n in zip(styles, page_of):
        if s:
            on_pages.setdefault(s, set()).add(n)
    enough = 1 if len(pages) < 8 else 3
    ranked = sorted((s for s, where in on_pages.items() if len(where) >= enough), reverse=True)
    groups: list[list] = []
    for s in ranked:
        if groups and abs(groups[-1][0][0] - s[0]) < 0.8 and groups[-1][0][1] == s[1]:
            groups[-1].append(s)
        else:
            groups.append([s])
    level_of = {s: min(n, MAX_HEADING_LEVELS) for n, g in enumerate(groups, 1) for s in g}

    marked = 0
    previous: _Line | None = None
    for ln, s in zip(text, styles):
        level = level_of.get(s, 0) if s else 0
        if level and previous is not None and previous.level == level and _continues(previous, ln):
            if _norm(ln.text) != _norm(previous.text):
                previous.text = f"{previous.text} {ln.text}"   # a heading over several lines
            ln.text = ""
            previous.y1 = ln.y1
            continue
        ln.level = level
        marked += bool(level)
        previous = ln if level else None
    return marked >= 2


def _promote_chapters(pages: list[list[_Line]]) -> None:
    """Books often set "Chapter 3" and its sections in the same type. Put the
    numbered chapters on top, and the front pages in one place before them."""
    headings = [ln for p in pages for ln in p if ln.level]
    chapters = [ln for ln in headings if _CHAPTER.match(ln.text)]
    if len(chapters) < 3 or min(ln.level for ln in chapters) > min(ln.level for ln in headings):
        return
    top = min(ln.level for ln in chapters)
    if any(ln.level == top for ln in headings if not _CHAPTER.match(ln.text)):
        for ln in headings:
            ln.level = 1 if _CHAPTER.match(ln.text) else min(ln.level - top + 2, MAX_HEADING_LEVELS)
    front = headings[: headings.index(chapters[0])]
    if len(front) >= 4 and all(ln.level > 1 for ln in front):
        first = next(p for p in pages if any(ln is front[0] for ln in p))
        at = next(i for i, ln in enumerate(first) if ln is front[0])
        first.insert(at, _Line("Front pages", 0, True, 0, front[0].y0, 0, front[0].y0, level=1))


def _continues(above: _Line, below: _Line) -> bool:
    gap = below.y0 - above.y1
    height = below.y1 - below.y0
    return -height <= gap < 1.2 * height and len(above.text) + len(below.text) < MAX_HEADING_CHARS


def _usable_title(title: str) -> str:
    """The PDF's own title, unless it is an export leftover."""
    if re.search(r"\.\w{2,4}$|^untitled|^microsoft |^document\d*$|^[\W\d]*$", title, re.I):
        return ""
    return title if 3 <= len(title) <= 80 else ""


# ─────────────────────────── writing Markdown ─────────────────────────────


def _to_markdown(pages: list[list[_Line]], title: str) -> str:
    out: list[str] = []
    if title:
        out.append("---\ntitle: " + '"' + title.replace("\\", "").replace('"', "'") + '"\n---')
    paragraph = ""
    last: _Line | None = None

    def flush():
        nonlocal paragraph
        if paragraph:
            out.append(_escape(paragraph))
        paragraph = ""

    for p in pages:
        for ln in p:
            if ln.table:
                flush()
                out.append(ln.table)
                last = None
                continue
            text = ln.text
            if not text:
                continue
            if ln.level:
                flush()
                out.append("#" * ln.level + " " + text)
                last = None
                continue
            bullet = _BULLET.match(text)
            if bullet or _NUMBERED.match(text):
                flush()
                paragraph = "- " + text[bullet.end():] if bullet else text
            elif paragraph and last is not None and _same_paragraph(last, ln, paragraph):
                if paragraph.endswith("-") and text[0].islower() and paragraph[-2:-1].isalpha():
                    paragraph = paragraph[:-1] + text
                else:
                    paragraph += " " + text
            else:
                flush()
                paragraph = text
            last = ln
    flush()
    return "\n\n".join(out) + "\n"


def _same_paragraph(last: _Line, ln: _Line, so_far: str) -> bool:
    if ln.y0 < last.y0:  # next column or page: join only a broken sentence
        return not so_far.rstrip().endswith((".", "!", "?", ":"))
    height = max(last.y1 - last.y0, 1e-6)
    return ln.y0 - last.y1 < 0.6 * height


def _escape(text: str) -> str:
    """Keep a stray leading # from turning into a heading."""
    return "\\" + text if text.startswith("#") else text
