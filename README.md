```
 ██████   █████  ██             █████  ████
 ██   ██  ██     ██             ██      ██
 ██   ██  ████   ██    ════    ████    ██
 ██   ██  ██     ██             ██      ██
 ██████   █████  █████          ██     ████

          ██   █  █████  █████
          ███  █  ██       ██
          ██ █ █  ████     ██
          ██  ██  ██       ██
          ██   █  █████    ██

         a small library you can text
```

# Del-Fi

**A small library you can text, over LoRa radio.** Put PDFs and Markdown files in a folder, connect a $30 radio to a Raspberry Pi, and anyone on the mesh can browse them like an old BBS, or just ask a question. No internet, no cloud, no accounts.

```
YOU   hi
NODE  Hi, this is DAWN-CHORUS. Pick a number or ask me anything:
      1 Birding basics
      2 The Listening Station
      3 Forest songbirds
      ...
      M more
YOU   trails
NODE  TRAILS
      1 Creek Loop
      2 Cedar Trail
      3 Marsh Boardwalk
      4 Meadow Path
      5 Snag Overlook
      0 back
YOU   2
NODE  CEDAR TRAIL
      0.8 miles through the Cedar Forest, with roots and two footbridges; can
      be muddy October to May. Quietest trail on the preserve and the best for
      owls at dusk. No dogs.
      0 back
YOU   can I bring my dog?
NODE  No. Dogs are not allowed on the Cedar Trail.
      See: 1 Dogs, 2 Meadow Path
YOU   ok where can we go then?
NODE  The Meadow Path allows leashed dogs.
```

That is real output, with Gemma 4 E2B and the [example birding documents](examples/DAWN-CHORUS/). Menus and pages are your own words, so they arrive at once and can't be made up. Only the last two replies used the language model.

---

## What You Need

- **A Meshtastic radio** with current firmware. Any [supported one](https://meshtastic.org/docs/hardware/devices/) works; a Heltec V3 is about $20. The antenna and where you put it matter more than the radio.
- **A small computer.** Del-Fi looks at the board it runs on and picks what fits:

| Board | Menus, pages | Search | Questions answered by |
|---|---|---|---|
| Pi Zero, Pi 3, any 32-bit system | yes | by words, and by meaning from 2 GB up | quoting the best page |
| Pi 4 (2 GB and up), Pi 5 4GB | yes | by words and meaning | quoting the best page. A Pi 5 4GB can run Gemma 4 E2B with [LiteRT-LM](#faster-replies-with-litert-lm) |
| **Pi 5 8GB** and boards like it | yes | by words and meaning | Gemma 4 E2B |
| PC with 8 cores and 16 GB | yes | by words and meaning | Gemma 4 E4B |

Smaller chat models are not used by default, because they are confidently wrong too often. Gemma 3 1B told our test visitors they could bring a dog where dogs are banned. If you want one anyway, set `model: gemma3:1b`.

---

## Install

On a Raspberry Pi or other Linux computer, plug in the radio and run:

```bash
curl -fsSL https://raw.githubusercontent.com/muonide/del-fi/main/install.sh | bash
```

It asks for the node's name, downloads the models your board can carry (a few GB), and starts Del-Fi now and at every boot. Run it again to update; your settings and documents stay as they are. `install.sh --help` lists its options, such as `--no-models`.

Then try it without the radio:

```bash
cd ~/del-fi
venv/bin/python main.py --simulator
```

<details>
<summary>By hand, or on a Mac</summary>

```bash
git clone https://github.com/muonide/del-fi.git
cd del-fi
python3 -m venv venv                        # Python 3.10 or newer
venv/bin/pip install -r requirements.txt
cp config.example.yaml config.yaml          # set node_name and radio_port
# Install Ollama from https://ollama.com, then:
ollama pull embeddinggemma                  # search by meaning
ollama pull gemma4:e2b                      # answers
venv/bin/python main.py
```

Del-Fi looks for `config.yaml` next to `main.py`, then in `~/del-fi/`. `--config PATH` names another one.

</details>

---

## Load Your Documents

Put `.pdf`, `.md` or `.txt` files in the `knowledge/` folder. There's nothing to build; changes show up within half a minute.

```
knowledge/
  trails/                 a folder is a topic
    cedar-trail.md        a file is a subtopic
      ## Getting there    a heading is a page
  first-aid.pdf           a loose file is a topic of its own
```

To see what visitors will see, and fix it, open the page for owners:

```bash
venv/bin/python main.py --gui          # then http://localhost:5174
```

- **Library** shows every menu and page as the messages a visitor gets, with their size and time on air. Upload documents here, and rename, reorder or hide pages. Your files are never changed; what you change is kept in `menu.yaml`.
- **Try it** is a conversation with your node, without the radio.
- **Settings**, **Board** and **Log** are what they say.

The page only opens on the computer itself. For a Pi without a screen, run `ssh -L 5174:localhost:5174 pi@raspberrypi.local` on your laptop first. `main.py --check` prints the menus in the terminal instead.

### PDFs

A PDF becomes topics and pages by its bookmarks, or else by its larger and bolder lines. Columns are read in order, tables become lines of text, and running headers and page numbers are dropped. When it doesn't come out right:

- **Fix the text** in the Library edits what was read, and saves it beside the PDF as `name.pdf.md`. Delete that file to go back.
- **Pages marked "needs a name"** had no heading. Type one, or let the model suggest one. Suggestions are sometimes wrong, so nothing is saved until you press the button.
- **Scanned pages** are pictures without text. Run `ocrmypdf scan.pdf readable.pdf` on a computer and load the result.

[Writing documents that work well](examples/GUIDE.md) has tips and templates. There are complete examples for a [bird preserve](examples/DAWN-CHORUS/), a [neighborhood](examples/NEIGHBORHOOD/), a [mountain station](examples/RIDGELINE/) and a [fantasy game](examples/knowledge-dungeon/).

---

## Using It

Send the node a direct message from any Meshtastic app.

| Send | To |
|---|---|
| a number | open that line |
| `0` | go back |
| `M` | get the rest of a page or menu |
| a topic's name, like `trails` | jump straight there |
| anything else | ask a question, about the open page or anything in the library |
| `?` | see a short help |

Follow-ups work: "how long is it?" is about what you were just reading. If the pages don't have the answer, the node says so.

More commands: `menu`, `!status`, `!retry` (ask again), `!forget` (start over), `!ping`, `!data` (sensor readings), `!board`, `!post`, `!unpost` (message board), `!peers` (other nodes heard).

---

## Settings

Only `node_name` is required. [`config.example.yaml`](config.example.yaml) lists everything; these are the ones you may want:

```yaml
node_name: "DAWN-CHORUS"
radio_port: /dev/ttyUSB0        # or host[:port], with radio_connection: tcp
personality: "You are the friendly naturalist of Salmonberry Creek Preserve."
fallback_message: ""            # what to say when nothing here matches a question
model: auto                     # or an Ollama model name, or none
max_response_bytes: 200         # at most 220 on Meshtastic
```

Coming from v0.3? Your config still works. Settings that no longer exist are named in the log and ignored. You can delete the `wiki/` and `vectorstore/` folders.

---

## Speed

On a small board, reading takes longer than writing, so Del-Fi avoids reading:

- Menus, pages, commands and small talk don't use the model.
- When someone opens a page, the model reads it right away, while they are reading it too. Their question then needs only a few seconds.
- A conversation is continued, never sent again from the start.
- Answers are one or two sentences, and a repeated question is answered from memory.
- If an answer takes more than 8 seconds, the visitor is told, with the pages already found.

Radio time counts too: a full 200-byte message is about 2 seconds on air per hop with Meshtastic's LongFast setting.

`main.py --bench` measures your board. With a script of visits it also checks the answers, which is how to compare models:

```bash
venv/bin/python main.py --bench examples/DAWN-CHORUS/conversations.yaml --model qwen3.5:2b
```

(Run it on a node that has the DAWN-CHORUS documents, or write a script for your own.)

### Faster replies with LiteRT-LM

[LiteRT-LM](https://github.com/google-ai-edge/LiteRT-LM) is Google's engine for small devices. On a Pi 5 8GB, Gemma 4 E2B is [reported](https://www.raspberrypi.com/news/mastering-edge-ai-on-raspberry-pi-with-litert-and-gemma) to read 99 and write 9 tokens a second with it, faster than Ollama, and to fit in the 4GB model. To use it:

```bash
./install.sh --fast
```

Del-Fi uses a LiteRT-LM server when it finds one running on this computer, and Ollama otherwise. **This path has been tested with LiteRT-LM's own server code but not yet with the real model or on a Pi.** `engine: ollama` turns it off.

Any server with an OpenAI-style API, such as llama.cpp's, works with `engine: openai` and `litert_host: http://that-computer:8080`.

---

## Sensors, Board and Other Nodes

These are optional.

**Live readings.** Have a script write readings to `cache/sensor_feed.json` ([example](examples/sensor_feed.example.json)). "What's the temperature?" is then answered from the feed, with the reading's age, and never by the model. [`birdnet_feed.py`](examples/DAWN-CHORUS/birdnet_feed.py) does this for a BirdNET-Pi listening station.

**Message board.** With `board_enabled: true`, visitors can `!post` short messages and read them with `!board`.

**Other Del-Fi nodes.** With gossip on, nodes announce their topics to each other every few hours, and point people to one another: "Try MARINA-ORACLE (!a1b2c3d4)". Nothing else is shared.

```yaml
mesh_knowledge:
  gossip:
    enabled: true
```

---

## When Something Is Wrong

`journalctl -u delfi -f` shows what the node is doing. Without the service, it's on the screen, and in simulator mode in `del_fi.log`.

- **The radio isn't found.** Check `ls /dev/ttyUSB* /dev/ttyACM*`, and set `radio_port`. If it says permission denied, log out and in again after installing. A radio that is unplugged and comes back is found again.
- **"chat: off".** The line says why, often with the command to run. Menus, pages and quotes work meanwhile, and the model is picked up when it comes back.
- **A document is missing.** `main.py --check` lists files that couldn't be read and why.
- **Did my reply arrive?** The log says `✓ delivered`, or `✗ not delivered` with the radio's reason.
- **The Pi gets hot.** Use a heatsink and fan. The active cooler makes a big difference.

Each answer's log line shows where the time went: `answered in 4.1s: read 52 of 410 tokens at 98/s, wrote 24 at 9/s`.

---

## For Developers

```
main.py                Entry point: daemon, --simulator, --check, --bench, --gui
del_fi/
  node.py              Puts the parts together
  config.py            Settings
  bench.py             Scripted visits: timing and expected answers
  library/             Documents to menus and pages; search
  llm/                 Ollama, LiteRT-LM and OpenAI-style servers; board presets
  core/
    dispatcher.py      Main loop, question queue, radio manners
    router.py          What a message means and what goes back
    screens.py         Menus and pages as messages
    ask.py             Questions for the model
    facts, board, peers, session, text, formatter, fsutil
  mesh/                Radios: Meshtastic, simulator, MeshCore (a stub)
  gui/                 The page for owners
tests/                 No radio or model needed
```

```bash
python -m unittest discover -s tests -t .
```

[`.claude/claude.md`](.claude/claude.md) explains the design, and [CONTRIBUTING](.github/CONTRIBUTING.md) how to help. Four rules: don't crash, be honest, fit in one message, be readable.

**Later, maybe:** private messages between visitors, live sensor pages in the menu, a list of other nodes to browse, and answers shared between trusted nodes.

## License

GPL-3.0, matching the Meshtastic ecosystem. PDFs are read with PyMuPDF, which is AGPL-3.0.
