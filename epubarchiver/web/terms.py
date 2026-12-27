"""The "Sözlük ve adlar" screen: words that are always corrected, in this book or in every book,
and the names of its characters. What is added is applied to the whole book at once.

Everything runs in the loop's thread."""

from __future__ import annotations

import copy
import logging
from collections.abc import Callable
from typing import TYPE_CHECKING

from ..jobs import CorrectionWorker, NameCorrectionWorker, language_resources, reload_terms, user_message
from ..models import Project
from ..names import DEFAULT_SUSPICIOUS_CONF, clean_character_names, extract_character_names, new_character_names
from ..ocr.postprocess import TermSet, find_proper_noun_entries, parse_wrongs, term_row_problems
from ..paths import active_terms_path, user_terms_path
from ..turkish import nfc, tr_casefold

if TYPE_CHECKING:
    from .book import BookShell
    from .check import CheckScreen

log = logging.getLogger(__name__)

ACTIONS = frozenset("scope search edit add remove fuzzy move add_name remove_name find_names".split())
"""What the page may call."""


class TermsScreen:
    actions = ACTIONS

    def __init__(self, shell: BookShell, project: Project, check: CheckScreen) -> None:
        self.shell = shell
        self.project = project
        self.check = check
        self.wrong = ""
        """A word chosen on a page, to be put in the form when the screen opens."""
        self._everywhere = False
        self._query = ""
        self._editing = ""
        """The correct spelling of the entry that is in the form."""
        self._form = (0, "", "")
        self._name_form = (0, "")
        """What Python puts into the fields; the number tells the page that it is new."""
        self._general: TermSet | None = None
        """Nothing if the file cannot be read: then it must not be written over either."""

    def open(self) -> None:
        self._read_general()
        if self.wrong:
            self._everywhere = False
        self._query = ""
        self._fill("", self.wrong)
        self.wrong = ""
        self.shell.refresh()

    def _read_general(self) -> None:
        try:
            self._general = TermSet.load(active_terms_path())
        except (OSError, ValueError):
            log.exception("Genel terim sözlüğü okunamadı")
            self._general = None

    def _terms(self) -> TermSet | None:
        """A copy to change; ``_store`` keeps it."""
        return copy.deepcopy(self._general) if self._everywhere else TermSet.from_project_data(self.project.book_terms)

    def _fill(self, right: str, wrong: str, editing: str = "") -> None:
        self._editing = editing
        self._form = (self._form[0] + 1, right, wrong)

    def state(self) -> dict[str, object]:
        terms = self._terms()
        entries = terms.entries if terms is not None else []
        if all(e.right != self._editing for e in entries):
            self._editing = ""  # undone meanwhile
        needle = tr_casefold(self._query)
        return {
            "everywhere": self._everywhere,
            "unreadable": terms is None,
            "total": len(entries),
            "terms": [
                {"right": e.right, "wrong": ", ".join(e.wrongs)}
                for e in entries
                if needle in tr_casefold(" ".join([e.right, *e.wrongs]))
            ],
            "query": self._query,
            "editing": self._editing,
            "form": self._form,
            "fuzzy": terms is not None and terms.fuzzy,
            "proper": len(find_proper_noun_entries(terms)) if terms is not None and self._everywhere else 0,
            "names": self.project.character_names,
            "name_form": self._name_form,
        }

    def _when_free(self, then: Callable[[], None]) -> None:
        """Jobs wait for the save in the background; the book may be closed by then."""
        self.shell.when_idle(lambda: then() if self.shell.check is self.check else None)

    # --- the dictionary

    def scope(self, everywhere: bool) -> None:
        self._everywhere = bool(everywhere)
        self._editing = ""
        self.shell.refresh()

    def search(self, text: str) -> None:
        self._query = nfc(text.strip())
        self.shell.refresh()

    def edit(self, right: str) -> None:
        """Puts the entry into the form; a second click takes it out again."""
        terms = self._terms()
        entry = next((e for e in terms.entries if e.right == right), None) if terms is not None else None
        if entry is None or self._editing == right:
            self._fill("", "")
        else:
            self._fill(entry.right, ", ".join(entry.wrongs), editing=entry.right)
        self.shell.refresh()

    def _store(self, terms: TermSet, everywhere: bool) -> bool:
        """Keep the changed dictionary; the reason is told if that fails."""
        if everywhere:
            try:
                terms.save(user_terms_path())
            except OSError as exc:
                log.exception("Terim sözlüğü kaydedilemedi")
                self.shell.error(user_message(exc))
                return False
            self._general = terms
            reload_terms()
        else:
            self.project.book_terms = terms.to_data()
            self.shell.changed()
        return True

    def _correct(self, text: str, old_terms: dict[str, object], start: str) -> None:
        def told(lines: int) -> str:
            found = f"{lines} satır düzeltildi. Geri almak için Ctrl+Z." if lines else "Kitapta düzeltilecek başka yer yok."
            return f"{start} {found}"

        self.check.correct(CorrectionWorker(self.project), text, old_terms, told)

    def add(self, right: str, wrong: str) -> None:
        self._when_free(lambda: self._add(nfc(" ".join(right.split())), nfc(wrong)))

    def _add(self, right: str, wrong: str) -> None:
        terms, old = self._terms(), copy.deepcopy(self.project.book_terms)
        if terms is None:
            return
        problems = term_row_problems([(right, wrong)]) or ([] if right else ["Önce doğru yazımı yaz."])
        if problems:
            self.shell.notice(problems[0])
            return
        if self._editing:
            terms.remove_entry(self._editing)
        terms.add(right, parse_wrongs(wrong))
        if self._store(terms, self._everywhere):
            self._fill("", "")
            where = "Genel sözlüğe" if self._everywhere else "Bu kitabın sözlüğüne"
            self._correct(f"Sözlüğe ekle (“{right}”)", old, f"{where} yazıldı.")

    def remove(self, right: str) -> None:
        terms, old = self._terms(), copy.deepcopy(self.project.book_terms)
        entry = next((e for e in terms.entries if e.right == right), None) if terms is not None else None
        if terms is None or entry is None:
            return
        terms.entries.remove(entry)
        if not self._store(terms, self._everywhere):
            return
        if self._everywhere:  # no undo outside the book: what was removed can be added again
            self._fill(entry.right, ", ".join(entry.wrongs))
            hint = "Geri almak için “Sözlüğe ekle”ye bas."
        else:
            self._fill("", "")
            hint = "Geri almak için Ctrl+Z."
        self._dictionary_changed(old, f"Sözlükten sil (“{right}”)")
        self.shell.notice(f"“{right}” sözlükten silindi; kitaptaki yazılar değişmedi. {hint}")

    def _dictionary_changed(self, old: dict[str, object], text: str) -> None:
        """Without a word of the book being corrected."""
        if old != self.project.book_terms:
            self.check.session.terms_applied({}, old, text)
        self.check.know_words()
        self.shell.refresh()

    def fuzzy(self, wanted: bool) -> None:
        self._when_free(lambda: self._set_fuzzy(bool(wanted)))

    def _set_fuzzy(self, wanted: bool) -> None:
        terms, old = self._terms(), copy.deepcopy(self.project.book_terms)
        if terms is None or terms.fuzzy == wanted:
            return
        terms.fuzzy = wanted
        if not self._store(terms, self._everywhere):
            self.shell.refresh()
        elif wanted:
            self._correct("Benzer okunuşları da düzelt", old, "Benzer okunuşlar da düzeltilecek.")
        else:
            self._dictionary_changed(old, "Benzer okunuşları düzeltme")

    def move(self) -> None:
        """The entry in the form goes to the other dictionary; without one, all names do."""
        terms = self._terms()
        if terms is None:
            return
        if self._editing:
            self._move({self._editing})
        elif self._everywhere and (names := {e.right for e in find_proper_noun_entries(terms)}):
            self.shell.ask(
                "Özel adlar bu kitaba taşınsın mı?",
                f"Genel sözlükteki {len(names)} özel ad yalnız bu kitabın sözlüğünde kalır; başka kitaplarda düzeltilmez.",
                [("no", "Vazgeç"), ("yes", "Bu kitaba taşı")],
                lambda key: self._move(names) if key == "yes" else None,
                cancel="no",
            )

    def _move(self, rights: set[str]) -> None:
        from_general = self._everywhere
        book, general = TermSet.from_project_data(self.project.book_terms), copy.deepcopy(self._general)
        if general is None:
            self.shell.error("Genel sözlük okunamadığı için taşınamadı.")
            return
        source, target = (general, book) if from_general else (book, general)
        old = copy.deepcopy(self.project.book_terms)
        moved = [e for e in source.entries if e.right in rights]
        source.entries = [e for e in source.entries if e.right not in rights]
        for entry in moved:
            target.add(entry.right, list(entry.wrongs))
        if not (moved and self._store(general, True) and self._store(book, False)):
            return
        self._fill("", "")
        self._dictionary_changed(old, "Sözlükler arasında taşı")
        what = f"“{moved[0].right}”" if len(moved) == 1 else f"{len(moved)} kayıt"
        self.shell.notice(f"{what} {'bu kitabın sözlüğüne' if from_general else 'genel sözlüğe'} taşındı.")

    # --- the names of the characters

    def add_name(self, name: str) -> None:
        name = nfc(" ".join(name.split()))
        if name:
            self._when_free(lambda: self._add_names([name], f"“{name}” eklendi."))

    def find_names(self) -> None:
        self._when_free(self._find_names)

    def _find_names(self) -> None:
        found = extract_character_names(self.project, language_resources()[0], save=False)
        if not found:
            self.shell.notice("Kitabın başındaki sayfalarda kişi listesi bulunamadı.")
            return
        new = new_character_names(self.project.character_names, found)
        self._add_names(new, f"Kişi listesinden {len(new)} ad eklendi.")

    def _add_names(self, names: list[str], start: str) -> None:
        kept = clean_character_names([*self.project.character_names, *names])
        if kept == self.project.character_names:
            self.shell.notice("Bu adlar listede zaten var.")
            return
        self.project.character_names = kept
        self.shell.changed()
        self._name_form = (self._name_form[0] + 1, "")

        def told(words: int) -> str:
            found = f"{words} kelime düzeltildi, bakman için işaretlendi. Geri almak için Ctrl+Z." if words else ""
            return f"{start} {found or 'Kitapta düzeltilecek yer yok.'}"

        # below the limit of this user, so that every corrected word waits to be looked at
        conf = min(DEFAULT_SUSPICIOUS_CONF, max(0, self.check.session.low_conf - 1))
        terms = copy.deepcopy(self.project.book_terms)
        self.check.correct(NameCorrectionWorker(self.project, suspicious_conf=conf), "Karakter adlarına göre düzelt", terms, told)

    def remove_name(self, name: str) -> None:
        if name not in self.project.character_names:
            return
        self.project.character_names = [n for n in self.project.character_names if n != name]
        self._name_form = (self._name_form[0] + 1, name)
        self.shell.changed()
        self.check.know_words()
        self.shell.refresh()
        self.shell.notice(f"“{name}” listeden silindi. Geri almak için “Adı ekle”ye bas.")
