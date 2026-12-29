"""Menus and pages as radio messages: plain text that fits the byte limit."""

import re

from del_fi.core.formatter import byte_len, truncate_at_sentence
from del_fi.library.library import Node, short_label

BACK = "0 back"
FOOTER_BYTES = 24            # room for "\nM more 10/12, 0 back"


def menu_screen(node: Node, start: int, limit: int, intro: str = "") -> tuple[str, int]:
    """A menu from line *start*. Returns (text, first line of the next screen,
    or 0 when this is the last)."""
    top = node.parent is None
    head = intro if intro else node.label if top else node.label.upper()
    lines = [head]
    used = byte_len(head)
    i = start
    while i < len(node.children):
        line = f"{i + 1} {node.children[i].label}"
        last = i == len(node.children) - 1
        foot = _menu_foot(top, start, not last)
        if used + 1 + byte_len(line) + byte_len(foot) + 1 > limit and i > start:
            break
        lines.append(line)
        used += 1 + byte_len(line)
        i += 1
    more = i < len(node.children)
    foot = _menu_foot(top, start, more)
    if foot:
        lines.append(foot)
    return "\n".join(lines), i if more else 0


def _menu_foot(top: bool, start: int, more: bool) -> str:
    parts = ["M more"] if more else []
    if not top:
        parts.append(BACK)
    elif start:
        parts.append("0 start")
    return ", ".join(parts)


def page_parts(node: Node, limit: int) -> list[str]:
    """A page cut into messages, the title on the first."""
    title = node.label if len(node.label) >= len(node.title) else node.title
    head = (title if byte_len(title) <= 60 else node.label).upper() + "\n"
    # The footer of a one-part page is short, so it may fit after all.
    room = limit - byte_len(f"\n{BACK}")
    whole = pack(node.text, room, first=room - byte_len(head))
    if len(whole) == 1:
        return [f"{head}{whole[0]}\n{BACK}"]
    pieces = pack(node.text, limit - FOOTER_BYTES, first=limit - FOOTER_BYTES - byte_len(head))
    pieces[0] = head + pieces[0]
    total = len(pieces)
    return [
        f"{p}\nM more {i}/{total}, {BACK}" if i < total else f"{p}\n{BACK}"
        for i, p in enumerate(pieces, 1)
    ]


def answer_parts(text: str, pages: list[Node], limit: int, label: str = "See") -> tuple[list[str], int]:
    """An answer with its "See: 1 Cedar Trail, 2 Dogs" line.

    Returns (messages, how many pages are offered). The line goes on the
    last message, and offers fewer pages rather than needing another one.
    """
    pieces = pack(text, limit) if byte_len(text) > limit else [text]
    if len(pieces) > 1:
        pieces = pack(text, limit - byte_len("\nM more"))
    last = pieces[-1]
    offered = 0
    line = ""
    for i, page in enumerate(pages, 1):
        candidate = (f"{line}, " if line else f"\n{label}: ") + f"{i} {page.label}"
        if byte_len(last + candidate) > limit:
            break
        line, offered = candidate, i
    pieces[-1] = last + line
    return [f"{p}\nM more" for p in pieces[:-1]] + [pieces[-1]], offered


def choice_screen(head: str, pages: list[Node], limit: int) -> tuple[str, int]:
    lines, used = [head], byte_len(head)
    for i, page in enumerate(pages, 1):
        above = page.parent
        same = sum(p.label.lower() == page.label.lower() for p in pages) > 1
        where = f" ({above.label})" if same and above is not None and above.parent else ""
        line = f"{i} {short_label(page.title, 48) if len(pages) < 5 else page.label}{where}"
        if used + 1 + byte_len(line) > limit:
            break
        lines.append(line)
        used += 1 + byte_len(line)
    return "\n".join(lines), len(lines) - 1


def pack(text: str, limit: int, first: int | None = None) -> list[str]:
    """Cut text into pieces of at most *limit* bytes, between lines or
    sentences where possible."""
    pieces: list[str] = []
    current = ""
    room = first or limit

    def close():
        nonlocal current, room
        if current:
            pieces.append(current)
            current, room = "", limit

    def roomy() -> bool:
        """Too little in this message yet to end it at a sentence."""
        return byte_len(current) < 0.6 * room

    for line in (ln.strip() for ln in text.split("\n")):
        if not line:
            continue
        joint = "\n" if current else ""
        if byte_len(current + joint + line) <= room:
            current += joint + line
            continue
        for sentence in re.split(r"(?<=[.!?;])\s+", line):
            joint = "" if not current else "\n" if joint == "\n" else " "
            if byte_len(current + joint + sentence) <= room:
                current += joint + sentence
                joint = " "
                continue
            # End the message here, unless that would leave it half empty.
            if byte_len(sentence) <= limit and not roomy():
                close()
                current, joint = sentence, " "
                continue
            words = sentence.split(" ")
            for word in words:
                space = joint if current else ""
                if byte_len(current + space + word) > room:
                    close()
                    space = ""
                    while byte_len(word) > room:
                        head = truncate_at_sentence(word, room) or word[:1]
                        pieces.append(head)
                        word, room = word[len(head):], limit
                current += space + word
                joint = " "
    close()
    return pieces or [""]
