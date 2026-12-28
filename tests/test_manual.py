from __future__ import annotations

from pathlib import Path

import pymupdf

from build_scripts.build_manual_pdf import build_manual_pdf

ROOT = Path(__file__).resolve().parent.parent


def test_build_manual_pdf_produces_indexed_turkish_pdf(tmp_path: Path) -> None:
    out = build_manual_pdf(ROOT / "KULLANIM.md", tmp_path / "KULLANIM.pdf")
    assert out.is_file()
    assert out.stat().st_size > 10_000

    with pymupdf.open(out) as doc:
        assert len(doc) >= 5
        toc = doc.get_toc()
        top_titles = [entry[1] for entry in toc if entry[0] == 1]
        assert len(top_titles) == 9
        assert top_titles[0] == "Kısaca"
        assert any("Kindle" in t for t in top_titles)
        assert top_titles[-1] == "Meraklısına"
        # Every TOC page number must be within document bounds and monotonic
        top_pages = [entry[2] for entry in toc if entry[0] == 1]
        assert all(1 <= p <= len(doc) for p in top_pages)
        assert top_pages == sorted(top_pages)
        full_text = "\n".join(page.get_text("text") for page in doc)
        for phrase in (
            "Kullanım Kılavuzu",
            "Kitabı Ekle ve Tara",
            "Sahne geçişi",
            "Sayfa düzeni",
            "Geri Dönüşüm Kutusu",
            "Hata bildir",
            "Meraklısına",
        ):
            assert phrase in full_text
        # Embedded UI screenshots present
        embedded_images = sum(len(page.get_images()) for page in doc)
        assert embedded_images >= 5
