"""The library: the owner's folder of documents as menus and pages.

    knowledge/                       top menu
      trails/                        topic          (folder)
        cedar-loop.md                subtopic       (file)
          ## Getting there           page           (heading)
      handbook.pdf                   topic          (a loose file)

There is no build step. Files are read as they are, changes are picked up
while Del-Fi runs, and the original files are never written to. What the
owner changes in the preview (names, order, hidden pages) is kept in
menu.yaml next to the config file.
"""

import hashlib
import json
import logging
import os
import re
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from del_fi.core.fsutil import write_atomic
from del_fi.core.text import stem_words
from del_fi.library import markdown, pdf

log = logging.getLogger("del_fi.library")

EXTENSIONS = (".md", ".markdown", ".txt", ".pdf")
LABEL_CHARS = 28            # a menu line; about seven fit in one message
PAGE_CHARS = 2400           # longer pages are cut: a dozen messages is plenty
PART_CHARS = 1200           # size of the pieces they are cut into
GROUP_PARTS = 12            # more pieces than this get a menu level of their own
MAX_FILE_BYTES = 200_000_000

# Sections of a PDF nobody asks a radio for. Hidden, not dropped: the
# owner can bring them back in the preview.
_BACK_MATTER = re.compile(
    r"^(?:table of )?contents?$|^references?$|^bibliography$|^index$|^works cited$|"
    r"^acknowledge?ments?$|^copyright\b|^disclaimer$|^list of (?:figures|tables)$|"
    r"^about the (?:authors?|editors?)$|^front pages$|^endnotes$|^further reading$", re.I)

_BARE_CHAPTER = re.compile(r"^(?:chapter|part|unit|module|lesson|section)\s+[\divxl]+[.:]?$", re.I)
_NUMBER_PREFIX = re.compile(
    r"^(?:(?:chapter|part|unit|module|lesson|section)\s+[\divxl]+|\d{1,2}(?:\.\d{1,2}){0,3}\.?)"
    r"\s*[:.–—-]?\s+(?=[^\W\d])", re.I)


@dataclass
class Node:
    """A line in a menu: either a menu itself (children) or a page (text)."""

    id: str
    title: str
    label: str
    text: str = ""
    children: list["Node"] = field(default_factory=list)
    parent: "Node | None" = field(default=None, repr=False)
    source: str = ""          # path inside the knowledge folder
    draft: bool = False       # named by Del-Fi, waiting for the owner's word
    hidden: bool = False

    @property
    def is_menu(self) -> bool:
        return bool(self.children)

    def path(self) -> list["Node"]:
        """From the topic down to this node, without the top menu."""
        node, out = self, []
        while node.parent is not None:
            out.append(node)
            node = node.parent
        return out[::-1]

    def walk(self) -> Iterator["Node"]:
        yield self
        for child in self.children:
            yield from child.walk()


@dataclass
class FileReport:
    """How one file went, for the owner."""

    name: str
    pages: int = 0
    error: str = ""
    note: str = ""
    edited: bool = False      # read from "name.pdf.md" instead of the PDF


class Tree:
    """One immutable state of the library. Readers keep a reference to it."""

    def __init__(self, root: Node, everything: Node, reports: list[FileReport]):
        self.root = root                  # what visitors see
        self.everything = everything      # with hidden pages, for the preview
        self.reports = reports
        self.nodes = {n.id: n for n in root.walk()}
        self.pages = [n for n in root.walk() if n.text]
        self.version = hashlib.sha1(
            "\0".join(f"{n.id}\1{n.label}\1{n.text}" for n in root.walk()).encode()
        ).hexdigest()[:12]

    def get(self, node_id: str) -> Node | None:
        return self.nodes.get(node_id)


class Library:
    """Reads the knowledge folder and keeps the current Tree."""

    def __init__(self, cfg: dict):
        self.folder = Path(cfg["knowledge_folder"])
        self.node_name = cfg.get("node_name", "")
        self.menu_file = Path(cfg.get("_menu_file") or self.folder.parent / "menu.yaml")
        self.cache_dir = Path(cfg.get("_cache_dir") or self.folder.parent / "cache") / "documents"
        self._lock = threading.Lock()
        self._listeners: list = []
        self._parsed: dict[str, tuple] = {}    # name -> (stamp, Document | None, FileReport)
        self._signature: tuple | None = None
        empty = Node("", self.node_name, self.node_name)
        self.tree = Tree(empty, empty, [])

    # --- Loading ---

    def on_change(self, callback) -> None:
        """Call callback(tree) after each reload that changed something."""
        self._listeners.append(callback)

    def refresh(self) -> bool:
        """Read new and changed files. True if the menus or pages changed."""
        with self._lock:
            signature = self._scan_signature()
            if signature == self._signature:
                return False
            tree = self._build()
            changed = tree.version != self.tree.version or self._signature is None
            self._signature = signature
            self.tree = tree
        if changed:
            log.info(f"library: {len(tree.root.children)} topic(s), {len(tree.pages)} page(s)")
            for callback in self._listeners:
                try:
                    callback(tree)
                except Exception:
                    log.exception("library listener failed")
        return changed

    def watch(self, interval: float, stop: threading.Event) -> None:
        """Background thread: reload when files change.

        A change has to look the same twice in a row first, so a PDF that is
        still being copied isn't read half finished.
        """
        def loop():
            seen = None
            while not stop.wait(interval):
                try:
                    now = self._scan_signature()
                    if now != self._signature and now == seen:
                        self.refresh()
                    seen = now
                except Exception:
                    log.exception("library watcher error")

        threading.Thread(target=loop, name="library-watcher", daemon=True).start()

    def _files(self) -> list[Path]:
        if not self.folder.is_dir():
            return []
        out = []
        for base, dirs, names in os.walk(self.folder):
            dirs[:] = sorted(d for d in dirs if not d.startswith((".", "_")))
            for name in names:
                if not name.startswith((".", "~", "_")) and name.lower().endswith(EXTENSIONS):
                    out.append(Path(base) / name)
        return sorted(out)

    def _scan_signature(self) -> tuple:
        stamps = []
        for path in [*self._files(), self.menu_file]:
            try:
                st = path.stat()
                stamps.append((str(path), st.st_mtime_ns, st.st_size))
            except OSError:
                continue
        return tuple(stamps)

    def _build(self) -> Tree:
        root = Node("", self.node_name, self.node_name)
        folders: dict[str, Node] = {"": root}
        reports = []
        files = self._files()
        names = {p.relative_to(self.folder).as_posix() for p in files}
        for path in files:
            name = path.relative_to(self.folder).as_posix()
            if name.lower().endswith(".pdf.md") and name[:-3] in names:
                continue  # the owner's corrected text, read with its PDF
            doc, report = self._read(path, name, f"{name}.md" in names)
            reports.append(report)
            if doc is None:
                continue
            parent = self._folder_node(folders, name.rpartition("/")[0])
            node = _file_node(name, doc, self.node_name)
            if node is not None:
                node.parent = parent
                parent.children.append(node)
        for gone in set(self._parsed) - names:
            del self._parsed[gone]
        _sort_by_name(root)

        overrides = self.load_overrides()
        everything = _tidy(root)
        _apply_overrides(everything, overrides)
        visible = _visible_copy(everything)
        _relabel_duplicates(visible)
        counts: dict[str, int] = {}
        for n in visible.walk():
            if n.text:
                counts[n.source] = counts.get(n.source, 0) + 1
        for report in reports:
            report.pages = counts.get(report.name, 0)
            if not report.pages and not report.error:
                report.note = report.note or "Nothing to show: the file is empty or all hidden."
        return Tree(visible, everything, reports)

    @staticmethod
    def _folder_node(folders: dict[str, Node], name: str) -> Node:
        if name not in folders:
            above, _, last = name.rpartition("/")
            parent = Library._folder_node(folders, above)
            title = title_from_name(last)
            node = Node(name, title, short_label(title), parent=parent, source=name)
            parent.children.append(node)
            folders[name] = node
        return folders[name]

    # --- Reading one file ---

    def _read(self, path: Path, name: str, edited: bool) -> tuple:
        source = path.with_name(path.name + ".md") if edited else path
        try:
            st = source.stat()
            stamp = (edited, st.st_mtime_ns, st.st_size)
        except OSError as e:
            return None, FileReport(name, error=f"Can't read this file: {e.strerror or e}")
        cached = self._parsed.get(name)
        if cached and cached[0] == stamp:
            return cached[1], FileReport(**{**cached[2].__dict__, "pages": 0})
        doc, report = None, FileReport(name, edited=edited)
        try:
            if st.st_size > MAX_FILE_BYTES:
                raise pdf.PdfError("This file is too big to load. Split it into smaller files.")
            if source.suffix.lower() == ".pdf":
                found = self._extract_pdf(source, name, st)
                text, report.note = found.markdown, found.note
            else:
                text = source.read_text(encoding="utf-8", errors="replace")
            doc = markdown.parse(text)
        except pdf.PdfError as e:
            report.error = str(e)
        except OSError as e:
            report.error = f"Can't read this file: {e.strerror or e}"
        except Exception as e:  # a broken file must not take the node down
            log.exception(f"library: {name} could not be read")
            report.error = f"Can't read this file ({type(e).__name__})."
        if report.error:
            log.warning(f"library: {name}: {report.error}")
        self._parsed[name] = (stamp, doc, report)
        return doc, FileReport(**report.__dict__)

    def _extract_pdf(self, path: Path, name: str, st) -> pdf.Extraction:
        """Extraction is slow on a small board, so the result is kept on disk."""
        cache = self.cache_dir / (hashlib.sha1(name.encode()).hexdigest()[:16] + ".json")
        stamp = [pdf.EXTRACTOR_VERSION, st.st_mtime_ns, st.st_size]
        try:
            data = json.loads(cache.read_text(encoding="utf-8"))
            if data["stamp"] == stamp:
                if data.get("error"):
                    raise pdf.PdfError(data["error"])
                return pdf.Extraction(data["markdown"], data["note"], data["method"])
        except (OSError, ValueError, KeyError, TypeError):
            pass
        log.info(f"library: reading {name} (only needed once per file)")
        try:
            found = pdf.extract(str(path))
        except pdf.PdfError as e:
            if pdf.available():  # else it works once PyMuPDF is installed
                write_atomic(str(cache), json.dumps({"stamp": stamp, "error": str(e)}))
            raise
        write_atomic(str(cache), json.dumps({"stamp": stamp, **found.__dict__}))
        return found

    # --- The owner's changes ---

    def load_overrides(self) -> dict:
        """menu.yaml: {"pages": {id: {label, hide}}, "order": {menu id: [ids]}}."""
        try:
            data = yaml.safe_load(self.menu_file.read_text(encoding="utf-8")) or {}
        except FileNotFoundError:
            data = {}
        except (OSError, yaml.YAMLError) as e:
            log.warning(f"could not read {self.menu_file.name}: {e}")
            data = {}
        data = data if isinstance(data, dict) else {}
        pages, order = data.get("pages"), data.get("order")
        return {
            "pages": {str(k): v for k, v in pages.items() if isinstance(v, dict)}
            if isinstance(pages, dict) else {},
            "order": {str(k): [str(i) for i in v] for k, v in order.items() if isinstance(v, list)}
            if isinstance(order, dict) else {},
        }

    def save_overrides(self, data: dict) -> bool:
        text = (
            "# Menu names, order and hidden pages, written by the Del-Fi preview.\n"
            "# Your documents are not changed. Delete a line to undo it.\n"
            + yaml.safe_dump(data, allow_unicode=True, sort_keys=False, default_flow_style=False)
        )
        return write_atomic(str(self.menu_file), text)

    def change_page(self, node_id: str, *, label: str | None = None, hide: bool | None = None) -> bool:
        """Rename or hide one entry. An empty label brings back the original."""
        data = self.load_overrides()
        entry = dict(data["pages"].get(node_id, {}))
        if label is not None:
            label = " ".join(label.split())[:LABEL_CHARS]
            entry.pop("label", None)
            if label:
                entry["label"] = label
        if hide is not None:
            entry["hide"] = bool(hide)
        data["pages"].pop(node_id, None)
        if entry:
            data["pages"][node_id] = entry
        return self.save_overrides(data) and (self.refresh() or True)

    def reorder(self, menu_id: str, ids: list[str]) -> bool:
        data = self.load_overrides()
        data["order"][menu_id] = ids
        return self.save_overrides(data) and (self.refresh() or True)

    def pdf_text(self, name: str) -> str:
        """The Markdown a PDF is read as: the owner's version or the extracted one."""
        path = self._inside(name)
        edited = path.with_name(path.name + ".md")
        if edited.is_file():
            return edited.read_text(encoding="utf-8", errors="replace")
        return self._extract_pdf(path, name, path.stat()).markdown

    def save_pdf_text(self, name: str, text: str | None) -> bool:
        """Save the owner's version next to the PDF; None goes back to the PDF."""
        edited = self._inside(name).with_name(Path(name).name + ".md")
        if text is None:
            edited.unlink(missing_ok=True)
        elif not write_atomic(str(edited), text):
            return False
        self.refresh()
        return True

    def _inside(self, name: str) -> Path:
        """The path of a library file; refuses anything outside the folder."""
        path = (self.folder / name).resolve()
        if not path.is_relative_to(self.folder.resolve()) or not path.is_file():
            raise FileNotFoundError(name)
        return path


# ─────────────────────────── names ────────────────────────────────────────


def title_from_name(name: str) -> str:
    """'02_cedar-loop.md' -> 'Cedar loop'."""
    stem = re.sub(r"\.(md|markdown|txt|pdf)$", "", name, flags=re.I)
    stem = re.sub(r"^\d{1,3}[-_. ]+(?=\D)", "", stem)
    words = " ".join(re.sub(r"[-_]+", " ", stem).split()) or name
    return words[0].upper() + words[1:]


def short_label(title: str, limit: int = LABEL_CHARS) -> str:
    """A title cut to a menu line, at a natural break when there is one."""
    title = " ".join(title.split()).strip(" .:;,-–—")
    numbered = _NUMBER_PREFIX.match(title)
    if numbered:  # menus have their own numbers: "Chapter 3 Water" -> "Water"
        title = title[numbered.end():]
    if len(title) > 6 and title.isupper():
        title = " ".join(w if any(c.isdigit() for c in w) else w.lower() for w in title.split())
        title = title[0].upper() + title[1:]
    if len(title) <= limit:
        return title
    without = re.sub(r"\s*\([^)]*\)", "", title).strip()
    for mark in (": ", " – ", " — ", " - ", "; ", ", ", "? "):
        head = without.split(mark, 1)[0].strip()
        if 4 <= len(head) <= limit:
            return head
    if len(without) <= limit:
        return without
    cut = without[: limit - 1]
    cut = cut[: cut.rfind(" ")] if " " in cut[8:] else cut[:-1]
    cut = re.sub(r"(?:\s+(?:and|or|of|the|a|an|in|to|for|with|on))+$", "", cut, flags=re.I)
    return cut.rstrip(" ,;:-&") + ".."


def slug(text: str) -> str:
    return re.sub(r"[^\w]+", "-", text.lower()).strip("-")[:48] or "page"


def _natural(name: str) -> list:
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", name.lower())]


# ─────────────────────────── building the tree ────────────────────────────


def _file_node(name: str, doc: markdown.Document, node_name: str) -> Node | None:
    by_name = title_from_name(name.rpartition("/")[2])
    title = doc.title
    if node_name:  # "DAWN-CHORUS — Birding Basics": the name is in the menu already
        title = re.sub(rf"^{re.escape(node_name)}\s*[-–—:|]\s*", "", title, flags=re.I)
    # Menus are read at a glance, so a short file name beats a long title.
    label = title if title and len(title) <= LABEL_CHARS else by_name
    node = Node(name, title or by_name, short_label(label), source=name)
    used: set[str] = set()
    is_pdf = name.lower().endswith(".pdf")

    def add(section: markdown.Section, parent: Node, prefix: str) -> None:
        ident = f"{prefix}{slug(section.title)}"
        base, n = ident, 2
        while ident in used:
            ident, n = f"{base}-{n}", n + 1
        used.add(ident)
        child = Node(ident, section.title, short_label(section.title), section.text,
                     parent=parent, source=name)
        child.hidden = is_pdf and bool(_BACK_MATTER.match(section.title.strip()))
        for sub in section.children:
            add(sub, child, ident + "/")
        if child.text or child.children:
            parent.children.append(child)

    node.text = doc.root.text
    for section in doc.root.children:
        add(section, node, name + "#")
    return node if node.text or node.children else None


def _sort_by_name(node: Node) -> None:
    """Folders and files by name; headings stay in document order."""
    if "#" in node.id or re.search(r"\.(md|markdown|txt|pdf)$", node.id, re.I):
        return
    node.children.sort(key=lambda n: _natural(n.id.rpartition("/")[2]))
    for child in node.children:
        _sort_by_name(child)


def _tidy(node: Node) -> Node:
    """Give every node either children or text, and cut over-long pages."""
    for child in node.children:
        _tidy(child)
    node.children = [c for c in node.children if c.children or c.text]
    if node.children and node.text:
        # Text above the first subheading becomes a page of its own.
        about = Node(node.id + ("/" if "#" in node.id else "#") + "~about", node.title,
                     "About" if node.parent is None or len(node.path()) < 2 else "Overview",
                     node.text, parent=node, source=node.source)
        # A sentence saying what the file is about is not worth the first line.
        node.children.insert(0 if len(node.text) > 300 else len(node.children), about)
        node.text = ""
        _tidy(about)
    if node.text and len(node.text) > PAGE_CHARS:
        _split(node)
    if node.children and _BARE_CHAPTER.match(node.title):
        node.draft = True   # "Chapter 2" tells a visitor nothing
    # A menu with one line is a needless step.
    if len(node.children) == 1 and node.parent is not None and not node.children[0].hidden:
        only = node.children[0]
        if _BARE_CHAPTER.match(node.title):
            node.title, node.label, node.draft = only.title, only.label, only.draft
        node.children, node.text, node.source = only.children, only.text, only.source
        for c in node.children:
            c.parent = node
    return node


def _split(node: Node) -> None:
    pieces = split_text(node.text, PART_CHARS)
    node.text = ""
    joint = "/" if "#" in node.id else "#"
    parts = []
    for i, text in enumerate(pieces, 1):
        title = _opening_words(text)
        parts.append(Node(f"{node.id}{joint}~{i}", title, short_label(title), text,
                          source=node.source, draft=True))
    if len(parts) > GROUP_PARTS:
        size = max(6, round(len(parts) ** 0.5))
        groups = []
        for i in range(0, len(parts), size):
            first = parts[i]
            group = Node(f"{first.id}+", first.title, first.label, source=node.source,
                         children=parts[i:i + size], draft=True)
            groups.append(group)
            for p in group.children:
                p.parent = group
        parts = groups
    for p in parts:
        p.parent = node
    node.children = parts


def _opening_words(text: str) -> str:
    first = re.sub(r"^(?:- |\d+\. )", "", text.split("\n", 1)[0])
    words = first.split()
    return " ".join(words[:7])


def split_text(text: str, limit: int) -> list[str]:
    """Cut text into pieces of about *limit* characters, between paragraphs
    when possible, else between sentences."""
    units: list[str] = []
    for line in text.split("\n"):
        if len(line) <= limit:
            units.append(line)
            continue
        current = ""
        for sentence in re.split(r"(?<=[.!?])\s+", line):
            while len(sentence) > limit:
                cut = sentence.rfind(" ", 0, limit)
                cut = cut if cut > 0 else limit
                units.extend(t for t in (current, sentence[:cut]) if t)
                current, sentence = "", sentence[cut:].strip()
            if current and len(current) + 1 + len(sentence) > limit:
                units.append(current)
                current = sentence
            else:
                current = f"{current} {sentence}".strip()
        if current:
            units.append(current)
    pieces: list[str] = []
    for unit in units:
        if pieces and len(pieces[-1]) + 1 + len(unit) <= limit:
            pieces[-1] += "\n" + unit
        else:
            pieces.append(unit)
    if len(pieces) > 1 and len(pieces[-1]) < limit // 4:
        last = pieces.pop()
        pieces[-1] += "\n" + last
    return pieces


def _apply_overrides(root: Node, data: dict) -> None:
    for node in root.walk():
        entry = data["pages"].get(node.id, {})
        if entry.get("label"):
            node.label, node.draft = str(entry["label"])[:LABEL_CHARS], False
        if "hide" in entry:
            node.hidden = bool(entry["hide"])
        wanted = data["order"].get(node.id)
        if wanted:
            rank = {ident: i for i, ident in enumerate(wanted)}
            node.children.sort(key=lambda c: rank.get(c.id, len(rank)))


def _visible_copy(node: Node, parent: Node | None = None) -> Node:
    copy = Node(node.id, node.title, node.label, node.text, parent=parent,
                source=node.source, draft=node.draft)
    for child in node.children:
        if not child.hidden:
            c = _visible_copy(child, copy)
            if c.text or c.children:
                copy.children.append(c)
    return copy


def _relabel_duplicates(root: Node) -> None:
    """Two lines saying the same thing in one menu can't be told apart."""
    for node in root.walk():
        seen: dict[str, int] = {}
        for child in node.children:
            key = child.label.lower()
            seen[key] = seen.get(key, 0) + 1
            if seen[key] > 1:
                child.label = f"{child.label[:LABEL_CHARS - 4].rstrip()} ({seen[key]})"


# ─────────────────────────── jumping to a name ────────────────────────────


def find_by_name(tree: Tree, words: str, limit: int = 6) -> list[Node]:
    """Menu entries whose name holds every word typed, best first.

    "owls" finds "Owls and raptors"; a sentence finds nothing, so it is
    treated as a question instead.
    """
    want = stem_words(words)
    if not want:
        return []
    hits = []
    for node in tree.root.walk():
        if node.parent is None:
            continue
        have = set(stem_words(f"{node.label} {node.title}"))
        if all(w in have or any(len(w) >= 4 and h.startswith(w) for h in have) for w in want):
            label = stem_words(node.label) or [""]
            exact = set(label) == set(want)
            depth = len(node.path())
            hits.append((not exact, len(label), depth, node))
    hits.sort(key=lambda h: h[:3])
    if hits and not hits[0][0]:
        hits = [h for h in hits if not h[0]]     # exact names win outright
        hits = hits[:1] if len({h[2] for h in hits}) > 1 else hits
    return [h[3] for h in hits[:limit]]
