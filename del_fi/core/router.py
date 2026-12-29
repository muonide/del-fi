"""The board itself: what each message means and what goes back.

A visitor reads menus and pages with single numbers, and can type a
question at any point. Everything except a question is answered at once,
without the model (quick()). Questions go through answer(), which the
dispatcher runs on its worker thread:

    number, 0, M      open, go back, more
    a topic's name    jump there
    !command          commands
    thanks, hello     small talk
    sensor words      live readings (Tier 0, facts.py)
    anything else     a question about the page they're on, or any page

The dispatcher thread (quick) and the worker (answer, prepare_next) both
come through here. self._lock guards the state and is never held while
the model is working.
"""

import logging
import os
import random
import re
import threading
import time
from collections import OrderedDict

from del_fi.core.ask import Asker, Talk
from del_fi.core.board import Board
from del_fi.core.facts import FactStore
from del_fi.core.formatter import byte_len
from del_fi.core.fsutil import write_atomic
from del_fi.core.peers import GossipDirectory, PeerCache
from del_fi.core.screens import answer_parts, choice_screen, menu_screen, pack, page_parts
from del_fi.core.session import Session, Sessions
from del_fi.core.text import stem_words
from del_fi.library.library import Library, Node, Tree, find_by_name
from del_fi.library.search import Hit, Index, VectorStore, quote
from del_fi.llm.embed import Embedder
from del_fi.llm.engine import Engine, Reply
from del_fi.llm.http import LLMError

log = logging.getLogger("del_fi.core.router")

MAX_CACHED_ANSWERS = 200
PAGE_CHARS_FOR_MODEL = 2400
SEE_PAGES = 2

_MORE = {"m", "more", "+", "n", "next", "!more"}
_BACK = {"0", "b", "back", "up", "exit"}
_TOP = {"menu", "top", "home", "start", "main", "main menu", "topics", "list", "index", "!topics", "!menu"}
_HELP = {"?", "help", "h", "commands", "!help", "how does this work"}

_GREETING = re.compile(
    r"^(?:hi+|hello|hey+|yo|sup|howdy|hola|greetings|good (?:morning|afternoon|evening|day)|morning|evening)"
    r"(?: (?:there|all|everyone|folks|again|del-?fi))?$")
_SMALL_TALK: tuple[tuple[re.Pattern, tuple[str, ...]], ...] = (
    (re.compile(r"^(?:ok(?:ay)? )?(?:many )?(?:thanks?|thank you|thx|ty|cheers|much appreciated)"
                r"(?: (?:so much|a lot|a bunch|again|very much|you|mate|man|friend))*$"),
     ("You're welcome!", "Any time!", "Glad to help!")),
    (re.compile(r"^(?:bye|goodbye|good ?night|see (?:ya|you)(?: later)?|cya|later|73|take care)$"),
     ("Bye! I'm here when you need me.", "Take care out there!")),
    (re.compile(r"^(?:ok(?:ay)?|k|cool|nice|great|awesome|perfect|got it|good|good to know|sweet|wow|lol|haha+|neat|"
                r"interesting|alright|sounds good|will do)$"),
     ("Anything else? 0 for the menu.",)),
    (re.compile(r"^(?:how are you|how(?:'s| is) it going|how(?:'s| is) your day(?: going)?|what'?s up)"
                r"(?: today| doing)?$"),
     ("Doing well, thanks! What can I look up for you?",)),
    (re.compile(r"^(?:test|testing|radio check|ping|you there|anyone there|are you there|copy)$"),
     ("Loud and clear! Send 0 for the menu.",)),
    (re.compile(r"^(?:no|nope|no thanks|nah|never ?mind|nothing)$"),
     ("Okay. Send 0 for the menu any time.",)),
)
_WHO = re.compile(r"^(?:who|what) (?:are|r) (?:you|u)$|^what is this$|^what can you do$|^what do you do$|^are you (?:a )?(?:bot|human|robot|ai)$")
_ASKS = re.compile(
    r"^(?:who|what|when|where|why|how|which|whose|is|are|am|was|were|do|does|did|can|could|will|would|should|"
    r"may|might|has|have|had|any|i|i'm|my|we|there|it|they|he|she|and|but|so|if|found|need|got|saw)\b")
_FOLLOWS_ON = re.compile(r"\b(?:it|its|that|this|there|they|them)\b|^(?:and|what about|how about)\b", re.I)
_GO = re.compile(r"^(?:go to|open|show(?: me)?|take me to|read|jump to|tell me about|about|info on|more about)\s+")


class Router:
    def __init__(
        self,
        cfg: dict,
        library: Library,
        engine: Engine,
        embedder: Embedder,
        peer_cache: PeerCache,
        gossip_dir: GossipDirectory,
        fact_store: FactStore | None = None,
    ):
        self.cfg = cfg
        self.library = library
        self.engine = engine
        self.vectors = VectorStore(embedder, os.path.join(cfg["_cache_dir"], "search"))
        self.peer_cache = peer_cache
        self.gossip_dir = gossip_dir
        self.facts = fact_store
        self.asker = Asker(cfg, engine)
        self.board = Board(cfg) if cfg.get("board_enabled", False) else None
        self.sessions = Sessions(cfg.get("session_ttl", 3600))
        self.limit: int = cfg["max_response_bytes"]

        self._lock = threading.RLock()
        self._io_lock = threading.Lock()
        self._index = Index(library.tree, self.vectors)
        self._cache: OrderedDict[tuple, tuple[str, tuple[str, ...], bool]] = OrderedDict()
        self._ahead: tuple[str, str] | None = None     # (sender, page id) to read ahead
        self._searching: dict[str, list[Hit]] = {}     # sender -> pages found, answer pending
        self._seen: set[str] = set()
        self._started = time.time()
        self._questions = 0
        self.last_reply: Reply | None = None           # timing of the last answer, for --bench
        self._load_seen()
        library.on_change(self._library_changed)

        self._commands = {
            "!status": self._cmd_status,
            "!board": self._cmd_board,
            "!post": self._cmd_post,
            "!unpost": self._cmd_unpost,
            "!forget": self._cmd_forget,
            "!peers": self._cmd_peers,
            "!data": self._cmd_data,
            "!ping": lambda sender, arg: f"pong from {self.name}",
        }

    @property
    def name(self) -> str:
        return self.cfg["node_name"]

    @property
    def tree(self) -> Tree:
        return self._index.tree

    @property
    def index(self) -> Index:
        return self._index

    def _library_changed(self, tree: Tree) -> None:
        index = Index(tree, self.vectors)
        with self._lock:
            self._index = index
            self._cache.clear()

    # ─────────────────── messages answered at once ────────────────────────

    def is_gossip(self, text: str) -> bool:
        return text.startswith("DEL-FI:")

    def quick(self, sender: str, text: str) -> list[str] | None:
        """Everything that needs no model. None means: this is a question."""
        text = text.strip()
        if not text:
            return []
        if self.is_gossip(text):
            self.gossip_dir.receive(sender, text)
            return []
        with self._lock:
            reply = self._quick(sender, self.sessions.get(sender), text)
        if reply is None:
            return None
        self._mark_seen(sender)
        return [self._fit(r) for r in reply]

    def _quick(self, sender: str, s: Session, text: str) -> list[str] | None:
        word = " ".join(text.lower().split()).rstrip(".!") if text != "?" else text
        number = re.fullmatch(r"[#!]?(\d{1,3})\)?", word)

        if text.startswith("!") and not number and word not in _MORE | _TOP | _HELP:
            return self._command(sender, s, text)
        if word in _BACK:
            return self._go_back(s)
        if number:
            return self._pick(sender, s, int(number[1]))
        if word in _MORE:
            return self._more(sender, s)
        if word in _TOP:
            return self._show(sender, s, self.tree.root)
        if word in _HELP:
            return [self._help()]
        if word in ("yes", "yes please", "yeah", "yep", "sure", "please") and s.view == "answer" and s.choices:
            return self._pick(sender, s, 1)

        plain = re.sub(r"[^\w' ]", "", word).strip()
        if _GREETING.match(plain) or not plain:
            hello = f"Hi, this is {self.name}." if sender not in self._seen else f"Hi! {self.name} here."
            return self._show(sender, s, self.tree.root, hello + " Pick a number or ask me anything:")
        for pattern, replies in _SMALL_TALK:
            if pattern.match(plain):
                return [random.choice(replies)]
        if _WHO.match(plain):
            return [self._about()]

        if self.facts and self.facts.has_facts():
            reading = self.facts.lookup(text)
            if reading is not None:
                self._questions += 1
                return self._text(s, reading)
        return self._jump(sender, s, text)

    # --- Moving around ---

    def _here(self, s: Session) -> Node:
        """The open menu or page; the top menu if it is gone."""
        return self.tree.get(s.place) or self.tree.root

    def _show(self, sender: str, s: Session, node: Node, intro: str = "", start: int = 0) -> list[str]:
        """Open a menu or a page."""
        if node.children or node.parent is None:
            if not node.children:
                return [self._empty()]
            screen, following = menu_screen(node, start, self.limit, intro)
            s.place, s.part, s.view = node.id, following, "menu"
            s.choices = [c.id for c in node.children]
            s.rest, s.talk = [], None
            return [screen]
        parts = page_parts(node, self.limit)
        s.place, s.part, s.view = node.id, 0, "page"
        s.choices, s.rest, s.talk = [], parts[1:], None
        self._ahead = (sender, node.id)
        n = max(1, self.cfg.get("auto_send_chunks", 1))
        s.rest = parts[n:]
        return parts[:n]

    def _pick(self, sender: str, s: Session, n: int) -> list[str]:
        if s.view == "new":
            # They're answering a menu from long ago; show the current one.
            return self._show(sender, s, self.tree.root)
        if 1 <= n <= len(s.choices):
            node = self.tree.get(s.choices[n - 1])
            if node is None:
                return self._show(sender, s, self.tree.root, "That page has changed. Here's the menu:")
            return self._show(sender, s, node)
        if s.choices:
            return [f"Pick 1 to {len(s.choices)}, or ask a question. 0 goes back."]
        return ["Nothing to pick here. Ask a question, or 0 goes back."]

    def _go_back(self, s: Session) -> list[str]:
        here = self._here(s)
        if s.view == "text":                      # a command's output: back to where they were
            target = here
        elif s.view == "answer" and here.children:
            target = here
        else:
            target = here.parent or here
        return self._show("", s, target)

    def _more(self, sender: str, s: Session) -> list[str]:
        if s.rest:
            return [s.rest.pop(0)]
        here = self._here(s)
        if s.view == "menu" and s.part:
            return self._show(sender, s, here, start=s.part)
        return ["That's all of it. 0 goes back."]

    def _jump(self, sender: str, s: Session, text: str) -> list[str] | None:
        """Open what they named. None when it reads like a question."""
        words = _GO.sub("", " ".join(text.lower().split())).strip(" .!")
        if "?" in text or len(words.split()) > 5 or _ASKS.match(words):
            return None
        found = find_by_name(self.tree, words)
        here = s.place
        found = [n for n in found if n.id != here] or found
        if not found:
            return None
        if len(found) == 1:
            return self._show(sender, s, found[0])
        screen, count = choice_screen("Which one?", found, self.limit)
        s.choices, s.view, s.rest = [n.id for n in found[:count]], "answer", []
        return [screen]

    # --- Fixed texts ---

    def _help(self) -> str:
        extra = " !board !post" if self.board else ""
        data = " !data" if self.facts and self.facts.has_facts() else ""
        return (
            "Send a number to open it, 0 to go back, M for more. "
            "Or type a topic's name, or ask a question in plain words.\n"
            f"Also: menu !status !forget !retry{extra}{data}"
        )

    def _about(self) -> str:
        pages = len(self.tree.pages)
        talk = "read them by number or ask me about them" if self.engine.available else "read them by number"
        return f"I'm {self.name}, a small offline library with {pages} pages. You can {talk}. 0 = menu."

    def _empty(self) -> str:
        return f"{self.name} has nothing to read yet. The owner still has to add documents."

    # --- Commands ---

    def _command(self, sender: str, s: Session, text: str) -> list[str] | None:
        name, _, arg = text.partition(" ")
        name = name.lower()
        if name == "!retry":
            if s.last_question:
                return None                      # a question: see question_text()
            return ["Nothing to retry yet. Ask me something first."]
        handler = self._commands.get(name)
        if handler is None:
            return [f"I don't know {name[:20]}. Send ? for help."]
        return self._text(s, handler(sender, arg.strip()))

    def _text(self, s: Session, text: str) -> list[str]:
        """Plain output, cut into messages with M for the rest."""
        if byte_len(text) <= self.limit:
            parts = [text]
        else:
            parts = pack(text, self.limit - byte_len("\nM more"))
            parts = [f"{p}\nM more" for p in parts[:-1]] + parts[-1:]
        s.rest, s.view, s.choices = parts[1:], "text", []
        return parts[:1]

    def _cmd_status(self, sender: str, arg: str) -> str:
        up = int(time.time() - self._started)
        uptime = f"{up // 86400}d {up % 86400 // 3600}h" if up >= 86400 else f"{up // 3600}h {up % 3600 // 60}m"
        chat = self.engine.model if self.engine.available else "off"
        search = "words+meaning" if self.vectors.embedder.available else "words"
        lines = [f"{self.name} up {uptime}", f"{len(self.tree.pages)} pages, {self._questions} questions",
                 f"chat: {chat}", f"search: {search}"]
        if self.gossip_dir.enabled:
            lines.append(f"other nodes: {self.gossip_dir.peer_count}")
        return "\n".join(lines)

    def _cmd_board(self, sender: str, arg: str) -> str:
        return self.board.read(arg) if self.board else "There's no message board on this node."

    def _cmd_post(self, sender: str, arg: str) -> str:
        return self.board.post(sender, arg) if self.board else "There's no message board on this node."

    def _cmd_unpost(self, sender: str, arg: str) -> str:
        return self.board.clear(sender) if self.board else "There's no message board on this node."

    def _cmd_forget(self, sender: str, arg: str) -> str:
        self.sessions.forget(sender)
        return "Done, I've forgotten our conversation."

    def _cmd_peers(self, sender: str, arg: str) -> str:
        if not self.gossip_dir.enabled:
            return "This node doesn't look for other Del-Fi nodes."
        peers = self.gossip_dir.list_peers()
        if not peers:
            return "No other Del-Fi nodes seen yet."
        return "\n".join(
            f"{p['node_name']} ({p.get('node_id', '?')}): {', '.join(p.get('topics', [])[:4])}" for p in peers)

    def _cmd_data(self, sender: str, arg: str) -> str:
        if not self.facts or not self.facts.has_facts():
            return "No live readings on this node."
        return self.facts.format_snapshot()

    # ─────────────────────────── questions ────────────────────────────────

    def question_text(self, sender: str, text: str) -> str:
        """The question to ask: for !retry, the last one."""
        with self._lock:
            s = self.sessions.get(sender)
            if text.strip().lower().startswith("!retry"):
                return s.last_question
            s.last_question = text.strip()
        return text.strip()

    def answer(self, sender: str, text: str) -> list[str]:
        """Answer a question. Runs on the worker; may take a while."""
        self.last_reply = None
        retry = text.strip().lower().startswith("!retry")
        question = self.question_text(sender, text)
        with self._lock:
            s = self.sessions.get(sender)
            here = self._here(s)
            page = here if here.text and s.view in ("page", "answer", "text") else None
            menu = here if here.children and here.parent and s.view in ("menu", "answer") else None
            talk, index = s.talk, self._index
            first_time = sender not in self._seen
            self._questions += 1
        page_id = page.id if page else ""
        fresh = talk is None or not talk.last[0]
        key = (page_id or (menu.id if menu else ""), " ".join(re.sub(r"[^\w ]", "", question.lower()).split()))
        board = self.board.format_for_context(question) if self.board else ""
        if retry:
            self._cache.pop(key, None)

        with self._lock:
            cached = self._cache.get(key) if fresh and not board else None
        if cached:
            body, ids, found = cached
            pages = [n for n in (index.tree.get(i) for i in ids) if n]
        else:
            hits = self.asker.find(index, question, talk, page, menu)
            with self._lock:
                self._searching[sender] = hits
            try:
                body, pages, found, talk = self._think(question, hits, talk, page, index, board)
            finally:
                with self._lock:
                    self._searching.pop(sender, None)
            if fresh and found and not board and self.engine.available:
                with self._lock:
                    self._cache[key] = (body, tuple(n.id for n in pages), found)
                    while len(self._cache) > MAX_CACHED_ANSWERS:
                        self._cache.popitem(last=False)
        return self._send_answer(sender, body, pages[:SEE_PAGES], found, talk, page_id, first_time)

    def _think(self, question, hits, talk, page, index, board):
        """(answer, pages to offer, found, talk) from the model or, without
        one, straight from the best page."""
        nodes = [h.node for h in hits if not page or h.node.id != page.id]
        if not hits and not page and not talk and not board:
            return self._elsewhere(question), [], False, talk
        if self.engine.available:
            try:
                a = self.asker.ask(question, hits, talk, page, self._for_model(page), board)
                self.last_reply = a.reply
                log.info("  " + describe(a.reply))
                if a.found:
                    return a.text, a.pages, True, a.talk
                elsewhere = self._elsewhere(question, "")
                return elsewhere or a.text or "I don't have that here.", a.pages, False, a.talk
            except LLMError as e:
                log.warning(f"no answer from the model ({e.kind}): {e}")
        best = self._page_to_quote(question, hits, talk, page, index)
        if best:
            node, text = best
            follow = Talk(page.id if page else "", last=(question, ""), subject=node.title, shown={node.id})
            head = f"From {node.label}: "
            text = quote(text, question, self.limit - 50 - byte_len(head))
            return head + text, [h.node for h in hits if h.node.id != node.id or not page], True, follow
        return self._elsewhere(question), nodes, False, talk

    @staticmethod
    def _page_to_quote(question, hits, talk, page, index) -> tuple[Node, str] | None:
        """Which page answers, with no model to weigh them. What the visitor
        is on comes first: "can I bring my dog?" asked at a trail that bans
        dogs must not be answered with the trail that allows them."""
        home = page
        if home is None and talk and not talk.messages and len(talk.shown) == 1:
            home = index.tree.get(next(iter(talk.shown)))
        best = hits[0] if hits else None
        if home and home.text:
            stems = set(stem_words(question))
            shared = len(stems & set(stem_words(home.text))) / len(stems) if stems else 0
            elsewhere = best is not None and best.node.id != home.id and len(stems) >= 3 and best.shared > shared
            if shared >= 0.5 and not elsewhere:
                return home, home.text
            if _FOLLOWS_ON.search(question) and (best is None or best.shared <= 0.5 or len(stems) < 2):
                return home, home.text
        if best and (best.shared > 0.5 or best.likeness >= 0.55):
            return best.node, best.text
        return None

    @staticmethod
    def _for_model(page: Node | None) -> str:
        return page.text[:PAGE_CHARS_FOR_MODEL] if page else ""

    def _elsewhere(self, question: str, default: str | None = None) -> str:
        """Not on this node: what a trusted peer said, or who might know."""
        peer = self.peer_cache.lookup(question)
        if peer:
            return f"[via {peer['peer_name']}] {peer['response']}"
        referral = self.gossip_dir.referral(question)
        if referral:
            return referral
        if default is not None:
            return default
        return self.cfg.get("fallback_message") or "I don't have anything on that. Send 0 to see what's here."

    def _send_answer(self, sender, body, pages, found, talk, page_id, first_time) -> list[str]:
        parts, offered = answer_parts(body, pages, self.limit, "See" if found else "Closest")
        if first_time and byte_len(parts[-1]) + 11 <= self.limit:
            parts[-1] += "\n0 for menu"
        with self._lock:
            s = self.sessions.get(sender)
            s.choices, s.view = [n.id for n in pages[:offered]], "answer"
            s.rest = parts[1:]
            here = self._here(s)
            if (here.id if here.text else "") == page_id:   # they haven't moved on meanwhile
                s.talk = talk
        self._mark_seen(sender)
        return [self._fit(parts[0])]

    def notice(self, sender: str, waiting: int = 0) -> str:
        """Sent when an answer is taking long, with the pages already found."""
        head = "Looking that up, one moment."
        if waiting:
            head = f"{waiting} question{'s' if waiting > 1 else ''} ahead of yours, hang on."
        with self._lock:
            pages = [h.node for h in self._searching.get(sender, [])][:SEE_PAGES]
            parts, offered = answer_parts(head, pages, self.limit, "Meanwhile")
            if offered:
                s = self.sessions.get(sender)
                s.choices, s.view = [n.id for n in pages[:offered]], "answer"
        return self._fit(parts[0])

    def respond(self, sender: str, text: str) -> list[str]:
        """quick() or answer(): for the browser preview, tests and scripts."""
        reply = self.quick(sender, text)
        return self.answer(sender, text) if reply is None else reply

    # ─────────────────────────── background ───────────────────────────────

    def prepare_next(self) -> bool:
        """Have the model read the page someone just opened. Called by the
        worker when no question is waiting. True if there was work."""
        with self._lock:
            ahead, self._ahead = self._ahead, None
        if ahead is None or not self.engine.available or not self.cfg.get("read_ahead", True):
            return False
        sender, page_id = ahead
        page = self.tree.get(page_id)
        if page is None or not page.text or not sender:
            return False
        try:
            talk = self.asker.open_page(page, self._for_model(page))
        except LLMError as e:
            log.debug(f"could not read ahead: {e}")
            return False
        with self._lock:
            s = self.sessions.get(sender)
            if s.place == page_id and s.talk is None:
                s.talk = talk
        return True

    # --- Helpers ---

    def _fit(self, text: str) -> str:
        if byte_len(text) <= self.limit:
            return text
        return pack(text, self.limit)[0]

    def _mark_seen(self, sender: str) -> None:
        with self._lock:
            if not sender or sender in self._seen:
                return
            self._seen.add(sender)
            snapshot = sorted(self._seen)
        with self._io_lock:
            write_atomic(self.cfg["_seen_senders_file"], "".join(x + "\n" for x in snapshot))

    def _load_seen(self) -> None:
        try:
            with open(self.cfg["_seen_senders_file"], encoding="utf-8") as f:
                self._seen = {line.strip() for line in f if line.strip()}
        except FileNotFoundError:
            pass
        except OSError as e:
            log.warning(f"could not load seen senders: {e}")


def describe(r: Reply) -> str:
    """'answered in 4.1s: read 52 of 410 tokens at 98/s, wrote 24 at 9/s'."""
    text = f"answered in {r.total_s:.1f}s"
    if r.prompt_tokens:
        fresh = r.prompt_tokens - (r.cached_tokens or 0)
        text += f": read {fresh} of {r.prompt_tokens} tokens"
        if r.prompt_s and fresh:
            text += f" at {fresh / r.prompt_s:.0f}/s"
    if r.output_tokens:
        text += f", wrote {r.output_tokens}"
        if r.output_s:
            text += f" at {r.output_tokens / r.output_s:.0f}/s"
    return text
