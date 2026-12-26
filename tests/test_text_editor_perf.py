from __future__ import annotations

import time
from pathlib import Path

import numpy as np
import pytest
from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtWidgets import QApplication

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
from epubarchiver.text_flow import build_document
from epubarchiver.turkish import WordList
from epubarchiver.ui.text_editor_view import TextEditorView
from epubarchiver.undo_commands import UndoStack

ROOT = Path(__file__).resolve().parent.parent
KARANLIK_CAG_PROJECT = ROOT / "build" / "kitaplar" / "karanlik_cag.epubproje.json"


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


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


def test_incremental_split_merge_and_undo_preserve_model(qapp: QApplication) -> None:
    project = _make_large_book(num_chapters=2, long_chapter_pages=2)
    wl = _wordlist()
    stack = UndoStack()
    view = TextEditorView(stack, lambda: wl)
    view.load_project(project)

    orig_blocks = [b.plain_text() for b in build_document(project, wl).sections[0].blocks]

    # Split block 0 mid-paragraph
    view._restore_cursor(0, 20)
    view.editor.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier))
    split_blocks = [b.plain_text() for b in build_document(project, wl).sections[0].blocks]
    assert len(split_blocks) == len(orig_blocks) + 1

    # Merge block 1 back into block 0
    view._restore_cursor(1, 0)
    view.editor.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Backspace, Qt.KeyboardModifier.NoModifier))
    merged_blocks = [b.plain_text() for b in build_document(project, wl).sections[0].blocks]
    assert merged_blocks == orig_blocks

    # Undo merge -> back to split; undo split -> back to original
    stack.undo()
    assert len(build_document(project, wl).sections[0].blocks) == len(orig_blocks) + 1
    stack.undo()
    assert [b.plain_text() for b in build_document(project, wl).sections[0].blocks] == orig_blocks
    view.close()


def test_page_view_highlight_uses_separate_overlay_layer(qapp: QApplication) -> None:
    project = _make_large_book(num_chapters=1, long_chapter_pages=1)
    wl = _wordlist()
    stack = UndoStack()
    view = TextEditorView(stack, lambda: wl)
    view.load_project(project)

    page = project.pages[0]
    img = np.full((600, 400), 240, dtype=np.uint8)
    view.set_preview_page(page.number, img, page)
    pixmap_item_before = view.preview._pixmap_item
    assert pixmap_item_before is not None

    # Highlighting another word on the same page must NOT regenerate the pixmap item
    other_word_id = page.lines[1].words[3].id
    assert view.preview.highlight_word(other_word_id)
    assert view.preview._pixmap_item is pixmap_item_before
    assert view.preview._highlight_item is not None
    view.close()


def test_text_editor_performance_thresholds_synthetic(qapp: QApplication) -> None:
    """Enforce performance budgets on a large book (~200-paragraph chapter):
    - Open & select longest chapter: < 1000 ms
    - Normal keystroke + commit: < 50 ms
    - Enter (split) / Backspace (merge): < 100 ms
    - Page change (cached preview): < 150 ms
    """
    project = _make_large_book(num_chapters=40, long_chapter_pages=22)
    wl = _wordlist()
    stack = UndoStack()
    view = TextEditorView(stack, lambda: wl)
    view.resize(1280, 800)

    # Wire synthetic in-memory page provider
    dummy_img = np.full((1200, 800), 235, dtype=np.uint8)
    view.page_image_needed.connect(lambda p: view.set_preview_page(p, dummy_img, project.page_by_number(p)))

    t0 = time.perf_counter()
    view.load_project(project)
    view.select_section(2, force=True)
    open_ms = (time.perf_counter() - t0) * 1000.0
    assert open_ms < 1000.0, f"Editor open took {open_ms:.1f} ms (limit < 1000 ms)"

    # Normal keystroke + debounced commit
    view._restore_cursor(2, 15)
    t0 = time.perf_counter()
    view.editor.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_A, Qt.KeyboardModifier.NoModifier, "a"))
    key_ms = (time.perf_counter() - t0) * 1000.0
    assert key_ms < 50.0, f"Keystroke took {key_ms:.1f} ms (limit < 50 ms)"

    t0 = time.perf_counter()
    assert view.commit_pending_edits()
    commit_ms = (time.perf_counter() - t0) * 1000.0
    assert commit_ms < 50.0, f"Commit took {commit_ms:.1f} ms (limit < 50 ms)"

    # Enter (split paragraph)
    view._restore_cursor(2, 20)
    t0 = time.perf_counter()
    view.editor.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier, "\r"))
    enter_ms = (time.perf_counter() - t0) * 1000.0
    assert enter_ms < 100.0, f"Enter split took {enter_ms:.1f} ms (limit < 100 ms)"

    # Backspace (merge paragraph)
    view._restore_cursor(3, 0)
    t0 = time.perf_counter()
    view.editor.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Backspace, Qt.KeyboardModifier.NoModifier, "\b"))
    bs_ms = (time.perf_counter() - t0) * 1000.0
    assert bs_ms < 100.0, f"Backspace merge took {bs_ms:.1f} ms (limit < 100 ms)"

    # Page change (switch to paragraph on next page, then back via QPixmap LRU cache)
    sec = view._current_section()
    assert sec is not None
    cur_page = view._preview_page_num
    other_b = next(i for i, p in enumerate(sec.paragraphs) if p.tokens and p.tokens[0].page_number != cur_page)

    t0 = time.perf_counter()
    view._restore_cursor(other_b, 0)
    page_change_ms = (time.perf_counter() - t0) * 1000.0
    assert page_change_ms < 150.0, f"Page change took {page_change_ms:.1f} ms (limit < 150 ms)"

    t0 = time.perf_counter()
    view._restore_cursor(2, 0)
    page_lru_ms = (time.perf_counter() - t0) * 1000.0
    assert page_lru_ms < 150.0, f"Cached page change took {page_lru_ms:.1f} ms (limit < 150 ms)"

    view.close()


@pytest.mark.skipif(
    not (ROOT / "samples").is_dir() or not KARANLIK_CAG_PROJECT.exists(),
    reason="samples/ veya Karanlık Çağ proje dosyası mevcut değil",
)
def test_text_editor_performance_karanlik_cag(qapp: QApplication) -> None:
    """Enforce performance budgets on Karanlık Çağ's actual longest chapter (960 pages, 98 chapters)."""
    project = load_project_file(KARANLIK_CAG_PROJECT).project
    wl = _wordlist()
    stack = UndoStack()
    view = TextEditorView(stack, lambda: wl)
    view.resize(1280, 800)

    dummy_img = np.full((1200, 800), 235, dtype=np.uint8)
    view.page_image_needed.connect(lambda p: view.set_preview_page(p, dummy_img, project.page_by_number(p)))

    t0 = time.perf_counter()
    view.load_project(project)
    longest_idx = max(range(len(view._section_metas)), key=lambda i: len(view._section_metas[i].page_numbers))
    view.select_section(longest_idx, force=True)
    open_ms = (time.perf_counter() - t0) * 1000.0
    assert open_ms < 1000.0, f"Karanlık Çağ open+select took {open_ms:.1f} ms (limit < 1000 ms)"

    sec = view._current_section()
    assert sec is not None
    target_b = next(i for i, p in enumerate(sec.paragraphs) if p.kind == "paragraph" and len(p.tokens) >= 12)

    view._restore_cursor(target_b, 15)
    t0 = time.perf_counter()
    view.editor.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_A, Qt.KeyboardModifier.NoModifier, "a"))
    key_ms = (time.perf_counter() - t0) * 1000.0
    assert key_ms < 50.0, f"Karanlık Çağ keystroke took {key_ms:.1f} ms (limit < 50 ms)"

    t0 = time.perf_counter()
    view.commit_pending_edits()
    commit_ms = (time.perf_counter() - t0) * 1000.0
    assert commit_ms < 50.0, f"Karanlık Çağ commit took {commit_ms:.1f} ms (limit < 50 ms)"

    view._restore_cursor(target_b, 20)
    t0 = time.perf_counter()
    view.editor.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier, "\r"))
    enter_ms = (time.perf_counter() - t0) * 1000.0
    assert enter_ms < 100.0, f"Karanlık Çağ Enter split took {enter_ms:.1f} ms (limit < 100 ms)"

    view._restore_cursor(target_b + 1, 0)
    t0 = time.perf_counter()
    view.editor.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Backspace, Qt.KeyboardModifier.NoModifier, "\b"))
    bs_ms = (time.perf_counter() - t0) * 1000.0
    assert bs_ms < 100.0, f"Karanlık Çağ Backspace merge took {bs_ms:.1f} ms (limit < 100 ms)"

    cur_page = view._preview_page_num
    other_b = next(i for i, p in enumerate(sec.paragraphs) if p.kind == "paragraph" and p.tokens and p.tokens[0].page_number != cur_page)
    t0 = time.perf_counter()
    view._restore_cursor(other_b, 0)
    page_ms = (time.perf_counter() - t0) * 1000.0
    assert page_ms < 150.0, f"Karanlık Çağ page change took {page_ms:.1f} ms (limit < 150 ms)"

    view.close()
