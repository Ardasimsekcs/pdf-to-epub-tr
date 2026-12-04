from __future__ import annotations

from pathlib import Path

import numpy as np
import pymupdf
import pytest

from epubarchiver.image_processing import SpreadSplit
from epubarchiver.models import PageHalf, Source, SourceKind, Style, StyleStatus
from epubarchiver.text_layer import extract, span_style
from epubarchiver.turkish import WordList

FONTS = Path("C:/Windows/Fonts")
REGULAR, ITALIC, BOLD = FONTS / "arial.ttf", FONTS / "ariali.ttf", FONTS / "arialbd.ttf"
needs_fonts = pytest.mark.skipif(not all(p.exists() for p in (REGULAR, ITALIC, BOLD)), reason="Arial TTF yok")


def build_pdf(path: Path, rows: list[list[tuple[str, str]]], width: float = 400, height: float = 600, with_scan: bool = False) -> None:
    doc = pymupdf.open()
    page = doc.new_page(width=width, height=height)
    if with_scan:
        pix = pymupdf.Pixmap(pymupdf.csGRAY, pymupdf.IRect(0, 0, 40, 60), False)
        pix.set_rect(pix.irect, (255,))
        page.insert_image(page.rect, pixmap=pix)
    page.insert_font(fontname="reg", fontfile=str(REGULAR))
    page.insert_font(fontname="ita", fontfile=str(ITALIC))
    page.insert_font(fontname="bld", fontfile=str(BOLD))
    y = 60
    for row in rows:
        x = 40
        for text, font in row:
            page.insert_text((x, y), text, fontname=font, fontsize=12)
            x += pymupdf.Font(fontfile=str({"reg": REGULAR, "ita": ITALIC, "bld": BOLD}[font])).text_length(text, 12)
        y += 20
    doc.save(path)
    doc.close()


def test_span_style_flags_and_names() -> None:
    assert span_style(0, "Garamond") is Style.NORMAL
    assert span_style(2, "Sylfaen") is Style.ITALIC
    assert span_style(0, "Garamond-Italic") is Style.ITALIC
    assert span_style(0, "BookAntiqua-BoldItalic") is Style.BOLD_ITALIC
    assert span_style(16, "X") is Style.BOLD


@needs_fonts
def test_digital_layer_words_styles_and_scale(tmp_path: Path, small_wordlist: WordList) -> None:
    pdf = tmp_path / "dijital ş.pdf"
    build_pdf(
        pdf,
        [
            [("Bir adam ", "reg"), ("şimdi", "ita"), (" geldi.", "reg")],
            [("Evet dedi ve kalem ", "reg"), ("KIZIL", "bld")],
            [("çok doğru değil sen de\u00ad", "reg")],
        ],
    )
    with pymupdf.open(pdf) as doc:
        result = extract(doc, 0, small_wordlist, dpi=300)
    assert result.source_kind is SourceKind.DIGITAL
    texts = [[w.text for w in line.words] for line in result.lines]
    assert texts[0] == ["Bir", "adam", "şimdi", "geldi."]
    assert texts[2][-1] == "de-"
    italic = result.lines[0].words[2]
    assert italic.style is Style.ITALIC and italic.style_status is StyleStatus.APPROVED
    assert result.lines[0].words[0].style_status is StyleStatus.NONE
    assert result.lines[1].words[-1].style is Style.BOLD
    assert all(w.source is Source.TEXTLAYER for line in result.lines for w in line.words)
    first = result.lines[0].words[0]
    assert 160 <= first.bbox.x0 <= 175
    assert result.word_count == 14
    assert result.usable


@needs_fonts
def test_mixed_layer_font_flags_are_ignored(tmp_path: Path, small_wordlist: WordList) -> None:
    pdf = tmp_path / "karma.pdf"
    build_pdf(pdf, [[("Bir adam ", "reg"), ("şimdi", "ita"), (" geldi ve evet dedi.", "reg")]], with_scan=True)
    with pymupdf.open(pdf) as doc:
        result = extract(doc, 0, small_wordlist)
    assert result.source_kind is SourceKind.MIXED
    word = result.lines[0].words[2]
    assert word.text == "şimdi"
    assert word.style is Style.NORMAL and word.style_status is StyleStatus.NONE


@needs_fonts
def test_garbage_layer_is_not_usable(tmp_path: Path, small_wordlist: WordList) -> None:
    pdf = tmp_path / "bozuk.pdf"
    build_pdf(pdf, [[("xqz brk tlmn qwrt plk zzv nnm", "reg")]])
    with pymupdf.open(pdf) as doc:
        result = extract(doc, 0, small_wordlist)
    assert result.valid_ratio < 0.2
    assert not result.usable


@needs_fonts
def test_drop_cap_stays_separate(tmp_path: Path, small_wordlist: WordList) -> None:
    pdf = tmp_path / "dropcap.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=600)
    page.insert_font(fontname="reg", fontfile=str(REGULAR))
    page.insert_text((40, 100), "B", fontname="reg", fontsize=40)
    for i, text in enumerate(["ir adam geldi ve dedi", "evet çok doğru değil", "sen ve bir adam"]):
        page.insert_text((75, 75 + i * 13), text, fontname="reg", fontsize=11)
    doc.save(pdf)
    doc.close()
    with pymupdf.open(pdf) as d:
        result = extract(d, 0, small_wordlist)
    texts = [line.plain_text() for line in result.lines]
    assert "B" in texts
    assert "ir adam geldi ve dedi" in texts
    body_heights = [line.height for line in result.lines if line.plain_text() != "B"]
    assert max(body_heights) < 1.5 * min(body_heights)


@needs_fonts
def test_rotated_page_keeps_all_text_in_render_coordinates(tmp_path: Path, small_wordlist: WordList) -> None:
    pdf = tmp_path / "doner.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=600)
    page.insert_font(fontname="reg", fontfile=str(REGULAR))
    page.insert_text((40, 100), "bir adam geldi", fontname="reg", fontsize=12)
    page.insert_text((40, 500), "evet çok doğru", fontname="reg", fontsize=12)
    page.set_rotation(90)
    doc.save(pdf)
    doc.close()
    with pymupdf.open(pdf) as d:
        result = extract(d, 0, small_wordlist, dpi=72)
        width, height = d[0].rect.width, d[0].rect.height
    words = [w for line in result.lines for w in line.words]
    assert {"bir", "evet"} <= {w.text for w in words}
    assert all(0 <= w.bbox.x0 <= width and 0 <= w.bbox.y1 <= height for w in words)


def test_soft_hyphen_only_at_line_end(tmp_path: Path, small_wordlist: WordList) -> None:
    from epubarchiver.models import BBox, Word
    from epubarchiver.text_layer import _finish_word_text

    word = Word("de­", BBox(0, 0, 1, 1))
    assert _finish_word_text(word, at_line_end=True) == "de-"
    assert _finish_word_text(Word("ka­lem", BBox(0, 0, 1, 1)), at_line_end=False) == "kalem"


@needs_fonts
def test_digital_page_with_few_words_is_usable(tmp_path: Path, small_wordlist: WordList) -> None:
    pdf = tmp_path / "baslik.pdf"
    build_pdf(pdf, [[("BİR ", "bld"), ("Adam", "bld")]])
    with pymupdf.open(pdf) as doc:
        result = extract(doc, 0, small_wordlist)
    assert result.usable


def test_page_without_text(tmp_path: Path, small_wordlist: WordList) -> None:
    pdf = tmp_path / "bos.pdf"
    doc = pymupdf.open()
    doc.new_page()
    doc.save(pdf)
    doc.close()
    with pymupdf.open(pdf) as doc:
        result = extract(doc, 0, small_wordlist)
    assert result.lines == [] and not result.usable and result.source_kind is SourceKind.SCANNED


@needs_fonts
def test_spread_halves_select_and_shift(tmp_path: Path, small_wordlist: WordList) -> None:
    pdf = tmp_path / "cift.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=800, height=400)
    page.insert_font(fontname="reg", fontfile=str(REGULAR))
    page.insert_text((40, 60), "Bir adam geldi", fontname="reg", fontsize=12)
    page.insert_text((440, 60), "evet dedi", fontname="reg", fontsize=12)
    doc.save(pdf)
    doc.close()
    split = SpreadSplit(left_end=1600, right_start=1700)
    with pymupdf.open(pdf) as doc:
        left = extract(doc, 0, small_wordlist, half=PageHalf.LEFT, split=split)
        right = extract(doc, 0, small_wordlist, half=PageHalf.RIGHT, split=split)
    assert [w.text for w in left.lines[0].words] == ["Bir", "adam", "geldi"]
    assert [w.text for w in right.lines[0].words] == ["evet", "dedi"]
    assert right.lines[0].words[0].bbox.x0 == pytest.approx(440 * 300 / 72 - 1700, abs=10)
    assert np.all([w.bbox.x0 >= 0 for w in right.lines[0].words])
