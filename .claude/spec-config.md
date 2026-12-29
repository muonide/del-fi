# Settings

One YAML file, read by `del_fi/config.py`. `config.example.yaml` lists every
key with its default and a comment; `DEFAULTS` in the code is the authority.
This file has only what those two don't say.

## Finding and reading the file

- `--config PATH`, else `config.yaml` next to `main.py`, else
  `~/del-fi/config.yaml`.
- Only `node_name` is required.
- `load_config()` prints a readable error and exits. `read_config()` raises
  `ConfigError`, for the GUI.
- An unknown key is a warning with its name, not an error.
- Settings from v0.3 that no longer exist are warned about with the reason
  (`_RETIRED_KEYS`), and renamed ones are carried over (`_RENAMED_KEYS`:
  `ollama_timeout` to `model_timeout`, `ollama_keep_alive` to `keep_alive`).

## Paths

Relative paths are relative to the config file's folder. These are always
there and can't be set:

| Path | Holds |
|---|---|
| `menu.yaml` | the owner's names, order and hidden pages |
| `cache/` | text of PDFs, search vectors, board, sensor readings |
| `gossip/` | other nodes heard |
| `seen_senders.txt` | who has written before, for the greeting |

## Limits

- `max_response_bytes`: 80 to 256, and lowered to 220 with a warning on
  Meshtastic. 200 is also where the phone apps stop.
- `engine: auto` uses a LiteRT-LM server at `litert_host` if one answers,
  else Ollama. While no chat model is available it looks again every 30
  seconds, so the order in which services start doesn't matter.
- `model: auto` and `embedding_model: auto` ask `llm/hardware.py`. With
  LiteRT-LM, `auto` is whatever model was imported, and an Ollama name such
  as `gemma4:e2b` finds its LiteRT counterpart.
- `mesh_knowledge.gossip.announce_interval`: at least 15 minutes, because
  everyone on the channel shares the airtime.
- `mesh_knowledge.peers`: by hardware node ID. Names aren't authenticated.
