from __future__ import annotations

import numpy as np
import pytest
from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtGui import QKeyEvent, QTextCursor, QUndoStack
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
    Style,
    StyleStatus,
    Word,
)
from epubarchiver.turkish import WordList
from epubarchiver.ui.text_editor_view import TextEditorView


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
            "öğrenmesi": 1500,
            "efsaneyi": 800,
            "burada": 5000,
            "yaymış": 400,
            "büyücüler": 600,
            "normal": 4000,
            "sonra": 8000,
            "dedi": 9000,
        }
    )


def _make_line(
    specs: list[tuple[str, Style, StyleStatus, bool]],
    y: int,
    *,
    x_start: int = 100,
    role: LineRole = LineRole.BODY,
    para_start: ParaStart = ParaStart.AUTO,
    height: int = 36,
) -> Line:
    words: list[Word] = []
    x = x_start
    for text, style, status, is_auto in specs:
        w = max(36, len(text) * 16)
        words.append(
            Word(
                text=text,
                bbox=BBox(x, y, x + w, y + height),
                conf=95.0,
                style=style,
                style_status=status,
                style_auto=is_auto,
                source=Source.OCR,
            )
        )
        x += w + 14
    return Line.from_words(words, height=height, role=role, para_start=para_start)


def _wire_editor(project: Project, qapp: QApplication) -> tuple[TextEditorView, QUndoStack]:
    stack = QUndoStack()
    view = TextEditorView(stack, _wordlist)
    view.resize(1280, 800)
    dummy = np.full((1400, 1000), 240, dtype=np.uint8)
    view.page_image_needed.connect(lambda pnum: view.set_preview_page(pnum, dummy, project.page_by_number(pnum)))
    view.load_project(project)
    return view, stack


def test_multiline_pending_and_auto_span_selects_highlights_and_shows_full_bar(qapp: QApplication) -> None:
    """Jumping to a multi-line pending or auto-approved phrase selects the entire sentence
    in the editor, highlights every line of the phrase in the PDF preview, and shows the
    full sentence in the review bar without 48-character truncation."""
    p = StyleStatus.PENDING
    a = StyleStatus.APPROVED
    n = StyleStatus.NONE

    l0 = _make_line([("1", Style.NORMAL, n, False), ("—", Style.NORMAL, n, False), ("DUNE", Style.NORMAL, n, False)], 80, x_start=400, role=LineRole.CHAPTER_TITLE, height=56)
    l1 = _make_line(
        [
            ("Dedi:", Style.NORMAL, n, False),
            ("Missionaria", Style.ITALIC, p, False),
            ("Protectiva’mız", Style.ITALIC, p, False),
            ("burada", Style.ITALIC, p, False),
            ("o", Style.ITALIC, p, False),
        ],
        200,
        x_start=140,
        para_start=ParaStart.FORCED_ON,
    )
    l2 = _make_line(
        [
            ("efsaneyi", Style.ITALIC, p, False),
            ("de", Style.ITALIC, p, False),
            ("mi", Style.ITALIC, p, False),
            ("yaymış?", Style.ITALIC, p, False),
            ("Sonra", Style.NORMAL, n, False),
            ("sustu.", Style.NORMAL, n, False),
        ],
        250,
        x_start=100,
        para_start=ParaStart.FORCED_OFF,
    )
    l3 = _make_line(
        [
            ("Ardından", Style.NORMAL, n, False),
            ("Kwisatz", Style.ITALIC, a, True),
            ("Haderach", Style.ITALIC, a, True),
            ("adını", Style.ITALIC, a, True),
        ],
        320,
        x_start=140,
        para_start=ParaStart.FORCED_ON,
    )
    l4 = _make_line(
        [
            ("fısıldadı", Style.ITALIC, a, True),
            ("gece", Style.ITALIC, a, True),
            ("boyunca.", Style.ITALIC, a, True),
        ],
        370,
        x_start=100,
        para_start=ParaStart.FORCED_OFF,
    )
    page = Page(number=1, pdf_index=0, width=1000, height=1400, lines=[l0, l1, l2, l3, l4], status=PageStatus.PROCESSED)
    page.assign_ids()
    project = Project(
        pdf_path="dune.pdf",
        pdf_sha256="h1",
        metadata=Metadata(title="Dune"),
        pages=[page],
        chapters=[Chapter(title="1 — DUNE", start_line_id=l0.id, level=1)],
    )

    view, _stack = _wire_editor(project, qapp)

    expected_pending = "Missionaria Protectiva’mız burada o efsaneyi de mi yaymış?"
    expected_pending_ids = [w.id for w in l1.words[1:]] + [w.id for w in l2.words[:4]]
    assert view.jump_to_next_pending_style()
    assert view.editor.textCursor().selectedText() == expected_pending
    assert view.preview.highlighted_word_ids == expected_pending_ids
    assert len(view.preview._highlight_items) == 2  # one highlight rect per line
    assert expected_pending in view.style_bar_label.text()
    assert view.style_bar_label.wordWrap()

    expected_auto = "Kwisatz Haderach adını fısıldadı gece boyunca."
    expected_auto_ids = [w.id for w in l3.words[1:]] + [w.id for w in l4.words]
    assert view.jump_to_next_auto_style()
    assert view.editor.textCursor().selectedText() == expected_auto
    assert view.preview.highlighted_word_ids == expected_auto_ids
    assert len(view.preview._highlight_items) == 2
    assert expected_auto in view.style_bar_label.text()
    view.close()


def test_hyphenated_word_inside_style_span_highlights_and_decides_both_halves(qapp: QApplication) -> None:
    """A line-end hyphenated word inside a pending span is selected as a joined word in the
    editor, highlights both halves on their respective PDF lines, and approves/undoes both."""
    p = StyleStatus.PENDING
    n = StyleStatus.NONE

    l1 = _make_line(
        [("Bunu", Style.NORMAL, n, False), ("çok", Style.ITALIC, p, False), ("öğren-", Style.ITALIC, p, False)],
        200,
        x_start=140,
        para_start=ParaStart.FORCED_ON,
    )
    l2 = _make_line(
        [("mesi", Style.ITALIC, p, False), ("gerekiyordu.", Style.ITALIC, p, False), ("Son.", Style.NORMAL, n, False)],
        250,
        x_start=100,
        para_start=ParaStart.FORCED_OFF,
    )
    page = Page(number=1, pdf_index=0, width=1000, height=1400, lines=[l1, l2], status=PageStatus.PROCESSED)
    page.assign_ids()
    project = Project(pdf_path="t.pdf", pdf_sha256="h2", metadata=Metadata(title="T"), pages=[page])

    view, stack = _wire_editor(project, qapp)

    assert view.pending_style_count() == 1
    assert view.jump_to_next_pending_style()
    assert view.editor.textCursor().selectedText() == "çok öğrenmesi gerekiyordu."
    expected_ids = [l1.words[1].id, l1.words[2].id, l2.words[0].id, l2.words[1].id]
    assert view.preview.highlighted_word_ids == expected_ids
    assert len(view.preview._highlight_items) == 2

    assert view.approve_current_pending_style()
    for w in (l1.words[1], l1.words[2], l2.words[0], l2.words[1]):
        assert w.style_status is StyleStatus.APPROVED
    assert view.pending_style_count() == 0

    stack.undo()
    for w in (l1.words[1], l1.words[2], l2.words[0], l2.words[1]):
        assert w.style_status is StyleStatus.PENDING
    view.close()


def test_cross_page_style_span_highlights_visible_page_and_indicates_continuation(qapp: QApplication) -> None:
    """A pending span crossing a page boundary selects the full phrase in the editor,
    highlights the visible page's portion in PDF, indicates continuation, and approves/undoes
    both pages in one step."""
    p = StyleStatus.PENDING
    n = StyleStatus.NONE

    p1_l1 = _make_line(
        [("Başta", Style.NORMAL, n, False), ("Birinci", Style.ITALIC, p, False), ("sayfada", Style.ITALIC, p, False), ("başlayan", Style.ITALIC, p, False)],
        1200,
        x_start=140,
        para_start=ParaStart.FORCED_ON,
    )
    p2_l1 = _make_line(
        [("ikinci", Style.ITALIC, p, False), ("sayfada", Style.ITALIC, p, False), ("biten", Style.ITALIC, p, False), ("cümle.", Style.ITALIC, p, False), ("Normal.", Style.NORMAL, n, False)],
        180,
        x_start=100,
        para_start=ParaStart.FORCED_OFF,
    )
    page1 = Page(number=1, pdf_index=0, width=1000, height=1400, lines=[p1_l1], status=PageStatus.PROCESSED)
    page2 = Page(number=2, pdf_index=1, width=1000, height=1400, lines=[p2_l1], status=PageStatus.PROCESSED)
    page1.assign_ids()
    page2.assign_ids()
    project = Project(pdf_path="t.pdf", pdf_sha256="h3", metadata=Metadata(title="T"), pages=[page1, page2])

    view, stack = _wire_editor(project, qapp)

    assert view.pending_style_count() == 1
    assert view.jump_to_next_pending_style()
    assert view.editor.textCursor().selectedText() == "Birinci sayfada başlayan ikinci sayfada biten cümle."
    assert view._preview_page_num == 1
    assert view.preview.highlighted_word_ids == [w.id for w in p1_l1.words[1:]]
    # Continuation indicator shown in preview header and/or review bar
    assert "2" in view.preview_label.text()
    assert "Sayfa 1–2" in view.style_bar_label.text()

    # Clicking a word on page 2 switches preview to page 2 and highlights page 2's portion
    block_text = view.editor.document().findBlockByNumber(0).text()
    col_p2 = block_text.index("biten") + 2
    cur = view.editor.textCursor()
    cur.setPosition(col_p2)
    view.editor.setTextCursor(cur)
    assert not view.editor.textCursor().hasSelection()
    assert view._preview_page_num == 2
    assert view.preview.highlighted_word_ids == [w.id for w in p2_l1.words[:4]]
    assert "1" in view.preview_label.text()

    # Single reject updates BOTH pages, single undo restores BOTH pages
    assert view.reject_current_pending_style()
    for w in p1_l1.words[1:] + p2_l1.words[:4]:
        assert w.style_status is StyleStatus.REJECTED
    assert view.pending_style_count() == 0

    stack.undo()
    for w in p1_l1.words[1:] + p2_l1.words[:4]:
        assert w.style_status is StyleStatus.PENDING
    assert view.pending_style_count() == 1
    view.close()


def test_single_decision_approves_rejects_and_undoes_entire_span(qapp: QApplication) -> None:
    """Ctrl+Enter / Ctrl+Del decides all words in a multi-line span in one command,
    and a single Undo reverts every word cleanly without touching mixed-status neighbors."""
    p = StyleStatus.PENDING
    a = StyleStatus.APPROVED
    n = StyleStatus.NONE

    l1 = _make_line(
        [("Normal", Style.NORMAL, n, False), ("ilk", Style.ITALIC, p, False), ("satır", Style.ITALIC, p, False)],
        200,
        x_start=140,
        para_start=ParaStart.FORCED_ON,
    )
    l2 = _make_line(
        [("ikinci", Style.ITALIC, p, False), ("satır", Style.ITALIC, p, False), ("veya", Style.NORMAL, n, False), ("oto", Style.ITALIC, a, True)],
        250,
        x_start=100,
        para_start=ParaStart.FORCED_OFF,
    )
    page = Page(number=1, pdf_index=0, width=1000, height=1400, lines=[l1, l2], status=PageStatus.PROCESSED)
    page.assign_ids()
    project = Project(pdf_path="t.pdf", pdf_sha256="h4", metadata=Metadata(title="T"), pages=[page])

    view, stack = _wire_editor(project, qapp)

    assert view.jump_to_next_pending_style()
    assert view.editor.textCursor().selectedText() == "ilk satır ikinci satır"

    # Ctrl+Enter approves the 4 pending words in 1 undo step, leaving normal "veya" & auto "oto" untouched
    view.editor.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier))
    assert stack.count() == 1
    for w in l1.words[1:] + l2.words[:2]:
        assert w.style_status is StyleStatus.APPROVED
    assert l2.words[2].style is Style.NORMAL and l2.words[2].style_status is StyleStatus.NONE
    assert l2.words[3].style is Style.ITALIC and l2.words[3].style_auto is True

    # Single undo reverts all 4 back to PENDING
    stack.undo()
    for w in l1.words[1:] + l2.words[:2]:
        assert w.style_status is StyleStatus.PENDING
    view.close()


def test_pending_and_auto_counters_match_visited_spans_across_lines_and_pages(qapp: QApplication) -> None:
    """'Bekleyen Stil (N)' and 'Otomatik Onaylı (N)' counts must equal the exact number of
    distinct spans visited via F4, even when spans wrap across lines, hyphens, or pages."""
    p = StyleStatus.PENDING
    a = StyleStatus.APPROVED
    n = StyleStatus.NONE

    # Page 1: chapter title + 2-line pending span + cross-page auto span start
    p1_ch = _make_line([("1", Style.BOLD, p, False), ("BÖLÜM", Style.BOLD, p, False)], 80, x_start=400, role=LineRole.CHAPTER_TITLE, height=56)
    p1_l1 = _make_line([("Önce", Style.NORMAL, n, False), ("çok", Style.ITALIC, p, False), ("satırlı", Style.ITALIC, p, False)], 200, x_start=140, para_start=ParaStart.FORCED_ON)
    p1_l2 = _make_line([("bekleyen", Style.ITALIC, p, False), ("öbek.", Style.ITALIC, p, False), ("Düz.", Style.NORMAL, n, False)], 250, x_start=100, para_start=ParaStart.FORCED_OFF)
    p1_l3 = _make_line([("Otomatik", Style.BOLD, a, True), ("sayfa", Style.BOLD, a, True)], 1200, x_start=140, para_start=ParaStart.FORCED_ON)

    # Page 2: cross-page auto span continuation + second pending span (single word)
    p2_l1 = _make_line([("geçişli", Style.BOLD, a, True), ("öbek.", Style.BOLD, a, True), ("Tek", Style.ITALIC, p, False), ("son.", Style.NORMAL, n, False)], 180, x_start=100, para_start=ParaStart.FORCED_OFF)

    page1 = Page(number=1, pdf_index=0, width=1000, height=1400, lines=[p1_ch, p1_l1, p1_l2, p1_l3], status=PageStatus.PROCESSED)
    page2 = Page(number=2, pdf_index=1, width=1000, height=1400, lines=[p2_l1], status=PageStatus.PROCESSED)
    page1.assign_ids()
    page2.assign_ids()
    project = Project(
        pdf_path="t.pdf",
        pdf_sha256="h5",
        metadata=Metadata(title="T"),
        pages=[page1, page2],
        chapters=[Chapter(title="1 BÖLÜM", start_line_id=p1_ch.id, level=1)],
    )

    view, _stack = _wire_editor(project, qapp)

    # 2 pending body spans (multiline span 1 + single word "Tek"), 1 auto span (cross-page)
    assert view.pending_style_count() == 2
    assert view.auto_approved_style_count() == 1
    assert "(2)" in view.pending_styles_btn.text()
    assert "(1)" in view.show_auto_styles_btn.text()

    visited_pending: list[str] = []
    for _ in range(3):
        assert view.jump_to_next_pending_style()
        sel = view.editor.textCursor().selectedText()
        if sel not in visited_pending:
            visited_pending.append(sel)
    assert len(visited_pending) == view.pending_style_count() == 2
    assert visited_pending == ["çok satırlı bekleyen öbek.", "Tek"]

    visited_auto: list[str] = []
    for _ in range(2):
        assert view.jump_to_next_auto_style()
        sel = view.editor.textCursor().selectedText()
        if sel not in visited_auto:
            visited_auto.append(sel)
    assert len(visited_auto) == view.auto_approved_style_count() == 1
    assert visited_auto == ["Otomatik sayfa geçişli öbek."]
    view.close()


def test_single_word_style_span_selects_and_highlights_cleanly(qapp: QApplication) -> None:
    """Single-word spans keep exact single-word selection and single PDF highlight box."""
    p = StyleStatus.PENDING
    n = StyleStatus.NONE
    l1 = _make_line(
        [("Düz", Style.NORMAL, n, False), ("dominus", Style.ITALIC, p, False), ("dedi.", Style.NORMAL, n, False)],
        200,
        x_start=140,
        para_start=ParaStart.FORCED_ON,
    )
    page = Page(number=1, pdf_index=0, width=1000, height=1400, lines=[l1], status=PageStatus.PROCESSED)
    page.assign_ids()
    project = Project(pdf_path="t.pdf", pdf_sha256="h6", metadata=Metadata(title="T"), pages=[page])

    view, _stack = _wire_editor(project, qapp)

    assert view.pending_style_count() == 1
    assert view.jump_to_next_pending_style()
    assert view.editor.textCursor().selectedText() == "dominus"
    assert view.preview.highlighted_word_ids == [l1.words[1].id]
    assert len(view.preview._highlight_items) == 1
    view.close()


def test_clicking_word_inside_span_highlights_whole_span_without_disrupting_cursor_or_selection(qapp: QApplication) -> None:
    """Clicking inside any word of a span highlights the full span in PDF while preserving
    cursor position, typing, and user drag selections."""
    p = StyleStatus.PENDING
    n = StyleStatus.NONE
    l1 = _make_line(
        [("Önce", Style.NORMAL, n, False), ("birinci", Style.ITALIC, p, False), ("ikinci", Style.ITALIC, p, False)],
        200,
        x_start=140,
        para_start=ParaStart.FORCED_ON,
    )
    l2 = _make_line(
        [("üçüncü", Style.ITALIC, p, False), ("dördüncü", Style.ITALIC, p, False), ("sonra.", Style.NORMAL, n, False)],
        250,
        x_start=100,
        para_start=ParaStart.FORCED_OFF,
    )
    page = Page(number=1, pdf_index=0, width=1000, height=1400, lines=[l1, l2], status=PageStatus.PROCESSED)
    page.assign_ids()
    project = Project(pdf_path="t.pdf", pdf_sha256="h7", metadata=Metadata(title="T"), pages=[page])

    view, _stack = _wire_editor(project, qapp)
    text = view.editor.document().findBlockByNumber(0).text()
    expected_ids = [l1.words[1].id, l1.words[2].id, l2.words[0].id, l2.words[1].id]

    # 1. Click (no selection) in the middle of "üçüncü" -> cursor stays un-selected, PDF highlights entire span
    pos_ucuncu = text.index("üçüncü") + 3
    cur = view.editor.textCursor()
    cur.setPosition(pos_ucuncu)
    view.editor.setTextCursor(cur)
    assert not view.editor.textCursor().hasSelection()
    assert view.editor.textCursor().position() == pos_ucuncu
    assert view.preview.highlighted_word_ids == expected_ids
    assert len(view.preview._highlight_items) == 2

    # 2. User drags a partial selection ("ikinci üçüncü") -> selection is NOT overwritten
    sel_start = text.index("ikinci")
    sel_end = text.index("üçüncü") + len("üçüncü")
    cur2 = view.editor.textCursor()
    cur2.setPosition(sel_start)
    cur2.setPosition(sel_end, QTextCursor.MoveMode.KeepAnchor)
    view.editor.setTextCursor(cur2)
    assert view.editor.textCursor().selectedText() == "ikinci üçüncü"
    assert view.preview.highlighted_word_ids == expected_ids

    # 3. Clicking outside the span ("sonra.") returns to single-word highlight and hides review bar
    pos_sonra = text.index("sonra.") + 2
    cur3 = view.editor.textCursor()
    cur3.setPosition(pos_sonra)
    view.editor.setTextCursor(cur3)
    assert view.preview.highlighted_word_ids == [l2.words[2].id]
    assert view.style_review_bar.isHidden()
    view.close()
