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

from ..paths import log_dir

log = logging.getLogger(__name__)

_BEAT_MS = 1000
_CHECK_S = 2.0
HANG_SECONDS = 8.0
CRASH_LOG_NAME = "crash.log"
PENDING_CRASH_NAME = "crash_pending.log"
HANG_LOG_NAME = "hang.log"


def has_real_crash_content(text: str) -> bool:
    """True when text contains actual crash output, ignoring blank lines and legacy startup banners."""
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("===") and "başlatıldı" in line:
            continue
        return True
    return False


def write_hang_dump(directory: Path, stalled_seconds: float, stacks: str) -> Path:
    """Append a GUI-hang thread dump to ``hang.log`` (kept separate from ``crash.log``)."""
    directory.mkdir(parents=True, exist_ok=True)
    hang_file = directory / HANG_LOG_NAME
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    with hang_file.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(f"\n=== {stamp} — Arayüz {stalled_seconds:.0f} sn yanıt vermedi ===\n{stacks}\n")
    return hang_file


def thread_stacks() -> str:
    names = {t.ident: t.name for t in threading.enumerate()}
    parts = []
    for ident, frame in sys._current_frames().items():
        parts.append(f"--- {names.get(ident, ident)}\n" + "".join(traceback.format_stack(frame)))
    return "\n".join(parts)


class HangWatchdog(QObject):
    """The GUI thread stamps a heartbeat every second; a background thread logs every
    thread's stack once per stall when the stamp is older than ``threshold`` seconds."""

    def __init__(
        self,
        threshold: float = HANG_SECONDS,
        parent: QObject | None = None,
        log_directory: Path | None = None,
    ) -> None:
        super().__init__(parent)
        self.threshold = threshold
        self._log_dir = log_directory or log_dir()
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
            elapsed = time.monotonic() - beat
            if elapsed > self.threshold and reported != beat:
                reported = beat
                try:
                    hang_file = write_hang_dump(self._log_dir, elapsed, thread_stacks())
                    log.warning("Arayüz %.0f sn'dir yanıt vermiyor; ayrıntılar %s dosyasına yazıldı.", elapsed, hang_file.name)
                except OSError:
                    log.error("Arayüz %.0f sn'dir yanıt vermiyor (hang.log yazılamadı).", elapsed)

    def stop(self) -> None:
        self._stop.set()
        self._timer.stop()
        self._thread.join(_CHECK_S * 2)


def enable_crash_log(directory: Path) -> TextIO:
    """Native crashes (access violation, abort) write their Python stacks here.

    If a previous session left real crash content in ``crash.log``, it is preserved in
    ``crash_pending.log`` so startup telemetry can inspect it while the new session keeps
    an empty ``crash.log`` (no startup banner is written).
    """
    directory.mkdir(parents=True, exist_ok=True)
    crash_file = directory / CRASH_LOG_NAME
    pending_file = directory / PENDING_CRASH_NAME
    if crash_file.is_file():
        try:
            existing = crash_file.read_text(encoding="utf-8", errors="replace")
            if has_real_crash_content(existing):
                pending_file.write_text(existing, encoding="utf-8")
        except OSError:
            pass
    handle = crash_file.open("w", encoding="utf-8")
    faulthandler.enable(handle, all_threads=True)
    return handle


def disable_crash_log(handle: TextIO) -> None:
    """Disable faulthandler and remove ``crash.log`` on clean shutdown when no crash occurred."""
    faulthandler.disable()
    path = Path(handle.name) if isinstance(getattr(handle, "name", None), str) else None
    handle.close()
    if path is not None and path.is_file():
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
            if not has_real_crash_content(text):
                path.unlink(missing_ok=True)
        except OSError:
            pass
