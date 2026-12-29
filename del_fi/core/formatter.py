"""Byte counting and cutting: LoRa messages are limited in bytes, not letters."""

import re

_SENTENCE_END = re.compile(r"[.!?](?:\s|$)")
_CLAUSE_END = re.compile(r"[.!?;:\u2014\u2026](?:\s|$)|\.\.\. ")


def byte_len(text: str) -> int:
    """UTF-8 byte length of a string."""
    return len(text.encode("utf-8"))


def truncate_at_sentence(text: str, max_bytes: int) -> str:
    """Truncate text at the last sentence boundary within max_bytes.

    Falls back to clause boundary, then word boundary, then hard cut.
    """
    if byte_len(text) <= max_bytes:
        return text

    truncated = text.encode("utf-8")[:max_bytes].decode("utf-8", errors="ignore")

    best = -1
    for m in _SENTENCE_END.finditer(truncated):
        best = m.start() + 1

    if best > 0:
        return truncated[:best].strip()

    best_clause = -1
    for m in _CLAUSE_END.finditer(truncated):
        best_clause = m.start() + 1
    if best_clause > 0:
        return truncated[:best_clause].strip()

    last_space = truncated.rfind(" ")
    if last_space > 0:
        return truncated[:last_space].strip()

    return truncated.strip()


def chunk_text(text: str, max_bytes: int) -> list[str]:
    """Split text into chunks that each fit within max_bytes."""
    if byte_len(text) <= max_bytes:
        return [text]

    chunks = []
    remaining = text

    while remaining:
        if byte_len(remaining) <= max_bytes:
            chunks.append(remaining)
            break

        chunk = truncate_at_sentence(remaining, max_bytes)
        if not chunk:
            forced = (
                remaining.encode("utf-8")[:max_bytes]
                .decode("utf-8", errors="ignore")
                .strip()
            )
            if not forced:
                # Content is unencodable within budget (e.g. single emoji > max_bytes).
                # Discard to prevent infinite loop.
                break
            chunks.append(forced)
            remaining = remaining[len(forced):].strip()
            continue

        chunks.append(chunk)
        remaining = remaining[len(chunk):].strip()

    return chunks
