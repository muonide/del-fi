"""Answering a question from the owner's pages, with a small local model.

Three things make a small model useful here:

- It always sees the right page: the one the visitor is reading, plus what
  search finds when that page doesn't cover the question.
- It gets a real conversation, so "how long is it?" means something.
- It is asked for one or two sentences, not an essay.

And one makes it quick: a page is read ahead the moment someone opens it,
while they are still reading it themselves. The model then only has to
read their question. That works because a Talk only ever grows; see
del_fi/llm/engine.py for why messages must never be rewritten.
"""

import logging
import re
from dataclasses import dataclass, field

from del_fi.core.formatter import byte_len
from del_fi.library.library import Node
from del_fi.library.search import Hit, Index
from del_fi.llm.engine import Engine, Reply

log = logging.getLogger("del_fi.core.ask")

ANSWER_TOKENS = 90           # hard stop; answers normally take 20-40
MAX_TURNS = 4                # then start over from the page and the last exchange
EXTRA_PAGES = 2              # pages added to a question
MENU_CHARS = 1800            # a menu's pages small enough to compare all at once
MIN_LIKENESS = 0.42          # below this, and with no shared words, a page is no match

SYSTEM = """You are {name}. {personality}
People text you over a slow radio to ask about the pages kept on this node.
Answer their question from those pages.
- One or two short, plain sentences, under 150 characters. Give the answer first.
- "It" and "there" mean what you were just talking about.
- Use only what the pages say. If they don't answer the question, say "I don't have that here."
- If they need a different amount, work it out from the one on the page.
- Never make up times, numbers, names or passwords."""

READING = "I'm reading this page:\n\n{title}\n{text}\n\nReply with OK. My questions come next."

_NOT_HERE = re.compile(
    r"\b(?:i )?(?:don't|do not|doesn't|does not|didn't) (?:have|know|say|mention|include|cover|contain|list)\b"
    r"|\bno (?:information|mention)\b|\bnot (?:mentioned|listed|covered|in (?:the|my) (?:pages|notes))\b", re.I)
_YES_NO = re.compile(r"^(?:so |and |but |ok(?:ay)?,? )?(?:is|are|was|were|can|could|may|do|does|did|will|should|has|have|am)\b", re.I)
_WHICH = re.compile(r"\b(?:which|these|those|them|compare|\w+est|most|best|all of)\b", re.I)
_LEAD_IN = re.compile(r"^(?:answer|a|reply)\s*:\s*", re.I)
_SENTENCE = re.compile(r"[.!?](?=\s|$)")


@dataclass
class Talk:
    """What the model has been told so far. Messages are only ever added."""

    page_id: str = ""                               # the open page, "" for none
    messages: list[dict] = field(default_factory=list)
    shown: set[str] = field(default_factory=set)    # pages the model has seen
    turns: int = 0
    last: tuple[str, str] = ("", "")                # last question and answer
    subject: str = ""                               # title of the page it came from


@dataclass
class Answer:
    text: str
    pages: list[Node]        # to offer as "See: 1 ..."
    found: bool              # False when the pages don't cover it
    talk: Talk
    reply: Reply | None = None


class Asker:
    def __init__(self, cfg: dict, engine: Engine):
        self.engine = engine
        self.system = SYSTEM.format(
            name=cfg["node_name"],
            personality=" ".join(str(cfg.get("personality") or "").split()),
        )

    # --- Reading ahead ---

    def open_page(self, page: Node, text: str) -> Talk:
        """Have the model read a page now, before any question."""
        messages = self._page_messages(page, text)
        reply = self.engine.chat(messages, 4)
        # LiteRT-LM needs its own words back unchanged, whatever they were.
        said = reply.text if 0 < len(reply.text) <= 24 else "OK"
        log.debug(f"read ahead: {page.label} ({reply.total_s:.1f}s)")
        return Talk(page.id, messages + [{"role": "assistant", "content": said}], {page.id})

    def _page_messages(self, page: Node, text: str) -> list[dict]:
        title = " > ".join(n.title for n in page.path())
        return [
            {"role": "system", "content": self.system},
            {"role": "user", "content": READING.format(title=title, text=text)},
        ]

    # --- Questions ---

    def find(self, index: Index, question: str, talk: Talk | None, page: Node | None,
             menu: Node | None = None) -> list[Hit]:
        """Pages that may answer the question, given what came before."""
        if menu and _WHICH.search(question):
            # "Which one is longest?" while looking at the Trails menu
            pages = menu.children
            if all(n.text for n in pages) and sum(len(n.text) for n in pages) <= MENU_CHARS:
                return [Hit(n, n.text, 1.0, 1.0, 0.0) for n in pages]
        if talk and talk.last[0]:
            context = f"{talk.subject} {talk.last[0]} {talk.last[1][:200]}"
        else:
            context = ""
        if page or menu:
            context = f"{(page or menu).title} {context}".strip()
        hits = index.search(question, context, limit=4)
        return [h for h in hits if h.shared or h.likeness >= MIN_LIKENESS
                or (context and h.score > 0.6)]

    def ask(self, question: str, hits: list[Hit], talk: Talk | None,
            page: Node | None, page_text: str = "", board: str = "") -> Answer:
        """Put one question to the model. Raises LLMError."""
        talk = self._continue(talk, page, page_text)
        most = len(hits) if hits and hits[-1].score == 1.0 else EXTRA_PAGES   # a whole menu goes in full
        extra = [h for h in hits[:most + 1] if h.node.id not in talk.shown][:most]
        if hits and hits[0].node.id in talk.shown:
            extra = []          # it has the best page already: more would only distract
        parts = []
        if extra:
            parts.append("Other pages:" if talk.shown else "Pages:")
            parts += [f"[{h.node.title}]\n{h.text}" for h in extra]
        if board:
            parts.append(board)
        about = ""
        if page:
            about = f" (I'm on the page {page.title})"
        elif talk.subject:
            about = f" (we were on {talk.subject})"
        hint = " Say Yes or No first, and check any dates." if _YES_NO.match(question) else ""
        parts.append(f"Question{about}: {question}{hint}")
        messages = talk.messages + [{"role": "user", "content": "\n\n".join(parts)}]

        reply = self.engine.chat(messages, ANSWER_TOKENS, _said_enough)
        text = clean_answer(reply.text)
        found = bool(text) and not is_not_here(text)
        after = Talk(
            talk.page_id, messages + [{"role": "assistant", "content": reply.text}],
            talk.shown | {h.node.id for h in extra}, talk.turns + 1, (question, text),
            hits[0].node.title if hits and found else talk.subject,
        )
        # On an open page, point elsewhere only when elsewhere was needed.
        close = extra if page else [h for h in hits if h.score >= 0.6 * hits[0].score]
        pages = [h.node for h in close if not page or h.node.id != page.id]
        named = text.lower()
        pages.sort(key=lambda n: n.title.lower() not in named)   # pages it names come first
        return Answer(text, pages, found, after, reply)

    def _continue(self, talk: Talk | None, page: Node | None, page_text: str) -> Talk:
        page_id = page.id if page else ""
        if talk and talk.messages and talk.page_id == page_id and talk.turns < MAX_TURNS:
            return talk
        if page:
            fresh = Talk(page_id, self._page_messages(page, page_text)
                         + [{"role": "assistant", "content": "OK"}], {page_id})
        else:
            fresh = Talk("", [{"role": "system", "content": self.system}])
        if talk and talk.page_id == page_id and talk.last[1]:
            question, answer = talk.last
            fresh.messages += [{"role": "user", "content": f"Question: {question}"},
                               {"role": "assistant", "content": answer}]
            fresh.last, fresh.subject = talk.last, talk.subject
        return fresh


def _said_enough(text: str) -> bool:
    """Stop once there's a full answer: every extra word is a tenth of a
    second on a Pi, and more airtime."""
    ends = [m.end() for m in _SENTENCE.finditer(text[:-1])]
    return byte_len(text) > 400 or bool(ends and byte_len(text[: ends[-1]]) >= 140)


def clean_answer(text: str) -> str:
    text = _LEAD_IN.sub("", " ".join(text.split()))
    text = re.sub(r"\*\*?(.+?)\*\*?", r"\1", text)
    if len(text) > 1 and text[0] == text[-1] == '"':
        text = text[1:-1]
    return text.strip()


def is_not_here(text: str) -> bool:
    """True for "I don't have that here", not for "No dogs are allowed"."""
    first = re.split(r"(?<=[.!?])\s+", text, maxsplit=1)[0]
    return len(text) < 200 and bool(_NOT_HERE.search(first)) and " but " not in text.lower()
