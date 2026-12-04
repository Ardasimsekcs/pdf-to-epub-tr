from __future__ import annotations

from pathlib import Path

import numpy as np
import pymupdf
import pytest

from epubarchiver.image_processing import render_page
from epubarchiver.models import BBox
from epubarchiver.ocr.base import OcrError
from epubarchiver.ocr.tesseract_engine import TesseractConfig, TesseractEngine, locate_tesseract, parse_tsv

TSV = "\n".join(
    [
        "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext",
        "1\t1\t0\t0\t0\t0\t0\t0\t1000\t1000\t-1\t",
        "4\t1\t1\t1\t1\t0\t10\t20\t300\t40\t-1\t",
        "5\t1\t1\t1\t1\t1\t10\t20\t100\t40\t96.5\tŞimdi",
        "5\t1\t1\t1\t1\t2\t120\t22\t80\t38\t91.0\tgel",
        "5\t1\t1\t1\t1\t3\t220\t22\t10\t38\t95.0\t ",
        "5\t1\t1\t1\t2\t1\t10\t80\t200\t40\t40.0\tdedi.",
        "5\t1\t2\t1\t1\t1\t10\t200\t50\t40\t88.0\t—",
    ]
)


def test_parse_tsv_groups_lines_and_skips_empty() -> None:
    lines = parse_tsv(TSV)
    assert [line.plain_text() for line in lines] == ["Şimdi gel", "dedi.", "—"]
    assert lines[0].words[0].bbox == BBox(10, 20, 110, 60)
    assert lines[0].words[0].conf == 96.5
    assert lines[0].bbox == BBox(10, 20, 200, 60)


def test_parse_tsv_scale_and_offset() -> None:
    lines = parse_tsv(TSV, scale=2.0, offset=(100, 1000))
    assert lines[0].words[0].bbox == BBox(105, 1010, 155, 1030)


def test_parse_tsv_bad_header() -> None:
    with pytest.raises(OcrError):
        parse_tsv("foo\tbar\n1\t2")
    assert parse_tsv("") == []


def test_locate_tesseract_explicit_missing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fake = tmp_path / "tesseract.exe"
    fake.write_bytes(b"")
    assert locate_tesseract(fake) == fake
    monkeypatch.setenv("TESSERACT_CMD", str(fake))
    assert locate_tesseract(None) == fake


def test_ansi_safe_path(tmp_path: Path) -> None:
    from epubarchiver.ocr.tesseract_engine import ansi_safe_path

    plain = tmp_path / "tessdata"
    plain.mkdir()
    assert ansi_safe_path(plain) == str(plain)
    odd = tmp_path / "日本 tessdata"
    odd.mkdir()
    result = ansi_safe_path(odd)
    assert Path(result).exists()


def test_run_reports_missing_binary(tmp_path: Path) -> None:
    engine = TesseractEngine.__new__(TesseractEngine)
    engine.config = TesseractConfig()
    engine.cmd = tmp_path / "yok.exe"
    engine.tessdata = tmp_path
    with pytest.raises(OcrError, match="çalıştırılamadı"):
        engine._run(["--version"])


def _engine() -> TesseractEngine:
    try:
        return TesseractEngine(TesseractConfig())
    except OcrError as exc:
        pytest.skip(f"Tesseract kullanılamıyor: {exc}")


def test_engine_languages_and_version() -> None:
    engine = _engine()
    assert "tur" in engine.available_languages()
    assert engine.version().startswith("tesseract")


def test_engine_recognizes_turkish(tmp_path: Path) -> None:
    font = Path("C:/Windows/Fonts/arial.ttf")
    if not font.exists():
        pytest.skip("Arial TTF yok")
    engine = _engine()
    doc = pymupdf.open()
    page = doc.new_page(width=500, height=200)
    page.insert_font(fontname="reg", fontfile=str(font))
    page.insert_text((30, 60), "Işığı gördüğümüzde şaşırdık.", fontname="reg", fontsize=18)
    page.insert_text((30, 110), "İstanbul’a çok uzaktı.", fontname="reg", fontsize=18)
    image = render_page(doc, 0, dpi=300)
    doc.close()
    lines = engine.recognize(image, "tr")
    text = "\n".join(line.plain_text() for line in lines)
    assert "ığı gördüğümüzde şaşırdık." in text
    assert "İstanbul’a çok uzaktı." in text or "İstanbul'a çok uzaktı." in text
    assert all(0 <= w.bbox.x0 < image.shape[1] for line in lines for w in line.words)


def test_weak_line_is_reread(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = _engine()
    calls: list[int] = []
    weak = TSV.replace("96.5", "30.0").replace("91.0", "30.0")
    strong = "\n".join(
        [
            TSV.splitlines()[0],
            "5\t1\t1\t1\t1\t1\t0\t0\t200\t80\t95.0\tŞimdi",
            "5\t1\t1\t1\t1\t2\t220\t0\t150\t80\t95.0\tgel",
        ]
    )

    def fake_tsv(image: np.ndarray, lang: str, psm: int) -> str:
        calls.append(psm)
        return weak if psm != 7 else strong

    monkeypatch.setattr(engine, "_tsv", fake_tsv)
    lines = engine.recognize(np.full((400, 600), 255, np.uint8), "tr")
    assert calls.count(7) == 4
    assert lines[0].mean_conf == 95.0
    assert lines[0].words[0].bbox.x0 >= 0
    calls.clear()
    engine.config.max_rereads_per_page = 1
    engine.recognize(np.full((400, 600), 255, np.uint8), "tr")
    assert calls.count(7) == 2
