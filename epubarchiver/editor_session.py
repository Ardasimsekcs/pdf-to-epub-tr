"""Editing a book chapter by chapter. Every operation takes a paragraph number and a word
number of the open section, never a cursor position, so any editor can use it."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from enum import Enum

from .models import Page, Project, SceneBreak, Style, StyleStatus, Word
from .names import SafeWordFilter, build_safe_word_filter
from .style_detector import collect_style_boxes, excluded_style_pages
from .text_editor_sync import (
    EditableParagraph,
    EditableSection,
    EditableToken,
    LineRef,
    SectionMeta,
    WordEditRecord,
    build_section_index,
    build_single_editable_section,
    count_section_style_spans,
    diff_paragraph_tokens,
    make_line_chapter_title,
    merge_editable_paragraphs,
    rebuild_paragraph_tokens,
    split_editable_paragraph,
)
from .text_flow import is_generic_or_suspect_chapter
from .turkish import WordList, tr_lower
from .undo_commands import (
    ParagraphEditCommand,
    ProjectCommand,
    RenameChapterCommand,
    SetSceneBreakCommand,
    StyleChange,
    StyleDecisionCommand,
    UndoStack,
)

STYLE_NAMES: dict[Style, str] = {
    Style.ITALIC: "İtalik",
    Style.BOLD: "Kalın",
    Style.BOLD_ITALIC: "Kalın İtalik",
}


class Item(Enum):
    """What ``find_next`` stops at."""

    PENDING_STYLE = "pending"
    AUTO_STYLE = "auto"
    SUSPICIOUS = "suspicious"


@dataclass(frozen=True)
class Place:
    """Words ``start``–``end`` (inclusive) of a paragraph."""

    section: int
    paragraph: int
    start: int
    end: int


@dataclass(frozen=True)
class StyleSpan:
    """Neighbouring words with one style decision to make."""

    paragraph: int
    start: int
    end: int
    style: Style
    tokens: list[EditableToken]
    auto: bool


@dataclass(frozen=True)
class SentencePlan:
    """What "complete the sentence" would do; no ``changes``: nothing to offer."""

    changes: list[StyleChange]
    newly_styled: list[str]
    extra_approved: list[str]


class EditorSession:
    def __init__(
        self,
        undo_stack: UndoStack,
        get_wordlist: Callable[[], WordList],
        on_change: Callable[[set[int]], None],
    ) -> None:
        self.project: Project | None = None
        self.metas: list[SectionMeta] = []
        self.index = 0
        self.low_conf = 70.0
        self.pushing = False
        """``True`` while the session itself changes the book, not undo or redo."""
        self._undo_stack = undo_stack
        self._get_wordlist = get_wordlist
        self._on_change = on_change
        self._sections: dict[int, EditableSection] = {}
        self._style_counts: dict[int, tuple[int, int]] = {}
        self._page_sections: dict[int, list[int]] = {}
        self._pages: dict[int, Page] = {}
        self._excluded: set[int] = set()
        self._chapter_starts: frozenset[str] = frozenset()
        self._body_h = 36.0
        self._margins = (0.0, 0.0)
        self._safe_filter = SafeWordFilter()
        self._external_filter = False

    # ------------------------------------------------------------------ sections

    def load(self, project: Project | None) -> None:
        self.project = project
        self.metas = []
        self._sections.clear()
        if project is None:
            self._safe_filter = SafeWordFilter()
        else:
            if not self._external_filter:
                self._safe_filter = build_safe_word_filter(project)
            self.metas, self._body_h, self._margins = build_section_index(project)
        self._rebuild_lookup()

    def refresh(self) -> bool:
        """Read the text again after undo, which may have changed any chapter; ``True`` if the
        chapter list changed too."""
        if self.project is None:
            return False
        known = {(m.chapter_index, m.start_line_id, m.title, m.level) for m in self.metas if m.chapter_index is not None}
        chapters = {(i, c.start_line_id, c.title, c.level) for i, c in enumerate(self.project.chapters)}
        rebuilt = not self.metas or chapters != known
        if rebuilt:
            self.metas, self._body_h, self._margins = build_section_index(self.project)
        self._sections.clear()
        self._rebuild_lookup()
        return rebuilt

    def section(self, index: int) -> EditableSection | None:
        if self.project is None or not (0 <= index < len(self.metas)):
            return None
        if index not in self._sections:
            self._sections[index] = build_single_editable_section(
                self.project, self._get_wordlist(), self.metas[index], body_h=self._body_h, margins=self._margins
            )
        return self._sections[index]

    def current(self) -> EditableSection | None:
        return self.section(self.index)

    def _paragraph(self, number: int) -> EditableParagraph | None:
        sec = self.current()
        return sec.paragraphs[number] if sec is not None and 0 <= number < len(sec.paragraphs) else None

    def _text_paragraph(self, number: int) -> EditableParagraph | None:
        para = self._paragraph(number)
        return para if para is not None and para.kind == "paragraph" else None

    def word(self, paragraph: int, word: int) -> EditableToken | None:
        """The word, or the nearest one of the paragraph."""
        para = self._text_paragraph(paragraph)
        return para.tokens[max(0, min(word, len(para.tokens) - 1))] if para is not None and para.tokens else None

    def suspect_chapter(self) -> int | None:
        return next((i for i, meta in enumerate(self.metas) if is_generic_or_suspect_chapter(meta.title)), None)

    def _rebuild_lookup(self) -> None:
        self._style_counts.clear()
        self._page_sections.clear()
        for index, meta in enumerate(self.metas):
            for number in meta.page_numbers:
                self._page_sections.setdefault(number, []).append(index)
        project = self.project
        self._pages = {p.number: p for p in project.pages} if project is not None else {}
        self._excluded = excluded_style_pages(project) if project is not None else set()
        self._chapter_starts = frozenset(ch.start_line_id for ch in project.chapters) if project is not None else frozenset()

    def _changed(self, pages: set[int]) -> None:
        for number in pages:
            for index in self._page_sections.get(number, ()):
                self._style_counts.pop(index, None)
        self._on_change(pages)

    def _push(self, command: ProjectCommand) -> None:
        self.pushing = True
        try:
            self._undo_stack.push(command)
        finally:
            self.pushing = False

    # ------------------------------------------------------------------ text

    def commit_paragraph(self, number: int, words: list[tuple[str, Style]]) -> list[WordEditRecord] | None:
        """Write the paragraph's words and styles as now shown; the word corrections made,
        or ``None`` if nothing changed."""
        para = self._text_paragraph(number)
        if self.project is None or para is None or not words:
            return None
        refs = paragraph_line_refs(para)
        if not refs:
            return None
        project = self.project
        corrections: list[WordEditRecord] = []

        def mutate() -> set[int]:
            result = diff_paragraph_tokens(project, para, words)
            corrections.extend(result.corrections)
            return result.affected_pages if result.changed else set()

        command = ParagraphEditCommand.capture_lines(project, refs, "Metin düzenle", mutate, on_change=self._changed)
        if command is None:
            return None
        self._push(command)
        self._rebuild_paragraph(number, para)
        return corrections

    def _rebuild_paragraph(self, number: int, para: EditableParagraph) -> None:
        sec = self.current()
        if self.project is not None and sec is not None and number < len(sec.paragraphs):
            sec.paragraphs[number] = rebuild_paragraph_tokens(self.project, para, self._get_wordlist())

    def split(self, number: int, word: int) -> bool:
        """Start a new paragraph at ``word``."""
        sec, para = self.current(), self._text_paragraph(number)
        if self.project is None or sec is None or para is None or not (0 < word < len(para.tokens)):
            return False
        project = self.project
        halves: list[EditableParagraph] = []

        def mutate() -> set[int]:
            result = split_editable_paragraph(project, para, word)
            if result is None:
                return set()
            halves.extend(result[:2])
            return result[2]

        command = ParagraphEditCommand.capture_lines(
            project, paragraph_line_refs(para), "Paragrafı böl", mutate, on_change=self._changed
        )
        if command is None:
            return False
        self._push(command)
        sec.paragraphs[number : number + 1] = halves
        return True

    def merge_with_previous(self, number: int) -> bool:
        sec, para = self.current(), self._text_paragraph(number)
        previous = self._text_paragraph(number - 1)
        if self.project is None or sec is None or para is None or not para.tokens or previous is None:
            return False
        project = self.project
        merged: list[EditableParagraph] = []

        def mutate() -> set[int]:
            result = merge_editable_paragraphs(project, previous, para, self._get_wordlist())
            if result is None:
                return set()
            merged.append(result[0])
            return result[1]

        command = ParagraphEditCommand.capture_lines(
            project,
            paragraph_line_refs(previous) + paragraph_line_refs(para),
            "Paragrafı öncekiyle birleştir",
            mutate,
            on_change=self._changed,
        )
        if command is None:
            return False
        self._push(command)
        sec.paragraphs[number - 1 : number + 1] = merged
        return True

    def rename_chapter(self, title: str) -> bool:
        sec = self.current()
        if self.project is None or sec is None or sec.chapter_index is None or not title or title == sec.title:
            return False
        self._push(RenameChapterCommand(self.project, sec.chapter_index, title, on_change=self._changed))
        sec.title = title
        self.metas[self.index] = replace(self.metas[self.index], title=title)
        return True

    def make_chapter_title(self, paragraph: int, word: int) -> bool:
        """The line of this word becomes a chapter title; ``load`` the project again afterwards."""
        project, token = self.project, self.word(paragraph, word)
        if project is None or token is None:
            return False
        command = ParagraphEditCommand.capture(
            project,
            {token.page_number},
            "Bölüm başlığı yap",
            lambda: make_line_chapter_title(project, token.page_number, token.line_id)[1],
            include_chapters=True,
            on_change=self._changed,
        )
        if command is None:
            return False
        self._push(command)
        return True

    def scene_break(self, paragraph: int) -> EditableParagraph | None:
        """The paragraph if it is a (possible) scene break."""
        para = self._paragraph(paragraph)
        return para if para is not None and para.kind in ("possible_gap", "gap") and para.line_refs else None

    def set_scene_break(self, paragraph: int, value: SceneBreak) -> bool:
        para = self.scene_break(paragraph)
        if self.project is None or para is None:
            return False
        page_number, line_id = para.line_refs[0]
        self._push(SetSceneBreakCommand(self.project, page_number, line_id, value, on_change=self._changed))
        return True

    # ------------------------------------------------------------------ styles

    def style_counts(self) -> tuple[int, int]:
        """Book-wide (pending, auto-approved) style spans."""
        counts = [self._section_counts(i) for i in range(len(self.metas))]
        return sum(c[0] for c in counts), sum(c[1] for c in counts)

    def _section_counts(self, index: int) -> tuple[int, int]:
        if self.project is None:
            return 0, 0
        if index not in self._style_counts:
            self._style_counts[index] = count_section_style_spans(
                self.project,
                self.metas[index],
                body_h=self._body_h,
                margins=self._margins,
                excluded_pages=self._excluded,
                chapter_start_ids=self._chapter_starts,
                page_by_num=self._pages,
            )
        return self._style_counts[index]

    def style_span(self, paragraph: int, word: int) -> StyleSpan | None:
        """The pending, else the auto-approved, style span around the word."""
        for item in (Item.PENDING_STYLE, Item.AUTO_STYLE):
            span = self._span_around(item, paragraph, word)
            if span is not None:
                return span
        return None

    def _span_around(self, item: Item, paragraph: int, word: int) -> StyleSpan | None:
        token, para = self.word(paragraph, word), self._text_paragraph(paragraph)
        mark = self._mark(item, token) if token is not None else None
        if para is None or not isinstance(mark, Style):
            return None
        start = end = max(0, min(word, len(para.tokens) - 1))
        while start > 0 and self._mark(item, para.tokens[start - 1]) is mark:
            start -= 1
        while end + 1 < len(para.tokens) and self._mark(item, para.tokens[end + 1]) is mark:
            end += 1
        return StyleSpan(paragraph, start, end, mark, para.tokens[start : end + 1], item is Item.AUTO_STYLE)

    def decide_style(self, span: StyleSpan, status: StyleStatus) -> bool:
        changes: list[StyleChange] = []
        for number, word, primary in self._words(span.tokens):
            if primary or word.style is not Style.NORMAL:
                changes.append(_style_change(number, word, word.style, status))
        if not changes:
            return False
        verb = "Stili onayla" if status is StyleStatus.APPROVED else "Stili reddet"
        self._decide(span.paragraph, changes, f"{verb} ({STYLE_NAMES.get(span.style, '')})")
        return True

    def complete_sentence(self, span: StyleSpan) -> bool:
        """Give the span's style to the whole quote or sentence and approve it, as one undo step."""
        changes = self.sentence_plan(span).changes
        if not changes:
            return False
        name = tr_lower(STYLE_NAMES.get(span.style, "Stil"))
        self._decide(span.paragraph, changes, f"Cümlenin tamamını {name} yap ve onayla")
        return True

    def _decide(self, paragraph: int, changes: list[StyleChange], description: str) -> None:
        assert self.project is not None
        self._push(StyleDecisionCommand(self.project, changes, description=description, on_change=self._changed))
        para = self._paragraph(paragraph)
        if para is not None:
            self._rebuild_paragraph(paragraph, para)

    def approve_all_pending(self) -> int:
        """Approve every pending style of the book; the number of spans approved."""
        if self.project is None:
            return 0
        boxes = collect_style_boxes(self.project, statuses=(StyleStatus.PENDING,))
        changes: list[StyleChange] = []
        for box in boxes:
            page = self.project.page_by_number(box.page_number)
            for word_id in box.word_ids if page is not None else ():
                word = page.word_by_id(word_id)  # type: ignore[union-attr]
                if word is not None and word.style_status is StyleStatus.PENDING:
                    changes.append(_style_change(box.page_number, word, word.style, StyleStatus.APPROVED))
        if not changes:
            return 0
        self._push(
            StyleDecisionCommand(
                self.project, changes, description=f"Tüm stilleri onayla ({len(boxes)} öbek)", on_change=self._changed
            )
        )
        self._sections.clear()
        return len(boxes)

    def sentence_plan(self, span: StyleSpan) -> SentencePlan:
        """All words between the same-style spans of the quote or sentence, leaving out
        the user's own decisions."""
        nothing = SentencePlan([], [], [])
        para = self._text_paragraph(span.paragraph)
        if self.project is None or para is None or not para.tokens:
            return nothing
        lo, hi = quote_or_sentence_bounds(para.tokens, span.start, span.end)
        same = [
            i
            for i in range(lo, hi + 1)
            if span.style in (self._mark(Item.PENDING_STYLE, para.tokens[i]), self._mark(Item.AUTO_STYLE, para.tokens[i]))
        ]
        if not same or (same[0], same[-1]) == (span.start, span.end):
            return nothing
        plan = SentencePlan([], [], [])
        seen: set[tuple[int, str]] = set()
        for index in range(same[0], same[-1] + 1):
            token = para.tokens[index]
            if token.page_number in self._excluded:
                continue
            styled = approved = False
            for number, word, _primary in self._words([token]):
                if (number, word.id) in seen or number in self._excluded:
                    continue
                seen.add((number, word.id))
                by_user = word.style_status is StyleStatus.APPROVED and not word.style_auto
                if word.style_status is StyleStatus.REJECTED or by_user:
                    continue
                if word.style is Style.NORMAL:
                    styled = True
                elif not span.start <= index <= span.end:
                    approved = True
                plan.changes.append(_style_change(number, word, span.style, StyleStatus.APPROVED))
            if styled:
                plan.newly_styled.append(token.text)
            elif approved:
                plan.extra_approved.append(token.text)
        return plan if plan.newly_styled or plan.extra_approved else nothing

    def _words(self, tokens: list[EditableToken]) -> Iterator[tuple[int, Word, bool]]:
        """``(page number, word, is the token's own word)``; the others are a hyphenated
        second half and a drop cap."""
        assert self.project is not None
        primary = {(tok.page_number, tok.word_id) for tok in tokens}
        for number, word_id in token_word_refs(tokens):
            page = self.project.page_by_number(number)
            word = page.word_by_id(word_id) if page is not None else None
            if word is not None:
                yield number, word, (number, word_id) in primary

    # ------------------------------------------------------------------ moving around

    def set_safe_filter(self, safe_filter: SafeWordFilter | None) -> None:
        self._external_filter = safe_filter is not None
        if safe_filter is None:
            safe_filter = build_safe_word_filter(self.project) if self.project is not None else SafeWordFilter()
        self._safe_filter = safe_filter

    def is_suspicious(self, word: Word | EditableToken) -> bool:
        return self._safe_filter.is_suspicious(word, self.low_conf)  # type: ignore[arg-type]

    def _mark(self, item: Item, token: EditableToken) -> Style | bool | None:
        """What makes the token an ``item``; neighbours with the same style form one item."""
        if item is Item.SUSPICIOUS:
            return self.is_suspicious(token) or None
        if token.page_number in self._excluded:
            return None
        if item is Item.PENDING_STYLE:
            return token.pending_style
        return token.style if token.auto_approved and token.style is not Style.NORMAL else None

    def _section_has(self, item: Item, index: int) -> bool:
        """Cheap test that avoids building sections with nothing to stop at."""
        if item is not Item.SUSPICIOUS:
            return self._section_counts(index)[0 if item is Item.PENDING_STYLE else 1] > 0
        assert self.project is not None
        pages = map(self.project.page_by_number, self.metas[index].page_numbers)
        return any(self.is_suspicious(w) for page in pages if page is not None for line in page.lines for w in line.words)

    def find_next(self, item: Item, paragraph: int, word: int) -> Place | None:
        """The next item after the word, through the rest of the book and round to its start."""
        after = (paragraph, word)
        if item is not Item.SUSPICIOUS:
            span = self._span_around(item, paragraph, word)
            after = (paragraph, span.end if span is not None else word)
        order = [*range(self.index, len(self.metas)), *range(self.index + 1)] if self.metas else []
        for step, index in enumerate(order):
            sec = self.section(index) if self._section_has(item, index) else None
            for number, para in enumerate(sec.paragraphs if sec is not None else ()):
                if para.kind != "paragraph":
                    continue
                for start, end in self._runs(item, para.tokens):
                    if step > 0 or (number, start) > after:
                        return Place(index, number, start, end)
        return None

    def _runs(self, item: Item, tokens: list[EditableToken]) -> Iterator[tuple[int, int]]:
        start = 0
        while start < len(tokens):
            mark, end = self._mark(item, tokens[start]), start
            if mark is not None:
                while isinstance(mark, Style) and end + 1 < len(tokens) and self._mark(item, tokens[end + 1]) is mark:
                    end += 1
                yield start, end
            start = end + 1

    def find_word(self, page_number: int, word_id: str) -> Place | None:
        wanted = (page_number, word_id)
        others = [i for i, meta in enumerate(self.metas) if i != self.index and page_number in meta.page_numbers]
        for index in [self.index, *others]:
            sec = self.section(index)
            for number, para in enumerate(sec.paragraphs if sec is not None else ()):
                if para.kind == "paragraph":
                    for at, token in enumerate(para.tokens):
                        if wanted in token_word_refs([token]):
                            return Place(index, number, at, at)
        return None


def token_word_refs(tokens: list[EditableToken]) -> list[tuple[int, str]]:
    """``(page number, word id)`` of every word behind the tokens, in order, once each."""
    refs: dict[tuple[int, str], None] = {}
    for tok in tokens:
        refs[(tok.page_number, tok.word_id)] = None
        for part in (tok.hyphen_second, tok.dropcap_ref):
            if part is not None:
                refs[(part[0], part[2])] = None
    return list(refs)


def paragraph_line_refs(para: EditableParagraph) -> list[LineRef]:
    refs: dict[LineRef, None] = dict.fromkeys(para.line_refs)
    for tok in para.tokens:
        refs[(tok.page_number, tok.line_id)] = None
        for part in (tok.hyphen_second, tok.dropcap_ref):
            if part is not None:
                refs[(part[0], part[1])] = None
    return list(refs)


def _style_change(page_number: int, word: Word, style: Style, status: StyleStatus) -> StyleChange:
    return StyleChange(
        page_number, word.id, word.style, word.style_status, style, status, old_auto=word.style_auto, new_auto=False
    )


def quote_or_sentence_bounds(tokens: list[EditableToken], span_start: int, span_end: int) -> tuple[int, int]:
    """Inclusive bounds of the quote (``“…”`` / ``«…»``) or sentence around the span,
    within one paragraph."""
    open_q = ("“", "«")
    close_q = ("”", "»")
    q_start: int | None = None
    for idx, tok in enumerate(tokens):
        txt = tok.text.strip()
        ends_close = txt.endswith(close_q)
        if q_start is None:
            if txt.startswith(open_q):
                if ends_close and len(txt) >= 2:
                    if idx <= span_start and span_end <= idx:
                        return idx, idx
                else:
                    q_start = idx
        elif ends_close:
            if q_start <= span_start and span_end <= idx:
                return q_start, idx
            q_start = None
    if q_start is not None and q_start <= span_start:
        return q_start, len(tokens) - 1

    def ends_sentence(text: str) -> bool:
        core = text.rstrip("”’\"'»)]")
        return bool(core) and core[-1] in ".!?…"

    lo = span_start
    while lo > 0 and not ends_sentence(tokens[lo - 1].text):
        lo -= 1
    hi = span_end
    while hi + 1 < len(tokens) and not ends_sentence(tokens[hi].text):
        hi += 1
    return lo, hi
