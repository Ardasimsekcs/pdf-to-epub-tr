from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PyQt6.QtWidgets")

from PyQt6.QtCore import QPointF, QSettings, Qt  # noqa: E402
from PyQt6.QtGui import QKeySequence, QMouseEvent  # noqa: E402
from PyQt6.QtWidgets import QApplication, QInputDialog, QMenu, QMessageBox  # noqa: E402

from conftest import make_page  # noqa: E402
from epubarchiver.models import BBox, LineRole, Page, PageHalf, PageStatus, ParaStart, Project, Source  # noqa: E402
from epubarchiver.pipeline import PageRef  # noqa: E402
from epubarchiver.search import (  # noqa: E402
    collect_replacements,
    find_word_matches,
    replace_in_text,
    word_matches,
)
from epubarchiver.ui.find_replace_dialog import FindReplaceDialog  # noqa: E402
from epubarchiver.ui.main_window import MainWindow  # noqa: E402
from epubarchiver.ui.page_view import PageView, gray_to_qimage  # noqa: E402
from epubarchiver.ui.settings import AppSettings  # noqa: E402
from epubarchiver.undo_commands import (  # noqa: E402
    EditWordCommand,
    ReplaceAllCommand,
    SetLineRoleCommand,
    SetParaStartCommand,
    SetReviewedCommand,
    SetRoiCommand,
    UndoStack,
    WordChange,
)
from epubarchiver.ui.workers import Job  # noqa: E402


@pytest.fixture(scope="module")
def app() -> QApplication:
    instance = QApplication.instance() or QApplication([])
    assert isinstance(instance, QApplication)
    return instance


def _processed_page(texts: list[str], number: int, status: PageStatus = PageStatus.PROCESSED) -> Page:
    page = make_page(texts, number=number)
    page.status = status
    return page


def _make_project(pages: list[Page], pdf_path: Path) -> Project:
    return Project(pdf_path=str(pdf_path), pdf_sha256="deadbeef", pages=pages)


def _make_window(tmp_path: Path, pages: list[Page], low_conf: float = 70.0) -> MainWindow:
    import pymupdf

    pdf_path = tmp_path / "test.pdf"
    doc = pymupdf.open()
    for _ in range(max(1, len(pages))):
        doc.new_page()
    doc.save(pdf_path)
    doc.close()
    project_file = tmp_path / "test.epubproje.json"
    project = _make_project(pages, pdf_path)
    refs = {p.number: PageRef(pdf_index=p.pdf_index, half=p.half) for p in pages}
    settings = AppSettings(QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat))
    settings.low_conf = low_conf
    window = MainWindow(settings)
    assert window.set_project(project, project_file, refs=refs)
    if window.loader is not None:
        window.loader.stop(500)
        window.loader = None
    return window


def test_undo_commands_unit(app: QApplication, tmp_path: Path) -> None:
    p1 = _processed_page(["İstanbul’un ışığı", "Rogue dedi"], number=1)
    p2 = _processed_page(["Rogue’un kılıcı", "İkinci satır"], number=2)
    p1.lines[0].words[0].source = Source.TEXTLAYER
    p1.lines[1].words[0].source = Source.OCR
    p2.lines[0].words[0].source = Source.OCR
    project = _make_project([p1, p2], tmp_path / "kitap.pdf")
    stack = UndoStack()
    notified: list[set[int]] = []

    # 1. EditWordCommand (including NFC normalization and source restore)
    w0 = p1.lines[0].words[0]
    stack.push(EditWordCommand(project, 1, w0.id, "I\u0307zmir’in", on_change=notified.append))
    assert w0.text == "İzmir’in" and w0.source is Source.MANUAL
    assert notified[-1] == {1}
    stack.undo()
    assert w0.text == "İstanbul’un" and w0.source is Source.TEXTLAYER
    stack.redo()
    assert w0.text == "İzmir’in" and w0.source is Source.MANUAL

    # 2. ReplaceAllCommand (single undo step across pages)
    w_r1 = p1.lines[1].words[0]
    w_r2 = p2.lines[0].words[0]
    changes = [
        WordChange(1, w_r1.id, w_r1.text, w_r1.source, "Roque"),
        WordChange(2, w_r2.id, w_r2.text, w_r2.source, "Roque’un"),
    ]
    stack.push(ReplaceAllCommand(project, changes, on_change=notified.append))
    assert w_r1.text == "Roque" and w_r1.source is Source.MANUAL
    assert w_r2.text == "Roque’un" and w_r2.source is Source.MANUAL
    assert notified[-1] == {1, 2}
    stack.undo()
    assert w_r1.text == "Rogue" and w_r1.source is Source.OCR
    assert w_r2.text == "Rogue’un" and w_r2.source is Source.OCR
    stack.redo()
    assert w_r1.text == "Roque" and w_r2.text == "Roque’un"

    # 3. SetParaStartCommand
    line = p1.lines[1]
    assert line.para_start is ParaStart.AUTO
    stack.push(SetParaStartCommand(project, 1, line.id, ParaStart.FORCED_ON, on_change=notified.append))
    assert line.para_start is ParaStart.FORCED_ON
    stack.undo()
    assert line.para_start is ParaStart.AUTO
    stack.redo()
    assert line.para_start is ParaStart.FORCED_ON

    # 4. SetLineRoleCommand (preserves & restores previous PageStatus)
    assert p1.status is PageStatus.PROCESSED and p1.lines[0].role is LineRole.BODY
    stack.push(SetLineRoleCommand(project, 1, p1.lines[0].id, LineRole.CHAPTER_TITLE, on_change=notified.append))
    assert p1.lines[0].role is LineRole.CHAPTER_TITLE and p1.status is PageStatus.REVIEWED
    stack.undo()
    assert p1.lines[0].role is LineRole.BODY and p1.status is PageStatus.PROCESSED
    stack.redo()
    assert p1.lines[0].role is LineRole.CHAPTER_TITLE and p1.status is PageStatus.REVIEWED

    # 5. SetRoiCommand (draw and clear)
    roi = BBox(50, 60, 1500, 2200)
    stack.push(SetRoiCommand(project, 2, roi, on_change=notified.append))
    assert p2.roi == roi
    stack.push(SetRoiCommand(project, 2, None, on_change=notified.append))
    assert p2.roi is None
    stack.undo()
    assert p2.roi == roi
    stack.undo()
    assert p2.roi is None

    # 6. SetReviewedCommand
    assert p2.status is PageStatus.PROCESSED
    stack.push(SetReviewedCommand(project, 2, PageStatus.REVIEWED, on_change=notified.append))
    assert p2.status is PageStatus.REVIEWED
    stack.undo()
    assert p2.status is PageStatus.PROCESSED
    stack.redo()
    assert p2.status is PageStatus.REVIEWED


def test_turkish_find_and_replace_rules() -> None:
    # Dotted İ/i vs dotless I/ı in Turkish case-insensitive matching
    assert word_matches("İstanbul’un", "istanbul", case_sensitive=False)
    assert word_matches("İSTANBUL", "istanbul", case_sensitive=False)
    assert word_matches("istanbul", "İSTANBUL", case_sensitive=False)
    assert not word_matches("Istanbul", "istanbul", case_sensitive=False)
    assert not word_matches("Işık", "i", case_sensitive=False)
    assert not word_matches("İsim", "ı", case_sensitive=False)
    assert word_matches("Işık", "ışık", case_sensitive=False)
    assert word_matches("ışıklandırma", "IŞIK", case_sensitive=False)
    assert word_matches("I\u0307stanbul", "istanbul", case_sensitive=False)

    # Case-sensitive check
    assert word_matches("İstanbul", "İstanbul", case_sensitive=True)
    assert not word_matches("istanbul", "İstanbul", case_sensitive=True)

    # Replacement preserves suffix and punctuation
    assert replace_in_text("İstanbul’un", "istanbul", "Ankara", case_sensitive=False) == ("Ankara’un", 1)
    assert replace_in_text("ışıklandırma", "IŞIK", "aydın", case_sensitive=False) == ("aydınlandırma", 1)

    # Whole-word matching handles punctuation and apostrophe suffixes
    assert word_matches("Rogue", "rogue", whole_word=True)
    assert word_matches("Rogue,", "rogue", whole_word=True)
    assert word_matches("“Rogue”", "rogue", whole_word=True)
    assert word_matches("Rogue’un", "rogue", whole_word=True)
    assert not word_matches("Rogues", "rogue", whole_word=True)
    assert not word_matches("Progue", "rogue", whole_word=True)
    assert replace_in_text("“Rogue’un,”", "rogue", "Roque", whole_word=True) == ("“Roque’un,”", 1)


def test_pageview_highlight_double_click_and_context_menu(app: QApplication, monkeypatch: pytest.MonkeyPatch) -> None:
    page = _processed_page(["Merhaba dünya", "İkinci satır"], number=1)
    view = PageView()
    view.resize(400, 400)
    view.set_page(page)
    target = page.lines[0].words[1]

    # Highlight adds an overlay item and preserves it across refresh & set_image
    assert view.highlight_word(target.id)
    assert view.highlighted_word_id == target.id
    assert view._highlight_item is not None
    view.refresh()
    assert view.highlighted_word_id == target.id and view._highlight_item is not None
    view.set_image(gray_to_qimage(np.full((page.height, page.width), 255, dtype=np.uint8)))
    assert view.highlighted_word_id == target.id and view._highlight_item is not None

    # Invalid or None clears highlight
    assert not view.highlight_word("olmayan-id")
    assert view.highlighted_word_id is None and view._highlight_item is None

    # Double-click emits word_edit_requested
    requested: list[str] = []
    view.word_edit_requested.connect(requested.append)
    view.fit_width()
    scene_pt = QPointF((target.bbox.x0 + target.bbox.x1) / 2, (target.bbox.y0 + target.bbox.y1) / 2)
    vp_pt = QPointF(view.mapFromScene(scene_pt))
    event = QMouseEvent(
        QMouseEvent.Type.MouseButtonDblClick,
        vp_pt,
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    view.mouseDoubleClickEvent(event)
    assert requested == [target.id]

    # Context menu offers "Kelimeyi Düzenle…" and emits word_edit_requested
    requested.clear()
    seen_labels: list[str] = []

    def fake_exec(menu: QMenu, _pos) -> object:
        for action in menu.actions():
            seen_labels.append(action.text())
            if action.text() == "Kelimeyi Düzenle…":
                return action
        return None

    monkeypatch.setattr(QMenu, "exec", fake_exec)
    from PyQt6.QtGui import QContextMenuEvent

    ctx = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, vp_pt.toPoint())
    view.contextMenuEvent(ctx)
    assert "Kelimeyi Düzenle…" in seen_labels
    assert requested == [target.id]


def test_window_menus_undo_redo_and_manual_word_edit(
    app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    p1 = _processed_page(["İstanbul büyük", "Işık doğar"], number=1)
    p2 = _processed_page(["İkinci sayfa"], number=2)
    window = _make_window(tmp_path, [p1, p2])
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.No)

    # Check Düzen menu and shortcuts
    menu_titles = [a.text() for a in window.menuBar().actions()]
    assert "&Düzen" in menu_titles
    assert QKeySequence("Ctrl+Y") in window.act_redo.shortcuts()
    assert QKeySequence("Ctrl+Shift+Z") in window.act_redo.shortcuts()
    assert QKeySequence("Ctrl+F") in window.act_find_replace.shortcuts()
    assert QKeySequence("Ctrl+H") in window.act_find_replace.shortcuts()
    assert window.act_next_suspicious.shortcut() == QKeySequence("F3")
    assert window.act_prev_suspicious.shortcut() == QKeySequence("Shift+F3")
    assert not window.act_undo.isEnabled() and not window.act_redo.isEnabled()

    # Manual word edit via QInputDialog -> EditWordCommand
    word = p1.lines[0].words[0]
    assert word.source is Source.OCR
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("Ankara", True))
    assert window.edit_word(word.id)
    assert word.text == "Ankara" and word.source is Source.MANUAL
    assert window.dirty and window.act_undo.isEnabled()
    assert "Ankara" in window.page_text.toPlainText()

    # Undo & redo through MainWindow
    window.undo()
    assert word.text == "İstanbul" and word.source is Source.OCR
    assert "İstanbul" in window.page_text.toPlainText()
    assert window.act_redo.isEnabled()
    window.redo()
    assert word.text == "Ankara" and word.source is Source.MANUAL

    # ParaStart, LineRole (status restore), ROI, Reviewed via MainWindow + undo
    window._on_para_start(p1.lines[1].id)
    assert p1.lines[1].para_start is ParaStart.FORCED_ON
    window.undo()
    assert p1.lines[1].para_start is ParaStart.AUTO

    window._on_role(p1.lines[0].id, LineRole.CHAPTER_TITLE)
    assert p1.lines[0].role is LineRole.CHAPTER_TITLE and p1.status is PageStatus.REVIEWED
    window.undo()
    assert p1.lines[0].role is LineRole.BODY and p1.status is PageStatus.PROCESSED

    roi = BBox(100, 100, 1800, 2400)
    window._on_roi_drawn(roi)
    assert p1.roi == roi
    window.clear_roi()
    assert p1.roi is None
    window.undo()
    assert p1.roi == roi
    window.undo()
    assert p1.roi is None

    window.toggle_reviewed()
    assert p1.status is PageStatus.REVIEWED
    window.undo()
    assert p1.status is PageStatus.PROCESSED

    # Opening a new project clears the undo stack
    assert window.undo_stack.count() > 0
    import pymupdf

    other_pdf = tmp_path / "other.pdf"
    doc = pymupdf.open()
    doc.new_page()
    doc.save(other_pdf)
    doc.close()
    p_other = _processed_page(["Yeni kitap"], number=1)
    assert window.set_project(
        _make_project([p_other], other_pdf),
        tmp_path / "other.epubproje.json",
        refs={1: PageRef(0, PageHalf.FULL)},
    )
    if window.loader is not None:
        window.loader.stop(500)
        window.loader = None
    assert window.undo_stack.count() == 0 and not window.act_undo.isEnabled()

    window.dirty = False
    window.close()


def test_find_replace_dialog_turkish_and_single_undo(app: QApplication, tmp_path: Path) -> None:
    p1 = _processed_page(["İstanbul’da", "Işık", "istanbul", "Rogue,"], number=1)
    p2 = _processed_page(["İSTANBUL", "Rogues", "Rogue’un"], number=2)
    p3 = make_page(["İstanbul"], number=3)  # PageStatus.NEW -> must be ignored
    p1.lines[0].words[0].source = Source.TEXTLAYER
    window = _make_window(tmp_path, [p1, p2, p3])

    dialog = window.open_find_replace()
    assert isinstance(dialog, FindReplaceDialog)
    assert not dialog.isModal()
    assert not dialog.case_check.isChecked()
    assert not dialog.whole_word_check.isChecked()

    # Turkish case-insensitive search across pages
    dialog.find_edit.setText("istanbul")
    dialog.replace_edit.setText("İzmir")

    hit1 = window.find_next()
    assert hit1 is not None and hit1[0] == 1 and hit1[1].text == "İstanbul’da"
    assert window.current == 1 and window.view.highlighted_word_id == hit1[1].id

    hit2 = window.find_next()
    assert hit2 is not None and hit2[0] == 1 and hit2[1].text == "istanbul"

    hit3 = window.find_next()
    assert hit3 is not None and hit3[0] == 2 and hit3[1].text == "İSTANBUL"
    assert window.current == 2 and window.view.highlighted_word_id == hit3[1].id

    # Wraps back to first match (skipping NEW page 3)
    hit4 = window.find_next()
    assert hit4 is not None and hit4[0] == 1 and hit4[1].id == hit1[1].id

    # Previous wraps to last match
    prev_hit = window.find_prev()
    assert prev_hit is not None and prev_hit[0] == 2 and prev_hit[1].id == hit3[1].id

    # Single replace on current highlighted word + advance
    assert window.replace_current()
    assert p2.lines[0].words[0].text == "İzmir"
    assert p2.lines[0].words[0].source is Source.MANUAL
    assert window.current == 1 and window.view.highlighted_word_id == p1.lines[0].words[0].id
    window.undo()
    assert p2.lines[0].words[0].text == "İSTANBUL" and p2.lines[0].words[0].source is Source.OCR

    # Replace All across all processed pages as a SINGLE undo step
    count = window.replace_all()
    assert count == 3
    assert p1.lines[0].words[0].text == "İzmir’da" and p1.lines[0].words[0].source is Source.MANUAL
    assert p1.lines[2].words[0].text == "İzmir" and p1.lines[2].words[0].source is Source.MANUAL
    assert p2.lines[0].words[0].text == "İzmir" and p2.lines[0].words[0].source is Source.MANUAL
    assert p3.lines[0].words[0].text == "İstanbul"  # untouched (NEW)

    # Single undo reverts all 3 words and their original sources
    window.undo()
    assert p1.lines[0].words[0].text == "İstanbul’da" and p1.lines[0].words[0].source is Source.TEXTLAYER
    assert p1.lines[2].words[0].text == "istanbul" and p1.lines[2].words[0].source is Source.OCR
    assert p2.lines[0].words[0].text == "İSTANBUL" and p2.lines[0].words[0].source is Source.OCR

    # Whole-word replace: "Rogue," and "Rogue’un" replaced, "Rogues" preserved
    dialog.find_edit.setText("rogue")
    dialog.replace_edit.setText("Roque")
    dialog.whole_word_check.setChecked(True)
    assert window.replace_all() == 2
    assert p1.lines[3].words[0].text == "Roque,"
    assert p2.lines[1].words[0].text == "Rogues"
    assert p2.lines[2].words[0].text == "Roque’un"
    window.undo()
    assert p1.lines[3].words[0].text == "Rogue," and p2.lines[2].words[0].text == "Rogue’un"

    # Busy state blocks replace, undo/redo, word edit, suspicious nav and disables dialog buttons
    window.job = Job()
    window._update_actions()
    assert not dialog.btn_replace.isEnabled() and not dialog.btn_replace_all.isEnabled()
    assert not window.act_undo.isEnabled() and not window.act_redo.isEnabled()
    assert window.replace_all() == 0
    assert not window.replace_current()
    assert window.next_suspicious(1) is None
    assert not window.edit_word(p1.lines[0].words[0].id)
    window.job = None
    window._update_actions()
    assert dialog.btn_replace.isEnabled() and dialog.btn_replace_all.isEnabled()

    # Button clicks drive find/replace via Qt signals
    dialog.whole_word_check.setChecked(False)
    dialog.find_edit.setText("IŞIK")
    dialog.replace_edit.setText("Güneş")
    dialog.btn_next.click()
    assert window.current == 1 and window.view.highlighted_word_id == p1.lines[1].words[0].id
    dialog.btn_replace.click()
    assert p1.lines[1].words[0].text == "Güneş" and p1.lines[1].words[0].source is Source.MANUAL
    dialog.btn_replace_all.click()  # no more matches -> status updated cleanly
    assert "bulunamadı" in dialog.status_label.text()
    window.act_undo.trigger()
    assert p1.lines[1].words[0].text == "Işık" and p1.lines[1].words[0].source is Source.OCR
    window.act_redo.trigger()
    assert p1.lines[1].words[0].text == "Güneş"

    window.dirty = False
    window.close()


def test_suspicious_word_navigation_and_wrapping(app: QApplication, tmp_path: Path) -> None:
    p1 = _processed_page(["Normal kelime", "Şüpheli1 normal"], number=1)
    p2 = _processed_page(["Temiz sayfa"], number=2)
    p3 = _processed_page(["AdDüzeltme başka", "Şüpheli3"], number=3, status=PageStatus.REVIEWED)
    p4 = make_page(["Taranmamış"], number=4)  # PageStatus.NEW -> skipped
    p1.lines[1].words[0].conf = 52.0
    p3.lines[0].words[0].conf = 50.0  # e.g. lowered by ad-duzeltme
    p3.lines[1].words[0].conf = 41.0
    p4.lines[0].words[0].conf = 10.0

    window = _make_window(tmp_path, [p1, p2, p3, p4], low_conf=70.0)
    assert window.current == 1

    # Forward navigation through all 3 suspicious words, jumping across page 2
    hit1 = window.next_suspicious(1)
    assert hit1 is not None and hit1[0] == 1 and hit1[1].text == "Şüpheli1"
    assert window.view.highlighted_word_id == hit1[1].id
    assert window.statusBar().currentMessage() == "Şüpheli 1/3: “Şüpheli1” %52"

    hit2 = window.next_suspicious(1)
    assert hit2 is not None and hit2[0] == 3 and hit2[1].text == "AdDüzeltme"
    assert window.current == 3 and window.view.highlighted_word_id == hit2[1].id
    assert window.statusBar().currentMessage() == "Şüpheli 2/3: “AdDüzeltme” %50"

    hit3 = window.next_suspicious(1)
    assert hit3 is not None and hit3[0] == 3 and hit3[1].text == "Şüpheli3"
    assert window.statusBar().currentMessage() == "Şüpheli 3/3: “Şüpheli3” %41"

    # Wraps around to first suspicious word on page 1
    wrap_fwd = window.next_suspicious(1)
    assert wrap_fwd is not None and wrap_fwd[0] == 1 and wrap_fwd[1].id == hit1[1].id
    assert window.current == 1 and window.view.highlighted_word_id == hit1[1].id
    assert window.statusBar().currentMessage() == "Şüpheli 1/3: “Şüpheli1” %52"

    # Backward navigation (Shift+F3) wraps to last suspicious word on page 3
    wrap_back = window.next_suspicious(-1)
    assert wrap_back is not None and wrap_back[0] == 3 and wrap_back[1].id == hit3[1].id
    assert window.current == 3 and window.view.highlighted_word_id == hit3[1].id
    assert window.statusBar().currentMessage() == "Şüpheli 3/3: “Şüpheli3” %41"

    prev_hit = window.next_suspicious(-1)
    assert prev_hit is not None and prev_hit[0] == 3 and prev_hit[1].id == hit2[1].id

    # Empty case when threshold is lower than all confidences
    window.settings.low_conf = 10.0
    assert window.next_suspicious(1) is None
    assert window.view.highlighted_word_id is None
    assert "bulunmadı" in window.statusBar().currentMessage()

    window.dirty = False
    window.close()


def test_collect_replacements_skips_unchanged_and_new_pages(tmp_path: Path) -> None:
    p1 = _processed_page(["Aynı kelime"], number=1)
    p2 = make_page(["Aynı kelime"], number=2)
    project = _make_project([p1, p2], tmp_path / "k.pdf")
    assert collect_replacements(project, "Aynı", "Aynı") == []
    matches = find_word_matches(project, "aynı")
    assert len(matches) == 1 and matches[0].page_number == 1


def test_suspicious_words_skips_manual_and_margin_lines(app: QApplication, tmp_path: Path) -> None:
    p1 = _processed_page(["Üstbilgi", "Süs", "Elle", "Gerçek"], number=1)
    p1.lines[0].role = LineRole.HEADER
    p1.lines[0].words[0].conf = 20.0
    p1.lines[1].role = LineRole.ORNAMENT
    p1.lines[1].words[0].conf = 15.0
    p1.lines[2].words[0].conf = 35.0
    p1.lines[2].words[0].source = Source.MANUAL
    p1.lines[3].words[0].conf = 40.0

    window = _make_window(tmp_path, [p1])
    items = window.suspicious_words()
    assert [m.word.text for m in items] == ["Gerçek"]
    window.dirty = False
    window.close()


def test_replace_rejects_empty_word_result(app: QApplication, tmp_path: Path) -> None:
    p1 = _processed_page(["Silinecek parça-Silinecek"], number=1)
    window = _make_window(tmp_path, [p1])
    assert window.project is not None

    changes = collect_replacements(window.project, "Silinecek", "")
    assert [c.word_id for c in changes] == [p1.lines[0].words[1].id]
    assert changes[0].new_text == "parça-"

    window.view.highlight_word(p1.lines[0].words[0].id)
    assert window.replace_current(query="Silinecek", replacement="") is False
    assert p1.lines[0].words[0].text == "Silinecek"
    assert "boş bırakılamaz" in window.statusBar().currentMessage()
    window.dirty = False
    window.close()


def test_undo_stack_drops_redo_tail_and_keeps_history_when_a_command_fails(tmp_path: Path) -> None:
    project = _make_project([_processed_page(["bir iki"], number=1)], tmp_path / "kitap.pdf")
    word = project.pages[0].lines[0].words[0]
    stack = UndoStack()
    calls: list[tuple[bool, bool]] = []
    stack.on_change(lambda: calls.append((stack.can_undo(), stack.can_redo())))
    stack.undo()
    stack.redo()
    assert calls == []

    stack.push(EditWordCommand(project, 1, word.id, "üç"))
    stack.undo()
    assert calls == [(True, False), (False, True)] and "üç" in stack.redo_text()

    def fail(_pages: set[int]) -> None:
        raise ValueError("olmadı")

    with pytest.raises(ValueError):
        stack.push(EditWordCommand(project, 1, word.id, "dört", on_change=fail))
    assert stack.can_redo() and stack.count() == 1

    stack.push(EditWordCommand(project, 1, word.id, "beş"))
    assert not stack.can_redo() and stack.count() == 1 and "beş" in stack.undo_text()
    stack.clear()
    assert stack.count() == stack.index() == 0 and stack.undo_text() == ""
