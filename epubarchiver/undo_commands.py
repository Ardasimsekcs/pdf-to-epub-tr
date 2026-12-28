from __future__ import annotations

import copy
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from .models import BBox, Chapter, Line, LineRole, Page, PageStatus, ParaStart, Project, SceneBreak, SceneBreakMark, Source, Style, StyleStatus, Word
from .turkish import nfc

ChangeCallback = Callable[[set[int]], None]


def _find_line(page: Page, line_id: str) -> Line | None:
    for line in page.lines:
        if line.id == line_id:
            return line
    return None


@dataclass(frozen=True)
class WordChange:
    page_number: int
    word_id: str
    old_text: str
    old_source: Source
    new_text: str


@dataclass(frozen=True)
class StyleChange:
    page_number: int
    word_id: str
    old_style: Style
    old_status: StyleStatus
    new_style: Style
    new_status: StyleStatus
    old_auto: bool = False
    new_auto: bool = False


class UndoStack:
    """Linear undo history. ``push`` runs the command; listeners are told after every change."""

    def __init__(self) -> None:
        self._commands: list[ProjectCommand] = []
        self._index = 0
        self._listeners: list[Callable[[], object]] = []

    def on_change(self, listener: Callable[[], object]) -> None:
        self._listeners.append(listener)

    def _set_index(self, index: int) -> None:
        self._index = index
        for listener in self._listeners:
            listener()

    def push(self, command: ProjectCommand) -> None:
        command.redo()
        self._commands[self._index :] = [command]
        self._set_index(self._index + 1)

    def undo(self) -> None:
        if self.can_undo():
            self._commands[self._index - 1].undo()
            self._set_index(self._index - 1)

    def redo(self) -> None:
        if self.can_redo():
            self._commands[self._index].redo()
            self._set_index(self._index + 1)

    def clear(self) -> None:
        self._commands.clear()
        self._set_index(0)

    def can_undo(self) -> bool:
        return self._index > 0

    def can_redo(self) -> bool:
        return self._index < len(self._commands)

    def undo_text(self) -> str:
        return self._commands[self._index - 1].text if self.can_undo() else ""

    def redo_text(self) -> str:
        return self._commands[self._index].text if self.can_redo() else ""

    def count(self) -> int:
        return len(self._commands)

    def index(self) -> int:
        return self._index


class ProjectCommand:
    def __init__(self, project: Project, text: str, on_change: ChangeCallback | None = None) -> None:
        self.text = text
        self.project = project
        self._on_change = on_change

    def _notify(self, pages: set[int]) -> None:
        if self._on_change is not None:
            self._on_change(pages)

    def redo(self) -> None:
        raise NotImplementedError

    def undo(self) -> None:
        raise NotImplementedError


class EditWordCommand(ProjectCommand):
    """Edit a single word by (page_number, word_id), marking it Source.MANUAL."""

    def __init__(
        self,
        project: Project,
        page_number: int,
        word_id: str,
        new_text: str,
        *,
        on_change: ChangeCallback | None = None,
    ) -> None:
        page = project.page_by_number(page_number)
        word = page.word_by_id(word_id) if page is not None else None
        if word is None:
            raise ValueError(f"Kelime bulunamadı: sayfa {page_number}, {word_id}")
        self.page_number = page_number
        self.word_id = word_id
        self.old_text = word.text
        self.old_source = word.source
        self.new_text = nfc(new_text)
        super().__init__(project, f"Kelime düzenle (“{self.old_text}” → “{self.new_text}”)", on_change)

    def _word(self) -> Word | None:
        page = self.project.page_by_number(self.page_number)
        return page.word_by_id(self.word_id) if page is not None else None

    def redo(self) -> None:
        word = self._word()
        if word is None:
            return
        word.text = self.new_text
        word.source = Source.MANUAL
        self._notify({self.page_number})

    def undo(self) -> None:
        word = self._word()
        if word is None:
            return
        word.text = self.old_text
        word.source = self.old_source
        self._notify({self.page_number})


class ReplaceAllCommand(ProjectCommand):
    """Apply a batch of word replacements as a single undoable step."""

    def __init__(
        self,
        project: Project,
        changes: list[WordChange],
        *,
        description: str | None = None,
        on_change: ChangeCallback | None = None,
    ) -> None:
        self.changes = [
            WordChange(
                page_number=c.page_number,
                word_id=c.word_id,
                old_text=c.old_text,
                old_source=c.old_source,
                new_text=nfc(c.new_text),
            )
            for c in changes
        ]
        self._pages = {c.page_number for c in self.changes}
        label = description or f"Tümünü değiştir ({len(self.changes)} kelime)"
        super().__init__(project, label, on_change)

    def redo(self) -> None:
        for change in self.changes:
            page = self.project.page_by_number(change.page_number)
            word = page.word_by_id(change.word_id) if page is not None else None
            if word is not None:
                word.text = change.new_text
                word.source = Source.MANUAL
        if self._pages:
            self._notify(set(self._pages))

    def undo(self) -> None:
        for change in reversed(self.changes):
            page = self.project.page_by_number(change.page_number)
            word = page.word_by_id(change.word_id) if page is not None else None
            if word is not None:
                word.text = change.old_text
                word.source = change.old_source
        if self._pages:
            self._notify(set(self._pages))


class SetParaStartCommand(ProjectCommand):
    """Change a line's para_start flag by (page_number, line_id)."""

    def __init__(
        self,
        project: Project,
        page_number: int,
        line_id: str,
        new_value: ParaStart,
        *,
        on_change: ChangeCallback | None = None,
    ) -> None:
        page = project.page_by_number(page_number)
        line = _find_line(page, line_id) if page is not None else None
        if line is None:
            raise ValueError(f"Satır bulunamadı: sayfa {page_number}, {line_id}")
        self.page_number = page_number
        self.line_id = line_id
        self.old_value = line.para_start
        self.new_value = new_value
        super().__init__(project, "Paragraf başını değiştir", on_change)

    def _apply(self, value: ParaStart) -> None:
        page = self.project.page_by_number(self.page_number)
        line = _find_line(page, self.line_id) if page is not None else None
        if line is None:
            return
        line.para_start = value
        self._notify({self.page_number})

    def redo(self) -> None:
        self._apply(self.new_value)

    def undo(self) -> None:
        self._apply(self.old_value)


class SetLineRoleCommand(ProjectCommand):
    """Change a line's role and preserve/restore the page's previous PageStatus."""

    def __init__(
        self,
        project: Project,
        page_number: int,
        line_id: str,
        new_role: LineRole,
        *,
        new_status: PageStatus = PageStatus.REVIEWED,
        on_change: ChangeCallback | None = None,
    ) -> None:
        page = project.page_by_number(page_number)
        line = _find_line(page, line_id) if page is not None else None
        if page is None or line is None:
            raise ValueError(f"Satır bulunamadı: sayfa {page_number}, {line_id}")
        self.page_number = page_number
        self.line_id = line_id
        self.old_role = line.role
        self.new_role = new_role
        self.old_status = page.status
        self.new_status = new_status
        super().__init__(project, "Satır rolünü değiştir", on_change)

    def _apply(self, role: LineRole, status: PageStatus) -> None:
        page = self.project.page_by_number(self.page_number)
        line = _find_line(page, self.line_id) if page is not None else None
        if page is None or line is None:
            return
        line.role = role
        page.status = status
        self._notify({self.page_number})

    def redo(self) -> None:
        self._apply(self.new_role, self.new_status)

    def undo(self) -> None:
        self._apply(self.old_role, self.old_status)


class SetRoiCommand(ProjectCommand):
    """Set or clear a page's ROI box by page_number."""

    def __init__(
        self,
        project: Project,
        page_number: int,
        new_roi: BBox | None,
        *,
        on_change: ChangeCallback | None = None,
    ) -> None:
        page = project.page_by_number(page_number)
        if page is None:
            raise ValueError(f"Sayfa bulunamadı: {page_number}")
        self.page_number = page_number
        self.old_roi = page.roi
        self.new_roi = new_roi
        label = "Okuma alanını kaldır" if new_roi is None else "Okuma alanını ayarla"
        super().__init__(project, label, on_change)

    def _apply(self, roi: BBox | None) -> None:
        page = self.project.page_by_number(self.page_number)
        if page is None:
            return
        page.roi = roi
        self._notify({self.page_number})

    def redo(self) -> None:
        self._apply(self.new_roi)

    def undo(self) -> None:
        self._apply(self.old_roi)


class SetRoiBatchCommand(ProjectCommand):
    """Apply ROI changes to multiple pages in one undoable step."""

    def __init__(
        self,
        project: Project,
        changes: list[tuple[int, BBox | None, BBox | None]],
        *,
        on_change: ChangeCallback | None = None,
    ) -> None:
        self.changes = list(changes)
        self._pages = {page_number for page_number, _, _ in self.changes}
        super().__init__(project, f"Okuma alanını uygula ({len(self.changes)} sayfa)", on_change)

    def redo(self) -> None:
        for page_number, _old_roi, new_roi in self.changes:
            page = self.project.page_by_number(page_number)
            if page is not None:
                page.roi = new_roi
        if self._pages:
            self._notify(set(self._pages))

    def undo(self) -> None:
        for page_number, old_roi, _new_roi in reversed(self.changes):
            page = self.project.page_by_number(page_number)
            if page is not None:
                page.roi = old_roi
        if self._pages:
            self._notify(set(self._pages))


class SetReviewedCommand(ProjectCommand):
    """Toggle/set a page's reviewed status by page_number."""

    def __init__(
        self,
        project: Project,
        page_number: int,
        new_status: PageStatus,
        *,
        on_change: ChangeCallback | None = None,
    ) -> None:
        page = project.page_by_number(page_number)
        if page is None:
            raise ValueError(f"Sayfa bulunamadı: {page_number}")
        self.page_number = page_number
        self.old_status = page.status
        self.new_status = new_status
        label = "Gözden geçirildi işaretle" if new_status is PageStatus.REVIEWED else "Gözden geçirildi işaretini kaldır"
        super().__init__(project, label, on_change)

    def _apply(self, status: PageStatus) -> None:
        page = self.project.page_by_number(self.page_number)
        if page is None:
            return
        page.status = status
        self._notify({self.page_number})

    def redo(self) -> None:
        self._apply(self.new_status)

    def undo(self) -> None:
        self._apply(self.old_status)


class RenameChapterCommand(ProjectCommand):
    """Rename a chapter in ``project.chapters`` by index."""

    def __init__(
        self,
        project: Project,
        index: int,
        new_title: str,
        *,
        on_change: ChangeCallback | None = None,
    ) -> None:
        if not 0 <= index < len(project.chapters):
            raise IndexError(f"Geçersiz bölüm dizini: {index}")
        self.index = index
        self.old_title = project.chapters[index].title
        self.new_title = nfc(new_title.strip())
        super().__init__(project, f"Bölüm adını değiştir (“{self.old_title}” → “{self.new_title}”)", on_change)

    def redo(self) -> None:
        if 0 <= self.index < len(self.project.chapters):
            self.project.chapters[self.index].title = self.new_title
            self._notify(set())

    def undo(self) -> None:
        if 0 <= self.index < len(self.project.chapters):
            self.project.chapters[self.index].title = self.old_title
            self._notify(set())


class SetChapterLevelCommand(ProjectCommand):
    """Switch a chapter's hierarchy level (1 = Kısım, 2 = Bölüm)."""

    def __init__(
        self,
        project: Project,
        index: int,
        new_level: int,
        *,
        others: int | None = None,
        on_change: ChangeCallback | None = None,
    ) -> None:
        """``others``: the level every other chapter gets, for the first part of a book without parts."""
        if not 0 <= index < len(project.chapters):
            raise IndexError(f"Geçersiz bölüm dizini: {index}")
        self.index = index
        self.old_levels = [c.level for c in project.chapters]
        self.new_level = 1 if new_level <= 1 else 2
        self.new_levels = [level if others is None else others for level in self.old_levels]
        self.new_levels[index] = self.new_level
        label = "Bölümü Kısım yap" if self.new_level == 1 else "Kısmı Bölüm yap"
        super().__init__(project, label, on_change)

    def redo(self) -> None:
        self._set(self.new_levels)

    def undo(self) -> None:
        self._set(self.old_levels)

    def _set(self, levels: list[int]) -> None:
        for chapter, level in zip(self.project.chapters, levels):
            chapter.level = level
        self._notify(set())


def _chapter_sort_key(chapter: Chapter) -> tuple[int, str]:
    lid = chapter.start_line_id
    if lid.startswith("p") and "-" in lid:
        try:
            return int(lid[1:].split("-", 1)[0]), lid
        except ValueError:
            pass
    return 0, lid


class AddChapterCommand(ProjectCommand):
    """Insert a manually created chapter at its page-ordered position."""

    def __init__(
        self,
        project: Project,
        chapter: Chapter,
        *,
        on_change: ChangeCallback | None = None,
    ) -> None:
        self.chapter = Chapter(title=nfc(chapter.title.strip()), start_line_id=chapter.start_line_id, level=chapter.level)
        key = _chapter_sort_key(self.chapter)
        idx = 0
        for existing in project.chapters:
            if _chapter_sort_key(existing) <= key:
                idx += 1
            else:
                break
        self.insert_index = idx
        super().__init__(project, f"Bölüm ekle (“{self.chapter.title}”)", on_change)

    def redo(self) -> None:
        # a copy: later commands edit chapters in place, and redo must bring back the original
        self.project.chapters.insert(self.insert_index, copy.copy(self.chapter))
        self._notify(set())

    def undo(self) -> None:
        # by line, not by object: undoing a text edit replaces the chapters with copies
        chapters = self.project.chapters
        same_line = [i for i, ch in enumerate(chapters) if ch.start_line_id == self.chapter.start_line_id]
        if same_line:
            chapters.pop(self.insert_index if self.insert_index in same_line else same_line[-1])
        self._notify(set())


class DeleteChapterCommand(ProjectCommand):
    """Remove a chapter from ``project.chapters`` by index."""

    def __init__(
        self,
        project: Project,
        index: int,
        *,
        on_change: ChangeCallback | None = None,
    ) -> None:
        if not 0 <= index < len(project.chapters):
            raise IndexError(f"Geçersiz bölüm dizini: {index}")
        self.index = index
        self.chapter = project.chapters[index]
        super().__init__(project, f"Bölümü sil (“{self.chapter.title}”)", on_change)

    def redo(self) -> None:
        if 0 <= self.index < len(self.project.chapters):
            self.project.chapters.pop(self.index)
            self._notify(set())

    def undo(self) -> None:
        idx = min(self.index, len(self.project.chapters))
        self.project.chapters.insert(idx, self.chapter)
        self._notify(set())


@dataclass
class _PageLinesSnapshot:
    page_number: int
    lines: list[Line]
    status: PageStatus
    touched_ids: frozenset[str] | None = None


def _clone_lines(lines: list[Line], touched_ids: frozenset[str] | None) -> list[Line]:
    if touched_ids is None:
        return copy.deepcopy(lines)
    return [copy.deepcopy(ln) if ln.id in touched_ids else ln for ln in lines]


class ParagraphEditCommand(ProjectCommand):
    """Undoable atomic snapshot of page lines (and optionally ``project.chapters``)
    for token-level text editor edits: word edits/inserts/deletes, inline styling,
    paragraph split/merge, and promoting a line to chapter title."""

    def __init__(
        self,
        project: Project,
        before_pages: list[_PageLinesSnapshot],
        after_pages: list[_PageLinesSnapshot],
        description: str,
        *,
        before_chapters: list[Chapter] | None = None,
        after_chapters: list[Chapter] | None = None,
        already_applied: bool = False,
        on_change: ChangeCallback | None = None,
    ) -> None:
        self._before_pages = before_pages
        self._after_pages = after_pages
        self._before_chapters = before_chapters
        self._after_chapters = after_chapters
        self._skip_first_redo = already_applied
        self._pages = {snap.page_number for snap in before_pages} | {snap.page_number for snap in after_pages}
        super().__init__(project, description, on_change)

    @classmethod
    def capture(
        cls,
        project: Project,
        page_numbers: set[int],
        description: str,
        mutator: Callable[[], set[int]],
        *,
        include_chapters: bool = False,
        on_change: ChangeCallback | None = None,
    ) -> ParagraphEditCommand | None:
        targets = sorted(page_numbers)
        before_pages = [
            _PageLinesSnapshot(p.number, copy.deepcopy(p.lines), p.status)
            for num in targets
            if (p := project.page_by_number(num)) is not None
        ]
        before_chapters = copy.deepcopy(project.chapters) if include_chapters else None
        affected = mutator()
        if not affected:
            return None
        all_nums = sorted(set(targets) | affected)
        after_pages = [
            _PageLinesSnapshot(p.number, copy.deepcopy(p.lines), p.status)
            for num in all_nums
            if (p := project.page_by_number(num)) is not None
        ]
        after_chapters = copy.deepcopy(project.chapters) if include_chapters else None
        return cls(
            project,
            before_pages,
            after_pages,
            description,
            before_chapters=before_chapters,
            after_chapters=after_chapters,
            already_applied=True,
            on_change=on_change,
        )

    @classmethod
    def capture_lines(
        cls,
        project: Project,
        line_refs: Iterable[tuple[int, str]],
        description: str,
        mutator: Callable[[], set[int]],
        *,
        include_chapters: bool = False,
        on_change: ChangeCallback | None = None,
    ) -> ParagraphEditCommand | None:
        """Lightweight variant of ``capture`` that deep-copies only the lines in
        ``line_refs`` (plus any lines inserted by ``mutator``) instead of every
        line on the page."""
        by_page: dict[int, set[str]] = {}
        for pnum, lid in line_refs:
            by_page.setdefault(pnum, set()).add(lid)
        targets = sorted(by_page)
        before_pages: list[_PageLinesSnapshot] = []
        before_ids_by_page: dict[int, set[str]] = {}
        for num in targets:
            page = project.page_by_number(num)
            if page is None:
                continue
            touched = frozenset(by_page[num])
            before_ids_by_page[num] = {ln.id for ln in page.lines}
            before_pages.append(
                _PageLinesSnapshot(page.number, _clone_lines(page.lines, touched), page.status, touched)
            )
        before_chapters = copy.deepcopy(project.chapters) if include_chapters else None
        affected = mutator()
        if not affected:
            return None
        all_nums = sorted(set(targets) | affected)
        after_pages: list[_PageLinesSnapshot] = []
        for num in all_nums:
            page = project.page_by_number(num)
            if page is None:
                continue
            if num in by_page:
                new_ids = {ln.id for ln in page.lines} - before_ids_by_page.get(num, set())
                touched_after = frozenset(by_page[num] | new_ids)
                after_pages.append(
                    _PageLinesSnapshot(page.number, _clone_lines(page.lines, touched_after), page.status, touched_after)
                )
            else:
                after_pages.append(_PageLinesSnapshot(page.number, copy.deepcopy(page.lines), page.status))
        after_chapters = copy.deepcopy(project.chapters) if include_chapters else None
        return cls(
            project,
            before_pages,
            after_pages,
            description,
            before_chapters=before_chapters,
            after_chapters=after_chapters,
            already_applied=True,
            on_change=on_change,
        )

    def _apply(self, snapshots: list[_PageLinesSnapshot], chapters: list[Chapter] | None) -> None:
        for snap in snapshots:
            page = self.project.page_by_number(snap.page_number)
            if page is not None:
                lines = _clone_lines(snap.lines, snap.touched_ids)
                if snap.touched_ids is not None:
                    # the snapshot only refers to the other lines, and later commands have changed those
                    now = {line.id: line for line in page.lines}
                    lines = [line if line.id in snap.touched_ids else now.get(line.id, line) for line in lines]
                page.lines = lines
                page.status = snap.status
        if chapters is not None:
            self.project.chapters = copy.deepcopy(chapters)
        self._notify(set(self._pages))

    def redo(self) -> None:
        if self._skip_first_redo:
            self._skip_first_redo = False
            self._notify(set(self._pages))
            return
        self._apply(self._after_pages, self._after_chapters)

    def undo(self) -> None:
        self._skip_first_redo = False
        self._apply(self._before_pages, self._before_chapters)


class StyleDecisionCommand(ProjectCommand):
    """Approve, reject, or change styles on one or more words as a single undoable step."""

    def __init__(
        self,
        project: Project,
        changes: list[StyleChange],
        *,
        description: str = "Stil kararı",
        already_applied: bool = False,
        on_change: ChangeCallback | None = None,
    ) -> None:
        self.changes = list(changes)
        self._pages = {c.page_number for c in self.changes}
        self._skip_first_redo = already_applied
        super().__init__(project, description, on_change)

    def _apply(self, *, use_new: bool) -> None:
        seq = self.changes if use_new else reversed(self.changes)
        for ch in seq:
            page = self.project.page_by_number(ch.page_number)
            word = page.word_by_id(ch.word_id) if page is not None else None
            if word is not None:
                word.style = ch.new_style if use_new else ch.old_style
                word.style_status = ch.new_status if use_new else ch.old_status
                word.style_auto = ch.new_auto if use_new else ch.old_auto
        if self._pages:
            self._notify(set(self._pages))

    def redo(self) -> None:
        if self._skip_first_redo:
            self._skip_first_redo = False
            if self._pages:
                self._notify(set(self._pages))
            return
        self._apply(use_new=True)

    def undo(self) -> None:
        self._skip_first_redo = False
        self._apply(use_new=False)


class AcceptWordCommand(ProjectCommand):
    """The word was read rightly: be sure of it. Not ``Source.MANUAL``, which would keep the term
    dictionary away from the whole page."""

    def __init__(self, project: Project, refs: Iterable[tuple[int, str]], text: str, on_change: ChangeCallback | None = None) -> None:
        super().__init__(project, f"Kelimeyi onayla (“{text}”)", on_change)
        self._old = {(number, word.id): word.conf for number, word in self._words(refs)}

    def _words(self, refs: Iterable[tuple[int, str]]) -> list[tuple[int, Word]]:
        pages = ((number, self.project.page_by_number(number), word_id) for number, word_id in refs)
        found = ((number, page.word_by_id(word_id) if page is not None else None) for number, page, word_id in pages)
        return [(number, word) for number, word in found if word is not None]

    def redo(self) -> None:
        for _, word in self._words(self._old):
            word.conf = 100.0
        self._notify({number for number, _ in self._old})

    def undo(self) -> None:
        for number, word in self._words(self._old):
            word.conf = self._old[number, word.id]
        self._notify({number for number, _ in self._old})


class TermsAppliedCommand(ProjectCommand):
    """What a term did to the whole book. The job has already done it, so the first ``redo`` only tells.
    ``before``: the lines of the pages it changed, as they were."""

    def __init__(
        self,
        project: Project,
        before: dict[int, list[Line]],
        old_terms: dict[str, Any],
        text: str,
        on_change: ChangeCallback | None = None,
    ) -> None:
        super().__init__(project, text, on_change)
        self._old = before, old_terms
        after = {page.number: copy.deepcopy(page.lines) for page in project.pages if page.number in before}
        self._new = after, copy.deepcopy(project.book_terms)
        self._done = True

    def _put(self, state: tuple[dict[int, list[Line]], dict[str, Any]]) -> None:
        pages, terms = state
        for number, lines in pages.items():
            page = self.project.page_by_number(number)
            if page is not None:
                page.lines = copy.deepcopy(lines)
        self.project.book_terms = copy.deepcopy(terms)
        self._notify(set(pages))

    def redo(self) -> None:
        if self._done:
            self._done = False
            self._notify(set(self._new[0]))
        else:
            self._put(self._new)

    def undo(self) -> None:
        self._put(self._old)


class SetSceneBreakCommand(ProjectCommand):
    """Toggle or set a line's explicit ``scene_break`` override (AUTO / FORCED_ON / FORCED_OFF)."""

    def __init__(
        self,
        project: Project,
        page_number: int,
        line_id: str,
        new_value: SceneBreak,
        *,
        on_change: ChangeCallback | None = None,
    ) -> None:
        page = project.page_by_number(page_number)
        line = _find_line(page, line_id) if page is not None else None
        if line is None:
            raise ValueError(f"Satır bulunamadı: sayfa {page_number}, {line_id}")
        self.page_number = page_number
        self.line_id = line_id
        self.old_value = line.scene_break
        self.new_value = new_value
        label = (
            "Sahne geçişi ekle"
            if new_value is SceneBreak.FORCED_ON
            else "Sahne geçişini kaldır"
            if new_value is SceneBreak.FORCED_OFF
            else "Sahne geçişini otomatik yap"
        )
        super().__init__(project, label, on_change)

    def _apply(self, value: SceneBreak) -> None:
        page = self.project.page_by_number(self.page_number)
        line = _find_line(page, self.line_id) if page is not None else None
        if line is None:
            return
        line.scene_break = value
        self._notify({self.page_number})

    def redo(self) -> None:
        self._apply(self.new_value)

    def undo(self) -> None:
        self._apply(self.old_value)


class SetBookSceneBreakCommand(ProjectCommand):
    """Change the book's scene break settings (``scene_break_style`` and ``scene_break``) in one step."""

    def __init__(
        self,
        project: Project,
        new_style: str,
        new_mark: SceneBreakMark | None,
        *,
        on_change: ChangeCallback | None = None,
    ) -> None:
        self.old_style = project.settings.scene_break_style
        self.old_mark = project.settings.scene_break
        self.new_style = new_style
        self.new_mark = new_mark
        super().__init__(project, "Sahne geçişini değiştir", on_change)

    def _apply(self, style: str, mark: SceneBreakMark | None) -> None:
        self.project.settings.scene_break_style = style
        self.project.settings.scene_break = mark
        self._notify(set())

    def redo(self) -> None:
        self._apply(self.new_style, self.new_mark)

    def undo(self) -> None:
        self._apply(self.old_style, self.old_mark)


__all__ = [
    "AddChapterCommand",
    "DeleteChapterCommand",
    "EditWordCommand",
    "ParagraphEditCommand",
    "ProjectCommand",
    "RenameChapterCommand",
    "ReplaceAllCommand",
    "SetBookSceneBreakCommand",
    "SetChapterLevelCommand",
    "SetLineRoleCommand",
    "SetParaStartCommand",
    "SetReviewedCommand",
    "SetRoiBatchCommand",
    "SetRoiCommand",
    "SetSceneBreakCommand",
    "StyleChange",
    "StyleDecisionCommand",
    "UndoStack",
    "WordChange",
]
