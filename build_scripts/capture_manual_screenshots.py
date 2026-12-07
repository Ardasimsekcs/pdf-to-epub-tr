"""KULLANIM.md ve KULLANIM.pdf için sentetik örnek PDF ile offscreen arayüz ekran görüntüleri üretir.

Kullanım:
    .venv\\Scripts\\python build_scripts\\capture_manual_screenshots.py
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np
import pymupdf
from PyQt6.QtCore import QSettings
from PyQt6.QtGui import QFont, QFontDatabase
from PyQt6.QtWidgets import QApplication

from epubarchiver.learning import TermSuggestion
from epubarchiver.models import (
    BBox,
    Chapter,
    Line,
    LineRole,
    Page,
    PageStatus,
    Project,
    Style,
    StyleStatus,
    Word,
)
from epubarchiver.ocr.postprocess import TermEntry, TermSet
from epubarchiver.pipeline import PageRef
from epubarchiver.style_detector import StyleBox
from epubarchiver.ui.bug_report_dialog import BugReportDialog
from epubarchiver.ui.consent_dialog import TelemetryConsentDialog
from epubarchiver.ui.find_replace_dialog import FindReplaceDialog
from epubarchiver.ui.main_window import MainWindow
from epubarchiver.ui.page_view import gray_to_qimage
from epubarchiver.ui.settings import AppSettings, SettingsDialog
from epubarchiver.ui.style_review_dialog import StyleReviewDialog, collect_pending_style_boxes
from epubarchiver.ui.terms_dialog import TermsDialog
from epubarchiver.ui.theme import apply_theme
from epubarchiver.ui.update_dialog import UpdateDialog

OUT_DIR = ROOT / "docs" / "img" / "kilavuz"


def _create_synthetic_pdf(path: Path) -> Path:
    doc = pymupdf.open()
    fonts_dir = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    reg = fonts_dir / "georgia.ttf"
    ita = fonts_dir / "georgiai.ttf"
    bold = fonts_dir / "georgiab.ttf"
    f_reg = str(reg) if reg.is_file() else None
    f_ita = str(ita) if ita.is_file() else None
    f_bold = str(bold) if bold.is_file() else None

    page = doc.new_page(width=420, height=620)
    page.insert_text((160, 42), "ÖRNEK ROMAN  |  1", fontsize=9, fontname="f_reg", fontfile=f_reg)
    page.insert_text((155, 118), "1. BÖLÜM", fontsize=18, fontname="f_bold", fontfile=f_bold)
    page.insert_text((140, 146), "YAĞMURLU SABAH", fontsize=13, fontname="f_bold", fontfile=f_bold)

    lines = [
        ("Şehir sabahın erken saatlerinde ince bir sisle örtülüydü.", False),
        ("Defne pencerenin kenarında durup uzaktaki ışıklara baktı.", False),
        ("— Bugün uzun bir yolculuk olacak, diye fısıldadı.", True),
        ("Masadaki eski defteri çantasına koydu ve kapıyı açtı.", False),
        ("Dışarıda serin bir sonbahar rüzgârı esiyordu.", False),
    ]
    y = 200
    for text, is_italic in lines:
        page.insert_text(
            (48, y),
            text,
            fontsize=11.5,
            fontname="f_ita" if is_italic else "f_reg",
            fontfile=f_ita if is_italic else f_reg,
        )
        y += 26

    p2 = doc.new_page(width=420, height=620)
    p2.insert_text((155, 118), "2. BÖLÜM", fontsize=18, fontname="f_bold", fontfile=f_bold)
    p2.insert_text((48, 180), "İstasyon kalabalıktı ama tren henüz gelmemişti.", fontsize=11.5, fontname="f_reg", fontfile=f_reg)
    doc.save(path)
    doc.close()
    return path


def _build_synthetic_project(pdf_path: Path) -> tuple[Project, np.ndarray]:
    with pymupdf.open(pdf_path) as doc:
        pix = doc[0].get_pixmap(dpi=150, colorspace=pymupdf.csGRAY, alpha=False)
        gray = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.stride)[:, : pix.width].copy()
    h, w = gray.shape[:2]

    def _mk_line(text: str, y0: int, lh: int, role: LineRole = LineRole.BODY, low_word: int = -1, style: Style = Style.NORMAL) -> Line:
        tokens = text.split()
        cur = 96 if role is LineRole.BODY else 280
        words: list[Word] = []
        for idx, tok in enumerate(tokens):
            ww = max(36, len(tok) * 14)
            words.append(
                Word(
                    text=tok,
                    bbox=BBox(cur, y0, min(w - 40, cur + ww), y0 + lh),
                    conf=58.0 if idx == low_word else 96.0,
                    style=style,
                    style_status=StyleStatus.PENDING if style is Style.ITALIC else StyleStatus.NONE,
                )
            )
            cur += ww + 12
        return Line.from_words(words, height=lh, role=role)

    p1 = Page(
        number=1,
        pdf_index=0,
        width=w,
        height=h,
        lines=[
            _mk_line("ÖRNEK ROMAN | 1", 68, 22, role=LineRole.HEADER),
            _mk_line("1. BÖLÜM", 210, 42, role=LineRole.CHAPTER_TITLE),
            _mk_line("YAĞMURLU SABAH", 272, 32, role=LineRole.CHAPTER_TITLE),
            _mk_line("Şehir sabahın erken saatlerinde ince bir sisle örtülüydü.", 392, 28, low_word=6),
            _mk_line("Defne pencerenin kenarında durup uzaktaki ışıklara baktı.", 446, 28),
            _mk_line("— Bugün uzun bir yolculuk olacak, diye fısıldadı.", 500, 28, style=Style.ITALIC),
            _mk_line("Masadaki eski defteri çantasına koydu ve kapıyı açtı.", 554, 28),
        ],
        status=PageStatus.REVIEWED,
    )
    p1.assign_ids()

    p2 = Page(
        number=2,
        pdf_index=1,
        width=w,
        height=h,
        lines=[
            _mk_line("2. BÖLÜM", 210, 42, role=LineRole.CHAPTER_TITLE),
            _mk_line("İstasyon kalabalıktı ama tren henüz gelmemişti.", 350, 28),
        ],
        status=PageStatus.PROCESSED,
    )
    p2.assign_ids()

    project = Project(
        pdf_path=str(pdf_path),
        pdf_sha256="demo",
        pages=[p1, p2],
        chapters=[
            Chapter(title="1. BÖLÜM — YAĞMURLU SABAH", start_line_id=p1.lines[1].id, level=1),
            Chapter(title="Bölüm 2 ?", start_line_id=p2.lines[0].id, level=1),
        ],
    )
    project.metadata.title = "Örnek Roman"
    project.metadata.author = "Örnek Yazar"
    project.settings.dpi = 150
    return project, gray


def _grab(widget: object, target: Path) -> None:
    QApplication.processEvents()
    pixmap = widget.grab()  # type: ignore[attr-defined]
    pixmap.save(str(target), "PNG")


def capture_all() -> list[Path]:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance() or QApplication([])
    fonts_dir = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    for fname in ("segoeui.ttf", "segoeuib.ttf", "segoeuii.ttf", "segoeuiz.ttf", "consola.ttf"):
        fpath = fonts_dir / fname
        if fpath.is_file():
            QFontDatabase.addApplicationFont(str(fpath))
    app.setFont(QFont("Segoe UI", 9))
    apply_theme(app)

    saved: list[Path] = []
    with tempfile.TemporaryDirectory(prefix="epubarchiver_manual_shots_") as tmp:
        tmp_dir = Path(tmp)
        pdf_path = _create_synthetic_pdf(tmp_dir / "ornek_roman.pdf")
        project, gray = _build_synthetic_project(pdf_path)
        settings = AppSettings(QSettings(str(tmp_dir / "s.ini"), QSettings.Format.IniFormat))

        # 1. Ana pencere
        win = MainWindow(settings)
        win.resize(1280, 780)
        win.project = project
        win.refs = {1: PageRef(0), 2: PageRef(1)}
        win.current = 1
        win._fill_pages()
        win._fill_chapters()
        win.view.set_page(project.pages[0])
        win.view.set_image(gray_to_qimage(gray))
        win._show_text(project.pages[0])
        win._show_term_suggestion(TermSuggestion("Deíne", "Defne", 3, 2))
        win.show()
        QApplication.processEvents()
        win.view.fit_page()
        out = OUT_DIR / "ana_pencere.png"
        _grab(win, out)
        saved.append(out)

        # 2. Terim Sözlüğü (iki sekmeli + taşıma önerisi)
        terms_dlg = TermsDialog(
            TermSet([TermEntry("Defne", ["Deíne"]), TermEntry("şimdi", ["simdi"])]),
            book_terms=TermSet([TermEntry("Kuzey", ["Kuzcy"])]),
            parent=win,
        )
        terms_dlg.show()
        out = OUT_DIR / "terim_sozlugu.png"
        _grab(terms_dlg, out)
        saved.append(out)
        terms_dlg.close()

        # 3. Bul ve Değiştir
        find_dlg = FindReplaceDialog(parent=win)
        find_dlg.resize(480, 210)
        find_dlg.find_edit.setText("Deíne")
        find_dlg.replace_edit.setText("Defne")
        find_dlg.set_status("3 eşleşme bulundu.")
        find_dlg.show()
        out = OUT_DIR / "bul_degistir.png"
        _grab(find_dlg, out)
        saved.append(out)
        find_dlg.close()

        # 4. Stilleri İncele
        boxes = collect_pending_style_boxes(project)
        style_dlg = StyleReviewDialog(
            project,
            boxes,
            image_provider=lambda _p: gray,
            parent=win,
        )
        style_dlg.show()
        out = OUT_DIR / "stilleri_incele.png"
        _grab(style_dlg, out)
        saved.append(out)
        style_dlg.close()

        # 5. Hata Bildir
        bug_dlg = BugReportDialog(
            project=project,
            active_page=1,
            install_id="demo-install",
            parent=win,
        )
        bug_dlg.publisher_edit.setText("Örnek Yayınevi")
        bug_dlg.description_edit.setPlainText("2. bölüm başlığı eksik görünüyor.")
        bug_dlg.show()
        out = OUT_DIR / "hata_bildir.png"
        _grab(bug_dlg, out)
        saved.append(out)
        bug_dlg.close()

        # 6. Güncelleme Yükle
        upd_dlg = UpdateDialog(parent=win)
        upd_dlg.show()
        out = OUT_DIR / "guncelleme_yukle.png"
        _grab(upd_dlg, out)
        saved.append(out)
        upd_dlg.close()

        # 7. İlk açılış izin penceresi
        consent_dlg = TelemetryConsentDialog(parent=win)
        consent_dlg.show()
        out = OUT_DIR / "izin_penceresi.png"
        _grab(consent_dlg, out)
        saved.append(out)
        consent_dlg.close()

        # 8. Ayarlar > Tercihler
        pref_dlg = SettingsDialog(settings, parent=win)
        pref_dlg.show()
        out = OUT_DIR / "tercihler.png"
        _grab(pref_dlg, out)
        saved.append(out)
        pref_dlg.close()

        win.dirty = False
        win.close()
    return saved


if __name__ == "__main__":
    paths = capture_all()
    for p in paths:
        print(f"Üretildi: {p.relative_to(ROOT)} ({p.stat().st_size:,} bayt)")
