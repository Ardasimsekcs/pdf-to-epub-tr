"""The screens opened from the menu, without their window."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from epubarchiver.ocr.postprocess import TermSet
from epubarchiver.web import terms
from epubarchiver.web.find import FindScreen
from epubarchiver.web.layout import LayoutScreen
from epubarchiver.web.template import TemplateScreen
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


def test_words_are_found_replaced_and_undone(opened: Any, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    shell, texts, screen = _screen(FindScreen, opened)
    project = screen.project
    before = _digest(project)
    learned: list[Any] = []
    monkeypatch.setattr(texts, "learn", learned.extend)
    screen.search("ROGUE", False, False)
    assert [r["word"] for r in shell.state["results"]] == ["Rogue", "Rogue’un", "rogue", "Rogue,"]
    assert shell.state["results"][0] == {"page": 1, "before": "", "word": "Rogue", "after": "şimdi kızıl kaleme"}
    screen.search("Rogue", True, True)
    assert shell.state["total"] == 3

    screen.step(-1)
    assert shell.state["current"] == 2
    screen.step(1)
    screen.replace("  ")
    assert "boş" in shell.notices[-1] and shell.state["total"] == 3
    screen.replace("Roque")
    assert shell.state["total"] == 2 and shell.state["current"] == 0 and learned[0][:3] == ("Rogue", "Roque", 1)
    screen.replace("Rogue2")
    assert shell.state["current"] == 0 and shell.state["total"] == 1, "a whole word only"
    screen.replace_all("Roque")
    assert shell.state["total"] == 0 and "1 yer" in shell.notices[-1] and "Roque," in _words(project)
    for _ in range(3):
        texts.undo()
    assert _digest(project) == before and shell.state["total"] == 3, "the list follows the book"

    screen.search("gel", False, False)
    old = shell.state["total"]
    screen.replace("gelgel")
    assert shell.state["total"] == old and (old == 1 or shell.state["current"] == 1)

    screen.search("istanbul", False, False)
    texts._go(1, 0, 0)
    screen.show(0)
    assert shell.screen == "check" and texts.session.index == 0 and shell.caret[2] - shell.caret[1] == len("İstanbul’un")


def test_template_is_used_as_soon_as_it_is_valid(opened: Any, tmp_path: Path) -> None:  # noqa: F811
    shell, _texts, screen = _screen(TemplateScreen, opened)
    book = screen.project.settings
    assert shell.state["preset"] == "default" and "<h2" in shell.state["preview"] and shell.state["is_default"]
    screen.preset("ornate")
    assert book.epub_template["preset"] == "ornate" and shell.dirty and not shell.state["is_default"]
    screen.make_default(True)
    screen.preset("big_num")
    assert shell.settings.default_epub_template == book.epub_template, "new books follow"

    good = book.epub_template
    screen.edit("<h2>{{bolum_adi}}</h2>", "", "")
    assert "icerik" in shell.state["errors"][0] and book.epub_template == good and shell.state["preview"] == ""
    screen.done()
    assert "hatayı düzelt" in shell.notices[-1]
    screen.open()
    assert shell.state["fields"][1] == "<h2>{{bolum_adi}}</h2>", "what was half written is not lost"
    screen.edit("<h2>{{bolum_adi}}</h2>{{icerik}}", "", "")
    assert shell.state["errors"] == [] and shell.state["preset"] == "custom" and book.epub_template["preset"] == "custom"

    shell.screen = "template"
    file = tmp_path / "şablon.json"
    shell.choose_target = lambda _name, _type, then, _folder: then(file.with_suffix(""))
    shell.choose_file = lambda _type, then: then(file)
    shell.error = lambda text, title="": shell.notices.append(title)
    mine = dict(book.epub_template)
    screen.save_file()
    screen.preset("default")
    assert book.epub_template == mine, "asks first"
    shell.asked[-1][1]("yes")
    assert book.epub_template == {} and shell.settings.default_epub_template == {}
    screen.load_file()
    assert book.epub_template == mine
    file.write_text("[1]", encoding="utf-8")
    screen.load_file()
    assert shell.notices[-1] == "Şablon alınamadı" and book.epub_template == mine


@needs_fonts
def test_back_returns_to_where_the_menu_was_opened(start: Any, settings: Any, tmp_path: Path) -> None:  # noqa: F811
    ui = _opened(start, settings, make_book(tmp_path / "kitap.pdf"))
    for origin in ("export", "chapters", "check"):
        ui.do(ui.shell.go, origin) if origin != "check" else ui.do(ui.shell.show_text)
        ui.do(ui.shell.go, "terms")
        assert ui.state["screen"] == "terms"
        ui.do(ui.shell.back)
        assert ui.state["screen"] == origin


@needs_fonts
def test_settings_are_kept_only_when_saved(start: Any, settings: Any, tmp_path: Path) -> None:  # noqa: F811
    ui = start(settings)
    ui.do(ui.shell.open, None)
    ui.do(ui.shell.go, "settings")
    values = ui.state["fields"][1]
    assert ui.state["screen"] == "settings" and not ui.state["book"]
    for wrong in ({"workers": 0}, {"workers": None}, {"low_conf": 101}, {"tesseract_path": "yok.exe"}, {"colour": "pembe"}):
        ui.do(ui.shell.tell, "settings", "save", [values | {"theme": "koyu"} | wrong])
        assert ui.state["screen"] == "settings" and settings.theme == "windows"
    tool = tmp_path / "tesseract.exe"
    tool.write_bytes(b"")
    ui.window.file = str(tool)
    ui.do(ui.shell.tell, "settings", "browse", [values | {"theme": "koyu"}])
    ui.wait(lambda: ui.state["fields"][1]["tesseract_path"] == str(tool))
    assert ui.state["fields"][1]["theme"] == "koyu", "what was chosen before stays"
    ui.do(ui.shell.tell, "settings", "save", [values | {"theme": "koyu", "colour": "grafit", "telemetry_consent": True}])
    assert ui.state["screen"] == "start" and ui.state["look"] == ["grafit", "koyu"] and settings.telemetry_consent


@needs_fonts
def test_settings_reach_the_open_book(start: Any, settings: Any, tmp_path: Path) -> None:  # noqa: F811
    ui = _opened(start, settings, make_book(tmp_path / "kitap.pdf"))
    ui.do(ui.shell.go, "settings")
    changed = ui.state["fields"][1] | {"low_conf": 100}
    ui.do(ui.shell.tell, "settings", "edit_template", [changed])
    assert ui.state["screen"] == "template" and settings.low_conf == 70
    ui.do(ui.shell.back)
    assert ui.state["screen"] == "settings" and ui.state["fields"][1] == changed
    ui.do(ui.shell.tell, "settings", "save", [changed])
    assert ui.state["screen"] == "export" and settings.low_conf == ui.shell.check.session.low_conf == 100
    ui.do(ui.shell.show_text)
    assert ui.state["waiting"] > 0


@needs_fonts
def test_the_book_opens_at_the_last_page_and_is_saved_elsewhere(start: Any, settings: Any, tmp_path: Path) -> None:  # noqa: F811
    ui = _opened(start, settings, make_book(tmp_path / "kitap.pdf"))
    ui.do(ui.shell.show_text)
    old = ui.shell.project_file
    ui.do(ui.shell.act, "go_chapter", [len(ui.state["chapters"]) - 1])
    page = ui.shell.check.page
    assert page > 1

    other = tmp_path / "Başka ad"
    ui.window.file = str(other)
    ui.do(ui.shell.save_as)
    ui.wait(lambda: ui.shell.project_file != old)
    ui.wait_idle()
    new = ui.shell.project_file
    assert new.name == "Başka ad.epubproje.json" and new.is_file() and old.is_file() and not ui.shell.dirty
    assert settings.recent_projects[0] == str(new)
    ui.do(ui.shell.save_as)
    ui.wait(lambda: ui.window.questions)
    ui.answer("Farklı kaydedilemedi", "ok")

    ui.do(ui.shell.go_home)
    ui.do(ui.shell.open_project, new)
    ui.wait(lambda: ui.state["screen"] == "check")
    assert ui.shell.check.page == page and ui.shell.check.session.index > 0
