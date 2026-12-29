"""Message dispatcher: the daemon's main loop.

Inbound (sender, text) pairs come from the mesh adapter's queue. Menus,
pages, commands and small talk are answered at once on this thread, also
while the model is busy. Questions join a queue served by one worker: one
answer at a time is all a small board can do.

Manners on the radio:

- There is no wait between questions. A follow-up seconds later is what a
  conversation is. Only a flood is slowed down.
- When an answer takes long, the visitor hears so once, with the pages
  that were already found.
- While nobody is waiting, the worker has the model read the page someone
  just opened, so their question is answered sooner.
"""

import logging
import math
import queue
import threading
import time
from collections.abc import Callable

from del_fi.core.formatter import byte_len

log = logging.getLogger("del_fi.core.dispatcher")

# Pause between consecutive messages to one person (reduces congestion).
AUTO_SEND_DELAY = 0.5
MAX_WAITING_PER_SENDER = 2
OOPS = "Something went wrong with that. Please try again."


class _Question:
    def __init__(self, sender: str, text: str, asked: float):
        self.sender, self.text, self.asked = sender, text, asked
        self.done = False
        self.timer: threading.Timer | None = None


class Dispatcher:
    """Routes inbound messages and runs the question worker."""

    def __init__(
        self,
        cfg: dict,
        router,
        send: Callable[[str, str], bool],
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.cfg = cfg
        self.router = router
        self._send = send
        self._clock = clock
        self._sleep = sleep

        self.refill: float = cfg.get("rate_limit_seconds", 10)
        self.burst: int = max(1, cfg.get("rate_limit_burst", 5))
        self.notice_after: float = cfg.get("notice_seconds", 8)
        self.queue_size: int = cfg.get("query_queue_size", 10)

        self.inbox: queue.Queue = queue.Queue()        # _Question, or None to wake the worker
        self._stop = threading.Event()
        self._worker: threading.Thread | None = None
        self._lock = threading.Lock()
        self._open: list[_Question] = []               # asked and not yet answered, in order
        self._tokens: dict[str, tuple[float, float]] = {}   # sender -> (tokens, as of)
        self._told: set[str] = set()                   # senders told to slow down

    # --- Lifecycle ---

    def start(self) -> None:
        if self._worker is None:
            self._worker = threading.Thread(target=self._worker_loop, name="question-worker", daemon=True)
            self._worker.start()

    def stop(self) -> None:
        """Ask the loops to exit. An answer in progress is abandoned."""
        self._stop.set()
        self.inbox.put(None)

    def run(self, inbox: queue.Queue) -> None:
        """Main loop: handle inbound messages until stop() is called."""
        while not self._stop.is_set():
            try:
                sender, text = inbox.get(timeout=0.5)
            except queue.Empty:
                continue
            self.handle(sender, text)

    @property
    def busy(self) -> bool:
        """Someone is waiting for an answer."""
        return bool(self._open)

    # --- Inbound messages ---

    def handle(self, sender: str, text: str) -> None:
        """Handle one inbound message. Never raises."""
        try:
            text = text.strip()
            reply = self.router.quick(sender, text)
            if reply is None:
                self._ask(sender, text)
            else:
                self._send_all(sender, reply)
                self.inbox.put(None)     # a page may have been opened: read ahead
        except Exception:
            log.exception(f"error handling a message from {sender}")
            self._safe_send(sender, OOPS)

    def _ask(self, sender: str, text: str) -> None:
        now = self._clock()
        with self._lock:
            mine = sum(1 for q in self._open if q.sender == sender)
            if mine >= MAX_WAITING_PER_SENDER:
                refusal = "Still working on your last question, one moment."
            elif len(self._open) >= self.queue_size:
                refusal = "Lots of questions right now. Please try again in a few minutes."
            else:
                wait = self._take_token(sender, now)
                refusal = f"That's a lot of questions! Try again in {math.ceil(wait)}s." if wait else ""
            if refusal:
                tell, _ = sender not in self._told, self._told.add(sender)
            else:
                self._told.discard(sender)
                question = _Question(sender, text, now)
                self._open.append(question)
        if refusal:
            log.info(f"turned away {sender}: {refusal}")
            if tell:                     # once, however many they send
                self._safe_send(sender, refusal)
            return
        if self.notice_after > 0:
            question.timer = threading.Timer(self.notice_after, self._notice, (question,))
            question.timer.daemon = True
            question.timer.start()
        self.inbox.put(question)

    def _take_token(self, sender: str, now: float) -> float:
        """Spend one of the sender's tokens. Returns seconds to wait if none is left."""
        if self.refill <= 0:
            return 0
        tokens, since = self._tokens.get(sender, (float(self.burst), now))
        tokens = min(self.burst, tokens + (now - since) / self.refill)
        if tokens < 1:
            self._tokens[sender] = (tokens, now)
            return max(1, (1 - tokens) * self.refill)
        self._tokens[sender] = (tokens - 1, now)
        if len(self._tokens) > 1000:     # forget people whose tokens are full again
            self._tokens = {k: v for k, v in self._tokens.items()
                            if v[0] + (now - v[1]) / self.refill < self.burst}
        return 0

    def _notice(self, question: _Question) -> None:
        with self._lock:
            if question.done or self._stop.is_set() or question not in self._open:
                return
            ahead = sum(1 for q in self._open[: self._open.index(question)] if q.sender != question.sender)
        try:
            self._safe_send(question.sender, self.router.notice(question.sender, ahead))
        except Exception:
            log.exception("could not send a notice")

    # --- Worker ---

    def _worker_loop(self) -> None:
        while not self._stop.is_set():
            question = self.inbox.get()
            if question is None:
                if not self.busy and not self._stop.is_set():
                    try:
                        self.router.prepare_next()
                    except Exception:
                        log.exception("reading ahead failed")
                continue
            started = self._clock()
            try:
                messages = self.router.answer(question.sender, question.text)
                self._finish(question)
                self._send_all(question.sender, messages,
                               f" ({self._clock() - question.asked:.1f}s after asking, "
                               f"{started - question.asked:.1f}s of it queued)")
            except Exception:
                log.exception(f"error answering {question.sender}")
                self._finish(question)
                self._safe_send(question.sender, OOPS)
            finally:
                self.inbox.task_done()

    def _finish(self, question: _Question) -> None:
        with self._lock:
            question.done = True
            if question in self._open:
                self._open.remove(question)
        if question.timer:
            question.timer.cancel()

    # --- Sending ---

    def _send_all(self, sender: str, messages: list[str], timing: str = "") -> None:
        if not messages:
            return
        for i, msg in enumerate(messages):
            if i:
                self._sleep(AUTO_SEND_DELAY)
            self._safe_send(sender, msg)
        log.info(f"  ✓ {len(messages)} message(s), {sum(map(byte_len, messages))}B → {sender}{timing}")

    def _safe_send(self, sender: str, text: str) -> None:
        try:
            self._send(sender, text)
        except Exception:
            log.exception(f"send to {sender} failed")
