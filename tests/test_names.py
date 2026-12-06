from __future__ import annotations

import os
from pathlib import Path

import pytest

from epubarchiver.models import Chapter, LineRole, PageStatus, Project, Source, SourceKind
from epubarchiver.names import (
    DEFAULT_SUSPICIOUS_CONF,
    clean_character_names,
    correct_project_names,
    extract_character_names,
    find_dramatis_personae_pages,
    is_dramatis_personae_heading,
    match_character_name,
)
from epubarchiver.turkish import WordList
from tests.conftest import make_page


def _make_project(pages, chapters=None, character_names=None) -> Project:
    return Project(
        pdf_path="kitap.pdf",
        pdf_sha256="abc123",
        pages=pages,
        chapters=chapters or [],
        character_names=character_names or [],
    )


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("DRAMATIS PERSONAE", True),
        ("‘DRAMATIS PERFONA", True),
        ("DRAMATIS PERSON At", True),
        ("DRAMATIS PERSONAEFE", True),
        ("KARAKTERLER", True),
        ("KİŞİLER", True),
        ("Karakter Listesi", True),
        ("BİRİNCİ BÖLÜM", False),
        ("Bu bir normal cümledir.", False),
    ],
)
def test_is_dramatis_personae_heading(text: str, expected: bool) -> None:
    assert is_dramatis_personae_heading(text) is expected


def test_extract_dramatis_personae_all_caps_and_multiline(small_wordlist: WordList) -> None:
    cover = make_page(["ALTIN OĞUL", "Pierce Brown"], number=1)
    dp1 = make_page(
        [
            "‘DRAMATIS PERFONA",
            "Augustus Hanesi",
            "NERO AU AUGUSTUS Mars’ın BaşValisi, Virginia ve Adrius’un babası",
            "VIRGINIA AU AUGUSTUS/KISRAK Nero’nun kızı, Adrius’un ikiz",
            "kız kardeşi",
            "ROQUE AU FABII Augustus Hanesi’nin Süvarisi",
            "KAVAX AU TELEMANUS Telemanus Hanesi’nin lideri",
        ],
        number=2,
    )
    dp2 = make_page(
        [
            "CASSİUS AU BELLONA Bellona Hanesi’nin vârisi",
            "SEVRO AU BARCA/GOBLIN Uluyanların lideri",
            "VICTRA AU JULII Augustus Hanesi’nin Süvarisi",
        ],
        number=3,
    )
    prose = make_page(
        [
            "B",
            "ir zamanlar adamın biri gökyüzünden inmişti.",
            "“Merhaba,” dedi Darrow.",
        ],
        number=4,
    )
    prose.lines[0].role = LineRole.DROPCAP
    chap1 = make_page(["1. KISIM", "Savaş başladı."], number=5)
    project = _make_project(
        [cover, dp1, dp2, prose, chap1],
        chapters=[Chapter("1. KISIM", "p0005-l001")],
    )

    dp_pages = find_dramatis_personae_pages(project)
    assert [p.number for p in dp_pages] == [2, 3]

    names = extract_character_names(project, small_wordlist)
    assert project.character_names == names
    for expected in ("Nero", "Augustus", "Virginia", "Roque", "Fabii", "Kavax", "Telemanus", "Cassius", "Bellona", "Sevro", "Barca", "Victra", "Julii"):
        assert expected in names
    assert "Darrow" not in names  # prose page 4 was not included in DP


def test_extract_dramatis_personae_separators_and_no_dp(small_wordlist: WordList) -> None:
    dp = make_page(
        [
            "KARAKTERLER",
            "Raskolnikov — Eski hukuk öğrencisi",
            "Sonya Marmeladova: Genç kız",
            "Razumihin, Raskolnikov’un arkadaşı",
        ],
        number=1,
    )
    chap1 = make_page(["BÖLÜM 1", "Temmuz başlarında sıcak bir akşamüstü."], number=2)
    project = _make_project([dp, chap1], chapters=[Chapter("BÖLÜM 1", "p0002-l001")])

    names = extract_character_names(project, small_wordlist)
    assert {"Raskolnikov", "Sonya", "Marmeladova", "Razumihin"}.issubset(set(names))

    # Book without Dramatis Personae returns empty list
    no_dp = _make_project([make_page(["Önsöz", "Bu kitap bir romandır."], number=1), chap1], chapters=[Chapter("BÖLÜM 1", "p0002-l001")])
    assert extract_character_names(no_dp, small_wordlist) == []


def test_extract_reconciles_small_caps_and_dominant_ocr_variant(small_wordlist: WordList) -> None:
    dp = make_page(
        [
            "DRAMATIS PERSONAE",
            "KAMUS AU BELLONA Bellona Hanesi’nin Süvarisi",
            "Cassrus Av BELLONA Eski Sabah Şövalyesi",
            "VıcTRA Av BARCA Sevro’nun karısı",
        ],
        number=1,
    )
    # Build 16 body pages where Karnus appears frequently and Kamus only once
    body_pages = []
    for n in range(2, 18):
        lines = ["Karnus ve Cassius ile Victra geldi."]
        if n == 2:
            lines.append("Kamus bir kez yanlış okundu.")
        body_pages.append(make_page(lines, number=n))
    project = _make_project([dp, *body_pages], chapters=[Chapter("BÖLÜM 1", "p0002-l001")])

    names = extract_character_names(project, small_wordlist)
    assert "Karnus" in names and "Kamus" not in names
    assert "Cassius" in names and "Cassrus" not in names
    assert "Victra" in names


def test_match_character_name_ocr_priority_and_ambiguity() -> None:
    # Known OCR confusion q/g beats general Levenshtein-1
    assert match_character_name("Rogue", ["Roque", "Rogne"]) == ("Roque", True)
    # Known OCR confusion rn/m beats general Levenshtein-1
    assert match_character_name("Kamus", ["Karnus", "Kamul"]) == ("Karnus", True)
    # Known OCR confusion m/n beats general Levenshtein-1
    assert match_character_name("Lorm", ["Lorn", "Lork"]) == ("Lorn", True)
    # Known OCR confusions 1/l, i/l, o/0, c/ç, s/ş, u/ü
    assert match_character_name("Apo1lonius", ["Apollonius"]) == ("Apollonius", True)
    assert match_character_name("Iysander", ["Lysander"]) == ("Lysander", True)
    assert match_character_name("Sevr0", ["Sevro"]) == ("Sevro", True)
    assert match_character_name("Cakal", ["Çakal"]) == ("Çakal", True)
    assert match_character_name("Dansci", ["Dansçı"]) is None  # distance 2
    assert match_character_name("Danşçı", ["Dansçı"]) == ("Dansçı", True)
    assert match_character_name("Kuller", ["Küller"]) == ("Küller", True)
    # General Levenshtein-1 works when unique
    assert match_character_name("Darow", ["Darrow"]) == ("Darrow", False)
    # Ambiguous equal-priority candidates -> None (leave untouched)
    assert match_character_name("Karyn", ["Karon", "Karan"]) is None
    assert match_character_name("B1lin", ["Bilin", "Bllin"]) is None
    # Exact match -> None
    assert match_character_name("Darrow", ["Darrow"]) is None
    # Glued single-letter Turkish suffix -> do not truncate
    assert match_character_name("Darrowu", ["Darrow"]) is None


def test_correct_project_names_rules_suffixes_wordlist_manual_and_conf(small_wordlist: WordList) -> None:
    wl = WordList({**{"adam": 100_000, "bir": 6_000_000, "kalem": 5_000, "karon": 100, "dedi": 90_000}})
    page = make_page(
        [
            "“Aguarii’yi ve Rogue'un sözünü,” dedi Rhonma.",
            "Karon geldi, aguarii gitti, DAROW’UN sesi duyuldu.",
            "Harnassus’a ve Hamassus’un emriyle Darrow-",
            "Bilinmeyen manuel kelime: Aguarii",
        ],
        number=1,
    )
    page.status = PageStatus.PROCESSED
    # Mark last word as MANUAL so it must not be touched
    page.lines[3].words[-1].source = Source.MANUAL
    # Lower one word's conf below 50 to ensure min() preserves lower conf
    page.lines[0].words[0].conf = 35.0
    # Add a header line that must be skipped
    header_page = make_page(["AGUARİİ", "Rhonma"], number=2)
    header_page.status = PageStatus.PROCESSED
    header_page.lines[0].role = LineRole.HEADER
    # Add a digital page that must be skipped
    digital_page = make_page(["Aguarii geldi."], number=3)
    digital_page.status = PageStatus.PROCESSED
    digital_page.source_kind = SourceKind.DIGITAL

    project = _make_project(
        [page, header_page, digital_page],
        character_names=["Aquarii", "Roque", "Rhonna", "Karan", "Darrow", "Harnassus"],
    )

    report = correct_project_names(project, wl, suspicious_conf=50.0)

    # Line 0: Aguarii’yi -> Aquarii’yi (conf stays 35.0), Rogue'un -> Roque’un (conf -> 50.0), Rhonma. -> Rhonna. (conf -> 50.0)
    assert page.lines[0].words[0].text == "“Aquarii’yi"
    assert page.lines[0].words[0].conf == 35.0
    assert page.lines[0].words[2].text == "Roque’un"
    assert page.lines[0].words[2].conf == DEFAULT_SUSPICIOUS_CONF
    assert page.lines[0].words[5].text == "Rhonna."
    assert page.lines[0].words[5].conf == DEFAULT_SUSPICIOUS_CONF

    # Line 1: Karon is in wordlist -> untouched; aguarii is lowercase -> untouched; DAROW’UN -> DARROW’UN
    assert page.lines[1].words[0].text == "Karon"
    assert page.lines[1].words[2].text == "aguarii"
    assert page.lines[1].words[4].text == "DARROW’UN"
    assert page.lines[1].words[4].conf == DEFAULT_SUSPICIOUS_CONF

    # Line 2: Harnassus’a exact -> untouched; Hamassus’un -> Harnassus’un (rn/m); Darrow- hyphenated -> untouched
    assert page.lines[2].words[0].text == "Harnassus’a"
    assert page.lines[2].words[0].conf == 95.0
    assert page.lines[2].words[2].text == "Harnassus’un"
    assert page.lines[2].words[2].conf == DEFAULT_SUSPICIOUS_CONF
    assert page.lines[2].words[4].text == "Darrow-"

    # Line 3: MANUAL word untouched
    assert page.lines[3].words[-1].text == "Aguarii"
    assert page.lines[3].words[-1].conf == 95.0

    # Page 2: header skipped, body word Rhonma -> Rhonna
    assert header_page.lines[0].words[0].text == "AGUARİİ"
    assert header_page.lines[1].words[0].text == "Rhonna"

    # Page 3: DIGITAL skipped
    assert digital_page.lines[0].words[0].text == "Aguarii"

    assert report.total_corrected == 6
    assert report.pages_touched == 2


def test_clean_character_names_deduplicates_turkish_casefold() -> None:
    assert clean_character_names(["  İkarus ", "ikarus", "", "Roque", "O'Faran", "O’Faran"]) == [
        "İkarus",
        "Roque",
        "O’Faran",
    ]


def test_names_dialog_crud_search_and_extract() -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PyQt6.QtWidgets")
    from PyQt6.QtWidgets import QApplication

    from epubarchiver.ui.names_dialog import NamesDialog

    app = QApplication.instance() or QApplication([])
    assert app is not None

    dialog = NamesDialog(["Roque", "İkarus"], extractor=lambda: ["Roque", "Aquarii", "Sevro"])
    assert dialog.names() == ["Roque", "İkarus"]

    # Turkish casefold search
    dialog.search.setText("İKAR")
    assert dialog.list_widget.item(0).isHidden()
    assert not dialog.list_widget.item(1).isHidden()
    dialog.search.clear()

    # Add & edit
    item = dialog.add_name("Cassius")
    assert item.text() == "Cassius"
    item.setText("Cassius")
    assert dialog.names() == ["Roque", "İkarus", "Cassius"]

    # Auto-extract merges without duplicates
    added = dialog.extract_from_front_matter()
    assert added == 2
    assert dialog.names() == ["Roque", "İkarus", "Cassius", "Aquarii", "Sevro"]

    # Remove selected
    dialog.list_widget.setCurrentRow(1)
    dialog.list_widget.item(1).setSelected(True)
    dialog.remove_selected()
    assert "İkarus" not in dialog.names()


def test_main_window_character_names_menu_applies_and_marks_dirty(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PyQt6.QtWidgets")
    import pymupdf
    from PyQt6.QtCore import QSettings
    from PyQt6.QtWidgets import QApplication, QDialog

    from epubarchiver.ocr.postprocess import TermDictionary
    from epubarchiver.ui import main_window, names_dialog, workers
    from epubarchiver.ui.main_window import MainWindow
    from epubarchiver.ui.settings import AppSettings

    app = QApplication.instance() or QApplication([])
    assert app is not None

    pdf = tmp_path / "roman.pdf"
    doc = pymupdf.open()
    doc.new_page().insert_text((50, 50), "Deneme")
    doc.save(pdf)
    doc.close()

    monkeypatch.setattr(workers, "_resources", (WordList({"dedi": 1000}), TermDictionary()))
    window = MainWindow(AppSettings(QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)))
    assert window.open_pdf(pdf)
    assert window.act_names.isEnabled()

    page = make_page(["Aguarii’yi gördü."], number=1)
    page.status = PageStatus.PROCESSED
    window.project.upsert_page(page)
    window.dirty = False

    def accept_dialog(dialog: names_dialog.NamesDialog) -> QDialog.DialogCode:
        dialog.add_name("Aquarii")
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(names_dialog.NamesDialog, "exec", accept_dialog)
    window.edit_character_names()
    assert window._wait_until_idle(5000)
    app.processEvents()

    assert window.project.character_names == ["Aquarii"]
    assert window.project.page_by_number(1).lines[0].words[0].text == "Aquarii’yi"
    assert window.project.page_by_number(1).lines[0].words[0].conf <= 50.0
    assert window.dirty
    assert "1 kelime düzeltildi" in window.statusBar().currentMessage()
    window.dirty = False
    window.close()
