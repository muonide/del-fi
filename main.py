"""Del-Fi daemon entry point.

Usage:
  python main.py [--config PATH] [--simulator]
  python main.py --check                      show the menus and any problems
  python main.py --gui                        preview and fix them in a browser
  python main.py --bench [SCRIPT] [--model NAME]
"""

import argparse
import logging
import logging.handlers
import os
import queue
import signal
import sys
import textwrap
import threading
import time

from del_fi import __version__
from del_fi.config import load_config
from del_fi.core.dispatcher import Dispatcher
from del_fi.core.formatter import byte_len
from del_fi.library.library import Library
from del_fi.mesh import create_interface
from del_fi.node import Node, background, build_node

VERSION = __version__

log = logging.getLogger("del_fi")


# ─────────────────────────── Logging ──────────────────────────────────────


class _DelFiFormatter(logging.Formatter):
    def format(self, record):
        ts = time.strftime("%H:%M:%S", time.localtime(record.created))
        text = f"[{ts}] {record.getMessage()}"
        if record.exc_info:
            text += "\n" + self.formatException(record.exc_info)
        if record.stack_info:
            text += "\n" + self.formatStack(record.stack_info)
        return text


def setup_logging(level: str, log_file: str = "", simulator: bool = False):
    """Log to stderr (journald under systemd) and/or a rotating file.

    In simulator mode stdout is the chat, so logs go to the file only.
    """
    numeric = getattr(logging, level.upper(), logging.INFO)
    root = logging.getLogger()
    root.setLevel(numeric)
    handlers: list[logging.Handler] = []
    if not simulator:
        handlers.append(logging.StreamHandler())
    if log_file:
        os.makedirs(os.path.dirname(log_file) or ".", exist_ok=True)
        # Rotated so a busy node cannot fill the SD card.
        handlers.append(logging.handlers.RotatingFileHandler(
            log_file, maxBytes=1_000_000, backupCount=3, encoding="utf-8"
        ))
    for handler in handlers:
        handler.setFormatter(_DelFiFormatter())
        root.addHandler(handler)
    # The ollama client's HTTP library logs every request at INFO.
    logging.getLogger("httpx").setLevel(max(numeric, logging.WARNING))


def default_log_file(cfg: dict, simulator: bool) -> str:
    """log_file from config; in simulator mode, del_fi.log next to the config."""
    if cfg.get("log_file"):
        return cfg["log_file"]
    return os.path.join(cfg["_config_dir"], "del_fi.log") if simulator else ""


# ─────────────────────────── Banner ───────────────────────────────────────


def print_banner(node: Node, mesh_iface):
    cfg, engine = node.cfg, node.engine
    protocol = getattr(mesh_iface, "protocol_name", cfg.get("mesh_protocol", "meshtastic"))
    if protocol == "Simulator":
        radio = "simulator"
    elif mesh_iface.connected:
        radio = f"{protocol} on {cfg.get('radio_port', '')}"
    else:
        radio = f"{protocol}, not connected (will keep trying)"
    chat = f"{engine.model} ({engine.name})" if engine.available else f"off. {engine.problem}"
    search = "words and meaning" if node.embedder.available else f"words. {node.embedder.problem}"
    tree = node.library.tree

    lines = [f"·· DEL-FI ··  v{VERSION}", f"node:    {cfg['node_name']} on {node.board}",
             f"library: {len(tree.root.children)} topics, {len(tree.pages)} pages",
             *textwrap.wrap(f"chat:    {chat}", 72, subsequent_indent=" " * 9),
             *textwrap.wrap(f"search:  {search}", 72, subsequent_indent=" " * 9),
             f"radio:   {radio}"]
    lines += [f"skipped: {r.name}: {r.error}" for r in tree.reports if r.error]
    w = max(map(len, lines)) + 4
    print(f"\u2554{'═' * w}\u2557")
    for line in lines:
        print(f"\u2551  {line:<{w - 2}}\u2551")
    print(f"\u255a{'═' * w}\u255d", flush=True)


# ─────────────────────────── Other modes ──────────────────────────────────


def run_check(cfg: dict) -> int:
    """--check: the menus as visitors see them, and what could not be read."""
    library = Library(cfg)
    library.refresh()
    tree = library.tree

    def show(item, depth):
        for i, child in enumerate(item.children, 1):
            size = f"  ({byte_len(child.text)} bytes)" if child.text else ""
            print(f"{'   ' * depth}{i} {child.label}{size}{'  <- needs a name' if child.draft else ''}")
            show(child, depth + 1)

    show(tree.root, 0)
    print(f"\n{len(tree.pages)} pages in {len(tree.root.children)} topics from {cfg['knowledge_folder']}")
    problems = [r for r in tree.reports if r.error or r.note]
    for r in problems:
        print(f"  {'✗' if r.error else '·'} {r.name}: {r.error or r.note}")
    if not tree.pages:
        print("Nothing to read yet. Put .md or .pdf files in that folder.")
    return 1 if any(r.error for r in problems) or not tree.pages else 0


# ─────────────────────────── Daemon ───────────────────────────────────────


def run_daemon(cfg: dict, simulator: bool):
    node = build_node(cfg)
    router = node.router
    if not node.library.tree.pages:
        log.warning(f"no documents yet: put .md or .pdf files in {cfg['knowledge_folder']}")

    inbox: queue.Queue = queue.Queue()
    mesh_iface = create_interface(cfg, simulator, inbox)
    dispatcher = Dispatcher(cfg, router, mesh_iface.send_dm)
    stop_event = threading.Event()

    if simulator:
        print_banner(node, mesh_iface)
        mesh_iface.connect()  # starts the stdin chat prompt
    else:
        if not mesh_iface.connect():
            log.warning("radio not connected, will keep retrying")
        # Supervisor: reconnects whenever the link drops, for the daemon's life.
        threading.Thread(
            target=mesh_iface.reconnect_loop, name="radio-supervisor", daemon=True
        ).start()
        print_banner(node, mesh_iface)

    node.library.watch(cfg["library_check_seconds"], stop_event)
    node.facts.watch(stop_event)
    threading.Thread(
        target=background, args=(node, lambda: dispatcher.busy, stop_event), name="background", daemon=True
    ).start()

    # Gossip announcements (opt-in: mesh_knowledge.gossip.enabled)
    gossip = node.gossip
    if gossip.enabled:
        threading.Thread(
            target=gossip.announce_loop,
            args=(mesh_iface.send_broadcast, stop_event),
            name="gossip-announcer",
            daemon=True,
        ).start()
        log.info(f"gossip on: announcing every {int(gossip.announce_interval)}s on channel {gossip.channel}")

    # Signal handling: stop the loops; cleanup runs below, on the main thread.
    def shutdown(sig, frame):
        log.info("shutting down...")
        stop_event.set()
        dispatcher.stop()

    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)

    dispatcher.start()
    log.info("listening...")
    dispatcher.run(inbox)  # returns after shutdown()
    mesh_iface.close()


# ─────────────────────────── Entry point ──────────────────────────────────


def main():
    parser = argparse.ArgumentParser(
        description="Del-Fi — a library you can text, for LoRa mesh networks"
    )
    parser.add_argument(
        "--config", "-c",
        help="Path to config.yaml",
    )
    parser.add_argument(
        "--simulator", "-s",
        action="store_true",
        help="Run in simulator mode (stdin/stdout, no radio required)",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Show the menus made from your documents, and any problems, then exit",
    )
    parser.add_argument(
        "--bench",
        nargs="?",
        const="",
        metavar="SCRIPT",
        help="Play scripted visits against the models on this machine and time the "
             "replies, then exit (default: a question about a few of your pages)",
    )
    parser.add_argument(
        "--model",
        metavar="NAME",
        help="Use this chat model instead of the one in config.yaml ('none' for no chat)",
    )
    parser.add_argument(
        "--gui",
        action="store_true",
        help="Preview and arrange your documents in a browser",
    )
    parser.add_argument(
        "--gui-port",
        type=int,
        default=5174,
        metavar="PORT",
        help="Port for the GUI server (default: 5174)",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Start GUI without opening a browser window",
    )
    args = parser.parse_args()

    cfg = load_config(args.config, {"model": args.model} if args.model else None)

    if args.check:
        setup_logging("error")
        sys.exit(run_check(cfg))

    if args.bench is not None:
        # The bench prints its own report; only warnings go to the log.
        setup_logging(cfg["log_level"])
        if cfg["log_level"] != "debug":
            logging.getLogger("del_fi").setLevel(logging.WARNING)
        from del_fi.bench import run as run_bench
        sys.exit(run_bench(cfg, args.bench))

    setup_logging(cfg["log_level"], default_log_file(cfg, args.simulator),
                  simulator=args.simulator)
    log.info(f"del-fi v{VERSION} starting")

    if args.gui:
        from del_fi.gui import launch
        launch(cfg, cfg["_config_path"],
               port=args.gui_port, open_browser=not args.no_browser)
        return

    run_daemon(cfg, simulator=args.simulator)


if __name__ == "__main__":
    main()
