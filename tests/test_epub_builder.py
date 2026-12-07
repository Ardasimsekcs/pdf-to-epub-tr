from __future__ import annotations

import shutil
import zipfile
from pathlib import Path
from xml.etree import ElementTree

import pytest

from epub_uretici import run_epubcheck
from epubarchiver.epub_builder import build_epub
from epubarchiver.models import Metadata, Style
from epubarchiver.text_flow import Block, Document, Run, Section

JAR = Path(__file__).resolve().parent.parent / "tools" / "epubcheck" / "epubcheck.jar"
needs_epubcheck = pytest.mark.skipif(shutil.which("java") is None or not JAR.is_file(), reason="Java ya da epubcheck yok")


def sample_document() -> Document:
    start = Section(title="Başlangıç", blocks=[Block("paragraph", [Run("Önsöz & <giriş> metni.")])])
    part = Section(title="1. KISIM — DİKENLER", title_lines=[[Run("1. KISIM")], [Run("DİKENLER")]], level=1, start_line_id="p0002-l001")
    chapter = Section(
        title="1 — SADECE KARANLIK",
        title_lines=[[Run("1")], [Run("SADECE KARANLIK", Style.BOLD)]],
        level=2,
        start_line_id="p0003-l001",
        blocks=[
            Block("paragraph", [Run("Nefes al."), Run("Güm… güm.", Style.ITALIC)]),
            Block("scene", [Run("* * *")]),
            Block("paragraph", [Run("Kızıl ⁂ yükseliş­ ve ﬁ"), Run("son", Style.BOLD_ITALIC)]),
        ],
    )
    return Document([start, part, chapter])


def build(tmp_path: Path, cover: bytes | None = b"\xff\xd8\xff\xd9") -> Path:
    out = tmp_path / "Şükrü Masaüstü" / "kızıl yükseliş.epub"
    return build_epub(sample_document(), Metadata(title="Kızıl Yükseliş", author="Pierce Brown"), out, cover)


def test_archive_layout(tmp_path: Path) -> None:
    epub = build(tmp_path)
    with zipfile.ZipFile(epub) as archive:
        infos = archive.infolist()
        assert infos[0].filename == "mimetype" and infos[0].compress_type == zipfile.ZIP_STORED
        assert archive.read("mimetype") == b"application/epub+zip"
        assert all(i.compress_type == zipfile.ZIP_DEFLATED for i in infos[1:])
        names = archive.namelist()
    assert {"META-INF/container.xml", "OEBPS/content.opf", "OEBPS/toc.ncx", "OEBPS/kapak.jpg"} <= set(names)
    assert [n for n in names if n.startswith("OEBPS/bolum_")] == ["OEBPS/bolum_001.xhtml", "OEBPS/bolum_002.xhtml", "OEBPS/bolum_003.xhtml"]


def test_opf_and_ncx(tmp_path: Path) -> None:
    epub = build(tmp_path)
    with zipfile.ZipFile(epub) as archive:
        opf = ElementTree.fromstring(archive.read("OEBPS/content.opf"))
        ncx = ElementTree.fromstring(archive.read("OEBPS/toc.ncx"))
    ns = {"opf": "http://www.idpf.org/2007/opf", "dc": "http://purl.org/dc/elements/1.1/", "ncx": "http://www.daisy.org/z3986/2005/ncx/"}
    assert opf.find(".//dc:language", ns).text == "tr"
    assert opf.find(".//dc:identifier", ns).text.startswith("urn:uuid:")
    assert opf.find(".//opf:meta[@name='cover']", ns).get("content") == "kapak-resmi"
    spine = [i.get("idref") for i in opf.findall(".//opf:itemref", ns)]
    assert spine == ["kapak", "bolum_001", "bolum_002", "bolum_003"]
    orders = [int(n.get("playOrder")) for n in ncx.iter("{http://www.daisy.org/z3986/2005/ncx/}navPoint")]
    assert orders == [1, 2, 3]
    part = ncx.find("ncx:navMap/ncx:navPoint[2]", ns)
    assert part.find("ncx:navPoint/ncx:navLabel/ncx:text", ns).text == "1 — SADECE KARANLIK"
    assert ncx.find(".//ncx:meta[@name='dtb:depth']", ns).get("content") == "2"


def test_xhtml_escaping_styles_and_kindle_cleanup(tmp_path: Path) -> None:
    epub = build(tmp_path)
    with zipfile.ZipFile(epub) as archive:
        first = archive.read("OEBPS/bolum_001.xhtml").decode("utf-8")
        part = archive.read("OEBPS/bolum_002.xhtml").decode("utf-8")
        chapter = archive.read("OEBPS/bolum_003.xhtml").decode("utf-8")
    assert "Önsöz &amp; &lt;giriş&gt; metni." in first
    assert 'xml:lang="tr"' in chapter and "XHTML 1.1" in chapter
    assert '<h2 id="baslik">1<br /><b>SADECE KARANLIK</b></h2>' in chapter
    assert "<h1" in part
    assert "<p>Nefes al. <i>Güm… güm.</i></p>" in chapter
    assert '<p class="sahne">* * *</p>' in chapter
    assert "⁂" not in chapter and "­" not in chapter and "ﬁ" not in chapter
    assert "<b><i>son</i></b>" in chapter
    ElementTree.fromstring(chapter.split("\n", 2)[2])


def test_without_cover(tmp_path: Path) -> None:
    epub = build(tmp_path, cover=None)
    with zipfile.ZipFile(epub) as archive:
        assert "OEBPS/kapak.jpg" not in archive.namelist()
        assert b'name="cover"' not in archive.read("OEBPS/content.opf")


@needs_epubcheck
def test_epubcheck_reports_no_errors(tmp_path: Path) -> None:
    import pymupdf

    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 60, 90), False)
    pix.set_rect(pix.irect, (200, 30, 30))
    epub = build(tmp_path, cover=pix.tobytes("jpeg"))
    errors, warnings, output = run_epubcheck(epub, timeout=30.0)
    assert errors == 0, output
    assert warnings == 0, output


def test_opening_section_is_not_a_toc_parent_and_bad_chars_are_dropped(tmp_path: Path) -> None:
    start = Section(title="Başlangıç", blocks=[Block("paragraph", [Run("Önsöz\x0b metni.")])])
    chapter = Section(title="1 — BİR", title_lines=[[Run("1")], [Run("BİR")]], level=2, blocks=[Block("paragraph", [Run("Metin.")])])
    epub = build_epub(Document([start, chapter]), Metadata(title="Kitap"), tmp_path / "k.epub", None)
    with zipfile.ZipFile(epub) as archive:
        ncx = ElementTree.fromstring(archive.read("OEBPS/toc.ncx"))
        first = archive.read("OEBPS/bolum_001.xhtml").decode("utf-8")
    ns = {"ncx": "http://www.daisy.org/z3986/2005/ncx/"}
    assert len(ncx.findall("ncx:navMap/ncx:navPoint", ns)) == 2
    assert "<p>Önsöz metni.</p>" in first


def test_blank_space_scene_change_is_space_not_asterisks() -> None:
    from epubarchiver.epub_builder import section_xhtml

    section = Section(
        title="2",
        blocks=[Block("gap"), Block("paragraph", [Run("Bir.")]), Block("gap"), Block("paragraph", [Run("İki.")]), Block("gap")],
    )
    xhtml = section_xhtml(section, "2")
    assert "<p>Bir.</p>\n<p class=\"ara\">İki.</p>" in xhtml
    assert "* * *" not in xhtml and xhtml.count("class=\"ara\"") == 1
