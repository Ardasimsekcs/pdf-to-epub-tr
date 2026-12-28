"""Background jobs. A job runs in its own thread, never touches the window and reports only
through events; every exception is caught here and sent as a message."""
from __future__ import annotations

import inspect
import logging
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pymupdf

from . import converter, project_store, text_flow
from .book_removal import DeleteBookResult, delete_book_files
from .bug_report import BugReportResult, create_bug_report
from .converter import ConvertError, numbered_refs, open_or_create_project, title_from_filename
from .image_processing import PDF_LOCK, PageImageCache
from .models import Line, PageStatus, Project
from .names import DEFAULT_SUSPICIOUS_CONF, correct_project_names
from .ocr import OcrError
from .ocr.postprocess import TermDictionary, effective_terms_for_project
from .paths import active_terms_path
from .pipeline import PageRef, load_language_resources
from .project_store import ProjectFileError
from .telemetry import (
    ReportSummary,
    build_corrections_report_zip,
    enqueue_report,
    flush_queue,
    load_telemetry_config,
    send_report,
    should_send_weekly_corrections,
)
from .training_export import TrainingExportResult, export_training_data
from .turkish import WordList
from .updater import (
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


Post = Callable[..., None]
"""``post(function, *args)`` runs the function in the window's thread, in call order."""


class Event:
    """One kind of report from a job. Connect before the job starts."""

    def __init__(self, job: Job) -> None:
        self._job = job
        self._listeners: list[Callable[..., object]] = []

    def connect(self, listener: Callable[..., object]) -> None:
        self._listeners.append(listener)

    def emit(self, *args: object) -> None:
        for listener in self._listeners:
            self._job.deliver(listener, *args)


class Job:
    """Base job: ``run`` calls ``work`` and always ends with exactly one ``done``."""

    cancellable = False
    daemon = False
    """``False``: the program does not end before the job has saved its work, even when the
    window is already closed. Network jobs are dropped instead."""

    def __init__(self) -> None:
        self.failed = Event(self)  # message
        self.done = Event(self)
        self._post: Post | None = None
        self._thread: threading.Thread | None = None
        self._cancel = threading.Event()
        self._detached = False

    def work(self) -> None:
        raise NotImplementedError

    def run(self) -> None:
        try:
            self.work()
        except Exception as exc:
            log.exception("%s başarısız", type(self).__name__)
            self.failed.emit(user_message(exc))
        finally:
            self.done.emit()

    def start(self, post: Post) -> None:
        self._post = post
        self._thread = threading.Thread(target=self.run, name=type(self).__name__, daemon=self.daemon)
        self._thread.start()

    def wait(self, timeout_ms: int) -> bool:
        """``True`` once the thread has ended."""
        if self._thread is not None:
            self._thread.join(timeout_ms / 1000)
            return not self._thread.is_alive()
        return True

    def cancel(self) -> None:
        self._cancel.set()

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def detach(self) -> None:
        """Drop every report from now on, including those still on their way."""
        self._detached = True

    def deliver(self, listener: Callable[..., object], *args: object) -> None:
        if self._post is None:
            self._call(listener, *args)
        elif not self._detached:
            self._post(self._call, listener, *args)

    def _call(self, listener: Callable[..., object], *args: object) -> None:
        if not self._detached:
            listener(*args)


class BulkWorker(Job):
    """OCR a set of pages into the project (``converter.scan_project``). The project is
    modified from this thread, so the window keeps it read-only until ``done``."""

    cancellable = True

    def __init__(self, project: Project, project_file: Path, numbers: list[int] | None, rescan: bool, workers: int) -> None:
        super().__init__()
        self.progress = Event(self)  # done, total, page
        self.finished = Event(self)  # scanned, failed, cancelled, saved
        self.project = project
        self.project_file = project_file
        self.numbers = numbers
        self.rescan = rescan
        self.workers = workers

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

    def __init__(self, project: Project, project_file: Path, silent: bool = False) -> None:
        super().__init__()
        self.finished = Event(self)  # report, silent, toc_comparison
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

    def __init__(self, snapshot: dict[str, Any], project_file: Path, quiet: bool = False) -> None:
        super().__init__()
        self.finished = Event(self)  # project_file, quiet
        self.snapshot = snapshot
        self.project_file = project_file
        self.quiet = quiet

    def work(self) -> None:
        project_store.save_dict(self.snapshot, self.project_file)
        self.finished.emit(self.project_file, self.quiet)


class OpenPdfWorker(Job):
    """Open or create a project for a PDF and read its page list in the background."""

    def __init__(self, pdf: Path, project_file: Path) -> None:
        super().__init__()
        self.finished = Event(self)  # project, project_file, refs, is_new
        self.corrupt_project = Event(self)  # pdf, project_file, reason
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

    def __init__(self, project_file: Path) -> None:
        super().__init__()
        self.finished = Event(self)  # loaded, project_file, refs
        self.project_file = project_file

    def work(self) -> None:
        loaded = project_store.load(self.project_file)
        refs = pdf_page_refs(loaded.pdf_abspath, loaded.project) if loaded.pdf_found else None
        self.finished.emit(loaded, self.project_file, refs)


class CorrectionWorker(Job):
    """Apply the term dictionary and word corrections to the stored text (no OCR)."""

    def __init__(self, project: Project) -> None:
        super().__init__()
        self.finished = Event(self)  # changed lines
        self.project = project
        self.before: dict[int, list[Line]] = {}
        """The changed pages as they were."""

    def work(self) -> None:
        wordlist, _ = language_resources()
        terms = effective_terms_for_project(self.project.book_terms, active_terms_path())
        self.finished.emit(converter.reapply_corrections(self.project, wordlist, terms, self.before))


class NameCorrectionWorker(Job):
    """Apply book-specific character name corrections across the project in a worker thread."""

    def __init__(self, project: Project, suspicious_conf: float = DEFAULT_SUSPICIOUS_CONF) -> None:
        super().__init__()
        self.finished = Event(self)  # names, pages, corrected
        self.project = project
        self.suspicious_conf = suspicious_conf
        self.before: dict[int, list[Line]] = {}
        """The changed pages as they were."""

    def work(self) -> None:
        wordlist, _ = language_resources()
        report = correct_project_names(self.project, wordlist, suspicious_conf=self.suspicious_conf, before=self.before)
        self.finished.emit(len(self.project.character_names), report.pages_touched, report.total_corrected)


class StyleScanWorker(Job):
    """Scan processed pages for italic/bold styles (``style_detector.scan_project_styles``)."""

    cancellable = True

    def __init__(
        self,
        project: Project,
        *,
        overwrite_decided: bool = False,
        auto_approve: bool = True,
        scanner: Callable[..., list[Any]] | None = None,
    ) -> None:
        super().__init__()
        self.progress = Event(self)  # done, total, page
        self.finished = Event(self)  # boxes, cancelled
        self.project = project
        self.overwrite_decided = overwrite_decided
        self.auto_approve = auto_approve
        self._scanner = scanner

    def work(self) -> None:
        scanner = self._scanner
        if scanner is None:
            try:
                from .style_detector import scan_project_styles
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
    def __init__(self, project: Project, project_file: Path, output: Path, cover_page: int | None) -> None:
        super().__init__()
        self.finished = Event(self)  # path, report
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


class DeleteBookWorker(Job):
    """Send a book's project file (and its ``.bak``) to the Recycle Bin off the loop thread."""

    def __init__(self, project_file: Path, other_projects: list[Path], hwnd: int | None = None) -> None:
        super().__init__()
        self._project_file = Path(project_file)
        self._other_projects = [Path(p) for p in other_projects]
        self._hwnd = hwnd
        self.finished = Event(self)  # DeleteBookResult

    def work(self) -> None:
        result = delete_book_files(self._project_file, self._other_projects, hwnd=self._hwnd)
        self.finished.emit(result)


class ExportTrainingWorker(Job):
    cancellable = True

    def __init__(self, project: Project, pdf: Path, output: Path) -> None:
        super().__init__()
        self.progress = Event(self)  # done, total
        self.finished = Event(self)  # result, or None when cancelled
        self.project = project
        self.pdf = pdf
        self.output = output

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


class BugReportWorker(Job):
    def __init__(self, output: Path, description: str, **what: Any) -> None:
        super().__init__()
        self.finished = Event(self)  # result
        self.output = output
        self.description = description
        self.what = what

    def work(self) -> None:
        result: BugReportResult = create_bug_report(self.output, self.description, **self.what)
        self.finished.emit(result)


class UpdateCheckWorker(Job):
    """Silently checks GitHub Releases once per day on startup."""

    daemon = True

    def __init__(self, checker: Callable[[], RemoteRelease | None] | None = None) -> None:
        super().__init__()
        self.available = Event(self)  # release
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

    daemon = True

    def __init__(
        self,
        release: RemoteRelease,
        *,
        app_dir: Path | None = None,
        installer: Callable[..., Any] | None = None,
    ) -> None:
        super().__init__()
        self.installed = Event(self)  # result
        self.runtime_mismatch = Event(self)  # message, download_url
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

    daemon = True

    def __init__(self, zip_path: Path, summary: ReportSummary, *, cleanup_temp: bool = True) -> None:
        super().__init__()
        self.completed = Event(self)  # sent, queued, detail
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

    daemon = True

    def __init__(
        self,
        *,
        consent_granted: bool,
        install_id: str,
        last_corrections_sent: str,
        last_corrections_lines: int,
    ) -> None:
        super().__init__()
        self.completed = Event(self)  # flushed, remaining, new_corr_iso, new_corr_lines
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
