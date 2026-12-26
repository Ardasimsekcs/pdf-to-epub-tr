"""Safety net for moving logic out of ``epubarchiver/ui`` (0.7.0, stage 3).

A fixed list of edits is played through the real window. The project after every step and the
exported EPUB must stay identical to ``tests/data/tasima_beklenen.json``, which was recorded
before the first move. Re-record only for an intended behaviour change:
``TASIMA_KAYDET=1 pytest tests/test_tasima_guvenlik.py``.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import zipfile
from collections.abc import Callable
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PyQt6.QtWidgets")

import pymupdf  # noqa: E402
from PyQt6.QtCore import QSettings  # noqa: E402
from PyQt6.QtGui import QTextCursor  # noqa: E402
from PyQt6.QtWidgets import QApplication, QInputDialog, QMessageBox  # noqa: E402

from conftest import make_page  # noqa: E402
from epubarchiver import converter, project_store  # noqa: E402
from epubarchiver.editor_session import EditorSession, Item  # noqa: E402
from epubarchiver.models import (  # noqa: E402
    BBox,
    Chapter,
    LineRole,
    Metadata,
    PageStatus,
    ParaStart,
    Project,
    SceneBreak,
    SourceKind,
    Style,
    StyleStatus,
)
from epubarchiver.names import new_character_names  # noqa: E402
from epubarchiver.ocr.postprocess import TermDictionary, term_row_problems  # noqa: E402
from epubarchiver.paths import resource_path  # noqa: E402
from epubarchiver.pipeline import PageRef  # noqa: E402
from epubarchiver.review import (  # noqa: E402
    ReviewStats,
    StyleGap,
    pending_text,
    scanned_count,
    style_gap,
    unscanned_pages,
)
from epubarchiver.turkish import WordList  # noqa: E402
from epubarchiver import jobs  # noqa: E402
from epubarchiver.ui.main_window import MainWindow  # noqa: E402
from epubarchiver.ui.settings import AppSettings  # noqa: E402
from epubarchiver.undo_commands import AddChapterCommand, RenameChapterCommand, SetSceneBreakCommand, UndoStack  # noqa: E402

EXPECTED = Path(__file__).resolve().parent / "data" / "tasima_beklenen.json"
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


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


def _epub_digest(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    with zipfile.ZipFile(path) as zf:
        for name in zf.namelist():
            data = zf.read(name)
            if name.endswith(".opf"):
                data = _DATE.sub("TARİH", data.decode("utf-8")).encode("utf-8")
            out[name] = hashlib.sha256(data).hexdigest()[:16]
    return out


@pytest.fixture
def window(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, small_wordlist: WordList) -> MainWindow:
    app = QApplication.instance() or QApplication([])
    assert app is not None
    monkeypatch.setattr(
        jobs, "_resources", (small_wordlist, TermDictionary.load(resource_path("terim_sozlugu.json")))
    )
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.No)
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: QMessageBox.StandardButton.Ok)
    pdf = tmp_path / "Şükrü kitap.pdf"
    doc = pymupdf.open()
    for _ in range(5):
        doc.new_page()
    doc.save(pdf)
    doc.close()
    project = _book(pdf)
    refs = {p.number: PageRef(pdf_index=p.pdf_index, half=p.half) for p in project.pages}
    settings = AppSettings(QSettings(str(tmp_path / "ayar.ini"), QSettings.Format.IniFormat))
    settings.low_conf = 70.0
    win = MainWindow(settings)
    assert win.set_project(project, tmp_path / "kitap.epubproje.json", refs=refs)
    if win.loader is not None:
        win.loader.stop(500)
        win.loader = None
    yield win
    win.dirty = False
    win.close()


def _play(win: MainWindow, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> dict[str, object]:
    project = win.project
    assert project is not None
    steps: list[list[object]] = [["başlangıç", _digest(project)]]

    def step(name: str, action: Callable[[], object]) -> None:
        result = action()
        shown = result if isinstance(result, (bool, int, str)) else None
        steps.append([name, shown, _digest(project), win.undo_stack.undo_text(), win.undo_stack.redo_text()])

    pages = project.pages

    def edit_word() -> bool:
        monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("  I\u0307zmir’in ", True))
        return win.edit_word(pages[0].lines[1].words[0].id)

    def hit(found: object) -> str:
        return "" if found is None else f"{found[0]}:{found[1].id}"  # type: ignore[index]

    # Main window: words, search, chapters, page area, roles
    step("kelime", edit_word)
    step("bul", lambda: hit(win.find_next(query="rogue")))
    step("bul tam kelime", lambda: hit(win.find_next(query="rogue", whole_word=True)))
    step("bul geri", lambda: hit(win.find_next(-1, query="rogue")))
    step("değiştir", lambda: win.replace_current(query="rogue", replacement="Roque"))
    step("tümünü değiştir", lambda: win.replace_all(query="ROGUE", replacement="Roque"))
    step("büyük küçük duyarlı", lambda: win.replace_all(query="IŞIK", replacement="Işık", case_sensitive=True))
    step("öneri", lambda: win.suggestion_label.text() if win._active_suggestion else "")
    step("öneriyi kabul", lambda: win._accept_term_suggestion() if win._active_suggestion else None)
    if win.job is not None:
        assert win.job.wait(10_000)
    for _ in range(50):
        QApplication.processEvents()
        if not win.busy:
            break
        QApplication.instance().thread().msleep(20)
    assert not win.busy
    step("sözlük uygulandı", lambda: True)
    step("şüpheliler", lambda: " ".join(m.word.id for m in win.suspicious_words()))
    step("sonraki şüpheli", lambda: hit(win.next_suspicious()))
    step("sonraki şüpheli 2", lambda: hit(win.next_suspicious()))
    step("şüpheli ipucu", lambda: win.statusBar().currentMessage())
    step("önceki şüpheli", lambda: hit(win.next_suspicious(-1)))
    step("ilk harf ipucu", lambda: win.statusBar().currentMessage())
    win.go_to(1)
    step("bölüm adı", lambda: win.rename_chapter(0, " Birinci Kısım "))
    step("bölüm adı aynı", lambda: win.rename_chapter(0, "Birinci Kısım"))
    step("bölüm seviyesi", lambda: win.set_chapter_level(0, 1))
    win.go_to(4)
    step("bölüm ekle", lambda: win.add_chapter_at_current_page("Üçüncü"))
    step("bölüm sil", lambda: win.delete_chapter(1))
    win.go_to(2)
    step("okuma alanı", lambda: win._on_roi_drawn(BBox(50, 60, 1500, 2200)))
    step("hepsine uygula", win.apply_roi_to_all)
    step("alanı kaldır", win.clear_roi)
    step("paragraf başı", lambda: win._on_para_start(pages[1].lines[1].id))
    step("paragraf başı 2", lambda: win._on_para_start(pages[1].lines[1].id))
    step("satır rolü", lambda: win._on_role(pages[1].lines[3].id, LineRole.FOOTER))
    step("gözden geçirildi", win.toggle_reviewed)
    stats = win._compute_review_stats()
    step(
        "inceleme sayıları",
        lambda: f"{stats.pending_styles}/{stats.chapter_count}/{stats.suspect_chapters}/{stats.suspicious_words}",
    )
    asked: list[str] = []
    monkeypatch.setattr(QMessageBox, "exec", lambda box: asked.append(box.text()) or 0)
    step("aktarma denetimi", lambda: f"{win._confirm_styles_before_export()} {asked}")

    def summary() -> str:
        win._update_recent_summary()
        return json.dumps(list(win.settings.recent_summaries().values()), ensure_ascii=False)

    step("son kitap özeti", summary)
    for n in range(9):
        step(f"geri al {n}", win.undo)
    for n in range(4):
        step(f"yinele {n}", win.redo)

    # Text editor on the same project and undo stack
    win.simple_mode.open_editor_for_styles()
    ed = win.simple_mode.text_editor
    step("stil onayla", ed.approve_current_pending_style)
    step("stil reddet", ed.reject_current_pending_style)
    step("stil geri al", win.undo)
    step("cümleyi tamamla", ed.approve_sentence_style)
    step("hepsini onayla", ed.approve_all_pending_styles)
    step("aktarma denetimi 2", lambda: f"{win._confirm_styles_before_export()} {asked}")

    def put_cursor(block: int, col: int, select: int = 0) -> None:
        cur = QTextCursor(ed.editor.document().findBlockByNumber(block))
        cur.movePosition(QTextCursor.MoveOperation.Right, QTextCursor.MoveMode.MoveAnchor, col)
        cur.movePosition(QTextCursor.MoveOperation.Right, QTextCursor.MoveMode.KeepAnchor, select)
        ed.editor.setTextCursor(cur)

    def type_text(block: int, col: int, text: str) -> bool:
        put_cursor(block, col)
        ed.editor.textCursor().insertText(text)
        return ed.commit_pending_edits()

    def toggle(kind: str) -> None:
        put_cursor(0, 2)
        ed.toggle_inline_style(kind)

    ed.select_section(0)
    step("yazı ekle", lambda: type_text(0, 0, "Yeni "))
    step("italik", lambda: toggle("italic"))
    step("kalın", lambda: toggle("bold"))
    step("paragraf böl", lambda: ed._on_split_paragraph(0, 12))
    step("paragraf birleştir", lambda: ed._on_merge_paragraph(1))

    def promote() -> bool:
        put_cursor(1, 1)
        return ed.promote_current_line_to_chapter()

    step("başlık yap", promote)
    line = pages[3].lines[2]
    step(
        "sahne geçişi",
        lambda: win.undo_stack.push(
            SetSceneBreakCommand(project, 4, line.id, SceneBreak.FORCED_ON, on_change=win._on_undo_change)
        ),
    )
    step("düzenleyicide şüpheli", ed.jump_to_next_suspicious)
    count = win.undo_stack.count()
    for n in range(count):
        step(f"baştan geri {n}", win.undo)
    for n in range(count):
        step(f"baştan yinele {n}", win.redo)

    epub = tmp_path / "çıktı.epub"
    converter.export_epub(
        project, tmp_path / "kitap.epubproje.json", epub, cover_page=1, wordlist=jobs.language_resources()[0], reanalyze=False
    )
    return {"adımlar": steps, "epub": _epub_digest(epub)}


def test_same_edits_give_the_same_project_and_epub(
    window: MainWindow, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    got = json.loads(json.dumps(_play(window, monkeypatch, tmp_path), ensure_ascii=False))
    if os.environ.get("TASIMA_KAYDET"):
        EXPECTED.write_text(json.dumps(got, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    expected = json.loads(EXPECTED.read_text(encoding="utf-8"))
    for want, have in zip(expected["adımlar"], got["adımlar"], strict=True):
        assert have == want
    assert got["epub"] == expected["epub"]


def test_modules_outside_ui_do_not_use_qt() -> None:
    root = Path(converter.__file__).resolve().parent
    bad = [
        path.name
        for path in root.rglob("*.py")
        if "ui" not in path.relative_to(root).parts[:-1]
        and re.search(r"^\s*(from|import) (PyQt6|\.+ui\b|epubarchiver\.ui)", path.read_text(encoding="utf-8"), re.M)
    ]
    assert bad == []


def test_moved_rules_without_a_window() -> None:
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


def test_editor_session_without_a_window(small_wordlist: WordList) -> None:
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
