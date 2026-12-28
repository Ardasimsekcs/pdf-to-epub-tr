"""The open book in the web interface: welcome and start screens, opening, scanning and
stopping. The order of the automatic steps is ``workflow.py``'s, the decisions about files
``book_opening.py``'s; this only asks, starts the jobs and describes the screen."""

from __future__ import annotations

import logging
import os
import threading
import time
import webbrowser
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from .. import project_store
from ..book_opening import (
    apply_new_book_defaults,
    is_projects_pdf,
    needs_first_scan,
    project_file_for,
    relink_pdf,
    save_as_target,
)
from ..book_removal import DeleteBookResult, files_to_delete
from ..converter import ConvertError, cover_page_of, failed_pages_message, safe_filename
from ..jobs import (
    AnalyzeWorker,
    BulkWorker,
    DeleteBookWorker,
    ExportTrainingWorker,
    ExportWorker,
    Job,
    OpenPdfWorker,
    OpenProjectWorker,
    SaveWorker,
    StyleScanWorker,
    TelemetryMaintenanceWorker,
    TelemetrySendWorker,
    language_resources,
    pdf_page_refs,
    user_message,
)
from ..models import Project, StyleStatus
from ..names import SafeWordFilter, build_safe_word_filter
from ..paths import APP_NAME, log_dir, manual_pdf_path, reveal_in_file_manager
from ..pipeline import PageRef
from ..project_store import PROJECT_SUFFIX, LoadResult
from ..review import format_eta, pending_text, review_stats, scanned_count
from ..startup import AskConsent, Crashed, Notice, UpdateFellBack, crash_report, startup_notices
from ..text_flow import TocComparison
from ..training_export import TrainingExportResult, reviewed_pages
from ..workflow import AskRecreate, Export, FindChapters, Scan, ScanStyles, ShowBook, Workflow
from .chapters import ChaptersScreen
from .check import ACTIONS, QUIET, CheckScreen
from .export import ExportScreen
from .find import FindScreen
from .layout import LayoutScreen
from .report import ReportScreen
from .settings import SettingsScreen
from .shell import Api, Shell, Window
from .template import TemplateScreen
from .terms import TermsScreen
from .update import UpdateScreen

log = logging.getLogger(__name__)

AUTOSAVE_S = 120.0
FLUSH_WAIT_S = 2.0
"""A page that does not answer must not keep the user from closing the window."""
PDF_FILES = "PDF (*.pdf)"
BOOK_FILES = f"PDF ya da EPUBArchiver projesi (*.pdf;*{PROJECT_SUFFIX})"
PROJECT_FILES = f"EPUBArchiver projesi (*{PROJECT_SUFFIX})"
MANUAL_URL = "https://github.com/Ardasimsekcs/pdf-to-epub-tr/blob/main/KULLANIM.md"
TOOLS = frozenset({"terms", "find", "template", "settings", "report", "update"})
"""Screens opened from the menu; "Geri" returns to where the user was."""
_BOOK_JOBS = (BulkWorker, AnalyzeWorker, StyleScanWorker, ExportWorker)


class BookShell(Shell):
    def __init__(self, settings: Any, window: Window, on_tick: Callable[[], None] = lambda: None) -> None:
        super().__init__(settings, window, on_tick)
        self.project: Project | None = None
        self.project_file: Path | None = None
        self.refs: dict[int, PageRef] = {}
        self.workflow = Workflow()
        self.check: CheckScreen | None = None
        self.screens: dict[str, ExportScreen | ChaptersScreen | LayoutScreen | TermsScreen | FindScreen | TemplateScreen] = {}
        """What can be opened beside the text of the book."""
        self.update = UpdateScreen(self)
        self.tools: dict[str, SettingsScreen | ReportScreen | UpdateScreen] = {
            "settings": SettingsScreen(self),
            "report": ReportScreen(self),
            "update": self.update,
        }
        """What can also be opened without a book."""
        self._way: list[str] = []
        """The screens "Geri" goes back through, from a screen of ``TOOLS``."""
        self.failed_pages: set[int] = set()
        self._back_to = ""
        """The screen to return to when the running jobs have ended."""
        self.epub = ""
        """The last EPUB made from this book."""
        self.exported = False
        """Nothing has changed since then."""
        self.style_scanned = False
        self._safe_words: SafeWordFilter | None = None
        self._read_through = False
        """The last scan reached the end; pages that failed do not keep the user from the text."""
        self._held: list[tuple[str, list[Any]]] = []
        self._flush = 0
        self._flush_then: Callable[[], None] = lambda: None
        self.screen = "start"
        self._message = ""
        self._welcome = {"intro": False, "consent": False}
        self._notices: Iterator[Notice] = iter(())
        self._first_file: Path | None = None
        self._report_first = False
        """The user wants to tell about an update that could not be opened."""
        self._dirty_since = 0.0
        self._toc: TocComparison | None = None
        self._phase = ""
        self._skipped = 0
        """Pages read before this run."""
        self._done = self._total = 0
        self._started: tuple[float, int] | None = None

    # --- the screen

    def state(self) -> dict[str, object]:
        look = [self.settings.colour, self.settings.theme]
        stoppable = {"stoppable": True} if isinstance(self.job, ExportTrainingWorker) else {}
        return self._screen_state() | {"book": bool(self.screens), "look": look} | stoppable

    def _screen_state(self) -> dict[str, object]:
        if self.screen == "welcome":
            return {"screen": "welcome", **self._welcome}
        if self.screen in self.tools:
            title = self._title() if self.project is not None else APP_NAME
            return {"screen": self.screen, "busy": self._message, "title": title} | self.tools[self.screen].state()
        if self.screen == "start" or self.project is None:
            new = {"update": self.update.offered} if self.update.offered else {}
            return {"screen": "start", "busy": self._message, "books": self._books()} | new
        if self.screen == "check" and self.check is not None:
            state = self.check.state()
            return {"screen": "check", "busy": self._message, "title": self._title(), **state, "info": f"{state['info']} · {self._saved()}"}
        if self.screen in self.screens:
            shared = {"screen": self.screen, "busy": self._message, "title": self._title(), "info": self._saved()}
            return shared | self.screens[self.screen].state()
        return {
            "screen": "scan",
            "busy": self._message,
            "title": self._title(),
            "info": f"{len(self.refs)} sayfa",
            **self._scan_state(self.project),
        }

    def _saved(self) -> str:
        if isinstance(self.job, SaveWorker):
            return "Kaydediliyor…"
        return "Kaydedilmemiş değişiklik var" if self.dirty else "Kaydedildi"

    def _title(self) -> str:
        assert self.project is not None
        return self.project.metadata.title or Path(self.project.pdf_path).stem

    def show_title(self) -> None:
        self.window.set_title(f"{self._title()} — {APP_NAME}")

    def _books(self) -> list[dict[str, object]]:
        summaries = self.settings.recent_summaries()
        books: list[dict[str, object]] = []
        for path in map(Path, self.settings.recent_projects):
            if not path.is_file():
                continue
            known = summaries.get(str(path), {})
            books.append(
                {
                    "path": str(path),
                    "title": known.get("title") or path.name.removesuffix(PROJECT_SUFFIX),
                    "pending": known.get("pending", ""),
                    "epub": Path(known.get("epub") or "yok").is_file(),
                    "action": "Sürdür" if self._unfinished(path) else "Devam et",
                }
            )
        return books

    def _unfinished(self, project_file: Path) -> bool:
        return self.settings.recent_summaries().get(str(project_file), {}).get("step", "scan") == "scan"

    def _scan_state(self, project: Project) -> dict[str, object]:
        running = isinstance(self.job, _BOOK_JOBS)
        pages = len(self.refs)
        if running:
            can_stop = self.job is not None and self.job.cancellable
            stopping = self.closing or (self.job is not None and self.job.cancelled)
            reading = isinstance(self.job, BulkWorker)
            return {
                "running": True,
                "stopping": stopping,
                "phase": "Durduruluyor…" if stopping else self._phase,
                "done": self._done,
                "total": self._total,
                "eta": "" if stopping else self._eta(),
                "notes": [] if reading else self._found(project),
                "hint": "Eldeki sayfalar bitince kaydedilip durulacak."
                if stopping and reading
                else "Programı kapatabilirsin; kaldığın yerden devam eder."
                if reading
                else "",
                "look": False,
                "button": "Taramayı durdur" if can_stop else "",
            }
        scanned = scanned_count(project)
        finished = 0 < pages <= scanned
        return {
            "running": False,
            "stopping": False,
            "phase": "Tarama bitti" if finished else "Tarama durdu" if scanned else "Taramaya hazır",
            "done": scanned,
            "total": pages,
            "eta": "",
            "notes": self._found(project) if finished else [],
            "hint": "",
            "look": scanned > 0 and not self.busy,
            "button": "" if finished or self.busy else "Taramayı sürdür" if scanned else "Taramayı başlat",
        }

    def _found(self, project: Project) -> list[str]:
        notes = [f"✓ {scanned_count(project)} sayfa okundu"]
        if project.chapters and not isinstance(self.job, AnalyzeWorker):
            notes.append(f"✓ {len(project.chapters)} bölüm bulundu")
            if self._toc is not None and self._toc.warning:
                notes.append(f"⚠ {self._toc.warning}")
        return notes

    def _eta(self) -> str:
        if self._started is None or not self._total:
            return ""
        since, first = self._started
        elapsed, progressed = time.monotonic() - since, self._done - first
        if progressed < 2 or elapsed <= 0.5 or self._done >= self._total:
            return "Kalan süre hesaplanıyor…" if self._done < self._total else ""
        text = format_eta(elapsed / progressed * (self._total - self._done))
        return "Y" + text.removeprefix("y")

    def _start_phase(self, phase: str, done: int = 0, total: int = 0) -> None:
        self._phase, self._done, self._total = phase, done, total
        self._started = (time.monotonic(), done) if total else None

    # --- when the program opens

    def open(self, first_file: Path | None) -> None:
        self._first_file = first_file
        self._notices = startup_notices(self.settings)
        self.refresh()
        self._next_notice()

    def _next_notice(self, _key: str = "") -> None:
        notice = next(self._notices, None)
        if isinstance(notice, UpdateFellBack):
            self.ask(
                "Güncelleme açılamadı",
                f"Güncelleme ({notice.failed_version}) açılamadı, önceki sürüm kullanılıyor. Lütfen geliştiriciye bildir.",
                [("report", "Hata bildir"), ("ok", "Tamam")],
                self._fallback_answered,
                cancel="ok",
                primary="ok",
            )
        elif isinstance(notice, Crashed):
            self.ask(
                "Önceki oturumda çökme algılandı",
                "EPUBArchiver son kullanımda beklenmedik şekilde kapandı.\n\n"
                "Kişisel yolları maskelenmiş çökme günlüğü geliştiriciye gönderilsin mi?",
                [("no", "Hayır"), ("yes", "Evet, gönder")],
                self._crash_answered,
                cancel="no",
            )
        elif notice is not None:
            consent = isinstance(notice, AskConsent)
            self._welcome = {"intro": not self.settings.welcome_shown, "consent": consent}
            self.screen = "welcome"
            self.refresh()
        else:
            self._opened()

    def _fallback_answered(self, key: str) -> None:
        self._report_first = key == "report"
        self._next_notice()

    def _crash_answered(self, key: str) -> None:
        report = crash_report(self.settings.install_id) if key == "yes" else None
        if report is not None:
            job = TelemetrySendWorker(*report)
            job.completed.connect(self.report_sent)
            self.start_background(job)
        self._next_notice()

    def report_sent(self, sent: bool, queued: bool, detail: str) -> None:
        if sent:
            self.notice("Rapor gönderildi. Teşekkürler!")
        elif queued:
            self.notice("İnternet bağlantısı yok; rapor sonra yeniden gönderilecek.")
        else:
            log.info("Rapor gönderilemedi: %s", detail)

    def welcomed(self, allowed: bool) -> None:
        """The introduction and the consent question share one screen (mockup 01)."""
        if self.screen != "welcome":
            return
        if self._welcome["consent"]:
            self.settings.telemetry_consent = allowed
            self.settings.telemetry_consent_asked = True
        self.settings.welcome_shown = True
        self.screen = "start"
        self.refresh()
        self._next_notice()

    def _opened(self) -> None:
        if self.settings.telemetry_consent:
            job = TelemetryMaintenanceWorker(
                consent_granted=True,
                install_id=self.settings.install_id,
                last_corrections_sent=self.settings.last_corrections_sent,
                last_corrections_lines=self.settings.last_corrections_lines,
            )
            job.completed.connect(self._reports_flushed)
            self.start_background(job)
        self.update.check_today()
        if self._report_first:
            self.go("report")
        elif self._first_file is not None:
            self.open_file(self._first_file)

    def _reports_flushed(self, _flushed: int, _remaining: int, sent_iso: str, sent_lines: int) -> None:
        if sent_iso:
            self.settings.last_corrections_sent = sent_iso
            self.settings.last_corrections_lines = sent_lines

    def show_manual(self) -> None:
        manual = manual_pdf_path()
        try:
            if manual is not None:
                os.startfile(manual)
                return
        except OSError:
            log.warning("Kılavuz açılamadı: %s", manual, exc_info=True)
        self.ask(
            "Kullanım kılavuzu açılamadı",
            "Kılavuz bu bilgisayarda açılamadı. İnternetten okuyabilirsin.",
            [("no", "Kapat"), ("web", "İnternette aç")],
            lambda key: webbrowser.open(MANUAL_URL) if key == "web" else None,
            cancel="no",
            primary="web",
        )

    def show_logs(self) -> None:
        folder = log_dir()
        try:
            folder.mkdir(parents=True, exist_ok=True)
            os.startfile(folder)
        except OSError:
            log.warning("Günlük klasörü açılamadı", exc_info=True)
            self.error(f"Günlük klasörü açılamadı:\n{folder}")

    def export_training(self) -> None:
        project, project_file = self.project, self.project_file
        if project is None or project_file is None or not self.screens:
            return
        if not reviewed_pages(project):
            self.error(
                "Önce doğruluğundan emin olduğun sayfaları Sayfa düzeni ekranında “Sayfa tamam” ile işaretle.",
                "Gözden geçirilmiş sayfa yok",
            )
            return
        pdf = Path(project.pdf_path)
        if not pdf.is_file():
            self.error("Kitabın PDF'i yerinde bulunamadı.")
            return

        def write(path: Path) -> None:
            if self.project is not project or self.busy:
                return
            job = ExportTrainingWorker(project, pdf, path if path.suffix.lower() == ".zip" else path.with_name(path.name + ".zip"))
            job.progress.connect(self._training_page)
            job.finished.connect(lambda result: self.when_idle(lambda: self._training_done(result)))
            self.start_work(job, "Eğitim verisi hazırlanıyor… (Esc durdurur)")

        self.choose_target(
            f"{safe_filename(self._title())}_egitim_verisi.zip",
            "ZIP arşivi (*.zip)",
            lambda path: self.when_idle(lambda: write(path)),
            str(project_file.parent),
        )

    def _training_page(self, done: int, total: int) -> None:
        self._message = f"Eğitim verisi hazırlanıyor: {done} / {total} sayfa (Esc durdurur)"
        self.refresh()

    def _training_done(self, result: TrainingExportResult | None) -> None:
        if result is None:
            self.notice("Eğitim verisi durduruldu.")
        else:
            self.notice(f"Eğitim verisi kaydedildi: {result.page_count} sayfa, {result.line_count} satır.")

    def go_home(self) -> None:
        """Back to the start screen; the book is put away."""
        if isinstance(self.job, SaveWorker):
            self.when_idle(self.go_home)
        elif self.project is not None and self._can_open():
            self.if_saved(self._put_away)

    def _put_away(self) -> None:
        if not self.dirty:  # otherwise the user has just thrown the changes away
            self._remember()
        self._close_check()
        self.project = self.project_file = None
        self.refs = {}
        self.dirty = False
        self.screen = "start"
        self.window.set_title(APP_NAME)
        self.refresh()

    # --- opening

    def _can_open(self) -> bool:
        return not (self.busy or self.asking or self.closing or self.screen == "welcome")

    def pick(self, file_type: str) -> None:
        if self._can_open():
            self.choose_file(file_type, self.open_file)

    def open_file(self, path: Path) -> None:
        if path.name.lower().endswith(PROJECT_SUFFIX):
            self.open_project(path)
        elif path.suffix.lower() == ".pdf":
            self.open_pdf(path)
        elif self._can_open():
            self.error(f"Açılamayan dosya türü: {path.name}")

    def open_dropped(self, path: Path) -> None:
        if self.busy:
            self.notice("Süren iş bitince yeni bir kitap açabilirsin.")
        else:
            self.open_file(path)

    def open_recent(self, path: str) -> None:
        if path in {str(Path(p)) for p in self.settings.recent_projects}:
            self.open_project(Path(path), resume=self._unfinished(Path(path)))

    def _recent_title(self, target: Path) -> str:
        known = next((v for k, v in self.settings.recent_summaries().items() if Path(k) == target), {})
        return known.get("title") or target.name.removesuffix(PROJECT_SUFFIX)

    def remove_recent(self, path: str) -> None:
        if self.screen != "start" or not self._can_open():
            return
        if path not in {str(Path(p)) for p in self.settings.recent_projects}:
            return
        target = Path(path)
        title = self._recent_title(target)
        self.settings.remove_recent(path)
        self.refresh()
        self.notice(f"“{title}” listeden kaldırıldı. Dosyaları yerinde duruyor.")

    def delete_recent(self, path: str) -> None:
        if self.screen != "start" or not self._can_open():
            return
        if path not in {str(Path(p)) for p in self.settings.recent_projects}:
            return
        target = Path(path)
        title = self._recent_title(target)
        if not target.exists():
            self.settings.remove_recent(path)
            self.refresh()
            self.notice(f"“{title}” dosyası zaten yok; listeden kaldırıldı.")
            return
        targets = files_to_delete(target)
        if not targets:
            self.error("Bu proje dosyası silinemedi.", "Silinemedi")
            return
        file_lines = "\n".join(f"• {item.name}" for item in targets)
        message = (
            f"Şu dosyalar Geri Dönüşüm Kutusu'na gönderilecek:\n"
            f"{file_lines}\n"
            f"Klasör: {target.parent}\n\n"
            f"Bu kitabın tarama ve düzeltmeleri gider. PDF ve EPUB dosyaların yerinde durur.\n"
            f"Bu yerde Geri Dönüşüm Kutusu yoksa Windows kalıcı silmeden önce ayrıca sorar."
        )
        self.ask(
            f"“{title}” silinsin mi?",
            message,
            [("no", "Vazgeç"), ("yes", "Sil")],
            lambda key: self._delete_confirmed(key, path, title),
            cancel="no",
        )

    def _delete_confirmed(self, key: str, path: str, title: str) -> None:
        if key != "yes":
            return
        if self.screen != "start" or not self._can_open():
            return
        if path not in {str(Path(p)) for p in self.settings.recent_projects}:
            return
        target = Path(path)
        others = [Path(p) for p in self.settings.recent_projects if Path(p) != target]
        hwnd = getattr(self.window, "hwnd", None)
        job = DeleteBookWorker(target, others, hwnd=hwnd)
        job.finished.connect(lambda result: self._book_deleted(path, title, result))
        self._message = f"“{title}” siliniyor…"
        self.start_job(job)
        self.refresh()

    def _book_deleted(self, path: str, title: str, result: DeleteBookResult) -> None:
        if result.status in ("deleted", "already_gone", "partial"):
            self.settings.remove_recent(path)
        self.work_done()
        if result.status == "deleted":
            self.notice(f"“{title}” silindi. PDF ve EPUB yerinde duruyor.")
        elif result.status == "already_gone":
            self.notice(f"“{title}” dosyası zaten yok; listeden kaldırıldı.")
        elif result.status == "partial":
            names = ", ".join(p.name for p in result.remaining)
            self.notice(f"“{title}” listeden kaldırıldı, ancak şu dosya silinemedi: {names}.")
        elif result.status == "failed":
            self.error(result.error or "Proje dosyası silinemedi.", "Silinemedi")

    def show_epub(self, path: str) -> None:
        epub = self.settings.recent_summaries().get(path, {}).get("epub")
        if epub:
            reveal_in_file_manager(Path(epub))

    def open_pdf(self, pdf: Path) -> None:
        if self._can_open():
            self.if_saved(lambda: self._start_opening_pdf(pdf.resolve()))

    def _start_opening_pdf(self, pdf: Path) -> None:
        job = OpenPdfWorker(pdf, project_file_for(pdf))
        job.finished.connect(self._pdf_opened)
        job.corrupt_project.connect(self.workflow.corrupt_project)
        self._message = f"PDF açılıyor: {pdf.name}…"
        self.start_job(job)
        self.refresh()

    def _pdf_opened(self, project: Project, project_file: Path, refs: dict[int, PageRef], is_new: bool) -> None:
        if is_new:
            apply_new_book_defaults(project, self.settings)
        self._use(project, project_file, refs, scan=needs_first_scan(project, refs, is_new))

    def open_project(self, project_file: Path, resume: bool = False) -> None:
        """``resume``: go on reading the pages that are left, without another click."""
        if self._can_open():
            self.if_saved(lambda: self._start_opening_project(project_file, resume))

    def _start_opening_project(self, project_file: Path, resume: bool) -> None:
        job = OpenProjectWorker(project_file)
        job.finished.connect(lambda loaded, path, refs: self._project_opened(loaded, path, refs, resume))
        self._message = f"Kitap açılıyor: {project_file.name.removesuffix(PROJECT_SUFFIX)}…"
        self.start_job(job)
        self.refresh()

    def _project_opened(self, loaded: LoadResult, project_file: Path, refs: dict[int, PageRef] | None, resume: bool) -> None:
        project = loaded.project
        if not loaded.pdf_found:
            self.ask(
                "PDF bulunamadı",
                f"Kitabın PDF'i bulunamadı:\n{loaded.pdf_abspath}\n\nPDF'in yeni yerini gösterir misin?",
                [("no", "Vazgeç"), ("pick", "PDF'i göster")],
                lambda key: self.choose_file(
                    PDF_FILES, lambda pdf: self._pdf_found(project, project_file, pdf, resume), str(project_file.parent)
                )
                if key == "pick"
                else None,
                cancel="no",
                primary="pick",
            )
        elif loaded.hash_matches is False:
            self.ask(
                "PDF değişmiş",
                "PDF dosyası bu kitaba başlandıktan sonra değişmiş. Sayfa sırası farklıysa taranmış metin yanlış "
                "sayfalara düşebilir.\n\nYine de açılsın mı?",
                [("no", "Vazgeç"), ("yes", "Yine de aç")],
                lambda key: self._use(project, project_file, refs, scan=resume) if key == "yes" else None,
                cancel="no",
            )
        else:
            self._use(project, project_file, refs, scan=resume)

    def _pdf_found(self, project: Project, project_file: Path, pdf: Path, resume: bool) -> None:
        if not self._can_open():
            return

        def use() -> None:
            relink_pdf(project, pdf)
            self._use(project, project_file, None, scan=resume, dirty=True)

        if is_projects_pdf(project, pdf):
            use()
        else:
            self.ask(
                "Farklı PDF",
                "Seçilen PDF bu kitabın PDF'i değil gibi görünüyor. Yine de kullanılsın mı?",
                [("no", "Vazgeç"), ("yes", "Yine de kullan")],
                lambda key: use() if key == "yes" else None,
                cancel="no",
            )

    def _use(
        self, project: Project, project_file: Path, refs: dict[int, PageRef] | None, *, scan: bool, dirty: bool = False
    ) -> None:
        pdf = Path(project.pdf_path)
        if refs is None:
            try:
                refs = pdf_page_refs(pdf, project)
            except ConvertError as exc:
                self.error(str(exc))
                return
        self._close_check()
        self.project, self.project_file, self.refs = project, project_file, refs
        self._read_through = False
        self.dirty = dirty
        self._dirty_since = time.monotonic()
        self._toc = None
        self.style_scanned = False
        self.failed_pages = set()
        self._back_to = ""
        known = self.settings.recent_summaries().get(str(project_file), {})
        self.epub = known.get("epub", "")
        self.exported = known.get("step") == "export" and Path(self.epub or "yok").is_file() and not dirty
        self.screen = "scan"
        self.settings.last_project = str(project_file)
        self.settings.last_dir = str(pdf.parent)
        self.settings.add_recent(str(project_file))
        self._remember()
        self.show_title()
        scan = scan and scanned_count(project) < len(refs)
        if self.busy:  # still inside the opening job: it goes on when that job has ended
            self.workflow.opened(scan)
        elif scan:
            self.scan()
        else:
            self._show_check()
        self.refresh()

    def _show_check(self) -> None:
        if self.project is None:
            return
        scanned = scanned_count(self.project)
        if not scanned or (scanned < len(self.refs) and not self._read_through):
            return
        if self.check is not None:
            self.check.reload()
            back, self._back_to = self._back_to, ""
            if back:
                self.show_screen(back)
            else:
                self.show_text()
            return
        self.check = CheckScreen(self, self.project, self.refs, self.known_words(self.project))
        self.screen = "check"
        self.check.open()
        self.screens = {
            "export": ExportScreen(self, self.project, self.check),
            "chapters": ChaptersScreen(self, self.project, self.check),
            "layout": LayoutScreen(self, self.project, self.check),
            "terms": TermsScreen(self, self.project, self.check),
            "find": FindScreen(self, self.project, self.check),
            "template": TemplateScreen(self, self.project, self.check),
        }

    def show_text(self) -> None:
        if self.check is not None:
            self.screen = "check"
            self.check.show()

    def show_screen(self, name: str) -> None:
        there = self.tools.get(name) or self.screens.get(name)
        if there is not None:
            if name in TOOLS:
                if self.screen not in TOOLS:
                    self._way = []
                if self.screen != name:
                    self._way.append(self.screen)
                if name in self._way:
                    del self._way[self._way.index(name) :]
            self.screen = name
            there.open()
        elif name == "scan":
            self.screen = "scan"
            self.refresh()

    def go(self, name: str) -> None:
        """From the menu of any screen."""
        if self.job is None or isinstance(self.job, SaveWorker):
            self.show_screen(name)

    def open_scene_break(self) -> None:
        """Open the scene-break dialog on Kontrol et (from the menu of any screen)."""
        if self.check is None or not (self.job is None or isinstance(self.job, SaveWorker)):
            return
        if self.screen != "check":
            self.screen = "check"
            self.check.show()
        self.check.open_scene_break()

    def back(self) -> None:
        if self.screen not in TOOLS or not (self.job is None or isinstance(self.job, SaveWorker)):
            return
        to = self._way.pop() if self._way else "start"
        there = self.tools.get(to) or self.screens.get(to)
        if to == "check":
            self.show_text()
        elif there is not None:
            self.screen = to
            there.open()
        else:
            self.screen = to
            self.refresh()

    def look(self) -> None:
        """From the scan screen to the text, even if some pages are not read yet."""
        if self.screen != "scan" or self.project is None or self.busy:
            return
        if self.check is not None:
            self.show_text()
        else:
            self._read_through = True
            self._show_check()

    def _close_check(self) -> None:
        self._held = []
        self._safe_words = None
        if self.check is not None:
            self.check.close()
            self.check = None
            self.screens = {}

    def known_words(self, project: Project, again: bool = False) -> SafeWordFilter:
        if self._safe_words is None or again:
            _, terms = language_resources()
            self._safe_words = build_safe_word_filter(project, terms)
        return self._safe_words

    def act(self, name: str, args: list[Any]) -> None:
        """Something the user did in the text. While a job works on the book it waits, so nothing typed is lost."""
        if self.job is not None and not isinstance(self.job, SaveWorker):
            self._held.append((name, args))
            return
        try:
            if self.check is not None and name in ACTIONS:
                getattr(self.check, name)(*args)
        finally:
            if name not in QUIET:
                self.send("ready")

    def _catch_up(self) -> None:
        held, self._held = self._held, []
        for name, args in held:
            try:
                self.act(name, args)
            except Exception as exc:  # the rest still has to follow
                log.exception("Bekleyen işlem yapılamadı: %s", name)
                self._unexpected(exc)

    def start_work(self, job: Job, message: str) -> None:
        """A job on the open book, while its screen stays."""
        self._message = message
        self.start_job(job)
        self.refresh()

    def work_done(self) -> None:
        """Before the result is told: the message of the job would take it away."""
        self._message = ""
        self.refresh()

    def tell(self, screen: str, name: str, args: list[Any]) -> None:
        """Something the user did on one of the other screens."""
        there = self.tools.get(screen) or self.screens.get(screen)
        if there is not None and self.screen == screen and name in there.actions:
            if self.job is None or isinstance(self.job, SaveWorker):
                getattr(there, name)(*args)

    def flush(self, then: Callable[[], None]) -> None:
        """Ask the page for text it has not sent yet, then go on."""
        self._flush += 1
        self._flush_then = then
        self.send("flush", self._flush)
        timer = threading.Timer(FLUSH_WAIT_S, self.loop.post, (self.flushed, self._flush))
        timer.daemon = True
        timer.start()

    def flushed(self, number: int) -> None:
        if number == self._flush:
            self._flush += 1
            self._flush_then()

    def _remember(self) -> None:
        """The line under the book on the start screen."""
        if self.project is None or self.project_file is None:
            return
        scanned, pages = scanned_count(self.project), len(self.refs)
        stats = review_stats(self.project, self.known_words(self.project), self.settings.low_conf, self._toc)
        if self.check is not None and self.check.page:
            self.settings.set_last_page(self.project.pdf_sha256, self.check.page)
        counted = self.check.waiting if self.check is not None else None
        if counted is None:
            counted = stats.pending_styles + stats.suspicious_words
        waiting = counted + stats.suspect_chapters
        exported = self.exported and scanned == pages
        if scanned < pages:
            pending = pending_text(stats, scanned, pages)
        elif exported:
            pending = "EPUB hazır"
        else:
            pending = f"{waiting} kontrol bekliyor" if waiting else "Aktarıma hazır"
        self.settings.set_recent_summary(
            str(self.project_file),
            self._title(),
            "scan" if scanned < pages else "export" if exported else "review",
            pending,
            self.epub,
        )

    # --- scanning

    def scan(self, again: list[int] | None = None) -> None:
        """The pages that are left, or these ``again``."""
        if self.project is None or self.project_file is None:
            return
        if isinstance(self.job, SaveWorker):
            self.when_idle(lambda: self.scan(again))
            return
        if self.busy:
            return
        if again is not None:
            self._back_to, self.screen = self.screen, "scan"
        self._skipped = 0 if again is not None else scanned_count(self.project)
        job = BulkWorker(self.project, self.project_file, again, again is not None, self.settings.workers)
        job.progress.connect(self._read)
        job.finished.connect(self._scanned)
        self._start_phase("Sayfalar okunuyor", self._skipped, len(self.refs) if again is None else len(again))
        self.start_job(job)
        self.refresh()

    def scan_rest(self) -> None:
        """From any screen of the book: the pages that are not read yet."""
        if self.project is None or not (self.job is None or isinstance(self.job, SaveWorker)):
            return
        if scanned_count(self.project) >= len(self.refs):
            self.notice("Bütün sayfalar okunmuş.")
            return
        self.screen = "scan"
        self.scan()

    def _read(self, done: int, _total: int, number: int) -> None:
        """The job counts only the pages of this run; the screen shows the whole book."""
        self._done = self._skipped + done
        self.failed_pages.discard(number)
        self.refresh()

    def _scanned(self, scanned: int, failed: list[int], cancelled: bool, saved: bool) -> None:
        if saved:
            self.dirty = False
        self.failed_pages.update(failed)
        if scanned and self.check is not None:
            self.check.undo_stack.clear()  # its words are not there any more
        self._read_through = self._read_through or not cancelled
        self._safe_words = None
        self.workflow.scanned(scanned, len(failed), cancelled, self.settings.auto_style_scan)
        if cancelled:
            self.notice(f"Tarama durdu; {scanned} sayfa okundu ve kaydedildi.")
        if failed and not self.closing:
            self.error(failed_pages_message(failed, exported=False), "Bazı sayfalar okunamadı")

    def _find_chapters(self) -> None:
        assert self.project is not None and self.project_file is not None
        job = AnalyzeWorker(self.project, self.project_file, silent=True)
        job.finished.connect(self._chapters_found)
        self._start_phase("Bölüm başlıkları bulunuyor")
        self.start_job(job)

    def find_chapters_again(self, job: AnalyzeWorker) -> None:
        if isinstance(self.job, SaveWorker):
            self.when_idle(lambda: self.find_chapters_again(job))
            return
        job.finished.connect(self._chapters_found)
        self._back_to = self.screen
        self.start_work(job, "Bölümler aranıyor…")

    def _chapters_found(self, report: str, _silent: bool, toc: object) -> None:
        log.info("Bölümler arandı:\n%s", report)
        self.dirty = False
        if self.check is not None:
            self.check.undo_stack.clear()  # it knows the chapters by their number
        self._toc = toc if isinstance(toc, TocComparison) else None
        self.workflow.take_scanned_count()

    def _scan_styles(self) -> None:
        assert self.project is not None
        job = StyleScanWorker(self.project, auto_approve=self.settings.auto_approve_styles)
        job.progress.connect(self._style_page)
        job.finished.connect(self._styles_scanned)
        self._start_phase("İtalik ve kalın yazılar bulunuyor", 0, 0)
        self.start_job(job)

    def _style_page(self, done: int, total: int, _number: int) -> None:
        if not self._total:
            self._started = (time.monotonic(), done)
        self._done, self._total = done, total
        self.refresh()

    def _styles_scanned(self, boxes: list[Any], cancelled: bool) -> None:
        self.style_scanned = self.style_scanned or not cancelled
        if boxes:
            self.changed()
        waiting = sum(1 for box in boxes if box.status is StyleStatus.PENDING)
        log.info("Stil taraması %s: %d bekleyen öbek", "iptal edildi" if cancelled else "tamamlandı", waiting)

    def find_styles(self) -> None:
        self.screen = "scan"
        self._scan_styles()
        self.refresh()

    # --- the EPUB

    def scan_and_export(self, output: Path) -> None:
        if self.busy or not self.screens:
            return
        self.workflow.export_after_scan(output, cover_page_of(self.project.metadata))
        self.screen = "scan"
        self.scan()

    def export_to(self, output: Path) -> None:
        """The screen stays as it is while the file is written."""
        if self.project is None or self.project_file is None or not self.screens or self.busy:
            return
        if output.suffix.lower() != ".epub":
            output = output.with_name(output.name + ".epub")
        log.info("EPUB dışa aktarma başladı: %s", output)
        self.screen = "export"
        job = ExportWorker(self.project, self.project_file, output, cover_page_of(self.project.metadata))
        job.finished.connect(self._exported)
        self.start_job(job)
        self.refresh()

    def _exported(self, path: str, report: str) -> None:
        log.info("EPUB kaydedildi: %s\n%s", path, report)
        self.dirty = False
        self.epub, self.exported = path, True
        if self.check is not None:
            self.check.reload()  # a book without chapters has got them now
        self._remember()

    # --- after each job

    def job_failed(self, message: str) -> None:
        self.workflow.failed()
        if isinstance(self.job, SaveWorker):
            self.changed()  # tried again after the next interval
            self.notice(f"Kitap kaydedilemedi: {message}")
            return
        if isinstance(self.job, _BOOK_JOBS):
            self.changed()
        super().job_failed(message)

    def job_ended(self, job: Job | None) -> None:
        self._message = ""
        step = self.workflow.next_step(job, self.project, len(self.refs))
        if isinstance(step, AskRecreate):
            self._ask_recreate(step)
        elif isinstance(step, Export):
            self.export_to(step.output)
        elif isinstance(step, Scan):
            self.scan()
        elif isinstance(step, FindChapters):
            self._find_chapters()
        elif isinstance(step, ScanStyles):
            self._scan_styles()
        elif isinstance(step, ShowBook):
            self._show_check()
            if isinstance(job, _BOOK_JOBS):
                self._remember()
                self._save_in_background()
        if self.job is None or isinstance(self.job, SaveWorker):
            self._catch_up()
        self.refresh()

    def _ask_recreate(self, step: AskRecreate) -> None:
        def recreate(key: str) -> None:
            if key != "new":
                return
            try:
                project_store.backup_corrupt_project(step.project_file)
            except OSError as exc:
                self.error(user_message(exc))
                return
            self.open_pdf(step.pdf)

        self.ask(
            "Kitabın kayıt dosyası bozuk",
            f"Bu PDF'in yanındaki kayıt dosyası bozuk ya da okunamadı:\n{step.project_file}\n\n"
            f"Ayrıntı: {step.reason}\n\nYeniden başlansın mı? (Eski dosya .bak olarak saklanır.)",
            [("no", "Vazgeç"), ("new", "Yeniden başla")],
            recreate,
            cancel="no",
        )

    # --- saving

    def changed(self) -> None:
        self.exported = False
        if not self.dirty:
            self.dirty = True
            self._dirty_since = time.monotonic()

    def tick(self) -> None:
        if self.dirty and time.monotonic() - self._dirty_since >= AUTOSAVE_S:
            self._save_in_background()

    def _save_in_background(self) -> None:
        if self.project is None or self.project_file is None or self.busy or not self.dirty:
            return
        job = SaveWorker(project_store.project_to_dict(self.project, self.project_file), self.project_file, quiet=True)
        self.dirty = False  # what is changed from now on is not in the snapshot
        self.start_job(job)
        self.refresh()

    save = _save_in_background

    def save_as(self) -> None:
        """From now on the book is kept in the new file; the old one stays as it was last saved."""
        project, project_file = self.project, self.project_file
        if project is None or project_file is None or not (self.job is None or isinstance(self.job, SaveWorker)):
            return

        def write(target: Path) -> None:
            if self.project is not project or self.job is not None:
                return
            job = SaveWorker(project_store.project_to_dict(project, target), target)
            job.finished.connect(lambda _file, _quiet: self._saved_as(target))
            self.dirty = False
            self.start_job(job)
            self.refresh()

        def chosen(path: Path) -> None:
            target = save_as_target(str(path))
            if target != path and target.exists():  # the dialog has only asked about the name without the suffix
                self.error(f"Bu adda bir kitap zaten var:\n{target.name}\n\nBaşka bir ad seç.", "Farklı kaydedilemedi")
            else:
                self.when_idle(lambda: write(target))

        self.choose_target(project_file.name, PROJECT_FILES, chosen, str(project_file.parent))

    def _saved_as(self, target: Path) -> None:
        self.project_file = target
        self.settings.last_project = str(target)
        self.settings.add_recent(str(target))
        self._remember()
        self.notice(f"Kitap farklı kaydedildi: {target.name}")

    def _close(self) -> None:
        if not self.busy and not self.dirty:
            self._remember()
        self._close_check()
        super()._close()

    def if_saved(self, then: Callable[[], None], otherwise: Callable[[], None] = lambda: None) -> None:
        self._catch_up()
        if self.check is not None:
            self.flush(lambda: self._ask_to_save(then, otherwise))
        else:
            self._ask_to_save(then, otherwise)

    def _ask_to_save(self, then: Callable[[], None], otherwise: Callable[[], None]) -> None:
        if not self.dirty or self.project is None or self.project_file is None:
            then()
            return
        project, project_file = self.project, self.project_file

        def decide(key: str) -> None:
            if key == "save":
                try:
                    project_store.save(project, project_file)
                except OSError as exc:
                    log.exception("Kitap kaydedilemedi")
                    self.error(user_message(exc))
                    otherwise()
                    return
                self.dirty = False
            if key == "cancel":
                otherwise()
            else:
                then()

        self.ask(
            "Kaydedilmemiş değişiklikler",
            "Kitapta kaydedilmemiş değişiklikler var. Kaydedilsin mi?",
            [("cancel", "Vazgeç"), ("discard", "Kaydetme"), ("save", "Kaydet")],
            decide,
            cancel="cancel",
            primary="save",
        )


class BookApi(Api):
    _shell: BookShell

    def welcomed(self, allowed: bool) -> None:
        self._shell.loop.post(self._shell.welcomed, bool(allowed))

    def pick_pdf(self) -> None:
        self._shell.loop.post(self._shell.pick, BOOK_FILES)

    def pick_project(self) -> None:
        self._shell.loop.post(self._shell.pick, PROJECT_FILES)

    def manual(self) -> None:
        self._shell.loop.post(self._shell.show_manual)

    def logs(self) -> None:
        self._shell.loop.post(self._shell.show_logs)

    def export_training(self) -> None:
        self._shell.loop.post(self._shell.export_training)

    def home(self) -> None:
        self._shell.loop.post(self._shell.go_home)

    def open_recent(self, path: str) -> None:
        self._shell.loop.post(self._shell.open_recent, str(path))

    def remove_recent(self, path: str) -> None:
        self._shell.loop.post(self._shell.remove_recent, str(path))

    def delete_recent(self, path: str) -> None:
        self._shell.loop.post(self._shell.delete_recent, str(path))

    def show_epub(self, path: str) -> None:
        self._shell.loop.post(self._shell.show_epub, str(path))

    def tell(self, screen: str, name: str, args: list[Any]) -> None:
        self._shell.loop.post(self._shell.tell, str(screen), str(name), list(args))

    def go(self, name: str) -> None:
        self._shell.loop.post(self._shell.go, str(name))

    def open_scene_break(self) -> None:
        self._shell.loop.post(self._shell.open_scene_break)

    def back(self) -> None:
        self._shell.loop.post(self._shell.back)

    def look(self) -> None:
        self._shell.loop.post(self._shell.look)

    def resume_scan(self) -> None:
        self._shell.loop.post(self._shell.scan)

    def scan_rest(self) -> None:
        self._shell.loop.post(self._shell.scan_rest)

    def act(self, name: str, args: list[Any]) -> None:
        self._shell.loop.post(self._shell.act, str(name), list(args))

    def typing(self) -> None:
        self._shell.loop.post(self._shell.changed)

    def flushed(self, number: int) -> None:
        self._shell.loop.post(self._shell.flushed, int(number))

    def save(self) -> None:
        self._shell.loop.post(self._shell.save)

    def save_as(self) -> None:
        self._shell.loop.post(self._shell.save_as)
