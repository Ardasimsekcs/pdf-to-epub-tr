"""The "Ayarlar" screen. Nothing is stored before "Kaydet"; the page shows a new colour at once.

Everything runs in the loop's thread."""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..models import SCENE_BREAK_STYLES
from ..settings import COLOURS, THEMES

if TYPE_CHECKING:
    from .book import BookShell

ACTIONS = frozenset("save browse edit_template".split())
"""What the page may call."""
_PLAIN = (
    "colour theme scene_break_style auto_update_check telemetry_consent auto_style_scan auto_approve_styles "
    "tesseract_path workers".split()
)
"""Settings that go to the page and back as they are."""


class SettingsScreen:
    actions = ACTIONS

    def __init__(self, shell: BookShell) -> None:
        self.shell = shell
        self._values: dict[str, Any] = {}
        self._kept = False
        """The fields were left only to come back to them."""
        self._fields = 0
        """Goes up when the fields are to be filled anew."""
        self._cpus = max(1, os.cpu_count() or 1)

    def open(self) -> None:
        if not self._kept:
            stored = self.shell.settings
            self._values = {name: getattr(stored, name) for name in _PLAIN}
            self._values |= {"low_conf": round(stored.low_conf), "workers": min(stored.workers, self._cpus)}
        self._kept = False
        self._fields += 1
        self.shell.refresh()

    def state(self) -> dict[str, object]:
        return {"title": "Ayarlar", "info": "", "fields": [self._fields, self._values], "cpus": self._cpus}

    def _problem(self, values: dict[str, Any]) -> str:
        if values["colour"] not in COLOURS or values["theme"] not in THEMES or values["scene_break_style"] not in SCENE_BREAK_STYLES:
            return "Ayarlar okunamadı."
        for name, label, lowest, highest in (
            ("workers", "Aynı anda taranan sayfa", 1, self._cpus),
            ("low_conf", "Şüpheli kelime güveni", 0, 100),
        ):
            if not isinstance(values[name], int) or not lowest <= values[name] <= highest:
                return f"{label} {lowest} ile {highest} arasında bir sayı olmalı."
        if values["tesseract_path"] and not Path(values["tesseract_path"]).is_file():
            return "Tesseract programı bu yolda yok. Boş bırakırsan program kendisi bulur."
        return ""

    def save(self, values: dict[str, Any]) -> None:
        values = values | {"tesseract_path": values["tesseract_path"].strip().strip('"')}
        problem = self._problem(values)
        if problem:
            self.shell.notice(problem)
            return
        stored = self.shell.settings
        for name in _PLAIN:
            setattr(stored, name, values[name])
        stored.telemetry_consent_asked = True
        if values["low_conf"] != stored.low_conf:
            stored.low_conf = values["low_conf"]
            if self.shell.check is not None:
                self.shell.check.session.low_conf = stored.low_conf
                self.shell.check.reload()
        self.shell.back()
        self.shell.notice("Ayarlar kaydedildi.")

    def browse(self, values: dict[str, Any]) -> None:
        self._values = values

        def chosen(path: Path) -> None:
            if self.shell.screen == "settings":
                self._values = self._values | {"tesseract_path": str(path)}
                self._fields += 1
                self.shell.refresh()

        self.shell.choose_file("Program (*.exe)", chosen, str(Path(values["tesseract_path"] or "yok").parent))

    def edit_template(self, values: dict[str, Any]) -> None:
        self._values, self._kept = values, True
        self.shell.go("template")
