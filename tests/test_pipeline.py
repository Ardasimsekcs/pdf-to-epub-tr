from __future__ import annotations

from pathlib import Path

import numpy as np
import pymupdf
import pytest

from epubarchiver.image_processing import PageImageCache
from epubarchiver.models import BBox, Line, LineRole, PageHalf, PageStatus, ProjectSettings, SourceKind, Word
from epubarchiver.ocr.base import OcrEngine
from epubarchiver.ocr.postprocess import TermDictionary
from epubarchiver.pipeline import PageProcessor, PageRef, page_refs
from epubarchiver.turkish import WordList

ARIAL = Path("C:/Windows/Fonts/arial.ttf")


class FakeEngine(OcrEngine):
    name = "fake"

    def __init__(self, lines: list[Line] | None = None, glyph: str = "k", mark: str = "12") -> None:
        self.calls: list[tuple[int, int]] = []
        self.lines = lines
        self.glyph = glyph
        self.mark = mark
        self.glyphs = 0
        self.marks = 0

    def recognize(self, image: np.ndarray, lang: str) -> list[Line]:
        self.calls.append(image.shape)
        if self.lines is not None:
            return [Line.from_words([Word(w.text, w.bbox, w.conf) for w in ln.words]) for ln in self.lines] if len(self.calls) == 1 else [
                Line.from_words([Word("örlüğün", BBox(5, 5, 200, 45), 90.0), Word("ortasında", BBox(220, 5, 420, 45), 90.0)])
            ]
        words = [Word("-Sımdi", BBox(10, 10, 110, 50), 90.0), Word("gel", BBox(120, 10, 180, 50), 90.0)]
        return [Line.from_words(words)]

    def recognize_glyph(self, image: np.ndarray, lang: str, single_char: bool = True) -> tuple[str, float]:
        if single_char:
            self.glyphs += 1
            return self.glyph, 90.0
        self.marks += 1
        return self.mark, 70.0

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


def _dropcap_scene() -> tuple[np.ndarray, list[Line]]:
    image = np.full((800, 1200), 255, np.uint8)
    image[200:330, 100:190] = 0
    lines = []
    for i, y in enumerate((205, 265, 325, 385, 445)):
        x0 = 230 if i < 2 else 100
        image[y : y + 40, x0:1100:30] = 0
        lines.append(Line.from_words([Word("kelime", BBox(x0, y, 600, y + 40), 90.0), Word("dizi", BBox(620, y, 1100, y + 40), 90.0)]))
    lines[0].words.insert(0, Word("K", BBox(100, 200, 190, 330), 40.0))
    lines[0].refresh_bbox()
    return image, lines


def test_dropcap_is_read_alone_and_line_beside_reread(small_wordlist: WordList) -> None:
    image, lines = _dropcap_scene()
    engine = FakeEngine(lines=lines)
    proc = PageProcessor(None, ProjectSettings(), small_wordlist, TermDictionary(), engine=engine)
    result = proc.recover_dropcap(image, engine.recognize(image, "tr"))
    assert engine.glyphs == 1
    assert result[0].role is LineRole.DROPCAP and result[0].plain_text() == "K"
    assert result[1].plain_text() == "örlüğün ortasında"
    assert all(w.bbox.x0 >= 190 for w in result[1].words)
    assert len(result) == 6


def test_no_dropcap_leaves_lines_untouched(small_wordlist: WordList) -> None:
    image = np.full((800, 1200), 255, np.uint8)
    lines = [Line.from_words([Word("bir", BBox(100, y, 1100, y + 40))]) for y in (200, 260, 320)]
    engine = FakeEngine()
    proc = PageProcessor(None, ProjectSettings(), small_wordlist, TermDictionary(), engine=engine)
    assert proc.recover_dropcap(image, lines) is lines
    assert engine.glyphs == 0


def _title_page(number_text: str | None) -> tuple[np.ndarray, list[Line]]:
    image = np.full((2000, 1200), 255, np.uint8)
    image[300:400, 560:590] = 0
    image[300:400, 610:640] = 0
    lines = []
    if number_text is not None:
        lines.append(Line.from_words([Word(number_text, BBox(560, 300, 640, 400), 50.0)]))
    lines.append(Line.from_words([Word("DEFNE", BBox(450, 600, 750, 650), 90.0)]))
    for y in range(1000, 1600, 60):
        image[y : y + 40, 100:1100:25] = 0
        lines.append(Line.from_words([Word("bir", BBox(100, y, 500, y + 40), 90.0), Word("adam", BBox(520, y, 1100, y + 40), 90.0)]))
    return image, lines


def test_unread_chapter_number_is_recovered(small_wordlist: WordList) -> None:
    image, lines = _title_page(None)
    engine = FakeEngine(mark="12")
    proc = PageProcessor(None, ProjectSettings(), small_wordlist, TermDictionary(), engine=engine)
    result = proc.recover_title_numbers(image, lines)
    assert engine.marks == 1
    assert [ln.plain_text() for ln in result[:2]] == ["12", "DEFNE"]


def test_misread_chapter_number_is_reread(small_wordlist: WordList) -> None:
    image, lines = _title_page("öl")
    engine = FakeEngine(mark="31")
    proc = PageProcessor(None, ProjectSettings(), small_wordlist, TermDictionary(), engine=engine)
    result = proc.recover_title_numbers(image, lines)
    assert result[0].plain_text() == "31" and len(result) == len(lines)


def test_reread_that_is_not_a_number_is_ignored(small_wordlist: WordList) -> None:
    image, lines = _title_page("öl")
    engine = FakeEngine(mark="ÖL")
    proc = PageProcessor(None, ProjectSettings(), small_wordlist, TermDictionary(), engine=engine)
    assert proc.recover_title_numbers(image, lines)[0].plain_text() == "öl"
