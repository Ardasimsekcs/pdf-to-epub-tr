from __future__ import annotations

import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from epubarchiver import epub_builder, project_store
from epubarchiver.epub_template import (
    EpubTemplate,
    export_template_file,
    get_preset,
    import_template_file,
    number_to_turkish_ordinal,
    split_chapter_title,
    validate_template,
)
from epubarchiver.models import Metadata, Project, Style
from epubarchiver.text_flow import Block, Document, Run, Section


def _sample_doc() -> tuple[Document, Metadata]:
    part = Section(
        title="1. KISIM — ATEŞ & KÜL",
        title_lines=[[Run("1. KISIM")], [Run("ATEŞ & KÜL")]],
        level=1,
        blocks=[Block("paragraph", [Run("Kısım girişi.")])],
    )
    ch = Section(
        title='3 — "KIZIL" <ŞAFAK> & GÖLGE',
        title_lines=[[Run("3")], [Run('"KIZIL" <ŞAFAK> & GÖLGE')]],
        level=2,
        blocks=[
            Block("paragraph", [Run("İlk paragraf."), Run("Vurgulu.", Style.ITALIC)]),
            Block("gap"),
            Block("paragraph", [Run("İkinci sahne.")]),
        ],
    )
    meta = Metadata(title='Kitap "A" & <B>', author='Yazar <X> & "Y"', uuid="11111111-2222-3333-4444-555555555555")
    return Document([part, ch]), meta


def test_turkish_ordinals_and_title_splitting() -> None:
    assert number_to_turkish_ordinal(1) == "BİRİNCİ"
    assert number_to_turkish_ordinal(3) == "ÜÇÜNCÜ"
    assert number_to_turkish_ordinal(10) == "ONUNCU"
    assert number_to_turkish_ordinal(23) == "YİRMİ ÜÇÜNCÜ"
    assert number_to_turkish_ordinal(100) == "YÜZÜNCÜ"

    assert split_chapter_title("3 — DEFNE") == ("3", "ÜÇÜNCÜ", "DEFNE")
    assert split_chapter_title("1. KISIM — BOYUNDURUK") == ("1", "BİRİNCİ", "BOYUNDURUK")
    assert split_chapter_title("IV — GÖLGE") == ("IV", "DÖRDÜNCÜ", "GÖLGE")
    assert split_chapter_title("GİRİŞ") == ("", "", "GİRİŞ")


def test_default_template_is_byte_identical_to_none(tmp_path: Path) -> None:
    doc, meta = _sample_doc()
    out_none = tmp_path / "none.epub"
    out_def = tmp_path / "default.epub"
    epub_builder.build_epub(doc, meta, out_none, template=None)
    epub_builder.build_epub(doc, meta, out_def, template=get_preset("default"))

    with zipfile.ZipFile(out_none) as z1, zipfile.ZipFile(out_def) as z2:
        assert z1.namelist() == z2.namelist()
        for name in z1.namelist():
            assert z1.read(name) == z2.read(name), f"diff in {name}"


@pytest.mark.parametrize("preset_name", ["ornate", "big_num"])
def test_presets_and_xml_escaping_for_special_chars(tmp_path: Path, preset_name: str) -> None:
    doc, meta = _sample_doc()
    tpl = get_preset(preset_name)
    assert validate_template(tpl) == []
    assert tpl.xhtml.strip() and tpl.part_xhtml.strip() and tpl.css.strip()

    out = tmp_path / f"{preset_name}.epub"
    epub_builder.build_epub(doc, meta, out, template=tpl)

    with zipfile.ZipFile(out) as zf:
        css = zf.read("OEBPS/stil.css").decode("utf-8")
        assert css == tpl.css
        part_xhtml = zf.read("OEBPS/bolum_001.xhtml").decode("utf-8")
        ch_xhtml = zf.read("OEBPS/bolum_002.xhtml").decode("utf-8")

    # Both must parse cleanly as valid XML despite &, <, > and quotes in titles/metadata
    ET.fromstring(part_xhtml)
    ET.fromstring(ch_xhtml)
    assert "ATEŞ &amp; KÜL" in part_xhtml
    assert "&quot;KIZIL&quot; &lt;ŞAFAK&gt; &amp; GÖLGE" in ch_xhtml
    assert "<i>Vurgulu.</i>" in ch_xhtml
    assert '<p class="sahne">* * *</p>' in ch_xhtml
    if preset_name == "big_num":
        assert "1. KISIM — ATEŞ &amp; KÜL" in ch_xhtml
        assert ">3<" in ch_xhtml
    else:
        assert "ÜÇÜNCÜ BÖLÜM" in ch_xhtml
        assert "BİRİNCİ KISIM" in part_xhtml


def test_custom_template_all_placeholders_escaped_and_content_raw() -> None:
    doc, meta = _sample_doc()
    tpl = EpubTemplate(
        xhtml=(
            '<div class="hdr" data-book="{{kitap_adi}}" data-author="{{yazar}}">'
            '<p>{{kisim_adi}} / {{bolum_no}} ({{bolum_no_yazi}}) — {{bolum_adi}}</p>'
            "</div>\n{{icerik}}"
        ),
        part_xhtml="",  # empty part_xhtml falls back to default part rendering
        css="p { margin: 0; }",
        preset="custom",
    )
    assert validate_template(tpl) == []
    ch_xhtml = epub_builder.section_xhtml(
        doc.sections[1], doc.sections[1].title, template=tpl, metadata=meta, part_title=doc.sections[0].title
    )
    ET.fromstring(ch_xhtml)
    assert 'data-book="Kitap &quot;A&quot; &amp; &lt;B&gt;"' in ch_xhtml
    assert 'data-author="Yazar &lt;X&gt; &amp; &quot;Y&quot;"' in ch_xhtml
    assert "<i>Vurgulu.</i>" in ch_xhtml

    # Empty part_xhtml uses default <h1> output
    part_xhtml = epub_builder.section_xhtml(doc.sections[0], doc.sections[0].title, template=tpl, metadata=meta)
    assert '<h1 id="baslik">1. KISIM<br />ATEŞ &amp; KÜL</h1>' in part_xhtml


def test_validation_rejects_bad_templates_with_line_numbers() -> None:
    # Missing {{icerik}}
    errs = validate_template(EpubTemplate(xhtml="<h2>{{bolum_adi}}</h2>"))
    assert any("{{icerik}}" in e.message for e in errs)

    # Unknown placeholder
    errs = validate_template(EpubTemplate(xhtml="<h2>{{yok_boyle}}</h2>\n{{icerik}}"))
    assert any(e.line == 1 and "yok_boyle" in e.message for e in errs)

    # Malformed XML reports line number
    errs = validate_template(EpubTemplate(xhtml="<div>\n<h2>Kapanmamış\n</div>\n{{icerik}}"))
    assert any(e.area == "xhtml" and e.line >= 2 for e in errs)

    # Forbidden <script>, event attribute, and remote URL
    errs = validate_template(
        EpubTemplate(
            xhtml='<div>\n<script>alert(1)</script>\n<img src="https://evil.example/a.png" onclick="x()" />\n</div>\n{{icerik}}'
        )
    )
    assert any(e.line == 2 and "script" in e.message.lower() for e in errs)
    assert any(e.line == 3 and "olay" in e.message.lower() for e in errs)
    assert any(e.line == 3 and "uzaktan" in e.message.lower() for e in errs)

    # Bad CSS: @import, remote url, unbalanced braces
    errs_css = validate_template(
        EpubTemplate(
            xhtml="<h2>{{bolum_adi}}</h2>\n{{icerik}}",
            css='@import url("x.css");\nbody { background: url("https://cdn.example/bg.png");',
        )
    )
    assert any(e.area == "css" and e.line == 1 for e in errs_css)
    assert any(e.area == "css" and e.line == 2 for e in errs_css)
    assert any(e.area == "css" and "süslü parantez" in e.message.lower() for e in errs_css)


def test_template_project_store_and_file_roundtrip(tmp_path: Path) -> None:
    tpl = get_preset("ornate")
    proj = Project(pdf_path="k.pdf", pdf_sha256="abc")
    proj.settings.epub_template = tpl.to_dict()
    loaded = project_store.project_from_dict(project_store.project_to_dict(proj))
    assert EpubTemplate.from_dict(loaded.settings.epub_template) == tpl

    tpl_file = tmp_path / "sablon.json"
    export_template_file(tpl, tpl_file)
    assert import_template_file(tpl_file) == tpl
