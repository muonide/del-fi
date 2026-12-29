"""--bench: scripted visits against the real models on this machine.

Plays the part of visitors, message by message, and prints each reply,
how long it took and how it was spent. A YAML script can also say what a
reply should contain, which makes this the test for choosing a model or
changing a prompt. See examples/DAWN-CHORUS/conversations.yaml.

A plain text file works too: one question per line, each on its own.
"""

import re
import statistics
import sys
import tempfile
import textwrap
import threading
import time
from pathlib import Path

import yaml

from del_fi.core.formatter import byte_len
from del_fi.core.router import describe
from del_fi.node import build_node

DEFAULT_QUESTIONS = 5


def load_script(path: str) -> list[dict]:
    """[{visit, messages: [{say, expect, avoid}]}] from YAML or a text file.
    Raises ValueError with a readable message."""
    text = Path(path).read_text(encoding="utf-8")
    if not path.lower().endswith((".yaml", ".yml")):
        lines = [ln.strip() for ln in text.splitlines()]
        return [{"visit": ln, "messages": [{"say": ln}]} for ln in lines if ln and not ln.startswith("#")]
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as e:
        raise ValueError(f"{path}: {e}") from e
    if not isinstance(data, list):
        raise ValueError(f"{path} must be a list of visits")
    script = []
    for n, visit in enumerate(data, 1):
        messages = visit.get("messages") if isinstance(visit, dict) else None
        if not isinstance(messages, list) or not all(isinstance(m, dict) and m.get("say") for m in messages):
            raise ValueError(f"{path}: visit {n} needs messages, each with 'say'")
        script.append({"visit": str(visit.get("visit") or n), "messages": messages})
    return script


def passes(reply: str, message: dict) -> bool:
    reply = reply.replace("\u2019", "'")
    expect, avoid = message.get("expect"), message.get("avoid")
    return bool((not expect or re.search(str(expect), reply, re.I))
                and not (avoid and re.search(str(avoid), reply, re.I)))


def run(cfg: dict, path: str = "", out=None) -> int:
    """Returns the process exit code: 1 if an expected reply didn't come."""
    out = out or sys.stdout

    def say(text: str = "") -> None:
        print(text, file=out, flush=True)

    # Visitors here must not leave traces in the node's own state.
    with tempfile.TemporaryDirectory(prefix="delfi-bench-") as scratch:
        cfg = {**cfg, "_seen_senders_file": f"{scratch}/seen.txt", "_gossip_dir": scratch, "board_enabled": False}
        node = build_node(cfg)
        router = node.router
        if not router.tree.pages:
            say(f"ERROR: there are no documents in {cfg['knowledge_folder']}")
            return 1
        try:
            script = load_script(path) if path else [
                {"visit": n.title, "messages": [{"say": f"What should I know about {n.title}?"}]}
                for n in router.tree.pages[:: max(1, len(router.tree.pages) // DEFAULT_QUESTIONS)][:DEFAULT_QUESTIONS]]
        except (OSError, ValueError) as e:
            say(f"ERROR: {e}")
            return 1

        say(f"{cfg['node_name']} on {node.board}")
        say(f"chat: {node.engine.model or 'none'}"
            + (f" ({node.engine.name})" if node.engine.available else f". {node.engine.problem}"))
        if node.embedder.available:
            node.fill_vectors(threading.Event())
        say(f"search: {'words and meaning' if node.embedder.available else 'words only. ' + node.embedder.problem}")
        if node.engine.available:
            loaded = node.warm_up()
            say(f"model loaded in {loaded:.1f}s" if loaded is not None else "the model did not load")

        waits, checked, good = [], 0, 0
        for number, visit in enumerate(script):
            say(f"\n── {visit['visit']}")
            for message in visit["messages"]:
                sender = f"!bench{number:02d}"
                started = time.monotonic()
                quick = router.quick(sender, message["say"])
                replies = router.answer(sender, message["say"]) if quick is None else quick
                took = time.monotonic() - started
                router.prepare_next()        # what a node does while they read
                text = "\n".join(replies)
                mark = ""
                if message.get("expect") or message.get("avoid"):
                    checked += 1
                    ok = passes(text, message)
                    good += ok
                    mark = "  ok" if ok else f"  NOT AS EXPECTED: {message.get('expect') or message.get('avoid')}"
                say(f"> {message['say']}")
                for line in text.split("\n"):
                    for part in textwrap.wrap(line, 74) or [""]:
                        say(f"  │ {part}")
                size = sum(map(byte_len, replies))
                if quick is None:
                    waits.append(took)
                    last = router.last_reply
                    say(f"  {took:.1f}s, {size} bytes{mark}" + (f"\n  model {describe(last)}" if last else ""))
                else:
                    say(f"  at once, {size} bytes{mark}")

    say()
    if waits:
        say(f"{len(waits)} questions: half answered within {statistics.median(waits):.1f}s, slowest {max(waits):.1f}s")
    if checked:
        say(f"{good} of {checked} replies as expected")
    return 0 if good == checked else 1
