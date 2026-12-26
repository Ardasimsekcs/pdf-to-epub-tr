from __future__ import annotations

import zipfile
from pathlib import Path

import numpy as np
import pymupdf
import pytest
from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtGui import QKeyEvent, QTextCursor
from PyQt6.QtWidgets import QApplication

from epubarchiver.epub_builder import build_epub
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
    SourceKind,
    Style,
    StyleStatus,
    Word,
)
from epubarchiver.style_detector import apply_box_decision, detect_page_styles
from epubarchiver.text_flow import build_document
from epubarchiver.text_layer import span_style
from epubarchiver.turkish import WordList
from epubarchiver.ui.text_editor_view import TextEditorView
from epubarchiver.undo_commands import UndoStack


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
            "normal": 5000,
            "metin": 4000,
            "satır": 3000,
            "kelime": 6000,
            "burada": 8000,
            "italik": 2000,
            "kalın": 2000,
            "vurgulu": 1500,
            "sonra": 9000,
            "bu": 90000,
            "ama": 80000,
            "bir": 600000,
            "ve": 250000,
            "gün": 30000,
        }
    )


def _render_truetype_page(family: str, specs: list[list[tuple[str, bool, bool]]]) -> tuple[Page, np.ndarray]:
    """Render a synthetic scanned page using PyMuPDF built-in serif/sans fonts
    (independent of Qt QPA platform) at 300 DPI."""
    font_map = {
        "Times": {(False, False): "tiro", (False, True): "tiit", (True, False): "tibo", (True, True): "tibi"},
        "Helvetica": {(False, False): "helv", (False, True): "heit", (True, False): "hebo", (True, True): "hebi"},
    }[family]
    doc = pymupdf.open()
    pdf_page = doc.new_page(width=450, height=220)
    scale = 300.0 / 72.0
    fontsize = 14.0
    lines: list[Line] = []
    y = 45.0
    for row in specs:
        x = 30.0
        words: list[Word] = []
        for txt, is_bold, is_italic in row:
            fname = font_map[(is_bold, is_italic)]
            pdf_page.insert_text((x, y), txt, fontname=fname, fontsize=fontsize, color=(0, 0, 0))
            adv = pymupdf.get_text_length(txt, fontname=fname, fontsize=fontsize)
            # Tight approximate box in 300 DPI pixel coordinates (refined from rendered ink below)
            x0 = max(0, int((x - 1) * scale))
            x1 = int((x + adv + 2) * scale)
            y0 = max(0, int((y - fontsize * 0.9) * scale))
            y1 = int((y + fontsize * 0.35) * scale)
            words.append(Word(text=txt, bbox=BBox(x0, y0, x1, y1)))
            x += adv + 9.0
        lines.append(Line.from_words(words))
        y += 32.0
    pix = pdf_page.get_pixmap(dpi=300, colorspace=pymupdf.csGRAY)
    arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape((pix.height, pix.width)).copy()
    doc.close()
    # Tighten word bboxes to actual ink so line heights match real OCR word boxes
    for line in lines:
        for w in line.words:
            crop = arr[w.bbox.y0 : w.bbox.y1, w.bbox.x0 : w.bbox.x1]
            ys, xs = np.nonzero(crop < 200)
            if ys.size > 0:
                w.bbox = BBox(
                    w.bbox.x0 + int(xs.min()),
                    w.bbox.y0 + int(ys.min()),
                    w.bbox.x0 + int(xs.max()) + 1,
                    w.bbox.y0 + int(ys.max()) + 1,
                )
        line.refresh_bbox()
    page = Page(
        number=1,
        pdf_index=0,
        width=arr.shape[1],
        height=arr.shape[0],
        lines=lines,
        source_kind=SourceKind.SCANNED,
        status=PageStatus.PROCESSED,
    )
    page.assign_ids()
    return page, arr


# ---------------------------------------------------------------------------
# 2) KALIN-İTALİK (tespit -> onay -> EPUB + düzenleyici Ctrl+I / Ctrl+B)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("family", ["Times", "Helvetica"])
def test_bold_italic_detected_approved_and_exported_to_epub(
    qapp: QApplication, family: str, tmp_path: Path
) -> None:
    page, arr = _render_truetype_page(
        family,
        [
            [("Normal", False, False), ("metin", False, False), ("satir", False, False), ("kelime", False, False), ("burada", False, False)],
            [("Normal", False, False), ("italik", False, True), ("kelime", False, True), ("sonra", False, False)],
            [("Normal", False, False), ("kalin", True, False), ("kelime", True, False), ("sonra", False, False)],
            [("Normal", False, False), ("kalinitalik", True, True), ("vurgulu", True, True), ("sonra", False, False)],
        ],
    )
    boxes = detect_page_styles(page, arr)
    by_text = {b.text: b for b in boxes}

    assert "italik kelime" in by_text and by_text["italik kelime"].style is Style.ITALIC
    assert "kalin kelime" in by_text and by_text["kalin kelime"].style is Style.BOLD
    assert "kalinitalik vurgulu" in by_text and by_text["kalinitalik vurgulu"].style is Style.BOLD_ITALIC

    project = Project(
        pdf_path="test.pdf",
        pdf_sha256="bi_hash",
        metadata=Metadata(title="Test", author="Yazar"),
        pages=[page],
    )
    for box in boxes:
        apply_box_decision(project, box, StyleStatus.APPROVED)

    doc = build_document(project, _wordlist())
    out_epub = tmp_path / f"bi_{family.replace(' ', '_')}.epub"
    build_epub(doc, project.metadata, out_epub)
    with zipfile.ZipFile(out_epub) as zf:
        xhtml_files = [n for n in zf.namelist() if n.endswith(".xhtml")]
        combined = "\n".join(zf.read(n).decode("utf-8") for n in xhtml_files)
    assert "<b><i>kalinitalik vurgulu</i></b>" in combined


def test_text_layer_span_style_handles_bold_italic_abbreviations() -> None:
    assert span_style(0, "Garamond-BoldItalic") is Style.BOLD_ITALIC
    assert span_style(0, "MinionPro-BoldIt") is Style.BOLD_ITALIC
    assert span_style(0, "Times-BdIt") is Style.BOLD_ITALIC
    assert span_style(0, "Georgia-SemiboldItalic") is Style.BOLD_ITALIC


def test_editor_ctrl_i_and_ctrl_b_combine_to_bold_italic(qapp: QApplication) -> None:
    w1 = Word(text="Normal", bbox=BBox(100, 100, 180, 136), conf=95.0, source=Source.OCR)
    w2 = Word(text="vurgulu", bbox=BBox(190, 100, 280, 136), conf=95.0, source=Source.OCR)
    w3 = Word(text="sonra", bbox=BBox(290, 100, 360, 136), conf=95.0, source=Source.OCR)
    line = Line.from_words([w1, w2, w3], height=36, role=LineRole.BODY, para_start=ParaStart.FORCED_ON)
    page = Page(number=1, pdf_index=0, width=1000, height=1400, lines=[line], status=PageStatus.PROCESSED)
    page.assign_ids()
    project = Project(pdf_path="t.pdf", pdf_sha256="h", metadata=Metadata(title="T"), pages=[page])

    stack = UndoStack()
    view = TextEditorView(stack, _wordlist)
    view.load_project(project)

    # Select "vurgulu" right-to-left (anchor at end, position at start) -> Ctrl+I then Ctrl+B
    cur = view.editor.textCursor()
    cur.setPosition(14)  # end of "vurgulu" in "Normal vurgulu sonra"
    cur.setPosition(7, QTextCursor.MoveMode.KeepAnchor)  # start of "vurgulu"
    view.editor.setTextCursor(cur)

    view.editor.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_I, Qt.KeyboardModifier.ControlModifier))
    assert page.lines[0].words[1].style is Style.ITALIC
    assert page.lines[0].words[1].style_status is StyleStatus.APPROVED
    assert view.italic_btn.isChecked()
    assert not view.bold_btn.isChecked()

    view.editor.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_B, Qt.KeyboardModifier.ControlModifier))
    assert page.lines[0].words[1].style is Style.BOLD_ITALIC
    assert page.lines[0].words[1].style_status is StyleStatus.APPROVED
    assert view.italic_btn.isChecked()
    assert view.bold_btn.isChecked()

    # Toggling Ctrl+I off keeps BOLD
    view.editor.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_I, Qt.KeyboardModifier.ControlModifier))
    assert page.lines[0].words[1].style is Style.BOLD
    assert not view.italic_btn.isChecked()
    assert view.bold_btn.isChecked()
    view.close()


# ---------------------------------------------------------------------------
# 5) ŞÜPHELİ KELİME FİLTRESİ (karakter adları, sözlük, cümle ortası 3+ özel ad)
# ---------------------------------------------------------------------------


def test_suspicious_filter_excludes_character_names_terms_and_mid_sentence_proper_nouns(
    qapp: QApplication,
) -> None:
    from epubarchiver.names import build_safe_word_filter
    from epubarchiver.ocr.postprocess import TermEntry, TermSet

    def _mk_line(words_spec: list[tuple[str, float]], y: int) -> Line:
        ws = []
        x = 100
        for txt, conf in words_spec:
            ws.append(Word(text=txt, bbox=BBox(x, y, x + 80, y + 36), conf=conf, source=Source.OCR))
            x += 95
        return Line.from_words(ws, height=36, role=LineRole.BODY)

    # Page 1: Dramatis Personae with low-conf ALL-CAPS names (HOLIDAY, AQUARII, MICKEY)
    p1 = Page(
        number=1,
        pdf_index=0,
        width=1200,
        height=1600,
        lines=[
            _mk_line([("HOLIDAY", 42.0), ("ti", 90.0), ("Nakamura", 90.0)], 100),
            _mk_line([("AQUARII", 38.0), ("—", 95.0), ("Altın", 92.0)], 160),
            _mk_line([("MICKEY", 45.0), ("—", 95.0), ("Oymacı", 92.0)], 220),
        ],
        status=PageStatus.PROCESSED,
    )
    # Page 2: Body text where "Holiday", "Aquarii", "Mickey" appear mid-sentence 3+ times,
    # while "Bu" and "Ama" only appear at sentence starts (must STILL be suspicious if low-conf),
    # and "Xyzzyq" is a genuine low-conf typo (must remain suspicious).
    p2 = Page(
        number=2,
        pdf_index=1,
        width=1200,
        height=1600,
        lines=[
            _mk_line([("Bu", 40.0), ("gün", 95.0), ("Aquarii", 92.0), ("geldi.", 95.0)], 100),
            _mk_line([("Bu", 95.0), ("kez", 95.0), ("Aquarii’nin", 45.0), ("sesi", 95.0), ("duyuldu.", 95.0)], 160),
            _mk_line([("Bu", 95.0), ("sırada", 95.0), ("Aquarii", 94.0), ("ve", 95.0), ("Mickey", 93.0), ("girdi.", 95.0)], 220),
            _mk_line([("Ama", 44.0), ("sonra", 95.0), ("Mickey’ye", 48.0), ("baktı.", 95.0)], 280),
            _mk_line([("Ama", 95.0), ("bir", 95.0), ("an", 95.0), ("Mickey", 91.0), ("durdu.", 95.0)], 340),
            _mk_line([("Ama", 95.0), ("orada", 95.0), ("Roque’a", 46.0), ("ve", 95.0), ("Xyzzyq", 42.0), ("vardı.", 95.0)], 400),
        ],
        status=PageStatus.PROCESSED,
    )
    for p in (p1, p2):
        p.assign_ids()

    project = Project(
        pdf_path="test.pdf",
        pdf_sha256="susp_hash",
        metadata=Metadata(title="Test"),
        pages=[p1, p2],
        character_names=["Holiday ti Nakamura"],
        book_terms=[{"dogru": "Sevro", "yanlis": []}],
    )
    general_terms = TermSet(entries=[TermEntry(right="Roque", wrongs=["Rogue"])])
    safe_filter = build_safe_word_filter(project, general_terms)

    # Character name (ALL-CAPS + inflected) -> NOT suspicious
    assert not safe_filter.is_suspicious(p1.lines[0].words[0], 70.0)  # HOLIDAY
    assert safe_filter.is_known("Holiday’in")
    # Mid-sentence 3+ proper nouns (ALL-CAPS + inflected) -> NOT suspicious
    assert not safe_filter.is_suspicious(p1.lines[1].words[0], 70.0)  # AQUARII
    assert not safe_filter.is_suspicious(p2.lines[1].words[2], 70.0)  # Aquarii’nin
    assert not safe_filter.is_suspicious(p1.lines[2].words[0], 70.0)  # MICKEY
    assert not safe_filter.is_suspicious(p2.lines[3].words[2], 70.0)  # Mickey’ye
    # General & book terms -> NOT suspicious
    assert not safe_filter.is_suspicious(p2.lines[5].words[2], 70.0)  # Roque’a
    assert safe_filter.is_known("Sevro’nun")
    # Sentence-start words ("Bu", "Ama") appear 3x at sentence start only -> MUST stay suspicious!
    assert safe_filter.is_suspicious(p2.lines[0].words[0], 70.0)  # Bu (conf=40)
    assert safe_filter.is_suspicious(p2.lines[3].words[0], 70.0)  # Ama (conf=44)
    # Real OCR error -> MUST stay suspicious!
    assert safe_filter.is_suspicious(p2.lines[5].words[4], 70.0)  # Xyzzyq (conf=42)


# ---------------------------------------------------------------------------
# 3) GERİ/İLERİ AL GÖRÜNÜR OLSUN + STİL ONAY/RED UNDO
# ---------------------------------------------------------------------------


def test_style_decision_command_undo_and_redo() -> None:
    from epubarchiver.undo_commands import StyleChange, StyleDecisionCommand

    w1 = Word(text="italik", bbox=BBox(100, 100, 180, 136), style=Style.ITALIC, style_status=StyleStatus.PENDING)
    w2 = Word(text="kalin", bbox=BBox(190, 100, 270, 136), style=Style.BOLD, style_status=StyleStatus.PENDING)
    line = Line.from_words([w1, w2], height=36)
    page = Page(number=1, pdf_index=0, width=1000, height=1400, lines=[line], status=PageStatus.PROCESSED)
    page.assign_ids()
    project = Project(pdf_path="t.pdf", pdf_sha256="h", pages=[page])

    touched: list[set[int]] = []
    stack = UndoStack()
    cmd = StyleDecisionCommand(
        project,
        [
            StyleChange(1, w1.id, Style.ITALIC, StyleStatus.PENDING, Style.ITALIC, StyleStatus.APPROVED),
            StyleChange(1, w2.id, Style.BOLD, StyleStatus.PENDING, Style.BOLD, StyleStatus.REJECTED),
        ],
        description="Stil kararı",
        on_change=lambda pages: touched.append(set(pages)),
    )
    stack.push(cmd)
    assert w1.style_status is StyleStatus.APPROVED
    assert w2.style_status is StyleStatus.REJECTED
    assert touched[-1] == {1}

    stack.undo()
    assert w1.style_status is StyleStatus.PENDING
    assert w2.style_status is StyleStatus.PENDING

    stack.redo()
    assert w1.style_status is StyleStatus.APPROVED
    assert w2.style_status is StyleStatus.REJECTED


def test_simple_mode_and_editor_have_visible_undo_redo_with_shortcuts(qapp: QApplication) -> None:
    from epubarchiver.ui.simple_mode import SimpleModeWidget

    stack = UndoStack()
    simple = SimpleModeWidget(stack, _wordlist)
    assert hasattr(simple, "undo_btn") and hasattr(simple, "redo_btn")
    assert "Ctrl+Z" in simple.undo_btn.toolTip()
    assert "Ctrl+Y" in simple.redo_btn.toolTip()
    assert not simple.undo_btn.isEnabled()
    assert not simple.redo_btn.isEnabled()

    ed = simple.text_editor
    assert "Ctrl+Z" in ed.undo_btn.toolTip()
    assert "Ctrl+Y" in ed.redo_btn.toolTip()
    simple.close()


# ---------------------------------------------------------------------------
# 1) STİL ONAYI METİN DÜZENLEYİCİDE (Ctrl+Enter / Ctrl+Del / F4, düz Enter böler)
# ---------------------------------------------------------------------------


def _make_pending_style_project() -> Project:
    w1 = Word(text="Normal", bbox=BBox(100, 100, 180, 136), conf=95.0, source=Source.OCR)
    w2 = Word(
        text="italik",
        bbox=BBox(190, 100, 260, 136),
        conf=95.0,
        style=Style.ITALIC,
        style_status=StyleStatus.PENDING,
        source=Source.OCR,
    )
    w3 = Word(
        text="öbek",
        bbox=BBox(270, 100, 330, 136),
        conf=95.0,
        style=Style.ITALIC,
        style_status=StyleStatus.PENDING,
        source=Source.OCR,
    )
    w4 = Word(text="sonra", bbox=BBox(340, 100, 410, 136), conf=95.0, source=Source.OCR)
    w5 = Word(
        text="vurgulu",
        bbox=BBox(420, 100, 510, 136),
        conf=95.0,
        style=Style.BOLD_ITALIC,
        style_status=StyleStatus.PENDING,
        source=Source.OCR,
    )
    line = Line.from_words([w1, w2, w3, w4, w5], height=36, role=LineRole.BODY, para_start=ParaStart.FORCED_ON)
    page = Page(number=1, pdf_index=0, width=1000, height=1400, lines=[line], status=PageStatus.PROCESSED)
    page.assign_ids()
    return Project(pdf_path="t.pdf", pdf_sha256="h", metadata=Metadata(title="T"), pages=[page])


def test_inline_style_review_approve_reject_undo_and_plain_enter_splits(qapp: QApplication) -> None:
    from PyQt6.QtGui import QTextCharFormat

    project = _make_pending_style_project()
    page = project.pages[0]
    stack = UndoStack()
    view = TextEditorView(stack, _wordlist)
    view.load_project(project)

    # Pending words have dashed underline + colored background in editor
    assert view.pending_style_count() == 2  # "italik öbek" + "vurgulu"
    doc = view.editor.document()
    probe = QTextCursor(doc)
    probe.setPosition(9)  # inside "italik"
    fmt = probe.charFormat()
    assert fmt.underlineStyle() == QTextCharFormat.UnderlineStyle.DashUnderline
    assert fmt.background().style() != Qt.BrushStyle.NoBrush

    # Jump to first pending via F4 -> style review bar becomes visible and PDF highlights word
    view.editor.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_F4, Qt.KeyboardModifier.NoModifier))
    assert not view.style_review_bar.isHidden()
    assert view._highlighted_word_id == page.lines[0].words[1].id

    # Plain Enter on pending word MUST split paragraph, NOT approve style!
    cur = view.editor.textCursor()
    cur.setPosition(7)  # start of "italik"
    view.editor.setTextCursor(cur)
    view.editor.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier))
    assert doc.blockCount() == 2
    assert page.lines[1].words[0].style_status is StyleStatus.PENDING
    stack.undo()
    view.refresh_current_section()
    assert doc.blockCount() == 1

    # Ctrl+Enter approves the pending span ("italik öbek") and is undoable
    view.jump_to_next_pending_style()
    view.editor.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier))
    assert page.lines[0].words[1].style_status is StyleStatus.APPROVED
    assert page.lines[0].words[2].style_status is StyleStatus.APPROVED
    assert view.pending_style_count() == 1

    # Undo restores PENDING
    stack.undo()
    assert page.lines[0].words[1].style_status is StyleStatus.PENDING
    assert page.lines[0].words[2].style_status is StyleStatus.PENDING

    # Redo re-approves, then Ctrl+Del rejects the second pending ("vurgulu")
    stack.redo()
    view.refresh_current_section()
    assert view.jump_to_next_pending_style()
    view.editor.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Delete, Qt.KeyboardModifier.ControlModifier))
    assert page.lines[0].words[4].style_status is StyleStatus.REJECTED
    assert view.pending_style_count() == 0

    # Undo reject -> approve all -> undo approve all
    stack.undo()
    view.refresh_current_section()
    assert view.pending_style_count() == 1
    view.approve_all_pending_styles()
    assert page.lines[0].words[4].style_status is StyleStatus.APPROVED
    assert view.pending_style_count() == 0
    stack.undo()
    assert page.lines[0].words[4].style_status is StyleStatus.PENDING
    view.close()


def test_simple_mode_style_card_opens_editor_at_first_pending_style(qapp: QApplication) -> None:
    from epubarchiver.review import ReviewStats
    from epubarchiver.ui.simple_mode import SimpleModeWidget

    project = _make_pending_style_project()
    stack = UndoStack()
    simple = SimpleModeWidget(stack, _wordlist)
    simple.text_editor.load_project(project)
    simple.update_review_cards("Test", ReviewStats(pending_styles=2))
    simple.show_step("review")

    simple.card_styles.clicked.emit()
    assert simple.stack.currentIndex() == SimpleModeWidget.PAGE_EDITOR
    assert not simple.text_editor.style_review_bar.isHidden()
    assert simple.text_editor._highlighted_word_id == project.pages[0].lines[0].words[1].id
    simple.close()


# ---------------------------------------------------------------------------
# 4) PDF ÖNİZLEMESİ ETKİLEŞİMLİ (zoom korunumu, dirençli sayfa geçişi, tıkla->imleç)
# ---------------------------------------------------------------------------


def test_interactive_pdf_preview_zoom_persistence_edge_resistance_and_word_click(qapp: QApplication) -> None:
    from PyQt6.QtCore import QPoint, QPointF
    from PyQt6.QtGui import QMouseEvent, QWheelEvent

    w1 = Word(text="Birinci", bbox=BBox(100, 100, 220, 140), conf=95.0, source=Source.OCR)
    w2 = Word(text="hedef", bbox=BBox(240, 100, 340, 140), conf=95.0, source=Source.OCR)
    w3 = Word(text="kelime", bbox=BBox(360, 100, 480, 140), conf=95.0, source=Source.OCR)
    p1 = Page(
        number=1,
        pdf_index=0,
        width=800,
        height=1200,
        lines=[Line.from_words([w1, w2, w3], height=40, para_start=ParaStart.FORCED_ON)],
        status=PageStatus.PROCESSED,
    )
    p2 = Page(
        number=2,
        pdf_index=1,
        width=800,
        height=1200,
        lines=[Line.from_words([Word(text="İkinci", bbox=BBox(100, 100, 220, 140), conf=95.0)], height=40, para_start=ParaStart.FORCED_ON)],
        status=PageStatus.PROCESSED,
    )
    p1.assign_ids()
    p2.assign_ids()
    project = Project(pdf_path="t.pdf", pdf_sha256="h", metadata=Metadata(title="T"), pages=[p1, p2])

    stack = UndoStack()
    view = TextEditorView(stack, _wordlist)
    view.resize(1200, 800)
    dummy = np.full((1200, 800), 235, dtype=np.uint8)
    view.page_image_needed.connect(lambda pn: view.set_preview_page(pn, dummy, project.page_by_number(pn)))
    view.load_project(project)

    # Corner zoom controls exist
    assert hasattr(view.preview, "zoom_in_btn")
    assert hasattr(view.preview, "zoom_out_btn")
    assert hasattr(view.preview, "fit_btn")

    # Zoom in -> change page -> zoom level is preserved
    view.preview.zoom_in_btn.click()
    zoom_after = view.preview.transform().m11()
    assert not view.preview._fit
    view.set_preview_page(2, dummy, p2)
    view._preview_page_num = 2
    view.set_preview_page(2, dummy, p2)
    assert abs(view.preview.transform().m11() - zoom_after) < 1e-4

    # Back to page 1, test double-click -> fit_width
    view._preview_page_num = 1
    view.set_preview_page(1, dummy, p1)
    dbl = QMouseEvent(
        QEvent.Type.MouseButtonDblClick,
        QPointF(50, 50),
        QPointF(50, 50),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    view.preview.mouseDoubleClickEvent(dbl)
    assert not view.preview._fit

    # Edge-scroll resistance: at bottom of page 1, first downward wheel arms resistance (stays page 1),
    # second downward wheel advances to page 2!
    vbar = view.preview.verticalScrollBar()
    vbar.setValue(vbar.maximum())
    step_events: list[int] = []
    view.preview.page_step_requested.connect(step_events.append)
    down_wheel = QWheelEvent(
        QPointF(50, 50),
        QPointF(50, 50),
        QPoint(0, 0),
        QPoint(0, -120),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    view.preview.wheelEvent(down_wheel)
    assert step_events == []  # first step resisted
    view.preview.wheelEvent(down_wheel)
    assert step_events == [1]  # second step advances
    assert view._preview_page_num == 2

    # Clicking word "hedef" on page 1 moves text editor cursor to "hedef"
    view._preview_page_num = 1
    view.set_preview_page(1, dummy, p1)
    target_word = p1.lines[0].words[1]
    view.preview.word_clicked.emit(1, target_word.id)
    assert view.editor.textCursor().selectedText() == "hedef"
    view.close()


def test_auto_approved_style_marker_filter_and_one_click_reject(qapp: QApplication) -> None:
    from PyQt6.QtGui import QTextCharFormat

    w1 = Word(text="Normal", bbox=BBox(100, 100, 180, 136), conf=95.0, source=Source.OCR)
    w2 = Word(
        text="dominus",
        bbox=BBox(190, 100, 290, 136),
        conf=95.0,
        style=Style.ITALIC,
        style_status=StyleStatus.APPROVED,
        style_score=4.5,
        style_auto=True,
        source=Source.OCR,
    )
    w3 = Word(text="dedi", bbox=BBox(300, 100, 360, 136), conf=95.0, source=Source.OCR)
    line = Line.from_words([w1, w2, w3], height=36, role=LineRole.BODY, para_start=ParaStart.FORCED_ON)
    page = Page(number=1, pdf_index=0, width=1000, height=1400, lines=[line], status=PageStatus.PROCESSED)
    page.assign_ids()
    project = Project(pdf_path="t.pdf", pdf_sha256="h", metadata=Metadata(title="T"), pages=[page])

    stack = UndoStack()
    view = TextEditorView(stack, _wordlist)
    view.load_project(project)

    assert view.pending_style_count() == 0
    assert view.auto_approved_style_count() == 1
    assert view.show_auto_styles_btn.isEnabled()
    assert "1" in view.show_auto_styles_btn.text()

    # Auto-approved word has light dotted underline and italic style
    probe = QTextCursor(view.editor.document())
    probe.setPosition(9)  # inside "dominus"
    fmt = probe.charFormat()
    assert fmt.fontItalic()
    assert fmt.underlineStyle() == QTextCharFormat.UnderlineStyle.DotLine

    # Clicking "Otomatik Onaylı" filter jumps to the auto-approved span and shows review bar
    view.show_auto_styles_btn.click()
    assert view.show_auto_styles_btn.isChecked()
    assert not view.style_review_bar.isHidden()
    assert "Otomatik onaylandı" in view.style_bar_label.text()

    # One-click reject rejects the word and clears style_auto
    view.reject_style_btn.click()
    assert w2.style_status is StyleStatus.REJECTED
    assert w2.style_auto is False
    assert view.auto_approved_style_count() == 0

    # Undo restores APPROVED + style_auto=True
    stack.undo()
    assert w2.style_status is StyleStatus.APPROVED
    assert w2.style_auto is True
    view.close()


def test_possible_scene_break_one_click_add_remove_and_undo(qapp: QApplication) -> None:
    from epubarchiver.models import SceneBreak

    p1_lines = [
        Line.from_words([Word(f"Satır {i} normal metin devam ediyor.", BBox(200, 200 + i * 60, 1300, 240 + i * 60))], height=40)
        for i in range(7)
    ]
    p1_lines.append(Line.from_words([Word("Her şey bitti.", BBox(200, 200 + 7 * 60, 520, 240 + 7 * 60))], height=40))
    p2_lines = [
        Line.from_words([Word("Ertesi sabah güneş doğduğunda yola çıktık.", BBox(200, 200, 1280, 240))], height=40),
        Line.from_words([Word("Uzun yol boyunca kimse konuşmadı.", BBox(200, 260, 1250, 300))], height=40),
        Line.from_words([Word("Ufukta şehrin kuleleri görünüyordu.", BBox(200, 320, 1200, 360))], height=40),
    ]
    p1 = Page(number=1, pdf_index=0, width=1500, height=2000, lines=p1_lines, status=PageStatus.PROCESSED)
    p2 = Page(number=2, pdf_index=1, width=1500, height=2000, lines=p2_lines, status=PageStatus.PROCESSED)
    p1.assign_ids()
    p2.assign_ids()
    project = Project(pdf_path="t.pdf", pdf_sha256="h", metadata=Metadata(title="T"), pages=[p1, p2])

    stack = UndoStack()
    view = TextEditorView(stack, _wordlist)
    view.load_project(project)

    sec = view._current_section()
    assert sec is not None
    kinds = [p.kind for p in sec.paragraphs]
    assert "possible_gap" in kinds
    pg_idx = kinds.index("possible_gap")

    # Place cursor on possible_gap block -> contextual bar appears with Add + Dismiss
    view._restore_cursor(pg_idx, 0)
    assert not view.scene_break_bar.isHidden()
    assert not view.add_scene_break_btn.isHidden()

    # One-click Add -> FORCED_ON, block becomes "gap"
    view.add_scene_break_btn.click()
    assert p2.lines[0].scene_break is SceneBreak.FORCED_ON
    assert view._current_section().paragraphs[pg_idx].kind == "gap"

    # One-click Remove on "gap" -> FORCED_OFF, gap removed
    view._restore_cursor(pg_idx, 0)
    view.remove_scene_break_btn.click()
    assert p2.lines[0].scene_break is SceneBreak.FORCED_OFF
    assert "gap" not in [p.kind for p in view._current_section().paragraphs]

    # Undo restores FORCED_ON -> Undo again restores AUTO
    stack.undo()
    assert p2.lines[0].scene_break is SceneBreak.FORCED_ON
    stack.undo()
    assert p2.lines[0].scene_break is SceneBreak.AUTO
    view.close()


def test_scene_break_project_setting_overrides_app_setting(qapp: QApplication, tmp_path: Path) -> None:
    from PyQt6.QtCore import QSettings
    from epubarchiver.ui.settings import AppSettings, SettingsDialog

    app_settings = AppSettings(QSettings(str(tmp_path / "sb.ini"), QSettings.Format.IniFormat))
    assert app_settings.scene_break_style == "asterisks"

    dlg = SettingsDialog(app_settings)
    # Asterism option must carry Kindle warning note
    labels = [dlg.scene_break_style.itemText(i) for i in range(dlg.scene_break_style.count())]
    assert any("⁂" in lbl and "Kindle" in lbl for lbl in labels)
    ast_idx = dlg.scene_break_style.findData("asterism")
    assert ast_idx >= 0
    dlg.scene_break_style.setCurrentIndex(ast_idx)
    dlg.accept()
    assert app_settings.scene_break_style == "asterism"

    # Existing project keeps its own setting ("space"), overriding app setting ("asterism")
    proj = Project(pdf_path="t.pdf", pdf_sha256="h")
    proj.settings.scene_break_style = "space"
    assert proj.settings.scene_break_style == "space"
    assert proj.settings.scene_break_style != app_settings.scene_break_style


def test_scene_break_menu_action_updates_project_and_epub(qapp: QApplication, tmp_path: Path) -> None:
    """Kitap > Sahne Geçişi Gösterimi menu action must update project setting, menu checkmark,
    dirty state, and exported EPUB XHTML without raising AttributeError."""
    import zipfile
    from PyQt6.QtCore import QSettings
    from epubarchiver import epub_builder, text_flow
    from epubarchiver.ui.main_window import MainWindow
    from epubarchiver.ui.settings import AppSettings

    lines = [
        Line.from_words([Word("Birinci", BBox(100, 100, 220, 140)), Word("satır.", BBox(230, 100, 350, 140))], height=40),
        Line.from_words([Word("İkinci", BBox(100, 160, 220, 200)), Word("satır.", BBox(230, 160, 350, 200))], height=40),
        Line.from_words([Word("Üçüncü", BBox(100, 220, 220, 260)), Word("satır.", BBox(230, 220, 350, 260))], height=40),
        Line.from_words([Word("Yeni", BBox(100, 350, 220, 390)), Word("sahne.", BBox(230, 350, 350, 390))], height=40),
    ]
    pg = Page(number=1, pdf_index=0, width=1000, height=1400, lines=lines, status=PageStatus.PROCESSED)
    pg.assign_ids()
    proj = Project(pdf_path="t.pdf", pdf_sha256="h", metadata=Metadata(title="T"), pages=[pg])

    settings = AppSettings(QSettings(str(tmp_path / "mw_sb.ini"), QSettings.Format.IniFormat))
    window = MainWindow(settings)
    window.project = proj
    window.dirty = False
    window._update_actions()
    assert window.scene_break_actions["asterisks"].isChecked()

    # Trigger "Boşluk" menu action -> must not raise AttributeError!
    window.scene_break_actions["space"].trigger()
    assert proj.settings.scene_break_style == "space"
    assert window.scene_break_actions["space"].isChecked()
    assert not window.scene_break_actions["asterisks"].isChecked()
    assert window.dirty is True

    # Export to EPUB -> reflects selected "space" mode
    doc = text_flow.build_document(proj, _wordlist())
    epub_path = tmp_path / "menu_sb.epub"
    epub_builder.build_epub(doc, proj.metadata, epub_path, scene_break_style=proj.settings.scene_break_style)
    with zipfile.ZipFile(epub_path) as zf:
        xhtml = "\n".join(zf.read(n).decode("utf-8") for n in zf.namelist() if n.endswith(".xhtml"))
    assert '<p class="sahne-bosluk">&#160;</p>' in xhtml

    window.dirty = False
    window.close()







