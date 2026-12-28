"""Values kept between sessions. They stay where 0.6 and older wrote them through ``QSettings``
(``HKCU\\Software\\EPUBArchiver\\EPUBArchiver``) and in the same form, so both can read them."""

from __future__ import annotations

import json
import logging
import os
import uuid
import winreg
from pathlib import Path
from typing import Any, Protocol

from .converter import default_workers
from .models import DEFAULT_SCENE_BREAK_STYLE, SCENE_BREAK_STYLES
from .paths import APP_NAME

log = logging.getLogger(__name__)

REGISTRY_PATH = rf"Software\{APP_NAME}\{APP_NAME}"
_RECENT_LIMIT = 8
DEFAULT_LOW_CONF = 70.0
COLOURS = ("gece", "murdum", "grafit")
THEMES = ("windows", "acik", "koyu")
DEFAULT_WINDOW = (1180, 820, False)


class SettingsStore(Protocol):
    """The two ``QSettings`` calls in use; tests pass a plain dictionary."""

    def value(self, key: str, default: Any = None) -> Any: ...

    def setValue(self, key: str, value: Any) -> None: ...  # noqa: N802


def _to_text(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = str(value)
    return "@" + text if text.startswith("@") else text  # QSettings marks its own types with "@"


def _from_text(text: str) -> str:
    return text[1:] if text.startswith("@@") else text


class RegistryStore:
    """Reads and writes registry values the way ``QSettings`` does."""

    def __init__(self, path: str = REGISTRY_PATH) -> None:
        self._path = path

    def _split(self, key: str) -> tuple[str, str]:
        group, _, name = key.replace("/", "\\").rpartition("\\")
        return (f"{self._path}\\{group}" if group else self._path), name

    def value(self, key: str, default: Any = None) -> Any:
        path, name = self._split(key)
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as handle:
                value, _kind = winreg.QueryValueEx(handle, name)
        except FileNotFoundError:
            return default
        except OSError:
            log.warning("Ayar okunamadı: %s", key, exc_info=True)
            return default
        if isinstance(value, str):
            return _from_text(value)
        if isinstance(value, list):
            return [_from_text(item) for item in value]
        return value

    def setValue(self, key: str, value: Any) -> None:  # noqa: N802
        path, name = self._split(key)
        data: Any
        if isinstance(value, list):
            kind, data = winreg.REG_MULTI_SZ, [_to_text(item) for item in value]
        elif isinstance(value, int) and not isinstance(value, bool):
            kind, data = winreg.REG_DWORD, value
        else:
            kind, data = winreg.REG_SZ, _to_text(value)
        try:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, path) as handle:
                winreg.SetValueEx(handle, name, 0, kind, data)
        except OSError:
            log.warning("Ayar yazılamadı: %s", key, exc_info=True)


class AppSettings:
    """Typed access to the values kept between sessions."""

    def __init__(self, store: SettingsStore | None = None) -> None:
        self.store: SettingsStore = RegistryStore() if store is None else store

    def _text(self, key: str) -> str:
        value = self.store.value(key, "")
        return value if isinstance(value, str) else ""

    @property
    def last_project(self) -> str:
        return self._text("last_project")

    @last_project.setter
    def last_project(self, value: str) -> None:
        self.store.setValue("last_project", value)

    @property
    def last_dir(self) -> str:
        return self._text("last_dir")

    @last_dir.setter
    def last_dir(self, value: str) -> None:
        self.store.setValue("last_dir", value)

    @property
    def recent_projects(self) -> list[str]:
        value = self.store.value("recent_projects", [])
        if isinstance(value, str):
            return [value] if value else []
        return [v for v in value or [] if isinstance(v, str) and v]

    def add_recent(self, path: str) -> None:
        items = [p for p in self.recent_projects if Path(p) != Path(path)]
        self.store.setValue("recent_projects", [path, *items][:_RECENT_LIMIT])

    def remove_recent(self, path: str) -> bool:
        target = Path(path)
        items = self.recent_projects
        kept = [p for p in items if Path(p) != target]
        removed = len(kept) != len(items)
        if removed:
            self.store.setValue("recent_projects", kept)
        summaries = self.recent_summaries()
        kept_summaries = {k: v for k, v in summaries.items() if Path(k) != target}
        if len(kept_summaries) != len(summaries):
            self.store.setValue("recent_summaries", json.dumps(kept_summaries, ensure_ascii=False))
            removed = True
        if self.last_project and Path(self.last_project) == target:
            self.last_project = ""
        return removed

    def last_page(self, pdf_sha256: str) -> int:
        value = self.store.value(f"last_page/{pdf_sha256}", 1)
        try:
            return max(1, int(value))
        except (TypeError, ValueError):
            return 1

    def set_last_page(self, pdf_sha256: str, number: int) -> None:
        self.store.setValue(f"last_page/{pdf_sha256}", number)

    @property
    def tesseract_path(self) -> str:
        return self._text("tesseract_path")

    @tesseract_path.setter
    def tesseract_path(self, value: str) -> None:
        self.store.setValue("tesseract_path", value)
        self.apply_tesseract_path()

    def apply_tesseract_path(self) -> None:
        """The OCR engine finds Tesseract through ``TESSERACT_CMD``; the UI only sets it."""
        path = self.tesseract_path
        if path:
            os.environ["TESSERACT_CMD"] = path
        else:
            os.environ.pop("TESSERACT_CMD", None)

    @property
    def workers(self) -> int:
        try:
            return max(1, int(self.store.value("workers", default_workers())))
        except (TypeError, ValueError):
            return default_workers()

    @workers.setter
    def workers(self, value: int) -> None:
        self.store.setValue("workers", int(value))

    @property
    def low_conf(self) -> float:
        try:
            return float(self.store.value("low_conf", DEFAULT_LOW_CONF))
        except (TypeError, ValueError):
            return DEFAULT_LOW_CONF

    @low_conf.setter
    def low_conf(self, value: float) -> None:
        self.store.setValue("low_conf", float(value))

    @property
    def auto_update_check(self) -> bool:
        value = self.store.value("auto_update_check", True)
        if isinstance(value, str):
            return value.strip().lower() not in ("false", "0", "no")
        return bool(value)

    @auto_update_check.setter
    def auto_update_check(self, value: bool) -> None:
        self.store.setValue("auto_update_check", bool(value))

    @property
    def auto_style_scan(self) -> bool:
        value = self.store.value("auto_style_scan", True)
        if isinstance(value, str):
            return value.strip().lower() not in ("false", "0", "no")
        return bool(value)

    @auto_style_scan.setter
    def auto_style_scan(self, value: bool) -> None:
        self.store.setValue("auto_style_scan", bool(value))

    @property
    def auto_approve_styles(self) -> bool:
        value = self.store.value("auto_approve_styles", True)
        if isinstance(value, str):
            return value.strip().lower() not in ("false", "0", "no")
        return bool(value)

    @auto_approve_styles.setter
    def auto_approve_styles(self, value: bool) -> None:
        self.store.setValue("auto_approve_styles", bool(value))

    @property
    def scene_break_style(self) -> str:
        value = self._text("scene_break_style").strip()
        return value if value in SCENE_BREAK_STYLES else DEFAULT_SCENE_BREAK_STYLE

    @scene_break_style.setter
    def scene_break_style(self, value: str) -> None:
        self.store.setValue("scene_break_style", value if value in SCENE_BREAK_STYLES else DEFAULT_SCENE_BREAK_STYLE)

    @property
    def default_epub_template(self) -> dict[str, str]:
        raw = self._text("default_epub_template")
        if not raw:
            return {}
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return {}
        return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}

    @default_epub_template.setter
    def default_epub_template(self, value: dict[str, str]) -> None:
        if not value:
            self.store.setValue("default_epub_template", "")
        else:
            self.store.setValue("default_epub_template", json.dumps(value, ensure_ascii=False))

    @property
    def welcome_shown(self) -> bool:
        value = self.store.value("welcome_shown", False)
        if isinstance(value, str):
            return value.strip().lower() in ("true", "1", "yes")
        return bool(value)

    @welcome_shown.setter
    def welcome_shown(self, value: bool) -> None:
        self.store.setValue("welcome_shown", bool(value))

    @property
    def last_update_check(self) -> str:
        return self._text("last_update_check")

    @last_update_check.setter
    def last_update_check(self, value: str) -> None:
        self.store.setValue("last_update_check", value)

    @property
    def install_id(self) -> str:
        current = self._text("telemetry/install_id").strip()
        if not current:
            current = uuid.uuid4().hex
            self.store.setValue("telemetry/install_id", current)
        return current

    @property
    def telemetry_consent_asked(self) -> bool:
        value = self.store.value("telemetry/consent_asked", False)
        if isinstance(value, str):
            return value.strip().lower() in ("true", "1", "yes")
        return bool(value)

    @telemetry_consent_asked.setter
    def telemetry_consent_asked(self, value: bool) -> None:
        self.store.setValue("telemetry/consent_asked", bool(value))

    @property
    def telemetry_consent(self) -> bool:
        value = self.store.value("telemetry/consent", False)
        if isinstance(value, str):
            return value.strip().lower() in ("true", "1", "yes")
        return bool(value)

    @telemetry_consent.setter
    def telemetry_consent(self, value: bool) -> None:
        self.store.setValue("telemetry/consent", bool(value))

    @property
    def last_crash_sig(self) -> str:
        return self._text("telemetry/last_crash_sig")

    @last_crash_sig.setter
    def last_crash_sig(self, value: str) -> None:
        self.store.setValue("telemetry/last_crash_sig", value)

    @property
    def notified_broken_versions(self) -> list[str]:
        value = self.store.value("updates/notified_broken_versions", [])
        if isinstance(value, str):
            return [value] if value else []
        return [v for v in value or [] if isinstance(v, str) and v]

    def add_notified_broken_version(self, version: str) -> None:
        cleaned = version.strip()
        if not cleaned:
            return
        items = self.notified_broken_versions
        if cleaned not in items:
            items.append(cleaned)
            self.store.setValue("updates/notified_broken_versions", items)

    @property
    def last_corrections_sent(self) -> str:
        return self._text("telemetry/last_corrections_sent")

    @last_corrections_sent.setter
    def last_corrections_sent(self, value: str) -> None:
        self.store.setValue("telemetry/last_corrections_sent", value)

    @property
    def colour(self) -> str:
        value = self._text("colour")
        return value if value in COLOURS else COLOURS[0]

    @colour.setter
    def colour(self, value: str) -> None:
        self.store.setValue("colour", value)

    @property
    def theme(self) -> str:
        value = self._text("theme")
        return value if value in THEMES else THEMES[0]

    @theme.setter
    def theme(self, value: str) -> None:
        self.store.setValue("theme", value)

    @property
    def window(self) -> tuple[int, int, bool]:
        """Width, height and whether it fills the screen, of the web interface."""
        try:
            width, height, maximized = map(int, self._text("window/size").split(","))
        except ValueError:
            return DEFAULT_WINDOW
        return width, height, bool(maximized)

    @window.setter
    def window(self, value: tuple[int, int, bool]) -> None:
        self.store.setValue("window/size", ",".join(str(int(v)) for v in value))

    def recent_summaries(self) -> dict[str, dict[str, str]]:
        raw = self._text("recent_summaries")
        if not raw:
            return {}
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return {}
        if not isinstance(data, dict):
            return {}
        out: dict[str, dict[str, str]] = {}
        for k, v in data.items():
            if isinstance(k, str) and isinstance(v, dict):
                out[k] = {
                    "title": str(v.get("title", "")),
                    "step": str(v.get("step", "scan")),
                    "pending": str(v.get("pending", "")),
                }
                if v.get("epub"):
                    out[k]["epub"] = str(v["epub"])
        return out

    def set_recent_summary(self, path: str, title: str, step: str, pending: str, epub: str | None = None) -> None:
        """``epub``: the last EPUB made from the book (``None``: as before)."""
        data = self.recent_summaries()
        norm = str(Path(path))
        if epub is None:
            epub = data.get(norm, {}).get("epub", "")
        data[norm] = {"title": title, "step": step, "pending": pending} | ({"epub": epub} if epub else {})
        # Keep only entries still in recent_projects (plus current)
        keep = {str(Path(p)) for p in self.recent_projects} | {norm}
        trimmed = {k: v for k, v in data.items() if k in keep}
        self.store.setValue("recent_summaries", json.dumps(trimmed, ensure_ascii=False))

    @property
    def last_corrections_lines(self) -> int:
        try:
            return max(0, int(self.store.value("telemetry/last_corrections_lines", 0)))
        except (TypeError, ValueError):
            return 0

    @last_corrections_lines.setter
    def last_corrections_lines(self, value: int) -> None:
        self.store.setValue("telemetry/last_corrections_lines", max(0, int(value)))
