from __future__ import annotations

import os
import sys
import types
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PyQt6.QtWidgets")

from PyQt6.QtCore import QEventLoop, QSettings, Qt, QTimer  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication, QDialog, QFileDialog, QMessageBox  # noqa: E402

from epubarchiver import epub_builder, text_flow  # noqa: E402
from epubarchiver.models import (  # noqa: E402
    BBox,
    LineRole,
    Metadata,
    PageStatus,
    Project,
    Style,
    StyleStatus,
)
from epubarchiver.style_detector import apply_box_decision, collect_style_boxes  # noqa: E402
from epubarchiver.turkish import WordList  # noqa: E402
from epubarchiver.ui.main_window import MainWindow  # noqa: E402
from epubarchiver.ui.settings import AppSettings  # noqa: E402
from epubarchiver.ui.style_review_dialog import (  # noqa: E402
    CROP_SCALE,
    StyleReviewDialog,
    crop_region,
    make_crop_pixmap,
)
from epubarchiver.ui.workers import StyleScanWorker  # noqa: E402
from conftest import make_page  # noqa: E402
from test_epub_uretici import _isolate, make_book, needs_fonts  # noqa: E402


@pytest.fixture(scope="module")
def app() -> QApplication:
    instance = QApplication.instance() or QApplication([])
    assert isinstance(instance, QApplication)
    return instance


@dataclass
class FakeStyleBox:
    page_number: int
    word_ids: list[str]
    text: str
    context: str
    style: Style
    bbox: BBox
    status: StyleStatus = StyleStatus.PENDING
    score: float = 0.9


def _wait_for(condition, timeout_ms: int = 10_000) -> None:
    loop = QEventLoop()
    timer = QTimer()
    timer.setInterval(20)
    timer.timeout.connect(lambda: loop.quit() if condition() else None)
    timer.start()
    QTimer.singleShot(timeout_ms, loop.quit)
    loop.exec()
    timer.stop()
    assert condition(), "koşul zamanında sağlanmadı"


def _sample_project_and_boxes() -> tuple[Project, list[FakeStyleBox]]:
    p1 = make_page(
        [
            "BÖLÜM 1",
            "O gün fısıldayan gölge sessizce geçti.",
            "Kalın sesli komutan dur diye bağırdı.",
        ],
        number=1,
    )
    p1.status = PageStatus.PROCESSED
    p1.lines[0].role = LineRole.CHAPTER_TITLE

    p2 = make_page(
        [
            "Son satırda vurgu ve bekleyen söz vardı.",
        ],
        number=2,
    )
    p2.status = PageStatus.PROCESSED

    w_italic_1 = p1.lines[1].words[2]  # fısıldayan
    w_italic_2 = p1.lines[1].words[3]  # gölge
    for w in (w_italic_1, w_italic_2):
        w.style = Style.ITALIC
        w.style_status = StyleStatus.PENDING

    w_bold = p1.lines[2].words[3]  # dur
    w_bold.style = Style.BOLD
    w_bold.style_status = StyleStatus.PENDING

    w_bi = p2.lines[0].words[2]  # vurgu
    w_bi.style = Style.BOLD_ITALIC
    w_bi.style_status = StyleStatus.PENDING

    w_pending = p2.lines[0].words[4]  # bekleyen
    w_pending.style = Style.ITALIC
    w_pending.style_status = StyleStatus.PENDING

    project = Project(
        pdf_path="kitap.pdf",
        pdf_sha256="",
        metadata=Metadata(title="Stil Testi", author="Yazar"),
        pages=[p1, p2],
    )
    boxes = [
        FakeStyleBox(
            page_number=1,
            word_ids=[w_italic_1.id, w_italic_2.id],
            text="fısıldayan gölge",
            context=p1.lines[1].plain_text(),
            style=Style.ITALIC,
            bbox=w_italic_1.bbox.union(w_italic_2.bbox),
        ),
        FakeStyleBox(
            page_number=1,
            word_ids=[w_bold.id],
            text="dur",
            context=p1.lines[2].plain_text(),
            style=Style.BOLD,
            bbox=w_bold.bbox,
        ),
        FakeStyleBox(
            page_number=2,
            word_ids=[w_bi.id],
            text="vurgu",
            context=p2.lines[0].plain_text(),
            style=Style.BOLD_ITALIC,
            bbox=w_bi.bbox,
        ),
        FakeStyleBox(
            page_number=2,
            word_ids=[w_pending.id],
            text="bekleyen",
            context=p2.lines[0].plain_text(),
            style=Style.ITALIC,
            bbox=w_pending.bbox,
        ),
    ]
    return project, boxes


def _blank_image(_page_number: int) -> np.ndarray:
    img = np.full((600, 1200), 245, dtype=np.uint8)
    img[150:210, 200:500] = 40
    return img


def test_crop_pixmap_is_2x_with_padding(app: QApplication) -> None:
    image = np.full((500, 800), 255, dtype=np.uint8)
    bbox = BBox(200, 120, 340, 160)
    expected_crop = crop_region(image.shape, bbox)
    assert expected_crop.x0 < bbox.x0 and expected_crop.x1 > bbox.x1
    assert expected_crop.y0 < bbox.y0 and expected_crop.y1 > bbox.y1

    pixmap, crop = make_crop_pixmap(image, bbox, Style.ITALIC, scale=CROP_SCALE)
    assert crop == expected_crop
    assert pixmap.width() == crop.width * 2
    assert pixmap.height() == crop.height * 2

    project, boxes = _sample_project_and_boxes()
    seen_pages: list[int] = []

    def provider(page_number: int) -> np.ndarray:
        seen_pages.append(page_number)
        return _blank_image(page_number)

    dialog = StyleReviewDialog(project, boxes, image_provider=provider)
    assert dialog.last_crop_rect is not None
    shown = dialog.crop_label.pixmap()
    assert not shown.isNull()
    assert shown.width() == dialog.last_crop_rect.width * 2
    assert shown.height() == dialog.last_crop_rect.height * 2
    assert seen_pages == [1]

    # Moving to second box on page 1 reuses single cached page image
    dialog.skip_current()
    assert seen_pages == [1]
    # Moving to page 2 loads page 2 and replaces page 1 in cache
    dialog.skip_current()
    assert seen_pages == [1, 2]
    assert dialog._cached_page_number == 2
    dialog.close()


def test_dialog_keyboard_shortcuts_enter_del_space(app: QApplication) -> None:
    project, boxes = _sample_project_and_boxes()
    dialog = StyleReviewDialog(project, boxes, image_provider=_blank_image)

    assert dialog.progress_label.text() == "1 / 4"
    assert "Sayfa 1" in dialog.page_label.text()
    assert "İtalik" in dialog.style_label.text()

    # Enter -> approve box 0 (two words)
    QTest.keyClick(dialog, Qt.Key.Key_Return)
    p1 = project.page_by_number(1)
    assert p1 is not None
    assert p1.word_by_id(boxes[0].word_ids[0]).style_status is StyleStatus.APPROVED
    assert p1.word_by_id(boxes[0].word_ids[1]).style_status is StyleStatus.APPROVED
    assert dialog.progress_label.text() == "2 / 4"
    assert "Kalın" in dialog.style_label.text()

    # Del -> reject box 1
    QTest.keyClick(dialog, Qt.Key.Key_Delete)
    assert p1.word_by_id(boxes[1].word_ids[0]).style_status is StyleStatus.REJECTED
    assert dialog.progress_label.text() == "3 / 4"
    assert "Kalın İtalik" in dialog.style_label.text()
    assert "Sayfa 2" in dialog.page_label.text()

    # Space -> skip box 2 (stays PENDING)
    QTest.keyClick(dialog, Qt.Key.Key_Space)
    p2 = project.page_by_number(2)
    assert p2 is not None
    assert p2.word_by_id(boxes[2].word_ids[0]).style_status is StyleStatus.PENDING
    assert dialog.progress_label.text() == "4 / 4"

    # Numpad Enter -> approve final box and finish dialog
    QTest.keyClick(dialog, Qt.Key.Key_Enter)
    assert p2.word_by_id(boxes[3].word_ids[0]).style_status is StyleStatus.APPROVED
    assert dialog.result() == QDialog.DialogCode.Accepted
    assert (dialog.approved_count, dialog.rejected_count, dialog.skipped_count) == (2, 1, 1)
    assert dialog.modified is True
    dialog.close()


def test_dialog_approve_all_preserves_prior_decisions(app: QApplication) -> None:
    project, boxes = _sample_project_and_boxes()
    dialog = StyleReviewDialog(project, boxes, image_provider=_blank_image)

    # Reject first, skip second, then Approve All Remaining
    dialog.reject_button.click()
    dialog.skip_button.click()
    dialog.approve_all_button.click()

    p1 = project.page_by_number(1)
    p2 = project.page_by_number(2)
    assert p1 is not None and p2 is not None
    assert p1.word_by_id(boxes[0].word_ids[0]).style_status is StyleStatus.REJECTED
    assert p1.word_by_id(boxes[1].word_ids[0]).style_status is StyleStatus.PENDING
    assert p2.word_by_id(boxes[2].word_ids[0]).style_status is StyleStatus.APPROVED
    assert p2.word_by_id(boxes[3].word_ids[0]).style_status is StyleStatus.APPROVED
    assert (dialog.approved_count, dialog.rejected_count, dialog.skipped_count) == (2, 1, 1)
    assert dialog.result() == QDialog.DialogCode.Accepted
    dialog.close()


def test_dialog_empty_list_and_custom_callback(app: QApplication) -> None:
    project, boxes = _sample_project_and_boxes()
    empty = StyleReviewDialog(project, [], image_provider=_blank_image)
    assert empty.progress_label.text() == "0 / 0"
    assert not empty.approve_button.isEnabled()
    assert not empty.reject_button.isEnabled()
    assert not empty.skip_button.isEnabled()
    assert not empty.approve_all_button.isEnabled()
    QTest.keyClick(empty, Qt.Key.Key_Return)
    QTest.keyClick(empty, Qt.Key.Key_Delete)
    QTest.keyClick(empty, Qt.Key.Key_Space)
    assert not empty.modified
    empty.close()

    calls: list[tuple[list[str], StyleStatus]] = []

    def custom_apply(proj: Project, box: FakeStyleBox, status: StyleStatus) -> int:
        calls.append((list(box.word_ids), status))
        return apply_box_decision(proj, box, status)

    dialog = StyleReviewDialog(project, boxes[:2], apply_decision=custom_apply, image_provider=_blank_image)
    dialog.approve_current()
    dialog.reject_current()
    assert calls == [(boxes[0].word_ids, StyleStatus.APPROVED), (boxes[1].word_ids, StyleStatus.REJECTED)]
    dialog.close()


def test_collect_style_boxes_groups_adjacent_words() -> None:
    project, boxes = _sample_project_and_boxes()
    collected = collect_style_boxes(project)
    assert len(collected) == 4
    assert collected[0].word_ids == boxes[0].word_ids
    assert collected[0].text == "fısıldayan gölge"
    assert collected[0].style is Style.ITALIC
    assert collected[1].style is Style.BOLD
    assert collected[2].style is Style.BOLD_ITALIC


def test_end_to_end_epub_xhtml_only_approved_styles_emitted(app: QApplication, tmp_path: Path, small_wordlist: WordList) -> None:
    project, boxes = _sample_project_and_boxes()
    # Add one more bold word on page 2 to explicitly test REJECTED bold as well
    p2 = project.page_by_number(2)
    assert p2 is not None
    w_rejected_bold = p2.lines[0].words[0]  # Son
    w_rejected_bold.style = Style.BOLD
    w_rejected_bold.style_status = StyleStatus.PENDING
    boxes.append(
        FakeStyleBox(
            page_number=2,
            word_ids=[w_rejected_bold.id],
            text=w_rejected_bold.text,
            context=p2.lines[0].plain_text(),
            style=Style.BOLD,
            bbox=w_rejected_bold.bbox,
        )
    )

    dialog = StyleReviewDialog(project, boxes, image_provider=_blank_image)
    dialog.approve_current()  # 0: "fısıldayan gölge" -> APPROVED ITALIC
    dialog.approve_current()  # 1: "dur" -> APPROVED BOLD
    dialog.approve_current()  # 2: "vurgu" -> APPROVED BOLD_ITALIC
    dialog.skip_current()     # 3: "bekleyen" -> PENDING ITALIC (must remain plain)
    dialog.reject_current()   # 4: "Son" -> REJECTED BOLD (must remain plain)
    dialog.close()

    document = text_flow.build_document(project, small_wordlist)
    epub_path = tmp_path / "stiller.epub"
    epub_builder.build_epub(document, project.metadata, epub_path)

    with zipfile.ZipFile(epub_path) as archive:
        names = archive.namelist()
        assert names[0] == "mimetype"
        chapter_files = [n for n in names if n.startswith("OEBPS/bolum_") and n.endswith(".xhtml")]
        assert chapter_files
        xhtml = archive.read(chapter_files[0]).decode("utf-8")

    # Must be well-formed XML
    ET.fromstring(xhtml)
    assert "<i>fısıldayan gölge</i>" in xhtml
    assert "<b>dur</b>" in xhtml
    assert "<b><i>vurgu</i></b>" in xhtml
    assert "<i>bekleyen</i>" not in xhtml
    assert "bekleyen" in xhtml
    assert "<b>Son</b>" not in xhtml
    assert "Son satırda" in xhtml


def test_style_scan_worker_progress_and_cancel() -> None:
    project, boxes = _sample_project_and_boxes()
    seen_progress: list[tuple[int, int, int]] = []
    results: list[tuple[list, bool]] = []

    def fake_scanner(proj: Project, *, progress=None, cancel=None, overwrite_decided=False):
        assert proj is project
        assert overwrite_decided is False
        if progress is not None:
            progress(1, 2, 1)
            progress(2, 2, 2)
        return boxes

    worker = StyleScanWorker(project, scanner=fake_scanner)
    worker.progress.connect(lambda d, t, n: seen_progress.append((d, t, n)))
    worker.finished.connect(lambda b, c: results.append((b, c)))
    worker.run()
    assert seen_progress == [(1, 2, 1), (2, 2, 2)]
    assert len(results) == 1 and results[0][0] == boxes and results[0][1] is False

    cancelled_results: list[tuple[list, bool]] = []

    def cancellable_scanner(proj: Project, *, progress=None, cancel=None, overwrite_decided=False):
        assert cancel is not None and cancel.is_set()
        return []

    worker2 = StyleScanWorker(project, scanner=cancellable_scanner)
    worker2.finished.connect(lambda b, c: cancelled_results.append((b, c)))
    worker2.cancel()
    worker2.run()
    assert cancelled_results == [([], True)]


@needs_fonts
def test_main_window_global_style_scan_and_review_menus(app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _isolate(monkeypatch, tmp_path)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: pytest.fail(f"beklenmeyen uyarı: {a[2]}"))
    pdf = make_book(tmp_path / "Stil Kitabı.pdf")
    window = MainWindow(AppSettings(QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)))

    assert "Stil Taraması" in window.act_style_scan.text()
    assert "Stilleri İncele" in window.act_style_review.text()
    assert not window.act_style_scan.isEnabled()

    assert window.open_pdf(pdf)
    assert window.project is not None
    assert window.act_style_scan.isEnabled()
    assert window.act_style_review.isEnabled()

    page = make_page(["Bu gizli söz italiktir."], number=1)
    page.status = PageStatus.PROCESSED
    page.lines[0].words[1].style = Style.ITALIC
    page.lines[0].words[1].style_status = StyleStatus.PENDING
    window.project.upsert_page(page)
    target_word = page.lines[0].words[1]

    fake_box = FakeStyleBox(
        page_number=1,
        word_ids=[target_word.id],
        text=target_word.text,
        context=page.lines[0].plain_text(),
        style=Style.ITALIC,
        bbox=target_word.bbox,
    )

    def fake_apply(proj: Project, box: FakeStyleBox, status: StyleStatus) -> int:
        target_page = proj.page_by_number(box.page_number)
        if target_page is None:
            return 0
        count = 0
        for wid in box.word_ids:
            w = target_page.word_by_id(wid)
            if w is not None:
                w.style_status = status
                count += 1
        box.status = status
        return count

    fake_module = types.ModuleType("epubarchiver.style_detector")
    fake_module.scan_project_styles = lambda proj, *, progress=None, cancel=None, overwrite_decided=False: [fake_box]
    fake_module.collect_style_boxes = lambda proj, statuses=(StyleStatus.PENDING,): [fake_box] if target_word.style_status in statuses else []
    fake_module.apply_box_decision = fake_apply
    monkeypatch.setitem(sys.modules, "epubarchiver.style_detector", fake_module)
    import epubarchiver

    monkeypatch.setattr(epubarchiver, "style_detector", fake_module, raising=False)

    dialog_opened: list[bool] = []
    monkeypatch.setattr(StyleReviewDialog, "exec", lambda self: (dialog_opened.append(True), QDialog.DialogCode.Accepted)[1])

    # Default scan_styles() must open the inline Text Editor at the first pending style (not StyleReviewDialog)
    window.scan_styles()
    _wait_for(lambda: window.central_stack.currentWidget() is window.simple_mode and not window.busy)
    assert dialog_opened == []
    assert window.simple_mode.stack.currentIndex() == window.simple_mode.PAGE_EDITOR
    assert not window.simple_mode.text_editor.style_review_bar.isHidden()
    assert window.simple_mode.text_editor.approve_current_pending_style()
    assert target_word.style_status is StyleStatus.APPROVED
    assert window.dirty

    # Review again -> no pending boxes -> info dialog shown
    infos: list[str] = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: infos.append(a[2]))
    window.review_styles()
    assert infos and "Onay bekleyen" in infos[0]

    window.dirty = False
    window.close()


@needs_fonts
def test_all_style_review_entry_points_open_text_editor_in_both_modes(
    app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate(monkeypatch, tmp_path)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: pytest.fail(f"beklenmeyen uyarı: {a[2]}"))
    pdf = make_book(tmp_path / "Giris Noktalari.pdf")
    window = MainWindow(AppSettings(QSettings(str(tmp_path / "s2.ini"), QSettings.Format.IniFormat)))
    try:
        assert window.open_pdf(pdf)
        assert window.project is not None
        for extra in (1, 3):
            p = make_page(["Devam eden metin."], number=extra)
            p.status = PageStatus.PROCESSED
            window.project.upsert_page(p)
        page = make_page(["Bu gizli söz italiktir."], number=2)
        page.status = PageStatus.PROCESSED
        page.lines[0].words[1].style = Style.ITALIC
        page.lines[0].words[1].style_status = StyleStatus.PENDING
        window.project.upsert_page(page)

        dialog_calls: list[bool] = []
        monkeypatch.setattr(
            StyleReviewDialog,
            "exec",
            lambda self: (dialog_calls.append(True), QDialog.DialogCode.Accepted)[1],
        )

        # Simple Mode: classic menu action is hidden
        assert window.is_simple_mode
        assert not window.act_classic_style_review.isVisible()

        # 1) Simple Mode: Kontrol Et kartı -> text editor at pending style
        window.simple_mode.show_step("review")
        window.simple_mode.card_styles.button.click()
        assert window.central_stack.currentWidget() is window.simple_mode
        assert window.simple_mode.stack.currentIndex() == window.simple_mode.PAGE_EDITOR
        assert not window.simple_mode.text_editor.style_review_bar.isHidden()
        assert dialog_calls == []

        # 2) Simple Mode: İşlem/Araç çubuğu "Stilleri İncele" -> text editor
        window.simple_mode.show_step("review")
        window.act_style_review.trigger()
        assert window.simple_mode.stack.currentIndex() == window.simple_mode.PAGE_EDITOR
        assert not window.simple_mode.text_editor.style_review_bar.isHidden()
        assert dialog_calls == []

        # 3) Advanced Mode: classic menu action becomes visible; toolbar/menu opens text editor
        window.set_ui_mode("advanced")
        assert window.act_classic_style_review.isVisible()
        assert window.central_stack.currentWidget() is window.view

        window.act_style_review.trigger()
        assert window.central_stack.currentWidget() is window.simple_mode
        assert window.simple_mode.stack.currentIndex() == window.simple_mode.PAGE_EDITOR
        assert window.simple_mode.stepper.isHidden()
        assert not window.simple_mode.text_editor.style_review_bar.isHidden()
        assert dialog_calls == []

        # Back from editor in Advanced Mode returns to PageView
        window.simple_mode.text_editor.back_requested.emit()
        assert window.central_stack.currentWidget() is window.view

        # 4) Export warning "Şimdi İncele" -> opens text editor and does NOT start export
        export_started: list[bool] = []
        monkeypatch.setattr(window, "_run_export", lambda *a, **k: export_started.append(True))

        def click_review_now(box: QMessageBox) -> int:
            for btn in box.buttons():
                if btn.text() == "Şimdi İncele":
                    box.clickedButton = lambda b=btn: b  # type: ignore[method-assign]
                    break
            return 0

        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(tmp_path / "cikti.epub"), "EPUB (*.epub)"))
        monkeypatch.setattr(QMessageBox, "exec", click_review_now)
        window.export()
        assert export_started == []
        assert dialog_calls == []
        assert window.central_stack.currentWidget() is window.simple_mode
        assert window.simple_mode.stack.currentIndex() == window.simple_mode.PAGE_EDITOR
        assert not window.simple_mode.text_editor.style_review_bar.isHidden()

        # 5) Advanced Mode: "Klasik Stil İnceleme Penceresi…" opens StyleReviewDialog
        window.act_classic_style_review.trigger()
        assert dialog_calls == [True]
    finally:
        window.dirty = False
        window.close()


@needs_fonts
def test_classic_style_review_crop_preserves_original_polarity(
    app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate(monkeypatch, tmp_path)
    pdf = make_book(tmp_path / "Polarite.pdf")
    from epubarchiver.converter import open_or_create_project
    from epubarchiver.ui.workers import pdf_page_refs

    project = open_or_create_project(pdf, tmp_path / "Polarite.epubproje.json", "Polarite")
    refs = pdf_page_refs(pdf, project)
    page = make_page(["BÖLÜM 1"], number=1)
    page.status = PageStatus.PROCESSED
    page.lines[0].words[0].style = Style.BOLD
    page.lines[0].words[0].style_status = StyleStatus.PENDING
    page.lines[0].words[0].bbox = BBox(550, 450, 900, 620)
    project.upsert_page(page)
    box = FakeStyleBox(
        page_number=1,
        word_ids=[page.lines[0].words[0].id],
        text="BÖLÜM",
        context="BÖLÜM 1",
        style=Style.BOLD,
        bbox=page.lines[0].words[0].bbox,
    )
    dialog = StyleReviewDialog(project, [box], refs=refs)
    try:
        pix = dialog.crop_label.pixmap()
        assert not pix.isNull()
        img = pix.toImage().convertToFormat(pix.toImage().Format.Format_Grayscale8)
        ptr = img.bits()
        ptr.setsize(img.sizeInBytes())
        arr = np.frombuffer(ptr, dtype=np.uint8).reshape(img.height(), img.bytesPerLine())[:, : img.width()]
        # White paper background (> 200), dark ink (< 80) — not inverted
        assert float(np.median(arr)) > 200.0
    finally:
        dialog.close()
