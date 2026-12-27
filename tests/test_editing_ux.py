from __future__ import annotations

from pathlib import Path

import pytest

from conftest import make_page
from epubarchiver.book_edits import copy_roi_command, same_half_pages
from epubarchiver.models import BBox, LineRole, Page, PageStatus, ParaStart, Project, Source
from epubarchiver.pipeline import PageRef
from epubarchiver.names import SafeWordFilter
from epubarchiver.search import (
    suspicious_words,
    collect_replacements,
    find_word_matches,
    replace_in_text,
    word_matches,
)
from epubarchiver.undo_commands import (
    EditWordCommand,
    ReplaceAllCommand,
    SetLineRoleCommand,
    SetParaStartCommand,
    SetReviewedCommand,
    SetRoiCommand,
    UndoStack,
    WordChange,
)


def _processed_page(texts: list[str], number: int, status: PageStatus = PageStatus.PROCESSED) -> Page:
    page = make_page(texts, number=number)
    page.status = status
    return page


def _make_project(pages: list[Page], pdf_path: Path) -> Project:
    return Project(pdf_path=str(pdf_path), pdf_sha256="deadbeef", pages=pages)


def test_undo_commands_unit(tmp_path: Path) -> None:
    p1 = _processed_page(["İstanbul’un ışığı", "Rogue dedi"], number=1)
    p2 = _processed_page(["Rogue’un kılıcı", "İkinci satır"], number=2)
    p1.lines[0].words[0].source = Source.TEXTLAYER
    p1.lines[1].words[0].source = Source.OCR
    p2.lines[0].words[0].source = Source.OCR
    project = _make_project([p1, p2], tmp_path / "kitap.pdf")
    stack = UndoStack()
    notified: list[set[int]] = []

    # 1. EditWordCommand (including NFC normalization and source restore)
    w0 = p1.lines[0].words[0]
    stack.push(EditWordCommand(project, 1, w0.id, "I\u0307zmir’in", on_change=notified.append))
    assert w0.text == "İzmir’in" and w0.source is Source.MANUAL
    assert notified[-1] == {1}
    stack.undo()
    assert w0.text == "İstanbul’un" and w0.source is Source.TEXTLAYER
    stack.redo()
    assert w0.text == "İzmir’in" and w0.source is Source.MANUAL

    # 2. ReplaceAllCommand (single undo step across pages)
    w_r1 = p1.lines[1].words[0]
    w_r2 = p2.lines[0].words[0]
    changes = [
        WordChange(1, w_r1.id, w_r1.text, w_r1.source, "Roque"),
        WordChange(2, w_r2.id, w_r2.text, w_r2.source, "Roque’un"),
    ]
    stack.push(ReplaceAllCommand(project, changes, on_change=notified.append))
    assert w_r1.text == "Roque" and w_r1.source is Source.MANUAL
    assert w_r2.text == "Roque’un" and w_r2.source is Source.MANUAL
    assert notified[-1] == {1, 2}
    stack.undo()
    assert w_r1.text == "Rogue" and w_r1.source is Source.OCR
    assert w_r2.text == "Rogue’un" and w_r2.source is Source.OCR
    stack.redo()
    assert w_r1.text == "Roque" and w_r2.text == "Roque’un"

    # 3. SetParaStartCommand
    line = p1.lines[1]
    assert line.para_start is ParaStart.AUTO
    stack.push(SetParaStartCommand(project, 1, line.id, ParaStart.FORCED_ON, on_change=notified.append))
    assert line.para_start is ParaStart.FORCED_ON
    stack.undo()
    assert line.para_start is ParaStart.AUTO
    stack.redo()
    assert line.para_start is ParaStart.FORCED_ON

    # 4. SetLineRoleCommand (preserves & restores previous PageStatus)
    assert p1.status is PageStatus.PROCESSED and p1.lines[0].role is LineRole.BODY
    stack.push(SetLineRoleCommand(project, 1, p1.lines[0].id, LineRole.CHAPTER_TITLE, on_change=notified.append))
    assert p1.lines[0].role is LineRole.CHAPTER_TITLE and p1.status is PageStatus.REVIEWED
    stack.undo()
    assert p1.lines[0].role is LineRole.BODY and p1.status is PageStatus.PROCESSED
    stack.redo()
    assert p1.lines[0].role is LineRole.CHAPTER_TITLE and p1.status is PageStatus.REVIEWED

    # 5. SetRoiCommand (draw and clear)
    roi = BBox(50, 60, 1500, 2200)
    stack.push(SetRoiCommand(project, 2, roi, on_change=notified.append))
    assert p2.roi == roi
    stack.push(SetRoiCommand(project, 2, None, on_change=notified.append))
    assert p2.roi is None
    stack.undo()
    assert p2.roi == roi
    stack.undo()
    assert p2.roi is None

    # 6. SetReviewedCommand
    assert p2.status is PageStatus.PROCESSED
    stack.push(SetReviewedCommand(project, 2, PageStatus.REVIEWED, on_change=notified.append))
    assert p2.status is PageStatus.REVIEWED
    stack.undo()
    assert p2.status is PageStatus.PROCESSED
    stack.redo()
    assert p2.status is PageStatus.REVIEWED


def test_turkish_find_and_replace_rules() -> None:
    # Dotted İ/i vs dotless I/ı in Turkish case-insensitive matching
    assert word_matches("İstanbul’un", "istanbul", case_sensitive=False)
    assert word_matches("İSTANBUL", "istanbul", case_sensitive=False)
    assert word_matches("istanbul", "İSTANBUL", case_sensitive=False)
    assert not word_matches("Istanbul", "istanbul", case_sensitive=False)
    assert not word_matches("Işık", "i", case_sensitive=False)
    assert not word_matches("İsim", "ı", case_sensitive=False)
    assert word_matches("Işık", "ışık", case_sensitive=False)
    assert word_matches("ışıklandırma", "IŞIK", case_sensitive=False)
    assert word_matches("I\u0307stanbul", "istanbul", case_sensitive=False)

    # Case-sensitive check
    assert word_matches("İstanbul", "İstanbul", case_sensitive=True)
    assert not word_matches("istanbul", "İstanbul", case_sensitive=True)

    # Replacement preserves suffix and punctuation
    assert replace_in_text("İstanbul’un", "istanbul", "Ankara", case_sensitive=False) == ("Ankara’un", 1)
    assert replace_in_text("ışıklandırma", "IŞIK", "aydın", case_sensitive=False) == ("aydınlandırma", 1)

    # Whole-word matching handles punctuation and apostrophe suffixes
    assert word_matches("Rogue", "rogue", whole_word=True)
    assert word_matches("Rogue,", "rogue", whole_word=True)
    assert word_matches("“Rogue”", "rogue", whole_word=True)
    assert word_matches("Rogue’un", "rogue", whole_word=True)
    assert not word_matches("Rogues", "rogue", whole_word=True)
    assert not word_matches("Progue", "rogue", whole_word=True)
    assert replace_in_text("“Rogue’un,”", "rogue", "Roque", whole_word=True) == ("“Roque’un,”", 1)


def test_collect_replacements_skips_unchanged_and_new_pages(tmp_path: Path) -> None:
    p1 = _processed_page(["Aynı kelime"], number=1)
    p2 = make_page(["Aynı kelime"], number=2)
    project = _make_project([p1, p2], tmp_path / "k.pdf")
    assert collect_replacements(project, "Aynı", "Aynı") == []
    matches = find_word_matches(project, "aynı")
    assert len(matches) == 1 and matches[0].page_number == 1


def test_suspicious_words_skips_manual_and_margin_lines(tmp_path: Path) -> None:
    p1 = _processed_page(["Üstbilgi", "Süs", "Elle", "Gerçek"], number=1)
    p1.lines[0].role = LineRole.HEADER
    p1.lines[0].words[0].conf = 20.0
    p1.lines[1].role = LineRole.ORNAMENT
    p1.lines[1].words[0].conf = 15.0
    p1.lines[2].words[0].conf = 35.0
    p1.lines[2].words[0].source = Source.MANUAL
    p1.lines[3].words[0].conf = 40.0

    items = suspicious_words(_make_project([p1], tmp_path / "k.pdf"), SafeWordFilter(), 70.0)
    assert [m.word.text for m in items] == ["Gerçek"]


def test_replace_never_leaves_an_empty_word(tmp_path: Path) -> None:
    p1 = _processed_page(["Silinecek parça-Silinecek"], number=1)
    changes = collect_replacements(_make_project([p1], tmp_path / "k.pdf"), "Silinecek", "")
    assert [c.word_id for c in changes] == [p1.lines[0].words[1].id]
    assert changes[0].new_text == "parça-"


def test_undo_stack_drops_redo_tail_and_keeps_history_when_a_command_fails(tmp_path: Path) -> None:
    project = _make_project([_processed_page(["bir iki"], number=1)], tmp_path / "kitap.pdf")
    word = project.pages[0].lines[0].words[0]
    stack = UndoStack()
    calls: list[tuple[bool, bool]] = []
    stack.on_change(lambda: calls.append((stack.can_undo(), stack.can_redo())))
    stack.undo()
    stack.redo()
    assert calls == []

    stack.push(EditWordCommand(project, 1, word.id, "üç"))
    stack.undo()
    assert calls == [(True, False), (False, True)] and "üç" in stack.redo_text()

    def fail(_pages: set[int]) -> None:
        raise ValueError("olmadı")

    with pytest.raises(ValueError):
        stack.push(EditWordCommand(project, 1, word.id, "dört", on_change=fail))
    assert stack.can_redo() and stack.count() == 1

    stack.push(EditWordCommand(project, 1, word.id, "beş"))
    assert not stack.can_redo() and stack.count() == 1 and "beş" in stack.undo_text()
    stack.clear()
    assert stack.count() == stack.index() == 0 and stack.undo_text() == ""


def test_area_is_copied_but_not_to_pages_too_small_for_it(tmp_path: Path) -> None:
    pages = [_processed_page(["bir"], number=n) for n in (1, 2, 3, 4)]
    for page, size in zip(pages, ((1750, 2500), (400, 400), (1200, 1500), (1750, 2500)), strict=True):
        page.width, page.height = size
    pages[0].roi = BBox(800, 800, 1600, 2000)
    pages[3].status = PageStatus.REVIEWED
    project = _make_project(pages, tmp_path / "k.pdf")
    refs = {p.number: PageRef(pdf_index=p.pdf_index, half=p.half) for p in pages}
    command = copy_roi_command(project, refs, pages[0], same_half_pages(refs, pages[0]))
    assert command is not None
    UndoStack().push(command)
    assert [p.roi for p in pages[1:]] == [None, BBox(800, 800, 1200, 1500), None]
