"""Finding the page that answers a question.

Two signals, mixed: the words they share (BM25, on word stems) and, when a
search model is installed, how close their meanings are. Pages are searched
directly; there is no separate index to build. Vectors are worked out in
the background and kept on disk, and until they are ready search goes by
words.
"""

import base64
import json
import logging
import math
import re
import threading
from array import array
from collections import Counter
from dataclasses import dataclass
from operator import mul
from pathlib import Path

from del_fi.core.fsutil import write_atomic
from del_fi.core.text import stem_words
from del_fi.library.library import Node, Tree, split_text
from del_fi.llm.http import LLMError

log = logging.getLogger("del_fi.library.search")

CHUNK_CHARS = 1100
WORDS_SHARE, MEANING_SHARE = 0.4, 0.6
EMBED_BATCH = 8
K1, B = 1.4, 0.6

_POINTS_BACK = re.compile(r"\b(?:it|its|it's|that|this|those|these|they|them|there|one|ones|he|she|his|her)\b", re.I)


@dataclass
class Chunk:
    """A page, or a piece of a long one."""

    node: Node
    text: str
    words: Counter
    length: int
    key: str
    title: str


@dataclass
class Hit:
    node: Node
    text: str
    score: float          # 0..1, relative to the other pages
    shared: float         # share of the question's words found on the page
    likeness: float       # cosine similarity, 0 without a search model


class Index:
    """Search over one Tree. Built in milliseconds from the pages."""

    def __init__(self, tree: Tree, vectors: "VectorStore | None" = None):
        self.tree = tree
        self.vectors = vectors
        self.chunks: list[Chunk] = []
        for node in tree.pages:
            title = " > ".join(n.title for n in node.path())
            heading = stem_words(title) + stem_words(node.title) * 2
            for text in split_text(node.text, CHUNK_CHARS):
                words = Counter(heading + stem_words(text))
                self.chunks.append(Chunk(node, text, words, sum(words.values()),
                                         f"{title}\n{text}", title))
        df = Counter(w for c in self.chunks for w in c.words)
        n = len(self.chunks)
        self._idf = {w: math.log(1 + (n - d + 0.5) / (d + 0.5)) for w, d in df.items()}
        self._average = sum(c.length for c in self.chunks) / n if n else 1

    def _word_scores(self, stems: list[str]) -> list[float]:
        wanted = [(w, self._idf[w]) for w in set(stems) if w in self._idf]
        scores = []
        for c in self.chunks:
            total = 0.0
            for w, idf in wanted:
                tf = c.words.get(w, 0)
                if tf:
                    total += idf * tf * (K1 + 1) / (tf + K1 * (1 - B + B * c.length / self._average))
            scores.append(total)
        return scores

    def _scores(self, text: str) -> tuple[list[float], list[float]]:
        """(mixed score 0..1, raw likeness) per chunk."""
        words = self._word_scores(stem_words(text))
        best = max(words, default=0) or 1
        words = [w / best for w in words]
        likeness = self.vectors.likeness(text, self.chunks) if self.vectors else None
        if likeness is None:
            return words, [0.0] * len(words)
        known = [x for x in likeness if x is not None]
        low, high = min(known), max(known)
        spread = (high - low) or 1
        mixed = [
            w if x is None else WORDS_SHARE * w + MEANING_SHARE * (x - low) / spread
            for w, x in zip(words, likeness)
        ]
        return mixed, [x or 0.0 for x in likeness]

    def _stands_alone(self, question: str) -> bool:
        """Names its own subject, so what came before matters less."""
        known = {w for w in stem_words(question) if w in self._idf}
        return len(known) >= 3 and not _POINTS_BACK.search(question)

    def search(self, question: str, context: str = "", limit: int = 3) -> list[Hit]:
        """The best pages, at most one hit per page.

        *context* is what was being talked about: "how long is it?" finds
        nothing on its own, "Cedar Trail ... how long is it?" does.
        """
        if not self.chunks:
            return []
        scores, likeness = self._scores(question)
        if context:
            with_context, _ = self._scores(f"{context} {question}")
            share = 0.2 if self._stands_alone(question) else 0.6
            scores = [(1 - share) * a + share * b for a, b in zip(scores, with_context)]
        stems = set(stem_words(question))
        hits, seen = [], set()
        for i in sorted(range(len(scores)), key=lambda i: -scores[i]):
            chunk = self.chunks[i]
            if scores[i] <= 0 or len(hits) >= limit:
                break
            if chunk.node.id in seen:
                continue
            seen.add(chunk.node.id)
            shared = sum(1 for w in stems if w in chunk.words) / len(stems) if stems else 0.0
            hits.append(Hit(chunk.node, chunk.text, scores[i], shared, likeness[i]))
        return hits


class VectorStore:
    """Vectors by page text, kept on disk, filled in the background."""

    def __init__(self, embedder, cache_dir: str):
        self.embedder = embedder
        name = re.sub(r"[^\w.-]+", "-", embedder.model or "none")
        self.path = Path(cache_dir) / f"vectors-{name}.json"
        self._vectors: dict[str, array] = {}
        self._lock = threading.Lock()
        self._load()

    def likeness(self, text: str, chunks: list[Chunk]) -> list[float | None] | None:
        """Cosine similarity to each chunk (None where not worked out yet)."""
        with self._lock:
            vectors = [self._vectors.get(c.key) for c in chunks]
        if sum(v is not None for v in vectors) < max(2, 0.5 * len(vectors)):
            return None
        q = self.embedder.query(text)
        if q is None:
            return None
        return [None if v is None or len(v) != len(q) else sum(map(mul, q, v)) for v in vectors]

    def missing(self, index: Index) -> int:
        with self._lock:
            return sum(1 for c in index.chunks if c.key not in self._vectors)

    def fill(self, index: Index, stop: threading.Event, wait_turn=lambda: None) -> bool:
        """Work out missing vectors, a few at a time. wait_turn() is called
        between batches so visitors' questions go first."""
        with self._lock:
            wanted = {c.key for c in index.chunks}
            self._vectors = {k: v for k, v in self._vectors.items() if k in wanted}
            todo = [c for c in index.chunks if c.key not in self._vectors]
        if not todo or not self.embedder.available:
            return not todo
        log.info(f"search: reading {len(todo)} page(s) for the first time")
        done = 0
        for i in range(0, len(todo), EMBED_BATCH):
            wait_turn()
            if stop.is_set():
                break
            batch = todo[i:i + EMBED_BATCH]
            try:
                vectors = self.embedder.pages([(c.title, c.text) for c in batch])
            except LLMError as e:
                log.warning(f"search model failed, will try again: {e}")
                break
            with self._lock:
                self._vectors.update(zip((c.key for c in batch), vectors))
            done += len(batch)
        if done:
            self._save()
        return done == len(todo)

    def _load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            for key, packed in data.items():
                vector = array("f")
                vector.frombytes(base64.b64decode(packed))
                self._vectors[key] = vector
        except FileNotFoundError:
            pass
        except Exception as e:
            log.warning(f"could not load saved vectors: {e}")
            self._vectors = {}

    def _save(self) -> None:
        with self._lock:
            data = {k: base64.b64encode(v.tobytes()).decode() for k, v in self._vectors.items()}
        write_atomic(str(self.path), json.dumps(data))


def quote(text: str, question: str, limit: int) -> str:
    """The sentence or two of a page that share most with the question.

    This is the answer when no model is there to write one.
    """
    stems = set(stem_words(question))
    sentences = [s for line in text.split("\n") for s in re.split(r"(?<=[.!?])\s+", line) if s]
    if not sentences:
        return ""
    best = max(range(len(sentences)),
               key=lambda i: (sum(w in stems for w in set(stem_words(sentences[i]))), -i))
    out = sentences[best]
    for extra in sentences[best + 1:]:
        if len((out + " " + extra).encode()) > limit:
            break
        out += " " + extra
    return out
