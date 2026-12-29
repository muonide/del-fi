"""Chat engines: one small interface, two servers behind it.

- Ollama: easy to install, runs everywhere.
- LiteRT-LM ("litert-lm serve"), or any other server with an OpenAI-style
  API such as llama.cpp's. On a Raspberry Pi 5 LiteRT-LM is published as
  reading about four times and writing about twice as fast as llama.cpp,
  which Ollama is built on.

Speed on a small board is mostly about not reading the same text twice.
Both servers keep what they have read as long as a conversation only
grows. LiteRT-LM is the strict one: the earlier messages, its own reply
included, must come back unchanged. So callers build conversations by
appending, and never rewrite a message once it was sent (see
del_fi/core/ask.py).
"""

import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from del_fi.llm.hardware import Board, choose_model, detect_board
from del_fi.llm.http import LLMError, base_url, request_json, stream_lines

log = logging.getLogger("del_fi.llm.engine")

OLLAMA_PORT = 11434
LITERT_PORT = 9379
CHECK_TIMEOUT = 4

Messages = list[dict]


@dataclass
class Reply:
    text: str
    prompt_tokens: int | None = None
    cached_tokens: int | None = None    # of those, already read before
    output_tokens: int | None = None
    prompt_s: float | None = None
    output_s: float | None = None
    first_s: float | None = None        # wait for the first word
    total_s: float = 0.0
    cut: bool = False                   # stopped by the token limit


@dataclass
class Engine:
    """No model at all: menus, pages and search still work."""

    cfg: dict
    name: str = "none"
    model: str = ""
    available: bool = False
    problem: str = ""                   # why it isn't available, for the owner
    hangs_up: bool = field(default=True, repr=False)   # stopping early is safe

    def check(self) -> bool:
        """Ask the server whether it can answer. Updates available/problem."""
        self.available = False
        self.problem = self.problem or "No chat model on this node."
        return False

    def chat(self, messages: Messages, max_tokens: int,
             enough: Callable[[str], bool] | None = None) -> Reply:
        """Answer the last message. Stops early once enough(text so far)."""
        raise LLMError("unavailable", self.problem or "no chat model")

    def _collect(self, pieces, enough) -> tuple[str, float | None]:
        """Join streamed text; returns (text, seconds until the first piece)."""
        started, first, text = time.monotonic(), None, ""
        for piece in pieces:
            if piece and first is None:
                first = time.monotonic() - started
            text += piece
            if enough and self.hangs_up and enough(text):
                pieces.close()
                break
        return _without_thinking(text), first


class OllamaEngine(Engine):
    def __init__(self, cfg: dict, model: str):
        super().__init__(cfg, "ollama", model)
        self.url = base_url(cfg.get("ollama_host", "localhost"), OLLAMA_PORT)
        self._thinks: bool | None = None

    def check(self) -> bool:
        try:
            tags = request_json(f"{self.url}/api/tags", timeout=CHECK_TIMEOUT)
        except LLMError:
            self.available, self.problem = False, f"Ollama isn't running at {self.url}."
            return False
        names = {m.get("model") or m.get("name") or "" for m in tags.get("models") or []}
        if not has_model(names, self.model):
            self.available = False
            self.problem = f"The model isn't downloaded. Run: ollama pull {self.model}"
            return False
        if self._thinks is None:
            try:
                shown = request_json(f"{self.url}/api/show", {"model": self.model}, CHECK_TIMEOUT)
                self._thinks = "thinking" in (shown.get("capabilities") or [])
            except LLMError:
                pass  # asked again next time
        self.available, self.problem = True, ""
        return True

    def chat(self, messages, max_tokens, enough=None) -> Reply:
        body = {
            "model": self.model, "messages": messages, "stream": True,
            "keep_alive": self.cfg.get("keep_alive", -1),
            "options": {
                "num_ctx": self.cfg.get("num_ctx") or 4096,
                "num_predict": max_tokens,
                "temperature": self.cfg.get("temperature", 0.2),
            },
        }
        if self._thinks:
            body["think"] = False
        last: dict = {}

        def pieces():
            for line in stream_lines(f"{self.url}/api/chat", body, self.cfg.get("model_timeout", 120)):
                data = _loads(line)
                if data.get("error"):
                    raise LLMError("error", str(data["error"])[:300])
                yield (data.get("message") or {}).get("content") or ""
                if data.get("done"):
                    last.update(data)

        started = time.monotonic()
        text, first = self._run(pieces(), enough)
        return Reply(
            text, last.get("prompt_eval_count"), last.get("prompt_eval_cached_count"),
            last.get("eval_count"), _seconds(last.get("prompt_eval_duration")),
            _seconds(last.get("eval_duration")), first, time.monotonic() - started,
            last.get("done_reason") == "length",
        )

    def _run(self, pieces, enough):
        try:
            return self._collect(pieces, enough)
        except LLMError as e:
            if e.kind in ("unavailable", "missing"):
                self.available, self.problem = False, f"{self.name}: {e}"
            raise


class OpenAIEngine(OllamaEngine):
    """LiteRT-LM, llama.cpp's server, or anything with /v1/chat/completions."""

    def __init__(self, cfg: dict, model: str, name: str = "litert-lm"):
        Engine.__init__(self, cfg, name, model)
        self.url = base_url(cfg.get("litert_host") or "localhost", LITERT_PORT)
        # LiteRT-LM forgets the conversation when a client hangs up.
        self.hangs_up = name != "litert-lm"

    def check(self) -> bool:
        try:
            listing = request_json(f"{self.url}/v1/models", timeout=CHECK_TIMEOUT)
        except LLMError:
            self.available, self.problem = False, f"No {self.name} server at {self.url}."
            return False
        names = [str(m.get("id") or "") for m in listing.get("data") or []]
        chat_models = [n for n in names if "embed" not in n.lower()]
        if not self.model or self.model not in names:
            wanted = [n for n in chat_models if _loose(self.model) and _loose(self.model) in _loose(n)]
            pick = wanted or ([] if self.model else chat_models)
            if not pick:
                self.available = False
                self.problem = f"{self.name} has no model {self.model or 'imported'}."
                return False
            self.model = pick[0]
        self.available, self.problem = True, ""
        return True

    def chat(self, messages, max_tokens, enough=None) -> Reply:
        body = {
            "model": self.model, "messages": messages, "stream": True,
            "stream_options": {"include_usage": True},
            "max_tokens": max_tokens, "temperature": self.cfg.get("temperature", 0.2),
        }
        if self.name == "litert-lm":
            body["reasoning_effort"] = "none"
        usage: dict = {}
        finish: list = []

        def pieces():
            url = f"{self.url}/v1/chat/completions"
            for line in stream_lines(url, body, self.cfg.get("model_timeout", 120)):
                if not line.startswith("data:") or line.endswith("[DONE]"):
                    continue
                data = _loads(line[5:])
                if data.get("error"):
                    error = data["error"]
                    raise LLMError("error", str(error.get("message", error) if isinstance(error, dict) else error)[:300])
                usage.update(data.get("usage") or {})
                for choice in data.get("choices") or []:
                    if choice.get("finish_reason"):
                        finish.append(choice["finish_reason"])
                    yield (choice.get("delta") or {}).get("content") or ""

        started = time.monotonic()
        text, first = self._run(pieces(), enough)
        total = time.monotonic() - started
        details = usage.get("prompt_tokens_details") or {}
        return Reply(
            text, usage.get("prompt_tokens"), details.get("cached_tokens"),
            usage.get("completion_tokens"), first, total - first if first is not None else None,
            first, total, "length" in finish,
        )


def create_engine(cfg: dict, board: Board | None = None) -> Engine:
    """The engine and model from the config, or the best fit for this board.

    engine: auto uses a LiteRT-LM server when one is running here and falls
    back to Ollama. model: auto picks by board; model: none turns chat off.
    """
    board = board or detect_board()
    wanted = str(cfg.get("engine", "auto")).lower()
    model = str(cfg.get("model") or "auto").strip()
    if wanted == "none" or model.lower() == "none":
        return Engine(cfg, problem="Chat is turned off in config.yaml.")

    auto_model = model.lower() == "auto"
    if wanted in ("auto", "litert-lm", "openai"):
        name = "openai" if wanted == "openai" else "litert-lm"
        # A model name written for Ollama ("gemma4:e2b") finds its LiteRT twin.
        engine = OpenAIEngine(cfg, "" if auto_model else model, name)
        if wanted != "auto" or engine.check():
            engine.check()
            return engine
    if auto_model:
        choice = choose_model(board)
        if not choice.model:
            return Engine(cfg, problem=choice.reason)
        model = choice.model
    engine = OllamaEngine(cfg, model)
    engine.check()
    return engine


# --- helpers ---


def has_model(names, wanted: str) -> bool:
    """Ollama lists 'gemma3:latest' for a model pulled as 'gemma3'."""
    full = wanted if ":" in wanted.rpartition("/")[2] else f"{wanted}:latest"
    return any(n in (wanted, full) for n in names)


def _loose(name: str) -> str:
    return "".join(c for c in name.lower() if c.isalnum())


def _loads(line: str) -> dict:
    try:
        data = json.loads(line)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _seconds(nanoseconds) -> float | None:
    return nanoseconds / 1e9 if isinstance(nanoseconds, (int, float)) else None


def _without_thinking(text: str) -> str:
    """Drop a <think> block from models that think out loud anyway."""
    if "</think>" in text:
        text = text.rpartition("</think>")[2]
    elif "<think>" in text:
        text = text.partition("<think>")[0]
    return text.strip()
