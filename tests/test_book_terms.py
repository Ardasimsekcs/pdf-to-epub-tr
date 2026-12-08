from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from epubarchiver import project_store
from epubarchiver.models import Project
from epubarchiver.ocr.postprocess import (
    TermEntry,
    TermSet,
    effective_terms_for_project,
    find_proper_noun_entries,
    looks_like_proper_noun,
    merge_term_sets,
)


def test_merge_term_sets_book_overrides_global_on_conflict(tmp_path: Path) -> None:
    global_terms = TermSet(
        entries=[
            TermEntry("Roque", ["Rogue"]),
            TermEntry("şimdi", ["simdi"]),
        ],
        fuzzy=True,
    )
    book_terms = TermSet(
        entries=[
            TermEntry("Rogu", ["Rogue"]),  # conflicts with global "Rogue -> Roque"
            TermEntry("Kaz", ["Káz"]),
        ],
        fuzzy=True,
    )

    merged = merge_term_sets(book_terms, global_terms)
    dictionary = merged.dictionary()

    # Conflict: book dictionary wins
    assert dictionary.lookup("Rogue") == "Rogu"
    # Non-conflicting entries from both layers apply
    assert dictionary.lookup("Káz") == "Kaz"
    assert dictionary.lookup("simdi") == "şimdi"

    global_file = tmp_path / "terim_sozlugu.json"
    global_terms.save(global_file)
    eff = effective_terms_for_project(book_terms.to_data(), global_file)
    assert eff.lookup("Rogue") == "Rogu"
    assert eff.lookup("simdi") == "şimdi"


def test_project_schema_v2_migrates_to_v3_and_roundtrips_book_terms(tmp_path: Path) -> None:
    v2_payload = {
        "schema_version": 2,
        "pdf_path": "kitap.pdf",
        "pdf_sha256": "abc123",
        "metadata": {"title": "Eski Proje", "author": "", "language": "tr", "uuid": "u-1", "cover": None},
        "settings": {},
        "pages": [],
        "chapters": [],
        "character_names": ["Darrow"],
    }
    proj = project_store.project_from_dict(v2_payload)
    assert proj.book_terms == {}
    assert proj.character_names == ["Darrow"]

    book_set = TermSet(entries=[TermEntry("Roque", ["Rogue"])])
    proj.book_terms = book_set.to_data()
    save_path = tmp_path / "proje.epubproje.json"
    project_store.save(proj, save_path)

    raw = json.loads(save_path.read_text(encoding="utf-8"))
    assert raw["schema_version"] == project_store.SCHEMA_VERSION == 3
    reloaded = project_store.load(save_path, verify_hash=False).project
    loaded_book = TermSet.from_project_data(reloaded.book_terms)
    assert loaded_book.dictionary().lookup("Rogue") == "Roque"


def test_proper_noun_detection_for_global_to_book_migration() -> None:
    assert looks_like_proper_noun("Roque") is True
    assert looks_like_proper_noun("İnej") is True
    assert looks_like_proper_noun("şimdi") is False
    assert looks_like_proper_noun("değil") is False

    global_terms = TermSet(
        entries=[
            TermEntry("Roque", ["Rogue"]),
            TermEntry("Darrow", ["Darroıv"]),
            TermEntry("şimdi", ["simdi"]),
        ]
    )
    found = find_proper_noun_entries(global_terms)
    assert [e.right for e in found] == ["Roque", "Darrow"]


def test_terms_dialog_two_tabs_move_and_proper_noun_migration() -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PyQt6.QtWidgets")
    from PyQt6.QtWidgets import QApplication

    from epubarchiver.ui.terms_dialog import TermsDialog

    app = QApplication.instance() or QApplication([])
    assert app is not None

    global_terms = TermSet(
        entries=[
            TermEntry("Roque", ["Rogue"]),
            TermEntry("şimdi", ["simdi"]),
        ]
    )
    book_terms = TermSet(entries=[TermEntry("Wylan", ["Wylam"])])

    dlg = TermsDialog(global_terms, wrong="Ouinn", book_terms=book_terms)
    assert dlg.tabs.count() == 2
    assert dlg.tabs.tabText(0) == "Bu kitap"
    assert dlg.tabs.tabText(1) == "Tüm kitaplar"
    # Quick-add defaults to "Bu kitap" tab and unchecked global checkbox
    assert dlg.tabs.currentIndex() == 0
    assert dlg.add_to_global_check.isChecked() is False

    # Migration banner offers moving proper nouns ("Roque") from global to book
    assert not dlg.migrate_bar.isHidden()
    assert "Roque" in dlg.migrate_label.text()
    moved = dlg.migrate_proper_nouns_to_book()
    assert moved == 1
    assert dlg.migrate_bar.isHidden()
    assert [e.right for e in dlg.global_terms().entries] == ["şimdi"]
    assert "Roque" in [e.right for e in dlg.book_terms().entries]

    # Moving a selected row from book tab to global tab
    assert dlg.book_tab is not None
    dlg.book_tab.table.selectRow(0)  # Wylan
    assert dlg.move_book_to_global() == 1
    assert "Wylan" in [e.right for e in dlg.global_terms().entries]
    dlg.close()


def test_main_window_suggestion_defaults_to_book_terms(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PyQt6.QtWidgets")
    from PyQt6.QtCore import QSettings
    from PyQt6.QtWidgets import QApplication

    from epubarchiver.ui import main_window as mw_mod
    from epubarchiver.ui.main_window import MainWindow
    from epubarchiver.ui.settings import AppSettings

    app = QApplication.instance() or QApplication([])
    assert app is not None

    log_file = tmp_path / "duzeltmeler.jsonl"
    dismissed_file = tmp_path / "reddedilen.json"
    user_terms = tmp_path / "terim_sozlugu.json"
    monkeypatch.setattr(mw_mod, "corrections_log_path", lambda: log_file)
    monkeypatch.setattr(mw_mod, "dismissed_suggestions_path", lambda: dismissed_file)
    monkeypatch.setattr(mw_mod, "user_terms_path", lambda: user_terms)
    monkeypatch.setattr(mw_mod, "active_terms_path", lambda: user_terms)

    window = MainWindow(AppSettings(QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)))
    window.project = Project(pdf_path="kitap.pdf", pdf_sha256="x", pages=[])
    window.project.metadata.title = "Test Kitabı"

    window._record_manual_corrections([("Rogue’un", "Roque’un", 1, "p0001-l001-w001")])
    window._record_manual_corrections([("Rogue’a", "Roque’a", 1, "p0001-l002-w001")])
    window._record_manual_corrections([("Rogue", "Roque", 2, "p0002-l001-w001")])

    assert not window.suggestion_bar.isHidden()
    assert window.suggestion_global_check.isChecked() is False

    # Accepting without checking "Tüm kitaplarda geçerli" writes to project.book_terms only
    window._accept_term_suggestion()
    assert not user_terms.exists()
    book_set = TermSet.from_project_data(window.project.book_terms)
    assert book_set.dictionary().lookup("Rogue") == "Roque"

    window.dirty = False
    window.close()


def test_bundled_resources_contain_no_book_specific_terms() -> None:
    root = Path(__file__).resolve().parent.parent
    bundled = (root / "resources" / "terim_sozlugu.json").read_text(encoding="utf-8")
    lower = bundled.lower()
    for forbidden in ("darrow", "roque", "quinn", "pierce", "brown", "sevro", "cassius"):
        assert forbidden not in lower, f"Paketlenen kaynakta kitaba özgü terim bulundu: {forbidden}"


def test_migrate_user_terms_removes_exact_legacy_and_keeps_modified(tmp_path: Path) -> None:
    from epubarchiver.ocr.postprocess import migrate_user_terms

    user_file = tmp_path / "terim_sozlugu.json"
    payload = {
        "surum": 1,
        "otomatik_benzer": True,
        "terimler": [
            {"dogru": "Darrow", "yanlis": ["Darroıv", "Darrovv"]},
            {"dogru": "Roque", "yanlis": ["Rogue"]},
            {"dogru": "Quinn", "yanlis": ["Ouinn", "Guinn", "Qvinn"]},
            {"dogru": "İsmail", "yanlis": ["Ismail"]},
        ],
    }
    user_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    removed = migrate_user_terms(user_file)
    assert removed == 2

    migrated = json.loads(user_file.read_text(encoding="utf-8"))
    assert migrated["surum"] == 2
    by_right = {item["dogru"]: item["yanlis"] for item in migrated["terimler"]}
    assert "Darrow" not in by_right
    assert "Roque" not in by_right
    assert by_right["Quinn"] == ["Ouinn", "Guinn", "Qvinn"]
    assert by_right["İsmail"] == ["Ismail"]

    # Idempotent on second run
    assert migrate_user_terms(user_file) == 0
