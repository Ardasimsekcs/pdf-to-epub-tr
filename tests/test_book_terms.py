from __future__ import annotations

import json
from pathlib import Path


from epubarchiver import project_store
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
