"""The "Kontrol et" screen: the text of one chapter beside its PDF page, and the queue of places
to look at. The page keeps the text being typed and sends it here paragraph by paragraph; what
it shows afterwards always comes from the book (``_paint``).

Everything runs in the loop's thread."""

from __future__ import annotations

import copy
import logging
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import reduce
from itertools import accumulate
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
import pymupdf

from ..book_edits import line_at, word_at
from ..editor_session import (
    STYLE_NAMES,
    WAITING,
    EditorSession,
    Item,
    Place,
    StyleSpan,
    paragraph_line_refs,
    token_word_refs,
    words_of_runs,
)
from ..epub_builder import scene_break_preview_html
from ..epub_template import EpubTemplate
from ..image_processing import PDF_LOCK, save_image
from ..jobs import CorrectionWorker, NameCorrectionWorker, SaveWorker, language_resources, reload_terms, user_message
from ..learning import (
    TermSuggestion,
    add_suggestion_to_book,
    add_suggestion_to_general,
    dismiss_suggestion,
    next_term_suggestion,
    record_manual_corrections,
)
from ..models import BBox, PageStatus, Project, SceneBreak, SceneBreakMark, Style, StyleStatus
from ..names import SafeWordFilter, page_number_of_line
from ..page_images import PageImageLoader, Request
from ..paths import active_terms_path, corrections_log_path, dismissed_suggestions_path, user_terms_path
from ..pipeline import PageRef
from ..review import scanned_count
from ..scene_break import clean_text_value, code_nodes, validate_code, validate_scene_break, validate_text
from ..search import missing_initials
from ..text_editor_sync import EditableParagraph, WordEditRecord
from ..text_flow import is_generic_or_suspect_chapter
from ..turkish import nfc, tr_lower
from ..undo_commands import ProjectCommand, SetBookSceneBreakCommand, UndoStack

if TYPE_CHECKING:
    from .book import BookShell

log = logging.getLogger(__name__)

Runs = list[tuple[str, str, str]]
"""Pieces of a paragraph: text, style, mark (``pending``, ``low``, ``auto`` or nothing)."""


ACTIONS = frozenset(
    "move edit replace split merge style rename make_title undo go_chapter step_chapter step show_autos "
    "decide scene approve_all step_page page_clicked add_term dismiss_term go "
    "open_scene_break edit_scene_break preset_scene_break apply_scene_break close_scene_break".split()
)
"""What the page may call."""
QUIET = frozenset({"move", "edit"})
"""The page does not wait for these; typing goes on meanwhile."""


@dataclass
class _SceneBreakDraft:
    mode: str
    text: str
    code: str
    preview: str
    revision: int


class CheckScreen:
    def __init__(self, shell: BookShell, project: Project, refs: dict[int, PageRef], safe_words: SafeWordFilter) -> None:
        self.shell = shell
        self.project = project
        self.refs = refs
        self.undo_stack = UndoStack()
        wordlist, _ = language_resources()
        self.session = EditorSession(self.undo_stack, lambda: wordlist, self.book_changed)
        self.session.low_conf = shell.settings.low_conf
        self.session.set_safe_filter(safe_words)
        self.session.load(project)
        self.loader = PageImageLoader(
            Path(project.pdf_path),
            project.pdf_sha256,
            project.settings.dpi,
            self._page_ready,
            self._page_failed,
            shell.loop.post,
        )
        self.waiting: int | None = None
        """Places to look at in the whole book, once counted."""
        self.version = 0
        """Goes up whenever the book changes."""
        self._shown: list[tuple[str, Runs]] = []
        self._undone: set[int] = set()
        self._counting = False
        self._at = (0, 0)
        """Paragraph and word of the cursor."""
        self._item: Place | None = None
        """The place in the queue the user is at."""
        self._autos = False
        """Look through the auto-approved styles instead of the waiting places."""
        self._term: TermSuggestion | None = None
        self._initials: tuple[str, list[str]] = ("", [])
        """The last doubtful word asked about, and the letters that may be missing in front of it."""
        self._stems: Counter[str] = Counter()
        """How often each word is in the book, for the order of those letters."""
        self.page = 0
        self._boxes: list[list[float]] = []
        self._more = ""
        self._page_error = ""
        self._sb_draft: _SceneBreakDraft | None = None
        self._sb_revision = 0

    def open(self) -> None:
        self.shell.refresh()  # the page measures the text, so its screen comes first
        self._go(0, 0, 0)
        last = self.project.page_by_number(self.shell.settings.last_page(self.project.pdf_sha256))
        if last is not None and last.number > 1:
            words = (word for line in last.lines for word in line.words)
            place = next((p for w in words if (p := self.session.find_word(last.number, w.id)) is not None), None)
            if place is not None:
                self._go(place.section, place.paragraph, place.start)

    def show(self) -> None:
        """Again, after another screen."""
        self.shell.refresh()
        self._go(self.session.index, *self._at, self._item)

    def reload(self) -> None:
        """A job has changed the book."""
        self.version += 1
        self._stems.clear()
        self._sb_draft = None
        self.session.refresh()
        self.session.index = min(self.session.index, max(len(self.session.metas) - 1, 0))
        self._shown, self._item, self._at = [], None, (0, 0)
        self.session.set_safe_filter(self.shell.known_words(self.project, again=True))

    def go(self, screen: str) -> None:
        self.shell.show_screen(screen)

    def apply(self, command: ProjectCommand | None) -> bool:
        """Something done on another screen; the text is drawn anew when it is shown again."""
        if command is None:
            return False
        self._undone = set()
        self.undo_stack.push(command)
        self._read_again()
        return True

    def _read_again(self) -> None:
        metas = self.session.metas
        start = metas[self.session.index].start_line_id if metas else ""
        self.session.refresh(self._undone)
        here = next((i for i, m in enumerate(self.session.metas) if m.start_line_id == start), self.session.index)
        self.session.index = min(here, max(len(self.session.metas) - 1, 0))
        self._shown, self._item = [], None

    def show_word(self, page_number: int, word_id: str) -> bool:
        """From another screen to this word of the text, if it is there."""
        place = self.session.find_word(page_number, word_id)
        if place is None:
            return False
        self.shell.screen = "check"
        self._shown = []
        self.shell.refresh()
        self._go(place.section, place.paragraph, place.start, chosen=True)
        return True

    def close(self) -> None:
        self._sb_draft = None
        self.loader.stop()
        with PDF_LOCK:  # otherwise MuPDF keeps the pages of this book in memory
            pymupdf.TOOLS.store_shrink(100)

    # --- the screen

    def state(self) -> dict[str, object]:
        metas = self.session.metas
        uncounted = self.session.uncounted()
        if len(uncounted) <= 3:  # what one edit makes unknown; a whole book is counted bit by bit
            for index in uncounted:
                self.session.items(index)
        known = len(uncounted) <= 3
        if not known and not self._counting:
            self._counting = True
            self.shell.loop.post(self._count)
        every = [self.session.items(i) for i in range(len(metas))] if known else []
        waiting = [[p for p in places if p.item in WAITING] for places in every]
        autos = [[p for p in places if p.item is Item.AUTO_STYLE] for places in every]
        total = sum(map(len, waiting))
        self.waiting = total if known else None
        scanned = scanned_count(self.project)
        return {
            "info": f"{scanned if scanned == len(self.refs) else f'{scanned} / {len(self.refs)}'} sayfa tarandı",
            "section": self.session.index,
            "chapters": [
                {
                    "title": meta.title or "Adsız bölüm",
                    "level": meta.level,
                    "suspect": is_generic_or_suspect_chapter(meta.title),
                    "waiting": len(waiting[i]) if known else None,
                }
                for i, meta in enumerate(metas)
            ],
            "waiting": total if known else None,
            "autos": sum(map(len, autos)) if known else None,
            "auto_mode": self._autos,
            "pending": self.session.style_counts()[0],
            "bar": self._bar(autos if self._autos else waiting, total, known),
            "item": self._item_columns(),
            "page": self.page_state(),
            "term": f"“{self._term.wrong}” yerine hep “{self._term.right}” yazılsın mı?" if self._term is not None else "",
            "undo": self.undo_stack.undo_text(),
            "redo": self.undo_stack.redo_text(),
            "scene_mark": self._scene_mark_state(),
            "scene_dialog": self._scene_dialog_state(),
        }

    def _count(self) -> None:
        """One chapter at a time, so that the user's own actions come in between."""
        if self.shell.check is not self:
            return
        uncounted = self.session.uncounted()
        if uncounted:
            self.session.items(uncounted[0])
            self.shell.loop.post(self._count)
        else:
            self._counting = False
            self.shell.refresh()

    def _bar(self, queue: list[list[Place]], total: int, known: bool) -> dict[str, object]:
        bar: dict[str, object] = {"text": "", "place": "", "yes": False, "no": False, "sentence": ""}
        item = self._item
        if item is None:
            if known:
                bar["text"] = f"{total} yer bakmanı bekliyor" if total else "Bakılacak yer kalmadı"
            return bar
        flat = [(p, p.item) for places in queue for p in places]
        if (item, item.item) in flat:
            bar["place"] = f"{flat.index((item, item.item)) + 1} / {len(flat)}"
        if item.item is Item.SCENE_BREAK:
            return bar | {"text": "Burada sahne geçişi olsun mu?", "yes": True, "no": True}
        if item.item is Item.SUSPICIOUS:
            word = self.session.word(item.paragraph, item.start)
            read = word.text if word is not None else ""
            text = f"“{read}” doğru okunmuş mu? Yanlışsa üstüne yaz."
            if self._initials[0] != read:  # the search counts the words of the whole book
                self._initials = read, missing_initials(self.project, read, *language_resources(), self._stems)
            if letters := self._initials[1][:4]:
                text += f" Başında harf eksik olabilir: {', '.join(letter + read for letter in letters)}."
            return bar | {"text": text, "yes": True}
        span = self._span()
        if span is None:
            return bar
        name = tr_lower(STYLE_NAMES[span.style])
        plan = self.session.sentence_plan(span)
        extra = [f"{STYLE_NAMES[span.style]} yapılacak: {', '.join(plan.newly_styled)}"] if plan.newly_styled else []
        extra += [f"Onaylanacak: {', '.join(plan.extra_approved)}"] if plan.extra_approved else []
        return bar | {
            "text": f"Kendiliğinden {name} yapıldı. Doğru mu?" if span.auto else f"Burası {name} olsun mu?",
            "yes": True,
            "no": True,
            "sentence": "\n".join(extra),
        }

    def _item_columns(self) -> dict[str, int] | None:
        item = self._item
        para = self._paragraph(item.paragraph) if item is not None else None
        if item is None or para is None:
            return None
        start = _column(para, item.start)
        return {"paragraph": item.paragraph, "start": start, "end": start + len(_text(para, item.start, item.end))}

    # --- the text

    def _paragraph(self, number: int) -> EditableParagraph | None:
        section = self.session.current()
        return section.paragraphs[number] if section is not None and 0 <= number < len(section.paragraphs) else None

    def _runs(self, para: EditableParagraph) -> Runs:
        runs: Runs = []
        for token in para.tokens:
            style, mark = token.pending_style or token.style, ""
            if token.pending_style is not None:
                mark = "pending"
            elif self.session.is_suspicious(token):
                mark = "low"
            elif token.auto_approved and token.style is not Style.NORMAL:
                mark = "auto"
            if runs and runs[-1][1:] == (style.value, mark) and mark != "low":
                runs[-1] = (f"{runs[-1][0]} {token.text}", style.value, mark)
            else:
                if runs:
                    runs.append((" ", Style.NORMAL.value, ""))
                runs.append((token.text, style.value, mark))
        return runs

    def _paint(self, caret: tuple[int, int, int] | None = None, *, typed: bool = False, whole: bool = False) -> None:
        """Send the paragraphs that no longer look as they did. ``caret`` is paragraph, first and
        last column. ``typed``: the page may still hold newer text, which it then keeps."""
        section = self.session.current()
        new = [(p.kind, self._runs(p)) for p in section.paragraphs] if section is not None else []
        whole = whole or not self._shown
        old = [] if whole else self._shown
        first = 0
        while first < min(len(old), len(new)) and old[first] == new[first]:
            first += 1
        same = 0
        while same < min(len(old), len(new)) - first and old[-1 - same] == new[-1 - same]:
            same += 1
        self._shown = new
        self.shell.send(
            "text",
            {
                "whole": whole,
                "title": section.title if section is not None else "",
                "named": section is not None and section.chapter_index is not None,
                "first": first,
                "removed": len(old) - first - same,
                "paragraphs": [{"kind": kind, "runs": runs} for kind, runs in new[first : len(new) - same]],
                "caret": caret,
                "typed": typed,
            },
        )

    def _first_difference(self, before: list[tuple[str, Runs]]) -> int:
        return next((i for i, (a, b) in enumerate(zip(before, self._shown)) if a != b), min(len(before), len(self._shown)))

    def _go(self, section: int, paragraph: int, word: int, item: Place | None = None, chosen: bool = False) -> None:
        moved = section != self.session.index or not self._shown
        self.session.index = section
        para = self._paragraph(paragraph)
        column = _column(para, word) if para is not None else 0
        # a word to correct is selected, ready to be typed over; a style must not be lost that way
        chosen = chosen or (item is not None and item.item is Item.SUSPICIOUS)
        end = column + len(_text(para, word, word)) if para is not None and chosen else column
        self._item = item
        self._look_at(paragraph, word)
        self._paint((paragraph, column, end), whole=moved)
        self.shell.refresh()

    def book_changed(self, pages: set[int]) -> None:
        self.version += 1
        self.shell.changed()
        if not self.session.pushing:
            self._undone |= pages

    def _learn(self, corrections: Sequence[WordEditRecord] | None) -> None:
        if corrections:
            self.learn([(c.old_text, c.new_text, c.page_number, c.word_id) for c in corrections])

    def learn(self, corrections: list[tuple[str, str, int, str]]) -> None:
        """Pairs of old and new text, with page number and word id."""
        if record_manual_corrections(
            corrections,
            self.project.metadata.title or Path(self.project.pdf_path).name,
            corrections_log_path(),
        ):
            self._suggest()

    # --- the word corrected again and again

    def _suggest(self) -> None:
        self._term = next_term_suggestion(
            self.project,
            terms_path=active_terms_path(),
            log_path=corrections_log_path(),
            dismissed_path=dismissed_suggestions_path(),
        )

    def dismiss_term(self) -> None:
        if self._term is None:
            return
        try:
            dismiss_suggestion(self._term.wrong, self._term.right, path=dismissed_suggestions_path())
        except OSError:
            log.warning("Reddedilen öneri kaydedilemedi", exc_info=True)
            self._term = None  # otherwise the same one comes back at once
        else:
            self._suggest()
        self.shell.refresh()

    def add_term(self, everywhere: bool) -> None:
        """Into the dictionary of this book, or of all books; then the whole book is corrected."""
        term = self._term
        if term is None:
            return
        if self.shell.job is not None:  # the book is being saved
            self.shell.when_idle(lambda: self.add_term(everywhere))
            return
        old_terms = copy.deepcopy(self.project.book_terms)
        if everywhere:
            try:
                add_suggestion_to_general(term, terms_path=active_terms_path(), save_path=user_terms_path())
            except OSError as exc:
                log.exception("Terim sözlüğü önerisi kaydedilemedi")
                self.shell.error(user_message(exc))
                return
            reload_terms()
        else:
            add_suggestion_to_book(self.project, term)
            self.shell.changed()
        self._term = None

        def told(lines: int) -> str:
            where = "Genel sözlüğe" if everywhere else "Bu kitabın sözlüğüne"
            found = f"{lines} satır düzeltildi. Geri almak için Ctrl+Z." if lines else "Kitapta düzeltilecek başka yer yok."
            return f"{where} eklendi. {found}"

        self.correct(CorrectionWorker(self.project), f"Sözlüğe ekle (“{term.wrong}” → “{term.right}”)", old_terms, told)

    def correct(
        self, job: CorrectionWorker | NameCorrectionWorker, text: str, old_terms: dict[str, Any], told: Callable[[int], str]
    ) -> None:
        """A job that corrects words all over the book, as one undo step called ``text``.
        ``told`` makes the notice from the number of places corrected."""
        job.finished.connect(lambda *found: self._corrected(job, text, old_terms, told, found[-1]))
        self.shell.start_work(job, "Kitaptaki yerler düzeltiliyor…")

    def _corrected(
        self,
        job: CorrectionWorker | NameCorrectionWorker,
        text: str,
        old_terms: dict[str, Any],
        told: Callable[[int], str],
        count: int,
    ) -> None:
        self.know_words()
        if count or old_terms != self.project.book_terms:
            self.session.terms_applied(job.before, old_terms, text)
        self.session.refresh()
        self._item = None
        if self.shell.screen == "check":
            self._paint(typed=True)
        else:
            self._shown = []
        self.shell.work_done()
        self.shell.notice(told(count))

    def know_words(self) -> None:
        """The dictionary or the names have changed."""
        self.session.set_safe_filter(self.shell.known_words(self.project, again=True))

    # --- what the user does; ``column`` counts letters with single spaces between the words

    def move(self, paragraph: int, column: int) -> None:
        """The cursor is here now."""
        para = self._paragraph(paragraph)
        if para is None:
            return
        word = _word_at(para, column)
        item = self._item
        if item is None or item.paragraph != paragraph or not item.start <= word <= item.end:
            here = [p for p in self.session.items(self.session.index) if p.paragraph == paragraph and p.start <= word <= p.end]
            self._item = min(here, key=lambda p: p.item is Item.AUTO_STYLE, default=None)
        self._look_at(paragraph, word)
        self.shell.refresh()

    def edit(self, paragraph: int, runs: list[tuple[str, str]]) -> None:
        words = words_of_runs((text, Style(style)) for text, style in runs)
        if words:
            self._learn(self.session.commit_paragraph(paragraph, words))
        elif (para := self._paragraph(paragraph)) is not None and para.kind == "paragraph":
            self.session.replace_range(paragraph, [], paragraph, [])
        self._item = None
        self._paint(typed=True)
        self.shell.refresh()

    def replace(self, first: int, start: int, last: int, end: int, text: str) -> None:
        """What was selected across paragraphs is deleted, or typed over with ``text``."""
        a, b = self._paragraph(first), self._paragraph(last)
        while a is not None and a.kind != "paragraph" and first < last:
            first, start = first + 1, 0
            a = self._paragraph(first)
        while b is not None and b.kind != "paragraph" and first < last:
            last, end = last - 1, 1 << 30
            b = self._paragraph(last)
        if a is None or b is None or a.kind != "paragraph":
            return
        left = [*_cut(self._runs(a), 0, start), (text, Style.NORMAL)]
        right = _cut(self._runs(b), end, None)
        head = "".join(piece for piece, _ in right)
        glued = len(head) - len(head.lstrip()) or len(head.split(" ", 1)[0])
        self._learn(
            self.session.replace_range(
                first, words_of_runs([*left, *_cut_plain(right, 0, glued)]), last, words_of_runs(_cut_plain(right, glued, None))
            )
        )
        self._item = None
        kept = "".join(piece for piece, _ in left)
        column = len(" ".join(kept.split())) + (1 if kept.strip() and kept[-1].isspace() else 0)
        self._paint((first, column, column))
        self.shell.refresh()

    def split(self, paragraph: int, column: int) -> None:
        para = self._paragraph(paragraph)
        if para is not None and self.session.split(paragraph, _words_before(para, column)):
            self._go(self.session.index, paragraph + 1, 0)

    def merge(self, paragraph: int) -> None:
        before = self._paragraph(paragraph - 1)
        if before is None or not self.session.merge_with_previous(paragraph):
            return
        self._item = None
        self._look_at(paragraph - 1, len(before.tokens))
        column = len(before.plain_text())
        self._paint((paragraph - 1, column, column))
        self.shell.refresh()

    def style(self, kind: str, first: int, start: int, last: int, end: int) -> None:
        a = self._paragraph(first)
        if end == 0 and last > first:  # nothing of the last paragraph is selected
            last, end = last - 1, 1 << 30
        b = self._paragraph(last)
        if a is None or b is None or kind not in ("bold", "italic"):
            return
        at_end = max(_words_before(b, end) - 1, 0) if (first, start) != (last, end) else _word_at(b, end)
        at_start = _word_at(a, start)
        if start and at_start < at_end and _column(a, at_start) + len(_text(a, at_start, at_start)) == start:
            at_start += 1  # the selection starts after this word
        if self.session.toggle_style((first, at_start), (last, at_end), Style(kind)):
            self._item = None
            self._paint()
            self.shell.refresh()

    def rename(self, title: str) -> None:
        self.session.rename_chapter(nfc(" ".join(title.split())))
        self._paint()
        self.shell.refresh()

    def make_title(self) -> None:
        token = self.session.word(*self._at)
        if token is None or not self.session.make_chapter_title(*self._at):
            return
        self.session.load(self.project)
        self._shown = []
        self._go(next((i for i, m in enumerate(self.session.metas) if m.start_line_id == token.line_id), 0), 0, 0)

    def undo(self, redo: bool = False) -> None:
        stack = self.undo_stack
        if not (stack.can_redo() if redo else stack.can_undo()):
            return
        self._undone = set()
        if self.shell.screen != "check":
            (stack.redo if redo else stack.undo)()
            self._read_again()
            self.shell.refresh()
            return
        old, start_line = self._shown, self.session.metas[self.session.index].start_line_id if self.session.metas else ""
        (stack.redo if redo else stack.undo)()
        if self.session.refresh(self._undone):
            here = next((i for i, m in enumerate(self.session.metas) if m.start_line_id == start_line), None)
            self.session.index = min(self.session.index, max(len(self.session.metas) - 1, 0)) if here is None else here
        touched = self.session.sections_on(self._undone)
        if touched and self.session.index not in touched:
            self._go(touched[0], 0, 0)
            return
        self._item = None
        self._paint()
        place = self._first_difference(old)
        if place < len(self._shown):
            self._look_at(place, 0)
            self._paint((place, 0, 0))
        self.shell.refresh()

    # --- the queue

    def go_chapter(self, index: int) -> None:
        if 0 <= index < len(self.session.metas) and index != self.session.index:
            self._go(index, 0, 0)

    def step_chapter(self, by: int) -> None:
        self.go_chapter(self.session.index + by)

    def step(self, back: bool = False) -> None:
        place = self.session.step((Item.AUTO_STYLE,) if self._autos else WAITING, self._at, back, self._item)
        if place is not None:
            self._go(place.section, place.paragraph, place.start, place)
            return
        self._item = None
        self.shell.refresh()

    def review_styles(self) -> None:
        """The first style that waits for an answer."""
        self._autos = False
        self.session.index = 0
        place = self.session.step((Item.PENDING_STYLE,), (0, 0))
        if place is not None:
            self._shown = []
            self._go(place.section, place.paragraph, place.start, place)

    def show_autos(self) -> None:
        self._autos = not self._autos
        self._item = None
        self.shell.refresh()
        if self._autos:
            self.step()

    def _span(self) -> StyleSpan | None:
        item = self._item
        return self.session.style_span(item.paragraph, item.start) if item is not None else None

    def decide(self, answer: str) -> None:
        """``yes``, ``no`` or ``sentence`` for the place the user is at, then on to the next."""
        item, span = self._item, self._span()
        if item is None:
            return
        if item.item is Item.SCENE_BREAK and answer != "sentence":
            self.scene(item.paragraph, answer == "yes", go_on=True)
        elif item.item is Item.SUSPICIOUS and answer == "yes":
            if self.session.accept_word(item.paragraph, item.start):
                self._item = None
                self._at = (item.paragraph, item.start)
                self._paint()
                self.step()
        elif item.item in (Item.PENDING_STYLE, Item.AUTO_STYLE) and span is not None:
            if answer == "sentence":
                done = self.session.complete_sentence(span)
            else:
                done = self.session.decide_style(span, StyleStatus.APPROVED if answer == "yes" else StyleStatus.REJECTED)
            if done:
                self._item = None
                self._at = (item.paragraph, item.start)
                self._paint()
                self.step()

    def scene(self, paragraph: int, wanted: bool, go_on: bool = False) -> None:
        if not self.session.set_scene_break(paragraph, SceneBreak.FORCED_ON if wanted else SceneBreak.FORCED_OFF):
            return
        self.session.refresh(self._pages_of(paragraph))
        self._item = None
        self._at = (paragraph, 0)
        self._paint()
        if go_on:
            self.step()
        else:
            self.shell.refresh()

    def _pages_of(self, paragraph: int) -> set[int]:
        para = self._paragraph(paragraph)
        return {number for number, _ in paragraph_line_refs(para)} if para is not None else set()

    def approve_all(self) -> None:
        count = self.session.approve_all_pending()
        if count:
            self._item = None
            self._paint()
            self.shell.refresh()
            self.shell.notice(f"{count} yer onaylandı. Geri almak için Ctrl+Z.")

    # --- book-wide scene break mark

    def _can_edit_scene_break(self) -> bool:
        return self.shell.job is None or isinstance(self.shell.job, SaveWorker)

    def _scene_mark_state(self) -> dict[str, object]:
        sb = self.project.settings.scene_break
        if sb is not None:
            res = validate_scene_break(sb)
            if res.ok and res.xhtml is not None:
                if sb.kind == "code":
                    nodes = code_nodes(res.xhtml)
                    return {"kind": "code", "scene": nodes, "gap": nodes}
                plain = clean_text_value(sb.value)
                return {"kind": "text", "scene": plain, "gap": plain}
            return {"kind": "text", "scene": "* * *", "gap": "* * *"}
        style = self.project.settings.scene_break_style
        if style == "asterism":
            return {"kind": "text", "scene": "⁂", "gap": "⁂"}
        if style == "space":
            return {"kind": "text", "scene": "* * *", "gap": "Boşluk"}
        return {"kind": "text", "scene": "* * *", "gap": "* * *"}

    def _sb_preview(self, style: str, mark: SceneBreakMark | None) -> str:
        tpl = EpubTemplate.from_dict(self.project.settings.epub_template)
        return scene_break_preview_html(tpl, self.project.metadata, style, mark)

    def _eval_scene_break_draft(
        self, draft: _SceneBreakDraft
    ) -> tuple[bool, str, str, str, SceneBreakMark | None]:
        cur_style = self.project.settings.scene_break_style
        if draft.mode == "space":
            return True, "", "", "space", None
        if draft.mode == "text":
            if not draft.text.strip():
                return False, "", "", cur_style, None
            res = validate_text(draft.text)
            if not res.ok:
                return False, res.errors[0].format(), "", cur_style, None
            cleaned = clean_text_value(draft.text)
            if cleaned == "* * *":
                return True, "", res.warning, "asterisks", None
            if cleaned == "⁂":
                return True, "", res.warning, "asterism", None
            return True, "", res.warning, cur_style, SceneBreakMark("text", cleaned)
        if draft.mode == "code":
            if not draft.code.strip():
                return False, "", "", cur_style, None
            res = validate_code(draft.code)
            if not res.ok or res.xhtml is None:
                err = res.errors[0].format() if res.errors else "Satır 1: Geçersiz XHTML sözdizimi."
                return False, err, "", cur_style, None
            return True, "", res.warning, cur_style, SceneBreakMark("code", res.xhtml)
        return False, "Satır 1: Geçersiz sahne geçişi seçimi.", "", cur_style, None

    def _scene_dialog_state(self) -> dict[str, object] | None:
        draft = self._sb_draft
        if draft is None:
            return None
        ok, error, warning, style, mark = self._eval_scene_break_draft(draft)
        if ok:
            draft.preview = self._sb_preview(style, mark)
        return {
            "revision": draft.revision,
            "mode": draft.mode,
            "text": draft.text,
            "code": draft.code,
            "ok": ok,
            "error": error,
            "warning": warning,
            "preview": draft.preview,
        }

    def open_scene_break(self) -> None:
        if not self._can_edit_scene_break():
            return
        sb = self.project.settings.scene_break
        style = self.project.settings.scene_break_style
        if sb is not None and sb.kind == "code":
            mode, text_val, code_val = "code", "", sb.value
        elif sb is not None and sb.kind == "text":
            mode, text_val, code_val = "text", sb.value, ""
        elif style == "space":
            mode, text_val, code_val = "space", "", ""
        elif style == "asterism":
            mode, text_val, code_val = "text", "⁂", ""
        else:
            mode, text_val, code_val = "text", "* * *", ""
        self._sb_revision += 1
        draft = _SceneBreakDraft(
            mode=mode,
            text=text_val,
            code=code_val,
            preview=self._sb_preview("asterisks", None),
            revision=self._sb_revision,
        )
        ok, _err, _warn, eff_style, eff_mark = self._eval_scene_break_draft(draft)
        if ok:
            draft.preview = self._sb_preview(eff_style, eff_mark)
        self._sb_draft = draft
        self.shell.refresh()

    def edit_scene_break(self, mode: str, text_val: str, code_val: str) -> None:
        if not self._can_edit_scene_break() or self._sb_draft is None:
            return
        if mode not in ("text", "code", "space"):
            return
        self._sb_draft.mode = mode
        self._sb_draft.text = str(text_val)
        self._sb_draft.code = str(code_val)
        self.shell.refresh()

    def preset_scene_break(self, preset: str) -> None:
        if not self._can_edit_scene_break() or self._sb_draft is None:
            return
        if preset == "asterisks":
            self._sb_draft.mode = "text"
            self._sb_draft.text = "* * *"
        elif preset == "asterism":
            self._sb_draft.mode = "text"
            self._sb_draft.text = "⁂"
        elif preset == "space":
            self._sb_draft.mode = "space"
        else:
            return
        self._sb_revision += 1
        self._sb_draft.revision = self._sb_revision
        self.shell.refresh()

    def apply_scene_break(self) -> None:
        if not self._can_edit_scene_break() or self._sb_draft is None:
            return
        ok, _err, _warn, new_style, new_mark = self._eval_scene_break_draft(self._sb_draft)
        if not ok:
            self.shell.refresh()
            return
        old_style = self.project.settings.scene_break_style
        old_mark = self.project.settings.scene_break
        self._sb_draft = None
        if (new_style, new_mark) != (old_style, old_mark):
            self.undo_stack.push(
                SetBookSceneBreakCommand(self.project, new_style, new_mark, on_change=self.book_changed)
            )
        self.shell.refresh()

    def close_scene_break(self) -> None:
        if self._sb_draft is None:
            return
        self._sb_draft = None
        self.shell.refresh()

    # --- the PDF page

    def _look_at(self, paragraph: int, word: int) -> None:
        """Remember the cursor, and show where its words are on the page."""
        self._at = (paragraph, word)
        token = self.session.word(paragraph, word)
        if token is None:
            para = self._paragraph(paragraph)
            if para is not None and para.line_refs:
                self.show_page(para.line_refs[0][0], [])
            return
        span = self._span()
        words = token_word_refs(span.tokens if span is not None else [token])
        if span is None:
            words = [ref for ref in words if ref[0] == token.page_number]
        page = self.project.page_by_number(token.page_number)
        others = sorted({number for number, _ in words} - {token.page_number})
        more = f"{'devamı' if others[0] > token.page_number else 'başı'} sayfa {others[0]}" if others else ""
        wanted = {word_id for number, word_id in words if number == token.page_number}
        boxes = []
        for line in page.lines if page is not None else ():
            hit = [w.bbox for w in line.words if w.id in wanted]
            if hit and page is not None:
                box = reduce(BBox.union, hit)
                boxes.append(
                    [box.x0 / page.width, box.y0 / page.height, (box.x1 - box.x0) / page.width, (box.y1 - box.y0) / page.height]
                )
        self.show_page(token.page_number, boxes, more)

    def show_line(self, line_id: str) -> None:
        number = page_number_of_line(line_id)
        page = self.project.page_by_number(number) if number is not None else None
        line = next((ln for ln in page.lines if ln.id == line_id), None) if page is not None else None
        boxes: list[list[float]] = []
        if page is not None and line is not None and line.words:
            box = line.bbox
            boxes = [[box.x0 / page.width, box.y0 / page.height, (box.x1 - box.x0) / page.width, (box.y1 - box.y0) / page.height]]
        if number is not None:
            self.show_page(number, boxes)

    def show_page(self, number: int, boxes: list[list[float]], more: str = "") -> None:
        if number not in self.refs:
            return
        if number != self.page:
            self._page_error = ""
        self.page, self._boxes, self._more = number, boxes, more
        if not self.image_file(number).is_file():
            self.loader.request(*self._request(number))
        near = [n for n in (number + 1, number - 1) if n in self.refs and not self.image_file(n).is_file()]
        self.loader.prefetch([self._request(n) for n in near])

    def _request(self, number: int) -> Request:
        return number, self.refs[number], self._angle(number)

    def _angle(self, number: int) -> float | None:
        page = self.project.page_by_number(number)
        return page.deskew_angle if page is not None and page.status is not PageStatus.NEW else None

    def image_file(self, number: int) -> Path:
        """The page reads this file itself; pictures sent through the bridge would leak memory."""
        name = f"{number:04d}_{self.loader.dpi}_{self._angle(number)}_ekran.jpg"
        return self.loader.cache.directory / name

    def _page_ready(self, loader: PageImageLoader, number: int, image: np.ndarray, _angle: float) -> None:
        if loader is not self.loader or self.shell.check is not self:
            return
        try:
            save_image(self.image_file(number), image)
        except OSError:
            log.warning("Sayfa görüntüsü yazılamadı", exc_info=True)
            self._page_failed(loader, number, "Sayfa görüntüsü diske yazılamadı.")
            return
        self.shell.refresh()

    def _page_failed(self, _loader: PageImageLoader, number: int, message: str) -> None:
        if number == self.page:
            self._page_error = message
            self.shell.refresh()

    def page_state(self) -> dict[str, object]:
        page = self.project.page_by_number(self.page)
        image = self.image_file(self.page)
        return {
            "label": f"Sayfa {self.page} / {len(self.refs)}" + (f" · {self._more}" if self._more else ""),
            "number": self.page,
            "src": image.as_uri() if self.page and image.is_file() else "",
            "ratio": page.width / page.height if page is not None and page.height else 0.7,
            "boxes": self._boxes,
            "error": self._page_error,
        }

    def step_page(self, by: int) -> None:
        if self.page + by in self.refs:
            self.show_page(self.page + by, [])
            self.shell.refresh()

    def page_clicked(self, x: float, y: float) -> None:
        """Go to the word of the text that was clicked on the page image."""
        page = self.project.page_by_number(self.page)
        line = line_at(page, x * page.width, y * page.height) if page is not None else None
        word = word_at(line, x * page.width) if line is not None and page is not None else None
        place = self.session.find_word(self.page, word.id) if word is not None else None
        if place is not None:
            self._go(place.section, place.paragraph, place.start)


def _text(para: EditableParagraph, first: int, last: int) -> str:
    return " ".join(token.text for token in para.tokens[first : last + 1])


def _column(para: EditableParagraph, word: int) -> int:
    return sum(len(token.text) + 1 for token in para.tokens[:word])


def _word_at(para: EditableParagraph, column: int) -> int:
    end = -1
    for index, token in enumerate(para.tokens):
        end += len(token.text) + 1
        if column <= end:
            return index
    return max(len(para.tokens) - 1, 0)


def _words_before(para: EditableParagraph, column: int) -> int:
    starts = accumulate((len(token.text) + 1 for token in para.tokens), initial=0)
    return min(sum(1 for start in starts if start < column), len(para.tokens))


def _cut(runs: Runs, start: int, end: int | None) -> list[tuple[str, Style]]:
    """Letters ``start`` to ``end``; a style still waiting for an answer is not one yet."""
    return _cut_plain([(text, Style.NORMAL if mark == "pending" else Style(style)) for text, style, mark in runs], start, end)


def _cut_plain(runs: Sequence[tuple[str, Style]], start: int, end: int | None) -> list[tuple[str, Style]]:
    return [(char, style) for text, style in runs for char in text][start:end]
