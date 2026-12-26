"""The one thread that owns the open book in the web interface. The page, the background jobs
and the timers only leave calls here; they run one by one, in order."""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Callable

log = logging.getLogger(__name__)

TICK_S = 1.0


class Loop:
    def __init__(self, on_tick: Callable[[], None], on_error: Callable[[Exception], None]) -> None:
        self._on_tick = on_tick
        self._on_error = on_error
        self._calls: queue.SimpleQueue[tuple[Callable[..., object], tuple[object, ...]] | None] = queue.SimpleQueue()
        self._thread = threading.Thread(target=self._run, name="arayüz", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def post(self, function: Callable[..., object], *args: object) -> None:
        self._calls.put((function, args))

    def stop(self, timeout_s: float = 2.0) -> None:
        self._calls.put(None)
        self._thread.join(timeout_s)

    def _run(self) -> None:
        next_tick = time.monotonic()
        while True:
            now = time.monotonic()
            if now >= next_tick:
                next_tick = now + TICK_S
                self._call(self._on_tick)
            try:
                call = self._calls.get(timeout=max(0.0, next_tick - time.monotonic()))
            except queue.Empty:
                continue
            if call is None:
                return
            function, args = call
            self._call(function, *args)

    def _call(self, function: Callable[..., object], *args: object) -> None:
        try:
            function(*args)
        except Exception as exc:
            log.exception("Arayüz işlemi başarısız")
            if function != self._on_tick:  # a broken tick would ask the user every second
                self._on_error(exc)
