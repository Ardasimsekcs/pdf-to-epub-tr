from __future__ import annotations

from pathlib import Path

import pytest

from epubarchiver.models import SourceKind


def test_build_app_zip_includes_manual_and_clean_terms() -> None:
    from build_scripts.build_app_zip import collect_app_files

    root = Path(__file__).resolve().parent.parent
    arcnames = {arc for _, arc in collect_app_files(root)}
    assert "KULLANIM.pdf" in arcnames
    assert "resources/terim_sozlugu.json" in arcnames


def test_per_page_reocr_is_debug_and_scan_logs_single_summary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    import logging
    import pymupdf

    from epubarchiver import converter, project_store
    from epubarchiver.models import BBox, Line, Source, Word
    from epubarchiver.ocr.base import OcrEngine
    from epubarchiver.ocr.postprocess import TermDictionary
    from epubarchiver.pipeline import PageProcessor
    from epubarchiver.text_layer import TextLayerResult
    from epubarchiver.turkish import WordList

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    pdf_path = tmp_path / "ornek.pdf"
    doc = pymupdf.open()
    for _ in range(3):
        doc.new_page().insert_text((50, 50), "Merhaba dünya")
    doc.save(pdf_path)
    doc.close()

    proj = project_store.new_project(pdf_path, title="Örnek")
    proj_file = tmp_path / "ornek.epubproje.json"
    project_store.save(proj, proj_file)

    class _DummyEngine(OcrEngine):
        def recognize(self, image, lang="tr"):
            return [Line.from_words([Word(text="Merhaba", bbox=BBox(10, 10, 80, 30), conf=95.0, id="w1", source=Source.OCR)])]

        def recognize_glyph(self, image, lang="tr", single_char=True):
            return ("M", 95.0)

        def version(self) -> str:
            return "dummy 1.0"

    monkeypatch.setattr("epubarchiver.pipeline.create_engine", lambda *_a, **_k: _DummyEngine())
    monkeypatch.setattr(
        PageProcessor,
        "read_text_layer",
        lambda self, ref, split: TextLayerResult(
            lines=[],
            source_kind=SourceKind.MIXED,
            valid_ratio=0.95,
            word_count=10,
            usable=True,
        ),
    )

    with caplog.at_level(logging.INFO):
        res = converter.scan_project(
            proj,
            proj_file,
            workers=1,
            wordlist=WordList({"merhaba": 1000, "dünya": 1000}),
            terms=TermDictionary(),
        )
    assert res.scanned == 3
    info_msgs = [r.getMessage() for r in caplog.records if r.levelno == logging.INFO]
    assert not any("taramanın OCR katmanı yerine" in m for m in info_msgs)
    assert any("3 sayfa tarandı" in m and "3 sayfa yeniden OCR" in m and "sn" in m for m in info_msgs)
