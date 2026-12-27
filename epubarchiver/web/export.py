"""The "Aktar" screen: the name, author and cover of the book, what is still open, and the EPUB.

Everything runs in the loop's thread."""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

import pymupdf

from ..converter import NO_COVER, cover_page_of, render_cover, safe_filename
from ..image_processing import PDF_LOCK
from ..jobs import ExportWorker, SaveWorker
from ..models import SCENE_BREAK_STYLES, Project
from ..review import StyleGap, style_gap, unscanned_pages
from ..style_detector import collect_style_boxes
from ..turkish import nfc

if TYPE_CHECKING:
    from .book import BookShell
    from .check import CheckScreen

log = logging.getLogger(__name__)

EPUB_FILES = "EPUB (*.epub)"
ACTIONS = frozenset("details open_cover show_cover use_cover close_cover create look back show_folder no_cover front_matter scene_breaks".split())
"""What the page may call."""


class ExportScreen:
    actions = ACTIONS

    def __init__(self, shell: BookShell, project: Project, check: CheckScreen) -> None:
        self.shell = shell
        self.project = project
        self.check = check
        self._pick: int | None = None
        """The page shown while the user chooses a cover."""
        self._cover: str | None = None
        """What comes back when the book is to have a cover after all."""

    def open(self) -> None:
        self.shell.refresh()

    def state(self) -> dict[str, object]:
        cover = cover_page_of(self.project.metadata)
        return {
            "running": isinstance(self.shell.job, ExportWorker),
            "name": self.project.metadata.title,
            "author": self.project.metadata.author,
            "cover": self._image(cover) if cover is not None else {"src": "", "error": "Kapak yok"},
            "pick": {"number": self._pick, "pages": len(self.shell.refs), **self._image(self._pick)} if self._pick is not None else None,
            "waiting": self.check.state()["waiting"],
            "no_cover": cover is None,
            "front_matter": self.project.settings.include_front_matter,
            "scene_breaks": self.project.settings.scene_break_style,
            "done": self.shell.epub if self.shell.exported else "",
        }

    def details(self, title: str, author: str) -> None:
        meta = self.project.metadata
        title, author = (nfc(" ".join(text.split())) for text in (title, author))
        if (title, author) != (meta.title, meta.author):
            meta.title, meta.author = title, author
            self.shell.show_title()
            self.shell.changed()
            self.shell.refresh()

    # --- the cover

    def _image(self, number: int) -> dict[str, str]:
        """The page reads the file itself; pictures sent through the bridge would leak memory."""
        path = self.check.loader.cache.directory / f"{number:04d}_kapak.jpg"
        try:
            if not path.is_file():
                with PDF_LOCK, pymupdf.open(self.project.pdf_path) as doc:
                    data = render_cover(doc, number)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
        except (RuntimeError, OSError, ValueError, IndexError) as exc:
            log.warning("Kapak görüntüsü hazırlanamadı: %s", exc)
            return {"src": "", "error": "Bu sayfanın görüntüsü hazırlanamadı."}
        return {"src": path.as_uri(), "error": ""}

    def open_cover(self) -> None:
        self.show_cover(cover_page_of(self.project.metadata) or 1)

    def show_cover(self, number: int) -> None:
        self._pick = max(1, min(int(number), len(self.shell.refs)))
        self.shell.refresh()

    def use_cover(self) -> None:
        if self._pick is not None and self._pick != cover_page_of(self.project.metadata):
            self.project.metadata.cover = str(self._pick)
            self.shell.changed()
        self.close_cover()

    def close_cover(self) -> None:
        self._pick = None
        self.shell.refresh()

    # --- other options

    def no_cover(self, wanted: bool) -> None:
        meta = self.project.metadata
        if wanted == (cover_page_of(meta) is None):
            return
        if wanted:
            self._cover, meta.cover = meta.cover, NO_COVER
        else:
            meta.cover = self._cover
        self._option_changed()

    def front_matter(self, wanted: bool) -> None:
        self.project.settings.include_front_matter = bool(wanted)
        self.check.reload()  # the pages before the first chapter come or go
        self._option_changed()

    def scene_breaks(self, style: str) -> None:
        if style in SCENE_BREAK_STYLES:
            self.project.settings.scene_break_style = style
            self._option_changed()

    def _option_changed(self) -> None:
        self.shell.changed()
        self.shell.refresh()

    # --- the EPUB

    def show_folder(self) -> None:
        self.shell.show_epub(str(self.shell.project_file))

    def back(self) -> None:
        self.shell.show_text()

    def look(self) -> None:
        """At the first place that waits."""
        self.shell.show_text()
        self.check.step()

    def create(self) -> None:
        job = self.shell.job
        if isinstance(job, SaveWorker):
            self.shell.when_idle(self.create)
            return
        if job is not None or self.shell.asking:
            return
        missing = len(unscanned_pages(self.project, self.shell.refs))
        if missing:
            self.shell.ask(
                "Taranmamış sayfalar",
                f"{missing} sayfa henüz taranmadı.\n\nÖnce hepsi taransın mı? Tarama bitince EPUB kendiliğinden kaydedilir.",
                [("no", "Vazgeç"), ("only", "Yalnız taranmışları aktar"), ("scan", "Tara ve aktar")],
                self._missing_answered,
                cancel="no",
                primary="scan",
            )
        else:
            self._check_styles()

    def _missing_answered(self, key: str) -> None:
        if key == "scan":
            self._choose_file(self.shell.scan_and_export)
        elif key == "only":
            self._check_styles()

    def _check_styles(self) -> None:
        gap = style_gap(self.project, style_scanned=self.shell.style_scanned)
        if gap is StyleGap.PENDING:
            self.shell.ask(
                f"{len(collect_style_boxes(self.project))} italik/kalın onay bekliyor",
                "Onaylamadığın stiller EPUB'a düz metin olarak yazılır.",
                [("no", "Vazgeç"), ("go", "İncelemeden aktar"), ("look", "Şimdi incele")],
                self._styles_answered,
                cancel="no",
                primary="look",
            )
        elif gap is StyleGap.NOT_SCANNED:
            self.shell.ask(
                "Stil taraması yapılmadı",
                "Taranmış sayfalarda italik ve kalın yazılar henüz aranmadı; bunlar EPUB'a düz metin olarak yazılır.\n\n"
                "Önce aransın mı?",
                [("no", "Vazgeç"), ("go", "İncelemeden aktar"), ("find", "Stilleri tara")],
                self._styles_answered,
                cancel="no",
                primary="find",
            )
        else:
            self._choose_file(self.shell.export_to)

    def _styles_answered(self, key: str) -> None:
        if key == "go":
            self._choose_file(self.shell.export_to)
        elif key == "find":
            self.shell.find_styles()
        elif key == "look":
            self.shell.show_text()
            self.check.review_styles()

    def _choose_file(self, then: Callable[[Path], None]) -> None:
        pdf = Path(self.project.pdf_path)
        name = safe_filename(self.project.metadata.title or pdf.stem) + ".epub"
        self.shell.choose_target(name, EPUB_FILES, then, str(pdf.parent))
