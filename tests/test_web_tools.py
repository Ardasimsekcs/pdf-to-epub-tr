"""The screens opened from the menu, without their window."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from epubarchiver.ocr.postprocess import TermSet
from epubarchiver.web import terms
from epubarchiver.web.layout import LayoutScreen
from epubarchiver.web.terms import TermsScreen
from test_tasima_guvenlik import _digest
from test_web import _opened, make_book, needs_fonts, settings, start  # noqa: F401
from test_web_check import opened  # noqa: F401
from test_web_pages import _screen


def _words(project: Any) -> list[str]:
    return [w.text for p in project.pages for line in p.lines for w in line.words]


def test_a_term_is_added_changed_and_removed(opened: Any) -> None:  # noqa: F811
    shell, texts, screen = _screen(TermsScreen, opened)
    project = screen.project
    before = _digest(project)
    screen.add("", "Rogue")
    screen.add("Roque", "iki kelime")
    assert len(shell.notices) == 2 and shell.job is None and _digest(project) == before
    screen.add(" Roque ", "Rogue")
    shell.finish_job()
    assert "Rogue" not in _words(project) and "satır düzeltildi" in shell.notices[-1]
    assert shell.state["terms"] == [{"right": "Roque", "wrong": "Rogue"}] and shell.state["form"][1:] == ("", "")

    screen.edit("Roque")
    assert shell.state["editing"] == "Roque" and shell.state["form"][1:] == ("Roque", "Rogue")
    screen.add("Roke", "Rogue, Roque")
    shell.finish_job()
    assert shell.state["terms"] == [{"right": "Roke", "wrong": "Rogue, Roque"}] and "Roke" in _words(project)
    screen.search("ROQ")
    assert len(shell.state["terms"]) == 1
    screen.search("yok")
    assert shell.state["terms"] == [] and shell.state["total"] == 1

    screen.remove("Roke")
    assert not TermSet.from_project_data(project.book_terms).entries
    for _ in range(3):
        texts.undo()
    assert _digest(project) == before, "every change of the dictionary of the book is an undo step"


def test_terms_move_between_the_dictionaries(opened: Any) -> None:  # noqa: F811
    shell, _texts, screen = _screen(TermsScreen, opened)
    project = screen.project
    screen.scope(True)
    screen.add("Roque", "Rogue")
    shell.finish_job()
    assert not project.book_terms and "Roque" in [e.right for e in TermSet.load(terms.user_terms_path()).entries]
    names = shell.state["proper"]
    assert names >= 1
    screen.move()
    shell.asked[-1][1]("yes")
    screen.scope(False)
    assert shell.state["total"] == names and "Roque" in [t["right"] for t in shell.state["terms"]]
    screen.edit("Roque")
    screen.move()
    assert "Roque" not in [t["right"] for t in shell.state["terms"]]
    screen.scope(True)
    screen.remove("Roque")
    assert shell.state["form"][1:] == ("Roque", "Rogue"), "one click adds it again"

    broken = terms.user_terms_path()
    broken.write_text("{bozuk", encoding="utf-8")
    screen.open()
    screen.add("Roque", "Rogue")
    assert shell.state["unreadable"] and shell.job is None and broken.read_text(encoding="utf-8") == "{bozuk"


def test_character_names_correct_the_book_and_are_undone(opened: Any, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    shell, texts, screen = _screen(TermsScreen, opened)
    project = screen.project
    lines = [line for p in project.pages for line in p.lines]
    lines[1].words[0].text = "Rogua"
    before = [[w.to_dict() for w in line.words] for line in lines]
    screen.remove_name("Rogue")
    assert project.character_names == [] and shell.state["name_form"][1] == "Rogue"
    screen.add_name("  Rogue ")
    shell.finish_job()
    word = lines[1].words[0]
    assert word.text == "Rogue" and word.conf < texts.session.low_conf and "1 kelime" in shell.notices[-1]
    screen.add_name("Rogue")
    assert "zaten var" in shell.notices[-1] and shell.job is None
    texts.undo()
    assert [[w.to_dict() for w in line.words] for p in project.pages for line in p.lines] == before

    screen.find_names()
    assert "bulunamadı" in shell.notices[-1]
    monkeypatch.setattr(terms, "extract_character_names", lambda *_a, **_k: ["Rogue", "Kaptan"])
    screen.find_names()
    shell.finish_job()
    assert project.character_names == ["Rogue", "Kaptan"]


def test_a_word_of_the_page_goes_into_the_form(opened: Any) -> None:  # noqa: F811
    shell, _texts, screen = _screen(LayoutScreen, opened)
    page = screen.project.page_by_number(1)
    word = page.lines[3].words[0]
    other = TermsScreen(shell, screen.project, screen.check)
    shell.screens = {"terms": other}
    shell.show_screen = lambda name: shell.screens[name].open()
    shell.refresh = lambda: setattr(shell, "state", other.state())
    box = word.bbox
    screen.to_terms((box.x0 + box.x1) / 2 / page.width, (box.y0 + box.y1) / 2 / page.height)
    assert shell.state["form"][2] == "Rogue"
    other.open()
    assert shell.state["form"][2] == "", "only once"


@needs_fonts
def test_back_returns_to_where_the_menu_was_opened(start: Any, settings: Any, tmp_path: Path) -> None:  # noqa: F811
    ui = _opened(start, settings, make_book(tmp_path / "kitap.pdf"))
    for origin in ("check", "chapters", "export"):
        if origin != "check":
            ui.do(ui.shell.go, origin)
        ui.do(ui.shell.go, "terms")
        assert ui.state["screen"] == "terms"
        ui.do(ui.shell.back)
        assert ui.state["screen"] == origin
