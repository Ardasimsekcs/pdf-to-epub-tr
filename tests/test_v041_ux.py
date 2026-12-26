from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PyQt6.QtWidgets")

from PyQt6.QtCore import QSettings  # noqa: E402
from PyQt6.QtWidgets import QApplication, QFileDialog, QMessageBox  # noqa: E402

from epubarchiver.models import PageStatus, Project, SourceKind, Style, StyleStatus  # noqa: E402
from epubarchiver.ui.main_window import MainWindow  # noqa: E402
from epubarchiver.ui.settings import AppSettings, SettingsDialog  # noqa: E402
from conftest import make_page  # noqa: E402


@pytest.fixture(scope="module")
def app() -> QApplication:
    instance = QApplication.instance() or QApplication([])
    assert isinstance(instance, QApplication)
    return instance


def _settings(tmp_path: Path) -> AppSettings:
    return AppSettings(QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat))


def test_auto_style_scan_setting_defaults_true(app: QApplication, tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    assert settings.auto_style_scan is True

    dlg = SettingsDialog(settings)
    assert dlg.auto_style_scan.isChecked() is True
    dlg.auto_style_scan.setChecked(False)
    dlg.accept()
    dlg.close()
    assert settings.auto_style_scan is False


def test_toolbar_style_review_badge_updates(app: QApplication, tmp_path: Path) -> None:
    window = MainWindow(_settings(tmp_path))
    page = make_page(["Bir italik kelime"], number=1)
    page.source_kind = SourceKind.SCANNED
    page.status = PageStatus.PROCESSED
    page.lines[0].words[1].style = Style.ITALIC
    page.lines[0].words[1].style_status = StyleStatus.PENDING

    project = Project(pdf_path=str(tmp_path / "k.pdf"), pdf_sha256="abc", pages=[page])
    window.project = project
    window._update_actions()

    assert hasattr(window, "toolbar")
    assert "(1)" in window.act_style_review.text()

    page.lines[0].words[1].style_status = StyleStatus.APPROVED
    window._update_actions()
    assert "(" not in window.act_style_review.text()
    window.close()


def test_export_warns_when_pending_styles_exist(
    app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = MainWindow(_settings(tmp_path))
    page = make_page(["Bir italik kelime"], number=1)
    page.source_kind = SourceKind.SCANNED
    page.status = PageStatus.PROCESSED
    page.lines[0].words[1].style = Style.ITALIC
    page.lines[0].words[1].style_status = StyleStatus.PENDING

    pdf_path = tmp_path / "kitap.pdf"
    proj_path = tmp_path / "kitap.epubproje.json"
    window.project = Project(pdf_path=str(pdf_path), pdf_sha256="abc", pages=[page])
    window.project_file = proj_path
    window.refs = {1: object()}  # type: ignore[dict-item]

    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_a, **_k: (str(tmp_path / "kitap.epub"), "EPUB (*.epub)"))

    prompted: list[str] = []

    def fake_exec(self: QMessageBox) -> int:
        prompted.append(self.text())
        return 0

    monkeypatch.setattr(QMessageBox, "exec", fake_exec)
    monkeypatch.setattr(QMessageBox, "clickedButton", lambda _self: None)
    ran_export = False

    def fake_run_export(*_a, **_k) -> None:
        nonlocal ran_export
        ran_export = True

    monkeypatch.setattr(window, "_run_export", fake_run_export)

    window.export()
    assert any("onay bekliyor" in msg for msg in prompted)
    assert ran_export is False
    window.close()


def test_simple_mode_export_warns_when_pending_styles_exist(
    app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = MainWindow(_settings(tmp_path))
    page = make_page(["Bir italik kelime"], number=1)
    page.source_kind = SourceKind.SCANNED
    page.status = PageStatus.PROCESSED
    page.lines[0].words[1].style = Style.ITALIC
    page.lines[0].words[1].style_status = StyleStatus.PENDING

    pdf_path = tmp_path / "kitap.pdf"
    proj_path = tmp_path / "kitap.epubproje.json"
    window.project = Project(pdf_path=str(pdf_path), pdf_sha256="abc", pages=[page])
    window.project_file = proj_path
    window.refs = {1: object()}  # type: ignore[dict-item]

    prompted: list[str] = []
    choice = "cancel"

    def fake_exec(self: QMessageBox) -> int:
        prompted.append(self.text())
        return 0

    def fake_clicked(self: QMessageBox):
        if choice == "export_anyway":
            for b in self.buttons():
                if "İncelemeden Aktar" in b.text():
                    return b
        return None

    monkeypatch.setattr(QMessageBox, "exec", fake_exec)
    monkeypatch.setattr(QMessageBox, "clickedButton", fake_clicked)

    ran_exports: list[Path] = []
    monkeypatch.setattr(window, "_run_export", lambda out, _cov: ran_exports.append(out))

    # First: user cancels -> warning shown, export does NOT run, button not stuck busy
    window._export_from_simple_mode(str(tmp_path / "kitap.epub"), "Kitap", "Yazar")
    assert any("onay bekliyor" in msg for msg in prompted)
    assert ran_exports == []
    assert window.simple_mode.export_btn.isEnabled()

    # Second: user chooses "İncelemeden Aktar" -> export runs
    choice = "export_anyway"
    window._export_from_simple_mode(str(tmp_path / "kitap.epub"), "Kitap", "Yazar")
    assert ran_exports == [tmp_path / "kitap.epub"]
    window.close()


def test_open_manual_logs_and_shows_fallback_on_failure(
    app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from PyQt6.QtGui import QDesktopServices
    from epubarchiver.ui import main_window as mw_mod

    fake_pdf = tmp_path / "KULLANIM.pdf"
    fake_pdf.write_bytes(b"%PDF-1.4\n")
    monkeypatch.setattr(mw_mod, "manual_pdf_path", lambda: fake_pdf)
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda _url: False)

    shown_texts: list[str] = []
    shown_buttons: list[str] = []

    def fake_exec(self: QMessageBox) -> int:
        shown_texts.append(self.text())
        shown_buttons.extend(b.text() for b in self.buttons())
        return 0

    monkeypatch.setattr(QMessageBox, "exec", fake_exec)
    monkeypatch.setattr(QMessageBox, "clickedButton", lambda _self: None)

    window = MainWindow(_settings(tmp_path))
    with caplog.at_level("INFO", logger="epubarchiver.ui.main_window"):
        ok = window.open_manual()
    assert ok is False
    assert any(str(fake_pdf) in t for t in shown_texts)
    assert any("Klasörü Aç" in b for b in shown_buttons)
    assert any("GitHub" in b for b in shown_buttons)
    log_text = "\n".join(r.getMessage() for r in caplog.records)
    assert "KULLANIM.pdf" in log_text
    window.close()


def test_startup_modal_order_max_two_and_nonblocking_update(
    app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from epubarchiver.telemetry import TelemetryConfig
    from epubarchiver.ui import main_window as mw_mod
    from epubarchiver.updater import RemoteRelease

    logs_dir = tmp_path / "logs"
    logs_dir.mkdir()
    (logs_dir / "crash_pending.log").write_text("Fatal Python error: segfault\n", encoding="utf-8")

    order: list[str] = []

    monkeypatch.setattr("epubarchiver.startup.load_telemetry_config", lambda: TelemetryConfig("https://example.com", "sec"))
    monkeypatch.setattr(
        mw_mod,
        "TelemetryConsentDialog",
        type(
            "_FakeConsent",
            (),
            {
                "__init__": lambda self, *_a, **_k: setattr(self, "consent_granted", False),
                "exec": lambda self: (order.append("consent"), 0)[1],
            },
        ),
    )

    def fake_welcome_cls(*_a, **_k):
        class _W:
            dont_show_again = True

            def exec(self) -> int:
                order.append("welcome")
                return 0

        return _W()

    monkeypatch.setattr(mw_mod, "WelcomeDialog", fake_welcome_cls)

    def fake_msg_exec(self: QMessageBox) -> int:
        if "çökme" in self.windowTitle().lower():
            order.append("crash")
        return 0

    monkeypatch.setattr(QMessageBox, "exec", fake_msg_exec)
    monkeypatch.setattr(QMessageBox, "clickedButton", lambda _self: None)

    app_dir = tmp_path / "app"
    window = MainWindow(_settings(tmp_path))
    # All 3 eligible (crash + consent + welcome) -> only first 2 shown in exact order!
    window.run_startup_telemetry(logs_dir=logs_dir, app_dir=app_dir)
    assert order == ["crash", "consent"]

    # Next launch: crash cleared, consent already asked -> welcome shown!
    order.clear()
    window.run_startup_telemetry(logs_dir=logs_dir, app_dir=app_dir)
    assert order == ["welcome"]

    # Update notification is non-blocking in status bar (no modal!)
    rel = RemoteRelease(
        version="0.4.1",
        notes="Düzeltmeler",
        release_url="https://example.com/releases",
        app_zip_url="https://example.com/app-0.4.1.zip",
        sha256_url="https://example.com/app-0.4.1.zip.sha256",
        sig_url="https://example.com/app-0.4.1.zip.sig",
    )
    window._on_remote_update_available(rel)
    assert not window.update_bar.isHidden()
    assert "0.4.1" in window.update_label.text()
    window.close()


def test_build_app_zip_includes_manual_and_clean_terms() -> None:
    from build_scripts.build_app_zip import collect_app_files

    root = Path(__file__).resolve().parent.parent
    arcnames = {arc for _, arc in collect_app_files(root)}
    assert "KULLANIM.pdf" in arcnames
    assert "resources/terim_sozlugu.json" in arcnames


def test_turkish_buttons_even_without_qm_translator(app: QApplication, tmp_path: Path) -> None:
    from PyQt6.QtWidgets import QDialogButtonBox

    from epubarchiver.ui.i18n import install_turkish_translations, localize_button_box, localize_message_box
    from epubarchiver.ui.main_window import MetadataDialog

    english = {"OK", "Cancel", "Yes", "No", "Save", "Discard", "Close", "&OK", "&Cancel", "&Yes", "&No"}

    # Check dialogs WITHOUT installing any QTranslator
    proj = Project(pdf_path=str(tmp_path / "k.pdf"), pdf_sha256="abc", pages=[])
    meta_dlg = MetadataDialog(proj)
    meta_buttons = {b.text().replace("&", "") for b in meta_dlg.findChildren(QDialogButtonBox)[0].buttons()}
    assert not (meta_buttons & english), f"İngilizce düğme kaldı: {meta_buttons}"
    assert "Tamam" in meta_buttons and "Vazgeç" in meta_buttons
    meta_dlg.close()

    settings_dlg = SettingsDialog(_settings(tmp_path))
    settings_buttons = {b.text().replace("&", "") for b in settings_dlg.findChildren(QDialogButtonBox)[0].buttons()}
    assert not (settings_buttons & english), f"İngilizce düğme kaldı: {settings_buttons}"
    settings_dlg.close()

    box = QMessageBox()
    box.setStandardButtons(
        QMessageBox.StandardButton.Yes
        | QMessageBox.StandardButton.No
        | QMessageBox.StandardButton.Cancel
        | QMessageBox.StandardButton.Save
        | QMessageBox.StandardButton.Discard
    )
    localize_message_box(box)
    msg_buttons = {b.text().replace("&", "") for b in box.buttons()}
    assert not (msg_buttons & english), f"İngilizce düğme kaldı: {msg_buttons}"
    assert {"Evet", "Hayır", "Vazgeç", "Kaydet", "Kaydetme"} <= msg_buttons

    bbox = localize_button_box(QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Close))
    assert {b.text() for b in bbox.buttons()} == {"Tamam", "Kapat"}

    # Also verify qtbase_tr.qm loads cleanly when available
    loaded = install_turkish_translations(app)
    assert any("qtbase_tr" in name for name in loaded)


def test_per_page_reocr_is_debug_and_scan_logs_single_summary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    import logging
    import pymupdf

    from epubarchiver import converter, project_store
    from epubarchiver.models import BBox, Line, Source, Word
    from epubarchiver.ocr.base import OcrEngine
    from epubarchiver.ocr.postprocess import TermDictionary
    from epubarchiver.pipeline import PageProcessor
    from epubarchiver.text_layer import TextLayerResult
    from epubarchiver.turkish import WordList

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    pdf_path = tmp_path / "ornek.pdf"
    doc = pymupdf.open()
    for _ in range(3):
        doc.new_page().insert_text((50, 50), "Merhaba dünya")
    doc.save(pdf_path)
    doc.close()

    proj = project_store.new_project(pdf_path, title="Örnek")
    proj_file = tmp_path / "ornek.epubproje.json"
    project_store.save(proj, proj_file)

    class _DummyEngine(OcrEngine):
        def recognize(self, image, lang="tr"):
            return [Line.from_words([Word(text="Merhaba", bbox=BBox(10, 10, 80, 30), conf=95.0, id="w1", source=Source.OCR)])]

        def recognize_glyph(self, image, lang="tr", single_char=True):
            return ("M", 95.0)

        def version(self) -> str:
            return "dummy 1.0"

    monkeypatch.setattr("epubarchiver.pipeline.create_engine", lambda *_a, **_k: _DummyEngine())
    monkeypatch.setattr(
        PageProcessor,
        "read_text_layer",
        lambda self, ref, split: TextLayerResult(
            lines=[],
            source_kind=SourceKind.MIXED,
            valid_ratio=0.95,
            word_count=10,
            usable=True,
        ),
    )

    with caplog.at_level(logging.INFO):
        res = converter.scan_project(
            proj,
            proj_file,
            workers=1,
            wordlist=WordList({"merhaba": 1000, "dünya": 1000}),
            terms=TermDictionary(),
        )
    assert res.scanned == 3
    info_msgs = [r.getMessage() for r in caplog.records if r.levelno == logging.INFO]
    assert not any("taramanın OCR katmanı yerine" in m for m in info_msgs)
    assert any("3 sayfa tarandı" in m and "3 sayfa yeniden OCR" in m and "sn" in m for m in info_msgs)


def test_unexpected_qt_modal_auto_closes_in_tests(app: QApplication, monkeypatch: pytest.MonkeyPatch) -> None:
    import conftest
    from PyQt6.QtWidgets import QDialog

    monkeypatch.setattr(conftest, "MODAL_AUTO_CLOSE_MS", 100)
    dlg = QDialog()
    result = dlg.exec()
    assert result == QDialog.DialogCode.Rejected
