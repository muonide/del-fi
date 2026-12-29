"""Shared helpers for the Del-Fi test suite."""

import tempfile
import unittest
from pathlib import Path

from del_fi.config import read_config
from del_fi.core.peers import GossipDirectory, PeerCache
from del_fi.core.router import Router
from del_fi.library.library import Library
from del_fi.llm.embed import Embedder
from del_fi.llm.engine import Engine, Reply


def function_suite(
    module_globals: dict, standard_tests: unittest.TestSuite
) -> unittest.TestSuite:
    """Return *standard_tests* plus every bare ``test_*`` function in a module.

    unittest only discovers ``TestCase`` subclasses. Test modules call this
    from their ``load_tests`` hook, which unittest runs after the module has
    fully imported, so a function is collected wherever it sits in the file.
    """
    suite = unittest.TestSuite(standard_tests)
    for name, obj in list(module_globals.items()):
        if name.startswith("test_") and callable(obj) and not isinstance(obj, type):
            suite.addTest(unittest.FunctionTestCase(obj, description=name))
    return suite


# ─────────────────────── a small node for tests ───────────────────────────


TRAILS = """# Trails
## Creek Loop
1.2 miles, flat gravel. Dogs on a leash are welcome.
## Cedar Trail loop
0.8 miles through the Cedar Forest. Quietest trail on the preserve. No dogs.
## Marsh Boardwalk
0.3 miles, step-free, with a viewing blind at the end.
"""
WATER = """# Safe water
## Boiling
Bring water to a rolling boil for one minute.
## Bleach
Add 8 drops of household bleach per gallon. Wait 30 minutes.
"""
HOURS = "The gate opens at 7 in the morning and closes at sunset.\n"


def example_files() -> dict:
    return {"trails.md": TRAILS, "water.md": WATER, "visiting/hours.md": HOURS}


def write_files(folder, files: dict) -> None:
    for name, text in files.items():
        path = Path(folder) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def make_config(root, files: dict | None = None, **settings) -> dict:
    """A config with a knowledge folder under *root*. No model unless asked."""
    write_files(Path(root) / "knowledge", example_files() if files is None else files)
    path = Path(root) / "config.yaml"
    path.write_text("node_name: TEST-NODE\nengine: none\nembedding_model: none\n", encoding="utf-8")
    return read_config(str(path), settings)


class FakeEngine(Engine):
    """Answers with reply(messages), and checks what every engine relies on:
    a conversation only ever grows."""

    def __init__(self, reply="It is 0.8 miles long."):
        super().__init__({}, "fake", "fake-model", available=True)
        self.reply = reply
        self.calls: list[list[dict]] = []

    def check(self):
        return self.available

    def chat(self, messages, max_tokens, enough=None):
        self.calls.append([dict(m) for m in messages])
        roles = [m["role"] for m in messages if m["role"] != "system"]
        assert roles == ["user", "assistant"] * (len(roles) // 2) + ["user"], roles
        if messages[-1]["content"].endswith("My questions come next."):
            return Reply("OK")
        text = self.reply(messages) if callable(self.reply) else self.reply
        if isinstance(text, Exception):
            raise text
        return Reply(text, prompt_tokens=100, output_tokens=10, total_s=1.0)

    @property
    def last(self) -> str:
        return self.calls[-1][-1]["content"]


def make_router(root, engine=None, files: dict | None = None, facts=None, **settings) -> Router:
    cfg = make_config(root, files, **settings)
    library = Library(cfg)
    library.refresh()
    return Router(cfg, library, engine or Engine(cfg), Embedder(cfg), PeerCache(cfg),
                  GossipDirectory(cfg), facts)


class TempDirTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="delfi-test-", ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.tmp = folder.name
