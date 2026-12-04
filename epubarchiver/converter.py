from __future__ import annotations

import logging
import os
import threading
import time
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf

from . import epub_builder, project_store, text_flow
from .models import BBox, Page, PageStatus, Project
from .pipeline import PageProcessor, PageRef, load_language_resources, page_refs
from .image_processing import PageImageCache, pdf_sha256
from .turkish import WordList

log = logging.getLogger(__name__)

ProgressCallback = Callable[[int, int, int], None]

_COVER_HEIGHT = 1600
_MAX_DEFAULT_WORKERS = 4


class ConvertError(RuntimeError):
    """A problem the user can act on (wrong file, mismatched project)."""


def default_workers() -> int:
    return max(1, min(_MAX_DEFAULT_WORKERS, (os.cpu_count() or 2) - 1))


@dataclass
class ConvertOptions:
    project_file: Path | None = None
    pages: tuple[int, int] | None = None
    title: str = ""
    author: str = ""
    cover_page: int | None = 1
    workers: int = field(default_factory=default_workers)
    rescan: bool = False
    save_interval: float = 60.0


@dataclass
class ConvertResult:
    epub: Path
    project_file: Path
    scanned: int
    page_count: int
    report: text_flow.AnalysisReport
    failed: list[int] = field(default_factory=list)


def default_project_file(output: Path) -> Path:
    return output.with_name(output.stem + ".epubproje.json")


def title_from_filename(pdf: Path) -> str:
    stem = pdf.stem.split("(")[0]
    return " ".join(stem.replace("_", " ").split()).strip(" .") or pdf.stem


def open_or_create_project(pdf: Path, project_file: Path, title: str = "", author: str = "") -> Project:
    if project_file.exists():
        loaded = project_store.load(project_file)
        project = loaded.project
        same_file = Path(loaded.pdf_abspath).resolve() == pdf.resolve()
        if not same_file and project.pdf_sha256 != pdf_sha256(pdf) or same_file and loaded.hash_matches is False:
            raise ConvertError(
                f"{project_file.name} başka bir PDF'e ait ({loaded.pdf_abspath}). "
                "Farklı bir proje dosyası verin ya da bu dosyayı silin."
            )
        if not same_file:
            log.info("PDF taşınmış: proje yolu %s olarak güncellendi", pdf)
            project.pdf_path = pdf.as_posix()
    else:
        project = project_store.new_project(pdf, title=title or title_from_filename(pdf), author=author)
    if title:
        project.metadata.title = title
    if author:
        project.metadata.author = author
    return project


def numbered_refs(doc: pymupdf.Document, project: Project, pages: tuple[int, int] | None) -> list[tuple[int, PageRef]]:
    """Project page numbers follow the whole PDF, so a page keeps its number (and its
    word ids) whatever range a run selects. ``pages`` is a 1-based inclusive PDF range."""
    refs = page_refs(doc, project.settings.split_spreads)
    numbered = [(i, ref) for i, ref in enumerate(refs, start=1)]
    if pages is None:
        return numbered
    first, last = pages
    return [(n, ref) for n, ref in numbered if first - 1 <= ref.pdf_index <= last - 1]


def scan_pages(
    project: Project,
    processor: PageProcessor,
    todo: list[tuple[int, PageRef, BBox | None]],
    workers: int,
    on_page: Callable[[Page], None],
    cancel: threading.Event | None = None,
) -> tuple[int, list[int]]:
    """OCR ``todo`` in parallel; pages are handed to ``on_page`` in completion order.
    Returns how many pages were processed (fewer if cancelled) and the numbers of pages
    that failed; one bad page does not stop the book."""
    if not todo:
        return 0, []
    done = 0
    failed: list[int] = []
    numbers: dict[Future[Page], int] = {}
    pending: set[Future[Page]] = set()
    queue = list(todo)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        while queue or pending:
            while queue and len(pending) < workers * 2 and not (cancel and cancel.is_set()):
                number, ref, roi = queue.pop(0)
                future = pool.submit(processor.process, ref, number, roi)
                numbers[future] = number
                pending.add(future)
            if not pending:
                break
            finished, pending = wait(pending, return_when=FIRST_COMPLETED)
            for future in finished:
                number = numbers.pop(future)
                try:
                    page = future.result()
                except Exception:
                    log.exception("Sayfa %d işlenemedi", number)
                    failed.append(number)
                    continue
                project.upsert_page(page)
                done += 1
                on_page(page)
    return done, sorted(failed)


def render_cover(doc: pymupdf.Document, page_number: int) -> bytes:
    page = doc[page_number - 1]
    zoom = _COVER_HEIGHT / max(1.0, page.rect.height)
    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), colorspace=pymupdf.csRGB, alpha=False)
    return pix.tobytes("jpeg", jpg_quality=85)


def prepare_project(
    pdf: Path,
    project_file: Path,
    options: ConvertOptions,
    progress: ProgressCallback | None = None,
    cancel: threading.Event | None = None,
) -> tuple[Project, list[int], int, list[int], WordList]:
    """Open or create the project and OCR every selected page that is not yet processed.
    Returns the project, the selected page numbers that exist in the project, how many
    pages were scanned, the pages that failed (retried on the next run) and the word list.

    The project file is saved on a timer, not per page: a whole book is tens of MB."""
    pdf = pdf.resolve()
    if not pdf.is_file():
        raise ConvertError(f"PDF bulunamadı: {pdf}")
    project = open_or_create_project(pdf, project_file, options.title, options.author)
    wordlist, terms = load_language_resources()
    with pymupdf.open(pdf) as doc:
        selected = numbered_refs(doc, project, options.pages)
        if not selected:
            raise ConvertError("Seçilen aralıkta sayfa yok.")
        existing = {p.number: p for p in project.pages}
        todo = [
            (n, ref, existing[n].roi if n in existing else None)
            for n, ref in selected
            if n not in existing or options.rescan and existing[n].status is not PageStatus.REVIEWED
        ]
        cache = PageImageCache(project.pdf_sha256)
        processor = PageProcessor(doc, project.settings, wordlist, terms, cache)
        lock = threading.Lock()
        counter = {"done": 0}
        last_save = [time.monotonic()]

        def on_page(page: Page) -> None:
            with lock:
                counter["done"] += 1
                if time.monotonic() - last_save[0] >= options.save_interval:
                    project_store.save(project, project_file)
                    last_save[0] = time.monotonic()
                if progress:
                    progress(counter["done"], len(todo), page.number)

        log.info("%s: %d sayfa seçildi, %d sayfa taranacak", pdf.name, len(selected), len(todo))
        try:
            scanned, failed = scan_pages(project, processor, todo, options.workers, on_page, cancel)
        finally:
            project_store.save(project, project_file)
    if failed:
        log.warning("%d sayfa işlenemedi: %s", len(failed), failed)
    present = {p.number for p in project.pages}
    return project, [n for n, _ in selected if n in present], scanned, failed, wordlist


def failed_pages_message(failed: list[int]) -> str:
    shown = ", ".join(map(str, failed[:10])) + ("…" if len(failed) > 10 else "")
    return f"{len(failed)} sayfa işlenemedi ({shown}); EPUB bu sayfalar olmadan üretildi. Tekrar çalıştırınca yalnız bunlar denenir."



def convert(
    pdf: Path,
    output: Path,
    options: ConvertOptions | None = None,
    progress: ProgressCallback | None = None,
    cancel: threading.Event | None = None,
) -> ConvertResult:
    options = options or ConvertOptions()
    pdf, output = Path(pdf), Path(output)
    project_file = options.project_file or default_project_file(output)
    project, numbers, scanned, failed, wordlist = prepare_project(pdf, project_file, options, progress, cancel)
    if cancel and cancel.is_set():
        raise ConvertError("İşlem iptal edildi; taranan sayfalar proje dosyasına kaydedildi.")
    report = text_flow.analyze(project, wordlist, numbers)
    project_store.save(project, project_file)
    document = text_flow.build_document(project, wordlist, numbers)
    if not any(section.blocks or section.title_lines for section in document.sections):
        raise ConvertError("Seçilen sayfalarda metin bulunamadı; EPUB üretilmedi.")
    cover = None
    if options.cover_page:
        with pymupdf.open(pdf) as doc:
            if not 1 <= options.cover_page <= doc.page_count:
                raise ConvertError(f"Kapak sayfası PDF'te yok: {options.cover_page}")
            cover = render_cover(doc, options.cover_page)
    epub_builder.build_epub(document, project.metadata, output, cover)
    return ConvertResult(epub=output, project_file=project_file, scanned=scanned, page_count=len(numbers), report=report, failed=failed)
