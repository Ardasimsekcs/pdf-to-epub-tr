from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path

import pytest

from epubarchiver.editor_session import EditorSession
from epubarchiver.models import (
    BBox,
    Chapter,
    Line,
    LineRole,
    Metadata,
    Page,
    PageStatus,
    ParaStart,
    Project,
    Source,
    Word,
)
from epubarchiver.project_store import load as load_project_file
from epubarchiver.text_editor_sync import (
    build_editable_sections,
    build_section_index,
    build_single_editable_section,
)
from epubarchiver.turkish import WordList
from epubarchiver.undo_commands import UndoStack

ROOT = Path(__file__).resolve().parent.parent
KARANLIK_CAG_PROJECT = ROOT / "build" / "kitaplar" / "karanlik_cag.epubproje.json"


def _wordlist() -> WordList:
    return WordList(
        {
            "karanlık": 3000,
            "gökyüzü": 2000,
            "kızıl": 9000,
            "yükseliş": 1500,
            "eski": 4000,
            "şarkı": 1500,
            "kendimi": 5000,
            "bir": 6000000,
            "ve": 2500000,
        }
    )


def _make_line(
    words_text: list[str],
    y: int,
    *,
    x_start: int = 120,
    role: LineRole = LineRole.BODY,
    para_start: ParaStart = ParaStart.AUTO,
    height: int = 36,
) -> Line:
    words: list[Word] = []
    x = x_start
    for txt in words_text:
        w = max(30, len(txt) * 16)
        words.append(Word(text=txt, bbox=BBox(x, y, x + w, y + height), conf=94.0, source=Source.OCR))
        x += w + 12
    return Line.from_words(words, height=height, role=role, para_start=para_start)


def _make_large_book(num_chapters: int = 40, long_chapter_pages: int = 22) -> Project:
    """Create a multi-chapter synthetic book with one long chapter (~200 paragraphs, ~5000 words)."""
    pages: list[Page] = []
    chapters: list[Chapter] = []
    page_num = 1
    sample_words = ["Karanlık", "gökyüzü", "altında", "kızıl", "tozlar", "yavaşça", "yükseliyordu", "ve", "sessizlik", "çöküyordu."]

    for ch_idx in range(num_chapters):
        ch_pages = long_chapter_pages if ch_idx == 2 else 3
        for p_offset in range(ch_pages):
            lines: list[Line] = []
            y = 100
            if p_offset == 0:
                title_line = _make_line([str(ch_idx + 1), "—", f"BÖLÜM{ch_idx + 1}"], y, x_start=450, role=LineRole.CHAPTER_TITLE, height=56)
                lines.append(title_line)
                y += 100
            # ~9 paragraphs per page on the long chapter (3 lines each = 27 lines/page)
            n_paras = 9 if ch_idx == 2 else 4
            for para_i in range(n_paras):
                for l_i in range(3):
                    ps = ParaStart.FORCED_ON if l_i == 0 else ParaStart.FORCED_OFF
                    x0 = 160 if l_i == 0 else 120
                    lines.append(_make_line(sample_words, y, x_start=x0, para_start=ps))
                    y += 48
            page = Page(number=page_num, pdf_index=page_num - 1, width=1600, height=2400, lines=lines, status=PageStatus.PROCESSED)
            page.assign_ids()
            if p_offset == 0:
                chapters.append(Chapter(title=page.lines[0].plain_text(), start_line_id=page.lines[0].id, level=1))
            pages.append(page)
            page_num += 1

    return Project(
        pdf_path="buyuk_kitap.pdf",
        pdf_sha256="perf_test_hash",
        metadata=Metadata(title="Büyük Roman", author="Test"),
        pages=pages,
        chapters=chapters,
    )


def test_lazy_section_index_matches_full_build() -> None:
    project = _make_large_book(num_chapters=6, long_chapter_pages=4)
    wl = _wordlist()

    full = build_editable_sections(project, wl)
    metas, body_h, margins = build_section_index(project)
    assert len(metas) == len(full)

    for idx, meta in enumerate(metas):
        lazy = build_single_editable_section(project, wl, meta, body_h=body_h, margins=margins)
        assert lazy.title == full[idx].title
        assert lazy.level == full[idx].level
        assert lazy.chapter_index == full[idx].chapter_index
        assert len(lazy.paragraphs) == len(full[idx].paragraphs)
        for p_lazy, p_full in zip(lazy.paragraphs, full[idx].paragraphs):
            assert p_lazy.kind == p_full.kind
            assert [t.text for t in p_lazy.tokens] == [t.text for t in p_full.tokens]
            assert [t.word_id for t in p_lazy.tokens] == [t.word_id for t in p_full.tokens]


def _within(limit_ms: float, what: str, action: Callable[[], object]) -> object:
    start = time.perf_counter()
    result = action()
    took = (time.perf_counter() - start) * 1000.0
    assert took < limit_ms, f"{what}: {took:.1f} ms (sınır {limit_ms:.0f} ms)"
    return result


def _edit_longest_chapter(project: Project) -> None:
    """Budgets of the editor on the longest chapter; the page and the PDF are not in them."""
    wordlist = _wordlist()
    stack = UndoStack()
    session = EditorSession(stack, lambda: wordlist, lambda pages: None)

    def opened() -> object:
        session.load(project)
        session.index = max(range(len(session.metas)), key=lambda i: len(session.metas[i].page_numbers))
        return session.current()

    section = _within(1000, "açılış", opened)
    assert section is not None
    paragraphs = section.paragraphs  # type: ignore[attr-defined]
    number = next(i for i, p in enumerate(paragraphs) if i and p.kind == "paragraph" and len(p.tokens) >= 12)
    before = [p.plain_text() for p in paragraphs]
    words = [(t.text, t.style) for t in paragraphs[number].tokens]
    assert _within(50, "yazma", lambda: session.commit_paragraph(number, [("Yeni", words[0][1]), *words[1:]]))
    assert _within(100, "bölme", lambda: session.split(number, 5))
    assert _within(100, "birleştirme", lambda: session.merge_with_previous(number + 1))
    while stack.can_undo():
        stack.undo()
    session.refresh()
    current = session.current()
    assert current is not None and [p.plain_text() for p in current.paragraphs] == before


def test_editor_performance_synthetic() -> None:
    _edit_longest_chapter(_make_large_book(num_chapters=40, long_chapter_pages=22))


@pytest.mark.skipif(
    not (ROOT / "samples").is_dir() or not KARANLIK_CAG_PROJECT.exists(),
    reason="samples/ veya Karanlık Çağ proje dosyası mevcut değil",
)
def test_editor_performance_karanlik_cag() -> None:
    """960 pages, 98 chapters."""
    _edit_longest_chapter(load_project_file(KARANLIK_CAG_PROJECT).project)
