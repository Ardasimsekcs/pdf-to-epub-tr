from __future__ import annotations

import os
from pathlib import Path

import pytest

from epubarchiver.book_edits import line_at, next_para_start
from epubarchiver.models import ParaStart
from epubarchiver.names import page_number_of_line
from epubarchiver import jobs
from epubarchiver.settings import AppSettings
from conftest import make_page
from test_web import Store
from test_epub_uretici import _isolate, _resources, needs_fonts, make_book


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


def test_settings_round_trip() -> None:
    settings = AppSettings(Store())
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
def test_bulk_worker_cancel(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _isolate(monkeypatch, tmp_path)
    monkeypatch.setattr(jobs, "_resources", _resources())
    pdf = make_book(tmp_path / "kitap.pdf")
    from epubarchiver.converter import open_or_create_project

    project = open_or_create_project(pdf.resolve(), tmp_path / "k.epubproje.json", "K")
    worker = jobs.BulkWorker(project, tmp_path / "k.epubproje.json", None, False, 1)
    results: list[tuple[int, list, bool, bool]] = []
    worker.finished.connect(lambda s, f, c, saved: results.append((s, f, c, saved)))
    worker.cancel()
    worker.run()
    assert results == [(0, [], True, True)]


def test_safe_filename() -> None:
    from epubarchiver.converter import safe_filename

    assert safe_filename("AC/DC: Kızıl <Yükseliş>?") == "AC DC Kızıl Yükseliş"
    assert safe_filename(" .. ") == "kitap"


def test_hang_watchdog_logs_stacks(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    import time

    from epubarchiver.watchdog import HangWatchdog, thread_stacks

    assert "test_hang_watchdog_logs_stacks" in thread_stacks()
    dog = HangWatchdog(threshold=0.5, log_directory=tmp_path)
    with caplog.at_level("WARNING"):
        time.sleep(2.6)
        dog.beat()
    dog.stop()
    hang_file = tmp_path / "hang.log"
    assert hang_file.is_file()
    assert "MainThread" in hang_file.read_text(encoding="utf-8")
    assert any("yanıt vermiyor" in r.getMessage() for r in caplog.records)
    assert any("yeniden yanıt veriyor" in r.getMessage() for r in caplog.records)
