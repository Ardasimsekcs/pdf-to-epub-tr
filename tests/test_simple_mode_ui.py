from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pymupdf
import pytest
from PyQt6.QtCore import QEvent, QMimeData, QPointF, QSettings, Qt, QUrl
from PyQt6.QtGui import QDragEnterEvent, QKeyEvent, QTextCursor, QUndoStack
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
from epubarchiver.text_flow import build_document
from epubarchiver.turkish import WordList
from epubarchiver.ui.main_window import MainWindow
from epubarchiver.ui.settings import AppSettings
from epubarchiver.ui.simple_mode import ReviewStats
from epubarchiver.ui.start_screen import RecentBookInfo, StartScreen
from epubarchiver.ui.text_editor_view import TextEditorView


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def _make_settings(tmp_path: Path) -> AppSettings:
    store = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    store.clear()
    return AppSettings(store)


def _make_pdf(path: Path) -> Path:
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=600)
    page.insert_text((50, 80), "1 - DEFNE")
    page.insert_text((50, 140), "Kizil tozlar yukseliyordu.")
    doc.save(path)
    doc.close()
    return path


def _make_line(words_text: list[str], y: int, *, role: LineRole = LineRole.BODY, para_start: ParaStart = ParaStart.AUTO, height: int = 36) -> Line:
    words: list[Word] = []
    x = 120
    for txt in words_text:
        w = max(30, len(txt) * 18)
        words.append(Word(text=txt, bbox=BBox(x, y, x + w, y + height), conf=92.0, source=Source.OCR))
        x += w + 12
    return Line.from_words(words, height=height, role=role, para_start=para_start)


def _make_project(pdf_path: Path) -> Project:
    lines = [
        _make_line(["1", "—", "DEFNE"], 80, role=LineRole.CHAPTER_TITLE, height=56),
        _make_line(["Rogue", "eski", "bir", "şarkı", "söyledi."], 180, para_start=ParaStart.FORCED_ON),
        _make_line(["İkinci", "paragraf", "burada."], 240, para_start=ParaStart.FORCED_ON),
    ]
    lines[1].words[0].conf = 55.0
    page = Page(number=1, pdf_index=0, width=1200, height=1800, lines=lines, status=PageStatus.PROCESSED)
    page.assign_ids()
    return Project(
        pdf_path=str(pdf_path),
        pdf_sha256="deadbeef",
        metadata=Metadata(title="Kızıl Yükseliş", author="Pierce Brown"),
        pages=[page],
        chapters=[Chapter(title="1 — DEFNE", start_line_id=lines[0].id, level=1)],
    )


def test_start_screen_continue_card_and_recent_list(qapp: QApplication, tmp_path: Path) -> None:
    screen = StartScreen()
    screen.set_recent_books([])
    assert screen.continue_card.isHidden()
    assert screen.recent_list.isHidden()

    proj = tmp_path / "kizil.epubproje.json"
    proj.write_text("{}", encoding="utf-8")
    screen.set_recent_books([
        RecentBookInfo(path=str(proj), title="Kızıl Yükseliş", step="review", pending_text="12 italik onay bekliyor")
    ])
    assert not screen.continue_card.isHidden()
    assert "Kızıl Yükseliş" in screen.continue_title.text()
    assert "Kontrol Et" in screen.continue_meta.text()
    assert "12 italik onay bekliyor" in screen.continue_meta.text()

    emitted: list[tuple[str, str]] = []
    screen.project_open_requested.connect(lambda p, s: emitted.append((p, s)))
    screen.continue_btn.click()
    assert emitted == [(str(proj), "review")]
    screen.close()


def test_mode_switch_persists_and_hides_docks(qapp: QApplication, tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    assert settings.ui_mode == "simple"

    win = MainWindow(settings)
    assert win.is_simple_mode
    assert win.central_stack.currentWidget() is win.start_screen
    assert win.toolbar.isHidden()
    assert all(d.isHidden() for d in win._docks)

    win.set_ui_mode("advanced")
    assert settings.ui_mode == "advanced"
    assert not win.is_simple_mode
    assert win.central_stack.currentWidget() is win.view
    assert not win.toolbar.isHidden()
    assert all(not d.isHidden() for d in win._docks)

    win.set_ui_mode("simple")
    assert settings.ui_mode == "simple"
    assert win.central_stack.currentWidget() is win.start_screen
    assert win.toolbar.isHidden()
    win.close()


def test_restore_last_simple_vs_advanced(qapp: QApplication, tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    proj_file = tmp_path / "kitap.epubproje.json"
    proj_file.write_text("{}", encoding="utf-8")
    settings.last_project = str(proj_file)
    settings.add_recent(str(proj_file))
    settings.set_recent_summary(str(proj_file), "Altın Oğul", "review", "5 italik onay bekliyor")

    win = MainWindow(settings)
    with patch.object(win, "open_project_async") as mock_open:
        win.restore_last()
        mock_open.assert_not_called()
        assert win.central_stack.currentWidget() is win.start_screen
        assert not win.start_screen.continue_card.isHidden()
        assert "Altın Oğul" in win.start_screen.continue_title.text()

        win.set_ui_mode("advanced")
        win.restore_last()
        mock_open.assert_called_once_with(proj_file)
    win.close()


def test_simple_mode_review_cards_visibility(qapp: QApplication, tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    win = MainWindow(settings)
    sm = win.simple_mode

    sm.update_review_cards("Kitap", ReviewStats(pending_styles=0, chapter_count=0, suspect_chapters=0, suspicious_words=0))
    assert sm.card_styles.isHidden()
    assert sm.card_chapters.isHidden()
    assert sm.card_suspicious.isHidden()
    assert not sm.card_editor.isHidden()
    assert not sm.all_good_lbl.isHidden()
    assert not sm.skip_export_btn.isHidden()

    sm.update_review_cards("Kitap", ReviewStats(pending_styles=7, chapter_count=12, suspect_chapters=2, suspicious_words=5))
    assert not sm.card_styles.isHidden()
    assert "7 italik" in sm.card_styles.title_lbl.text()
    assert not sm.card_chapters.isHidden()
    assert "12 bölüm" in sm.card_chapters.title_lbl.text()
    assert "2 şüpheli" in sm.card_chapters.title_lbl.text()
    assert not sm.card_suspicious.isHidden()
    assert "5 şüpheli" in sm.card_suspicious.title_lbl.text()
    assert sm.all_good_lbl.isHidden()
    win.close()


def test_drag_enter_accepts_pdf_and_rejects_txt(qapp: QApplication, tmp_path: Path) -> None:
    win = MainWindow(_make_settings(tmp_path))

    pdf_mime = QMimeData()
    pdf_mime.setUrls([QUrl.fromLocalFile(str(tmp_path / "roman.pdf"))])
    ev_pdf = QDragEnterEvent(QPointF(10, 10).toPoint(), Qt.DropAction.CopyAction, pdf_mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    win.dragEnterEvent(ev_pdf)
    assert ev_pdf.isAccepted()

    txt_mime = QMimeData()
    txt_mime.setUrls([QUrl.fromLocalFile(str(tmp_path / "not.txt"))])
    ev_txt = QDragEnterEvent(QPointF(10, 10).toPoint(), Qt.DropAction.CopyAction, txt_mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    win.dragEnterEvent(ev_txt)
    assert not ev_txt.isAccepted()
    win.close()


def test_text_editor_view_interactions_and_undo(qapp: QApplication, tmp_path: Path) -> None:
    pdf = _make_pdf(tmp_path / "kitap.pdf")
    project = _make_project(pdf)
    wl = WordList({"şarkı": 1500, "eski": 2000})
    stack = QUndoStack()
    needed_pages: list[int] = []
    recorded: list[object] = []

    view = TextEditorView(stack, lambda: wl)
    view.page_image_needed.connect(lambda p: needed_pages.append(p))
    view.corrections_recorded.connect(lambda recs: recorded.extend(recs))
    view.load_project(project)

    assert needed_pages == [1]
    assert view.title_edit.text() == "1 — DEFNE"
    assert view.editor.document().blockCount() == 2

    # 1. Edit first word directly ("Rogue" -> "Roque") and commit
    cur = view.editor.textCursor()
    cur.setPosition(0)
    cur.setPosition(5, QTextCursor.MoveMode.KeepAnchor)
    cur.insertText("Roque")
    view.editor.setTextCursor(cur)
    assert view.commit_pending_edits()
    assert project.pages[0].lines[1].words[0].text == "Roque"
    assert project.pages[0].lines[1].words[0].source is Source.MANUAL
    assert len(recorded) == 1

    # 2. Select second word ("eski") and press Ctrl+I for approved italic
    cur = view.editor.textCursor()
    cur.setPosition(6)
    cur.setPosition(10, QTextCursor.MoveMode.KeepAnchor)
    view.editor.setTextCursor(cur)
    view.editor.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_I, Qt.KeyboardModifier.ControlModifier))
    assert project.pages[0].lines[1].words[1].style is Style.ITALIC
    assert project.pages[0].lines[1].words[1].style_status is StyleStatus.APPROVED

    # 3. Press Enter before "şarkı" to split paragraph
    text0 = view.editor.document().findBlockByNumber(0).text()
    pos_sarki = text0.index("şarkı")
    cur = view.editor.textCursor()
    cur.setPosition(pos_sarki)
    view.editor.setTextCursor(cur)
    view.editor.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier))
    doc = build_document(project, wl)
    assert len(doc.sections[0].blocks) == 3

    # 4. Press Backspace at start of block 1 to merge back
    blk1 = view.editor.document().findBlockByNumber(1)
    cur = view.editor.textCursor()
    cur.setPosition(blk1.position())
    view.editor.setTextCursor(cur)
    view.editor.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Backspace, Qt.KeyboardModifier.NoModifier))
    doc2 = build_document(project, wl)
    assert len(doc2.sections[0].blocks) == 2

    # 5. Rename chapter title by clicking/editing title_edit
    view.title_edit.setText("1 — KIZIL DEFNE")
    view._on_title_edited()
    assert project.chapters[0].title == "1 — KIZIL DEFNE"

    # 6. Undo brings back chapter title
    stack.undo()
    assert project.chapters[0].title == "1 — DEFNE"
    view.close()
