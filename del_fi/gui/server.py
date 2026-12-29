"""The owner's page: load documents, see what visitors will see, fix it.

    python main.py --gui [--config PATH] [--gui-port 5174]

Security: the server binds to 127.0.0.1 only. Every request must carry a
loopback Host header (defeats DNS rebinding), and anything that changes
state must be JSON or a raw upload from a same-origin page. Neither can be
sent across origins without a CORS preflight, which this server never
approves (defeats cross-site requests from other tabs).

On a board without a screen, forward the port:
    ssh -L 5174:localhost:5174 pi@raspberrypi.local
"""

import json
import logging
import os
import shutil
import sys
import threading
import time
import webbrowser
from pathlib import Path
from urllib.parse import urlparse

import yaml

from del_fi import __version__
from del_fi.config import ConfigError, read_config
from del_fi.core.formatter import byte_len
from del_fi.core.fsutil import write_atomic
from del_fi.core.screens import menu_screen, page_parts
from del_fi.library.library import EXTENSIONS, LABEL_CHARS
from del_fi.llm.http import LLMError
from del_fi.mesh import airtime
from del_fi.node import background, build_node

log = logging.getLogger("del_fi.gui")

_LOOPBACK_NAMES = ("127.0.0.1", "localhost", "[::1]")
_MAX_SIM_TEXT = 500
_MAX_UPLOAD = 200_000_000
_UPLOAD_TYPE = "application/octet-stream"


def allowed_hosts(port: int) -> set[str]:
    """Host header values the GUI accepts: loopback names, with or without port."""
    return {h for name in _LOOPBACK_NAMES for h in (name, f"{name}:{port}")}


def simulator_config(cfg: dict) -> dict:
    """Config for the page's own node: the same documents and models, but its
    board and list of visitors live under cache/gui-simulator/, so trying
    things out never leaks into what radio users receive.
    """
    sim = dict(cfg)
    sim_dir = os.path.join(cfg["_cache_dir"], "gui-simulator")
    sim["_cache_dir"] = sim_dir
    sim["_gossip_dir"] = os.path.join(sim_dir, "gossip")
    sim["_seen_senders_file"] = os.path.join(sim_dir, "seen_senders.txt")
    sim["fact_feed_file"] = cfg.get("fact_feed_file") or os.path.join(
        cfg["_cache_dir"], "sensor_feed.json"
    )
    return sim


def create_app(cfg: dict, config_path: str, port: int = 5174):
    """Build and return the Flask application."""
    try:
        from flask import Flask, abort, jsonify, render_template, request
    except ImportError:
        print(
            "\n[del-fi] flask is required for --gui.\n"
            "  pip install flask\n",
            file=sys.stderr,
        )
        sys.exit(1)

    template_dir = str(Path(__file__).parent / "templates")
    app = Flask(__name__, template_folder=template_dir)
    app.config["JSON_SORT_KEYS"] = False
    hosts = allowed_hosts(port)

    _state: dict = {
        "cfg": cfg,
        "config_path": str(config_path),
        "start_time": time.time(),
        "node": None,
        "stop": threading.Event(),
        "lock": threading.Lock(),
    }

    asking = threading.Event()      # a question is being answered: background work waits

    def _node():
        """The page's own node, rebuilt after the settings change."""
        with _state["lock"]:
            if _state["node"] is None:
                node = build_node(simulator_config(_state["cfg"]))
                node.facts._poll_feed_file()
                _state["node"], stop = node, _state["stop"]
                threading.Thread(target=background, args=(node, asking.is_set, stop), daemon=True).start()
            node = _state["node"]
        node.library.refresh()
        return node

    # ── Request guard ─────────────────────────────────────────────────────

    @app.before_request
    def _guard():
        if request.host not in hosts:
            abort(403)  # DNS rebinding: another domain resolving to 127.0.0.1
        if request.method in ("GET", "HEAD", "OPTIONS"):
            return None
        origin = request.headers.get("Origin")
        if origin and urlparse(origin).netloc not in hosts:
            abort(403)
        if not request.is_json and request.mimetype != _UPLOAD_TYPE:
            abort(415)  # a type that would skip the CORS preflight
        return None

    # ── Routes ────────────────────────────────────────────────────────────

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/api/status")
    def api_status():
        node = _node()
        engine, embedder = node.engine, node.embedder
        engine.check()
        if embedder.model:
            embedder.check()
        return jsonify({
            "node_name": node.cfg["node_name"], "version": __version__,
            "board": str(node.board), "limit": node.cfg["max_response_bytes"],
            "chat": engine.model if engine.available else "", "engine": engine.name,
            "chat_problem": engine.problem,
            "search": embedder.model if embedder.available else "", "search_problem": embedder.problem,
            "pages": len(node.library.tree.pages),
            "knowledge_folder": str(node.library.folder), "config_path": _state["config_path"],
            "board_enabled": bool(node.cfg.get("board_enabled")),
        })

    # ── Library ───────────────────────────────────────────────────────────

    def _entry(item) -> dict:
        return {
            "id": item.id, "label": item.label, "title": item.title, "source": item.source,
            "draft": item.draft, "hidden": item.hidden, "bytes": byte_len(item.text),
            "children": [_entry(c) for c in item.children],
        }

    @app.route("/api/library")
    def api_library():
        library = _node().library
        tree = library.tree
        folders = sorted({"", *(os.path.dirname(r.name) for r in tree.reports)})
        return jsonify({"ok": True, "tree": _entry(tree.everything), "folders": folders,
                        "files": [r.__dict__ for r in tree.reports], "label_chars": LABEL_CHARS})

    @app.route("/api/screens")
    def api_screens():
        """The messages a visitor gets for one entry, in order."""
        node = _node()
        limit = node.cfg["max_response_bytes"]
        item = next((n for n in node.library.tree.everything.walk()
                     if n.id == request.args.get("id", "")), None)
        if item is None:
            return jsonify({"ok": False, "error": "That page is gone."}), 404
        seen = node.library.tree.get(item.id) or item
        if seen.children:
            texts, start = [], 0
            while True:
                text, start = menu_screen(seen, start, limit)
                texts.append(text)
                if not start:
                    break
        else:
            texts = page_parts(seen, limit)
        return jsonify({"ok": True, "limit": limit, "screens": [
            {"text": t, "bytes": byte_len(t), "seconds": round(airtime.seconds(byte_len(t)), 1)} for t in texts]})

    @app.route("/api/page", methods=["POST"])
    def api_page():
        body = request.get_json(silent=True) or {}
        library = _node().library
        ident = str(body.get("id", ""))
        if ident not in {n.id for n in library.tree.everything.walk()}:
            return jsonify({"ok": False, "error": "That page is gone."}), 404
        label, hide = body.get("label"), body.get("hide")
        ok = library.change_page(ident, label=str(label) if label is not None else None,
                                 hide=bool(hide) if hide is not None else None)
        return jsonify({"ok": ok})

    @app.route("/api/order", methods=["POST"])
    def api_order():
        body = request.get_json(silent=True) or {}
        ids = body.get("ids")
        if not isinstance(ids, list):
            return jsonify({"ok": False, "error": "ids must be a list"}), 400
        return jsonify({"ok": _node().library.reorder(str(body.get("menu", "")), [str(i) for i in ids])})

    @app.route("/api/suggest", methods=["POST"])
    def api_suggest():
        """Ask the model for a menu name. Only a suggestion: nothing is saved."""
        node = _node()
        ident = str((request.get_json(silent=True) or {}).get("id", ""))
        item = next((n for n in node.library.tree.everything.walk() if n.id == ident), None)
        if item is None:
            return jsonify({"ok": False, "error": "That page is gone."}), 404
        text = item.text or "\n".join(f"{c.title}: {c.text[:150]}" for c in item.children[:10])
        try:
            reply = node.engine.chat([{"role": "user", "content": (
                "Write a menu label for this page. It must say what the page is about, using the page's own "
                f"words. 2 to 4 words, at most {LABEL_CHARS - 4} characters, no punctuation. "
                "Reply with the label only.\n\n" + text[:1500])}], 20)
        except LLMError as e:
            return jsonify({"ok": False, "error": f"The model can't suggest a name now: {e}"}), 503
        label = " ".join(reply.text.replace('"', "").split()).strip(" .")
        return jsonify({"ok": True, "label": label[:LABEL_CHARS]})

    @app.route("/api/text")
    def api_text():
        """The text a PDF is read as."""
        name = request.args.get("name", "")
        try:
            return jsonify({"ok": True, "text": _node().library.pdf_text(name)})
        except Exception as e:
            return jsonify({"ok": False, "error": str(e) or "Can't read that file."}), 404

    @app.route("/api/text", methods=["POST"])
    def api_text_save():
        """Save the owner's version of a PDF's text beside it, or drop it."""
        body = request.get_json(silent=True) or {}
        name, text = str(body.get("name", "")), body.get("text")
        if not name.lower().endswith(".pdf"):
            return jsonify({"ok": False, "error": "Only the text of a PDF is edited here."}), 400
        try:
            ok = _node().library.save_pdf_text(name, None if text is None else str(text))
        except OSError as e:
            return jsonify({"ok": False, "error": f"Can't save: {e}"}), 400
        return jsonify({"ok": ok})

    @app.route("/api/upload", methods=["POST"])
    def api_upload():
        """Add a document. An existing file is never replaced."""
        library = _node().library
        name = Path(request.args.get("name", "").replace("\\", "/")).name.strip()
        folder = request.args.get("folder", "").strip().strip("/")
        if not name or name.startswith((".", "_", "~")) or not name.lower().endswith(EXTENSIONS):
            return jsonify({"ok": False, "error": "Only .pdf, .md and .txt files can be loaded."}), 400
        if any(p.startswith((".", "_")) or not p for p in folder.split("/")) and folder:
            return jsonify({"ok": False, "error": "That topic name can't be used."}), 400
        target = (library.folder / folder / name).resolve()
        if not target.is_relative_to(library.folder.resolve()):
            return jsonify({"ok": False, "error": "That topic name can't be used."}), 400
        if (request.content_length or 0) > _MAX_UPLOAD:
            return jsonify({"ok": False, "error": "That file is too big."}), 413
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_name(f".{target.name}.part")
        try:
            with open(partial, "wb") as f:
                shutil.copyfileobj(request.stream, f)
            os.link(partial, target)      # fails if the name is taken
        except FileExistsError:
            return jsonify({"ok": False, "error": f"{name} is already there."}), 409
        except OSError as e:
            return jsonify({"ok": False, "error": f"Can't save: {e}"}), 500
        finally:
            partial.unlink(missing_ok=True)
        library.refresh()
        report = next((r for r in library.tree.reports if r.name == target.relative_to(
            library.folder.resolve()).as_posix()), None)
        return jsonify({"ok": True, "file": report.__dict__ if report else None})

    # ── Settings ──────────────────────────────────────────────────────────

    @app.route("/api/config", methods=["GET"])
    def api_config_get():
        try:
            with open(_state["config_path"], "r", encoding="utf-8") as f:
                raw = yaml.safe_load(f) or {}
            return jsonify({"ok": True, "config": raw if isinstance(raw, dict) else {}})
        except FileNotFoundError:
            return jsonify({"ok": True, "config": {}})
        except Exception as e:
            return jsonify({"ok": False, "error": str(e)}), 500

    @app.route("/api/config", methods=["POST"])
    def api_config_post():
        """Merge the form's values into config.yaml, validate, then save.

        Keys the form manages are replaced (or removed when cleared); every
        other key in the file — mesh_knowledge, meshcore, board filters — is
        kept. The previous file is saved as config.yaml.bak. Nothing is
        written unless the result passes the same validation as the daemon.
        """
        body = request.get_json(silent=True) or {}
        posted = body.get("config")
        if not isinstance(posted, dict):
            return jsonify({"ok": False, "error": "request needs a config object"}), 400
        managed = body.get("managed_keys")
        managed = {str(k) for k in managed} if isinstance(managed, list) else set(posted)
        posted = {str(k): v for k, v in posted.items() if not str(k).startswith("_")}
        if not str(posted.get("node_name", "")).strip():
            return jsonify({"ok": False, "error": "node_name is required"}), 400

        path = Path(_state["config_path"])
        current: dict = {}
        if path.exists():
            try:
                loaded = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
                current = loaded if isinstance(loaded, dict) else {}
            except yaml.YAMLError:
                current = {}  # unreadable: replaced, but kept in the .bak
        merged = {k: v for k, v in current.items() if k not in managed}
        merged.update(posted)
        text = yaml.safe_dump(
            merged, default_flow_style=False, allow_unicode=True, sort_keys=False, width=80,
        )

        # Validate a copy next to the real file, so relative paths resolve
        # exactly as they will for the daemon.
        check = path.with_name(f".{path.name}.gui-check")
        try:
            check.write_text(text, encoding="utf-8")
            new_cfg = read_config(str(check))
        except ConfigError as e:
            return jsonify({"ok": False, "error": str(e).replace(str(check), str(path))}), 400
        finally:
            try:
                check.unlink()
            except OSError:
                pass

        backup = None
        if path.exists():
            backup = path.with_name(path.name + ".bak")
            shutil.copy2(path, backup)
        if not write_atomic(str(path), text):
            return jsonify({"ok": False, "error": f"could not write {path}"}), 500
        new_cfg["_config_path"] = str(path.resolve())
        _state["cfg"] = new_cfg
        with _state["lock"]:
            _state["stop"].set()
            _state["stop"], _state["node"] = threading.Event(), None
        return jsonify({"ok": True, "backup": str(backup) if backup else None})

    # ── Try it ────────────────────────────────────────────────────────────

    @app.route("/api/simulate", methods=["POST"])
    def api_simulate():
        body = request.get_json(silent=True) or {}
        sender = str(body.get("sender", "!gui00000")).strip()[:20] or "!gui00000"
        text = str(body.get("text", "")).strip()[:_MAX_SIM_TEXT]
        if not text:
            return jsonify({"ok": False, "error": "empty message"}), 400
        try:
            router = _node().router
            started = time.monotonic()
            asking.set()
            try:
                replies = router.respond(sender, text)
            finally:
                asking.clear()
            took = time.monotonic() - started
            threading.Thread(target=router.prepare_next, daemon=True).start()
            return jsonify({"ok": True, "responses": replies, "seconds": round(took, 1)})
        except Exception as e:
            log.exception("simulate error")
            return jsonify({"ok": False, "error": str(e)}), 500

    # ── Board and log ─────────────────────────────────────────────────────

    @app.route("/api/board")
    def api_board():
        """The live board (read-only; the simulator's board is sandboxed)."""
        board_path = Path(_state["cfg"]["_cache_dir"]) / "board.json"
        if not board_path.exists():
            return jsonify({"ok": True, "posts": []})
        try:
            data = json.loads(board_path.read_text(encoding="utf-8"))
            posts = data.get("posts", []) if isinstance(data, dict) else []
            return jsonify({"ok": True, "posts": [p for p in posts if isinstance(p, dict)]})
        except Exception as e:
            return jsonify({"ok": False, "error": str(e)}), 500

    @app.route("/api/board/post", methods=["POST"])
    def api_board_post():
        """Post to the live board as the operator (same rules as !post)."""
        from del_fi.core.board import Board
        c = _state["cfg"]
        if not c.get("board_enabled"):
            return jsonify({"ok": False, "error": "The board is off (set board_enabled: true)."}), 400
        body = request.get_json(silent=True) or {}
        sender = str(body.get("sender") or "!gui00000").strip()[:20] or "!gui00000"
        text = str(body.get("text", ""))
        with _state["lock"]:
            board = _state.get("_live_board")
            if board is None or _state.get("_live_board_cfg") is not c:
                board = Board(c)
                _state["_live_board"], _state["_live_board_cfg"] = board, c
        return jsonify({"ok": True, "result": board.post(sender, text)})

    @app.route("/api/logs")
    def api_logs():
        try:
            n = min(max(int(request.args.get("lines", 100)), 10), 500)
        except ValueError:
            n = 100
        c = _state["cfg"]
        log_path = Path(c.get("log_file") or os.path.join(c.get("_config_dir", "."), "del_fi.log"))
        if not log_path.exists():
            return jsonify({"ok": True, "lines": [], "file": str(log_path)})
        try:
            text = log_path.read_text(encoding="utf-8", errors="replace")
            return jsonify({
                "ok": True,
                "lines": text.splitlines()[-n:],
                "file": str(log_path),
            })
        except Exception as e:
            return jsonify({"ok": False, "error": str(e)}), 500

    return app


def launch(cfg: dict, config_path: str, port: int = 5174, open_browser: bool = True):
    """Start the GUI server and optionally open the browser."""
    app = create_app(cfg, config_path, port=port)
    url = f"http://127.0.0.1:{port}"
    print(f"\n  ·· DEL-FI GUI ··  {url}\n  config: {config_path}\n  Ctrl+C to stop\n")
    log.info(f"GUI server at {url}")

    if open_browser:
        def _open():
            time.sleep(0.8)
            webbrowser.open(url)
        threading.Thread(target=_open, daemon=True).start()

    # Localhost-only; never bind to 0.0.0.0 (remote SSH users: use port forwarding)
    app.run(host="127.0.0.1", port=port, debug=False, use_reloader=False)
