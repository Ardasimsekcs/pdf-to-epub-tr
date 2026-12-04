from __future__ import annotations

from pathlib import Path

import numpy as np
import pymupdf
import pytest

from epubarchiver.image_processing import PageImageCache
from epubarchiver.models import BBox, Line, PageHalf, PageStatus, ProjectSettings, SourceKind, Word
from epubarchiver.ocr.base import OcrEngine
from epubarchiver.ocr.postprocess import TermDictionary
from epubarchiver.pipeline import PageProcessor, PageRef, page_refs
from epubarchiver.turkish import WordList

ARIAL = Path("C:/Windows/Fonts/arial.ttf")


class FakeEngine(OcrEngine):
    name = "fake"

    def __init__(self) -> None:
        self.calls: list[tuple[int, int]] = []

    def recognize(self, image: np.ndarray, lang: str) -> list[Line]:
        self.calls.append(image.shape)
        words = [Word("-Sımdi", BBox(10, 10, 110, 50), 90.0), Word("gel", BBox(120, 10, 180, 50), 90.0)]
        return [Line.from_words(words)]

    def version(self) -> str:
        return "fake 1"


def build(path: Path, width: float, height: float, texts: list[tuple[float, float, str]]) -> Path:
    doc = pymupdf.open()
    page = doc.new_page(width=width, height=height)
    if ARIAL.exists():
        page.insert_font(fontname="reg", fontfile=str(ARIAL))
        font = "reg"
    else:
        font = "helv"
    for x, y, text in texts:
        page.insert_text((x, y), text, fontname=font, fontsize=12)
    doc.save(path)
    doc.close()
    return path


def processor(doc, wordlist: WordList, engine: FakeEngine, cache=None, **settings) -> PageProcessor:
    return PageProcessor(doc, ProjectSettings(dpi=100, **settings), wordlist, TermDictionary({"Darroıv": "Darrow"}), cache, engine)


def test_page_refs_split_landscape_pages(tmp_path: Path) -> None:
    pdf = tmp_path / "karışık.pdf"
    doc = pymupdf.open()
    doc.new_page(width=400, height=600)
    doc.new_page(width=800, height=600)
    doc.save(pdf)
    with pymupdf.open(pdf) as d:
        assert page_refs(d) == [PageRef(0), PageRef(1, PageHalf.LEFT), PageRef(1, PageHalf.RIGHT)]
        assert page_refs(d, split_spreads=False) == [PageRef(0), PageRef(1)]


def test_usable_text_layer_skips_ocr(tmp_path: Path, small_wordlist: WordList) -> None:
    pdf = build(tmp_path / "a.pdf", 400, 600, [(40, 60, "Bir adam geldi ve dedi Darroıv"), (40, 80, "evet çok doğru değil")])
    engine = FakeEngine()
    with pymupdf.open(pdf) as doc:
        page = processor(doc, small_wordlist, engine).process(PageRef(0), number=7)
    assert engine.calls == []
    assert page.source_kind is SourceKind.DIGITAL and page.status is PageStatus.PROCESSED
    assert page.lines[0].plain_text() == "Bir adam geldi ve dedi Darrow"
    assert page.lines[0].words[0].id == "p0007-l001-w001"
    assert (page.width, page.height) == (556, 834)


def test_force_ocr_and_roi_offset(tmp_path: Path, small_wordlist: WordList) -> None:
    pdf = build(tmp_path / "a.pdf", 400, 600, [(40, 60, "Bir adam geldi ve dedi")])
    engine = FakeEngine()
    with pymupdf.open(pdf) as doc:
        page = processor(doc, small_wordlist, engine).process(PageRef(0), 1, roi=BBox(50, 100, 500, 700), force_ocr=True)
    assert engine.calls == [(600, 450)]
    assert page.lines[0].plain_text() == "— Şimdi gel"
    assert page.lines[0].words[0].bbox.x0 == 60 and page.lines[0].words[0].bbox.y0 == 110
    assert page.roi == BBox(50, 100, 500, 700)


def test_garbage_text_layer_falls_back_to_ocr(tmp_path: Path, small_wordlist: WordList) -> None:
    pdf = build(tmp_path / "a.pdf", 400, 600, [(40, 60, "xqz brk tlmn qwrt plk zzv")])
    engine = FakeEngine()
    with pymupdf.open(pdf) as doc:
        page = processor(doc, small_wordlist, engine).process(PageRef(0), 1)
    assert len(engine.calls) == 1
    assert page.lines[0].plain_text() == "— Şimdi gel"


def _scan_with_layer(path: Path) -> Path:
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=600)
    pix = pymupdf.Pixmap(pymupdf.csGRAY, pymupdf.IRect(0, 0, 40, 60), False)
    pix.set_rect(pix.irect, (255,))
    page.insert_image(page.rect, pixmap=pix)
    page.insert_text((40, 60), "Bir adam gelmek ve dedi evet sen bir", fontsize=12)
    doc.save(path)
    doc.close()
    return path


def test_scan_with_ocr_layer_is_reocred_by_default(tmp_path: Path, small_wordlist: WordList) -> None:
    pdf = _scan_with_layer(tmp_path / "tarama.pdf")
    engine = FakeEngine()
    with pymupdf.open(pdf) as doc:
        page = processor(doc, small_wordlist, engine).process(PageRef(0), 1)
    assert len(engine.calls) == 1
    assert page.lines[0].plain_text() == "— Şimdi gel"
    assert page.source_kind is SourceKind.SCANNED


def test_scan_text_layer_used_when_setting_off(tmp_path: Path, small_wordlist: WordList) -> None:
    pdf = _scan_with_layer(tmp_path / "tarama.pdf")
    engine = FakeEngine()
    with pymupdf.open(pdf) as doc:
        page = processor(doc, small_wordlist, engine, ocr_scans_with_text_layer=False).process(PageRef(0), 1)
    assert engine.calls == []
    assert page.source_kind is SourceKind.MIXED
    assert page.lines[0].plain_text().startswith("Bir adam")


def test_ocr_fallback_marks_page_scanned(tmp_path: Path, small_wordlist: WordList) -> None:
    pdf = build(tmp_path / "a.pdf", 400, 600, [(40, 60, "xqz brk tlmn qwrt plk zzv")])
    with pymupdf.open(pdf) as doc:
        page = processor(doc, small_wordlist, FakeEngine()).process(PageRef(0), 1)
    assert page.source_kind is SourceKind.SCANNED


def test_spread_without_detectable_split_uses_middle(tmp_path: Path, small_wordlist: WordList, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("epubarchiver.pipeline.detect_spread", lambda image: None)
    pdf = build(tmp_path / "a.pdf", 800, 500, [])
    with pymupdf.open(pdf) as doc:
        proc = processor(doc, small_wordlist, FakeEngine())
        left, split = proc.page_image(PageRef(0, PageHalf.LEFT))
    assert split.left_end == split.right_start == left.shape[1]


def test_text_layer_respects_roi(tmp_path: Path, small_wordlist: WordList) -> None:
    pdf = build(tmp_path / "a.pdf", 400, 600, [(40, 30, "Bir adam geldi"), (40, 300, "evet çok doğru değil ve sen dedi")])
    with pymupdf.open(pdf) as doc:
        page = processor(doc, small_wordlist, FakeEngine()).process(PageRef(0), 1, roi=BBox(0, 100, 556, 833))
    assert [line.plain_text() for line in page.lines] == ["evet çok doğru değil ve sen dedi"]


def test_spread_halves_and_cache(tmp_path: Path, small_wordlist: WordList) -> None:
    pdf = build(tmp_path / "çift.pdf", 800, 500, [(40, 60, "Bir adam gelmek ve dedi"), (440, 60, "evet çok doğru değil sen")])
    cache = PageImageCache("deneme", root=tmp_path / "önbellek")
    with pymupdf.open(pdf) as doc:
        proc = processor(doc, small_wordlist, FakeEngine(), cache=cache)
        left = proc.process(PageRef(0, PageHalf.LEFT), 1)
        right = proc.process(PageRef(0, PageHalf.RIGHT), 2)
    assert cache.path_for(0, PageHalf.FULL, 100).exists()
    assert left.lines[0].plain_text() == "Bir adam gelmek ve dedi"
    assert right.lines[0].plain_text() == "evet çok doğru değil sen"
    assert right.half is PageHalf.RIGHT and left.width + right.width <= 1112
    assert all(w.bbox.x0 >= 0 and w.bbox.x1 <= right.width for w in right.lines[0].words)


def test_engine_created_lazily_from_settings(tmp_path: Path, small_wordlist: WordList, monkeypatch: pytest.MonkeyPatch) -> None:
    created: list[tuple] = []

    def fake_create(name, options, threshold):
        created.append((name, options, threshold))
        return FakeEngine()

    monkeypatch.setattr("epubarchiver.pipeline.create_engine", fake_create)
    pdf = build(tmp_path / "a.pdf", 400, 600, [])
    with pymupdf.open(pdf) as doc:
        proc = PageProcessor(doc, ProjectSettings(dpi=72, ocr_options={"psm": 4}), small_wordlist, TermDictionary())
        assert created == []
        proc.process(PageRef(0), 1)
    assert created == [("tesseract", {"psm": 4}, 80.0)]
