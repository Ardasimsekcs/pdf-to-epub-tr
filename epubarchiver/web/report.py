"""The "Hata bildir" screen: what went wrong, with pictures of the page, sent or kept as a file.

Everything runs in the loop's thread."""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from ..bug_report import BugReportResult, default_report_filename
from ..jobs import BugReportWorker, TelemetrySendWorker
from ..paths import reveal_in_file_manager
from ..telemetry import ISSUE_TYPES, ReportSummary, detect_pdf_kind, load_telemetry_config
from ..text_flow import find_toc_pages

if TYPE_CHECKING:
    from .book import BookShell

ACTIONS = frozenset("step send save_file".split())
"""What the page may call."""


class ReportScreen:
    actions = ACTIONS

    def __init__(self, shell: BookShell) -> None:
        self.shell = shell
        self._toc: list[int] = []
        self._sent = 0
        """Goes up when the description has been used and is to be emptied."""

    def open(self) -> None:
        project = self.shell.project
        self._toc = [p.number for p in find_toc_pages(project.pages)] if project is not None else []
        self.shell.refresh()

    def state(self) -> dict[str, object]:
        check = self.shell.check
        return {"page": check.page_state() if check is not None else None, "toc": bool(self._toc), "sent": self._sent, "kinds": ISSUE_TYPES}

    def step(self, by: int) -> None:
        if self.shell.check is not None:
            self.shell.check.step_page(by)

    def _worker(self, output: Path, text: str, page: bool, near: bool, toc: bool) -> BugReportWorker:
        check = self.shell.check
        return BugReportWorker(
            output,
            text.strip(),
            project=self.shell.project,
            active_page=check.page if check is not None else None,
            include_page_image=page and check is not None,
            include_neighbor_pages=near,
            toc_pages=self._toc if toc else [],
        )

    def send(self, text: str, page: bool, near: bool, toc: bool, kind: str) -> None:
        if not text.strip():
            self.shell.notice("Önce sorunu kısaca anlat.")
            return
        if kind not in ISSUE_TYPES:
            self.shell.notice("Önce sorunun türünü seç.")
            return
        if load_telemetry_config() is None:
            self.shell.error(
                "Bu kurulumdan rapor gönderilemiyor. “Dosya olarak kaydet” ile kaydedip kendin paylaşabilirsin.",
                "Rapor gönderilemedi",
            )
            return
        summary = ReportSummary(
            report_type="hata",
            install_id=self.shell.settings.install_id,
            pdf_kind=detect_pdf_kind(self.shell.project),
            issue_type=kind,
            description=text.strip(),
        )

        def ready(result: BugReportResult) -> None:
            job = TelemetrySendWorker(result.path, summary)
            job.completed.connect(self.shell.report_sent)
            self.shell.start_background(job)
            self._sent += 1
            self.shell.when_idle(leave)

        def leave() -> None:
            self.shell.back()
            self.shell.notice("Rapor gönderiliyor…")

        target = Path(tempfile.mkdtemp(prefix="epubarchiver_send_")) / default_report_filename()
        worker = self._worker(target, text, page, near, toc)
        worker.finished.connect(ready)
        self.shell.start_work(worker, "Rapor hazırlanıyor…")

    def save_file(self, text: str, page: bool, near: bool, toc: bool, kind: str) -> None:
        project = self.shell.project
        if kind in ISSUE_TYPES:  # the file has no field of its own for it
            text = f"Sorun türü: {kind}\n\n{text}"

        def write(path: Path) -> None:
            if self.shell.job is not None or self.shell.project is not project:
                return
            output = path if path.suffix.lower() == ".zip" else path.with_name(path.name + ".zip")
            worker = self._worker(output, text, page, near, toc)
            worker.finished.connect(lambda result: self.shell.when_idle(lambda: self._saved(result)))
            self.shell.start_work(worker, "Rapor hazırlanıyor…")

        desktop = Path.home() / "Desktop"
        folder = self.shell.settings.last_dir or str(desktop if desktop.is_dir() else Path.home())
        self.shell.choose_target(
            default_report_filename(), "ZIP arşivi (*.zip)", lambda path: self.shell.when_idle(lambda: write(path)), folder
        )

    def _saved(self, result: BugReportResult) -> None:
        self.shell.ask(
            "Rapor hazır",
            f"Rapor kaydedildi:\n{result.path}",
            [("folder", "Klasörde göster"), ("ok", "Tamam")],
            lambda key: reveal_in_file_manager(result.path) if key == "folder" else None,
            cancel="ok",
            primary="ok",
        )
