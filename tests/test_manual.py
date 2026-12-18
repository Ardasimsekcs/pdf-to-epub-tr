from __future__ import annotations

import os
from pathlib import Path

import pymupdf
import pytest

from build_scripts.build_manual_pdf import build_manual_pdf

ROOT = Path(__file__).resolve().parent.parent


def test_build_manual_pdf_produces_indexed_turkish_pdf(tmp_path: Path) -> None:
    out = build_manual_pdf(ROOT / "KULLANIM.md", tmp_path / "KULLANIM.pdf")
    assert out.is_file()
    assert out.stat().st_size > 10_000

    with pymupdf.open(out) as doc:
        assert len(doc) >= 5
        toc = doc.get_toc()
        top_titles = [entry[1] for entry in toc if entry[0] == 1]
        assert len(top_titles) == 13
        assert top_titles[0].startswith("Hızlı Başlangıç")
        assert any("kendi bölüm şablonunuz" in t for t in top_titles)
        assert top_titles[-1].startswith("Ek: Teknik Bilgiler")
        # Every TOC page number must be within document bounds and monotonic
        top_pages = [entry[2] for entry in toc if entry[0] == 1]
        assert all(1 <= p <= len(doc) for p in top_pages)
        assert top_pages == sorted(top_pages)
        full_text = "\n".join(page.get_text("text") for page in doc)
        for phrase in ("Kullanım Kılavuzu", "Hızlı Başlangıç", "Okuma Alanı", "Stilleri İncele", "Hata Bildir", "İki Katmanlı Terim Sözlüğü"):
            assert phrase in full_text
        # Embedded UI screenshots present
        embedded_images = sum(len(page.get_images()) for page in doc)
        assert embedded_images >= 8


def test_help_menu_opens_manual_pdf(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PyQt6.QtWidgets")
    from PyQt6.QtCore import QSettings, QUrl
    from PyQt6.QtGui import QDesktopServices
    from PyQt6.QtWidgets import QApplication, QMessageBox

    from epubarchiver.ui import main_window
    from epubarchiver.ui.main_window import MainWindow
    from epubarchiver.ui.settings import AppSettings

    app = QApplication.instance() or QApplication([])
    assert app is not None

    window = MainWindow(AppSettings(QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)))
    assert window.act_manual.text() == "Kullanım Kılavuzu"

    opened: list[QUrl] = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: (opened.append(url), True)[1])

    fake_pdf = tmp_path / "KULLANIM.pdf"
    fake_pdf.write_bytes(b"%PDF-1.4\n")
    monkeypatch.setattr(main_window, "manual_pdf_path", lambda: fake_pdf)
    assert window.open_manual() is True
    assert opened and Path(opened[0].toLocalFile()) == fake_pdf

    errors: list[str] = []
    monkeypatch.setattr(main_window, "manual_pdf_path", lambda: None)
    monkeypatch.setattr(QMessageBox, "exec", lambda self: (errors.append(self.text()), 0)[1])
    monkeypatch.setattr(QMessageBox, "clickedButton", lambda _self: None)
    assert window.open_manual() is False
    assert errors and "KULLANIM.pdf" in errors[0]

    window.dirty = False
    window.close()
