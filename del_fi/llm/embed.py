"""Embeddings: numbers for the meaning of a text, for search.

"wheelchair trail" finds "Paved, step-free path" only this way. The model
is small (about 300 million parameters) and optional: without it search
goes by words alone.
"""

import logging
from array import array

from del_fi.llm.engine import OLLAMA_PORT, has_model
from del_fi.llm.hardware import Board, choose_model, detect_board
from del_fi.llm.http import LLMError, base_url, request_json

log = logging.getLogger("del_fi.llm.embed")

# These models expect to be told what a text is for.
_PREFIXES = {
    "embeddinggemma": ("task: search result | query: ", "title: {title} | text: "),
    "nomic-embed": ("search_query: ", "search_document: {title}\n"),
}


class Embedder:
    """Ollama's /api/embed, or an OpenAI-style /v1/embeddings."""

    def __init__(self, cfg: dict, board: Board | None = None):
        model = str(cfg.get("embedding_model") or "none").strip()
        if model.lower() == "auto":
            model = choose_model(board or detect_board()).embedding or "none"
        self.model = "" if model.lower() == "none" else model
        self.openai = str(cfg.get("engine")) == "openai" and bool(cfg.get("embedding_host"))
        self.url = base_url(cfg.get("embedding_host") or cfg.get("ollama_host") or "localhost", OLLAMA_PORT)
        self.available = False
        self.problem = "" if self.model else "Search goes by words only."
        self._query, self._text = next(
            (p for name, p in _PREFIXES.items() if name in self.model.lower()), ("", "{title}\n"))

    def check(self) -> bool:
        self.available = False
        if not self.model:
            return False
        try:
            if not self.openai:
                tags = request_json(f"{self.url}/api/tags", timeout=4)
                names = {m.get("model") or m.get("name") or "" for m in tags.get("models") or []}
                if not has_model(names, self.model):
                    self.problem = f"The search model isn't downloaded. Run: ollama pull {self.model}"
                    return False
            self.available, self.problem = True, ""
        except LLMError:
            self.problem = f"No model server at {self.url}; search goes by words only."
        return self.available

    def query(self, text: str) -> array | None:
        """The vector for a question, or None if the model can't be used now."""
        if not self.available:
            return None
        try:
            return self._embed([self._query + text], timeout=15)[0]
        except LLMError as e:
            log.warning(f"search model failed, going by words: {e}")
            self.available = False
            return None

    def pages(self, pages: list[tuple[str, str]]) -> list[array]:
        """Vectors for (title, text) pairs. Raises LLMError."""
        return self._embed([self._text.format(title=title) + text for title, text in pages], timeout=300)

    def _embed(self, texts: list[str], timeout: float) -> list[array]:
        if self.openai:
            data = request_json(f"{self.url}/v1/embeddings", {"model": self.model, "input": texts}, timeout)
            rows = [d.get("embedding") for d in data.get("data") or []]
        else:
            data = request_json(f"{self.url}/api/embed",
                                {"model": self.model, "input": texts, "keep_alive": -1}, timeout)
            rows = data.get("embeddings") or []
        if len(rows) != len(texts) or not all(rows):
            raise LLMError("error", "the search model returned no vectors")
        return [_unit(r) for r in rows]


def _unit(row) -> array:
    length = sum(x * x for x in row) ** 0.5 or 1.0
    return array("f", (x / length for x in row))
