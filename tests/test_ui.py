from __future__ import annotations

import os
import zipfile
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PyQt6.QtWidgets")

from PyQt6.QtCore import QEventLoop, QSettings, QTimer  # noqa: E402
from PyQt6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from epubarchiver import project_store  # noqa: E402
from epubarchiver.book_edits import line_at, next_para_start  # noqa: E402
from epubarchiver.models import BBox, LineRole, PageStatus, ParaStart  # noqa: E402
from epubarchiver.names import page_number_of_line  # noqa: E402
from epubarchiver.ui import workers  # noqa: E402
from epubarchiver.ui.main_window import MainWindow  # noqa: E402
from epubarchiver.ui.settings import AppSettings  # noqa: E402
from conftest import make_page  # noqa: E402
from test_epub_uretici import _isolate, _resources, needs_fonts, make_book  # noqa: E402


@pytest.fixture(scope="module")
def app() -> QApplication:
    instance = QApplication.instance() or QApplication([])
    assert isinstance(instance, QApplication)
    return instance


def _wait_idle(window: MainWindow) -> None:
    _wait_for(lambda: not window.busy, 30_000)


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


def test_para_start_cycle_and_hit_testing() -> None:
    assert next_para_start(ParaStart.AUTO) is ParaStart.FORCED_ON
    assert next_para_start(ParaStart.FORCED_ON) is ParaStart.FORCED_OFF
    assert next_para_start(ParaStart.FORCED_OFF) is ParaStart.AUTO
    page = make_page(["bir adam", "geldi ve"], number=12)
    assert line_at(page, 150, 120) is page.lines[0]
    assert line_at(page, 150, 180) is page.lines[1]
    assert line_at(page, 1500, 120) is None
    assert page_number_of_line(page.lines[1].id) == 12
    assert page_number_of_line("bozuk") is None


def test_settings_round_trip(app: QApplication, tmp_path: Path) -> None:
    settings = AppSettings(QSettings(str(tmp_path / "a.ini"), QSettings.Format.IniFormat))
    settings.workers = 3
    settings.add_recent("C:/a.epubproje.json")
    settings.add_recent("C:/b.epubproje.json")
    settings.add_recent("C:/a.epubproje.json")
    settings.set_last_page("abc", 42)
    settings.tesseract_path = "C:/Şükrü/tesseract.exe"
    assert settings.workers == 3 and settings.last_page("abc") == 42 and settings.last_page("yok") == 1
    assert settings.recent_projects == ["C:/a.epubproje.json", "C:/b.epubproje.json"]
    assert os.environ["TESSERACT_CMD"] == "C:/Şükrü/tesseract.exe"
    settings.tesseract_path = ""
    assert "TESSERACT_CMD" not in os.environ


@needs_fonts
def test_window_scan_edit_and_export(app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _isolate(monkeypatch, tmp_path)
    monkeypatch.setattr(workers, "_resources", _resources())
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.No)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: pytest.fail(f"beklenmeyen uyarı: {a[2]}"))
    pdf = make_book(tmp_path / "Örnek Kitap.pdf")
    window = MainWindow(AppSettings(QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)))
    assert window.open_pdf(pdf)
    project_file = tmp_path / "Örnek Kitap.epubproje.json"
    assert window.project_file == project_file and project_file.is_file()
    assert sorted(window.refs) == [1, 2, 3] and window.current == 1
    assert window.project is not None and window.project.metadata.title == "Örnek Kitap"

    window.go_to(2)
    _wait_for(lambda: window.view.image_size is not None)
    assert window.view.image_size == (1750, 2500)
    roi = BBox(10, 10, 1740, 2490)
    window.view.roi_drawn.emit(roi)
    placeholder = window.project.page_by_number(2)
    assert placeholder is not None and placeholder.status is PageStatus.NEW and placeholder.roi == roi

    window.scan(None, False)
    assert window.busy and not window.view.editable
    _wait_idle(window)
    assert all(window.project.page_by_number(n).status is PageStatus.PROCESSED for n in (1, 2, 3))
    assert window.project.page_by_number(2).roi == roi
    assert not window.dirty

    window.go_to(1)
    page = window.project.page_by_number(1)
    body = page.lines[-1]
    window.view.para_start_clicked.emit(body.id)
    assert body.para_start is ParaStart.FORCED_ON and window.dirty
    window.view.role_chosen.emit(page.lines[0].id, LineRole.ORNAMENT)
    assert page.status is PageStatus.REVIEWED and page.lines[0].role is LineRole.ORNAMENT
    assert window.save() and not window.dirty
    saved = project_store.load(project_file).project.page_by_number(1)
    assert saved.status is PageStatus.REVIEWED and saved.lines[-1].para_start is ParaStart.FORCED_ON

    monkeypatch.setattr(MainWindow, "_show_report", lambda self, *a, **k: None)
    output = tmp_path / "çıktı.epub"
    window._run_export(output, None)
    _wait_idle(window)
    with zipfile.ZipFile(output) as archive:
        names = archive.namelist()
    assert names[0] == "mimetype" and "OEBPS/bolum_001.xhtml" in names
    assert [c.title for c in window.project.chapters][-2:] == ["2 — BÖLÜM 2", "3 — BÖLÜM 3"]
    assert window.chapter_list.count() == len(window.project.chapters)
    window.close()


@needs_fonts
def test_bulk_worker_cancel(app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _isolate(monkeypatch, tmp_path)
    monkeypatch.setattr(workers, "_resources", _resources())
    pdf = make_book(tmp_path / "kitap.pdf")
    from epubarchiver.converter import open_or_create_project

    project = open_or_create_project(pdf.resolve(), tmp_path / "k.epubproje.json", "K")
    worker = workers.BulkWorker(project, tmp_path / "k.epubproje.json", None, False, 1)
    results: list[tuple[int, list, bool, bool]] = []
    worker.finished.connect(lambda s, f, c, saved: results.append((s, f, c, saved)))
    worker.cancel()
    worker.run()
    assert results == [(0, [], True, True)]


def test_safe_filename() -> None:
    from epubarchiver.converter import safe_filename

    assert safe_filename("AC/DC: Kızıl <Yükseliş>?") == "AC DC Kızıl Yükseliş"
    assert safe_filename(" .. ") == "kitap"


def test_damaged_pdf_keeps_the_open_project(app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    messages: list[str] = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: messages.append(a[2]))
    bad = tmp_path / "bozuk.pdf"
    bad.write_bytes(b"%PDF-1.4 bu bir PDF degil")
    window = MainWindow(AppSettings(QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)))
    assert not window.open_pdf(bad)
    assert messages and window.project is None and window.loader is None
    assert not (tmp_path / "bozuk.epubproje.json").exists()
    window.close()


@needs_fonts
def test_close_while_scanning_does_not_hang(app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import time

    from epubarchiver.pipeline import PageProcessor

    _isolate(monkeypatch, tmp_path)
    monkeypatch.setattr(workers, "_resources", _resources())
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    original = PageProcessor.process

    def slow(self, ref, number, roi=None, force_ocr=False):
        time.sleep(0.4)
        return original(self, ref, number, roi, force_ocr)

    monkeypatch.setattr(PageProcessor, "process", slow)
    window = MainWindow(AppSettings(QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)))
    assert window.open_pdf(make_book(tmp_path / "kitap.pdf"))
    window.scan(None, False)
    _wait_for(lambda: window.progress.value() >= 1 or not window.busy)
    started = time.monotonic()
    assert window.close()
    assert time.monotonic() - started < 5 and not window.busy
    saved = project_store.load(tmp_path / "kitap.epubproje.json").project
    assert len([p for p in saved.pages if p.status is PageStatus.PROCESSED]) >= 1


def test_terms_dialog_edit_and_prefill(app: QApplication) -> None:
    from epubarchiver.ocr.postprocess import TermEntry, TermSet
    from epubarchiver.book_edits import word_at
    from epubarchiver.ocr.postprocess import parse_wrongs
    from epubarchiver.ui.terms_dialog import TermsDialog

    assert parse_wrongs("Ouinn, Guinn;Çuinn\n | ") == ["Ouinn", "Guinn", "Çuinn"]
    dialog = TermsDialog(TermSet([TermEntry("Roque", ["Rogue"])], fuzzy=False), wrong="Ouinn")
    assert dialog.table.rowCount() == 2 and dialog.table.currentColumn() == 0
    assert dialog.problems() == ["“Ouinn” için doğru yazım boş."]
    dialog.table.item(1, 0).setText("Quinn")
    dialog.table.item(1, 1).setText("Ouinn, Guinn")
    assert dialog.problems() == []
    result = dialog.terms()
    assert not result.fuzzy and [(e.right, e.wrongs) for e in result.entries] == [("Roque", ["Rogue"]), ("Quinn", ["Ouinn", "Guinn"])]
    dialog.table.item(0, 1).setText("iki kelime")
    assert dialog.problems() == ["“iki kelime”: yanlış okunuş tek kelime olmalı."]
    dialog.search.setText("QUİN")
    assert dialog.table.isRowHidden(0) and not dialog.table.isRowHidden(1)
    page = make_page(["bir adam"])
    assert word_at(page.lines[0], page.lines[0].words[1].bbox.x0 + 2) is page.lines[0].words[1]


@needs_fonts
def test_window_term_dictionary_applies_to_project(app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from PyQt6.QtWidgets import QDialog

    from epubarchiver.ocr.postprocess import TermSet
    from epubarchiver.ui import main_window, terms_dialog

    _isolate(monkeypatch, tmp_path)
    monkeypatch.setattr(workers, "_resources", _resources())
    user_file = tmp_path / "kullanıcı" / "terim_sozlugu.json"
    monkeypatch.setattr(main_window, "user_terms_path", lambda: user_file)
    monkeypatch.setattr(main_window, "active_terms_path", lambda: user_file)
    monkeypatch.setattr(workers, "active_terms_path", lambda: user_file)
    pdf = make_book(tmp_path / "kitap.pdf")
    window = MainWindow(AppSettings(QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)))
    assert window.open_pdf(pdf)
    window.scan(None, False)
    _wait_idle(window)
    word = window.project.page_by_number(1).lines[-1].words[0]
    word.text = "Ouinn’in"

    def fill(dialog: terms_dialog.TermsDialog) -> QDialog.DialogCode:
        last = dialog.table.rowCount() - 1
        assert dialog.table.item(last, 1).text() == "Ouinn"
        dialog.table.item(last, 0).setText("Quinn")
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(terms_dialog.TermsDialog, "exec", fill)
    window.view.term_requested.emit("Ouinn")
    _wait_idle(window)
    assert window.project.page_by_number(1).lines[-1].words[0].text == "Quinn’in"
    assert window.dirty
    # Quick-add with an open project defaults to the book-level dictionary
    saved_book = TermSet.from_project_data(window.project.book_terms)
    assert [(e.right, e.wrongs) for e in saved_book.entries][-1] == ("Quinn", ["Ouinn"])
    assert window.save()
    window.close()


def test_hang_watchdog_logs_stacks(app: QApplication, tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    import time

    from epubarchiver.ui.watchdog import HangWatchdog, thread_stacks

    assert "test_hang_watchdog_logs_stacks" in thread_stacks()
    dog = HangWatchdog(threshold=0.5, parent=app, log_directory=tmp_path)
    with caplog.at_level("WARNING"):
        time.sleep(2.6)
        _wait_for(lambda: True, 50)
    dog.stop()
    dog.deleteLater()
    hang_file = tmp_path / "hang.log"
    assert hang_file.is_file()
    assert "MainThread" in hang_file.read_text(encoding="utf-8")
    assert any("yanıt vermiyor" in r.getMessage() for r in caplog.records)


@needs_fonts
def test_async_open_save_page_jump_and_auto_analyze(app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _isolate(monkeypatch, tmp_path)
    monkeypatch.setattr(workers, "_resources", _resources())
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: pytest.fail(f"beklenmeyen uyarı: {a[2]}"))
    monkeypatch.setattr(MainWindow, "_show_report", lambda *a, **k: pytest.fail("otomatik analiz pencere açmamalı"))
    pdf = make_book(tmp_path / "Hızlı Kitap.pdf")
    window = MainWindow(AppSettings(QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)))

    window.open_pdf_async(pdf)
    _wait_idle(window)
    assert window.project is not None and window.project_file is not None
    assert window.page_jump.isEnabled() and window.page_jump.minimum() == 1 and window.page_jump.maximum() == 3

    window.page_jump.setValue(3)
    assert window.current == 3

    window.scan(None, False)
    _wait_idle(window)
    assert len(window.project.chapters) >= 2 and window.chapter_list.count() == len(window.project.chapters)

    window.project.metadata.author = "Pierce Brown"
    window.mark_dirty()
    window.save_async()
    assert window.busy and not window.view.editable
    _wait_idle(window)
    assert not window.dirty and window.view.editable

    project_file = window.project_file
    window.close()

    reopened = MainWindow(AppSettings(QSettings(str(tmp_path / "s2.ini"), QSettings.Format.IniFormat)))
    reopened.open_project_async(project_file)
    _wait_idle(reopened)
    assert reopened.project is not None and reopened.project.metadata.author == "Pierce Brown"
    reopened.close()


@needs_fonts
def test_apply_roi_to_all_skips_too_small_pages(app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _isolate(monkeypatch, tmp_path)
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: QMessageBox.StandardButton.Ok)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    window = MainWindow(AppSettings(QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)))
    assert window.open_pdf(make_book(tmp_path / "roi.pdf"))
    assert window.project is not None
    p1 = make_page(["birinci"], number=1)
    p1.width, p1.height = 1750, 2500
    p1.roi = BBox(800, 800, 1600, 2000)
    p2 = make_page(["küçük"], number=2)
    p2.width, p2.height = 400, 400
    p3 = make_page(["normal"], number=3)
    p3.width, p3.height = 1200, 1500
    for page in (p1, p2, p3):
        window.project.upsert_page(page)
    window.go_to(1)
    window.apply_roi_to_all()
    assert window.project.page_by_number(2).roi is None
    assert window.project.page_by_number(3).roi == BBox(800, 800, 1200, 1500)
    window.close()


def test_close_timeout_does_not_wait_forever_for_stuck_worker(app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import threading
    import time

    from epubarchiver.ui import main_window

    release = threading.Event()

    class StuckJob(workers.Job):
        def work(self) -> None:
            release.wait(5.0)

    monkeypatch.setattr(main_window, "CLOSE_WAIT_MS", 150)
    monkeypatch.setattr(main_window, "THREAD_WAIT_MS", 100)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    window = MainWindow(AppSettings(QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)))
    window._start(StuckJob(), "Bekliyor…", determinate=False)
    started = time.monotonic()
    try:
        assert window.close()
        assert time.monotonic() - started < 1.5
        assert not window.busy
    finally:
        release.set()
    if workers._reaper is not None:
        _wait_for(lambda: not workers._reaper._held, 2_000)


@needs_fonts
def test_noop_scan_preserves_dirty_and_failed_save_as_keeps_path(app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _isolate(monkeypatch, tmp_path)
    monkeypatch.setattr(workers, "_resources", _resources())
    errors: list[str] = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: errors.append(a[2]))
    window = MainWindow(AppSettings(QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)))
    assert window.open_pdf(make_book(tmp_path / "koru.pdf"))
    window.scan(None, False)
    _wait_idle(window)
    assert not window.dirty

    window.project.metadata.author = "Değişti"
    window.mark_dirty()
    window.scan(None, False)
    _wait_idle(window)
    assert window.dirty

    original = window.project_file
    bad_target = tmp_path / "olmayan.epubproje.json"

    def fail_save(_data, _path) -> None:
        raise OSError("disk dolu")

    monkeypatch.setattr(project_store, "save_dict", fail_save)
    window.save_async(target=bad_target)
    _wait_idle(window)
    assert errors and window.project_file == original and window.dirty
    window.dirty = False
    window.close()


def test_narrow_pageview_fit_width_and_zoom_safe(app: QApplication) -> None:
    from epubarchiver.ui.page_view import PageView

    view = PageView()
    view.set_page(make_page(["bir"]), (1000, 1500))
    view.resize(2, 100)
    view.fit_width()
    view.zoom(1.25)
    assert view.transform().m11() > 0


