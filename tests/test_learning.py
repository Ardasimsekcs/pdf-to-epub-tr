from __future__ import annotations

import json
import os
import zipfile
from pathlib import Path

import pymupdf
import pytest

from epubarchiver.learning import (
    CorrectionRecord,
    append_correction,
    append_corrections,
    dismiss_suggestion,
    find_term_suggestions,
    load_corrections,
    load_dismissed,
    now_iso,
    root_pair,
)
from epubarchiver.models import BBox, Line, LineRole, Page, PageStatus, Project, Word
from epubarchiver.ocr.postprocess import TermEntry, TermSet
from epubarchiver.training_export import export_training_data


def test_corrections_jsonl_roundtrip_and_corrupt_line_tolerance(tmp_path: Path) -> None:
    log_path = tmp_path / "duzeltmeler.jsonl"
    rec1 = CorrectionRecord("Rogue’un", "Roque’un", "Kızıl Yükseliş", 12, "p0012-l003-w002", now_iso())
    rec2 = CorrectionRecord("Ouinn", "Quinn", "Kızıl Yükseliş", 45, "p0045-l001-w004", now_iso())
    assert append_correction(rec1, path=log_path) is True
    assert append_correction(CorrectionRecord("Aynı", "Aynı", "Kitap", 1, "w1", now_iso()), path=log_path) is False
    assert append_corrections([rec2], path=log_path) == 1

    # Corrupt line should be skipped cleanly
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write("{not valid json\n")

    loaded = load_corrections(log_path)
    assert loaded == [rec1, rec2]


def test_root_pair_handles_apostrophe_and_shared_turkish_suffixes() -> None:
    assert root_pair("“Rogue’un,", "“Roque’un,") == ("Rogue", "Roque")
    assert root_pair("Rogue'a", "Roque’a") == ("Rogue", "Roque")
    assert root_pair("Roguenun", "Roquenun") == ("Rogue", "Roque")
    assert root_pair("“Merhaba,”", "Merhaba.") is None  # only punctuation changed
    assert root_pair("iki kelime", "iki sözcük") is None


def test_find_term_suggestions_threshold_existing_and_dismissed(tmp_path: Path) -> None:
    ts = now_iso()
    # 3 times on the SAME page -> must NOT suggest (needs >= 2 pages)
    same_page = [
        CorrectionRecord("Ouinn", "Quinn", "Kitap A", 10, f"p0010-l001-w00{i}", ts)
        for i in range(1, 4)
    ]
    assert find_term_suggestions(same_page) == []

    # 2 times on 2 pages -> must NOT suggest (needs >= 3 occurrences)
    two_times = [
        CorrectionRecord("Rogue’un", "Roque’un", "Kitap A", 10, "w1", ts),
        CorrectionRecord("Rogue’a", "Roque’a", "Kitap A", 20, "w2", ts),
    ]
    assert find_term_suggestions(two_times) == []

    # 3 times across 2 pages (including inflected forms) -> MUST suggest stem pair
    three_across_two = two_times + [
        CorrectionRecord("Rogue", "Roque", "Kitap A", 20, "w3", ts),
    ]
    suggestions = find_term_suggestions(three_across_two)
    assert len(suggestions) == 1
    assert (suggestions[0].wrong, suggestions[0].right, suggestions[0].count, suggestions[0].pages) == (
        "Rogue",
        "Roque",
        3,
        2,
    )

    # Already in TermSet -> filtered out
    existing = TermSet(entries=[TermEntry(right="Roque", wrongs=["Rogue"])])
    assert find_term_suggestions(three_across_two, existing_terms=existing) == []

    # Dismissed -> persisted and filtered out
    dismissed_file = tmp_path / "reddedilen_oneriler.json"
    dismiss_suggestion("Rogue", "Roque", path=dismissed_file)
    dismissed = load_dismissed(dismissed_file)
    assert find_term_suggestions(three_across_two, dismissed=dismissed) == []


def test_export_training_data_creates_tesstrain_zip_without_pdf(tmp_path: Path) -> None:
    pdf_path = tmp_path / "ornek_kitap.pdf"
    doc = pymupdf.open()
    for idx in range(2):
        page = doc.new_page(width=400, height=600)
        page.insert_text((40, 100), f"Sayfa {idx + 1} birinci satır")
        page.insert_text((40, 160), f"Sayfa {idx + 1} ikinci satır")
    doc.save(pdf_path)
    doc.close()

    def _line(text: str, y0: int, role: LineRole = LineRole.BODY) -> Line:
        words = [Word(text=tok, bbox=BBox(40 + i * 70, y0, 100 + i * 70, y0 + 24), conf=95.0) for i, tok in enumerate(text.split())]
        return Line.from_words(words, height=24, role=role)

    p1 = Page(
        number=1,
        pdf_index=0,
        width=400,
        height=600,
        lines=[
            _line("Sayfa 1 birinci satır", 85),
            _line("||||||", 120, role=LineRole.ORNAMENT),
            _line("Sayfa 1 ikinci satır", 145),
        ],
        status=PageStatus.REVIEWED,
    )
    p1.assign_ids()
    p2 = Page(
        number=2,
        pdf_index=1,
        width=400,
        height=600,
        lines=[_line("Sayfa 2 işlenmiş ama gözden geçirilmemiş", 85)],
        status=PageStatus.PROCESSED,
    )
    p2.assign_ids()

    project = Project(pdf_path=str(pdf_path), pdf_sha256="", pages=[p1, p2])
    project.metadata.title = "Örnek Kitap"
    project.settings.dpi = 72

    out_zip = tmp_path / "egitim.zip"
    result = export_training_data(project, pdf_path, out_zip)

    assert result.page_count == 1
    assert result.line_count == 2
    assert out_zip.is_file()

    with zipfile.ZipFile(out_zip, "r") as zf:
        names = set(zf.namelist())
        assert not any(name.lower().endswith(".pdf") for name in names)
        assert "manifest.json" in names
        pngs = sorted(n for n in names if n.endswith(".png"))
        gts = sorted(n for n in names if n.endswith(".gt.txt"))
        assert len(pngs) == 2
        assert len(gts) == 2
        assert [p[:-4] for p in pngs] == [g[:-7] for g in gts]
        texts = [zf.read(g).decode("utf-8").strip() for g in gts]
        assert texts == ["Sayfa 1 birinci satır", "Sayfa 1 ikinci satır"]
        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        assert manifest["pages"] == 1
        assert manifest["lines"] == 2
        assert manifest["format"] == "tesstrain-ground-truth"


def test_export_training_worker_exports_and_supports_cancel(tmp_path: Path) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PyQt6.QtWidgets")
    from PyQt6.QtWidgets import QApplication
    from epubarchiver.ui.workers import ExportTrainingWorker

    _app = QApplication.instance() or QApplication([])
    pdf_path = tmp_path / "kitap.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=600)
    page.insert_text((40, 100), "Deneme satırı")
    doc.save(pdf_path)
    doc.close()

    words = [Word(text="Deneme", bbox=BBox(40, 85, 120, 110), conf=95.0)]
    p1 = Page(number=1, pdf_index=0, width=400, height=600, lines=[Line.from_words(words, height=25)], status=PageStatus.REVIEWED)
    p1.assign_ids()
    project = Project(pdf_path=str(pdf_path), pdf_sha256="", pages=[p1])
    project.settings.dpi = 72

    out_zip = tmp_path / "egitim.zip"
    worker = ExportTrainingWorker(project, pdf_path, out_zip)
    results: list[object] = []
    errors: list[str] = []
    progress_events: list[tuple[int, int]] = []
    worker.finished.connect(results.append)
    worker.failed.connect(errors.append)
    worker.progress.connect(lambda d, t: progress_events.append((d, t)))
    worker.run()
    assert errors == []
    assert len(results) == 1 and results[0] is not None
    assert out_zip.is_file()
    assert progress_events == [(1, 1)]

    # Cancel before running -> cancels cleanly without emitting failed
    cancelled_zip = tmp_path / "iptal.zip"
    worker2 = ExportTrainingWorker(project, pdf_path, cancelled_zip)
    results2: list[object] = []
    errors2: list[str] = []
    worker2.finished.connect(results2.append)
    worker2.failed.connect(errors2.append)
    worker2.cancel()
    assert worker2.cancelled is True
    worker2.run()
    assert errors2 == []
    assert results2 == [None]
    assert not cancelled_zip.exists()


def test_ui_status_bar_term_suggestion_is_non_blocking(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PyQt6.QtWidgets")
    from PyQt6.QtCore import QSettings
    from PyQt6.QtWidgets import QApplication

    from epubarchiver.ui import main_window as mw_mod
    from epubarchiver.ui.main_window import MainWindow
    from epubarchiver.ui.settings import AppSettings

    app = QApplication.instance() or QApplication([])
    assert app is not None

    log_file = tmp_path / "duzeltmeler.jsonl"
    dismissed_file = tmp_path / "reddedilen.json"
    user_terms = tmp_path / "terim_sozlugu.json"
    monkeypatch.setattr(mw_mod, "corrections_log_path", lambda: log_file)
    monkeypatch.setattr(mw_mod, "dismissed_suggestions_path", lambda: dismissed_file)
    monkeypatch.setattr(mw_mod, "user_terms_path", lambda: user_terms)
    monkeypatch.setattr(mw_mod, "active_terms_path", lambda: user_terms)

    window = MainWindow(AppSettings(QSettings(str(tmp_path / "ui.ini"), QSettings.Format.IniFormat)))
    window.project = Project(pdf_path="kitap.pdf", pdf_sha256="x", pages=[])
    window.project.metadata.title = "Test Kitabı"

    assert window.suggestion_bar.isHidden()

    window._record_manual_corrections([("Rogue’un", "Roque’un", 1, "p0001-l001-w001")])
    window._record_manual_corrections([("Rogue’a", "Roque’a", 1, "p0001-l002-w001")])
    assert window.suggestion_bar.isHidden()

    window._record_manual_corrections([("Rogue", "Roque", 2, "p0002-l001-w001")])
    assert not window.suggestion_bar.isHidden()
    assert "Rogue" in window.suggestion_label.text()
    assert "Roque" in window.suggestion_label.text()

    # Dismissing hides the bar and remembers the dismissal
    window._dismiss_term_suggestion()
    assert window.suggestion_bar.isHidden()
    assert ("rogue", "roque") in load_dismissed(dismissed_file)

    window.dirty = False
    window.close()
