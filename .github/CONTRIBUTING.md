# Contributing to Del-Fi

Thanks for your interest in contributing. Del-Fi is a community project for
community infrastructure — contributions of all kinds are welcome.

---

## Ways to contribute

- **Bug fixes** — see open issues labelled `bug`
- **New mesh adapter** — add support for a new radio protocol
- **Knowledge base templates** — improve `examples/` for new kinds of nodes
- **Documentation** — improve README, examples, or `.claude/` specs
- **Testing** — add test cases, especially for edge cases in the formatter
- **Hardware testing** — reports from real deployments on new hardware

---

## Development setup

```bash
git clone https://github.com/muonide/del-fi.git
cd del-fi
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# Run tests (no radio or model needed)
python -m unittest discover -s tests -t .

# Simulator mode (no radio hardware required)
python main.py --simulator
```

You do not need a physical radio or a running Ollama instance to run the tests.
The test suite mocks all external dependencies.

---

## Read this first

[`.claude/claude.md`](../.claude/claude.md) explains how the parts fit and the
rules that hold everywhere. The top of each module has its own explanation.

Changing how questions are answered? Play the scripted visits before and
after, with a real model: `python main.py --bench
examples/DAWN-CHORUS/conversations.yaml`.

---

## Adding a new mesh adapter

1. Create `del_fi/mesh/<protocol>_adapter.py`
2. Subclass `MeshAdapter` from `del_fi/mesh/base.py`
3. Implement: `connect()`, `send_dm(dest, text)`, `close()`
4. Implement `reconnect_loop()` so a dropped link recovers on its own, and
   `send_broadcast()` if the protocol can broadcast (gossip)
5. Register it in `del_fi/mesh/__init__.py` → `ADAPTERS` and in
   `SUPPORTED_PROTOCOLS` in `del_fi/config.py`
6. Add tests in `tests/test_mesh.py` covering: connect/reconnect, send_dm,
   dedup, and which broadcasts are forwarded. Rate limiting is the
   Dispatcher's job, not the adapter's. See `.claude/spec-mesh.md`.

---

## Adding a new command

1. Add an entry to `self._commands` in `Router.__init__` (`del_fi/core/router.py`)
2. Implement `_cmd_<name>(self, sender: str, arg: str) -> str`
3. Return plain text of any length; the router splits it
4. Add it to the README
5. Add tests in `tests/test_router.py`

---

## Code conventions

- Python 3.10+
- Type hints on all public methods
- Logging via `log = logging.getLogger(__name__)` — no `print()` in library code
- Max line length: 100 characters
- Tests use `unittest` (no pytest dependency). Plain `def test_...()`
  functions are fine: each test module ends with a `load_tests` hook
  (`tests/_support.py`) that collects them
- Imports: stdlib → third-party → local, with blank lines between groups

---

## Pull request checklist

- [ ] Tests pass: `python -m unittest discover -s tests -t .` (CI runs 3.10–3.13)
- [ ] New behaviour has test coverage
- [ ] No internet calls added (offline-first constraint)
- [ ] Every message still fits in `max_response_bytes`
- [ ] `config.yaml` is not committed (only `config.example.yaml`)
- [ ] Added/updated `config.example.yaml` if new config keys were introduced

---

## Reporting bugs

Use the **Bug Report** issue template. Include:
- Hardware (Raspberry Pi model, PC, etc.)
- OS and Python version
- Mesh adapter type (Meshtastic serial/TCP/BLE, simulator)
- The chat model, and Ollama or LiteRT-LM
- Full error output and relevant log lines

---

## Questions

Open a Discussion on GitHub rather than an issue for general questions.
