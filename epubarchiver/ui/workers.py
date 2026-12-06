"""Background jobs. Workers live in a QThread, never touch widgets and report only
through signals; every exception is caught here and sent as a message."""
from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pymupdf
from PyQt6.QtCore import QObject, Qt, QThread, pyqtSignal, pyqtSlot

from .. import converter, project_store, text_flow
from ..converter import ConvertError
from ..image_processing import PageImageCache, enhance, estimate_skew, rotate
from ..models import PageStatus, Project
from ..ocr import OcrError
from ..ocr.postprocess import TermDictionary
from ..paths import active_terms_path
from ..pipeline import PageRef, display_image, load_language_resources
from ..project_store import ProjectFileError
from ..turkish import WordList

log = logging.getLogger(__name__)

_resources: tuple[WordList, TermDictionary] | None = None
_resources_lock = threading.Lock()


def language_resources() -> tuple[WordList, TermDictionary]:
    """Loaded once per session: the word list is large and every job needs it."""
    global _resources
    with _resources_lock:
        if _resources is None:
            _resources = load_language_resources()
        return _resources


def reload_terms() -> None:
    """Pick up a saved term dictionary; the word list stays loaded."""
    global _resources
    with _resources_lock:
        if _resources is not None:
            _resources = (_resources[0], TermDictionary.load(active_terms_path()))


def user_message(exc: BaseException) -> str:
    if isinstance(exc, (ConvertError, ProjectFileError, OcrError)):
        return str(exc)
    if isinstance(exc, OSError):
        return f"Dosya işlemi başarısız: {exc}"
    return f"Beklenmeyen hata: {exc}. Ayrıntı günlük dosyasında."


class Job(QObject):
    """Base worker: ``run`` calls ``work`` and always ends with ``done``."""

    failed = pyqtSignal(str)
    done = pyqtSignal()

    def work(self) -> None:
        raise NotImplementedError

    @pyqtSlot()
    def run(self) -> None:
        try:
            self.work()
        except Exception as exc:
            log.exception("%s başarısız", type(self).__name__)
            self.failed.emit(user_message(exc))
        finally:
            self.done.emit()


def start_job(job: Job, parent: QObject) -> QThread:
    thread = QThread(parent)
    job.moveToThread(thread)
    thread.started.connect(job.run)
    job.done.connect(thread.quit, Qt.ConnectionType.DirectConnection)
    thread.finished.connect(job.deleteLater)
    thread.finished.connect(thread.deleteLater)
    thread.start()
    return thread


class BulkWorker(Job):
    """OCR a set of pages into the project (``converter.scan_project``). The project is
    modified from this thread, so the window keeps it read-only until ``done``."""

    progress = pyqtSignal(int, int, int)
    finished = pyqtSignal(int, list, bool)

    def __init__(self, project: Project, project_file: Path, numbers: list[int] | None, rescan: bool, workers: int) -> None:
        super().__init__()
        self.project = project
        self.project_file = project_file
        self.numbers = numbers
        self.rescan = rescan
        self.workers = workers
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def work(self) -> None:
        wordlist, terms = language_resources()
        result = converter.scan_project(
            self.project,
            self.project_file,
            numbers=self.numbers,
            rescan=self.rescan,
            workers=self.workers,
            progress=self.progress.emit,
            cancel=self._cancel,
            wordlist=wordlist,
            terms=terms,
        )
        self.finished.emit(result.scanned, result.failed, self._cancel.is_set())


class AnalyzeWorker(Job):
    """Re-run line roles and chapter detection on all processed pages, then save."""

    finished = pyqtSignal(str)

    def __init__(self, project: Project, project_file: Path) -> None:
        super().__init__()
        self.project = project
        self.project_file = project_file

    def work(self) -> None:
        wordlist, _ = language_resources()
        numbers = [p.number for p in self.project.pages if p.status is not PageStatus.NEW]
        report = text_flow.analyze(self.project, wordlist, numbers)
        project_store.save(self.project, self.project_file)
        self.finished.emit(converter.format_report(report))


class CorrectionWorker(Job):
    """Apply the term dictionary and word corrections to the stored text (no OCR)."""

    finished = pyqtSignal(int)

    def __init__(self, project: Project) -> None:
        super().__init__()
        self.project = project

    def work(self) -> None:
        wordlist, terms = language_resources()
        self.finished.emit(converter.reapply_corrections(self.project, wordlist, terms))


class ExportWorker(Job):
    finished = pyqtSignal(str, str)

    def __init__(self, project: Project, project_file: Path, output: Path, cover_page: int | None) -> None:
        super().__init__()
        self.project = project
        self.project_file = project_file
        self.output = output
        self.cover_page = cover_page

    def work(self) -> None:
        wordlist, _ = language_resources()
        report = converter.export_epub(self.project, self.project_file, self.output, cover_page=self.cover_page, wordlist=wordlist)
        self.finished.emit(str(self.output), converter.format_report(report))


class PageImageLoader(QObject):
    """Prepares page images in its own thread with its own PDF handle. Requests that
    arrive while one is being rendered replace each other: only the latest is served.

    A page not read yet (angle ``None``) is straightened with the angle the OCR will
    find, so an ROI drawn on it lands where the OCR will crop."""

    loaded = pyqtSignal(int, object, float)
    failed = pyqtSignal(int, str)
    _wake = pyqtSignal()

    def __init__(self, pdf: Path, pdf_sha256: str, dpi: int) -> None:
        super().__init__()
        self.pdf = pdf
        self.cache = PageImageCache(pdf_sha256)
        self.dpi = dpi
        self._doc: pymupdf.Document | None = None
        self._pending: tuple[int, PageRef, float | None] | None = None
        self._lock = threading.Lock()
        self._wake.connect(self._serve)

    def request(self, number: int, ref: PageRef, deskew_angle: float | None) -> None:
        """Callable from the GUI thread; the work runs in the loader's thread."""
        with self._lock:
            self._pending = (number, ref, deskew_angle)
        self._wake.emit()

    @pyqtSlot()
    def _serve(self) -> None:
        with self._lock:
            pending, self._pending = self._pending, None
        if pending is None:
            return
        number, ref, angle = pending
        try:
            if self._doc is None:
                self._doc = pymupdf.open(self.pdf)
            image: np.ndarray = display_image(self._doc, ref, self.dpi, self.cache, angle or 0.0)
            if angle is None:
                angle = estimate_skew(enhance(image))
                image = rotate(image, angle)
        except Exception as exc:
            log.exception("Sayfa %d görüntüsü hazırlanamadı", number)
            self.failed.emit(number, user_message(exc))
            return
        self.loaded.emit(number, np.ascontiguousarray(image), float(angle))

    @pyqtSlot()
    def close(self) -> None:
        if self._doc is not None:
            self._doc.close()
            self._doc = None


class LoaderThread(QObject):
    """Owns a PageImageLoader and its thread for one open PDF. Results arrive on this
    object's slots, which live in the GUI thread, so the callbacks always run there; the
    callbacks receive the LoaderThread first, so results still queued from a replaced
    loader can be told apart."""

    def __init__(
        self,
        pdf: Path,
        pdf_sha256: str,
        dpi: int,
        on_loaded: Callable[[LoaderThread, int, np.ndarray, float], None],
        on_failed: Callable[[LoaderThread, int, str], None],
        parent: QObject,
    ) -> None:
        super().__init__(parent)
        self._on_loaded = on_loaded
        self._on_failed = on_failed
        self._stopped = False
        self.thread = QThread(self)
        self.loader = PageImageLoader(pdf, pdf_sha256, dpi)
        self.loader.moveToThread(self.thread)
        self.loader.loaded.connect(self._loaded, Qt.ConnectionType.QueuedConnection)
        self.loader.failed.connect(self._failed, Qt.ConnectionType.QueuedConnection)
        self.thread.start()

    @pyqtSlot(int, object, float)
    def _loaded(self, number: int, image: np.ndarray, angle: float) -> None:
        if not self._stopped:
            self._on_loaded(self, number, image, angle)

    @pyqtSlot(int, str)
    def _failed(self, number: int, message: str) -> None:
        if not self._stopped:
            self._on_failed(self, number, message)

    def request(self, number: int, ref: PageRef, deskew_angle: float | None) -> None:
        if not self._stopped:
            self.loader.request(number, ref, deskew_angle)

    def stop(self) -> None:
        if self._stopped:
            return
        self._stopped = True
        self.loader.loaded.disconnect(self._loaded)
        self.loader.failed.disconnect(self._failed)
        self.thread.quit()
        self.thread.wait()
        self.loader.close()
        self.deleteLater()
