"""Leaves a trace when the window stops responding or the process dies natively: the
normal log only sees Python exceptions, so a hang or a crash inside Qt/PyMuPDF would
otherwise vanish without a word."""
from __future__ import annotations

import faulthandler
import logging
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import TextIO

from PyQt6.QtCore import QObject, QTimer

log = logging.getLogger(__name__)

_BEAT_MS = 1000
_CHECK_S = 2.0
HANG_SECONDS = 8.0


def thread_stacks() -> str:
    names = {t.ident: t.name for t in threading.enumerate()}
    parts = []
    for ident, frame in sys._current_frames().items():
        parts.append(f"--- {names.get(ident, ident)}\n" + "".join(traceback.format_stack(frame)))
    return "\n".join(parts)


class HangWatchdog(QObject):
    """The GUI thread stamps a heartbeat every second; a background thread logs every
    thread's stack once per stall when the stamp is older than ``threshold`` seconds."""

    def __init__(self, threshold: float = HANG_SECONDS, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.threshold = threshold
        self._beat = time.monotonic()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._stamp)
        self._timer.start(_BEAT_MS)
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._watch, name="hang-watchdog", daemon=True)
        self._thread.start()

    def _stamp(self) -> None:
        if time.monotonic() - self._beat > self.threshold:
            log.warning("Arayüz yeniden yanıt veriyor (%.0f sn donmuştu)", time.monotonic() - self._beat)
        self._beat = time.monotonic()

    def _watch(self) -> None:
        reported = 0.0
        while not self._stop.wait(_CHECK_S):
            beat = self._beat
            if time.monotonic() - beat > self.threshold and reported != beat:
                reported = beat
                log.error("Arayüz %.0f sn'dir yanıt vermiyor. İş parçacıkları:\n%s", time.monotonic() - beat, thread_stacks())

    def stop(self) -> None:
        self._stop.set()
        self._timer.stop()
        self._thread.join(_CHECK_S * 2)


def enable_crash_log(directory: Path) -> TextIO:
    """Native crashes (access violation, abort) write their Python stacks here. The file
    stays open for the life of the process, as faulthandler requires."""
    directory.mkdir(parents=True, exist_ok=True)
    handle = (directory / "crash.log").open("a", encoding="utf-8")
    handle.write(f"\n=== {time.strftime('%Y-%m-%d %H:%M:%S')} başlatıldı\n")
    handle.flush()
    faulthandler.enable(handle, all_threads=True)
    return handle


def disable_crash_log(handle: TextIO) -> None:
    faulthandler.disable()
    handle.close()
