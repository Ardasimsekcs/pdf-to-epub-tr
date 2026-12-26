"""Background jobs. Workers live in a QThread, never touch widgets and report only
through signals; every exception is caught here and sent as a message."""
from __future__ import annotations

import inspect
import logging
import threading
from collections import OrderedDict
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pymupdf
from PyQt6.QtCore import QObject, Qt, QThread, pyqtSignal, pyqtSlot

from .. import converter, project_store, text_flow
from ..converter import ConvertError, numbered_refs, open_or_create_project, title_from_filename
from ..image_processing import PDF_LOCK, PageImageCache, enhance, estimate_skew, rotate
from ..models import PageStatus, Project
from ..names import DEFAULT_SUSPICIOUS_CONF, correct_project_names
from ..ocr import OcrError
from ..ocr.postprocess import TermDictionary, effective_terms_for_project
from ..paths import active_terms_path
from ..pipeline import PageRef, display_image, load_language_resources
from ..project_store import ProjectFileError
from ..telemetry import (
    ReportSummary,
    build_corrections_report_zip,
    enqueue_report,
    flush_queue,
    load_telemetry_config,
    send_report,
    should_send_weekly_corrections,
)
from ..training_export import TrainingExportResult, export_training_data
from ..turkish import WordList
from ..updater import (
    RemoteRelease,
    RuntimeMismatchError,
    UpdateError,
    check_latest_release,
    download_and_install_release,
)

log = logging.getLogger(__name__)

_resources: tuple[WordList, TermDictionary] | None = None
_resources_lock = threading.Lock()


def pdf_page_refs(pdf: Path, project: Project) -> dict[int, PageRef]:
    """Page refs of the PDF; a damaged or password-protected file is a ConvertError."""
    try:
        with PDF_LOCK, pymupdf.open(pdf) as doc:
            if doc.needs_pass:
                raise ConvertError(f"PDF parola korumalı: {pdf.name}. Parolasız bir kopyasını açın.")
            if doc.page_count == 0:
                raise ConvertError(f"PDF'te sayfa yok: {pdf.name}")
            return dict(numbered_refs(doc, project, None))
    except ConvertError:
        raise
    except (RuntimeError, ValueError) as exc:
        raise ConvertError(f"PDF açılamadı ({pdf.name}): {exc}") from exc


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
    if isinstance(exc, (ConvertError, ProjectFileError, OcrError, UpdateError)):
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


class _OrphanReaper(QObject):
    """Holds timed-out threads past their parent window's close so Qt does not abort
    while they finish winding down."""

    def __init__(self) -> None:
        super().__init__()
        self._held: list[tuple[QThread, tuple[QObject, ...]]] = []

    def hold(self, thread: QThread, *keep_alive: QObject) -> None:
        thread.setParent(None)
        for obj in keep_alive:
            if obj.parent() is not None:
                obj.setParent(None)
        self._held.append((thread, keep_alive))
        thread.finished.connect(self._reap, Qt.ConnectionType.QueuedConnection)
        if not thread.isRunning():
            self._reap()

    @pyqtSlot()
    def _reap(self) -> None:
        still: list[tuple[QThread, tuple[QObject, ...]]] = []
        for thread, extras in self._held:
            try:
                running = thread.isRunning()
            except RuntimeError:
                continue
            if running:
                still.append((thread, extras))
                continue
            for obj in extras:
                try:
                    obj.deleteLater()
                except RuntimeError:
                    pass
            try:
                thread.deleteLater()
            except RuntimeError:
                pass
        self._held = still


_reaper: _OrphanReaper | None = None


def abandon_thread(thread: QThread, *keep_alive: QObject) -> None:
    global _reaper
    if _reaper is None:
        _reaper = _OrphanReaper()
    _reaper.hold(thread, *keep_alive)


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
    finished = pyqtSignal(int, list, bool, bool)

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
        self.finished.emit(result.scanned, result.failed, self._cancel.is_set(), result.saved)


class AnalyzeWorker(Job):
    """Re-run line roles and chapter detection on all processed pages, then save."""

    finished = pyqtSignal(str, bool, object)

    def __init__(self, project: Project, project_file: Path, silent: bool = False) -> None:
        super().__init__()
        self.project = project
        self.project_file = project_file
        self.silent = silent

    def work(self) -> None:
        wordlist, _ = language_resources()
        numbers = [p.number for p in self.project.pages if p.status is not PageStatus.NEW]
        report = text_flow.analyze(self.project, wordlist, numbers)
        pdf_file = Path(self.project.pdf_path)
        if pdf_file.is_file():
            text_flow.resolve_illustrated_titles(self.project, pdf_file, report=report, wordlist=wordlist)
        project_store.save(self.project, self.project_file)
        log.info("Bölüm analizi tamamlandı: %d bölüm (%d sayfa)", len(self.project.chapters), len(numbers))
        self.finished.emit(converter.format_report(report), self.silent, report.toc_comparison)


class SaveWorker(Job):
    """Write a pre-built project snapshot atomically without blocking the GUI thread."""

    finished = pyqtSignal(object, bool)

    def __init__(self, snapshot: dict[str, Any], project_file: Path, quiet: bool = False) -> None:
        super().__init__()
        self.snapshot = snapshot
        self.project_file = project_file
        self.quiet = quiet

    def work(self) -> None:
        project_store.save_dict(self.snapshot, self.project_file)
        self.finished.emit(self.project_file, self.quiet)


class OpenPdfWorker(Job):
    """Open or create a project for a PDF and read its page list in the background."""

    finished = pyqtSignal(object, object, object, bool)
    corrupt_project = pyqtSignal(object, object, str)

    def __init__(self, pdf: Path, project_file: Path) -> None:
        super().__init__()
        self.pdf = pdf
        self.project_file = project_file

    def work(self) -> None:
        is_new = not self.project_file.exists()
        try:
            project = open_or_create_project(
                self.pdf,
                self.project_file,
                "" if not is_new else title_from_filename(self.pdf),
            )
        except ProjectFileError as exc:
            log.warning("PDF açılırken proje dosyası bozuk çıktı (%s): %s", self.project_file.resolve(), exc)
            self.corrupt_project.emit(self.pdf, self.project_file, str(exc))
            return
        refs = pdf_page_refs(self.pdf, project)
        if is_new:
            project_store.save(project, self.project_file)
        self.finished.emit(project, self.project_file, refs, is_new)


class OpenProjectWorker(Job):
    """Load a project file (JSON + PDF SHA-256 + page refs) in the background."""

    finished = pyqtSignal(object, object, object)

    def __init__(self, project_file: Path) -> None:
        super().__init__()
        self.project_file = project_file

    def work(self) -> None:
        loaded = project_store.load(self.project_file)
        refs = pdf_page_refs(loaded.pdf_abspath, loaded.project) if loaded.pdf_found else None
        self.finished.emit(loaded, self.project_file, refs)


class CorrectionWorker(Job):
    """Apply the term dictionary and word corrections to the stored text (no OCR)."""

    finished = pyqtSignal(int)

    def __init__(self, project: Project) -> None:
        super().__init__()
        self.project = project

    def work(self) -> None:
        wordlist, _ = language_resources()
        terms = effective_terms_for_project(self.project.book_terms, active_terms_path())
        self.finished.emit(converter.reapply_corrections(self.project, wordlist, terms))


class NameCorrectionWorker(Job):
    """Apply book-specific character name corrections across the project in a worker thread."""

    finished = pyqtSignal(int, int, int)

    def __init__(self, project: Project, suspicious_conf: float = DEFAULT_SUSPICIOUS_CONF) -> None:
        super().__init__()
        self.project = project
        self.suspicious_conf = suspicious_conf

    def work(self) -> None:
        wordlist, _ = language_resources()
        report = correct_project_names(self.project, wordlist, suspicious_conf=self.suspicious_conf)
        self.finished.emit(len(self.project.character_names), report.pages_touched, report.total_corrected)


class StyleScanWorker(Job):
    """Scan processed pages for italic/bold styles (``style_detector.scan_project_styles``)."""

    progress = pyqtSignal(int, int, int)
    finished = pyqtSignal(list, bool)

    def __init__(
        self,
        project: Project,
        *,
        overwrite_decided: bool = False,
        auto_approve: bool = True,
        scanner: Callable[..., list[Any]] | None = None,
    ) -> None:
        super().__init__()
        self.project = project
        self.overwrite_decided = overwrite_decided
        self.auto_approve = auto_approve
        self._scanner = scanner
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def work(self) -> None:
        scanner = self._scanner
        if scanner is None:
            try:
                from ..style_detector import scan_project_styles
            except ImportError as exc:
                raise ConvertError("Stil tespit modülü bulunamadı.") from exc
            scanner = scan_project_styles
        kwargs: dict[str, Any] = {
            "progress": self.progress.emit,
            "cancel": self._cancel,
            "overwrite_decided": self.overwrite_decided,
        }
        try:
            sig = inspect.signature(scanner)
            if "auto_approve" in sig.parameters or any(
                p.kind is inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
            ):
                kwargs["auto_approve"] = self.auto_approve
        except (TypeError, ValueError):
            pass
        boxes = scanner(self.project, **kwargs)
        self.finished.emit(list(boxes), self._cancel.is_set())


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
        report = converter.export_epub(
            self.project,
            self.project_file,
            self.output,
            cover_page=self.cover_page,
            wordlist=wordlist,
            reanalyze=not bool(self.project.chapters),
        )
        self.finished.emit(str(self.output), converter.format_report(report))


class ExportTrainingWorker(Job):
    progress = pyqtSignal(int, int)
    finished = pyqtSignal(object)

    def __init__(self, project: Project, pdf: Path, output: Path) -> None:
        super().__init__()
        self.project = project
        self.pdf = pdf
        self.output = output
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def work(self) -> None:
        cache = PageImageCache(self.project.pdf_sha256) if self.project.pdf_sha256 else None
        try:
            result: TrainingExportResult = export_training_data(
                self.project,
                self.pdf,
                self.output,
                cache=cache,
                on_progress=lambda done, total: self.progress.emit(done, total),
                cancelled=self._cancel.is_set,
            )
        except InterruptedError:
            self.finished.emit(None)
            return
        self.finished.emit(result)


class UpdateCheckWorker(Job):
    """Silently checks GitHub Releases once per day on startup."""

    available = pyqtSignal(object)

    def __init__(self, checker: Callable[[], RemoteRelease | None] | None = None) -> None:
        super().__init__()
        self._checker = checker or check_latest_release

    def work(self) -> None:
        try:
            release = self._checker()
        except Exception:
            log.debug("Otomatik güncelleme kontrolü sırasında hata yoksayıldı", exc_info=True)
            return
        if release is not None:
            self.available.emit(release)


class UpdateDownloadWorker(Job):
    """Downloads, SHA-256 verifies and installs a remote ``app-X.Y.Z.zip`` release."""

    installed = pyqtSignal(object)
    runtime_mismatch = pyqtSignal(str, str)

    def __init__(
        self,
        release: RemoteRelease,
        *,
        app_dir: Path | None = None,
        installer: Callable[..., Any] | None = None,
    ) -> None:
        super().__init__()
        self.release = release
        self._app_dir = app_dir
        self._installer = installer or download_and_install_release

    def work(self) -> None:
        try:
            result = self._installer(self.release, app_dir=self._app_dir)
        except RuntimeMismatchError as exc:
            self.runtime_mismatch.emit(str(exc), self.release.full_download_url)
            return
        self.installed.emit(result)


class TelemetrySendWorker(Job):
    """Uploads a single report ZIP over HTTPS in the background, queueing offline on network errors."""

    completed = pyqtSignal(bool, bool, str)  # (sent, queued, detail)

    def __init__(self, zip_path: Path, summary: ReportSummary, *, cleanup_temp: bool = True) -> None:
        super().__init__()
        self.zip_path = zip_path
        self.summary = summary
        self.cleanup_temp = cleanup_temp

    def work(self) -> None:
        try:
            ok, detail = send_report(self.zip_path, self.summary)
            if ok:
                self.completed.emit(True, False, detail)
                return
            enqueue_report(self.zip_path, self.summary)
            self.completed.emit(False, True, detail)
        finally:
            if self.cleanup_temp:
                self.zip_path.unlink(missing_ok=True)
                try:
                    self.zip_path.parent.rmdir()
                except OSError:
                    pass


class TelemetryMaintenanceWorker(Job):
    """Background startup worker: flushes offline queue and sends weekly ``duzeltmeler.jsonl`` batch."""

    completed = pyqtSignal(int, int, str, int)  # (flushed, remaining, new_corr_iso, new_corr_lines)

    def __init__(
        self,
        *,
        consent_granted: bool,
        install_id: str,
        last_corrections_sent: str,
        last_corrections_lines: int,
    ) -> None:
        super().__init__()
        self.consent_granted = consent_granted
        self.install_id = install_id
        self.last_corrections_sent = last_corrections_sent
        self.last_corrections_lines = last_corrections_lines

    def work(self) -> None:
        if not self.consent_granted:
            self.completed.emit(0, 0, "", self.last_corrections_lines)
            return
        cfg = load_telemetry_config()
        if cfg is None:
            self.completed.emit(0, 0, "", self.last_corrections_lines)
            return

        flushed, remaining = flush_queue(consent_granted=True, config=cfg)

        sent_iso = ""
        sent_lines = self.last_corrections_lines
        if should_send_weekly_corrections(self.last_corrections_sent, self.last_corrections_lines):
            import tempfile
            from datetime import datetime, timezone

            tmp_dir = Path(tempfile.mkdtemp(prefix="epubarchiver_corr_"))
            zip_path = tmp_dir / "duzeltmeler.zip"
            try:
                _, new_count, total_count = build_corrections_report_zip(
                    zip_path,
                    since_line=self.last_corrections_lines,
                )
                summary = ReportSummary(
                    report_type="düzeltme",
                    install_id=self.install_id,
                    pdf_kind="yok",
                    issue_type="Haftalık düzeltme özeti",
                    description=f"{new_count} yeni elle kelime düzeltmesi",
                )
                ok, _ = send_report(zip_path, summary, config=cfg)
                if ok:
                    sent_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
                    sent_lines = total_count
                else:
                    enqueue_report(zip_path, summary)
                    sent_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
                    sent_lines = total_count
                    remaining += 1
            except (OSError, ValueError):
                log.debug("Haftalık düzeltme paketi oluşturulamadı", exc_info=True)
            finally:
                zip_path.unlink(missing_ok=True)
                try:
                    tmp_dir.rmdir()
                except OSError:
                    pass

        self.completed.emit(flushed, remaining, sent_iso, sent_lines)


_PAGE_MEM_CACHE_MAX = 16


class PageImageLoader(QObject):
    """Prepares page images in its own thread with its own PDF handle. Requests that
    arrive while one is being rendered replace each other: only the latest is served.

    Maintains a thread-safe in-memory LRU cache of recently rendered pages and
    supports low-priority background prefetching of neighbor pages.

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
        self._prefetch_queue: list[tuple[int, PageRef, float | None]] = []
        self._mem_cache: OrderedDict[int, tuple[np.ndarray, float]] = OrderedDict()
        self._lock = threading.Lock()
        self._stopping = False
        self._wake.connect(self._serve)

    def get_cached(self, number: int) -> tuple[np.ndarray, float] | None:
        """Thread-safe lookup in the in-memory LRU cache."""
        with self._lock:
            hit = self._mem_cache.get(number)
            if hit is not None:
                self._mem_cache.move_to_end(number)
            return hit

    def _put_cached(self, number: int, image: np.ndarray, angle: float) -> None:
        with self._lock:
            self._mem_cache[number] = (image, angle)
            self._mem_cache.move_to_end(number)
            while len(self._mem_cache) > _PAGE_MEM_CACHE_MAX:
                self._mem_cache.popitem(last=False)

    def request(self, number: int, ref: PageRef, deskew_angle: float | None) -> None:
        """Callable from the GUI thread; the work runs in the loader's thread."""
        with self._lock:
            self._pending = (number, ref, deskew_angle)
            self._prefetch_queue.clear()
        self._wake.emit()

    def prefetch(self, items: list[tuple[int, PageRef, float | None]]) -> None:
        """Queue neighbor pages for low-priority background rendering."""
        if not items:
            return
        with self._lock:
            self._prefetch_queue = [
                item for item in items if item[0] not in self._mem_cache
            ]
            has_work = bool(self._prefetch_queue)
        if has_work:
            self._wake.emit()

    def _render_one(self, ref: PageRef, angle: float | None) -> tuple[np.ndarray, float]:
        if self._doc is None:
            with PDF_LOCK:
                self._doc = pymupdf.open(self.pdf)
        image: np.ndarray = display_image(self._doc, ref, self.dpi, self.cache, angle or 0.0)
        if angle is None:
            angle = estimate_skew(enhance(image))
            image = rotate(image, angle)
        return np.ascontiguousarray(image), float(angle)

    def cancel(self) -> None:
        with self._lock:
            self._stopping = True
            self._pending = None
            self._prefetch_queue.clear()

    @pyqtSlot()
    def _serve(self) -> None:
        while True:
            with self._lock:
                if self._stopping:
                    return
                pending, self._pending = self._pending, None
                if pending is not None:
                    is_prefetch = False
                    item = pending
                elif self._prefetch_queue:
                    is_prefetch = True
                    item = self._prefetch_queue.pop(0)
                else:
                    return

            number, ref, angle = item
            cached = self.get_cached(number)
            if cached is not None:
                if not is_prefetch:
                    self.loaded.emit(number, cached[0], cached[1])
                continue

            try:
                image, final_angle = self._render_one(ref, angle)
            except Exception as exc:
                if not is_prefetch:
                    log.exception("Sayfa %d görüntüsü hazırlanamadı", number)
                    self.failed.emit(number, user_message(exc))
                continue
            self._put_cached(number, image, final_angle)
            if not is_prefetch:
                self.loaded.emit(number, image, final_angle)

    @pyqtSlot()
    def close(self) -> None:
        if self._doc is not None:
            with PDF_LOCK:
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

    def get_cached(self, number: int) -> tuple[np.ndarray, float] | None:
        if self._stopped:
            return None
        return self.loader.get_cached(number)

    def request(self, number: int, ref: PageRef, deskew_angle: float | None) -> None:
        if not self._stopped:
            self.loader.request(number, ref, deskew_angle)

    def prefetch(self, items: list[tuple[int, PageRef, float | None]]) -> None:
        if not self._stopped:
            self.loader.prefetch(items)

    def stop(self, timeout_ms: int = 2000) -> None:
        if self._stopped:
            return
        self._stopped = True
        self.loader.cancel()
        self.loader.loaded.disconnect(self._loaded)
        self.loader.failed.disconnect(self._failed)
        self.thread.quit()
        if self.thread.wait(timeout_ms):
            self.loader.close()
            self.loader.deleteLater()
            self.deleteLater()
        else:
            log.warning("Sayfa görüntü yükleyicisi %d ms içinde durmadı; ayrılıyor", timeout_ms)
            abandon_thread(self.thread, self, self.loader)
