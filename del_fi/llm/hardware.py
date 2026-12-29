"""What board is this, and which model can it carry?

The numbers behind the choices (writing speed in tokens per second; an
answer is 20-30 tokens):

  Pi 5 8GB   Gemma 4 E2B   9 with LiteRT-LM, 4-7 with llama.cpp/Ollama
  Pi 5 4GB   Gemma 4 E2B   8 with LiteRT-LM (1.6 GB); too big for Ollama
  Pi 5       Gemma 3 1B    9 with llama.cpp
  Pi 4       Gemma 3 1B    4 with llama.cpp

Published figures: raspberrypi.com, raspberry.tips and arXiv 2605.03111.

Gemma 3 1B is not a default anywhere. On the scripted visits in
examples/DAWN-CHORUS it got a quarter of the replies wrong and sounded sure
of them ("Yes, you can bring your dog" on a trail that bans dogs). Quoting
the best page is instant and never makes anything up.
"""

import os
import platform
import re
from dataclasses import dataclass
from pathlib import Path

CHAT_MIN_GB = 3.4          # below this no chat model leaves room for the rest
SEARCH_MIN_GB = 1.7        # the 300M search model takes about 0.6 GB
E2B_OLLAMA_GB = 7.0        # 4.4 GB at its peak in Ollama


@dataclass(frozen=True)
class Board:
    name: str
    ram_gb: float
    cores: int
    arch: str

    @property
    def pi(self) -> int:
        """Raspberry Pi generation, 0 for other computers."""
        m = re.search(r"Raspberry Pi (?:Compute Module )?(\d)", self.name)
        if m:
            return int(m[1])
        return 1 if "Raspberry Pi" in self.name else 0

    def __str__(self) -> str:
        return f"{self.name}, {self.ram_gb:.0f} GB"


@dataclass(frozen=True)
class Choice:
    model: str          # Ollama model name, "" for no chat model
    embedding: str      # Ollama model name, "" for word search only
    reason: str


def detect_board() -> Board:
    name = ""
    for source in ("/proc/device-tree/model", "/sys/firmware/devicetree/base/model",
                   "/sys/class/dmi/id/product_name"):
        try:
            name = Path(source).read_text(errors="ignore").strip("\0 \n")
        except OSError:
            continue
        if name:
            break
    return Board(name or f"{platform.system()} computer", _ram_gb(), os.cpu_count() or 1,
                 platform.machine().lower())


def _ram_gb() -> float:
    try:
        text = Path("/proc/meminfo").read_text()
        return int(re.search(r"MemTotal:\s+(\d+)", text)[1]) / 1048576
    except (OSError, TypeError):
        pass
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30
    except (ValueError, OSError, AttributeError):
        return 4.0  # unknown (Windows): assume a small machine


def choose_model(board: Board) -> Choice:
    """The preset for a board, assuming Ollama runs the model."""
    embedding = "embeddinggemma" if board.ram_gb >= SEARCH_MIN_GB else ""
    ram = f"{board.ram_gb:.0f} GB"
    if board.arch in ("armv6l", "armv7l", "i686", "i386"):
        return Choice("", "", "This system is 32-bit, which no model server supports. "
                              "Menus, pages and word search work.")
    if board.ram_gb < CHAT_MIN_GB:
        return Choice("", embedding, f"With {ram} of memory there's no room for a chat model. "
                                     "Menus, pages and search work.")
    if 0 < board.pi < 4:
        return Choice("", embedding, "This board is too slow for a chat model. "
                                     "Menus, pages and search work.")
    if board.pi == 4:
        return Choice("", embedding, "This board writes too slowly for a model that answers well, so "
                                     "questions are answered by quoting the best page. "
                                     "'model: gemma3:1b' turns on chat, with more mistakes.")
    if board.ram_gb < E2B_OLLAMA_GB:
        return Choice("", embedding, f"{ram} is too little for Gemma 4 E2B in Ollama, so questions are "
                                     "answered by quoting the best page. LiteRT-LM fits it: see the README.")
    if not board.pi and board.ram_gb >= 15 and board.cores >= 8 and "arm" not in board.arch:
        return Choice("gemma4:e4b", embedding, f"Gemma 4 E4B suits {ram} and {board.cores} cores.")
    return Choice("gemma4:e2b", embedding, f"Gemma 4 E2B suits a board with {ram}.")
