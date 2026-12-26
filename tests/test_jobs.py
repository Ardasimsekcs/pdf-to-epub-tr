from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pytest

from epubarchiver import page_images
from epubarchiver.jobs import Event, Job
from epubarchiver.page_images import PageImageLoader
from epubarchiver.pipeline import PageRef


class _Loop:
    """Stands in for the window's thread: runs posted calls one by one in the test."""

    def __init__(self) -> None:
        self.calls: queue.Queue = queue.Queue()

    def post(self, function, *args) -> None:
        self.calls.put((function, args))

    def run_until(self, condition, timeout: float = 10.0) -> None:
        deadline = time.monotonic() + timeout
        while not condition():
            function, args = self.calls.get(timeout=max(0.01, deadline - time.monotonic()))
            function(*args)


class _Count(Job):
    cancellable = True

    def __init__(self, steps: int = 3, error: Exception | None = None) -> None:
        super().__init__()
        self.progress = Event(self)
        self.finished = Event(self)
        self.steps, self.error = steps, error

    def work(self) -> None:
        for i in range(self.steps):
            if self.cancelled:
                break
            self.progress.emit(i)
        if self.error is not None:
            raise self.error
        self.finished.emit(self.cancelled)


def _listen(job: _Count) -> list[tuple]:
    seen: list[tuple] = []
    here = threading.get_ident()
    for name in ("progress", "finished", "failed", "done"):

        def note(*args: object, _name: str = name) -> None:
            assert threading.get_ident() == here
            seen.append((_name, *args))

        getattr(job, name).connect(note)
    return seen


def test_reports_arrive_in_order_and_done_comes_once() -> None:
    loop = _Loop()
    job = _Count()
    seen = _listen(job)
    job.start(loop.post)
    loop.run_until(lambda: ("done",) in seen)
    assert seen == [("progress", 0), ("progress", 1), ("progress", 2), ("finished", False), ("done",)]
    assert job.wait(1000) and loop.calls.empty()

    failing = _Count(steps=1, error=OSError("disk dolu"))
    seen = _listen(failing)
    failing.start(loop.post)
    loop.run_until(lambda: ("done",) in seen)
    assert seen == [("progress", 0), ("failed", "Dosya işlemi başarısız: disk dolu"), ("done",)]


def test_cancel_and_detach() -> None:
    loop = _Loop()
    job = _Count(steps=10**9)
    seen = _listen(job)
    job.progress._listeners.clear()
    job.start(loop.post)
    assert not job.wait(20)
    job.cancel()
    loop.run_until(lambda: ("done",) in seen)
    assert seen == [("finished", True), ("done",)]

    late = _Count()
    seen = _listen(late)
    late.start(loop.post)
    assert late.wait(5000) and not loop.calls.empty()
    late.detach()
    while not loop.calls.empty():
        function, args = loop.calls.get()
        function(*args)
    assert seen == []


def test_program_does_not_end_before_a_job_has_saved(tmp_path: Path) -> None:
    out = tmp_path / "kayit.txt"
    code = (
        "import sys, time; from pathlib import Path; from epubarchiver.jobs import Job\n"
        "class Save(Job):\n"
        "    def work(self):\n"
        "        time.sleep(0.5); Path(sys.argv[1]).write_text('tamam')\n"
        "job = Save(); job.start(lambda f, *a: None); job.detach()\n"
    )
    subprocess.run([sys.executable, "-c", code, str(out)], check=True, timeout=60, cwd=Path(__file__).parents[1])
    assert out.read_text() == "tamam"


def test_a_thousand_jobs_under_load_all_report_to_the_gui_thread() -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PyQt6.QtWidgets")
    from PyQt6.QtWidgets import QApplication

    from epubarchiver.ui.post import GuiPost

    app = QApplication.instance() or QApplication([])
    post = GuiPost()
    stop = threading.Event()

    def burn() -> None:
        while not stop.is_set():
            sum(i * i for i in range(500))

    load = threading.Thread(target=burn, daemon=True)
    load.start()
    finished = 0
    interval = sys.getswitchinterval()
    sys.setswitchinterval(0.0001)  # many more thread switches: faster, and harder on races
    try:
        for n in range(1000):
            job = _Count(steps=n % 4, error=ValueError("x") if n % 50 == 0 else None)
            seen = _listen(job)
            job.start(post)
            deadline = time.monotonic() + 20
            while ("done",) not in seen:
                assert time.monotonic() < deadline, f"{n}. iş takıldı"
                app.processEvents()
            assert seen[-2][0] == ("failed" if n % 50 == 0 else "finished") and seen.count(("done",)) == 1
            finished += 1
    finally:
        sys.setswitchinterval(interval)
        stop.set()
        load.join()
    assert finished == 1000


@pytest.fixture
def rendered(monkeypatch: pytest.MonkeyPatch) -> tuple[list[int], threading.Event, threading.Event]:
    pages: list[int] = []
    started, go = threading.Event(), threading.Event()

    def render(self: PageImageLoader, ref: PageRef, angle: float | None) -> tuple[np.ndarray, float]:
        pages.append(ref.pdf_index)
        started.set()
        assert go.wait(5)
        if ref.pdf_index == 99:
            raise RuntimeError("bozuk sayfa")
        return np.full((2, 2), ref.pdf_index, np.uint8), angle or 0.5

    monkeypatch.setattr(page_images.PageImageLoader, "_render", render)
    return pages, started, go


def test_page_loader_serves_the_latest_request_and_prefetches(rendered, tmp_path: Path) -> None:
    pages, started, go = rendered
    loop = _Loop()
    seen: list[tuple] = []
    loader = PageImageLoader(
        tmp_path / "yok.pdf",
        "sha",
        72,
        lambda who, n, image, angle: seen.append((who, n, int(image[0, 0]), angle)),
        lambda who, n, message: seen.append((who, n, message)),
        loop.post,
    )
    loader.request(1, PageRef(1), None)
    assert started.wait(5)
    loader.request(2, PageRef(2), 0.0)
    loader.request(3, PageRef(3), 1.0)  # replaces page 2
    loader.prefetch([(4, PageRef(4), 0.0)])
    go.set()
    loop.run_until(lambda: len(seen) == 2)
    assert seen == [(loader, 1, 1, 0.5), (loader, 3, 3, 1.0)]
    deadline = time.monotonic() + 5
    while loader.get_cached(4) is None and time.monotonic() < deadline:
        time.sleep(0.005)
    assert pages == [1, 3, 4]

    loader.request(4, PageRef(4), 0.0)  # prepared ahead, not rendered again
    loader_calls = len(seen)
    loop.run_until(lambda: len(seen) == loader_calls + 1)
    loader.request(99, PageRef(99), 0.0)
    loop.run_until(lambda: len(seen) == loader_calls + 2)
    assert "bozuk sayfa" in seen[-1][2] and pages == [1, 3, 4, 99]

    loader.request(1, PageRef(1), 0.0)
    time.sleep(0.05)
    loader.stop()
    while not loop.calls.empty():
        function, args = loop.calls.get()
        function(*args)
    assert len(seen) == loader_calls + 2, "kapatılan yükleyicinin sonucu gösterilmemeli"
    assert loader.get_cached(4) is None and not loader._thread.is_alive()
