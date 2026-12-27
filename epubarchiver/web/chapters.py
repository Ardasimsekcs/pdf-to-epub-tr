"""The "Bölümler" screen: names, kinds and places of the chapters beside their PDF page.

Everything runs in the loop's thread."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..book_edits import add_chapter_command, chapter_start, rename_chapter_command
from ..jobs import AnalyzeWorker
from ..models import Chapter, Page, PageStatus, Project
from ..names import page_number_of_line
from ..text_flow import TocComparison, compare_with_toc, is_generic_or_suspect_chapter
from ..turkish import tr_upper
from ..undo_commands import DeleteChapterCommand, SetChapterLevelCommand

if TYPE_CHECKING:
    from .book import BookShell
    from .check import CheckScreen

ACTIONS = frozenset("select save add remove step show_missing show_page find_again back".split())
"""What the page may call."""


class ChaptersScreen:
    actions = ACTIONS

    def __init__(self, shell: BookShell, project: Project, check: CheckScreen) -> None:
        self.shell = shell
        self.project = project
        self.check = check
        self._line = ""
        """Where the selected chapter starts: numbers change when chapters come and go."""
        self._missing = False

    def _index(self) -> int | None:
        return next((i for i, c in enumerate(self.project.chapters) if c.start_line_id == self._line), None)

    def _toc(self) -> TocComparison | None:
        return compare_with_toc(self.project.chapters, [p for p in self.project.pages if p.status is not PageStatus.NEW])

    def open(self) -> None:
        metas = self.check.session.metas
        index = metas[self.check.session.index].chapter_index if metas else None
        self.select(index if index is not None else 0)

    def state(self) -> dict[str, object]:
        toc, index = self._toc(), self._index()
        extra = set(toc.extra_chapter_ids) if toc is not None else set()
        chosen = self.project.chapters[index] if index is not None else None
        page = self.project.page_by_number(self.check.page)
        return {
            "toc": f"{toc.warning}." if toc is not None and toc.warning else "",
            "missing": [
                {"title": e.title, "ref": f"İçindekiler: sayfa {e.page_ref}" if e.page_ref is not None else "", "page": e.source_page}
                for e in (toc.missing_entries if toc is not None else [])
            ],
            "show_missing": self._missing,
            "chapters": [self._row(c, extra) for c in self.project.chapters],
            "selected": index,
            "name": chosen.title if chosen is not None else "",
            "level": 1 if chosen is not None and self._is_part(chosen) else 2,
            "page": self.check.page_state(),
            "can_add": self._readable(page),
        }

    @staticmethod
    def _readable(page: Page | None) -> bool:
        return page is not None and page.status is not PageStatus.NEW and bool(page.lines)

    def _is_part(self, chapter: Chapter) -> bool:
        """In a book without parts the chapters themselves are on the first level."""
        return chapter.level == 1 and (any(c.level > 1 for c in self.project.chapters) or "KISIM" in tr_upper(chapter.title))

    def _row(self, chapter: Chapter, extra: set[str]) -> dict[str, object]:
        suspect = is_generic_or_suspect_chapter(chapter.title)
        note = "adı okunamamış olabilir" if suspect else "içindekilerde yok" if chapter.start_line_id in extra else ""
        return {"title": chapter.title, "level": chapter.level, "part": self._is_part(chapter), "page": page_number_of_line(chapter.start_line_id), "note": note}

    # --- what the user does

    def select(self, index: int) -> None:
        if 0 <= index < len(self.project.chapters):
            self._line = self.project.chapters[index].start_line_id
            self.check.show_line(self._line)
        self.shell.refresh()

    def save(self, name: str, level: int) -> None:
        index = self._index()
        if index is not None:
            chapter = self.project.chapters[index]
            was_part, part = self._is_part(chapter), int(level) == 1
            self.check.apply(rename_chapter_command(self.project, index, " ".join(name.split()), self.check.book_changed))
            if part != was_part:
                others = 2 if part and chapter.level == 1 else None  # the first part of the book
                self.check.apply(
                    SetChapterLevelCommand(self.project, index, int(level), others=others, on_change=self.check.book_changed)
                )
        self.shell.refresh()

    def add(self) -> None:
        """On the page shown; its name can then be corrected."""
        page = self.project.page_by_number(self.check.page)
        if page is None or not self._readable(page):
            return
        line, title = chapter_start(page)
        if all(c.start_line_id != line.id for c in self.project.chapters):
            flat = self.project.chapters and all(c.level == 1 and not self._is_part(c) for c in self.project.chapters)
            command = add_chapter_command(self.project, line, title, 1 if flat else 2, self.check.book_changed)
            self.check.apply(command)
        else:
            self.shell.notice("Bu sayfada başlayan bir bölüm zaten var.")
        self._line = line.id
        self.shell.refresh()

    def remove(self) -> None:
        index = self._index()
        if index is None:
            return
        title = self.project.chapters[index].title
        self.check.apply(DeleteChapterCommand(self.project, index, on_change=self.check.book_changed))
        self.select(min(index, len(self.project.chapters) - 1))
        self.shell.notice(f"“{title}” bölümü silindi; metni kitapta kalır. Geri almak için Ctrl+Z.")

    def step(self, by: int) -> None:
        self.check.step_page(by)

    def show_missing(self) -> None:
        self._missing = not self._missing
        self.shell.refresh()

    def show_page(self, number: int) -> None:
        self.check.show_page(int(number), [])
        self.shell.refresh()

    def find_again(self) -> None:
        self.shell.ask(
            "Bölümler yeniden bulunsun mu?",
            "Bölüm listesi baştan kurulur: elle verdiğin adlar, eklediğin ve sildiğin bölümler gider. Bu geri alınamaz.",
            [("no", "Vazgeç"), ("yes", "Yeniden bul")],
            self._find_answered,
            cancel="no",
        )

    def _find_answered(self, key: str) -> None:
        if key == "yes" and not self.shell.busy and self.shell.project_file is not None:
            self.shell.find_chapters_again(AnalyzeWorker(self.project, self.shell.project_file))

    def back(self) -> None:
        self.shell.show_text()
