"""The "Bölümler" and "Sayfa düzeni" screens without their window."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from epubarchiver import learning
from epubarchiver.models import BBox, LineRole, PageHalf, PageStatus, ParaStart
from epubarchiver.web import check
from epubarchiver.web.chapters import ChaptersScreen
from epubarchiver.web.layout import LayoutScreen
from test_tasima_guvenlik import _book, _digest
from test_web import Ui, make_book, needs_fonts, settings, start  # noqa: F401
from test_web_check import _agree, opened  # noqa: F401


def _screen(kind: Any, opened: Any) -> tuple[Any, Any, Any]:  # noqa: F811
    project = _book(Path("kitap.pdf"))
    shell, texts = opened(project)
    shell.refs = {p.number: SimpleNamespace(pdf_index=p.number - 1, half=PageHalf.FULL) for p in project.pages}
    texts.refs = shell.refs
    shell.failed_pages = set()
    shell.busy = False
    shell.asked = []
    shell.ask = lambda title, text, choices, then, **_: shell.asked.append((title, then))
    shell.scanned = []
    shell.scan = shell.scanned.append
    screen = kind(shell, project, texts)
    shell.screen = "other"
    shell.refresh = lambda: setattr(shell, "state", screen.state())
    screen.open()
    return shell, texts, screen


def test_chapters_are_named_added_and_removed(opened: Any) -> None:  # noqa: F811
    shell, texts, screen = _screen(ChaptersScreen, opened)
    project = screen.project
    before = _digest(project)
    assert [c["title"] for c in shell.state["chapters"]] == ["Birinci Bölüm", "İkinci Bölüm"] and shell.state["selected"] == 0
    screen.select(1)
    assert shell.state["page"]["number"] == 3 and shell.state["page"]["boxes"]
    texts._boxes = [[0, 0, 1, 1]]
    line = project.page_by_number(3).lines[0]
    words, line.words = line.words, []
    texts.show_line(line.id)
    assert texts.page == 3 and texts._boxes == [], "no frame is left from the word shown before"
    line.words = words
    screen.save("  İkinci   Ad ", 1)
    assert (project.chapters[1].title, project.chapters[1].level) == ("İkinci Ad", 1) and shell.dirty

    screen.step(1)
    screen.add()
    assert len(project.chapters) == 3 and shell.state["selected"] == 2 and shell.state["page"]["number"] == 4
    screen.add()
    assert len(project.chapters) == 3 and "zaten var" in shell.notices[-1]
    screen.show_page(5)
    assert not shell.state["can_add"], "a page that was not read has no line to start at"
    screen.select(0)
    screen.remove()
    assert [c.title for c in project.chapters][0] == "İkinci Ad" and shell.state["selected"] == 0

    shell.screen = "check"
    texts.session.index = 0
    texts.show()
    _agree(shell, texts)
    shell.screen = "other"
    while texts.undo_stack.can_undo():
        texts.undo()
    assert _digest(project) == before


def test_chapters_of_a_book_without_parts_are_not_called_parts(opened: Any) -> None:  # noqa: F811
    shell, texts, screen = _screen(ChaptersScreen, opened)
    chapters = screen.project.chapters
    for chapter in chapters:
        chapter.level = 1  # as the chapter search leaves them
    screen.select(0)
    assert not any(c["part"] for c in shell.state["chapters"]) and shell.state["level"] == 2
    screen.save("Yeni Ad", 2)
    assert [c.level for c in chapters] == [1, 1], "only the name was changed"
    screen.show_page(4)
    screen.add()
    assert [c.level for c in chapters] == [1, 1, 1], "the new one does not go under the one before"
    screen.select(0)
    screen.save("Yeni Ad", 1)
    assert [c.level for c in chapters] == [1, 2, 2] and [c["part"] for c in shell.state["chapters"]] == [True, False, False]
    texts.undo()
    assert [c.level for c in chapters] == [1, 1, 1]


def test_missing_chapters_are_found_again_after_opening(opened: Any, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    from epubarchiver.text_flow import TocComparison, TocEntry
    from epubarchiver.web import chapters

    entry = TocEntry(number=None, title="Kayıp Defter", page_ref=66, source_page=2)
    found = TocComparison([2], [entry], 3, 2, [entry], [], "İçindekilerde 3 bölüm var, 2 bulundu")
    monkeypatch.setattr(chapters, "compare_with_toc", lambda *_: found)
    shell, _, screen = _screen(ChaptersScreen, opened)
    assert shell.state["toc"] == "İçindekilerde 3 bölüm var, 2 bulundu." and not shell.state["show_missing"]
    screen.show_missing()
    assert shell.state["show_missing"] and shell.state["missing"] == [
        {"title": "Kayıp Defter", "ref": "İçindekiler: sayfa 66", "page": 2}
    ]


def test_lines_and_words_of_a_page(opened: Any) -> None:  # noqa: F811
    shell, texts, screen = _screen(LayoutScreen, opened)
    project = screen.project
    before = _digest(project)
    screen.go(2)
    page = project.page_by_number(2)
    line = page.lines[1]
    screen.role("header")
    assert _digest(project) == before, "nothing is selected"
    screen.select(line.id)
    screen.role("header")
    assert [r[0] for r in shell.state["roles"]] == ["body", "chapter_title", "header", "scene_break"]
    assert line.role is LineRole.HEADER and page.status is PageStatus.REVIEWED and shell.state["role"] == "header"
    screen.para("forced_on")
    assert shell.state["para"] == "forced_on"
    screen.next_para(line.id)
    assert line.para_start is ParaStart.FORCED_OFF

    word = page.lines[0].words[0]
    x, y = (word.bbox.x0 + 5) / page.width, (word.bbox.y0 + 5) / page.height
    screen.open_word(x, y)
    assert shell.state["word"] == word.text
    old = word.text
    screen.set_word(" Yeni ")
    assert word.text == "Yeni" and shell.state["word"] is None
    (record,) = learning.load_corrections(check.corrections_log_path())
    assert (record.ocr_text, record.corrected_text) == (old, "Yeni")
    while texts.undo_stack.can_undo():
        texts.undo()
    assert _digest(project) == before and shell.state["page"]["number"] == 2


def test_area_and_reading_again(opened: Any, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    shell, _, screen = _screen(LayoutScreen, opened)
    project = screen.project
    screen.go(1)
    page = project.page_by_number(1)
    screen.apply_all()
    assert "Alan seç" in shell.notices[-1]
    screen.area(0.5, 0.5, 0.501, 0.501)
    assert page.roi is None, "a click is not an area"
    screen.area(0.9, 0.8, 0.1, -0.2)
    assert page.roi == BBox(200, 0, 1800, 2400)
    title, then = shell.asked.pop()
    assert title == "Sayfa 1 yeniden taransın mı?"
    then("no")
    assert shell.scanned == []

    project.page_by_number(3).roi = BBox(1, 1, 500, 500)
    screen.apply_all()
    title, then = shell.asked.pop()
    then("rest")
    assert project.page_by_number(3).roi == BBox(1, 1, 500, 500) and project.page_by_number(2).roi == page.roi

    screen.reviewed()
    assert shell.state["reviewed"] and shell.state["pages"][0] == [1, "✓ tamam"]
    screen.rescan([1])
    assert not shell.asked and "işareti kaldır" in shell.notices[-1]
    screen.read([1, 2, 3])
    assert not shell.scanned and "zaten okunmuş" in shell.notices[-1]
    screen.read([4, 5, 99])
    assert shell.scanned.pop() == [5], "only the page that was not read"
    screen.rescan([1, 2, 99])
    title, then = shell.asked.pop()
    then("yes")
    assert title == "Sayfa 2 yeniden taransın mı?" and shell.scanned == [[2]]


@needs_fonts
def test_a_page_is_read_again_and_the_screen_comes_back(start: Any, settings: Any, tmp_path: Path) -> None:  # noqa: F811
    ui: Ui = start(settings)
    ui.do(ui.shell.open, make_book(tmp_path / "Kitap.pdf"))
    ui.wait(lambda: ui.state["screen"] == "check")
    ui.wait_idle()
    page = ui.shell.project.pages[1]
    old = page.lines[0].plain_text()
    page.lines[0].words[0].text = "Bozuk"
    ui.do(ui.shell.act, "go", ["layout"])
    ui.do(ui.shell.tell, "layout", "go", [2])
    ui.do(ui.shell.tell, "layout", "rescan", [[2]])
    ui.answer("Sayfa 2 yeniden taransın mı?", "yes")
    ui.wait(lambda: ui.state["screen"] == "layout")
    ui.wait_idle()
    assert ui.state["page"]["number"] == 2 and ui.shell.project.pages[1].lines[0].plain_text() == old
    assert any(s.get("total") == 1 and s.get("running") for s in ui.window.states)

    ui.do(ui.shell.tell, "layout", "back", [])
    ui.do(ui.shell.act, "go", ["chapters"])
    count = len(ui.shell.project.chapters)
    ui.shell.project.chapters.pop()
    ui.do(ui.shell.tell, "chapters", "find_again", [])
    ui.answer("Bölümler yeniden bulunsun mu?", "yes")
    ui.wait_idle()
    assert ui.state["screen"] == "chapters" and len(ui.shell.project.chapters) == count

    ui.do(ui.shell.tell, "chapters", "back", [])
    ui.do(ui.shell.act, "go", ["scan"])
    assert ui.state["screen"] == "scan" and ui.state["look"]
    ui.do(ui.shell.look)
    assert ui.state["screen"] == "check"

    ui.do(ui.shell.scan_rest)
    assert ui.state["screen"] == "check" and "Bütün sayfalar okunmuş" in ui.window.notices[-1]
    page.status, page.lines = PageStatus.NEW, []
    ui.do(ui.shell.scan_rest)
    ui.wait(lambda: page is not ui.shell.project.pages[1] or page.lines)
    ui.wait(lambda: ui.state["screen"] == "check")
    ui.wait_idle()
    assert ui.shell.project.pages[1].lines[0].plain_text() == old


