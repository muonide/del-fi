"""Putting a node together: library, models, search and the board."""

import logging
import os
import threading
from dataclasses import dataclass

from del_fi.core.facts import FactStore
from del_fi.core.peers import GossipDirectory, PeerCache
from del_fi.core.router import Router
from del_fi.library.library import Library
from del_fi.llm.embed import Embedder
from del_fi.llm.engine import Engine, create_engine
from del_fi.llm.hardware import Board, detect_board
from del_fi.llm.http import LLMError

log = logging.getLogger("del_fi.node")

MODEL_CHECK_SECONDS = 30


@dataclass
class Node:
    cfg: dict
    board: Board
    library: Library
    engine: Engine
    embedder: Embedder
    facts: FactStore
    gossip: GossipDirectory
    router: Router

    def check_models(self) -> None:
        """Notice model servers coming and going, and load the chat model as
        soon as there is one, so the first question doesn't wait for it."""
        if not self.engine.available and str(self.cfg.get("engine", "auto")).lower() == "auto":
            # After a power cut the model server may come up later than Del-Fi.
            found = create_engine(self.cfg, self.board)
            if found.available:
                self.use_engine(found)
                self.warm_up()
        elif not self.engine.available and self.engine.check():
            log.info(f"chat model: {self.engine.model} ({self.engine.name})")
            self.warm_up()
        if self.embedder.model and not self.embedder.available:
            self.embedder.check()

    def use_engine(self, engine: Engine) -> None:
        self.engine = self.router.engine = self.router.asker.engine = engine
        log.info(f"chat model: {engine.model} ({engine.name})")

    def warm_up(self) -> float | None:
        """Load the chat model. Returns the seconds it took, None if it failed."""
        try:
            messages = [{"role": "system", "content": self.router.asker.system},
                        {"role": "user", "content": "Reply with OK."}]
            return self.engine.chat(messages, 4).total_s
        except LLMError as e:
            log.warning(f"could not load the chat model: {e}")
            return None

    def fill_vectors(self, stop: threading.Event, wait_turn=lambda: None) -> None:
        self.router.vectors.fill(self.router.index, stop, wait_turn)


def build_node(cfg: dict) -> Node:
    for folder in (cfg["knowledge_folder"], cfg["_cache_dir"], cfg["_gossip_dir"]):
        os.makedirs(folder, exist_ok=True)
    board = detect_board()
    library = Library(cfg)
    library.refresh()
    engine = create_engine(cfg, board)
    embedder = Embedder(cfg, board)
    embedder.check()
    facts = FactStore(cfg)
    gossip = GossipDirectory(cfg)
    gossip.topics_source = lambda: [n.label for n in library.tree.root.children]
    router = Router(cfg, library, engine, embedder, PeerCache(cfg), gossip, facts)
    gossip.model_source = lambda: router.engine.model or "none"
    return Node(cfg, board, library, engine, embedder, facts, gossip, router)


def background(node: Node, busy, stop: threading.Event) -> None:
    """Thread body: watch the model servers and work out vectors for new
    pages. busy() is True while a visitor waits for an answer."""
    def wait_turn():
        while busy() and not stop.wait(0.5):
            pass

    if node.engine.available:
        node.warm_up()
    while True:
        try:
            node.check_models()
            node.fill_vectors(stop, wait_turn)
        except Exception:
            log.exception("background work failed")
        if stop.wait(MODEL_CHECK_SECONDS):
            return
