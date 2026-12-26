"""What happens by itself after a background job: open → scan → chapters → styles → review,
and "scan, then export". The window reports what each job found and does what ``next_step``
says; it decides nothing about the order."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .book_opening import has_scanned_pages
from .jobs import AnalyzeWorker, BulkWorker, ExportWorker, Job, OpenPdfWorker, OpenProjectWorker, StyleScanWorker
from .models import Project
from .review import scanned_count


@dataclass(frozen=True)
class AskRecreate:
    """The project file beside the PDF is corrupt: ask before starting a new one."""

    pdf: Path
    project_file: Path
    reason: str


@dataclass(frozen=True)
class Scan:
    pass


@dataclass(frozen=True)
class Export:
    output: Path
    cover: int | None


@dataclass(frozen=True)
class ReviewStyles:
    boxes: list[object]


@dataclass(frozen=True)
class FindChapters:
    pass


@dataclass(frozen=True)
class ScanStyles:
    pass


@dataclass(frozen=True)
class ShowBook:
    """The chain has ended; ``step`` is the screen to go to (``None``: stay)."""

    step: str | None = None


@dataclass(frozen=True)
class ExportEnded:
    pass


Step = AskRecreate | Scan | Export | ReviewStyles | FindChapters | ScanStyles | ShowBook | ExportEnded


class Workflow:
    def __init__(self) -> None:
        self.failed()

    def reset(self) -> None:
        """Nothing follows the running job: it was cancelled or the program is closing."""
        self._next: Step | None = None
        self._styles_after_chapters = False

    def failed(self) -> None:
        self.reset()
        self._scanned = 0

    def opened(self, scan: bool) -> None:
        self._next = Scan() if scan else None

    def corrupt_project(self, pdf: Path, project_file: Path, reason: str) -> None:
        self._next = AskRecreate(pdf, project_file, reason)

    def export_after_scan(self, output: Path, cover: int | None) -> None:
        self._next = Export(output, cover)

    def scanned(self, count: int, failed: int, cancelled: bool, auto_styles: bool) -> None:
        if cancelled:
            self.reset()
        elif (count or failed) and self._next is None:
            self._next = FindChapters()
            self._styles_after_chapters = auto_styles
            self._scanned = count

    def take_scanned_count(self) -> int:
        """Pages of the scan that led to this chapter search, for its message."""
        count, self._scanned = self._scanned, 0
        return count

    def styles_found(self, boxes: list[object]) -> None:
        self._next = ReviewStyles(boxes)

    def next_step(self, finished: Job | None, project: Project | None, page_count: int) -> Step | None:
        step, self._next = self._next, None
        if step is not None:
            return step
        if isinstance(finished, AnalyzeWorker) and self._styles_after_chapters:
            self._styles_after_chapters = False
            if project is not None and has_scanned_pages(project):
                return ScanStyles()
        if isinstance(finished, ExportWorker):
            return ExportEnded()
        if project is None:
            return None
        if isinstance(finished, (BulkWorker, AnalyzeWorker, StyleScanWorker)):
            return ShowBook("review" if 0 < page_count <= scanned_count(project) else None)
        if isinstance(finished, (OpenPdfWorker, OpenProjectWorker)):
            return ShowBook()
        return None
