"""Edits on chapters, page area, line roles and paragraph starts, returned as undoable commands.

Every ``..._command`` function returns ``None`` when there is nothing to change.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from pathlib import Path

import pymupdf

from .image_processing import PDF_LOCK
from .models import BBox, Chapter, Line, LineRole, Page, PageHalf, PageStatus, ParaStart, Project, Word
from .pipeline import PageRef
from .turkish import nfc
from .undo_commands import (
    AddChapterCommand,
    ChangeCallback,
    RenameChapterCommand,
    SetChapterLevelCommand,
    SetLineRoleCommand,
    SetParaStartCommand,
    SetReviewedCommand,
    SetRoiBatchCommand,
    SetRoiCommand,
)

MIN_ROI = 40
_HIT_PAD = 6
_PARA_CYCLE = {ParaStart.AUTO: ParaStart.FORCED_ON, ParaStart.FORCED_ON: ParaStart.FORCED_OFF, ParaStart.FORCED_OFF: ParaStart.AUTO}


def line_at(page: Page, x: float, y: float) -> Line | None:
    """The line under a point; when boxes overlap, the one whose centre is closest."""
    hits = [
        line
        for line in page.lines
        if line.words and line.bbox.x0 - _HIT_PAD <= x <= line.bbox.x1 + _HIT_PAD and line.bbox.y0 - _HIT_PAD <= y <= line.bbox.y1 + _HIT_PAD
    ]
    if not hits:
        return None
    return min(hits, key=lambda ln: abs((ln.bbox.y0 + ln.bbox.y1) / 2 - y))


def word_at(line: Line, x: float) -> Word | None:
    for word in line.words:
        if word.bbox.x0 - _HIT_PAD <= x <= word.bbox.x1 + _HIT_PAD:
            return word
    return None


def next_para_start(value: ParaStart) -> ParaStart:
    return _PARA_CYCLE[value]


def rename_chapter_command(
    project: Project, index: int, new_title: str, on_change: ChangeCallback | None = None
) -> RenameChapterCommand | None:
    cleaned = nfc(new_title.strip())
    if not cleaned or cleaned == project.chapters[index].title:
        return None
    return RenameChapterCommand(project, index, cleaned, on_change=on_change)


def chapter_level_command(
    project: Project, index: int, new_level: int, on_change: ChangeCallback | None = None
) -> SetChapterLevelCommand | None:
    target = 1 if new_level <= 1 else 2
    if project.chapters[index].level == target:
        return None
    return SetChapterLevelCommand(project, index, target, on_change=on_change)


def chapter_start(page: Page) -> tuple[Line, str]:
    """The line a chapter added on this page starts at, and its suggested title."""
    line = next(
        (ln for ln in page.lines if ln.words and ln.role in (LineRole.CHAPTER_TITLE, LineRole.BODY)),
        page.lines[0],
    )
    return line, line.plain_text()[:60] if line.words else f"Bölüm (s.{page.number})"


def add_chapter_command(
    project: Project, line: Line, title: str, level: int = 2, on_change: ChangeCallback | None = None
) -> AddChapterCommand | None:
    cleaned = nfc(title.strip())
    if not cleaned:
        return None
    chapter = Chapter(title=cleaned, start_line_id=line.id, level=1 if level <= 1 else 2)
    return AddChapterCommand(project, chapter, on_change=on_change)


def para_start_command(
    project: Project, page: Page, line_id: str, on_change: ChangeCallback | None = None
) -> SetParaStartCommand | None:
    line = next((ln for ln in page.lines if ln.id == line_id), None)
    if line is None:
        return None
    return SetParaStartCommand(project, page.number, line_id, next_para_start(line.para_start), on_change=on_change)


def line_role_command(
    project: Project, page: Page, line_id: str, role: LineRole, on_change: ChangeCallback | None = None
) -> SetLineRoleCommand | None:
    line = next((ln for ln in page.lines if ln.id == line_id), None)
    if line is None or (line.role is role and page.status is PageStatus.REVIEWED):
        return None
    return SetLineRoleCommand(project, page.number, line_id, role, on_change=on_change)


def toggle_reviewed_command(
    project: Project, page: Page, on_change: ChangeCallback | None = None
) -> SetReviewedCommand | None:
    if page.status is PageStatus.NEW:
        return None
    new_status = PageStatus.PROCESSED if page.status is PageStatus.REVIEWED else PageStatus.REVIEWED
    return SetReviewedCommand(project, page.number, new_status, on_change=on_change)


def roi_command(
    project: Project, page: Page, box: BBox | None, on_change: ChangeCallback | None = None
) -> SetRoiCommand | None:
    if page.roi == box:
        return None
    return SetRoiCommand(project, page.number, box, on_change=on_change)


def add_placeholder_page(
    project: Project, refs: Mapping[int, PageRef], number: int, size: tuple[int, int], angle: float = 0.0
) -> Page:
    """An unscanned page that only carries settings such as the page area."""
    ref = refs[number]
    page = Page(
        number=number,
        pdf_index=ref.pdf_index,
        width=size[0],
        height=size[1],
        half=ref.half,
        deskew_angle=angle,
        status=PageStatus.NEW,
    )
    project.upsert_page(page)
    return page


def _page_pixel_sizes(
    project: Project, refs: Mapping[int, PageRef], numbers: list[int], fallback: tuple[int, int]
) -> dict[int, tuple[int, int]]:
    """Expected rendered size of unprocessed pages, so a copied page area never ends up
    outside a smaller PDF page (for example a cover)."""
    sizes: dict[int, tuple[int, int]] = {}
    scale = project.settings.dpi / 72.0
    try:
        with PDF_LOCK, pymupdf.open(Path(project.pdf_path)) as doc:
            for number in numbers:
                ref = refs[number]
                rect = doc[ref.pdf_index].rect
                w = max(1, round(rect.width * scale))
                h = max(1, round(rect.height * scale))
                if ref.half is not PageHalf.FULL:
                    w = max(1, w // 2)
                sizes[number] = (w, h)
    except (RuntimeError, OSError, IndexError):
        for number in numbers:
            sizes.setdefault(number, fallback)
    return sizes


def same_half_pages(refs: Mapping[int, PageRef], page: Page) -> list[int]:
    """The other pages the area of ``page`` can be copied to."""
    return [n for n, ref in refs.items() if ref.half is page.half and n != page.number]


def pages_with_own_roi(project: Project, numbers: Iterable[int], roi: BBox) -> list[int]:
    return [
        n
        for n in numbers
        if (p := project.page_by_number(n)) is not None and p.status is not PageStatus.REVIEWED and p.roi not in (None, roi)
    ]


def copy_roi_command(
    project: Project,
    refs: Mapping[int, PageRef],
    page: Page,
    numbers: list[int],
    on_change: ChangeCallback | None = None,
) -> SetRoiBatchCommand | None:
    """Copy the area of ``page`` to ``numbers``, clamped to each page; reviewed pages are skipped."""
    roi = page.roi
    if roi is None:
        return None
    missing = [n for n in numbers if project.page_by_number(n) is None]
    sizes = _page_pixel_sizes(project, refs, missing, (page.width, page.height)) if missing else {}
    changes: list[tuple[int, BBox | None, BBox | None]] = []
    for number in numbers:
        existing = project.page_by_number(number)
        if existing is not None and existing.status is PageStatus.REVIEWED:
            continue
        width, height = (existing.width, existing.height) if existing is not None else sizes[number]
        box = BBox(
            max(0, min(roi.x0, width)),
            max(0, min(roi.y0, height)),
            max(0, min(roi.x1, width)),
            max(0, min(roi.y1, height)),
        )
        if box.x1 - box.x0 < MIN_ROI or box.y1 - box.y0 < MIN_ROI:
            continue
        target = existing or add_placeholder_page(project, refs, number, (width, height))
        if target.roi != box:
            changes.append((number, target.roi, box))
    return SetRoiBatchCommand(project, changes, on_change=on_change) if changes else None
