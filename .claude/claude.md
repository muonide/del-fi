# Del-Fi: how it works and why

Read this first. The docstring at the top of each module has the detail;
this file has what spans them. Other files here: `spec-config.md` (every
setting), `spec-mesh.md` (radios), `spec-board-facts.md` (message board
and sensor feed), `brand.md` (look and voice).

## What it is

A library people can text. The owner puts PDFs and Markdown in a folder.
Visitors on a Meshtastic network read them as numbered menus and pages, and
can type a question at any point. It runs on a Raspberry Pi with no
internet.

It is a BBS first and a chat bot second. Reading works without any model,
so it works on every board and can't make anything up. The model has the
smaller job of answering one question about pages it is shown.

## Rules that hold everywhere

1. **Don't crash.** Every error is caught and logged, and the visitor gets a
   reply. A missing radio, model or document never stops the rest.
2. **Be honest.** Answers come from the pages. If they don't say, the node
   says it doesn't have that. A peer's answer is labelled.
3. **Fit in one message.** 200 bytes by default, never over 220 on
   Meshtastic: a direct message holds 239 bytes and encryption takes 12.
   Count bytes, not letters (`formatter.byte_len`).
4. **Stay offline.** Nothing calls the internet while running. Model servers
   are on this machine or the LAN.
5. **Never change the owner's documents.** What they arrange goes in
   `menu.yaml`; corrected PDF text goes in `name.pdf.md`.
6. **Respect the channel.** A full message is about two seconds of
   everybody's airtime per hop.

## How a message travels

```
radio ─ mesh adapter ─ inbox ─ Dispatcher.handle ─ Router.quick ──► reply at once
                                      │ (None: it's a question)
                                      ▼
                               question queue ─ worker ─ Router.answer ──► reply
                                      └ idle ─ Router.prepare_next (reads ahead)
```

- `Router.quick()` handles everything that needs no model: numbers, `0`,
  `M`, names, commands, small talk, sensor readings. It returns `None` for a
  question. It runs on the main thread, also while the model is busy.
- `Router.answer()` runs on the only worker. One answer at a time is all a
  small board can do. The router's lock is never held while the model works.
- Everything a visitor is in the middle of is a `Session`: the open place,
  what the numbers mean now, what `M` sends next, and the `Talk` with the
  model. Sessions live in memory for an hour.
- The library is an immutable `Tree`. A change on disk makes a new one;
  readers keep the one they had.

## The library

Folder = topic, file = subtopic, heading = page. Every node has either
children (a menu) or text (a page), never both; `library._tidy` sees to
that. Menus with one line are skipped. Node ids look like
`trails/cedar.md#getting-there` and are what `menu.yaml` refers to, so
changing how they are made breaks owners' arrangements.

`pdf.py` turns a PDF into Markdown and the rest of the code doesn't know the
difference. Bump `EXTRACTOR_VERSION` when its output changes.

**PyMuPDF stays below version 2.** 2.x pulls in onnxruntime, about 200 MB,
which this doesn't use.

## Search

`search.py` scores pages by shared words (BM25 on stems, 0.4) and, when a
search model is there, by likeness of meaning (0.6). On 12 test questions
the right page was in the top three 12 times with both, 9 times with words
alone. What was talked about before is mixed in: a lot for "how long is
it?", a little for a question that names its own subject.

## The model

- **It always sees the open page,** plus up to two that search found.
- **A conversation only grows.** Ollama and LiteRT-LM both skip what they
  have read before, but only if the earlier messages come back unchanged,
  the model's own words included. So `Talk.messages` is append-only: never
  edit, trim or reorder it. After four turns a new `Talk` starts from the
  page and the last exchange. Break this and every reply gets slower without
  any test of the wording noticing; `tests/_support.FakeEngine` and
  `test_router` check it.
- **Pages are read ahead.** Opening a page sends it to the model with
  "Reply with OK". The question that follows costs 40 to 150 tokens of
  reading instead of 350.
- **LiteRT-LM must not be hung up on.** It forgets the conversation when the
  client disconnects, so `hangs_up` is false for it.
- **Prompts are short,** and rules that matter for some questions only are
  added to those questions (see the Yes/No hint in `ask.py`). A small model
  applies every rule it is given to everything.
- **Test prompt changes with `--bench`.** One run varies by a message or
  two, so look at which ones fail and run it twice.

### Which model

`hardware.py` picks by board. On the 28 checked messages in
`examples/DAWN-CHORUS/conversations.yaml`: Gemma 4 E2B 26 to 27 right,
Qwen3.5 2B 24, Gemma 3 1B 21, and quoting the best page with no model 22. The
1B's mistakes sounded certain and a quote can't be made up, so boards
that can't carry E2B quote the best page instead.

## Working on it

- Python 3.10+, standard library where it will do. Dependencies: pyyaml,
  and optionally meshtastic, pymupdf and flask. Everything must import and
  the tests must pass with only pyyaml.
- Threads, not asyncio. `core/` never imports `mesh/`.
- `log = logging.getLogger("del_fi...")`, no `print()` outside `main.py`,
  `bench.py` and the simulator.
- Write files with `fsutil.write_atomic`: Pis lose power.
- Tests use `unittest`; `tests/_support.py` has a small node, a fake model
  and example documents. No radio, model or internet.

```bash
python -m unittest discover -s tests -t .
python main.py --bench examples/DAWN-CHORUS/conversations.yaml   # needs a model
```

### Adding a command

Add it to `self._commands` in `Router.__init__` with a method that takes
`(sender, argument)` and returns plain text of any length. Mention it in the
README, and in `_help` only if visitors need it. Ask first whether a menu
entry would do.

### Adding a radio

See `spec-mesh.md`.

## Not built

Answers shared between trusted nodes (`PeerCache` can store them, nothing
fills it), MeshCore (a stub), private mail, live sensor pages in the menu,
and a browsable list of other nodes.
