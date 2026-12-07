from __future__ import annotations

import json
import os
import zipfile
from pathlib import Path

import numpy as np
import pymupdf
import pytest

from epubarchiver import project_store, text_flow
from epubarchiver.bug_report import create_bug_report
from epubarchiver.converter import format_report
from epubarchiver.models import BBox, Line, LineRole, Page, PageStatus, Project, Word
from epubarchiver.turkish import WordList

LEFT, RIGHT, WIDTH, HEIGHT = 250, 1750, 2000, 3000
BODY_H = 40
PITCH = 60


def _ln(text: str, x0: int, y0: int, h: int = BODY_H, x1: int | None = None) -> Line:
    tokens = text.split()
    end = x1 if x1 is not None else min(RIGHT, x0 + max(80, len(text) * 20))
    span = max(1, end - x0)
    words: list[Word] = []
    cur = x0
    step = span // max(1, len(tokens))
    for i, tok in enumerate(tokens):
        w_end = end if i == len(tokens) - 1 else min(end, cur + max(10, step - 10))
        words.append(Word(text=tok, bbox=BBox(cur, y0, max(cur + 10, w_end), y0 + h), conf=95.0))
        cur = w_end + 10
    return Line.from_words(words, height=h)


def _body_lines(y_start: int, count: int, prefix: str = "Bir adam geldi ve dedi") -> list[Line]:
    return [_ln(f"{prefix} {i}", LEFT, y_start + i * PITCH, BODY_H, RIGHT) for i in range(count)]


def _page(number: int, lines: list[Line]) -> Page:
    page = Page(
        number=number,
        pdf_index=number - 1,
        width=WIDTH,
        height=HEIGHT,
        lines=lines,
        status=PageStatus.PROCESSED,
    )
    page.assign_ids()
    return page


def test_running_heads_top_and_bottom_with_odd_even_parity(small_wordlist: WordList) -> None:
    pages: list[Page] = []
    for n in range(1, 9):
        lines: list[Line] = []
        if n % 2 == 0:
            lines.append(_ln(f"{n} | KİTAP ADI", LEFT, 100, 28, 700))
            lines.append(_ln("YAYINEVİ KLASİKLERİ", 700, 2820, 26, 1300))
        else:
            lines.append(_ln(f"YAZAR ADI | {n}", 1300, 100, 28, RIGHT))
            lines.append(_ln(f"BÖLÜM NOTU {n}", 700, 2820, 26, 1300))
        lines.extend(_body_lines(400, 20))
        pages.append(_page(n, lines))

    project = Project(pdf_path="k.pdf", pdf_sha256="x", pages=pages)
    report = text_flow.analyze(project, small_wordlist)

    assert report.headers == 16
    for p in project.pages:
        top_line = min(p.lines, key=lambda ln: ln.bbox.y0)
        bot_line = max(p.lines, key=lambda ln: ln.bbox.y1)
        assert top_line.role is LineRole.HEADER
        assert bot_line.role is LineRole.FOOTER


def test_self_learning_chapter_pattern_detects_left_aligned_headings(small_wordlist: WordList) -> None:
    pages: list[Page] = []
    pno = 1
    for ch in range(1, 5):
        # Left-aligned chapter title with 1.35x body height (below fixed 1.4x threshold)
        title_line = _ln(f"BÖLÜM {ch}", LEFT, 500, int(BODY_H * 1.35), LEFT + 300)
        subtitle_line = _ln(f"Başlık {ch}", LEFT, 590, int(BODY_H * 1.15), LEFT + 320)
        pages.append(_page(pno, [title_line, subtitle_line] + _body_lines(820, 18)))
        pno += 1
        pages.append(_page(pno, _body_lines(300, 25)))
        pno += 1

    project = Project(pdf_path="left.pdf", pdf_sha256="x", pages=pages)
    report = text_flow.analyze(project, small_wordlist)

    assert report.learned_pattern is not None
    assert "sola yaslı" in report.learned_pattern
    assert len(project.chapters) == 4
    assert [c.title for c in project.chapters] == [
        "BÖLÜM 1 — Başlık 1",
        "BÖLÜM 2 — Başlık 2",
        "BÖLÜM 3 — Başlık 3",
        "BÖLÜM 4 — Başlık 4",
    ]


def test_toc_comparison_warns_and_marks_missing_and_extra_in_ui(
    small_wordlist: WordList, tmp_path: Path
) -> None:
    toc_page = _page(
        1,
        [
            _ln("İÇİNDEKİLER", 800, 300, 56, 1200),
            _ln("BÖLÜM 1: Şafak .......... 5", LEFT, 500, BODY_H, RIGHT),
            _ln("BÖLÜM 2: Fırtına ........ 12", LEFT, 580, BODY_H, RIGHT),
            _ln("BÖLÜM 3: Dönüş .......... 20", LEFT, 660, BODY_H, RIGHT),
        ],
    )
    # Book has Chapter 1, Chapter 2, and an extra unindexed chapter; Chapter 3 is missing
    ch1 = _page(2, [_ln("BÖLÜM 1", 800, 500, 64, 1200)] + _body_lines(700, 20))
    ch2 = _page(3, [_ln("BÖLÜM 2", 800, 500, 64, 1200)] + _body_lines(700, 20))
    extra = _page(4, [_ln("SONSÖZ", 800, 500, 64, 1200)] + _body_lines(700, 20))
    tail = _page(5, _body_lines(400, 20))

    project = Project(pdf_path="toc.pdf", pdf_sha256="x", pages=[toc_page, ch1, ch2, extra, tail])
    report = text_flow.analyze(project, small_wordlist)

    comp = report.toc_comparison
    assert comp is not None
    assert comp.toc_pages == [1]
    assert comp.expected_count == 3
    assert comp.found_count == 3
    assert comp.warning == "İçindekilerde 3 bölüm var, 3 bulundu"
    assert [e.title for e in comp.missing_entries] == ["BÖLÜM 3: Dönüş"]
    assert len(comp.extra_chapter_ids) == 1
    assert "İçindekilerde 3 bölüm var, 3 bulundu" in format_report(report)

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PyQt6.QtWidgets")
    from PyQt6.QtCore import QSettings
    from PyQt6.QtWidgets import QApplication

    from epubarchiver.ui.main_window import MainWindow
    from epubarchiver.ui.settings import AppSettings

    app = QApplication.instance() or QApplication([])
    assert app is not None

    window = MainWindow(AppSettings(QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)))
    window.project = project
    window._on_analyzed(format_report(report), silent=True, toc_comparison=comp)

    labels = [window.chapter_list.item(i).text() for i in range(window.chapter_list.count())]
    assert any(text.startswith("⚠ ") for text in labels)
    assert any("✗ [Eksik]" in text and "BÖLÜM 3: Dönüş" in text for text in labels)
    assert "İçindekilerde 3 bölüm var, 3 bulundu" in window.statusBar().currentMessage()
    window.dirty = False
    window.close()


def test_bug_report_includes_neighbor_and_toc_page_images(tmp_path: Path) -> None:
    pdf_path = tmp_path / "ornek.pdf"
    doc = pymupdf.open()
    for idx in range(1, 6):
        p = doc.new_page(width=400, height=600)
        p.insert_text((50, 80), f"Sayfa {idx}")
    doc.save(pdf_path)
    doc.close()

    pages = [
        _page(1, [_ln("İÇİNDEKİLER", 800, 300, 56, 1200), _ln("Bölüm 1 .... 3", LEFT, 500)]),
        _page(2, [_ln("Önceki sayfa metni", LEFT, 400)]),
        _page(3, [_ln("Sorunlu sayfa metni", LEFT, 400)]),
        _page(4, [_ln("Sonraki sayfa metni", LEFT, 400)]),
    ]
    project = Project(pdf_path=str(pdf_path), pdf_sha256="", pages=pages)
    project.settings.dpi = 72

    out = tmp_path / "rapor.zip"
    active_img = np.full((80, 60, 3), 240, dtype=np.uint8)
    result = create_bug_report(
        out,
        "Sayfa 3 geçişi bozuk",
        project=project,
        active_page=3,
        page_image=active_img,
        include_page_image=True,
        include_neighbor_pages=True,
        toc_pages=[1],
        logs_dir=tmp_path / "logs",
    )

    assert "sayfa.png" in result.included_files
    assert "sayfa_onceki.png" in result.included_files
    assert "sayfa_sonraki.png" in result.included_files
    assert "sayfa_icindekiler.png" in result.included_files
    with zipfile.ZipFile(out, "r") as zf:
        names = set(zf.namelist())
        assert {"sayfa.png", "sayfa_onceki.png", "sayfa_sonraki.png", "sayfa_icindekiler.png"}.issubset(names)
        assert not any(n.lower().endswith(".pdf") for n in names)
        meta = json.loads(zf.read("rapor.json").decode("utf-8"))
        assert meta["neighbor_pages"] == [2, 4]
        assert meta["toc_pages"] == [1]


def test_decorated_bottom_page_numbers_marked_as_page_number(small_wordlist: WordList) -> None:
    decorated = ["SR 15 46", "7 AE", "275 dd", "AN 131 45", "SM 299 A"]
    pages: list[Page] = []
    for idx, tok in enumerate(decorated, start=1):
        lines = _body_lines(400, 18)
        lines.append(_ln(tok, 880, 2760, BODY_H, 1120))
        pages.append(_page(idx, lines))

    project = Project(pdf_path="decorated.pdf", pdf_sha256="x", pages=pages)
    report = text_flow.analyze(project, small_wordlist)

    assert report.page_numbers == len(decorated)
    for page in project.pages:
        bot = max(page.lines, key=lambda ln: ln.bbox.y1)
        assert bot.role is LineRole.PAGE_NUMBER


def test_short_symbol_bottom_zone_and_sentence_lines_rejected_as_chapters(
    small_wordlist: WordList,
) -> None:
    pages = [
        _page(1, [_ln("BÖLÜM 1", 850, 500, 64, 1150)] + _body_lines(700, 18)),
        _page(
            2,
            [
                _ln("“&", 950, 500, 68, 1050),
                _ln("Joost’un iki sorunu vardı: ay ve bıyığı.", LEFT, 700, 99, RIGHT),
            ]
            + _body_lines(840, 16)
            + [_ln("BÜYÜK ALT NOT", 800, 2700, 64, 1200)],
        ),
        _page(3, [_ln("BÖLÜM 2", 850, 500, 64, 1150)] + _body_lines(700, 18)),
    ]
    project = Project(pdf_path="reject.pdf", pdf_sha256="x", pages=pages)
    text_flow.analyze(project, small_wordlist)

    assert [c.title for c in project.chapters] == ["BÖLÜM 1", "BÖLÜM 2"]


def test_kisim_ocr_typo_recognized_as_part(small_wordlist: WordList) -> None:
    pages = [
        _page(1, [_ln("1. KISIM", 850, 500, 64, 1150)] + _body_lines(700, 18)),
        _page(2, [_ln("BÖLÜM 1", 850, 500, 64, 1150)] + _body_lines(700, 18)),
        _page(3, [_ln("4. KİSİM", 850, 500, 64, 1150)] + _body_lines(700, 18)),
        _page(4, [_ln("BÖLÜM 2", 850, 500, 64, 1150)] + _body_lines(700, 18)),
    ]
    project = Project(pdf_path="kisim.pdf", pdf_sha256="x", pages=pages)
    text_flow.analyze(project, small_wordlist)

    parts = [c for c in project.chapters if c.level == 1]
    assert [c.title for c in parts] == ["1. KISIM", "4. KİSİM"]


def test_illustrated_deep_start_chapters_detected_and_keep_first_body_line(
    small_wordlist: WordList,
) -> None:
    pages: list[Page] = []
    pno = 1
    # 1. KISIM anchor
    pages.append(_page(pno, [_ln("1. KISIM", 850, 500, 64, 1150)] + _body_lines(700, 10)))
    pno += 1
    for ch in range(1, 6):
        # Illustrated banner leaves top 40% empty (no header, no OCR title), first body line at y0=1200
        ch_lines = [_ln(f"Bölüm {ch} ilk cümlesi burada başlar.", LEFT, 1200, BODY_H, RIGHT)]
        ch_lines.extend(_body_lines(1260, 10))
        pages.append(_page(pno, ch_lines))
        pno += 1
        # Regular continuation page with running header
        cont_lines = [_ln("KİTAP ADI", 850, 100, 28, 1150)] + _body_lines(360, 20)
        pages.append(_page(pno, cont_lines))
        pno += 1

    project = Project(pdf_path="illustrated.pdf", pdf_sha256="x", pages=pages)
    text_flow.analyze(project, small_wordlist)

    illustrated = [c for c in project.chapters if c.title.startswith("Bölüm ")]
    assert [c.title for c in illustrated] == [f"Bölüm {i}" for i in range(1, 6)]

    doc = text_flow.build_document(project, small_wordlist)
    illustrated_sections = [s for s in doc.sections if s.title.startswith("Bölüm ")]
    assert len(illustrated_sections) == 5
    for idx, sec in enumerate(illustrated_sections, start=1):
        full_text = " ".join(r.text for b in sec.blocks for r in b.runs)
        assert f"Bölüm {idx} ilk cümlesi burada başlar." in full_text


def test_five_reference_books_chapter_counts_regression() -> None:
    expected = {
        "kizil_yukselis.epubproje.json": 48,
        "altin_ogul.epubproje.json": 54,
        "sabah_yildizi.epubproje.json": 69,
        "demir_altin.epubproje.json": 69,
        "karanlik_cag.epubproje.json": 98,
    }
    root = Path(__file__).resolve().parent.parent / "build" / "kitaplar"
    if not all((root / name).is_file() for name in expected):
        pytest.skip("Önbellekli örnek kitap projeleri yok")
    wordlist = WordList.load(Path(__file__).resolve().parent.parent / "resources" / "tr_kelimeler.txt")
    for name, expected_count in expected.items():
        loaded = project_store.load(root / name, verify_hash=False)
        report = text_flow.analyze(loaded.project, wordlist)
        assert len(loaded.project.chapters) == expected_count, f"{name}: {len(loaded.project.chapters)} != {expected_count}"
        assert report.numbering_gaps() == [], f"{name}: beklenmeyen numara boşluğu {report.numbering_gaps()}"
