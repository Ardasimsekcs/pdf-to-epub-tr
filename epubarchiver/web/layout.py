"""The "Sayfa düzeni" screen: what each line of a page is, the area to read, and reading pages again.

Everything runs in the loop's thread."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pymupdf

from ..book_edits import (
    MIN_ROI,
    add_placeholder_page,
    copy_roi_command,
    line_at,
    line_role_command,
    next_para_start,
    pages_with_own_roi,
    roi_command,
    same_half_pages,
    toggle_reviewed_command,
    word_at,
)
from ..models import BBox, Line, LineRole, Page, PageHalf, PageStatus, ParaStart, Project
from ..ocr.postprocess import term_core
from ..turkish import nfc
from ..undo_commands import EditWordCommand, SetParaStartCommand
from .terms import TermsScreen

if TYPE_CHECKING:
    from .book import BookShell
    from .check import CheckScreen

ACTIONS = frozenset(
    "go step select role para next_para area clear_area apply_all read rescan reviewed open_word set_word close_word to_terms back".split()
)
"""What the page may call."""
ROLE_NAMES = {
    LineRole.BODY: "Gövde",
    LineRole.CHAPTER_TITLE: "Bölüm başlığı",
    LineRole.HEADER: "Üstbilgi",
    LineRole.FOOTER: "Altbilgi",
    LineRole.PAGE_NUMBER: "Sayfa numarası",
    LineRole.SCENE_BREAK: "Sahne ayracı",
    LineRole.ORNAMENT: "Süs",
    LineRole.DROPCAP: "Büyük ilk harf",
}
_CHOICES = [
    (LineRole.BODY, "Gövde"),
    (LineRole.CHAPTER_TITLE, "Bölüm başlığı"),
    (LineRole.HEADER, "Üstbilgi / sayfa numarası"),
    (LineRole.SCENE_BREAK, "Sahne ayracı"),
]
_LEFT_OUT = (LineRole.HEADER, LineRole.FOOTER, LineRole.PAGE_NUMBER, LineRole.ORNAMENT)
"""One choice for the user: none of these gets into the book."""
_PARA_NAMES = {ParaStart.AUTO: "", ParaStart.FORCED_ON: "yeni paragraf başlatır", ParaStart.FORCED_OFF: "öncekiyle birleşir"}
_HALVES = {PageHalf.FULL: "", PageHalf.LEFT: " sol", PageHalf.RIGHT: " sağ"}


class LayoutScreen:
    actions = ACTIONS

    def __init__(self, shell: BookShell, project: Project, check: CheckScreen) -> None:
        self.shell = shell
        self.project = project
        self.check = check
        self._line = ""
        self._word: tuple[int, str] | None = None
        """The word being corrected: page number and id."""

    def open(self) -> None:
        self._line, self._word = "", None
        self.check.show_page(self.check.page, [])
        self.shell.refresh()

    # --- the screen

    def _page(self) -> Page | None:
        return self.project.page_by_number(self.check.page)

    def _chosen(self) -> Line | None:
        page = self._page()
        return next((ln for ln in page.lines if ln.id == self._line), None) if page is not None else None

    def state(self) -> dict[str, object]:
        page, line = self._page(), self._chosen()
        word = page.word_by_id(self._word[1]) if page is not None and self._word is not None and self._word[0] == page.number else None
        return {
            "page": self.check.page_state(),
            "pages": [[number, self._mark(number)] for number in sorted(self.shell.refs)],
            "roles": [[role.value, name] for role, name in _CHOICES],
            "lines": [self._row(page, ln) for ln in page.lines if ln.words] if page is not None else [],
            "doubtful": [
                {"box": _fraction(w.bbox, page), "title": f"“{w.text}” · güven %{w.conf:.0f}"}
                for ln in page.lines
                for w in ln.words
                if self.check.session.is_suspicious(w)
            ]
            if page is not None
            else [],
            "area": _fraction(page.roi, page) if page is not None and page.roi is not None else None,
            "line": line.id if line is not None else "",
            "role": "" if line is None else LineRole.HEADER.value if line.role in _LEFT_OUT else line.role.value,
            "para": line.para_start.value if line is not None else "",
            "reviewed": page is not None and page.status is PageStatus.REVIEWED,
            "scanned": page is not None and page.status is not PageStatus.NEW,
            "word": word.text if word is not None else None,
        }

    def _mark(self, number: int) -> str:
        page = self.project.page_by_number(number)
        status = page.status if page is not None else PageStatus.NEW
        mark = {PageStatus.NEW: "okunmadı", PageStatus.PROCESSED: "", PageStatus.REVIEWED: "✓ tamam"}[status]
        half = _HALVES[self.shell.refs[number].half]
        return " · ".join(filter(None, [half.strip(), "⚠ okunamadı" if number in self.shell.failed_pages else mark]))

    @staticmethod
    def _row(page: Page, line: Line) -> dict[str, object]:
        title = " · ".join(filter(None, [ROLE_NAMES[line.role], _PARA_NAMES[line.para_start]]))
        return {"id": line.id, "box": _fraction(line.bbox, page), "role": line.role.value, "para": line.para_start.value, "title": title}

    # --- pages

    def go(self, number: int) -> None:
        self._line, self._word = "", None
        self.check.show_page(int(number), [])
        self.shell.refresh()

    def step(self, by: int) -> None:
        self.go(self.check.page + by)

    def reviewed(self) -> None:
        page = self._page()
        if page is not None:
            self.check.apply(toggle_reviewed_command(self.project, page, self.check.book_changed))
            self.shell.refresh()

    def read(self, numbers: list[int]) -> None:
        done = {p.number for p in self.project.pages if p.status is not PageStatus.NEW}
        todo = sorted({int(n) for n in numbers} & self.shell.refs.keys() - done)
        if todo:
            self.shell.scan(todo)
        else:
            self.shell.notice("Bu sayfa zaten okunmuş. Baştan okumak için “Yeniden tara” düğmesini kullan.")

    def rescan(self, numbers: list[int]) -> None:
        wanted = sorted({int(n) for n in numbers} & self.shell.refs.keys())
        done = {p.number for p in self.project.pages if p.status is PageStatus.REVIEWED}
        todo = [n for n in wanted if n not in done]
        if not todo:
            self.shell.notice("“Sayfa tamam” dediğin sayfalar yeniden okunmaz. Önce o işareti kaldır.")
            return
        one = f"Sayfa {todo[0]}" if len(todo) == 1 else f"{len(todo)} sayfa"
        left = f"\n\n“Sayfa tamam” dediğin {len(wanted) - len(todo)} sayfa atlanır." if len(todo) < len(wanted) else ""
        self.shell.ask(
            f"{one} yeniden taransın mı?",
            "Bu sayfalarda elle yaptığın düzeltmeler silinir ve bölüm listesi yeniden kurulur: "
            f"elle verdiğin bölüm adları gider. Bu geri alınamaz.{left}",
            [("no", "Vazgeç"), ("yes", "Yeniden tara")],
            lambda key: self.shell.scan(todo) if key == "yes" else None,
            cancel="no",
        )

    # --- lines and words

    def select(self, line_id: str) -> None:
        self._line = str(line_id)
        self.shell.refresh()

    def role(self, role: str) -> None:
        page, line = self._page(), self._chosen()
        if page is None or line is None:
            return
        if self.check.apply(line_role_command(self.project, page, line.id, LineRole(role), self.check.book_changed)):
            if role == LineRole.CHAPTER_TITLE.value:
                self.shell.notice("Yeni başlığın bölüm listesine girmesi için Bölümler ekranında F5'e bas.")
        self.shell.refresh()

    def para(self, value: str) -> None:
        line = self._chosen()
        if line is not None and line.para_start.value != value:
            command = SetParaStartCommand(
                self.project, self.check.page, line.id, ParaStart(value), on_change=self.check.book_changed
            )
            self.check.apply(command)
        self.shell.refresh()

    def next_para(self, line_id: str) -> None:
        self._line = str(line_id)
        line = self._chosen()
        if line is not None:
            self.para(next_para_start(line.para_start).value)

    def open_word(self, x: float, y: float) -> None:
        page = self._page()
        line = line_at(page, x * page.width, y * page.height) if page is not None else None
        word = word_at(line, x * page.width) if line is not None and page is not None else None
        if word is not None and page is not None and line is not None:
            self._line, self._word = line.id, (page.number, word.id)
        self.shell.refresh()

    def to_terms(self, x: float, y: float) -> None:
        """The word goes into the form of the dictionary, as the wrong reading."""
        page, terms = self._page(), self.shell.screens["terms"]
        line = line_at(page, x * page.width, y * page.height) if page is not None else None
        word = word_at(line, x * page.width) if line is not None and page is not None else None
        if word is not None and isinstance(terms, TermsScreen):
            terms.wrong = term_core(word.text)
            self.shell.show_screen("terms")

    def set_word(self, text: str) -> None:
        page, new = self._page(), nfc(" ".join(text.split()))
        word = page.word_by_id(self._word[1]) if page is not None and self._word is not None else None
        if page is not None and word is not None and new and new != word.text:
            old = word.text
            self.check.apply(EditWordCommand(self.project, page.number, word.id, new, on_change=self.check.book_changed))
            self.check.learn([(old, new, page.number, word.id)])
        self.close_word()

    def close_word(self) -> None:
        self._word = None
        self.shell.refresh()

    # --- the area to read

    def area(self, x0: float, y0: float, x1: float, y1: float) -> None:
        number, page = self.check.page, self._page()
        if page is None:
            size = self._image_size(number)
            if size is None:
                return
            page = add_placeholder_page(self.project, self.shell.refs, number, size)
        left, right = sorted((x0, x1))
        top, bottom = sorted((y0, y1))
        box = BBox(
            max(0, round(left * page.width)),
            max(0, round(top * page.height)),
            min(page.width, round(right * page.width)),
            min(page.height, round(bottom * page.height)),
        )
        if box.width < MIN_ROI or box.height < MIN_ROI:
            return
        if not self.check.apply(roi_command(self.project, page, box, self.check.book_changed)):
            return
        self.shell.refresh()
        if page.status is PageStatus.PROCESSED:
            self.rescan([number])
        elif page.status is PageStatus.NEW:
            self.shell.notice("Okunacak alan kaydedildi; sayfa taranınca kullanılacak.")
        else:
            self.shell.notice("Okunacak alan kaydedildi. “Sayfa tamam” dediğin için sayfa yeniden okunmaz.")

    def _image_size(self, number: int) -> tuple[int, int] | None:
        path = self.check.image_file(number)
        if not path.is_file():
            return None
        pixmap = pymupdf.Pixmap(str(path))
        return pixmap.width, pixmap.height

    def clear_area(self) -> None:
        page = self._page()
        if page is not None:
            self.check.apply(roi_command(self.project, page, None, self.check.book_changed))
        self.shell.refresh()

    def apply_all(self) -> None:
        page = self._page()
        if page is None or page.roi is None:
            self.shell.notice("Önce “Alan seç” ile bu sayfada okunacak alanı çiz.")
            return
        others = same_half_pages(self.shell.refs, page)
        own = pages_with_own_roi(self.project, others, page.roi)
        if own:
            self.shell.ask(
                "Kendi alanı olan sayfalar",
                f"{len(own)} sayfanın kendi okunacak alanı var. Onlarınki de değiştirilsin mi?",
                [("no", "Vazgeç"), ("rest", "Onlar kalsın"), ("all", "Hepsini değiştir")],
                lambda key: self._copy_area(page, others if key == "all" else [n for n in others if n not in own])
                if key != "no"
                else None,
                cancel="no",
            )
        else:
            self._copy_area(page, others)

    def _copy_area(self, page: Page, others: list[int]) -> None:
        command = copy_roi_command(self.project, self.shell.refs, page, others, self.check.book_changed)
        self.check.apply(command)
        self.shell.refresh()
        count = len(command.changes) if command is not None else 0
        self.shell.notice(f"Alan {count} sayfaya uygulandı. Okunmuş sayfalar ancak yeniden taranınca değişir.")

    def back(self) -> None:
        self.shell.show_text()


def _fraction(box: BBox, page: Page) -> list[float]:
    return [box.x0 / page.width, box.y0 / page.height, (box.x1 - box.x0) / page.width, (box.y1 - box.y0) / page.height]
