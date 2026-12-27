"""The rules of the editor, the review and undo, without a window."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path


from conftest import make_page
from epubarchiver import project_store
from epubarchiver.editor_session import EditorSession, Item
from epubarchiver.models import (
    Chapter,
    LineRole,
    Metadata,
    PageStatus,
    ParaStart,
    Project,
    SourceKind,
    Style,
    StyleStatus,
)
from epubarchiver.names import new_character_names
from epubarchiver.ocr.postprocess import term_row_problems
from epubarchiver.review import (
    ReviewStats,
    StyleGap,
    pending_text,
    scanned_count,
    style_gap,
    unscanned_pages,
)
from epubarchiver.turkish import WordList
from epubarchiver.undo_commands import AddChapterCommand, RenameChapterCommand, UndoStack


def _book(pdf: Path) -> Project:
    texts = [
        ["BİRİNCİ BÖLÜM", "İstanbul’un ışığı bir adam için", "çok evet değil dedi.", "Rogue şimdi kızıl kaleme"],
        ["Rogue’un kılıcı doğru ve modern", "bir kalem gibi parladı dedi", "“Sen çok ağabeyim gibi”", "evet dedi adam."],
        ["İKİNCİ BÖLÜM", "IŞIK ve istanbul bir rogue", "Rogue, kızıl kalemi aldı", "ğabeyim çok değil dedi."],
        ["Şimdi gelmek için bir adam", "evet dedi modern kızıl", "son satır burada bitti."],
        ["okunmamış sayfa"],
    ]
    pages = [make_page(t, number=i) for i, t in enumerate(texts, start=1)]
    for page in pages:
        page.source_kind = SourceKind.SCANNED
        page.status = PageStatus.PROCESSED
    pages[4].status = PageStatus.NEW
    pages[0].lines[0].role = LineRole.CHAPTER_TITLE
    pages[2].lines[0].role = LineRole.CHAPTER_TITLE
    for number, line in ((0, 1), (1, 0), (1, 2), (2, 1), (3, 0), (3, 2)):
        pages[number].lines[line].para_start = ParaStart.FORCED_ON
    for word in pages[1].lines[2].words:
        word.style, word.style_status = Style.ITALIC, StyleStatus.PENDING
    for word in pages[2].lines[2].words[:2]:
        word.style, word.style_status = Style.BOLD, StyleStatus.PENDING
    pages[3].lines[1].words[2].style, pages[3].lines[1].words[2].style_status = Style.ITALIC, StyleStatus.PENDING
    for word in (pages[0].lines[3].words[0], pages[2].lines[3].words[0], pages[3].lines[0].words[1]):
        word.conf = 40.0
    return Project(
        pdf_path=str(pdf),
        pdf_sha256="tasima",
        metadata=Metadata(title="Şahane Kitap: 1/2", author="Yazar", uuid="00000000-0000-4000-8000-000000000001"),
        pages=pages,
        chapters=[
            Chapter("Birinci Bölüm", pages[0].lines[0].id, 2),
            Chapter("İkinci Bölüm", pages[2].lines[0].id, 2),
        ],
        character_names=["Rogue"],
    )


def _digest(project: Project) -> str:
    data = project_store.project_to_dict(project)
    data.pop("pdf_path", None)
    text = json.dumps(data, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def test_review_and_dictionary_rules() -> None:
    project = _book(Path("kitap.pdf"))
    assert unscanned_pages(project, [1, 5, 6]) == [5, 6] and scanned_count(project) == 4
    assert style_gap(project, style_scanned=False) is StyleGap.PENDING
    for page in project.pages:
        for line in page.lines:
            for word in line.words:
                word.style, word.style_status = Style.NORMAL, StyleStatus.NONE
    assert style_gap(project, style_scanned=False) is StyleGap.NOT_SCANNED
    assert style_gap(project, style_scanned=True) is None
    project.pages[0].lines[1].words[0].style_status = StyleStatus.REJECTED
    assert style_gap(project, style_scanned=False) is None

    assert pending_text(ReviewStats(pending_styles=2), 4, 5) == "4/5 sayfa tarandı"
    assert pending_text(ReviewStats(suspect_chapters=1, suspicious_words=3), 5, 5) == "1 şüpheli bölüm başlığı"
    assert pending_text(ReviewStats(suspicious_words=3), 5, 5) == "3 şüpheli kelime"
    assert pending_text(ReviewStats(), 5, 5) == "Aktarıma hazır"

    assert new_character_names(["İpek"], ["ipek", "Işıl", "IŞIL"]) == ["Işıl"]
    assert term_row_problems([("", "Ouinn"), ("Quinn", "Ou inn, Guinn")]) == [
        "“Ouinn” için doğru yazım boş.",
        "“Ou inn”: yanlış okunuş tek kelime olmalı.",
    ]


def test_editor_session(small_wordlist: WordList) -> None:
    project = _book(Path("kitap.pdf"))
    stack = UndoStack()
    changed: list[set[int]] = []
    ed = EditorSession(stack, lambda: small_wordlist, changed.append)
    ed.load(project)
    before = _digest(project)
    assert ed.style_counts() == (3, 0)

    # search goes on from the word and comes round to the start of the book
    seen = []
    at = (0, 0)
    for _ in range(4):
        place = ed.find_next(Item.PENDING_STYLE, *at)
        assert place is not None
        ed.index, at = place.section, (place.paragraph, place.end)
        seen.append(place)
    assert len(set(seen)) == 3 and seen[3] == seen[0]

    span = ed.style_span(*at)
    assert span is not None and span.style is Style.ITALIC and not span.auto
    assert ed.decide_style(span, StyleStatus.APPROVED) and ed.style_counts() == (2, 0)

    section = ed.current()
    assert section is not None
    number = next(i for i, p in enumerate(section.paragraphs) if len(p.tokens) > 3)
    words = [(t.text, t.style) for t in section.paragraphs[number].tokens]
    count = len(section.paragraphs)
    assert ed.commit_paragraph(number, words) is None
    corrections = ed.commit_paragraph(number, [("Yepyeni", Style.BOLD), *words[1:]])
    assert corrections is not None and [c.new_text for c in corrections] == ["Yepyeni"]
    assert not ed.split(number, 0) and not ed.split(number, len(words)) and not ed.merge_with_previous(0)
    assert ed.split(number, 2) and len(section.paragraphs) == count + 1
    assert ed.merge_with_previous(number + 1) and len(section.paragraphs) == count
    assert ed.commit_paragraph(99, words) is None and ed.word(99, 0) is None
    assert changed and not ed.pushing

    while stack.can_undo():
        stack.undo()
    assert _digest(project) == before


def test_undo_of_two_edits_on_one_page(small_wordlist: WordList) -> None:
    project = _book(Path("kitap.pdf"))
    before = _digest(project)
    stack = UndoStack()
    ed = EditorSession(stack, lambda: small_wordlist, lambda pages: None)
    ed.load(project)
    pages = []
    states = [before]
    for number in (0, 1):
        assert ed.commit_paragraph(number, [("Bambaşka", Style.NORMAL)]) is not None
        section = ed.current()
        assert section is not None
        pages.append(section.paragraphs[number].tokens[0].page_number)
        states.append(_digest(project))
    assert pages == [1, 1], "both paragraphs must be on one page"
    for _ in range(2):
        for want in reversed(states[:-1]):
            stack.undo()
            assert _digest(project) == want
        for want in states[1:]:
            stack.redo()
            assert _digest(project) == want


def test_deleted_lines_leave_no_scene_break(small_wordlist: WordList) -> None:
    lines = ["Bir adam için kalem", "çok evet değil dedi", "şimdi kızıl kalem aldı", "doğru ve modern bir", "son satır burada bitti."]
    page = make_page([*lines, *lines])
    page.status = PageStatus.PROCESSED
    for number in (0, 5):
        page.lines[number].para_start = ParaStart.FORCED_ON
    project = Project("kitap.pdf", "delik", Metadata(title="Delik", author="", uuid="1"), pages=[page])
    stack = UndoStack()
    ed = EditorSession(stack, lambda: small_wordlist, lambda pages: None)
    ed.load(project)
    before = _digest(project)

    def texts() -> list[str]:
        ed.refresh()
        section = ed.current()
        assert section is not None
        return [p.plain_text() if p.kind == "paragraph" else p.kind for p in section.paragraphs]

    first, second = texts()
    words = [(w, Style.NORMAL) for w in first.split()]
    for kept in (words[:4] + words[-4:], words[-4:], words[:4]):
        ed.commit_paragraph(0, kept)
        assert texts() == [" ".join(w for w, _ in kept), second]
        stack.undo()
        assert texts() == [first, second]
    ed.replace_range(0, [], 0, [])
    assert texts() == [second]
    stack.undo()
    assert texts() == [first, second]
    ed.replace_range(0, words[:2], 1, words[-2:])
    assert texts() == [" ".join(w for w, _ in words[:2] + words[-2:])]
    stack.undo()
    assert _digest(project) == before


def test_undo_from_another_chapter_and_of_a_chapter_name(small_wordlist: WordList) -> None:
    project = _book(Path("kitap.pdf"))
    stack = UndoStack()
    ed = EditorSession(stack, lambda: small_wordlist, lambda pages: None)
    ed.load(project)

    def first_text() -> str:
        section = ed.section(0)
        assert section is not None
        return section.paragraphs[0].plain_text()

    before = first_text()
    assert ed.commit_paragraph(0, [("Bambaşka", Style.NORMAL)]) and first_text() != before
    ed.index = 1
    assert ed.current() is not None
    stack.undo()
    assert not ed.refresh() and first_text() == before

    assert ed.rename_chapter("Yeni Ad") and ed.metas[1].title == "Yeni Ad"
    stack.undo()
    assert ed.refresh() and ed.metas[1].title == "İkinci Bölüm"


def test_added_chapter_goes_and_comes_back_once_after_making_a_title(small_wordlist: WordList) -> None:
    project = _book(Path("kitap.pdf"))
    stack = UndoStack()
    ed = EditorSession(stack, lambda: small_wordlist, lambda pages: None)

    def titles() -> list[str]:
        return [c.title for c in project.chapters]

    states = [titles()]
    stack.push(AddChapterCommand(project, Chapter("Yeni", project.pages[3].lines[0].id)))
    states.append(titles())
    stack.push(RenameChapterCommand(project, 2, "Son Kısım"))
    states.append(titles())
    ed.load(project)
    assert ed.make_chapter_title(2, 0)
    states.append(titles())
    assert [len(s) for s in states] == [2, 3, 3, 4]
    for _ in range(2):
        for want in reversed(states[:-1]):
            stack.undo()
            assert titles() == want
        for want in states[1:]:
            stack.redo()
            assert titles() == want
