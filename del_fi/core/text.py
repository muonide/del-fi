"""Small text helpers shared by Del-Fi's keyword matchers."""

import re

STOP_WORDS = frozenset({
    "a", "an", "the", "is", "it", "in", "on", "at", "to", "for",
    "of", "and", "or", "not", "be", "are", "was", "were", "do",
    "does", "did", "has", "have", "had", "can", "could", "will",
    "would", "should", "may", "might", "i", "me", "my", "you",
    "your", "we", "our", "they", "them", "their", "what", "where",
    "when", "how", "who", "which", "that", "this", "there",
    "here", "with", "from", "about", "into", "if", "so", "than",
    "but", "just", "any", "some", "all", "no", "yes",
})

_NON_WORD = re.compile(r"[^\w\s]")


def tokenize(text: str) -> list[str]:
    """Lowercase, strip punctuation, drop stop words and 1-character tokens."""
    words = _NON_WORD.sub(" ", text.lower()).split()
    return [w for w in words if w not in STOP_WORDS and len(w) > 1]


def one_line(text: str) -> str:
    """Collapse all whitespace to single spaces and drop non-printable chars."""
    collapsed = " ".join(str(text).split())
    return "".join(ch for ch in collapsed if ch.isprintable())


def stem(word: str) -> str:
    """Strip common English endings, so "trails" finds "trail"."""
    if len(word) <= 3:
        return word
    for ending, put in (("ies", "y"), ("sses", "ss"), ("ches", "ch"), ("shes", "sh"),
                        ("xes", "x"), ("ing", ""), ("ed", ""), ("s", "")):
        if word.endswith(ending) and len(word) - len(ending) >= 3 and not word.endswith("ss"):
            root = word[: -len(ending)] + put
            # "stopped" -> "stop"
            if ending in ("ing", "ed") and len(root) > 3 and root[-1] == root[-2] and root[-1] not in "lsz":
                root = root[:-1]
            return root.rstrip("e") if len(root) > 4 else root
    return word.rstrip("e") if len(word) > 4 else word


def stem_words(text: str) -> list[str]:
    return [stem(w) for w in tokenize(text)]
