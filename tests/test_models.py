from __future__ import annotations

from epubarchiver.models import (
    BBox,
    Chapter,
    Line,
    LineRole,
    Metadata,
    Page,
    PageHalf,
    ParaStart,
    ProjectSettings,
    Source,
    Style,
    StyleStatus,
    Word,
)
from tests.conftest import make_page


def test_bbox_geometry() -> None:
    a = BBox(10, 20, 30, 60)
    b = BBox(25, 10, 50, 40)
    assert a.width == 20 and a.height == 40
    assert a.union(b) == BBox(10, 10, 50, 60)
    assert a.intersects(b)
    assert not a.intersects(BBox(31, 0, 40, 10))
    assert a.scaled(2) == BBox(20, 40, 60, 120)
    assert a.shifted(5, -5) == BBox(15, 15, 35, 55)
    assert BBox.from_list(a.to_list()) == a
    assert BBox(0, 0, 100, 100).contains_center_of(a)


def test_ids_are_stable_and_hierarchical() -> None:
    page = make_page(["Bir adam geldi", "ve gitti"], number=12)
    assert page.lines[0].id == "p0012-l001"
    assert page.lines[0].words[2].id == "p0012-l001-w003"
    assert page.lines[1].words[1].id == "p0012-l002-w002"
    assert page.word_by_id("p0012-l002-w001").text == "ve"
    assert page.word_by_id("p0012-l009-w001") is None


def test_line_from_words_sets_bbox_and_height() -> None:
    line = Line.from_words([Word("a", BBox(0, 10, 10, 50)), Word("b", BBox(20, 5, 40, 45))])
    assert line.bbox == BBox(0, 5, 40, 50)
    assert line.height == 45
    assert line.plain_text() == "a b"


def test_page_round_trip_keeps_every_field() -> None:
    word = Word(
        "İstanbul’a",
        BBox(1, 2, 3, 4),
        conf=87.456,
        style=Style.ITALIC,
        style_status=StyleStatus.PENDING,
        source=Source.TEXTLAYER,
        id="p0001-l001-w001",
    )
    line = Line([word], BBox(1, 2, 3, 4), height=50, para_start=ParaStart.FORCED_ON, role=LineRole.CHAPTER_TITLE, id="p0001-l001")
    page = Page(number=1, pdf_index=4, width=1000, height=1600, half=PageHalf.RIGHT, lines=[line], roi=BBox(5, 5, 900, 1500), deskew_angle=0.4)
    restored = Page.from_dict(page.to_dict())
    assert restored.to_dict() == page.to_dict()
    assert restored.lines[0].words[0].style is Style.ITALIC
    assert restored.half is PageHalf.RIGHT
    assert restored.lines[0].height == 50


def test_metadata_settings_chapter_round_trip() -> None:
    meta = Metadata(title="Kızıl Yükseliş", author="Pierce Brown")
    assert Metadata.from_dict(meta.to_dict()) == meta
    assert meta.language == "tr" and len(meta.uuid) == 36
    settings = ProjectSettings(ocr_options={"psm": 4}, split_spreads=False, ocr_scans_with_text_layer=False)
    assert ProjectSettings.from_dict(settings.to_dict()) == settings
    assert ProjectSettings.from_dict({}) == ProjectSettings()
    chapter = Chapter("BİRİNCİ BÖLÜM", "p0003-l001")
    assert Chapter.from_dict(chapter.to_dict()) == chapter


def test_line_mean_conf_empty() -> None:
    line = Line([], BBox(0, 0, 1, 1))
    assert line.mean_conf == 0.0
