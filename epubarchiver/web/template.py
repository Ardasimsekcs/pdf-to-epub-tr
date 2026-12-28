"""The "EPUB şablonu" screen: how chapters look in the EPUB. A change goes into the book as soon as
it is valid; until then the last valid one stays in use.

Everything runs in the loop's thread."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

from ..epub_builder import CSS, preview_html, preview_samples
from ..epub_template import (
    DEFAULT_CHAPTER_XHTML,
    PLACEHOLDERS,
    PRESET_CHOICES,
    EpubTemplate,
    export_template_file,
    get_preset,
    import_template_file,
    validate_template,
)
from ..jobs import user_message
from ..models import Project
from ..text_flow import Section

if TYPE_CHECKING:
    from .book import BookShell
    from .check import CheckScreen

log = logging.getLogger(__name__)

ACTIONS = frozenset("edit preset sample make_default load_file save_file done".split())
"""What the page may call."""
TEMPLATE_FILES = "EPUB şablonu (*.json)"


class TemplateScreen:
    actions = ACTIONS

    def __init__(self, shell: BookShell, project: Project, check: CheckScreen) -> None:
        self.shell = shell
        self.project = project
        self.check = check
        self._draft = EpubTemplate()
        """What the fields hold; the book has it too unless there are ``_errors``."""
        self._errors: list[str] = []
        self._fields = 0
        """Goes up when the fields are to be filled anew."""
        self._samples: list[tuple[str, Section, str]] = []
        self._sample: int | None = None

    def open(self) -> None:
        if not self._errors:  # something half written is still there
            self._draft = EpubTemplate.from_dict(self.project.settings.epub_template)
        self._fields += 1
        self._samples = preview_samples(self.project)
        if self._sample is None:  # a chapter rather than the page of a part
            self._sample = next((i for i, (_, section, _) in enumerate(self._samples) if section.level > 1), 0)
        self._sample = min(self._sample, len(self._samples) - 1)
        self.shell.refresh()

    def state(self) -> dict[str, object]:
        draft = self._draft
        sample = self._sample or 0
        _, section, part = self._samples[sample]
        kept = self.project.settings.epub_template
        return {
            "fields": [self._fields, draft.xhtml, draft.css, draft.part_xhtml],
            "presets": PRESET_CHOICES,
            "preset": "default" if draft.is_default else draft.preset,
            "hints": [DEFAULT_CHAPTER_XHTML, CSS],
            "placeholders": PLACEHOLDERS,
            "errors": self._errors,
            "samples": [label for label, _, _ in self._samples],
            "sample": sample,
            "preview": ""
            if self._errors
            else preview_html(
                section,
                draft,
                self.project.metadata,
                part,
                self.project.settings.scene_break_style,
                self.project.settings.scene_break,
            ),
            "is_default": self.shell.settings.default_epub_template == kept,
            "plain": not kept,
        }

    def _use(self, template: EpubTemplate) -> None:
        self._draft = template
        self._errors = [error.format() for error in validate_template(template)[:5]]
        old, new = self.project.settings.epub_template, template.to_dict()
        if not self._errors and new != old:
            self.project.settings.epub_template = new
            if old and self.shell.settings.default_epub_template == old:
                self.shell.settings.default_epub_template = new
            self.shell.changed()
        self.shell.refresh()

    def edit(self, xhtml: str, css: str, part_xhtml: str) -> None:
        now = self._draft
        if (xhtml, css, part_xhtml) != (now.xhtml, now.css, now.part_xhtml):
            self._use(EpubTemplate(xhtml=xhtml, css=css, part_xhtml=part_xhtml, preset="custom"))

    def _replace(self, template: EpubTemplate) -> None:
        """All fields at once; what the user has written is not thrown away without asking."""

        def replace(key: str) -> None:
            if key == "yes":
                self._fields += 1
                self._use(template)

        if self._draft.is_default or self._draft == get_preset(self._draft.preset):
            replace("yes")
        else:
            self.shell.ask(
                "Yazdığın şablon değişsin mi?",
                "Bu kitap için yazdığın şablonun yerine yenisi gelir. Saklamak istersen önce “Dışa aktar”.",
                [("no", "Vazgeç"), ("yes", "Değiştir")],
                replace,
                cancel="no",
            )

    def preset(self, name: str) -> None:
        self._replace(get_preset(name))

    def sample(self, index: int) -> None:
        self._sample = min(max(int(index), 0), len(self._samples) - 1)
        self.shell.refresh()

    def make_default(self, wanted: bool) -> None:
        self.shell.settings.default_epub_template = self.project.settings.epub_template if wanted else {}
        self.shell.refresh()

    def _here(self) -> bool:
        """The file dialog does not stop the program; the book may be closed meanwhile."""
        return self.shell.check is self.check and self.shell.screen == "template"

    def load_file(self) -> None:
        def load(path: Path) -> None:
            if not self._here():
                return
            try:
                template = import_template_file(path)
            except (OSError, ValueError):
                log.warning("Şablon dosyası okunamadı: %s", path, exc_info=True)
                self.shell.error(f"Bu dosya bir EPUB şablonu değil ya da okunamadı:\n{path.name}", "Şablon alınamadı")
                return
            self._replace(template)

        self.shell.choose_file(TEMPLATE_FILES, load)

    def save_file(self) -> None:
        if self._errors:
            self.shell.notice("Önce şablondaki hatayı düzelt.")
            return
        template = self._draft

        def save(path: Path) -> None:
            path = path if path.suffix.lower() == ".json" else path.with_name(path.name + ".json")
            try:
                export_template_file(template, path)
            except OSError as exc:
                log.warning("Şablon dosyası yazılamadı: %s", path, exc_info=True)
                self.shell.error(user_message(exc), "Şablon kaydedilemedi")
            else:
                self.shell.notice(f"Şablon kaydedildi: {path.name}")

        self.shell.choose_target("epub_sablon.json", TEMPLATE_FILES, save, self.shell.settings.last_dir)

    def done(self) -> None:
        if self._errors:
            self.shell.notice("Önce şablondaki hatayı düzelt.")
            return
        self.shell.back()
        self.shell.notice("Şablon bu kitap için kaydedildi.")
