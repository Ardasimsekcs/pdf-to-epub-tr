from __future__ import annotations

import threading
from pathlib import Path

import pytest

from epubarchiver import project_store
from epubarchiver.converter import ConvertError, cover_page_of, export_epub, open_or_create_project, scan_project
from epubarchiver.models import BBox, Metadata, Page, PageStatus, ParaStart
from epubarchiver.ocr import OcrError
from epubarchiver.pipeline import PageProcessor
from test_epub_uretici import _isolate, make_book, needs_fonts


def _project(tmp_path: Path) -> tuple[object, Path]:
    pdf = make_book(tmp_path / "kitap.pdf")
    project_file = tmp_path / "kitap.epubproje.json"
    return open_or_create_project(pdf.resolve(), project_file, "Kitap"), project_file


def test_cover_page_of() -> None:
    assert cover_page_of(Metadata()) == 1
    assert cover_page_of(Metadata(cover="yok")) is None
    assert cover_page_of(Metadata(cover="4")) == 4
    assert cover_page_of(Metadata(cover="bozuk")) == 1


@needs_fonts
def test_scan_selected_numbers_roi_placeholder_and_reviewed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _isolate(monkeypatch, tmp_path)
    project, project_file = _project(tmp_path)
    seen: dict[int, BBox | None] = {}
    original = PageProcessor.process

    def spy(self, ref, number, roi=None, force_ocr=False):
        seen[number] = roi
        return original(self, ref, number, roi, force_ocr)

    monkeypatch.setattr(PageProcessor, "process", spy)
    roi = BBox(0, 0, 1700, 2400)
    project.upsert_page(Page(number=3, pdf_index=2, width=1750, height=2500, roi=roi, status=PageStatus.NEW))
    result = scan_project(project, project_file, numbers=[1, 3], workers=1)
    assert result.scanned == 2 and result.failed == [] and result.selected == [1, 3]
    assert seen == {1: None, 3: roi}
    assert [p.number for p in project.pages] == [1, 3]
    assert project.page_by_number(3).status is PageStatus.PROCESSED
    assert project_store.load(project_file).project.page_by_number(3).roi == roi

    project.page_by_number(1).status = PageStatus.REVIEWED
    seen.clear()
    again = scan_project(project, project_file, rescan=True, workers=1)
    assert again.scanned == 2 and sorted(seen) == [2, 3]
    report = export_epub(project, project_file, tmp_path / "k.epub", cover_page=None)
    assert (tmp_path / "k.epub").is_file()
    assert [c.page for c in report.chapters] == [2, 3]


@needs_fonts
def test_scan_cancel_and_missing_engine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _isolate(monkeypatch, tmp_path)
    project, project_file = _project(tmp_path)
    cancel = threading.Event()
    cancel.set()
    assert scan_project(project, project_file, cancel=cancel).scanned == 0
    assert project_file.is_file()

    def broken(self, ref, number, roi=None, force_ocr=False):
        raise OcrError("Tesseract bulunamadı.")

    def no_engine(self):
        raise OcrError("Tesseract bulunamadı. Ayarlardan seçin.")

    monkeypatch.setattr(PageProcessor, "process", broken)
    monkeypatch.setattr(PageProcessor, "engine", property(no_engine))
    with pytest.raises(ConvertError, match="Tesseract bulunamadı"):
        scan_project(project, project_file, workers=1)


@needs_fonts
def test_export_skips_unscanned_placeholders(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _isolate(monkeypatch, tmp_path)
    project, project_file = _project(tmp_path)
    scan_project(project, project_file, numbers=[1], workers=1)
    project.upsert_page(Page(number=2, pdf_index=1, width=10, height=10, roi=BBox(0, 0, 5, 5), status=PageStatus.NEW))
    project.page_by_number(1).lines[3].para_start = ParaStart.FORCED_ON
    report = export_epub(project, project_file, tmp_path / "k.epub", cover_page=1)
    assert [c.page for c in report.chapters] == [1]
    assert project_store.load(project_file).project.page_by_number(1).lines[3].para_start is ParaStart.FORCED_ON


def test_carry_manual_marks_by_overlap() -> None:
    from conftest import make_page
    from epubarchiver.converter import carry_manual_marks

    old = make_page(["bir adam", "geldi ve", "sen çok"])
    old.lines[1].para_start = ParaStart.FORCED_ON
    old.lines[2].para_start = ParaStart.FORCED_OFF
    new = make_page(["bir adam", "geldi ve"])
    for line in new.lines:
        for word in line.words:
            word.bbox = word.bbox.shifted(8, 6)
        line.refresh_bbox()
    assert carry_manual_marks(old, new) == 1
    assert [ln.para_start for ln in new.lines] == [ParaStart.AUTO, ParaStart.FORCED_ON]


@needs_fonts
def test_rescan_keeps_forced_paragraphs_and_cli_cover_follows_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from epubarchiver.converter import ConvertOptions, convert

    _isolate(monkeypatch, tmp_path)
    project, project_file = _project(tmp_path)
    scan_project(project, project_file, workers=1)
    project.page_by_number(2).lines[-1].para_start = ParaStart.FORCED_OFF
    project.metadata.cover = "yok"
    project_store.save(project, project_file)
    scan_project(project, project_file, numbers=[2], rescan=True, workers=1)
    assert project.page_by_number(2).lines[-1].para_start is ParaStart.FORCED_OFF
    result = convert(tmp_path / "kitap.pdf", tmp_path / "k.epub", ConvertOptions(project_file=project_file))
    import zipfile

    with zipfile.ZipFile(result.epub) as archive:
        assert "OEBPS/kapak.jpg" not in archive.namelist()
    convert(tmp_path / "kitap.pdf", tmp_path / "k.epub", ConvertOptions(project_file=project_file, cover_page=2))
    assert project_store.load(project_file).project.metadata.cover == "2"


@needs_fonts
def test_missing_engine_stops_the_scan_early(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _isolate(monkeypatch, tmp_path)
    project, project_file = _project(tmp_path)
    calls: list[int] = []
    original = PageProcessor.process

    def mixed(self, ref, number, roi=None, force_ocr=False):
        calls.append(number)
        if number == 1:
            return original(self, ref, number, roi, force_ocr)
        raise OcrError("Tesseract bulunamadı.")

    def no_engine(self):
        raise OcrError("Tesseract bulunamadı. Ayarlardan seçin.")

    monkeypatch.setattr(PageProcessor, "process", mixed)
    monkeypatch.setattr(PageProcessor, "engine", property(no_engine))
    with pytest.raises(ConvertError, match="Ayarlardan seçin.*1 sayfa tarandı"):
        scan_project(project, project_file, workers=1)
    assert calls[:2] == [1, 2] and len(calls) <= 3
    assert project_store.load(project_file).project.page_by_number(1) is not None


def test_reapply_corrections_without_ocr() -> None:
    from epubarchiver.converter import reapply_corrections
    from epubarchiver.models import Project, Source
    from epubarchiver.ocr.postprocess import TermDictionary
    from epubarchiver.turkish import WordList
    from conftest import make_page

    pages = [make_page(["dedi Ouinn ve", "Rogue a. gitti"], number=1), make_page(["Ouinn"], number=2), make_page(["Ouinn"], number=3)]
    for page in pages[:2]:
        page.status = PageStatus.PROCESSED
        page.assign_ids()
    pages[1].lines[0].words[0].source = Source.MANUAL
    pages[0].lines[1].para_start = ParaStart.FORCED_ON
    project = Project(pdf_path="x.pdf", pdf_sha256="0", pages=pages)
    terms = TermDictionary({"Rogue": "Roque"}, names=["Quinn"], fuzzy=True)
    assert reapply_corrections(project, WordList({"dedi": 10, "ve": 10, "gitti": 10}), terms) == 2
    first = project.pages[0]
    assert [ln.plain_text() for ln in first.lines] == ["dedi Quinn ve", "Roque’a. gitti"]
    assert first.lines[1].para_start is ParaStart.FORCED_ON
    assert [w.id for w in first.lines[1].words] == ["p0001-l002-w001", "p0001-l002-w002"]
    assert project.pages[1].lines[0].plain_text() == "Ouinn"
    assert project.pages[2].lines[0].plain_text() == "Ouinn"
