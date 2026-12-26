"""What is left to do in a book: review counters, the recent-books line and the pre-export check."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

from .models import PageStatus, Project, SourceKind, StyleStatus
from .names import SafeWordFilter
from .search import suspicious_words
from .style_detector import collect_style_boxes
from .text_flow import TocComparison, is_generic_or_suspect_chapter


@dataclass(frozen=True)
class ReviewStats:
    pending_styles: int = 0
    chapter_count: int = 0
    suspect_chapters: int = 0
    suspicious_words: int = 0


class StyleGap(StrEnum):
    """Why styles would be missing from the EPUB."""

    PENDING = "pending"
    NOT_SCANNED = "not_scanned"


def review_stats(
    project: Project, safe_words: SafeWordFilter, low_conf: float, toc: TocComparison | None = None
) -> ReviewStats:
    suspect = sum(1 for ch in project.chapters if is_generic_or_suspect_chapter(ch.title))
    if toc is not None:
        suspect += len(toc.missing_entries)
    return ReviewStats(
        pending_styles=len(collect_style_boxes(project)),
        chapter_count=len(project.chapters),
        suspect_chapters=suspect,
        suspicious_words=len(suspicious_words(project, safe_words, low_conf)),
    )


def scanned_count(project: Project) -> int:
    return sum(1 for p in project.pages if p.status is not PageStatus.NEW)


def pending_text(stats: ReviewStats, scanned: int, total: int) -> str:
    """The one next thing to do, as shown under a book on the start screen."""
    if scanned < total:
        return f"{scanned}/{total} sayfa tarandı"
    if stats.pending_styles > 0:
        return f"{stats.pending_styles} italik onay bekliyor"
    if stats.suspect_chapters > 0:
        return f"{stats.suspect_chapters} şüpheli bölüm başlığı"
    if stats.suspicious_words > 0:
        return f"{stats.suspicious_words} şüpheli kelime"
    return "Aktarıma hazır"


def unscanned_pages(project: Project, numbers: Iterable[int]) -> list[int]:
    processed = {p.number for p in project.pages if p.status is not PageStatus.NEW}
    return [n for n in numbers if n not in processed]


def style_gap(project: Project, *, style_scanned: bool) -> StyleGap | None:
    """``style_scanned`` tells that a style scan ran in this session, even if it found nothing."""
    if collect_style_boxes(project):
        return StyleGap.PENDING
    scans = [p for p in project.pages if p.status is not PageStatus.NEW and p.source_kind is SourceKind.SCANNED]
    if not scans or style_scanned:
        return None
    decided = any(w.style_status is not StyleStatus.NONE for p in scans for ln in p.lines for w in ln.words)
    return None if decided else StyleGap.NOT_SCANNED


def format_eta(seconds: float) -> str:
    secs = max(1, int(round(seconds)))
    if secs < 60:
        return f"yaklaşık {secs} sn kaldı"
    mins, rem = divmod(secs, 60)
    if mins < 60:
        return f"yaklaşık {mins} dk {rem} sn kaldı" if rem else f"yaklaşık {mins} dk kaldı"
    hours, rem_m = divmod(mins, 60)
    return f"yaklaşık {hours} sa {rem_m} dk kaldı"
