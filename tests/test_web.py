"""The web interface without its window: what the user is shown and asked, step by step."""

from __future__ import annotations

import json
import re
import shutil
import threading
import time
import zipfile
from collections.abc import Callable, Iterator
from functools import partial
from pathlib import Path
from typing import Any

import pymupdf
import pytest

from epubarchiver import converter, jobs, learning, project_store
from epubarchiver.book_opening import project_file_for
from epubarchiver.models import LineRole, PageStatus, SourceKind, Style, StyleStatus
from epubarchiver.settings import AppSettings
from epubarchiver.web import app, book, chapters, check, export, find, layout, report, shell, template, terms, update
from epubarchiver.web import settings as settings_screen
from epubarchiver.web.book import BookShell
from epubarchiver.web.loop import Loop
from test_epub_uretici import make_book, needs_fonts

STATIC = Path(app.__file__).with_name("static")
SCRIPTS = (
    "ui.js", "page.js", "check.js", "export.js", "chapters.js", "layout.js", "terms.js", "find.js", "template.js", "settings.js",
    "report.js", "update.js",
)


NOTHING_OPEN = {"book": False, "look": ["gece", "windows"]}


class Store(dict):
    def value(self, key: str, default: Any = None) -> Any:
        return self.get(key, default)

    def setValue(self, key: str, value: Any) -> None:  # noqa: N802
        self[key] = value


class FakeWindow:
    def __init__(self) -> None:
        self.states: list[dict[str, Any]] = [{}]
        self.texts: list[dict[str, Any]] = []
        self.shell: Any = None
        self.questions: list[dict[str, Any]] = []
        self.notices: list[str] = []
        self.file: str | None = None
        self.closed = False

    def run_js(self, script: str) -> None:
        match = re.fullmatch(r"ui\.(\w+)\((.*)\)", script, re.S)
        assert match is not None
        if match[1] == "flush":
            self.shell.loop.post(self.shell.flushed, int(match[2]))
        elif match[1] != "ready":
            kinds = {"show": self.states, "ask": self.questions, "notice": self.notices, "text": self.texts}
            kinds[match[1]].append(json.loads(match[2]))

    def pick_file(self, directory: str, file_type: str) -> str | None:
        return self.file

    def pick_target(self, directory: str, name: str, file_type: str) -> str | None:
        self.offered = Path(directory) / name
        return self.file

    def set_title(self, title: str) -> None:
        self.title = title

    def close(self) -> None:
        self.closed = True


class Ui:
    """The user: waits for something to appear, then acts."""

    def __init__(self, settings: AppSettings) -> None:
        self.window = FakeWindow()
        self.window.shell = self.shell = BookShell(settings, self.window)
        self.shell.loop.start()

    def do(self, function: Callable[..., object], *args: object) -> None:
        self.shell.loop.post(function, *args)
        self.settle()
        self.settle()  # the page's answer to a flush comes behind the first

    def settle(self) -> None:
        done = threading.Event()
        self.shell.loop.post(done.set)
        assert done.wait(30)

    def wait(self, condition: Callable[[], object], seconds: float = 60) -> None:
        end = time.monotonic() + seconds
        while not condition():
            assert time.monotonic() < end, (self.state, self.window.questions[-1:], self.window.notices)
            time.sleep(0.01)

    @property
    def state(self) -> dict[str, Any]:
        return self.window.states[-1]

    def wait_idle(self) -> None:
        self.settle()
        self.wait(lambda: not self.shell.busy)
        self.settle()
        if self.shell.busy:
            self.wait_idle()

    def answer(self, title: str, key: str) -> None:
        self.wait(lambda: self.window.questions)
        question = self.window.questions.pop(0)
        assert question["title"] == title, question
        assert key in [c["key"] for c in question["choices"]]
        self.do(self.shell.answered, question["id"], key)


@pytest.fixture
def settings() -> AppSettings:
    settings = AppSettings(Store())
    settings.telemetry_consent_asked = settings.welcome_shown = True
    settings.auto_update_check = False  # no test may ask the network
    return settings


@pytest.fixture
def start(monkeypatch: pytest.MonkeyPatch, small_wordlist: Any) -> Iterator[Callable[[AppSettings], Ui]]:
    monkeypatch.setattr(jobs, "_resources", (small_wordlist, jobs.TermDictionary()))
    opened: list[Ui] = []

    def make(settings: AppSettings) -> Ui:
        opened.append(Ui(settings))
        return opened[-1]

    yield make
    for ui in opened:
        if ui.shell.job is not None:
            ui.shell.job.cancel()
            ui.shell.job.wait(20_000)
        ui.shell.loop.stop()


@pytest.fixture
def slow_scan(monkeypatch: pytest.MonkeyPatch) -> threading.Event:
    """Every page after the first waits for this event, so that a test can act in between."""
    go = threading.Event()
    original = converter.PageProcessor.process

    def process(self: Any, *args: Any, **kwargs: Any) -> Any:
        if not first.acquire(blocking=False):
            go.wait(20)
        return original(self, *args, **kwargs)

    first = threading.Semaphore(1)
    monkeypatch.setattr(converter.PageProcessor, "process", process)
    return go


def _long_book(path: Path) -> Path:
    """6 pages: some are still untouched when the pages in hand are done."""
    with pymupdf.open(make_book(path.with_name("kısa.pdf"))) as short, pymupdf.open() as doc:
        for _ in range(2):
            doc.insert_pdf(short)
        doc.save(path)
    return path


def _scanned_on_disk(pdf: Path) -> int:
    project = project_store.load(project_file_for(pdf)).project
    return sum(p.status is not PageStatus.NEW for p in project.pages)


@needs_fonts
def test_pdf_is_opened_read_and_listed(start: Any, settings: AppSettings, tmp_path: Path) -> None:
    pdf = make_book(tmp_path / "Şafağın Çığlığı.pdf")
    ui = start(settings)
    ui.window.file = str(pdf)
    ui.do(ui.shell.open, None)
    assert ui.state == {"screen": "start", "busy": "", "books": [], **NOTHING_OPEN}

    ui.do(ui.shell.pick, "PDF (*.pdf)")
    ui.wait(lambda: ui.state["screen"] == "check")
    ui.wait_idle()

    phases = list(dict.fromkeys(s["phase"] for s in ui.window.states if s.get("running")))
    assert phases[:2] == ["Sayfalar okunuyor", "Bölüm başlıkları bulunuyor"]
    assert ui.state["info"] == "3 sayfa tarandı · Kaydedildi" and len(ui.state["chapters"]) >= 3
    assert ui.state["title"] == "Şafağın Çığlığı" and ui.window.title.startswith("Şafağın Çığlığı — ")
    assert ui.window.questions == [] and not ui.shell.dirty and _scanned_on_disk(pdf) == 3
    ui.do(ui.shell.go_home)
    assert ui.state["screen"] == "start" and ui.shell.project is None and len(ui.state["books"]) == 1
    assert ui.shell.may_close_now()

    again = start(settings)
    again.do(again.shell.open, None)
    (book,) = again.state["books"]
    assert book["title"] == "Şafağın Çığlığı" and book["action"] == "Devam et" and book["path"] == str(project_file_for(pdf))


@needs_fonts
def test_scan_is_stopped_then_resumed(start: Any, settings: AppSettings, tmp_path: Path, slow_scan: threading.Event) -> None:
    settings.workers = 1
    settings.auto_style_scan = False
    pdf = _long_book(tmp_path / "kitap.pdf")
    ui = start(settings)
    ui.do(ui.shell.open, pdf)
    ui.wait(lambda: ui.state.get("done") == 1)
    ui.do(ui.shell.cancel_job)
    assert ui.state["stopping"] and ui.state["phase"] == "Durduruluyor…"
    slow_scan.set()
    ui.wait_idle()
    read = _scanned_on_disk(pdf)
    assert 1 <= read < 6
    assert ui.state["phase"] == "Tarama durdu" and ui.state["button"] == "Taramayı sürdür"
    assert ui.state["done"] == read and ui.state["total"] == 6

    ui.do(ui.shell.scan)
    ui.wait(lambda: ui.state["screen"] == "check")
    ui.wait_idle()
    assert min(s["done"] for s in ui.window.states if s.get("phase") == "Sayfalar okunuyor" and s["done"] > read) > read
    assert _scanned_on_disk(pdf) == 6


@needs_fonts
def test_closing_during_a_scan_keeps_the_pages_and_resumes_with_one_click(
    start: Any, settings: AppSettings, tmp_path: Path, slow_scan: threading.Event
) -> None:
    settings.workers = 1
    settings.auto_style_scan = False
    pdf = _long_book(tmp_path / "kitap.pdf")
    ui = start(settings)
    ui.do(ui.shell.open, pdf)
    ui.wait(lambda: ui.state.get("done") == 1)

    assert not ui.shell.may_close_now()
    ui.answer("İş sürüyor", "stay")
    assert not ui.window.closed and ui.shell.busy and not ui.shell.job.cancelled

    assert not ui.shell.may_close_now()
    ui.answer("İş sürüyor", "stop")
    assert not ui.window.closed, "the window waits until the pages are on disk"
    slow_scan.set()
    ui.wait(lambda: ui.window.closed)
    read = _scanned_on_disk(pdf)
    assert 1 <= read < 6

    again = start(settings)
    again.do(again.shell.open, None)
    (book,) = again.state["books"]
    assert book["action"] == "Sürdür" and book["pending"] == f"{read}/6 sayfa tarandı"
    again.do(again.shell.open_recent, book["path"])
    again.wait(lambda: again.state["screen"] == "check")
    assert _scanned_on_disk(pdf) == 6


@needs_fonts
def test_moved_changed_and_corrupt_books(start: Any, settings: AppSettings, tmp_path: Path) -> None:
    pdf = make_book(tmp_path / "kitap.pdf")
    ui = start(settings)
    ui.do(ui.shell.open, pdf)
    ui.wait(lambda: ui.state["screen"] == "check")
    ui.wait_idle()
    project_file = project_file_for(pdf)

    ui.do(ui.shell.go_home)
    moved = tmp_path / "yeni yer" / "taşındı.pdf"
    moved.parent.mkdir()
    shutil.move(pdf, moved)
    other = start(settings)
    other.do(other.shell.open, None)
    other.do(other.shell.open_recent, str(project_file))
    other.answer("PDF bulunamadı", "no")
    assert other.state["screen"] == "start" and other.shell.project is None

    other.window.file = str(moved)
    other.do(other.shell.open_recent, str(project_file))
    other.answer("PDF bulunamadı", "pick")
    other.wait(lambda: other.state["screen"] == "check")
    assert other.shell.dirty and not other.shell.may_close_now()
    other.answer("Kaydedilmemiş değişiklikler", "save")
    assert other.window.closed and project_store.load(project_file).pdf_found

    with moved.open("ab") as handle:
        handle.write(b"\n% degisti\n")
    third = start(settings)
    third.do(third.shell.open, project_file)
    third.answer("PDF değişmiş", "no")
    assert third.state["screen"] == "start"

    fresh = make_book(tmp_path / "bozuk.pdf")
    project_file_for(fresh).write_text("{bozuk", encoding="utf-8")
    third.do(third.shell.open_file, fresh)
    third.answer("Kitabın kayıt dosyası bozuk", "new")
    third.wait(lambda: third.state["screen"] == "check")
    assert list(tmp_path.glob("bozuk*.bak"))


@needs_fonts
def test_back_to_the_start_screen_and_what_waits(start: Any, settings: AppSettings, tmp_path: Path) -> None:
    settings.auto_style_scan = False
    pdf = make_book(tmp_path / "kitap.pdf")
    ui = start(settings)
    ui.do(ui.shell.open, pdf)
    ui.wait(lambda: ui.state["screen"] == "check")
    ui.wait_idle()
    before = ui.shell.project.metadata.title

    ui.shell.project.metadata.title = "Vazgeçilen ad"
    ui.do(ui.shell.changed)
    ui.do(ui.shell.go_home)
    ui.answer("Kaydedilmemiş değişiklikler", "cancel")
    assert ui.state["screen"] == "check"
    ui.do(ui.shell.go_home)
    ui.answer("Kaydedilmemiş değişiklikler", "discard")
    assert ui.state["screen"] == "start" and not ui.shell.dirty
    assert ui.state["books"][0]["title"] == (before or "kitap")

    project_file = Path(ui.state["books"][0]["path"])
    project = project_store.load(project_file).project
    body = [line for line in project.pages[1].lines if line.role is LineRole.BODY and len(line.words) > 1]
    body[0].words[0].text, body[0].words[0].conf = "qzxwv", 5.0
    body[1].words[1].style, body[1].words[1].style_status = Style.ITALIC, StyleStatus.PENDING
    project_store.save(project, project_file)
    ui.do(ui.shell.open_recent, str(project_file))
    ui.wait(lambda: ui.state["screen"] == "check")
    ui.wait_idle()
    assert ui.state["waiting"] == sum(c["waiting"] for c in ui.state["chapters"]) == 2
    ui.do(ui.shell.go_home)
    assert ui.state["books"][0]["pending"] == "2 kontrol bekliyor"


def test_manual_is_opened_or_offered(start: Any, settings: AppSettings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    opened: list[object] = []
    monkeypatch.setattr(book.os, "startfile", opened.append, raising=False)
    monkeypatch.setattr(book.webbrowser, "open", opened.append)
    monkeypatch.setattr(book, "manual_pdf_path", lambda: tmp_path / "KULLANIM.pdf")
    ui = start(settings)
    ui.do(ui.shell.show_manual)
    assert opened == [tmp_path / "KULLANIM.pdf"] and not ui.window.questions
    monkeypatch.setattr(book, "manual_pdf_path", lambda: None)
    ui.do(ui.shell.show_manual)
    ui.answer("Kullanım kılavuzu açılamadı", "web")
    assert opened[1:] == [book.MANUAL_URL]


def test_first_start_asks_once_and_never_grants_by_itself(start: Any) -> None:
    settings = AppSettings(Store())
    ui = start(settings)
    ui.do(ui.shell.open, None)
    assert ui.state == {"screen": "welcome", "intro": True, "consent": True, **NOTHING_OPEN}
    assert not settings.telemetry_consent_asked
    ui.do(ui.shell.welcomed, False)
    assert ui.state["screen"] == "start"
    assert settings.telemetry_consent_asked and not settings.telemetry_consent and settings.welcome_shown

    again = start(settings)
    again.do(again.shell.open, None)
    assert again.state["screen"] == "start"


def test_an_empty_store_is_not_replaced_by_the_real_settings() -> None:
    store = Store()
    assert AppSettings(store).store is store
    with pytest.raises(AssertionError):
        AppSettings()


def test_wrong_files_and_errors_are_told(start: Any, settings: AppSettings, tmp_path: Path) -> None:
    ui = start(settings)
    ui.do(ui.shell.open, None)
    ui.do(ui.shell.open_file, tmp_path / "resim.png")
    ui.answer("Hata", "ok")
    broken = tmp_path / "bozuk.pdf"
    broken.write_bytes(b"PDF degil")
    ui.do(ui.shell.open_file, broken)
    ui.answer("Hata", "ok")
    ui.wait_idle()
    assert ui.state == {"screen": "start", "busy": "", "books": [], **NOTHING_OPEN}
    ui.do(ui.shell.open_recent, "C:/baska/yer.epubproje.json")
    assert not ui.shell.busy, "the page may only name books from the list"

    ui.do(lambda: 1 / 0)
    ui.answer("Hata", "ok")
    question = ui.window.questions
    ui.do(ui.shell.answered, 999, "ok")
    assert question == []


def test_a_job_that_never_ends_does_not_keep_the_window(
    start: Any, settings: AppSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(shell, "CLOSE_WAIT_S", 0.2)
    go = threading.Event()

    class Stuck(jobs.Job):
        def work(self) -> None:
            go.wait(20)

    ui = start(settings)
    ui.do(ui.shell.start_job, Stuck())
    assert not ui.shell.may_close_now()
    ui.answer("İş sürüyor", "stop")
    ui.wait(lambda: ui.window.closed, 10)
    go.set()


def test_loop_keeps_order_ticks_and_survives_errors() -> None:
    seen: list[object] = []
    ticks: list[float] = []
    loop = Loop(lambda: ticks.append(time.monotonic()), seen.append)
    loop.start()
    for n in range(100):
        loop.post(seen.append, n)
    loop.post(lambda: 1 / 0)
    loop.post(seen.append, "son")
    time.sleep(1.3)
    loop.stop()
    assert seen[:100] == list(range(100)) and isinstance(seen[100], ZeroDivisionError) and seen[101] == "son"
    assert 2 <= len(ticks) <= 3


def test_page_uses_only_local_files_and_never_html_from_data() -> None:
    page, style = ((STATIC / name).read_text(encoding="utf-8") for name in ("index.html", "style.css"))
    script = "".join((STATIC / name).read_text(encoding="utf-8") for name in SCRIPTS)
    assert not re.search(r"https?://", page + script + style)
    assert not re.search(r"innerHTML|insertAdjacentHTML|outerHTML|document\.write|\beval\b", script)
    for name in re.findall(r"url\('(.+?)'\)", (STATIC / "fonts" / "fonts.css").read_text(encoding="utf-8")):
        assert (STATIC / "fonts" / name).is_file()
    ids = set(re.findall(r'id="([\w-]+)"', page))
    assert set(re.findall(r"\bel\('([\w-]+)'\)", script)) <= ids
    # colours are named in one place only
    assert not re.search(r"#[0-9a-f]{3,6}\b", style.split("* { box-sizing", 1)[1])


def test_the_page_calls_only_what_python_offers() -> None:
    script = "".join((STATIC / name).read_text(encoding="utf-8") for name in SCRIPTS)
    called = set(re.findall(r"api\(\)\.(\w+)", script)) | set(re.findall(r"\bcall\('(\w+)'", script))
    assert called and all(callable(getattr(app.BookApi, name, None)) for name in called)
    acts = set(re.findall(r"\bact\('(\w+)'|call\('act', '(\w+)'", script))
    assert {a or b for a, b in acts} == check.ACTIONS and all(callable(getattr(check.CheckScreen, a)) for a in check.ACTIONS)
    for names, screen, offered in (
        (r"tellExport", export.ExportScreen, export.ACTIONS),
        (r"(?:tellChapters|chapterDoes)", chapters.ChaptersScreen, chapters.ACTIONS),
        (r"tellLayout", layout.LayoutScreen, layout.ACTIONS),
        (r"(?:tellFind|thenFind)", find.FindScreen, find.ACTIONS),
        (r"(?:tellTemplate|templateDoes)", template.TemplateScreen, template.ACTIONS),
        (r"tellSettings", settings_screen.SettingsScreen, settings_screen.ACTIONS),
        (r"tellReport", report.ReportScreen, report.ACTIONS),
        (r"tellUpdate", update.UpdateScreen, update.ACTIONS),
        (r"tellTerms", terms.TermsScreen, terms.ACTIONS),
    ):
        assert set(re.findall(rf"\b{names}\('(\w+)'", script)) == offered == screen.actions
        assert all(callable(getattr(screen, name)) for name in offered)


def test_the_empty_window_has_the_colour_of_the_page() -> None:
    style = (STATIC / "style.css").read_text(encoding="utf-8")
    blocks = dict(re.findall(r'\[data-renk="(\w+)"\] \{\s+--ground: light-dark\((.+?)\);', style))
    assert {name: tuple(colours.split(", ")) for name, colours in blocks.items()} == app.GROUNDS


def test_the_window_opens_as_it_was_left() -> None:
    settings = AppSettings(Store())
    place = app.WindowPlace(*settings.window)
    place.resize(1000, 700)
    place.resize(160, 28)
    place.maximize()
    place.resize(1920, 1040)
    settings.window = (place.width, place.height, place.maximized)
    assert settings.window == (1000, 700, True)
    settings.store.setValue("window/size", "bozuk")
    assert settings.window == (1180, 820, False)


def test_missing_webview2_opens_no_window(monkeypatch: pytest.MonkeyPatch, settings: AppSettings) -> None:
    offered: list[bool] = []
    monkeypatch.setattr(app, "webview2_version", lambda: None)
    monkeypatch.setattr(app, "_offer_webview2", lambda: offered.append(True))
    assert app.run(settings) == app.NO_WEBVIEW2 and offered == [True]


@needs_fonts
def test_text_typed_while_the_dictionary_works_is_kept(
    start: Any, settings: AppSettings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ui = start(settings)
    ui.do(ui.shell.open, make_book(tmp_path / "Kitap.pdf"))
    ui.wait(lambda: ui.state["screen"] == "check")
    ui.wait_idle()
    go, original = threading.Event(), jobs.CorrectionWorker.work
    monkeypatch.setattr(jobs.CorrectionWorker, "work", lambda self: (go.wait(20), original(self))[1])
    screen = ui.shell.check
    number = next(i for i, p in enumerate(screen.session.current().paragraphs) if p.kind == "paragraph")
    screen._term = learning.TermSuggestion("yanlşş", "yanlış", 8, 8)
    ui.do(ui.shell.act, "add_term", [False])
    assert ui.shell.busy and ui.state["busy"]
    ui.do(ui.shell.act, "edit", [number, [["Bu arada yazılan cümle.", "normal"]]])
    go.set()
    ui.wait_idle()
    assert screen.session.current().paragraphs[number].plain_text() == "Bu arada yazılan cümle."
    assert ui.shell.project.book_terms and not ui.state["busy"]


def _opened(start: Any, settings: AppSettings, pdf: Path) -> Ui:
    ui = start(settings)
    ui.do(ui.shell.open, pdf)
    ui.wait(lambda: ui.state["screen"] == "check")
    ui.wait_idle()
    ui.do(ui.shell.act, "go", ["export"])
    assert ui.state["screen"] == "export"
    return ui


@needs_fonts
def test_a_book_becomes_an_epub(start: Any, settings: AppSettings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ui = _opened(start, settings, make_book(tmp_path / "Kitap.pdf"))
    tell = partial(ui.shell.tell, "export")
    ui.do(tell, "details", ["  Şafağın  Çığlığı: 1 ", "Örnek Yazar"])
    ui.do(tell, "open_cover", [])
    ui.do(tell, "show_cover", [99])
    assert ui.state["pick"]["number"] == ui.state["pick"]["pages"] and ui.state["pick"]["src"].endswith("_kapak.jpg")
    ui.do(tell, "show_cover", [2])
    ui.do(tell, "use_cover", [])
    assert ui.state["pick"] is None and "0002_kapak" in ui.state["cover"]["src"]

    ui.do(tell, "no_cover", [True])
    assert ui.state["no_cover"] and ui.shell.project.metadata.cover == converter.NO_COVER
    ui.do(tell, "no_cover", [False])
    assert "0002_kapak" in ui.state["cover"]["src"], "the chosen page comes back"
    ui.do(tell, "front_matter", [True])
    options = ui.shell.project.settings
    assert options.include_front_matter and "scene_breaks" not in ui.state

    ui.window.file = str(tmp_path / "çıktı" / "Kitabım")
    (tmp_path / "çıktı").mkdir()
    ui.do(tell, "create", [])
    if ui.state["waiting"]:
        ui.wait(lambda: ui.window.questions or ui.shell.exported)
        if ui.window.questions:
            ui.do(ui.shell.answered, ui.window.questions.pop(0)["id"], "go")
    ui.wait(lambda: ui.state.get("done"))
    ui.wait_idle()
    assert ui.window.offered == tmp_path / "Şafağın Çığlığı 1.epub"
    made = tmp_path / "çıktı" / "Kitabım.epub"
    assert ui.state["done"] == str(made) and ui.state["info"] == "Kaydedildi"
    with zipfile.ZipFile(made) as epub:
        opf = next(epub.read(n).decode("utf-8") for n in epub.namelist() if n.endswith(".opf"))
    assert "Şafağın Çığlığı: 1" in opf and "Örnek Yazar" in opf

    shown: list[Path] = []
    monkeypatch.setattr(book, "reveal_in_file_manager", shown.append)
    ui.do(tell, "show_folder", [])
    assert shown.pop() == made
    ui.do(ui.shell.go_home)
    (card,) = ui.state["books"]
    assert card["pending"] == "EPUB hazır" and card["epub"]
    ui.do(ui.shell.show_epub, card["path"])
    ui.do(ui.shell.show_epub, "C:/baska.epubproje.json")
    assert shown == [made]

    # opened and closed again it is still ready; once something changes it is not
    ui.do(ui.shell.open_recent, card["path"])
    ui.wait(lambda: ui.state["screen"] == "check")
    ui.wait_idle()
    ui.do(ui.shell.go_home)
    assert ui.state["books"][0]["pending"] == "EPUB hazır"
    ui.do(ui.shell.open_recent, card["path"])
    ui.wait(lambda: ui.state["screen"] == "check")
    ui.wait_idle()
    ui.do(ui.shell.act, "go", ["export"])
    ui.do(tell, "details", ["Başka", "Örnek Yazar"])
    ui.do(ui.shell.go_home)
    ui.answer("Kaydedilmemiş değişiklikler", "save")
    assert ui.state["books"][0]["pending"] != "EPUB hazır" and ui.state["books"][0]["epub"]


@needs_fonts
def test_what_is_open_is_asked_before_the_epub(start: Any, settings: AppSettings, tmp_path: Path) -> None:
    ui = _opened(start, settings, make_book(tmp_path / "Kitap.pdf"))
    tell, project = partial(ui.shell.tell, "export"), ui.shell.project
    ui.window.file = str(tmp_path / "Kitap.epub")
    for page in project.pages:
        for line in page.lines:
            for word in line.words:
                word.style, word.style_status = Style.NORMAL, StyleStatus.NONE
        page.source_kind = SourceKind.SCANNED
    word = next(ln for ln in project.pages[1].lines if ln.role is LineRole.BODY).words[0]
    word.style, word.style_status = Style.ITALIC, StyleStatus.PENDING
    ui.do(ui.shell.check.reload)

    ui.do(tell, "create", [])
    ui.answer("1 italik/kalın onay bekliyor", "no")
    assert ui.state["screen"] == "export" and not ui.shell.busy
    ui.do(tell, "create", [])
    ui.answer("1 italik/kalın onay bekliyor", "look")
    assert ui.state["screen"] == "check" and ui.state["bar"]["text"] == "Burası italik olsun mu?"

    word.style, word.style_status = Style.NORMAL, StyleStatus.NONE
    ui.shell.style_scanned = False
    ui.do(ui.shell.act, "go", ["export"])
    ui.do(tell, "create", [])
    ui.answer("Stil taraması yapılmadı", "find")
    ui.wait(lambda: ui.state["screen"] == "check")
    ui.wait_idle()
    assert ui.shell.style_scanned

    # a page that was never read: read first, then the EPUB comes by itself
    ui.shell.project.pages[-1].status = PageStatus.NEW
    ui.shell.project.pages[-1].lines = []
    ui.do(ui.shell.act, "go", ["export"])
    ui.do(tell, "create", [])
    ui.answer("Taranmamış sayfalar", "scan")
    ui.wait(lambda: ui.state.get("done"))
    ui.wait_idle()
    assert (tmp_path / "Kitap.epub").is_file() and all(p.status is not PageStatus.NEW for p in ui.shell.project.pages)


@needs_fonts
def test_an_epub_that_cannot_be_written_is_told(start: Any, settings: AppSettings, tmp_path: Path) -> None:
    ui = _opened(start, settings, make_book(tmp_path / "Kitap.pdf"))
    target = tmp_path / "Kitap.epub"
    target.mkdir()
    ui.do(ui.shell.export_to, target)
    ui.wait(lambda: ui.window.questions)
    ui.wait_idle()
    assert ui.window.questions[0]["title"] == "Hata" and ui.state["screen"] == "export" and not ui.state["done"]


@needs_fonts
def test_scene_break_menu_save_reload_and_busy_guard(
    start: Any, settings: AppSettings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pdf = make_book(tmp_path / "Kitap.pdf")
    ui = _opened(start, settings, pdf)
    assert ui.state["screen"] == "export" and "scene_breaks" not in ui.state

    # Menu item from another screen switches to check and opens the dialog
    ui.do(ui.shell.open_scene_break)
    assert ui.state["screen"] == "check" and ui.state["scene_dialog"] is not None

    # Apply custom code, verify save & reload
    code = '<hr style="width: 40%;" />'
    ui.do(ui.shell.act, "edit_scene_break", ["code", "", code])
    ui.do(ui.shell.act, "apply_scene_break", [])
    assert ui.state["scene_dialog"] is None
    assert ui.state["scene_mark"] == {"kind": "code", "scene": [["hr", []]], "gap": [["hr", []]]}
    assert ui.shell.dirty and ui.state["undo"] == "Sahne geçişini değiştir"

    # Undo & redo work from another screen too
    ui.do(ui.shell.act, "go", ["export"])
    assert ui.state["screen"] == "export"
    ui.do(ui.shell.act, "undo", [False])
    assert ui.shell.project.settings.scene_break is None
    ui.do(ui.shell.act, "undo", [True])
    assert ui.shell.project.settings.scene_break.value == code

    # Save and reopen: setting persists
    ui.do(ui.shell.save)
    ui.wait_idle()
    reloaded = project_store.load(ui.shell.project_file).project
    assert reloaded.settings.scene_break is not None and reloaded.settings.scene_break.value == code

    # Heavy job running: menu open_scene_break and direct apply do not mutate the book mid-job
    ui.do(ui.shell.show_text)
    go, original = threading.Event(), jobs.CorrectionWorker.work
    monkeypatch.setattr(jobs.CorrectionWorker, "work", lambda self: (go.wait(20), original(self))[1])
    ui.shell.check._term = learning.TermSuggestion("yanlşş", "yanlış", 8, 8)
    ui.do(ui.shell.act, "add_term", [False])
    assert ui.shell.busy
    ui.do(ui.shell.open_scene_break)
    assert ui.state["scene_dialog"] is None
    assert ui.shell.project.settings.scene_break.value == code
    go.set()
    ui.wait_idle()
    assert ui.shell.project.settings.scene_break.value == code


@needs_fonts
def test_remove_recent_keeps_all_files_and_guards_busy_and_unknown(
    start: Any, settings: AppSettings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache_root = tmp_path / "cache_root"
    monkeypatch.setenv("LOCALAPPDATA", str(cache_root))

    pdf1 = make_book(tmp_path / "Birinci Kitap.pdf")
    pdf2 = make_book(tmp_path / "İkinci Kitap.pdf")
    ui = start(settings)

    # Open book 1, jump to last chapter (page > 1), save .bak + dummy epub, return home
    ui.do(ui.shell.open, pdf1)
    ui.wait(lambda: ui.state["screen"] == "check")
    ui.wait_idle()
    ui.do(ui.shell.act, "go_chapter", [len(ui.state["chapters"]) - 1])
    page1 = ui.shell.check.page
    assert page1 > 1
    proj1 = ui.shell.project_file
    bak1 = proj1.with_name(proj1.name + ".bak")
    project_store.save(ui.shell.project, proj1)  # creates .bak
    epub1 = tmp_path / "Birinci Kitap.epub"
    epub1.write_bytes(b"epub")
    ui.shell.epub, ui.shell.exported = str(epub1), True
    cache1 = ui.shell.check.loader.cache.directory
    cache1.mkdir(parents=True, exist_ok=True)
    cache_marker = cache1 / "0001.png"
    cache_marker.write_bytes(b"png")
    ui.do(ui.shell.go_home)
    assert ui.state["screen"] == "start"

    # Open book 2 and return home
    ui.do(ui.shell.open_file, pdf2)
    ui.wait(lambda: ui.state["screen"] == "check")
    ui.wait_idle()
    proj2 = ui.shell.project_file
    ui.do(ui.shell.go_home)
    assert ui.state["screen"] == "start" and len(ui.state["books"]) == 2
    book2_before = next(b for b in ui.state["books"] if b["path"] == str(proj2))

    # Unknown path is ignored
    ui.do(ui.shell.remove_recent, str(tmp_path / "Olmayan.epubproje.json"))
    assert len(ui.state["books"]) == 2 and ui.window.notices == []

    # Busy state blocks removal
    go = threading.Event()

    class Hold(jobs.Job):
        def work(self) -> None:
            go.wait(20)

    ui.do(ui.shell.start_job, Hold())
    assert ui.shell.busy
    ui.do(ui.shell.remove_recent, str(proj1))
    assert len(ui.state["books"]) == 2
    go.set()
    ui.wait_idle()

    # Non-start screen blocks removal
    ui.do(ui.shell.open_project, proj2)
    ui.wait(lambda: ui.state["screen"] == "check")
    ui.wait_idle()
    ui.do(ui.shell.remove_recent, str(proj1))
    assert str(proj1) in settings.recent_projects
    ui.do(ui.shell.go_home)

    # Remove book 1 on start screen: no confirmation dialog, files untouched, book 2 untouched
    ui.do(ui.shell.remove_recent, str(proj1))
    assert ui.window.questions == []
    assert [b["path"] for b in ui.state["books"]] == [str(proj2)]
    assert ui.state["books"][0] == book2_before
    assert ui.window.notices[-1] == "“Birinci Kitap” listeden kaldırıldı. Dosyaları yerinde duruyor."
    assert proj1.is_file() and bak1.is_file() and pdf1.is_file() and epub1.is_file() and cache_marker.is_file()

    # Reopen book 1: comes back to the list and preserves its last page
    ui.do(ui.shell.open_project, proj1)
    ui.wait(lambda: ui.state["screen"] == "check")
    ui.wait_idle()
    ui.settle()
    assert ui.shell.check.page == page1
    ui.do(ui.shell.go_home)
    assert {b["path"] for b in ui.state["books"]} == {str(proj1), str(proj2)}


@needs_fonts
def test_delete_recent_book_flow_and_guards(
    start: Any, settings: AppSettings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from epubarchiver import book_removal

    cache_root = tmp_path / "localappdata"
    monkeypatch.setenv("LOCALAPPDATA", str(cache_root))

    pdf1 = make_book(tmp_path / "Silinecek Kitap.pdf")
    pdf2 = make_book(tmp_path / "Kalacak Kitap.pdf")
    ui = start(settings)

    ui.do(ui.shell.open, pdf1)
    ui.wait(lambda: ui.state["screen"] == "check")
    ui.wait_idle()
    proj1 = ui.shell.project_file
    bak1 = proj1.with_name(proj1.name + ".bak")
    project_store.save(ui.shell.project, proj1)
    epub1 = tmp_path / "Silinecek Kitap.epub"
    epub1.write_bytes(b"epub")
    cache1 = ui.shell.check.loader.cache.directory
    cache1.mkdir(parents=True, exist_ok=True)
    (cache1 / "0001.png").write_bytes(b"png")
    ui.do(ui.shell.go_home)

    ui.do(ui.shell.open_file, pdf2)
    ui.wait(lambda: ui.state["screen"] == "check")
    ui.wait_idle()
    proj2 = ui.shell.project_file
    ui.do(ui.shell.go_home)
    assert len(ui.state["books"]) == 2

    # Mock recycler so real Recycle Bin is never touched
    mode = {"kind": "ok"}

    def fake_recycler(paths: Any, *, hwnd: int | None = None) -> book_removal.RecycleOutcome:
        batch = [Path(p) for p in paths]
        if mode["kind"] == "aborted":
            return book_removal.RecycleOutcome(code=0, aborted=True)
        if mode["kind"] == "locked":
            return book_removal.RecycleOutcome(code=32, aborted=False)
        if mode["kind"] == "partial":
            if batch[0].name.endswith(".bak"):
                return book_removal.RecycleOutcome(code=32, aborted=False)
            batch[0].unlink()
            return book_removal.RecycleOutcome(code=0, aborted=False)
        for p in batch:
            p.unlink()
        return book_removal.RecycleOutcome(code=0, aborted=False)

    monkeypatch.setattr(book_removal, "send_to_recycle_bin", fake_recycler)

    # Unknown path ignored
    ui.do(ui.shell.delete_recent, str(tmp_path / "Yok.epubproje.json"))
    assert ui.window.questions == []

    # Cancel confirmation -> nothing deleted, book stays
    ui.do(ui.shell.delete_recent, str(proj1))
    assert len(ui.window.questions) == 1
    q = ui.window.questions[0]
    assert q["title"] == "“Silinecek Kitap” silinsin mi?"
    assert proj1.name in q["text"] and bak1.name in q["text"] and str(proj1.parent) in q["text"]
    assert "Geri Dönüşüm Kutusu" in q["text"] and "PDF ve EPUB" in q["text"]
    assert "Windows kalıcı silmeden önce ayrıca sorar" in q["text"]
    assert q["cancel"] == "no" and q["primary"] == ""
    ui.answer("“Silinecek Kitap” silinsin mi?", "no")
    assert proj1.is_file() and bak1.is_file() and cache1.is_dir() and len(ui.state["books"]) == 2

    # Windows warning aborted -> book stays, no error
    mode["kind"] = "aborted"
    ui.do(ui.shell.delete_recent, str(proj1))
    ui.answer("“Silinecek Kitap” silinsin mi?", "yes")
    ui.wait_idle()
    assert ui.window.questions == [] and proj1.is_file() and cache1.is_dir() and len(ui.state["books"]) == 2

    # Locked file -> book stays, error shown
    mode["kind"] = "locked"
    ui.do(ui.shell.delete_recent, str(proj1))
    ui.answer("“Silinecek Kitap” silinsin mi?", "yes")
    ui.wait(lambda: ui.window.questions)
    ui.wait_idle()
    ui.answer("Silinemedi", "ok")
    assert proj1.is_file() and cache1.is_dir() and len(ui.state["books"]) == 2

    # Busy blocks delete_recent
    go = threading.Event()

    class Hold(jobs.Job):
        def work(self) -> None:
            go.wait(20)

    ui.do(ui.shell.start_job, Hold())
    ui.do(ui.shell.delete_recent, str(proj1))
    assert ui.window.questions == []
    go.set()
    ui.wait_idle()

    # Successful delete -> proj + bak + cache gone, PDF + EPUB stay, notice shown
    mode["kind"] = "ok"
    ui.do(ui.shell.delete_recent, str(proj1))
    ui.answer("“Silinecek Kitap” silinsin mi?", "yes")
    ui.wait_idle()
    assert not proj1.exists() and not bak1.exists() and not cache1.exists()
    assert pdf1.is_file() and epub1.is_file()
    assert [b["path"] for b in ui.state["books"]] == [str(proj2)]
    assert ui.window.notices[-1] == "“Silinecek Kitap” silindi. PDF ve EPUB yerinde duruyor."

    # Partial delete on book 2 (bak stays) -> removed from list, remaining file named
    bak2 = proj2.with_name(proj2.name + ".bak")
    bak2.write_text("{}", encoding="utf-8")
    mode["kind"] = "partial"
    ui.do(ui.shell.delete_recent, str(proj2))
    ui.answer("“Kalacak Kitap” silinsin mi?", "yes")
    ui.wait_idle()
    assert not proj2.exists() and bak2.is_file() and ui.state["books"] == []
    assert bak2.name in ui.window.notices[-1]

    # Disappeared while confirmation dialog was open -> already_gone notice
    pdf3 = make_book(tmp_path / "Kaybolan.pdf")
    ui.do(ui.shell.open_file, pdf3)
    ui.wait(lambda: ui.state["screen"] == "check")
    ui.wait_idle()
    proj3 = ui.shell.project_file
    ui.do(ui.shell.go_home)
    ui.do(ui.shell.delete_recent, str(proj3))
    proj3.unlink()
    ui.answer("“Kaybolan” silinsin mi?", "yes")
    ui.wait_idle()
    assert ui.state["books"] == [] and "zaten yok" in ui.window.notices[-1]
