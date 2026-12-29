#!/usr/bin/env bash
# Set up Del-Fi on a Raspberry Pi or another Linux computer.
#
#   curl -fsSL https://raw.githubusercontent.com/muonide/del-fi/main/install.sh | bash
#
# or, from a copy you already have:  ./install.sh
#
# Safe to run again: it updates the program and never touches your
# config.yaml, menu.yaml or documents.
#
#   --fast          use LiteRT-LM for the chat model instead of Ollama
#                   (quicker on a Pi 5, but newer and less tried)
#   --no-models     menus, pages and word search only; no downloads
#   --no-service    don't start Del-Fi when the computer starts
#   --example       load the example birding documents
#   --dir PATH      where to install (default: ~/del-fi)
#   --branch NAME   which version to get (default: main)

set -euo pipefail

main() {
  REPO=https://github.com/muonide/del-fi.git
  DIR="$HOME/del-fi" BRANCH=main FAST='' MODELS=1 SERVICE=1 EXAMPLE=''
  # Run from inside a copy: set up that copy.
  local here
  here="$(cd "$(dirname "${BASH_SOURCE[0]:-.}")" 2>/dev/null && pwd || true)"
  if [ -n "$here" ] && [ -f "$here/main.py" ] && [ -d "$here/del_fi" ]; then DIR="$here"; fi

  while [ $# -gt 0 ]; do
    case "$1" in
      --fast) FAST=1 ;;
      --no-models) MODELS='' ;;
      --no-service) SERVICE='' ;;
      --example) EXAMPLE=1 ;;
      --dir) DIR="${2:?--dir needs a path}"; shift ;;
      --branch) BRANCH="${2:?--branch needs a name}"; shift ;;
      -h|--help) usage; exit 0 ;;
      *) die "I don't know $1. Try --help." ;;
    esac
    shift
  done

  [ "$(id -u)" != 0 ] || die "Run this as your normal user, not as root. It asks for sudo when it needs it."
  [ "$(uname -s)" = Linux ] || die "This script is for Linux. On other systems, follow 'By hand' in the README."
  case "$(uname -m)" in
    aarch64|arm64|x86_64) ;;
    *) [ -z "$MODELS" ] || say "This system is 32-bit, so no model can run. Setting up menus, pages and word search."
       MODELS='' ;;
  esac

  get_program
  make_venv
  make_config
  [ -z "$MODELS" ] || get_models
  radio_access
  [ -z "$SERVICE" ] || make_service
  finish
}

say()   { printf '\n\033[1;32m==>\033[0m %s\n' "$*"; }
warn()  { printf '\033[1;33m  !\033[0m %s\n' "$*"; }
die()   { printf '\033[1;31mStopped:\033[0m %s\n' "$*" >&2; exit 1; }
have()  { command -v "$1" >/dev/null 2>&1; }
usage() { cat <<'HELP'
Usage: install.sh [--fast] [--no-models] [--no-service] [--example] [--dir PATH] [--branch NAME]

  --fast          use LiteRT-LM for the chat model instead of Ollama
  --no-models     menus, pages and word search only; no downloads
  --no-service    don't start Del-Fi when the computer starts
  --example       load the example birding documents
  --dir PATH      where to install (default: ~/del-fi, or this copy)
  --branch NAME   which version to get (default: main)
HELP
}

# Questions go to the person even when the script itself comes from a pipe.
ask() {   # ask "Question" default
  local answer=''
  if { true </dev/tty; } 2>/dev/null; then
    read -r -p "$1 [$2] " answer </dev/tty || true
  fi
  printf '%s' "${answer:-$2}"
}

apt_get() {
  have apt-get || die "Please install these with your package manager, then run this again: $*"
  say "Installing $*"
  sudo apt-get update -qq
  sudo apt-get install -y -qq "$@"
}

get_program() {
  if [ -f "$DIR/main.py" ]; then
    if [ -d "$DIR/.git" ] && have git && [ -z "$(git -C "$DIR" status --porcelain --untracked-files=no)" ]; then
      say "Updating the program in $DIR"
      git -C "$DIR" pull --ff-only --quiet || warn "Couldn't update; carrying on with this version."
    else
      say "Using the program in $DIR"
    fi
    return
  fi
  have git || apt_get git
  say "Downloading Del-Fi to $DIR"
  if [ -e "$DIR" ] && [ -n "$(ls -A "$DIR")" ]; then
    # An older setup kept config.yaml and knowledge/ here, beside the program.
    git -C "$DIR" rev-parse --git-dir >/dev/null 2>&1 && die "$DIR is another git repository. Use --dir."
    git clone --quiet --no-checkout --branch "$BRANCH" "$REPO" "$DIR/.clone"
    mv "$DIR/.clone/.git" "$DIR/.git"
    rmdir "$DIR/.clone"
    git -C "$DIR" checkout --quiet || die "Files in $DIR are in the way. Use --dir for another place."
  else
    git clone --quiet --branch "$BRANCH" "$REPO" "$DIR"
  fi
}

make_venv() {
  have python3 || apt_get python3 python3-venv
  python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' \
    || die "Del-Fi needs Python 3.10 or newer; this is $(python3 -V)."
  if [ ! -x "$DIR/venv/bin/python" ]; then
    python3 -c 'import ensurepip' 2>/dev/null || apt_get python3-venv
    python3 -m venv "$DIR/venv"
  fi
  say "Installing Python packages"
  local pip=("$DIR/venv/bin/python" -m pip install --quiet --disable-pip-version-check)
  if ! "${pip[@]}" -r "$DIR/requirements.txt"; then
    # PyMuPDF has no ready-made package for some boards; the rest still works.
    warn "Not everything installed. Trying again without PDF support."
    grep -vi '^pymupdf' "$DIR/requirements.txt" | "${pip[@]}" -r /dev/stdin
    warn "PDF files can't be read on this board. Markdown files can."
  fi
}

find_radio() {
  local port
  for port in /dev/serial/by-id/* /dev/ttyUSB* /dev/ttyACM*; do
    if [ -e "$port" ]; then printf '%s' "$port"; return; fi
  done
}

make_config() {
  mkdir -p "$DIR/knowledge"
  if [ -f "$DIR/config.yaml" ]; then
    say "Keeping your config.yaml"
  else
    local name port
    say "A few questions"
    name="$(ask "What should the node be called?" "$(hostname | tr '[:lower:]' '[:upper:]')")"
    name="$(printf '%s' "$name" | tr -d '"\\' | cut -c1-30)"
    port="$(find_radio)"
    if [ -n "$port" ]; then
      echo "Found a radio at $port"
    else
      warn "No radio is plugged in. Set radio_port in config.yaml when there is one."
      port=/dev/ttyUSB0
    fi
    cat >"$DIR/config.yaml" <<YAML
# Everything else has a sensible default. See config.example.yaml.
node_name: "$name"
radio_port: "$port"
YAML
  fi
  if [ -z "$(ls "$DIR/knowledge")" ]; then
    if [ -z "$EXAMPLE" ] && [ "$(ask "Load the example birding documents, to try it out? (y/n)" y)" = y ]; then
      EXAMPLE=1
    fi
    [ -z "$EXAMPLE" ] || cp "$DIR"/examples/DAWN-CHORUS/knowledge/*.md "$DIR/knowledge/"
  fi
}

# What suits this board, from the same table the program uses.
preset() {
  (cd "$DIR" && venv/bin/python - "$1" <<'PY'
import sys
from del_fi.llm.hardware import choose_model, detect_board
board = detect_board()
print(board if sys.argv[1] == "board" else getattr(choose_model(board), sys.argv[1]))
PY
  )
}

get_models() {
  local chat search
  chat="$(preset model)" search="$(preset embedding)"
  say "This is a $(preset board)"
  preset reason
  if [ -n "$FAST" ]; then
    if get_litert; then chat=''; else warn "Going on with Ollama."; fi
  fi
  [ -n "$chat$search" ] || return 0
  if ! have ollama; then
    say "Installing Ollama, which runs the models (from ollama.com)"
    curl -fsSL https://ollama.com/install.sh | sh
  fi
  for _ in 1 2 3 4 5 6 7 8 9 10; do
    ollama list >/dev/null 2>&1 && break
    sleep 1
  done
  local model
  for model in $search $chat; do
    say "Downloading $model (this can take a while)"
    ollama pull "$model" || warn "That didn't work. Later, run: ollama pull $model"
  done
}

get_litert() {
  local python='' p
  for p in python3 python3.14 python3.13 python3.12 python3.11; do
    if have "$p" && "$p" -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then python="$p"; break; fi
  done
  [ -n "$python" ] || { warn "LiteRT-LM needs Python 3.11 or newer."; return 1; }
  have systemctl || { warn "LiteRT-LM is set up as a service, which needs systemd."; return 1; }
  say "Installing LiteRT-LM and Gemma 4 E2B (a download of a few GB)"
  "$python" -m venv "$DIR/litert" || return 1
  "$DIR/litert/bin/python" -m pip install --quiet --disable-pip-version-check litert-lm || return 1
  "$DIR/litert/bin/litert-lm" import --from-huggingface-repo \
    litert-community/gemma-4-E2B-it-litert-lm gemma-4-E2B-it.litertlm || return 1
  unit litert-lm "LiteRT-LM model server" "$DIR/litert/bin/litert-lm serve" "network.target"
}

radio_access() {
  getent group dialout >/dev/null || return 0
  if ! id -nG "$USER" | tr ' ' '\n' | grep -qx dialout; then
    say "Letting $USER use the radio's USB port"
    sudo usermod -aG dialout "$USER"
  fi
}

unit() {   # unit name description command after
  sudo tee "/etc/systemd/system/$1.service" >/dev/null <<UNIT
[Unit]
Description=$2
After=$4

[Service]
User=$USER
WorkingDirectory=$DIR
ExecStart=$3
Restart=on-failure
RestartSec=10

[Install]
WantedBy=multi-user.target
UNIT
  sudo systemctl daemon-reload
  sudo systemctl enable --quiet "$1"
  sudo systemctl restart "$1"
}

make_service() {
  if ! have systemctl; then SERVICE=''; warn "No systemd here, so Del-Fi won't start by itself."; return; fi
  say "Starting Del-Fi, now and whenever this computer starts"
  unit delfi "Del-Fi, a library you can text" "$DIR/venv/bin/python main.py --config $DIR/config.yaml" \
    "network.target ollama.service litert-lm.service"
}

finish() {
  say "Done. Your menus:"
  (cd "$DIR" && venv/bin/python main.py --config config.yaml --check) || true
  cat <<TEXT

  Try it without a radio:     cd $DIR && venv/bin/python main.py --simulator
  Load and arrange documents: cd $DIR && venv/bin/python main.py --gui
  Your documents go in:       $DIR/knowledge
TEXT
  [ -z "$SERVICE" ] || echo "  See what it's doing:        journalctl -u delfi -f"
}

main "$@"
