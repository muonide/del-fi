"""Where each visitor is: the menu or page they last saw, and their talk."""

import threading
import time
from dataclasses import dataclass, field

from del_fi.core.ask import Talk

MAX_SESSIONS = 500


@dataclass
class Session:
    place: str = ""                  # node id of the open menu or page
    part: int = 0                    # which part of a page, or first line of a menu
    choices: list[str] = field(default_factory=list)  # node ids behind 1, 2, 3...
    view: str = "new"                # new, menu, page, answer or text
    rest: list[str] = field(default_factory=list)     # what "M" sends next
    talk: Talk | None = None
    last_question: str = ""
    used: float = 0.0


class Sessions:
    """Sessions by sender, forgotten after a while without messages."""

    def __init__(self, ttl: float, clock=time.monotonic):
        self.ttl = ttl
        self._clock = clock
        self._all: dict[str, Session] = {}
        self._lock = threading.Lock()

    def get(self, sender: str) -> Session:
        now = self._clock()
        with self._lock:
            session = self._all.pop(sender, None)
            if session is None or now - session.used > self.ttl:
                session = Session()
            session.used = now
            self._all[sender] = session          # newest last
            while len(self._all) > MAX_SESSIONS:
                del self._all[next(iter(self._all))]
            return session

    def forget(self, sender: str) -> None:
        with self._lock:
            self._all.pop(sender, None)

    def __len__(self) -> int:
        return len(self._all)
