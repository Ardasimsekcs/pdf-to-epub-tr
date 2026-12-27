"""What every screen of the web interface shares: showing the state, questions, notices, file
dialogs, the one heavy job at a time and closing. It knows the window only through
``Window``, so it runs in tests without one.

Everything here runs in the loop's thread, except ``Api`` and ``may_close_now``."""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Protocol

from ..jobs import Job, SaveWorker
from ..settings import AppSettings
from .loop import Loop

log = logging.getLogger(__name__)

CLOSE_WAIT_S = 30.0
"""A stopped scan first finishes and saves the pages in hand; the window waits for that."""

Then = Callable[[str], None]


class Window(Protocol):
    def run_js(self, script: str) -> Any: ...

    def pick_file(self, directory: str, file_type: str) -> str | None:
        """Blocks until the user has chosen; never call it from the loop."""

    def pick_target(self, directory: str, name: str, file_type: str) -> str | None:
        """Where to save; asks before an existing file is replaced. Blocks too."""

    def set_title(self, title: str) -> None: ...

    def close(self) -> None: ...


class Shell:
    def __init__(self, settings: AppSettings, window: Window, on_tick: Callable[[], None] = lambda: None) -> None:
        self.settings = settings
        self.window = window
        self.loop = Loop(self._tick, self._unexpected)
        self._on_tick = on_tick
        self.job: Job | None = None
        self.dirty = False
        self.closing = False
        self._gone = False
        self._background: set[Job] = set()
        self._after: list[Callable[[], None]] = []
        self._questions: dict[int, Then] = {}
        self._last_question = 0

    # --- to the page

    def send(self, function: str, *args: object) -> None:
        if not self._gone:
            self.window.run_js(f"ui.{function}({', '.join(json.dumps(a) for a in args)})")

    def state(self) -> dict[str, object]:
        return {"screen": "start"}

    def refresh(self) -> None:
        """The page keeps nothing of its own: it is always given the whole state."""
        self.send("show", self.state())

    def notice(self, text: str) -> None:
        self.send("notice", text)

    def ask(self, title: str, text: str, choices: Sequence[tuple[str, str]], then: Then, *, cancel: str, primary: str = "") -> None:
        """``choices`` are (key, label) pairs. ``Esc`` answers ``cancel``, which also has the
        focus at first unless a choice is ``primary``, so ``Enter`` never does harm."""
        self._last_question += 1
        self._questions[self._last_question] = then
        self.send(
            "ask",
            {
                "id": self._last_question,
                "title": title,
                "text": text,
                "choices": [{"key": k, "label": label} for k, label in choices],
                "cancel": cancel,
                "primary": primary,
            },
        )

    def answered(self, question: int, key: str) -> None:
        then = self._questions.pop(question, None)
        if then is not None:
            then(key)

    @property
    def asking(self) -> bool:
        return bool(self._questions)

    def error(self, text: str, title: str = "Hata") -> None:
        self.ask(title, text, [("ok", "Tamam")], lambda _key: None, cancel="ok", primary="ok")

    def _unexpected(self, exc: Exception) -> None:
        self.error(f"Beklenmeyen bir hata oluştu:\n{exc}\n\nAyrıntılar günlük dosyasına yazıldı.")

    def choose_file(self, file_type: str, then: Callable[[Path], None], directory: str = "") -> None:
        self._pick(lambda: self.window.pick_file(directory or self.settings.last_dir, file_type), then)

    def choose_target(self, name: str, file_type: str, then: Callable[[Path], None], directory: str) -> None:
        self._pick(lambda: self.window.pick_target(directory, name, file_type), then)

    def _pick(self, dialog: Callable[[], str | None], then: Callable[[Path], None]) -> None:
        def pick() -> None:
            chosen = dialog()
            if chosen:
                self.loop.post(then, Path(chosen))

        threading.Thread(target=pick, name="dosya seçme", daemon=True).start()

    # --- jobs

    @property
    def busy(self) -> bool:
        return self.job is not None

    def start_job(self, job: Job) -> None:
        """The heavy job; only one runs at a time."""
        assert self.job is None
        self.job = job
        job.failed.connect(self.job_failed)
        job.done.connect(self._job_done)
        job.start(self.loop.post)

    def when_idle(self, then: Callable[[], None]) -> None:
        if self.job is None:
            then()
        else:
            self._after.append(then)

    def start_background(self, job: Job) -> None:
        self._background.add(job)
        job.done.connect(lambda: self._background.discard(job))
        job.start(self.loop.post)

    def cancel_job(self) -> None:
        if self.job is not None and self.job.cancellable:
            self.job.cancel()
            self.refresh()

    def job_failed(self, message: str) -> None:
        if not self.closing:
            self.error(message)

    def _job_done(self) -> None:
        job, self.job = self.job, None
        if self.closing:
            self.if_saved(self._close, self._stay)
        else:
            self.job_ended(job)
            while self._after and self.job is None:
                self._after.pop(0)()

    def job_ended(self, job: Job | None) -> None:
        self.refresh()

    # --- time and closing

    def _tick(self) -> None:
        if not self._gone:
            self._on_tick()
            self.tick()

    def tick(self) -> None:
        """About once a second."""

    def if_saved(self, then: Callable[[], None], otherwise: Callable[[], None] = lambda: None) -> None:
        """Go on with ``then`` once nothing would be lost."""
        then()

    def may_close_now(self) -> bool:
        """Asked by the window's own thread. A clean, idle program closes at once: refusing
        first, even for a moment, would also stop Windows from shutting down."""
        if self._gone or not (self.busy or self.dirty):
            self._gone = True
            return True
        self.loop.post(self.close_requested)
        return False

    def close_requested(self) -> None:
        if self.closing or self.asking:
            return
        if self.job is None:
            self.if_saved(self._close)
        elif isinstance(self.job, SaveWorker):
            self._stop_and_close("stop")
        else:
            self.ask(
                "İş sürüyor",
                "Bir işlem sürüyor. Durdurup çıkılsın mı? Taranan sayfalar kaydedilir.",
                [("stay", "Vazgeç"), ("stop", "Durdur ve çık")],
                self._stop_and_close,
                cancel="stay",
            )

    def _stop_and_close(self, key: str) -> None:
        if key != "stop":
            return
        if self.job is None:
            self.if_saved(self._close)
            return
        self.closing = True
        self.job.cancel()
        self.refresh()
        timer = threading.Timer(CLOSE_WAIT_S, self.loop.post, (self._close_without, self.job))
        timer.daemon = True
        timer.start()

    def _close_without(self, job: Job) -> None:
        if self.job is job:
            log.warning("%s %.0f sn içinde bitmedi; pencere kapatılıyor", type(job).__name__, CLOSE_WAIT_S)
            job.detach()
            self._close()

    def _stay(self) -> None:
        self.closing = False
        self.refresh()

    def leave_program(self) -> None:
        self._close()

    def _close(self) -> None:
        self._gone = True
        for job in self._background:
            job.detach()
        self.window.close()


class Api:
    """What the page may call. Each call only leaves work for the loop and returns at once."""

    def __init__(self, shell: Shell) -> None:
        self._shell = shell

    def answer(self, question: int, key: str) -> None:
        self._shell.loop.post(self._shell.answered, int(question), str(key))

    def stop(self) -> None:
        self._shell.loop.post(self._shell.cancel_job)

    def quit(self) -> None:
        if self._shell.may_close_now():
            self._shell.window.close()

    def log_error(self, message: str) -> None:
        log.error("Arayüz sayfasında hata: %s", str(message)[:2000])
