from __future__ import annotations

import os
from pathlib import Path

import cv2
import numpy as np
import pymupdf
import pytest

from epubarchiver import text_flow
from epubarchiver.image_processing import is_bar_ornament
from epubarchiver.models import BBox, Line, LineRole, Page, PageStatus, Project, ProjectSettings, Word
from epubarchiver.ocr.base import OcrEngine
from epubarchiver.ocr.postprocess import TermDictionary
from epubarchiver.pipeline import PageProcessor
from epubarchiver.turkish import WordList, infer_missing_initial, missing_initial_candidates


class _FakeEngine(OcrEngine):
    def __init__(self, lines: list[Line], glyph_result: tuple[str, float]) -> None:
        self._lines = lines
        self._glyph_result = glyph_result

    def recognize(self, image: np.ndarray, lang: str = "tr") -> list[Line]:
        return list(self._lines)

    def recognize_glyph(self, image: np.ndarray, lang: str = "tr", single_char: bool = True) -> tuple[str, float]:
        return self._glyph_result

    def version(self) -> str:
        return "fake"


def _draw_bars(canvas: np.ndarray, x_start: int, y_top: int, count: int, bar_w: int = 4, bar_h: int = 22, gap: int = 6) -> BBox:
    x = x_start
    for _ in range(count):
        cv2.rectangle(canvas, (x, y_top), (x + bar_w - 1, y_top + bar_h - 1), 0, -1)
        x += bar_w + gap
    return BBox(x_start, y_top, x - gap, y_top + bar_h)


def test_is_bar_ornament_accepts_rule_and_rejects_roman_digits_and_dense_body() -> None:
    canvas = np.full((600, 1200), 255, dtype=np.uint8)

    # 1) Altın Oğul chapter 1 style: 30 vertical bars, 4x22px, 6px gap
    orn_box = _draw_bars(canvas, 400, 80, count=30, bar_w=4, bar_h=22, gap=6)
    assert is_bar_ornament(canvas, orn_box) is True

    # 2) Roman numeral "III" (3 bars < 6) must NOT be flagged
    roman_box = _draw_bars(canvas, 400, 160, count=3, bar_w=4, bar_h=26, gap=7)
    assert is_bar_ornament(canvas, roman_box) is False

    # 3) Digits "1111" (4 bars < 6) must NOT be flagged
    digits_box = _draw_bars(canvas, 400, 240, count=4, bar_w=4, bar_h=26, gap=7)
    assert is_bar_ornament(canvas, digits_box) is False

    # 4) l/I-heavy body line (many thin stems mixed with wide letters -> < 90% bars)
    body_y = 340
    x = 100
    for i in range(16):
        if i % 3 == 0:
            # Wide circular/square letter (e.g. o, a, e)
            cv2.rectangle(canvas, (x, body_y), (x + 18, body_y + 22), 0, -1)
            x += 24
        else:
            cv2.rectangle(canvas, (x, body_y), (x + 3, body_y + 22), 0, -1)
            x += 10
    body_box = BBox(100, body_y, x, body_y + 22)
    assert is_bar_ornament(canvas, body_box) is False


def test_altin_ogul_chapter1_screenshot_ornament_and_dropcap_fallback() -> None:
    """Reproduce samples/hatalar/altin_ogul_bolum1.jpg:
    - 30-bar ornament misread by OCR as garbage ('ULU') must become ORNAMENT and never enter title/body.
    - Drop cap 'S' beside 'essizliğim gürlüyordu.' when recognize_glyph fails must be recovered
      via the Turkish wordlist fallback and joined into 'Sessizliğim gürlüyordu.' in EPUB flow.
    """
    wl = WordList({"sessizliğim": 500, "gürlüyordu": 400, "bekliyordum": 900, "iyon": 300, "savaş": 5000, "lordları": 500})
    img = np.full((1600, 1200), 255, dtype=np.uint8)
    orn_box = _draw_bars(img, 420, 220, count=30, bar_w=4, bar_h=22, gap=6)
    # Draw oversized drop cap 'S' glyph contour on the left margin spanning two body lines
    dc_box = BBox(140, 560, 194, 658)
    cv2.rectangle(img, (dc_box.x0, dc_box.y0), (dc_box.x1, dc_box.y1), 0, 8)

    l_num = Line.from_words([Word("1", BBox(575, 110, 625, 175), 95.0)], height=65)
    l_orn = Line.from_words([Word("ULU", orn_box, 55.0)], height=22)
    l_title = Line.from_words(
        [Word("SAVAŞ", BBox(360, 320, 580, 395), 95.0), Word("LORDLARI", BBox(600, 320, 860, 395), 95.0)],
        height=75,
    )
    l_b1 = Line.from_words(
        [Word("essizliğim", BBox(205, 562, 420, 604), 92.0), Word("gürlüyordu.", BBox(435, 562, 1050, 604), 94.0)],
        height=42,
    )
    l_b2 = Line.from_words([Word("bekliyordum.", BBox(205, 616, 1050, 658), 94.0)], height=42)
    l_b3 = Line.from_words([Word("iyon", BBox(140, 670, 1050, 712), 95.0)], height=42)
    l_b4 = Line.from_words([Word("bekliyordum.", BBox(140, 724, 1050, 766), 95.0)], height=42)
    l_b5 = Line.from_words([Word("bekliyordum.", BBox(140, 778, 1050, 820), 95.0)], height=42)

    engine = _FakeEngine([l_num, l_orn, l_title, l_b1, l_b2, l_b3, l_b4, l_b5], glyph_result=("", 0.0))
    doc = pymupdf.open()
    try:
        proc = PageProcessor(doc, ProjectSettings(), wl, TermDictionary(), engine=engine)
        lines = proc.mark_bar_ornaments(img, [l_num, l_orn, l_title, l_b1, l_b2, l_b3, l_b4, l_b5])
        lines = proc.recover_dropcap(img, lines)
    finally:
        doc.close()

    orn_lines = [ln for ln in lines if ln.role is LineRole.ORNAMENT]
    assert len(orn_lines) == 1 and orn_lines[0].plain_text() == "ULU"

    dc_lines = [ln for ln in lines if ln.role is LineRole.DROPCAP]
    assert len(dc_lines) == 1 and dc_lines[0].plain_text() == "S"
    assert dc_lines[0].words[0].conf <= 50.0
    assert l_b1.words[0].conf <= 50.0

    page = Page(number=1, pdf_index=0, width=1200, height=1600, lines=lines, status=PageStatus.PROCESSED)
    page.assign_ids()
    project = Project(pdf_path="ao.pdf", pdf_sha256="x", pages=[page])
    text_flow.analyze(project, wl)
    built = text_flow.build_document(project, wl)

    all_text = "\n".join(b.plain_text() for s in built.sections for b in s.blocks)
    assert "ULU" not in all_text
    assert "Sessizliğim gürlüyordu." in all_text
    assert project.chapters and "ULU" not in project.chapters[0].title
    assert "SAVAŞ LORDLARI" in project.chapters[0].title


def test_dropcap_fallback_multiple_candidates_uses_ocr_guess_or_marks_suspicious(tmp_path: Path) -> None:
    wl = WordList({"tavan": 1000, "havan": 800, "parçalanıyor": 600, "dedi": 5000})
    img = np.full((1200, 1000), 255, dtype=np.uint8)
    dc_box = BBox(120, 400, 174, 498)
    cv2.rectangle(img, (dc_box.x0, dc_box.y0), (dc_box.x1, dc_box.y1), 0, 8)

    def make_lines() -> list[Line]:
        return [
            Line.from_words([Word("avan", BBox(185, 402, 290, 444), 93.0), Word("parçalanıyor", BBox(305, 402, 850, 444), 95.0)], height=42),
            Line.from_words([Word("dedi", BBox(185, 456, 850, 498), 95.0)], height=42),
            Line.from_words([Word("dedi", BBox(120, 510, 850, 552), 95.0)], height=42),
            Line.from_words([Word("dedi", BBox(120, 564, 850, 606), 95.0)], height=42),
            Line.from_words([Word("dedi", BBox(120, 618, 850, 660), 95.0)], height=42),
        ]

    doc = pymupdf.open()
    try:
        # Case A: low-confidence OCR guess 'T' matches one of the candidates ('H', 'T') -> pick 'T'
        lines_a = make_lines()
        proc_a = PageProcessor(doc, ProjectSettings(), wl, TermDictionary(), engine=_FakeEngine(lines_a, ("T", 35.0)))
        out_a = proc_a.recover_dropcap(img, lines_a)
        assert any(ln.role is LineRole.DROPCAP and ln.plain_text() == "T" for ln in out_a)

        # Case B: OCR guess 'X' does not match any candidate -> do NOT add letter, mark word suspicious
        lines_b = make_lines()
        proc_b = PageProcessor(doc, ProjectSettings(), wl, TermDictionary(), engine=_FakeEngine(lines_b, ("X", 25.0)))
        out_b = proc_b.recover_dropcap(img, lines_b)
        assert not any(ln.role is LineRole.DROPCAP for ln in out_b)
        assert lines_b[0].words[0].text == "avan"
        assert lines_b[0].words[0].conf <= 50.0
    finally:
        doc.close()

    # Case C: F3 suspicious navigation shows candidate initials in status bar
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PyQt6.QtWidgets")
    from PyQt6.QtCore import QSettings
    from PyQt6.QtWidgets import QApplication

    from epubarchiver.ui import workers
    from epubarchiver.ui.main_window import MainWindow
    from epubarchiver.ui.settings import AppSettings

    app = QApplication.instance() or QApplication([])
    assert app is not None

    saved = workers._resources
    workers._resources = (wl, TermDictionary())
    try:
        page = Page(number=1, pdf_index=0, width=1000, height=1200, lines=out_b, status=PageStatus.PROCESSED)
        page.assign_ids()
        window = MainWindow(AppSettings(QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)))
        window.project = Project(pdf_path="k.pdf", pdf_sha256="x", pages=[page])
        window.refs = {1: None}  # type: ignore[dict-item]
        hit = window.next_suspicious(1)
        assert hit is not None and hit[1].text == "avan"
        msg = window.statusBar().currentMessage()
        assert "olası ilk harf:" in msg
        assert "H" in msg and "T" in msg
        window.dirty = False
        window.close()
    finally:
        workers._resources = saved


def test_six_real_missed_dropcap_cases_with_full_wordlist_and_character_names() -> None:
    from epubarchiver.turkish import count_word_stems, select_missing_initial

    wl = WordList.load(Path(__file__).resolve().parent.parent / "resources" / "tr_kelimeler.txt")
    names = ["Sevro", "Kısrak"]

    # Screenshot case + 3 unambiguous real cases from the 5 books
    assert infer_missing_initial("essizliğim", wl, names) == "S"
    assert infer_missing_initial("ısrak,", wl, names) == "K"
    assert infer_missing_initial("udubet", wl, names) == "G"
    assert infer_missing_initial("rkadaşlarım", wl, names) == "A"

    # Character-name priority wins for "evro’nun" -> 'S' ("Sevro") over dictionary 'N'
    chosen_evro, cands_evro = select_missing_initial("evro’nun", wl, names)
    assert chosen_evro == "S" and cands_evro == ["S"]

    # In-book frequency (>= 3 and >= 5x second candidate) resolves "ocukların" -> 'Ç' and "avan" -> 'T'
    counts_demir = count_word_stems(["Çocukların"] * 23)
    chosen_cocuk, cands_cocuk = select_missing_initial("ocukların", wl, names, book_counts=counts_demir)
    assert chosen_cocuk == "Ç" and cands_cocuk == ["Ç"]

    counts_sabah = count_word_stems(["Tavan"] * 5 + ["savan", "yavan"])
    chosen_avan, cands_avan = select_missing_initial("avan", wl, names, book_counts=counts_sabah)
    assert chosen_avan == "T"
    assert cands_avan == ["T", "S", "Y"]  # candidates absent from the book are dropped

    # When 5x margin is not met (4 vs 2), do not auto-pick; return only in-book candidates
    counts_close = count_word_stems(["Tavan"] * 4 + ["Havan"] * 2)
    chosen_close, cands_close = select_missing_initial("avan", wl, names, book_counts=counts_close)
    assert chosen_close is None
    assert cands_close == ["T", "H"]
