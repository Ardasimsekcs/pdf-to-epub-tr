"""The "Bul ve değiştir" screen: every place of a word in the book, and writing another there.

Everything runs in the loop's thread."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..models import Line, Project
from ..search import NOT_READ, WordMatch, collect_replacements, find_word_matches, replace_in_text
from ..undo_commands import EditWordCommand, ReplaceAllCommand

if TYPE_CHECKING:
    from .book import BookShell
    from .check import CheckScreen

ACTIONS = frozenset("search step show replace replace_all".split())
"""What the page may call."""
SHOWN = 200
"""Results in the list at one time."""


class FindScreen:
    actions = ACTIONS

    def __init__(self, shell: BookShell, project: Project, check: CheckScreen) -> None:
        self.shell = shell
        self.project = project
        self.check = check
        self._query = ""
        self._case = False
        self._whole = False
        self._current = 0
        self._found: list[WordMatch] = []
        self._found_for: tuple[object, ...] = ()
        """What the list was made for: it is made again when that or the book changes."""

    def open(self) -> None:
        self.shell.refresh()

    def _matches(self) -> list[WordMatch]:
        wanted = (self._query, self._case, self._whole, self.check.version)
        if wanted != self._found_for:
            self._found_for = wanted
            every = find_word_matches(self.project, self._query, case_sensitive=self._case, whole_word=self._whole)
            self._found = [m for m in every if self._line(m).role not in NOT_READ]
            self._current = min(self._current, max(len(self._found) - 1, 0))
        return self._found

    def _line(self, match: WordMatch) -> Line:
        page = self.project.page_by_number(match.page_number)
        assert page is not None
        return page.lines[match.line_index]

    def state(self) -> dict[str, object]:
        matches = self._matches()
        first = self._current - self._current % SHOWN
        return {
            "query": self._query,
            "case": self._case,
            "whole": self._whole,
            "total": len(matches),
            "first": first,
            "current": self._current,
            "results": [self._row(match) for match in matches[first : first + SHOWN]],
        }

    def _row(self, match: WordMatch) -> dict[str, object]:
        words = [w.text for w in self._line(match).words]
        return {
            "page": match.page_number,
            "before": " ".join(words[: match.word_index]),
            "word": match.word.text,
            "after": " ".join(words[match.word_index + 1 :]),
        }

    # --- what the user does

    def search(self, query: str, case: bool, whole: bool) -> None:
        wanted = (query.strip(), bool(case), bool(whole))
        if wanted != (self._query, self._case, self._whole):
            self._query, self._case, self._whole = wanted
            self._current = 0
        self.shell.refresh()

    def step(self, by: int) -> None:
        matches = self._matches()
        if matches:
            self._current = (self._current + by) % len(matches)
        self.shell.refresh()

    def show(self, index: int) -> None:
        """In the text; a word that is not part of it is shown on its page."""
        matches = self._matches()
        if not 0 <= index < len(matches):
            return
        self._current = index
        match = matches[index]
        if not self.check.show_word(match.page_number, match.word.id):
            self.check.show_page(match.page_number, [])
            self.shell.show_screen("layout")

    def replace(self, text: str) -> None:
        matches = self._matches()
        if not matches:
            return
        match = matches[self._current]
        old = match.word.text
        new, _ = replace_in_text(old, self._query, text.strip(), case_sensitive=self._case, whole_word=self._whole)
        if not new.strip():
            self._empty()
        elif new == old:
            self.step(1)
        else:
            command = EditWordCommand(self.project, match.page_number, match.word.id, new, on_change=self.check.book_changed)
            self.check.apply(command)
            self.check.learn([(old, new, match.page_number, match.word.id)])
            if any(m.word is match.word for m in self._matches()):
                self.step(1)  # the new word holds the old one: "gel" in "geldi"
            self.shell.refresh()

    def replace_all(self, text: str) -> None:
        read = {(m.page_number, m.word.id) for m in self._matches()}
        changes = [
            change
            for change in collect_replacements(
                self.project, self._query, text.strip(), case_sensitive=self._case, whole_word=self._whole
            )
            if (change.page_number, change.word_id) in read
        ]
        if not changes:
            if read and not text.strip():
                self._empty()
            return
        self.check.apply(ReplaceAllCommand(self.project, changes, on_change=self.check.book_changed))
        self.check.learn([(c.old_text, c.new_text, c.page_number, c.word_id) for c in changes])
        self.shell.refresh()
        self.shell.notice(f"{len(changes)} yer değiştirildi. Geri almak için Ctrl+Z.")

    def _empty(self) -> None:
        self.shell.notice("“Yerine” boş. Bir kelimeyi silmek için sonuca tıkla ve metinde sil.")
