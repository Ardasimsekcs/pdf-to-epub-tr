from __future__ import annotations

import json
import zipfile
from pathlib import Path
from xml.parsers import expat

import pymupdf
import pytest

from epubarchiver import converter, epub_builder, project_store
from epubarchiver.epub_template import EpubTemplate
from epubarchiver.models import (
    BBox,
    Line,
    LineRole,
    Metadata,
    Page,
    PageStatus,
    Project,
    ProjectSettings,
    SceneBreakMark,
    Word,
)
from epubarchiver.scene_break import (
    FALLBACK_XHTML,
    scene_separator_xhtml,
    validate_code,
    validate_scene_break,
    validate_text,
)
from epubarchiver.text_flow import Block, Document, Run, Section
from epubarchiver.turkish import WordList, kindle_risky_chars


def _parse_expat(xhtml: str) -> None:
    expat.ParserCreate().Parse(xhtml, True)


def _gap_and_scene_section() -> Section:
    return Section(
        title="1 — DENEME",
        title_lines=[[Run("1")], [Run("DENEME")]],
        level=2,
        blocks=[
            Block("paragraph", [Run("Birinci paragraf.")]),
            Block("gap"),
            Block("paragraph", [Run("İkinci paragraf.")]),
            Block("scene", [Run("* * *")]),
            Block("paragraph", [Run("Üçüncü paragraf.")]),
        ],
    )


@pytest.mark.parametrize(
    ("style", "expected_gap", "expected_scene"),
    [
        ("asterisks", '<p class="sahne">* * *</p>', '<p class="sahne">* * *</p>'),
        ("asterism", '<p class="sahne">⁂</p>', '<p class="sahne">⁂</p>'),
        ("space", '<p class="sahne-bosluk">&#160;</p>', '<p class="sahne">* * *</p>'),
    ],
)
def test_legacy_styles_unchanged_without_custom_scene_break(
    style: str,
    expected_gap: str,
    expected_scene: str,
) -> None:
    assert scene_separator_xhtml(style, None, explicit_symbol=False) == expected_gap
    assert scene_separator_xhtml(style, None, explicit_symbol=True) == expected_scene

    xhtml = epub_builder.section_xhtml(_gap_and_scene_section(), "1 — DENEME", scene_break_style=style)
    _parse_expat(xhtml)
    expected_body = (
        "<p>Birinci paragraf.</p>\n"
        f"{expected_gap}\n"
        '<p class="ara">İkinci paragraf.</p>\n'
        f"{expected_scene}\n"
        '<p class="ara">Üçüncü paragraf.</p>'
    )
    assert expected_body in xhtml


@pytest.mark.parametrize(
    "bad_code",
    [
        "</body><body>",
        "</__sb_root__><__sb_root__>",
        "<p><p>x</p></p>",
        "<p><div>x</div></p>",
        "<p><hr /></p>",
        "<div><span><div>x</div></span></div>",
        "düz yazı",
        "<p>*</p> fazlalık",
        "&#160;",
        "<p>&foo;</p>",
        "<uydurma/>",
        "<img/>",
        '<p><img src="kapak.jpg" /></p>',
        '<p id="s1">*</p>',
        '<p onclick="alert(1)">*</p>',
        '<p xmlns="http://www.w3.org/1999/xhtml">*</p>',
        "<P>*</P>",
        '<p style="background: url(x.png)">*</p>',
        '<p style="background: URL (x.png)">*</p>',
        '<p style="background: &#117;rl(x.png)">*</p>',
        '<p style="background: \\75rl(x.png)">*</p>',
        '<p style="background: u/*x*/rl(x.png)">*</p>',
        '<p style="@import \'a.css\'">*</p>',
        "<p style=\"background: image-set('http://x/a.png')\">*</p>",
        "<p style=\"background: src('http://x/a.png')\">*</p>",
        "<p style=\"background: image('http://x/a.png')\">*</p>",
        "<p style=\"background: cross-fade(50% 'a', 'b')\">*</p>",
        '<p style="color: rgb(10, 20, 30)">*</p>',
        '<p style="content: @x">*</p>',
        "<p></p>",
        "<p>   </p>",
        "<p>\u200b</p>",
        "<br/>",
        "<p><br/></p>",
        "<span>*</span>",
        "<hr>x</hr>",
        "<p><br>x</br>*</p>",
        "<p>kapanmamış",
        "<!-- yorum --><p>*</p>",
        "<p><![CDATA[*]]></p>",
        "<?pi data?><p>*</p>",
        "<!DOCTYPE html><p>*</p>",
        "",
        "   ",
    ],
)
def test_invalid_code_rejected_with_line_and_message(bad_code: str) -> None:
    res = validate_code(bad_code)
    assert not res.ok
    assert res.xhtml is None
    assert res.errors
    err = res.errors[0]
    assert err.line >= 1
    assert err.message.strip()
    assert f"Satır {err.line}:" in err.format()


def test_multiline_code_reports_exact_error_line() -> None:
    res = validate_code('<div class="s">\n  <p id="yasak">*</p>\n</div>')
    assert not res.ok
    assert res.errors[0].line == 2


def test_valid_code_variants_and_nbsp_conversion() -> None:
    nbsp = validate_code('<p class="sahne-bosluk">&nbsp;</p>')
    assert nbsp.ok
    assert nbsp.xhtml == '<p class="sahne-bosluk">&#160;</p>'
    assert nbsp.risky_chars == ()
    assert nbsp.warning == ""

    hr = validate_code('<hr class="ayrac" style="width: 40%; margin: 1.5em auto;" />')
    assert hr.ok
    assert hr.xhtml == '<hr class="ayrac" style="width: 40%; margin: 1.5em auto;" />'
    assert hr.risky_chars == ()

    rich = validate_code(
        '<div class="ayrac"><p style="text-align: center;">'
        "<b>*</b> <i>*</i> <em>*</em> <strong>*</strong> <small>*</small> <sup>1</sup><sub>2</sub> <span>~</span>"
        "</p></div>"
    )
    assert rich.ok
    assert rich.risky_chars == ()
    assert rich.warning == ""


def test_valid_code_repeated_three_times_parses_with_expat() -> None:
    mark = SceneBreakMark("code", '<div class="ayrac"><hr style="width: 30%;" /><p class="sahne">~ ~ ~</p></div>')
    section = Section(
        title="2 — TEKRAR",
        title_lines=[[Run("2")], [Run("TEKRAR")]],
        level=2,
        blocks=[
            Block("paragraph", [Run("Bir.")]),
            Block("gap"),
            Block("paragraph", [Run("İki.")]),
            Block("scene", [Run("* * *")]),
            Block("paragraph", [Run("Üç.")]),
            Block("gap"),
            Block("paragraph", [Run("Dört.")]),
        ],
    )
    xhtml = epub_builder.section_xhtml(section, "2 — TEKRAR", scene_break_style="space", scene_break=mark)
    _parse_expat(xhtml)
    assert xhtml.count('<div class="ayrac"><hr style="width: 30%;" /><p class="sahne">~ ~ ~</p></div>') == 3


def test_text_validation_escaping_asterism_length_and_kindle_warnings() -> None:
    escaped = validate_text("< & >")
    assert escaped.ok
    assert escaped.xhtml == '<p class="sahne">&lt; &amp; &gt;</p>'
    assert escaped.risky_chars == ()

    asterism = validate_text("⁂")
    assert asterism.ok
    assert asterism.xhtml == '<p class="sahne">⁂</p>'
    assert asterism.risky_chars == ("⁂",)
    assert "Kindle" in asterism.warning

    tilde = validate_text("~ ~ ~")
    assert tilde.ok
    assert tilde.xhtml == '<p class="sahne">~ ~ ~</p>'
    assert tilde.risky_chars == ()
    assert kindle_risky_chars("~") == []

    code_visible_only = validate_code('<p class="sahne" style="letter-spacing: 0.2em;">~</p>')
    assert code_visible_only.ok
    assert code_visible_only.risky_chars == ()

    code_risky = validate_code('<p class="sahne">&#8258;</p>')
    assert code_risky.ok
    assert code_risky.risky_chars == ("⁂",)
    assert "Kindle" in code_risky.warning

    xml_cleaned = validate_text("*\x00\ue000*")
    assert xml_cleaned.ok
    assert xml_cleaned.xhtml == '<p class="sahne">**</p>'

    assert validate_text("a" * 40).ok
    too_long = validate_text("a" * 41)
    assert not too_long.ok
    assert too_long.errors[0].line == 1

    assert not validate_text("satir1\nsatir2").ok
    assert not validate_text("   ").ok
    assert not validate_text("\u200b").ok


def test_custom_text_applies_to_both_gap_and_scene() -> None:
    mark = SceneBreakMark("text", "⁂")
    xhtml = epub_builder.section_xhtml(
        _gap_and_scene_section(),
        "1 — DENEME",
        scene_break_style="space",
        scene_break=mark,
    )
    _parse_expat(xhtml)
    assert xhtml.count('<p class="sahne">⁂</p>') == 2
    assert "sahne-bosluk" not in xhtml


def test_project_save_load_legacy_and_corrupt_scene_break(tmp_path: Path) -> None:
    pdf = tmp_path / "kitap.pdf"
    doc = pymupdf.open()
    doc.new_page().insert_text((50, 50), "Merhaba")
    doc.save(pdf)
    doc.close()

    proj_file = tmp_path / "kitap.epubproje.json"

    # Without scene_break: key is omitted from JSON and schema_version stays 3
    proj = project_store.new_project(pdf, title="Deneme")
    project_store.save(proj, proj_file)
    raw = json.loads(proj_file.read_text(encoding="utf-8"))
    assert raw["schema_version"] == 3
    assert "scene_break" not in raw["settings"]
    assert project_store.load(proj_file).project.settings.scene_break is None

    # Round-trip text and code
    for mark in (SceneBreakMark("text", "~ * ~"), SceneBreakMark("code", '<hr class="s" />')):
        proj.settings.scene_break = mark
        project_store.save(proj, proj_file)
        saved = json.loads(proj_file.read_text(encoding="utf-8"))
        assert saved["schema_version"] == 3
        assert saved["settings"]["scene_break"] == {"kind": mark.kind, "value": mark.value}
        loaded = project_store.load(proj_file).project
        assert loaded.settings.scene_break == mark

    # Corrupt / unexpected values in JSON are ignored and project still opens
    for bad in ("bozuk", 123, [], None, {"kind": "html", "value": "<p>*</p>"}, {"kind": "text", "value": 5}, {"kind": "code"}):
        raw["settings"]["scene_break"] = bad
        proj_file.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        loaded = project_store.load(proj_file).project
        assert loaded.settings.scene_break is None
        assert ProjectSettings.from_dict(raw["settings"]).scene_break is None


def test_invalid_code_in_project_falls_back_to_asterisks_on_export(
    tmp_path: Path,
    small_wordlist: WordList,
) -> None:
    pdf = tmp_path / "kitap.pdf"
    pdf_doc = pymupdf.open()
    pdf_doc.new_page().insert_text((50, 50), "Deneme")
    pdf_doc.save(pdf)
    pdf_doc.close()

    lines = [
        Line.from_words([Word("Birinci", BBox(100, 100, 300, 130)), Word("paragraf.", BBox(310, 100, 500, 130))]),
        Line.from_words([Word("* * *", BBox(400, 200, 500, 230))], role=LineRole.SCENE_BREAK),
        Line.from_words([Word("İkinci", BBox(100, 300, 300, 330)), Word("paragraf.", BBox(310, 300, 500, 330))]),
    ]
    page = Page(number=1, pdf_index=0, width=1000, height=1500, lines=lines, status=PageStatus.PROCESSED)
    page.assign_ids()
    proj = project_store.new_project(pdf, title="Deneme")
    proj.pages = [page]
    proj.settings.include_front_matter = True
    proj.settings.scene_break = SceneBreakMark("code", "<script>alert(1)</script>")

    proj_file = tmp_path / "kitap.epubproje.json"
    out_epub = tmp_path / "kitap.epub"
    converter.export_epub(proj, proj_file, out_epub, cover_page=None, wordlist=small_wordlist, reanalyze=False)

    with zipfile.ZipFile(out_epub) as archive:
        chapter = archive.read("OEBPS/bolum_001.xhtml").decode("utf-8")
    _parse_expat(chapter)
    assert FALLBACK_XHTML in chapter
    assert "<script>" not in chapter


def test_preview_html_uses_custom_scene_break() -> None:
    section = _gap_and_scene_section()
    mark = SceneBreakMark("text", "~ ✦ ~")
    html = epub_builder.preview_html(section, EpubTemplate(), Metadata(title="T"), "", "space", mark)
    assert html.count('<p class="sahne">~ ✦ ~</p>') == 2
    assert validate_scene_break(mark).ok


def test_template_screen_preview_uses_custom_scene_break() -> None:
    from types import SimpleNamespace
    from epubarchiver.web.template import TemplateScreen

    project = Project(pdf_path="k.pdf", pdf_sha256="h", metadata=Metadata(title="Deneme"))
    project.settings.scene_break_style = "space"
    project.settings.scene_break = SceneBreakMark("text", "~ ✦ ~")
    shell = SimpleNamespace(settings=SimpleNamespace(default_epub_template={}), refresh=lambda: None)
    screen = TemplateScreen(shell, project, check=SimpleNamespace())
    screen.open()
    preview = screen.state()["preview"]
    assert '<p class="sahne">~ ✦ ~</p>' in preview


@pytest.mark.parametrize(
    ("code", "expected_line", "expected_fragment"),
    [
        ("<p>a", 1, "<p> etiketi kapatılmamış"),
        ("<p>\na\nb", 1, "<p> etiketi kapatılmamış"),
        ("<div>\n<p>a</p>\n", 1, "<div> etiketi kapatılmamış"),
        ("</body><body>", 1, "Açılan ve kapanan etiketler uyuşmuyor"),
        ("<p>a & b</p>", 1, "Geçersiz karakter veya etiket biçimi"),
        ("<p>&copy;</p>", 1, "Tanımsız XML varlığı"),
        ('<p class="a" class="b">*</p>', 1, "Aynı nitelik"),
        ("</__sb_root__><__sb_root__>", 1, "kök etiket dışında içerik"),
        ('<?xml version="1.0"?><p>*</p>', 1, "XML bildirimi burada kullanılamaz"),
        ("<!DOCTYPE html><p>*</p>", 1, "Geçersiz karakter veya etiket biçimi"),
        ("<p>*<br>*</p>", 1, "<br/> yazın"),
        ("<p>*<br></p>", 1, "<br/> yazın"),
        ("<hr>", 1, "<hr/> yazın"),
        ("<div><hr><p>*</p></div>", 1, "<hr/> yazın"),
    ],
)
def test_turkish_expat_syntax_messages_and_lines(
    code: str,
    expected_line: int,
    expected_fragment: str,
) -> None:
    res = validate_code(code)
    assert not res.ok
    err = res.errors[0]
    assert err.line == expected_line
    assert expected_fragment in err.message
    for english in ("mismatched", "undefined entity", "duplicate attribute", "syntax error", "not well-formed"):
        assert english not in err.message.lower()


def test_style_paren_message_suggests_hex_and_allows_hex_color() -> None:
    bad = validate_code("<p style=\"background: image-set('http://ornek/a.png')\">*</p>")
    assert not bad.ok
    assert "#884422" in bad.errors[0].message

    good = validate_code('<p style="color: #884422; margin: 1.5em 0; text-align: center;">* * *</p>')
    assert good.ok


@pytest.mark.parametrize(
    "invisible",
    [
        "\u2800",
        "\u3164",
        "\u115f",
        "\u1160",
        "\uffa0",
        "\u034f",
        "\u202e",
        "\u2066",
        "\ufe0f",
        "\U000e0041",
    ],
)
def test_invisible_and_blank_glyphs_rejected_alone_in_text_and_code(invisible: str) -> None:
    text_res = validate_text(invisible)
    assert not text_res.ok
    assert "görünür karakter" in text_res.errors[0].message

    code_res = validate_code(f"<p>{invisible}</p>")
    assert not code_res.ok
    assert "görünür içerik yok" in code_res.errors[0].message


def test_code_length_limit_2000_chars() -> None:
    exact = "<p>" + ("a" * 1993) + "</p>"
    assert len(exact) == 2000
    assert validate_code(exact).ok

    over = "<p>" + ("a" * 1994) + "</p>"
    assert len(over) == 2001
    res = validate_code(over)
    assert not res.ok
    assert res.errors[0].line == 1
    assert "2000" in res.errors[0].message

    huge = "<p>" + ("a" * 1_000_000) + "</p>"
    assert not validate_code(huge).ok
    assert scene_separator_xhtml("asterisks", SceneBreakMark("code", huge), explicit_symbol=False) == FALLBACK_XHTML


def test_standalone_surrogate_does_not_crash_validation_or_project_io(
    tmp_path: Path,
    small_wordlist: WordList,
) -> None:
    for val in ("\ud800", "*\ud800*", "<p>\ud800</p>", "<p>\n\ud800\n</p>"):
        t_res = validate_text(val)
        assert not t_res.ok
        assert "Unicode" in t_res.errors[0].message

        c_res = validate_code(val)
        assert not c_res.ok
        assert "Unicode" in c_res.errors[0].message

    assert validate_code("<p>\n\ud800\n</p>").errors[0].line == 2

    assert SceneBreakMark.from_dict({"kind": "text", "value": "\ud800"}) is None
    assert SceneBreakMark.from_dict({"kind": "code", "value": "<p>\ud800</p>"}) is None

    pdf = tmp_path / "surrogate.pdf"
    pdf_doc = pymupdf.open()
    pdf_doc.new_page().insert_text((50, 50), "Deneme")
    pdf_doc.save(pdf)
    pdf_doc.close()

    lines = [
        Line.from_words([Word("Birinci", BBox(100, 100, 300, 130)), Word("paragraf.", BBox(310, 100, 500, 130))]),
        Line.from_words([Word("* * *", BBox(400, 200, 500, 230))], role=LineRole.SCENE_BREAK),
        Line.from_words([Word("İkinci", BBox(100, 300, 300, 330)), Word("paragraf.", BBox(310, 300, 500, 330))]),
    ]
    page = Page(number=1, pdf_index=0, width=1000, height=1500, lines=lines, status=PageStatus.PROCESSED)
    page.assign_ids()
    proj = project_store.new_project(pdf, title="Deneme")
    proj.pages = [page]
    proj.settings.include_front_matter = True
    proj.settings.scene_break_style = "asterism"

    proj_file = tmp_path / "surrogate.epubproje.json"
    project_store.save(proj, proj_file)

    raw_text = proj_file.read_text(encoding="utf-8")
    data = json.loads(raw_text)
    data["settings"]["scene_break"] = {"kind": "text", "value": "PLACEHOLDER"}
    proj_file.write_text(
        json.dumps(data, ensure_ascii=False).replace('"PLACEHOLDER"', '"\\ud800"'),
        encoding="utf-8",
    )

    loaded = project_store.load(proj_file).project
    assert loaded.settings.scene_break is None

    project_store.save(loaded, proj_file)
    out_epub = tmp_path / "surrogate.epub"
    converter.export_epub(loaded, proj_file, out_epub, cover_page=None, wordlist=small_wordlist, reanalyze=False)
    with zipfile.ZipFile(out_epub) as archive:
        chapter = archive.read("OEBPS/bolum_001.xhtml").decode("utf-8")
    _parse_expat(chapter)
    assert '<p class="sahne">⁂</p>' in chapter


