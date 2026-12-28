from __future__ import annotations

import copy
import logging
import os
import re
import threading
import time
from collections.abc import Callable, Iterable
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf

from . import epub_builder, project_store, text_flow
from .epub_template import EpubTemplate
from .models import BBox, Line, Metadata, Page, PageStatus, ParaStart, Project, Source, SourceKind
from .pipeline import PageProcessor, PageRef, load_language_resources, page_refs
from .image_processing import PDF_LOCK, PageImageCache, pdf_sha256
from .ocr import OcrError
from .ocr.postprocess import PostProcessor, TermDictionary, effective_terms_for_project
from .paths import active_terms_path
from .turkish import WordList, count_word_stems

log = logging.getLogger(__name__)

ProgressCallback = Callable[[int, int, int], None]

_COVER_HEIGHT = 1600
_MAX_DEFAULT_WORKERS = 4
NO_COVER = "yok"
PROJECT_COVER = -1
_LINE_MATCH = 0.5
_UNSAFE_FILENAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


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
    cover_page: int | None = PROJECT_COVER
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


def safe_filename(name: str, fallback: str = "kitap") -> str:
    cleaned = " ".join(_UNSAFE_FILENAME.sub(" ", name).split()).strip(" .")
    return cleaned or fallback


def open_or_create_project(pdf: Path, project_file: Path, title: str = "", author: str = "") -> Project:
    if project_file.exists():
        log.info("Mevcut proje dosyası açılıyor: %s (PDF: %s)", project_file.resolve(), pdf.resolve())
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
    with PDF_LOCK:
        refs = page_refs(doc, project.settings.split_spreads)
    numbered = [(i, ref) for i, ref in enumerate(refs, start=1)]
    if pages is None:
        return numbered
    first, last = pages
    return [(n, ref) for n, ref in numbered if first - 1 <= ref.pdf_index <= last - 1]


def _overlap(a: BBox, b: BBox) -> float:
    dx = min(a.x1, b.x1) - max(a.x0, b.x0)
    dy = min(a.y1, b.y1) - max(a.y0, b.y0)
    if dx <= 0 or dy <= 0:
        return 0.0
    return dy / max(1, min(a.height, b.height))


def carry_manual_marks(old: Page, new: Page) -> int:
    """Keep the paragraph starts the user forced when a page is read again: each
    forced line hands its mark to the new line that overlaps it most (at least half
    of the shorter line's height). Returns how many marks were carried."""
    carried = 0
    for line in old.lines:
        if line.para_start is ParaStart.AUTO:
            continue
        best = max(new.lines, key=lambda candidate: _overlap(line.bbox, candidate.bbox), default=None)
        if best is not None and _overlap(line.bbox, best.bbox) >= _LINE_MATCH:
            best.para_start = line.para_start
            carried += 1
    return carried


class _Stop:
    """The user's cancel, or a failure that dooms every remaining page."""

    def __init__(self, cancel: threading.Event | None) -> None:
        self.cancel = cancel
        self.fatal: str | None = None

    def is_set(self) -> bool:
        return self.fatal is not None or bool(self.cancel and self.cancel.is_set())


def scan_pages(
    project: Project,
    processor: PageProcessor,
    todo: list[tuple[int, PageRef, BBox | None]],
    workers: int,
    on_page: Callable[[Page], None],
    cancel: threading.Event | _Stop | None = None,
    on_error: Callable[[int, Exception], None] | None = None,
) -> tuple[int, list[int]]:
    """OCR ``todo`` in parallel; pages are handed to ``on_page`` in completion order.
    Returns how many pages were processed (fewer if cancelled) and the numbers of pages
    that failed; one bad page does not stop the book. A re-read page keeps the
    paragraph marks the user set on its previous version."""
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
                except Exception as exc:
                    log.exception("Sayfa %d işlenemedi", number)
                    failed.append(number)
                    if on_error is not None:
                        on_error(number, exc)
                    continue
                previous = project.page_by_number(number)
                if previous is not None:
                    carry_manual_marks(previous, page)
                project.upsert_page(page)
                done += 1
                on_page(page)
    return done, sorted(failed)


def render_cover(doc: pymupdf.Document, page_number: int) -> bytes:
    page = doc[page_number - 1]
    zoom = _COVER_HEIGHT / max(1.0, page.rect.height)
    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), colorspace=pymupdf.csRGB, alpha=False)
    return pix.tobytes("jpeg", jpg_quality=85)


@dataclass
class ScanResult:
    scanned: int
    failed: list[int]
    selected: list[int]
    saved: bool = False


def scan_project(
    project: Project,
    project_file: Path,
    pages: tuple[int, int] | None = None,
    numbers: Iterable[int] | None = None,
    rescan: bool = False,
    workers: int | None = None,
    progress: ProgressCallback | None = None,
    cancel: threading.Event | None = None,
    save_interval: float = 60.0,
    wordlist: WordList | None = None,
    terms: TermDictionary | None = None,
) -> ScanResult:
    """OCR every selected page that is not yet processed (all of them with ``rescan``,
    except pages the user reviewed, which keep their tokens). ``pages`` is a 1-based PDF
    range, ``numbers`` a set of project page numbers; both narrow the selection.

    The project file is saved on a timer, not per page: a whole book is tens of MB."""
    pdf = Path(project.pdf_path)
    if not pdf.is_file():
        raise ConvertError(f"PDF bulunamadı: {pdf}")
    if wordlist is None:
        wordlist, _ = load_language_resources()
    if terms is None:
        terms = effective_terms_for_project(project.book_terms, active_terms_path())
    wanted = set(numbers) if numbers is not None else None
    with PDF_LOCK:
        doc = pymupdf.open(pdf)
    try:
        selected = [(n, ref) for n, ref in numbered_refs(doc, project, pages) if wanted is None or n in wanted]
        if not selected:
            raise ConvertError("Seçilen aralıkta sayfa yok.")
        existing = {p.number: p for p in project.pages}
        todo = [
            (n, ref, existing[n].roi if n in existing else None)
            for n, ref in selected
            if n not in existing or existing[n].status is PageStatus.NEW or rescan and existing[n].status is not PageStatus.REVIEWED
        ]
        if not todo:
            log.info("%s: taranacak sayfa yok", pdf.name)
            return ScanResult(scanned=0, failed=[], selected=[n for n, _ in selected], saved=False)
        cache = PageImageCache(project.pdf_sha256)
        book_counts = count_word_stems(
            w.text
            for p in project.pages
            if p.status is not PageStatus.NEW
            for ln in p.lines
            for w in ln.words
        )
        processor = PageProcessor(
            doc,
            project.settings,
            wordlist,
            terms,
            cache,
            character_names=project.character_names,
            book_counts=book_counts or None,
        )
        stop = _Stop(cancel)
        engine_error: str | None = None
        try:
            _ = processor.engine
        except OcrError as exc:
            engine_error = str(exc)
            log.warning("OCR motoru kurulamadı: %s", exc)

        def on_error(number: int, exc: Exception) -> None:
            if engine_error is not None and isinstance(exc, OcrError):
                stop.fatal = engine_error

        lock = threading.Lock()
        counter = {"done": 0}
        last_save = [time.monotonic()]

        def on_page(page: Page) -> None:
            with lock:
                counter["done"] += 1
                if time.monotonic() - last_save[0] >= save_interval:
                    try:
                        project_store.save(project, project_file)
                    except OSError:
                        log.exception("Ara kayıt başarısız; tarama sürüyor, sonda yeniden denenecek")
                    last_save[0] = time.monotonic()
                if progress:
                    progress(counter["done"], len(todo), page.number)

        log.info("%s: %d sayfa seçildi, %d sayfa taranacak", pdf.name, len(selected), len(todo))
        started = time.monotonic()
        try:
            scanned, failed = scan_pages(project, processor, todo, workers or default_workers(), on_page, stop, on_error)
        finally:
            project_store.save(project, project_file)
        elapsed = time.monotonic() - started
        log.info(
            "%s: %d sayfa tarandı, %.1f sn, %d sayfa yeniden OCR",
            pdf.name,
            scanned,
            elapsed,
            processor.reocr_count,
        )
        if stop.fatal is not None:
            raise ConvertError(f"{stop.fatal} ({scanned} sayfa tarandı ve kaydedildi.)")
    finally:
        with PDF_LOCK:
            doc.close()
    if failed:
        log.warning("%d sayfa işlenemedi: %s", len(failed), failed)
    return ScanResult(scanned=scanned, failed=failed, selected=[n for n, _ in selected], saved=True)


def prepare_project(
    pdf: Path,
    project_file: Path,
    options: ConvertOptions,
    progress: ProgressCallback | None = None,
    cancel: threading.Event | None = None,
) -> tuple[Project, list[int], int, list[int], WordList]:
    """Open or create the project and OCR the selected pages (see ``scan_project``).
    Returns the project, the selected page numbers that exist in the project, how many
    pages were scanned, the pages that failed (retried on the next run) and the word list."""
    pdf = pdf.resolve()
    if not pdf.is_file():
        raise ConvertError(f"PDF bulunamadı: {pdf}")
    project = open_or_create_project(pdf, project_file, options.title, options.author)
    wordlist, _ = load_language_resources()
    terms = effective_terms_for_project(project.book_terms, active_terms_path())
    result = scan_project(
        project,
        project_file,
        pages=options.pages,
        rescan=options.rescan,
        workers=options.workers,
        progress=progress,
        cancel=cancel,
        save_interval=options.save_interval,
        wordlist=wordlist,
        terms=terms,
    )
    present = {p.number for p in project.pages if p.status is not PageStatus.NEW}
    return project, [n for n in result.selected if n in present], result.scanned, result.failed, wordlist


def cover_page_of(metadata: Metadata) -> int | None:
    """``metadata.cover`` holds the PDF page used as cover: unset means page 1,
    ``"yok"`` no cover."""
    value = (metadata.cover or "").strip()
    if not value:
        return 1
    if value == NO_COVER:
        return None
    try:
        return max(1, int(value))
    except ValueError:
        return 1


def export_epub(
    project: Project,
    project_file: Path,
    output: Path,
    numbers: Iterable[int] | None = None,
    cover_page: int | None = 1,
    wordlist: WordList | None = None,
    reanalyze: bool = True,
) -> text_flow.AnalysisReport:
    """Analyse the processed pages (all of them unless ``numbers``), save the project
    and write the EPUB. Pass ``reanalyze=False`` to keep manually edited chapters."""
    if wordlist is None:
        wordlist, _ = load_language_resources()
    selected = sorted(numbers) if numbers is not None else [p.number for p in project.pages if p.status is not PageStatus.NEW]
    if reanalyze or not project.chapters:
        report = text_flow.analyze(project, wordlist, selected)
        pdf_file = Path(project.pdf_path)
        if pdf_file.is_file():
            text_flow.resolve_illustrated_titles(project, pdf_file, report=report, wordlist=wordlist)
    else:
        report = text_flow.AnalysisReport()
    project_store.save(project, project_file)
    document = text_flow.build_document(project, wordlist, selected)
    if not any(section.blocks or section.title_lines for section in document.sections):
        raise ConvertError("Seçilen sayfalarda metin bulunamadı; EPUB üretilmedi.")
    cover = None
    if cover_page:
        pdf = Path(project.pdf_path)
        if not pdf.is_file():
            raise ConvertError(f"PDF bulunamadı: {pdf}")
        with PDF_LOCK, pymupdf.open(pdf) as doc:
            if not 1 <= cover_page <= doc.page_count:
                raise ConvertError(f"Kapak sayfası PDF'te yok: {cover_page}")
            cover = render_cover(doc, cover_page)
    tpl = EpubTemplate.from_dict(project.settings.epub_template)
    epub_builder.build_epub(
        document,
        project.metadata,
        output,
        cover,
        scene_break_style=project.settings.scene_break_style,
        scene_break=project.settings.scene_break,
        template=None if tpl.is_default else tpl,
    )
    return report


def reapply_corrections(
    project: Project, wordlist: WordList, terms: TermDictionary, before: dict[int, list[Line]] | None = None
) -> int:
    """Run the word corrections (term dictionary, look-alikes, apostrophes) again on the
    stored text, without OCR. Returns the number of lines changed. A page holding hand-typed
    words is left alone; line ids, roles and paragraph marks stay as they are. ``before``
    receives the old lines of every page that changes."""
    post = PostProcessor(wordlist, terms)
    changed = 0
    for page in project.pages:
        if page.status is PageStatus.NEW or any(w.source is Source.MANUAL for ln in page.lines for w in ln.words):
            continue
        fresh = post.process_lines(page.lines, correct=page.source_kind is not SourceKind.DIGITAL)
        if len(fresh) != len(page.lines):
            log.warning("Sayfa %d: düzeltme satır sayısını değiştirdi, atlandı", page.number)
            continue
        touched = False
        for line, new in zip(page.lines, fresh):
            if [w.text for w in new.words] != [w.text for w in line.words]:
                if before is not None and not touched:
                    before[page.number] = copy.deepcopy(page.lines)
                line.words = new.words
                for number, word in enumerate(line.words, start=1):
                    word.id = f"{line.id}-w{number:03d}"
                changed += 1
                touched = True
    return changed


def failed_pages_message(failed: list[int], exported: bool = True) -> str:
    shown = ", ".join(map(str, failed[:10])) + ("…" if len(failed) > 10 else "")
    middle = " EPUB bu sayfalar olmadan üretildi." if exported else ""
    return f"{len(failed)} sayfa işlenemedi ({shown});{middle} Tekrar çalıştırınca yalnız bunlar denenir."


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
    if options.cover_page == PROJECT_COVER:
        cover = cover_page_of(project.metadata)
    else:
        cover = options.cover_page
        project.metadata.cover = NO_COVER if cover is None else str(cover)
    report = export_epub(project, project_file, output, numbers, cover, wordlist)
    return ConvertResult(epub=output, project_file=project_file, scanned=scanned, page_count=len(numbers), report=report, failed=failed)


def format_report(report: text_flow.AnalysisReport) -> str:
    lines = [
        f"Üstbilgi/altbilgi: {report.headers}, sayfa numarası: {report.page_numbers}, "
        f"süs satırı: {report.ornaments}, büyük ilk harf: {report.dropcaps}, sahne arası: {len(report.scene_breaks)}",
    ]
    if report.learned_pattern:
        lines.append(f"Öğrenilen başlık kalıbı: {report.learned_pattern}")
    if report.toc_comparison is not None:
        toc = report.toc_comparison
        pages_str = ", ".join(str(p) for p in toc.toc_pages)
        if toc.warning:
            lines.append(f"UYARI: {toc.warning} (içindekiler s.{pages_str})")
        else:
            lines.append(f"İçindekiler doğrulaması: {toc.expected_count}/{toc.found_count} bölüm eşleşti (s.{pages_str})")
        if toc.missing_entries:
            lines.append(f"İçindekilerde olup bulunamayanlar ({len(toc.missing_entries)}):")
            lines += [
                f"  - {e.title}" + (f" (s.{e.page_ref})" if e.page_ref is not None else "")
                for e in toc.missing_entries
            ]
        if toc.extra_chapter_ids:
            lines.append(f"İçindekilerde olmayan fazladan bölümler: {len(toc.extra_chapter_ids)}")
    lines.append(f"Bulunan bölümler ({len(report.chapters)}):")
    for chapter in report.chapters:
        number = "" if chapter.number is None else f"#{chapter.number} "
        lines.append(f"  s.{chapter.page:4d}  {'  ' * (chapter.level - 1)}{number}{chapter.title}")
    for label, items in (
        ("Ön madde sayıldı (bölüm değil)", report.front_matter),
        ("Arka kapak sayıldı (bölüm değil)", report.back_matter),
        ("Numara boşluğunu kapattığı için bölüm sayıldı", report.promoted),
    ):
        if items:
            lines.append(f"{label} ({len(items)}):")
            lines += [f"  s.{c.page:4d}  {c.title}" for c in items]
    gaps = report.numbering_gaps()
    if gaps:
        lines.append("Numara dizisindeki boşluklar (kaçırılmış olabilir): " + ", ".join(f"{a} → {b}" for a, b in gaps))
    if report.rejected:
        lines.append(f"Eşiğin hemen altında kalan adaylar ({len(report.rejected)}):")
        lines += [f"  s.{c.page:4d}  skor {c.score}  {c.title}" for c in report.rejected]
    return "\n".join(lines)
