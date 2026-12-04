from __future__ import annotations

import zipfile
from pathlib import Path

import pymupdf
import pytest

import epub_uretici
from epubarchiver.converter import ConvertError, ConvertOptions, convert, title_from_filename

ARIAL = Path("C:/Windows/Fonts/arial.ttf")
ARIAL_BOLD = Path("C:/Windows/Fonts/arialbd.ttf")
needs_fonts = pytest.mark.skipif(not (ARIAL.exists() and ARIAL_BOLD.exists()), reason="Arial TTF yok")

BODY = [
    "Bir adam geldi ve şimdi dedi ki sen çok doğru değilsin, evet.",
    "Evet dedi adam ve bir kalem aldı, şimdi geldi ve oturdu. Sonra",
    "sen ve ben bir adam gibi çok doğru değil evet dedi ve sustu.",
]


def make_book(path: Path) -> Path:
    doc = pymupdf.open()
    for number in range(1, 4):
        page = doc.new_page(width=420, height=600)
        page.insert_font(fontname="reg", fontfile=str(ARIAL))
        page.insert_font(fontname="bld", fontfile=str(ARIAL_BOLD))
        page.insert_text((180, 120), str(number), fontname="bld", fontsize=28)
        page.insert_text((150, 170), f"BÖLÜM {number}", fontname="bld", fontsize=14)
        y = 240
        for i, text in enumerate(BODY):
            page.insert_text((60 if i else 80, y), text, fontname="reg", fontsize=10)
            y += 14
    doc.save(path)
    doc.close()
    return path


@needs_fonts
def test_digital_pdf_to_epub_and_project_reuse(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _isolate(monkeypatch, tmp_path)
    pdf = make_book(tmp_path / "Örnek Kitap (Seri 1).pdf")
    out = tmp_path / "çıktı" / "örnek.epub"
    result = convert(pdf, out, ConvertOptions(workers=2, author="Yazar"))
    assert result.scanned == 3 and result.page_count == 3
    assert result.project_file == tmp_path / "çıktı" / "örnek.epubproje.json"
    assert [c.title for c in result.report.chapters] == ["1 — BÖLÜM 1", "2 — BÖLÜM 2", "3 — BÖLÜM 3"]
    with zipfile.ZipFile(out) as archive:
        chapter = archive.read("OEBPS/bolum_001.xhtml").decode("utf-8")
        opf = archive.read("OEBPS/content.opf").decode("utf-8")
    assert "<b>1</b><br /><b>BÖLÜM 1</b>" in chapter
    assert "Bir adam geldi" in chapter and "Sonra sen ve ben" in chapter
    assert "<dc:title>Örnek Kitap</dc:title>" in opf and "Yazar" in opf
    again = convert(pdf, out, ConvertOptions(workers=1))
    assert again.scanned == 0


@needs_fonts
def test_page_range_and_wrong_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _isolate(monkeypatch, tmp_path)
    pdf = make_book(tmp_path / "kitap.pdf")
    result = convert(pdf, tmp_path / "a.epub", ConvertOptions(pages=(2, 3), cover_page=None))
    assert result.page_count == 2 and [c.page for c in result.report.chapters] == [2, 3]
    other = make_book(tmp_path / "başka.pdf")
    with pymupdf.open(other) as doc:
        doc[0].insert_text((50, 50), "fark", fontsize=8)
        doc.saveIncr()
    with pytest.raises(ConvertError):
        convert(other, tmp_path / "a.epub", ConvertOptions())


def test_cli_argument_parsing() -> None:
    args = epub_uretici.build_parser().parse_args(["k.pdf", "--sayfalar", "15-432", "--kapak", "yok"])
    assert args.sayfalar == (15, 432) and args.kapak is None
    with pytest.raises(SystemExit):
        epub_uretici.build_parser().parse_args(["k.pdf", "--sayfalar", "9-2"])
    assert title_from_filename(Path("Kızıl Yükseliş (Kızıl Yükseliş 1) .pdf")) == "Kızıl Yükseliş"


def _resources():
    from epubarchiver.ocr.postprocess import TermDictionary
    from epubarchiver.turkish import WordList

    words = "bir adam geldi ve şimdi dedi ki sen çok doğru değilsin evet kalem aldı oturdu sonra ben gibi değil sustu bölüm"
    return WordList(words.split()), TermDictionary()


def _isolate(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr("epubarchiver.converter.load_language_resources", _resources)
    monkeypatch.setattr("epubarchiver.image_processing.cache_root", lambda: tmp_path / "önbellek")


@needs_fonts
def test_moved_pdf_reuses_project_and_empty_text_is_an_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _isolate(monkeypatch, tmp_path)
    pdf = make_book(tmp_path / "kitap.pdf")
    project_file = tmp_path / "kitap.epubproje.json"
    convert(pdf, tmp_path / "a.epub", ConvertOptions(project_file=project_file, cover_page=None))
    moved = tmp_path / "taşındı" / "kitap.pdf"
    moved.parent.mkdir()
    pdf.rename(moved)
    again = convert(moved, tmp_path / "a.epub", ConvertOptions(project_file=project_file, cover_page=None))
    assert again.scanned == 0
    blank = tmp_path / "boş.pdf"
    doc = pymupdf.open()
    doc.new_page()
    doc.save(blank)
    doc.close()
    monkeypatch.setattr("epubarchiver.pipeline.PageProcessor.process", _blank_page)
    with pytest.raises(ConvertError, match="metin bulunamadı"):
        convert(blank, tmp_path / "b.epub", ConvertOptions(cover_page=None))


def test_failed_pages_do_not_block_the_epub(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    if not (ARIAL.exists() and ARIAL_BOLD.exists()):
        pytest.skip("Arial TTF yok")
    _isolate(monkeypatch, tmp_path)
    pdf = make_book(tmp_path / "kitap.pdf")
    from epubarchiver.pipeline import PageProcessor

    original = PageProcessor.process

    def flaky(self, ref, number, roi=None, force_ocr=False):
        if number == 2:
            raise RuntimeError("bozuk sayfa")
        return original(self, ref, number, roi, force_ocr)

    monkeypatch.setattr(PageProcessor, "process", flaky)
    result = convert(pdf, tmp_path / "a.epub", ConvertOptions(cover_page=None, workers=1))
    assert result.failed == [2] and result.epub.is_file()
    assert [c.page for c in result.report.chapters] == [1, 3]


def _blank_page(self, ref, number, roi=None, force_ocr=False):
    from epubarchiver.models import Page

    return Page(number=number, pdf_index=ref.pdf_index, width=1000, height=1400)


def test_cover_argument_is_turkish_case_insensitive() -> None:
    assert epub_uretici.parse_cover("YOK") is None and epub_uretici.parse_cover("3") == 3
