"""The "Kontrol et" screen without its window: editing, the queue, and the same book as the old editor."""

from __future__ import annotations

import copy
import os
import random
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtGui import QTextCursor  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from epubarchiver import jobs, learning  # noqa: E402
from epubarchiver.editor_session import Item, words_of_runs  # noqa: E402
from epubarchiver.models import Project, SceneBreak, Source, Style, StyleStatus  # noqa: E402
from epubarchiver.names import SafeWordFilter  # noqa: E402
from epubarchiver.ocr.postprocess import TermDictionary  # noqa: E402
from epubarchiver.settings import AppSettings  # noqa: E402
from epubarchiver.text_flow import build_document  # noqa: E402
from epubarchiver.turkish import WordList  # noqa: E402
from epubarchiver.ui.text_editor_view import TextEditorView  # noqa: E402
from epubarchiver.undo_commands import UndoStack  # noqa: E402
from epubarchiver.web import check  # noqa: E402
from epubarchiver.web.check import CheckScreen  # noqa: E402
from test_tasima_guvenlik import _book, _digest  # noqa: E402
from test_web import Store  # noqa: E402


class FakeShell:
    """Keeps the text the way the page would, from what is sent to it."""

    def __init__(self) -> None:
        self.settings = AppSettings(Store())
        self.posted: list[tuple[Any, ...]] = []
        self.loop = SimpleNamespace(post=lambda *call: self.posted.append(call))
        self.check: Any = None
        self.shown: list[dict[str, Any]] = []
        self.caret: Any = None
        self.notices: list[str] = []
        self.dirty = False
        self.job: Any = None
        self.screen = "check"

    def start_work(self, job: Any, _message: str) -> None:
        self.job = job

    def when_idle(self, then: Any) -> None:
        then()

    def finish_job(self) -> None:
        self.job.work()
        self.job = None

    def work_done(self) -> None:
        self.refresh()

    def known_words(self, project: Project, again: bool = False) -> SafeWordFilter:
        return SafeWordFilter()

    def send(self, function: str, *args: Any) -> None:
        if function == "text":
            sent = args[0]
            end = len(self.shown) if sent["whole"] else sent["first"] + sent["removed"]
            self.shown[sent["first"] : end] = sent["paragraphs"]
            self.caret = sent["caret"]

    def refresh(self) -> None:
        self.state = self.check.state()

    def changed(self) -> None:
        self.dirty = True

    def notice(self, text: str) -> None:
        self.notices.append(text)

    def text(self, number: int) -> str:
        return "".join(run[0] for run in self.shown[number]["runs"])


@pytest.fixture
def opened(monkeypatch: pytest.MonkeyPatch, small_wordlist: Any, tmp_path: Path) -> Iterator[Any]:
    monkeypatch.setattr(jobs, "_resources", (small_wordlist, jobs.TermDictionary()))
    monkeypatch.setattr(check, "corrections_log_path", lambda: tmp_path / "duzeltmeler.jsonl")
    screens: list[CheckScreen] = []

    def make(project: Project) -> tuple[FakeShell, CheckScreen]:
        shell = FakeShell()
        refs = {page.number: SimpleNamespace(pdf_index=page.number) for page in project.pages}
        shell.check = screen = CheckScreen(shell, project, refs, SafeWordFilter())  # type: ignore[arg-type]
        screens.append(screen)
        screen.loader.request = screen.loader.prefetch = lambda *_: None  # type: ignore[method-assign]
        screen.open()
        while shell.posted:
            function, *args = shell.posted.pop(0)
            function(*args)
        return shell, screen

    yield make
    for screen in screens:
        screen.close()


def _agree(shell: FakeShell, screen: CheckScreen) -> None:
    """The page shows what the book would give if it were opened again."""
    section = screen.session._build(screen.project, screen.session.index)
    assert [p["kind"] for p in shell.shown] == [p.kind for p in section.paragraphs]
    assert [shell.text(i) for i in range(len(shell.shown))] == [p.plain_text() for p in section.paragraphs]


def test_queue_goes_through_everything_once_and_back(opened: Any) -> None:
    project = _book(Path("kitap.pdf"))
    shell, screen = opened(project)
    total = shell.state["waiting"]
    kinds = {p.item for i in range(len(screen.session.metas)) for p in screen.session.items(i)}
    assert {Item.PENDING_STYLE, Item.SUSPICIOUS} <= kinds
    assert total == sum(c["waiting"] for c in shell.state["chapters"]) == 6

    places = []
    for _ in range(total + 1):
        screen.step()
        places.append(shell.state["bar"]["place"])
    assert places == [f"{n} / {total}" for n in range(1, total + 1)] + [f"1 / {total}"]
    screen.step(back=True)
    assert shell.state["bar"]["place"] == f"{total} / {total}"


def test_answers_go_on_to_the_next_and_are_undone(opened: Any) -> None:
    project = _book(Path("kitap.pdf"))
    before = _digest(project)
    shell, screen = opened(project)
    answers = 0
    while shell.state["pending"]:
        screen.step()
        if shell.state["bar"]["no"]:
            answers += 1
            screen.decide("yes" if answers % 2 else "no")
            _agree(shell, screen)
    assert answers == 3 and shell.state["waiting"] == 3 and shell.dirty
    statuses = {w.style_status for p in project.pages for line in p.lines for w in line.words}
    assert {StyleStatus.APPROVED, StyleStatus.REJECTED} <= statuses and StyleStatus.PENDING not in statuses
    for _ in range(3):
        screen.undo()
        _agree(shell, screen)
    assert _digest(project) == before and shell.state["waiting"] == 6
    screen.approve_all()
    assert shell.state["pending"] == 0 and shell.notices
    screen.undo()
    assert _digest(project) == before


def test_scene_breaks_are_part_of_the_queue(opened: Any) -> None:
    project = _book(Path("kitap.pdf"))
    shell, screen = opened(project)
    number = next(i for i, p in enumerate(shell.shown) if i and p["kind"] == "paragraph")
    page, line_id = screen._paragraph(number).line_refs[0]
    line = next(ln for ln in project.page_by_number(page).lines if ln.id == line_id)
    line.scene_break = SceneBreak.FORCED_ON
    screen.session.refresh()
    screen._paint(whole=True)
    assert shell.shown[number]["kind"] == "gap"
    screen.scene(number, False)
    assert line.scene_break is SceneBreak.FORCED_OFF and shell.shown[number]["kind"] == "paragraph"
    _agree(shell, screen)
    screen.undo()
    assert line.scene_break is SceneBreak.FORCED_ON and shell.shown[number]["kind"] == "gap"


def test_correction_is_learned_and_the_word_no_longer_waits(opened: Any, tmp_path: Path) -> None:
    shell, screen = opened(_book(Path("kitap.pdf")))
    waiting = shell.state["waiting"]
    while "doğru okunmuş mu" not in shell.state["bar"]["text"]:
        screen.step()
    number, start, end = shell.caret
    text = shell.text(number)
    assert end > start, "the word is selected, ready to be typed over"
    screen.edit(number, [[text[:start] + "Düzeltilmiş" + text[end:], "normal"]])
    assert shell.state["waiting"] == waiting - 1
    (record,) = learning.load_corrections(tmp_path / "duzeltmeler.jsonl")
    assert record.corrected_text == "Düzeltilmiş" and record.ocr_text == text[start:end]
    screen.undo()
    assert shell.text(number) == text and shell.state["waiting"] == waiting


def test_a_word_read_rightly_no_longer_waits(opened: Any) -> None:
    project = _book(Path("kitap.pdf"))
    before = _digest(project)
    shell, screen = opened(project)
    waiting = shell.state["waiting"]
    while "doğru okunmuş mu" not in shell.state["bar"]["text"]:
        screen.step()
    assert shell.state["bar"]["yes"] and not shell.state["bar"]["no"]
    screen.decide("no")
    assert shell.state["waiting"] == waiting
    screen.decide("yes")
    assert shell.state["waiting"] == waiting - 1
    # the dictionary must still reach the page
    assert all(w.source is not Source.MANUAL for p in project.pages for line in p.lines for w in line.words)
    _agree(shell, screen)
    screen.undo()
    assert _digest(project) == before and shell.state["waiting"] == waiting


@pytest.mark.parametrize("everywhere", [False, True])
def test_a_word_corrected_again_and_again_goes_into_the_dictionary(opened: Any, everywhere: bool) -> None:
    project = _book(Path("kitap.pdf"))
    wrong = "Rogue"
    log = check.corrections_log_path()
    learning.record_manual_corrections([(wrong, "Roque", n, f"w{n}") for n in range(1, 9)], "Kitap", log)
    shell, screen = opened(project)
    before = _digest(project)
    screen._suggest()
    shell.refresh()
    assert shell.state["term"] == f"“{wrong}” yerine hep “Roque” yazılsın mı?"
    screen.add_term(everywhere)
    shell.finish_job()
    assert shell.state["term"] == "" and "satır düzeltildi" in shell.notices[-1]
    assert "Roque" in " ".join(w.text for p in project.pages for line in p.lines for w in line.words)
    assert bool(project.book_terms) is not everywhere
    assert check.user_terms_path().is_file() is everywhere
    after = _digest(project)
    _agree(shell, screen)
    screen.undo()
    _agree(shell, screen)
    assert _digest(project) == before and not project.book_terms
    screen.undo(redo=True)
    assert _digest(project) == after
    screen._suggest()
    assert screen._term is None, "already in the dictionary"


def test_a_refused_suggestion_does_not_come_back(opened: Any) -> None:
    learning.record_manual_corrections([("Ouinn", "Quinn", n, f"w{n}") for n in range(1, 9)], "Kitap", check.corrections_log_path())
    shell, screen = opened(_book(Path("kitap.pdf")))
    screen._suggest()
    assert screen._term is not None
    screen.dismiss_term()
    screen._suggest()
    assert screen._term is None and shell.state["term"] == ""


def test_selection_over_paragraphs_is_replaced_in_one_step(opened: Any) -> None:
    project = _book(Path("kitap.pdf"))
    before = _digest(project)
    shell, screen = opened(project)
    texts = [shell.text(i) for i in range(len(shell.shown))]
    assert len(texts) >= 3
    first, last = texts[0], texts[2]
    screen.replace(0, 3, 2, len(last) - 3, "x")
    assert shell.text(0) == first[:3] + "x" + last[-3:] and len(shell.shown) == len(texts) - 2
    assert shell.caret == (0, 4, 4)
    _agree(shell, screen)
    screen.undo()
    assert [shell.text(i) for i in range(len(shell.shown))] == texts and _digest(project) == before

    screen.edit(1, [["  ", "normal"]])
    assert [shell.text(i) for i in range(len(shell.shown))] == [texts[0], *texts[2:]]
    _agree(shell, screen)
    screen.undo()
    assert _digest(project) == before


def test_chapter_title_and_name(opened: Any) -> None:
    project = _book(Path("kitap.pdf"))
    before = _digest(project)
    shell, screen = opened(project)
    screen.rename("  Yeni   Ad ")
    assert shell.state["chapters"][0]["title"] == "Yeni Ad" and project.chapters[0].title == "Yeni Ad"
    screen.move(1, 0)
    screen.make_title()
    assert len(project.chapters) == 3 and shell.state["section"] == 1
    _agree(shell, screen)
    screen.undo()
    screen.undo()
    assert _digest(project) == before and shell.state["chapters"][0]["title"] == "Birinci Bölüm"


def test_words_of_styled_pieces() -> None:
    n, i, b = Style.NORMAL, Style.ITALIC, Style.BOLD
    assert words_of_runs([("bir i", n), ("ki", i), ("\u00a0üç ", n)]) == [("bir", n), ("iki", i), ("üç", n)]
    assert words_of_runs([("x", i), ("y", b)]) == [("xy", Style.BOLD_ITALIC)] and words_of_runs([(" ", n)]) == []


class OldEditor:
    """The PyQt6 editor, used the way a hand would."""

    def __init__(self, project: Project, wordlist: Any) -> None:
        self.app = QApplication.instance() or QApplication([])
        self.stack = UndoStack()
        self.view = TextEditorView(self.stack, lambda: wordlist)
        self.view.session.set_safe_filter(SafeWordFilter())
        self.view.load_project(project)

    def select(self, number: int, start: int, end: int) -> None:
        self.view._ensure_blocks_loaded(number + 1)
        block = self.view.editor.document().findBlockByNumber(number)
        cursor = self.view.editor.textCursor()
        cursor.setPosition(block.position() + start)
        cursor.setPosition(block.position() + end, QTextCursor.MoveMode.KeepAnchor)
        self.view.editor.setTextCursor(cursor)

    def type(self, number: int, start: int, end: int, text: str) -> None:
        self.select(number, start, end)
        self.view.editor.textCursor().insertText(text)
        self.view.commit_pending_edits()

    def undo(self, redo: bool) -> None:
        (self.stack.redo if redo else self.stack.undo)()
        self.view.refresh_current_section()


def _typed(shell: FakeShell, number: int, start: int, end: int, text: str) -> list[list[str]]:
    """What the page sends after ``text`` was typed over these letters."""
    letters = [[c, "normal" if mark == "pending" else style] for run, style, mark in shell.shown[number]["runs"] for c in run]
    style = letters[start if end > start or not start else start - 1][1]
    return [*letters[:start], [text, style], *letters[end:]]


def _kept(project: Project) -> str:
    """The old editor forgets rejected styles of a paragraph when another word of it changes;
    in the book both are plain text."""
    project = copy.deepcopy(project)
    for word in (w for page in project.pages for line in page.lines for w in line.words):
        if word.style_status is StyleStatus.REJECTED:
            word.style, word.style_status = Style.NORMAL, StyleStatus.NONE
    return _digest(project)


@pytest.mark.parametrize("seed", range(4))
def test_same_edits_give_the_same_book_as_the_old_editor(opened: Any, small_wordlist: Any, seed: int) -> None:
    rng = random.Random(seed)
    old_project, project = _book(Path("kitap.pdf")), _book(Path("kitap.pdf"))
    old = OldEditor(old_project, small_wordlist)
    shell, screen = opened(project)
    done: dict[str, int] = {}
    for _ in range(120):
        numbers = [i for i, p in enumerate(shell.shown) if p["kind"] == "paragraph"]
        number = rng.choice(numbers)
        text = shell.text(number)
        words = text.split(" ")
        at = rng.randrange(len(words))
        start = len(" ".join(words[:at])) + (1 if at else 0)
        end = start + len(words[at])
        action = rng.choice(["type", "insert", "split", "merge", "bold", "italic", "decide", "undo", "redo", "chapter", "rename"])
        if action == "type" and len(words) > 1:
            new = rng.choice(["ışık", "İyi", "yeni söz", "x"])
            old.type(number, start, end, new)
            screen.edit(number, _typed(shell, number, start, end, new))
        elif action == "insert":
            old.type(number, end, end, "ğü")
            screen.edit(number, _typed(shell, number, end, end, "ğü"))
        elif action == "split":
            old.view._on_split_paragraph(number, start)
            screen.split(number, start)
        elif action == "merge":
            old.view._on_merge_paragraph(number)
            screen.merge(number)
        elif action in ("bold", "italic"):
            if any(mark == "pending" for _, _, mark in shell.shown[number]["runs"]):
                continue  # the old editor shows the change but does not keep it
            old.select(number, start, end)
            old.view.toggle_inline_style(action)
            screen.style(action, number, start, number, end)
        elif action == "decide":
            old.select(number, start, start)
            screen.move(number, start)
            if screen._span() is None:
                continue
            section = screen.session.index
            (old.view.approve_current_pending_style if at % 2 else old.view.reject_current_pending_style)()
            screen.decide("yes" if at % 2 else "no")
            old.view.select_section(section)
            screen.go_chapter(section)
        elif action in ("undo", "redo"):
            section = screen.session.index
            old.undo(action == "redo")
            screen.undo(action == "redo")
            screen.go_chapter(section)
        elif action == "chapter":
            section = rng.randrange(len(screen.session.metas))
            old.view.select_section(section)
            screen.go_chapter(section)
        elif action == "rename":
            title = rng.choice(["Şafak", "Iğdır", "Son"])
            old.view.title_edit.setText(title)
            old.view._on_title_edited()
            screen.rename(title)
        done[action] = done.get(action, 0) + 1
        assert _kept(project) == _kept(old_project), (action, number, words[at])
    assert len(done) >= 10, done
    assert build_document(project, small_wordlist) == build_document(old_project, small_wordlist)
    while screen.undo_stack.can_undo():
        screen.undo()
    assert _digest(project) == _digest(_book(Path("kitap.pdf")))


def test_a_letter_lost_in_front_of_a_word_is_suggested(opened: Any, monkeypatch: Any) -> None:
    monkeypatch.setattr(check, "language_resources", lambda: (WordList({"kalem": 9, "salem": 9, "kızıl": 9}), TermDictionary()))
    project = _book(Path("kitap.pdf"))
    shell, screen = opened(project)
    while "doğru okunmuş mu" not in shell.state["bar"]["text"]:
        screen.step()
    word = screen.session.word(screen._item.paragraph, screen._item.start)
    before = shell.state["bar"]["text"]
    assert "eksik olabilir" not in before
    others = [w for p in project.pages for ln in p.lines for w in ln.words if w is not word]
    for other in others[:20]:  # the letter of the word the book uses more comes first
        other.text = "Salem"
    for text, hint in (("ızıl", "Kızıl."), ("alem", "Salem, Kalem.")):
        word.text = text
        assert screen._bar([], 1, True)["text"].endswith(f"Başında harf eksik olabilir: {hint}")
