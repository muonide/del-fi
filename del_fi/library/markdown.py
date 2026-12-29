"""Markdown (and plain text) to a tree of sections, ready for the radio.

A heading starts a section; its text is everything up to the next heading.
Text comes out plain: no markup, one paragraph or list item per line, and
tables turned into "Name: column value; column value" lines, because a
200-byte message has no room for a grid.
"""

import re
from dataclasses import dataclass, field

import yaml

# Headings deeper than this stay inside their page as a line of text.
MAX_HEADING_LEVEL = 4

_FRONT_MATTER = re.compile(r"\A---[ \t]*\n(.*?)\n---[ \t]*(?:\n|\Z)", re.DOTALL)
_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_ATX = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$")
_SETEXT = re.compile(r"^ {0,3}(=+|-{3,})[ \t]*$")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_RULE = re.compile(r"^ {0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$")
_BULLET = re.compile(r"^([ \t]*)[-*+•][ \t]+(.*)$")
_NUMBERED = re.compile(r"^[ \t]*(\d{1,3})[.)][ \t]+(.*)$")
_TABLE_RULE = re.compile(r"^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$")

_IMAGE = re.compile(r"!\[([^\]]*)\]\([^)]*\)")
_LINK = re.compile(r"\[([^\]]+)\]\([^)\s]*(?:\s+\"[^\"]*\")?\)")
_AUTOLINK = re.compile(r"<(https?://[^>]+)>")
_HTML_BREAK = re.compile(r"<br\s*/?>", re.IGNORECASE)
_HTML_TAG = re.compile(r"</?[a-zA-Z][^<>]*>")
_CODE = re.compile(r"`([^`]+)`")
_BOLD = re.compile(r"(\*\*|__)(?=\S)(.+?)(?<=\S)\1")
_ITALIC = re.compile(r"(?<![\w*])\*(?=[^\s*])(.+?)(?<=[^\s*])\*(?![\w*])")
_UNDERSCORE = re.compile(r"(?<!\w)_(?=[^\s_])(.+?)(?<=[^\s_])_(?!\w)")
_ESCAPE = re.compile(r"\\([\\`*_{}\[\]()#+\-.!|>~])")


@dataclass
class Section:
    """One heading, the text under it, and the headings below it."""

    title: str
    level: int
    text: str = ""
    children: list["Section"] = field(default_factory=list)


@dataclass
class Document:
    title: str               # from front matter or a lone top heading; may be ""
    root: Section            # level 0: text before the first heading


def inline(text: str) -> str:
    """Drop inline markup, keep the words."""
    text = _IMAGE.sub(lambda m: f"(picture: {m[1].strip()})" if m[1].strip() else "", text)
    text = _LINK.sub(r"\1", text)
    text = _AUTOLINK.sub(r"\1", text)
    text = _HTML_BREAK.sub(" ", text)
    text = _CODE.sub(r"\1", text)
    text = _BOLD.sub(r"\2", text)
    text = _ITALIC.sub(r"\1", text)
    text = _UNDERSCORE.sub(r"\1", text)
    text = _HTML_TAG.sub("", text)
    text = _ESCAPE.sub(r"\1", text)
    return " ".join(text.split())


def parse(source: str) -> Document:
    """Parse a Markdown or plain-text file."""
    source = source.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    title = ""
    match = _FRONT_MATTER.match(source)
    if match:
        try:
            meta = yaml.safe_load(match[1])
        except yaml.YAMLError:
            meta = None
        if isinstance(meta, dict):
            title = inline(str(meta.get("title") or ""))
            source = source[match.end():]
    source = _COMMENT.sub("", source)

    root = Section("", 0)
    stack = [root]
    body: list[str] = []

    def close() -> None:
        stack[-1].text = plain("\n".join(body))
        body.clear()

    fence = ""
    for line in source.split("\n"):
        mark = _FENCE.match(line)
        if mark and (not fence or mark[1].startswith(fence)):
            fence = "" if fence else mark[1][:3]
            body.append(line)
            continue
        heading = None if fence else _ATX.match(line)
        level, text = (len(heading[1]), inline(heading[2])) if heading else (0, "")
        if not heading and not fence and _SETEXT.match(line) and body and body[-1].strip():
            # "Title" underlined with === or ---, but only a one-line paragraph
            above = body[-1]
            alone = len(body) < 2 or not body[-2].strip()
            if alone and not _BULLET.match(above) and "|" not in above:
                body.pop()
                level, text = (1 if "=" in line else 2), inline(above)
        if not level or not text:
            body.append(line)
            continue
        if level > MAX_HEADING_LEVEL:
            body.append(f"\n{text.rstrip(':')}:\n")
            continue
        close()
        while stack[-1].level >= level:
            stack.pop()
        section = Section(text, level)
        stack[-1].children.append(section)
        stack.append(section)
    close()

    # A single top heading is the document's title, not a page of its own.
    if len(root.children) == 1 and root.children[0].level == 1:
        top = root.children[0]
        title = title or top.title
        root.text = "\n".join(t for t in (root.text, top.text) if t)
        root.children = top.children
    return Document(title, root)


def plain(source: str) -> str:
    """Markdown body text as plain lines: a paragraph or list item each."""
    out: list[str] = []
    paragraph: list[str] = []
    table: list[str] = []
    fenced = False

    def flush() -> None:
        if paragraph:
            text = inline(" ".join(paragraph))
            if text:
                out.append(text)
            paragraph.clear()
        if table:
            out.extend(_table_lines(table))
            table.clear()

    for line in source.split("\n"):
        if _FENCE.match(line):
            flush()
            fenced = not fenced
            continue
        if fenced:
            if line.strip():
                out.append(line.strip())
            continue
        stripped = line.strip()
        if stripped.startswith("|") or (table and "|" in stripped):
            if paragraph:
                flush()
            table.append(stripped)
            continue
        if table:
            flush()
        stripped = re.sub(r"^(?:>\s?)+", "", stripped)
        if not stripped or _RULE.match(line):
            flush()
            continue
        bullet, numbered = _BULLET.match(line), _NUMBERED.match(line)
        if bullet:
            flush()
            paragraph.append("- " + bullet[2])
        elif numbered:
            flush()
            paragraph.append(f"{numbered[1]}. {numbered[2]}")
        else:
            paragraph.append(stripped)
    flush()
    return "\n".join(out)


def _cells(row: str) -> list[str]:
    row = re.sub(r"^\||(?<!\\)\|$", "", row.strip())
    return [inline(c.replace("\\|", "|")) for c in re.split(r"(?<!\\)\|", row)]


def _table_lines(rows: list[str]) -> list[str]:
    """Each row as "First cell: Header value; Header value".

    Two-column tables drop the header: "Cedar Trail: 0.8 mi" says enough.
    """
    if len(rows) < 2 or not _TABLE_RULE.match(rows[1]):
        return [t for t in (inline(r.replace("|", " ")) for r in rows) if t]
    header = _cells(rows[0])
    lines = []
    for row in rows[2:]:
        cells = _cells(row)
        rest = []
        for i, cell in enumerate(cells[1:], 1):
            if not cell:
                continue
            name = header[i] if i < len(header) else ""
            rest.append(f"{name} {cell}" if name and len(header) > 2 else cell)
        text = ": ".join(t for t in (cells[0], "; ".join(rest)) if t)
        if text:
            lines.append(text)
    return lines
