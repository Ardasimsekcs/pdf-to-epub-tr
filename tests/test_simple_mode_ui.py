from __future__ import annotations

import zipfile
from pathlib import Path
from unittest.mock import patch

import pymupdf
import pytest
from PyQt6.QtCore import QEvent, QEventLoop, QMimeData, QPointF, QSettings, Qt, QTimer, QUrl
from PyQt6.QtGui import QDragEnterEvent, QDropEvent, QKeyEvent, QTextCursor
from PyQt6.QtWidgets import QApplication, QFileDialog, QMessageBox

from epubarchiver import project_store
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
from epubarchiver.project_store import PROJECT_SUFFIX, pdf_sha256
from epubarchiver.text_flow import build_document
from epubarchiver.turkish import WordList
from epubarchiver.ui import workers
from epubarchiver.ui.main_window import MainWindow
from epubarchiver.ui.settings import AppSettings
from epubarchiver.ui.simple_mode import ReviewStats
from epubarchiver.ui.start_screen import RecentBookInfo, StartScreen
from epubarchiver.ui.text_editor_view import TextEditorView
from epubarchiver.undo_commands import UndoStack
from test_epub_uretici import _isolate, _resources, make_book, needs_fonts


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
    stack = UndoStack()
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


def _wait_for(condition, timeout_ms: int = 15_000) -> None:
    loop = QEventLoop()
    timer = QTimer()
    timer.setInterval(20)
    timer.timeout.connect(lambda: loop.quit() if condition() else None)
    timer.start()
    QTimer.singleShot(timeout_ms, loop.quit)
    loop.exec()
    timer.stop()
    assert condition(), "koşul zamanında sağlanmadı"


def _wait_idle(window: MainWindow, timeout_ms: int = 20_000) -> None:
    _wait_for(lambda: not window.busy, timeout_ms)


def _setup_window(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> MainWindow:
    _isolate(monkeypatch, tmp_path)
    monkeypatch.setattr(workers, "_resources", _resources())
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: pytest.fail(f"beklenmeyen uyarı: {a[2]}"))
    settings = _make_settings(tmp_path)
    settings.auto_style_scan = False
    win = MainWindow(settings)
    assert win.is_simple_mode
    return win


@needs_fonts
def test_simple_mode_new_pdf_button_starts_scan_automatically(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    win = _setup_window(tmp_path, monkeypatch)
    try:
        pdf = make_book(tmp_path / "Yeni Roman.pdf")
        monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(pdf), "PDF (*.pdf)"))

        scan_calls: list[tuple[list[int] | None, bool]] = []
        real_scan = win.scan

        def spy_scan(numbers: list[int] | None, rescan: bool) -> None:
            scan_calls.append((numbers, rescan))
            real_scan(numbers, rescan)
            assert not win.simple_mode.scan_bar.isHidden()
            assert not win.simple_mode.stop_scan_btn.isHidden()
            assert win.simple_mode.scan_btn.isHidden()

        monkeypatch.setattr(win, "scan", spy_scan)

        win.start_screen.pick_pdf_btn.click()
        _wait_for(lambda: len(scan_calls) == 1)
        _wait_idle(win)

        assert win.project is not None
        assert all(p.status is PageStatus.PROCESSED for p in win.project.pages)
        assert win.central_stack.currentWidget() is win.simple_mode
        assert win.simple_mode.current_step == "review"
    finally:
        win.close()


@needs_fonts
def test_simple_mode_drag_drop_new_pdf_starts_scan_automatically(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    win = _setup_window(tmp_path, monkeypatch)
    try:
        pdf = make_book(tmp_path / "Surukle Roman.pdf")

        scan_calls: list[tuple[list[int] | None, bool]] = []
        real_scan = win.scan

        def spy_scan(numbers: list[int] | None, rescan: bool) -> None:
            scan_calls.append((numbers, rescan))
            real_scan(numbers, rescan)

        monkeypatch.setattr(win, "scan", spy_scan)

        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(pdf))])
        ev = QDropEvent(
            QPointF(20, 20),
            Qt.DropAction.CopyAction,
            mime,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        win.dropEvent(ev)
        assert ev.isAccepted()
        _wait_for(lambda: len(scan_calls) == 1)
        _wait_idle(win)

        assert win.project is not None
        assert all(p.status is PageStatus.PROCESSED for p in win.project.pages)
        assert win.simple_mode.current_step == "review"
    finally:
        win.close()


@needs_fonts
def test_simple_mode_existing_scanned_pdf_skips_scan_and_opens_review(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    win = _setup_window(tmp_path, monkeypatch)
    try:
        pdf = make_book(tmp_path / "Taranmis Roman.pdf")
        proj_file = pdf.with_name(pdf.stem + PROJECT_SUFFIX)
        pages = [
            Page(
                number=n,
                pdf_index=n - 1,
                width=1200,
                height=1800,
                lines=[_make_line(["Bir", "adam", "geldi."], 200)],
                status=PageStatus.PROCESSED,
            )
            for n in (1, 2, 3)
        ]
        for p in pages:
            p.assign_ids()
        existing = Project(
            pdf_path=str(pdf),
            pdf_sha256=pdf_sha256(pdf),
            metadata=Metadata(title="Taranmış Roman"),
            pages=pages,
            chapters=[Chapter(title="1 — BÖLÜM 1", start_line_id=pages[0].lines[0].id, level=1)],
        )
        project_store.save(existing, proj_file)

        monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(pdf), "PDF (*.pdf)"))
        scan_calls: list[object] = []
        monkeypatch.setattr(win, "scan", lambda *a, **k: scan_calls.append((a, k)))

        win.start_screen.pick_pdf_btn.click()
        _wait_for(lambda: win.project is not None and not win.busy)

        assert scan_calls == []
        assert win.central_stack.currentWidget() is win.simple_mode
        assert win.simple_mode.current_step == "review"
        assert not win.simple_mode.scan_btn.isHidden()
        assert win.simple_mode.stop_scan_btn.isHidden()
    finally:
        win.close()


@needs_fonts
def test_simple_mode_continue_card_opens_correct_step_and_can_scan(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    win = _setup_window(tmp_path, monkeypatch)
    try:
        pdf = make_book(tmp_path / "Yarim Roman.pdf")
        proj_file = pdf.with_name(pdf.stem + PROJECT_SUFFIX)
        p1 = Page(
            number=1,
            pdf_index=0,
            width=1200,
            height=1800,
            lines=[_make_line(["Bir", "adam", "geldi."], 200)],
            status=PageStatus.PROCESSED,
        )
        p1.assign_ids()
        partial = Project(
            pdf_path=str(pdf),
            pdf_sha256=pdf_sha256(pdf),
            metadata=Metadata(title="Yarım Roman"),
            pages=[p1],
        )
        project_store.save(partial, proj_file)

        win.settings.add_recent(str(proj_file))
        win.settings.set_recent_summary(str(proj_file), "Yarım Roman", "scan", "1/3 sayfa tarandı")
        win.restore_last()
        assert win.central_stack.currentWidget() is win.start_screen
        assert not win.start_screen.continue_card.isHidden()

        # 1) "Devam Et" kartına tıkla → Tara adımında açılmalı, "Taramaya Devam Et" görünür olmalı
        win.start_screen.continue_btn.click()
        _wait_for(lambda: win.project is not None and not win.busy)

        assert win.central_stack.currentWidget() is win.simple_mode
        assert win.simple_mode.current_step == "scan"
        assert not win.simple_mode.scan_btn.isHidden()
        assert win.simple_mode.stop_scan_btn.isHidden()

        # 2) "Taramaya Devam Et" düğmesine basınca kalan sayfalar taranmalı ve Kontrol Et'e geçmeli
        win.simple_mode.scan_btn.click()
        _wait_for(lambda: win.busy)
        _wait_idle(win)

        assert win.project is not None
        assert all(p.status is PageStatus.PROCESSED for p in win.project.pages)
        assert win.simple_mode.current_step == "review"
    finally:
        win.close()


@needs_fonts
def test_simple_mode_end_to_end_pdf_to_epub(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    win = _setup_window(tmp_path, monkeypatch)
    try:
        pdf = make_book(tmp_path / "Uctan Uca.pdf")
        out_epub = tmp_path / "cikti.epub"
        monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(pdf), "PDF (*.pdf)"))

        # 1. PDF Seç → otomatik tarama başlar ve biter
        win.start_screen.pick_pdf_btn.click()
        _wait_for(
            lambda: win.project is not None
            and not win.busy
            and win.simple_mode.current_step == "review"
            and len(win.project.chapters) == 3,
            timeout_ms=25_000,
        )

        # 2. Kontrol Et → Düzenleyiciyi aç, içeriği gör, geri dön
        win.simple_mode.card_editor.button.click()
        assert win.simple_mode.stack.currentIndex() == win.simple_mode.PAGE_EDITOR
        assert "BÖLÜM 1" in win.simple_mode.text_editor.title_edit.text()
        win.simple_mode.show_step("review")
        assert win.simple_mode.current_step == "review"

        # 3. EPUB'a Aktar adımına geç ve EPUB üret
        win.simple_mode.to_export_btn.click()
        assert win.simple_mode.current_step == "export"
        win.simple_mode.export_title_edit.setText("Uçtan Uca Roman")
        win.simple_mode.export_author_edit.setText("Test Yazarı")
        win.simple_mode.export_path_edit.setText(str(out_epub))
        win.simple_mode.export_btn.click()
        _wait_for(lambda: not win.busy and out_epub.is_file(), timeout_ms=20_000)

        assert not win.simple_mode.export_done_card.isHidden()
        with zipfile.ZipFile(out_epub) as zf:
            names = set(zf.namelist())
            assert "mimetype" in names
            assert "OEBPS/bolum_001.xhtml" in names
            ch1 = zf.read("OEBPS/bolum_001.xhtml").decode("utf-8")
            assert "Bir adam geldi" in ch1
    finally:
        win.close()
