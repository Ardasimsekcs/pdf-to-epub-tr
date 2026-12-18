from __future__ import annotations

import json
import os
import uuid
from pathlib import Path

from PyQt6.QtCore import QByteArray, QSettings
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QWidget,
)

from ..converter import default_workers
from ..models import DEFAULT_SCENE_BREAK_STYLE, SCENE_BREAK_STYLES
from ..paths import APP_NAME
from .i18n import localize_button_box

SCENE_BREAK_CHOICES: tuple[tuple[str, str], ...] = (
    ("asterisks", "* * * (önerilen)"),
    ("asterism", "⁂ (bazı Kindle'larda görünmeyebilir)"),
    ("space", "Boşluk"),
)

_RECENT_LIMIT = 8
DEFAULT_LOW_CONF = 70.0


class AppSettings:
    """Typed access to the values kept between sessions (Windows registry via QSettings)."""

    def __init__(self, store: QSettings | None = None) -> None:
        self.store = store or QSettings(APP_NAME, APP_NAME)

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

    def last_page(self, pdf_sha256: str) -> int:
        value = self.store.value(f"last_page/{pdf_sha256}", 1)
        try:
            return max(1, int(value))
        except (TypeError, ValueError):
            return 1

    def set_last_page(self, pdf_sha256: str, number: int) -> None:
        self.store.setValue(f"last_page/{pdf_sha256}", number)

    @property
    def geometry(self) -> QByteArray | None:
        value = self.store.value("window/geometry")
        return value if isinstance(value, QByteArray) else None

    @geometry.setter
    def geometry(self, value: QByteArray) -> None:
        self.store.setValue("window/geometry", value)

    @property
    def window_state(self) -> QByteArray | None:
        value = self.store.value("window/state")
        return value if isinstance(value, QByteArray) else None

    @window_state.setter
    def window_state(self, value: QByteArray) -> None:
        self.store.setValue("window/state", value)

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
    def ui_mode(self) -> str:
        value = self._text("ui_mode").strip().lower()
        return value if value in ("simple", "advanced") else "simple"

    @ui_mode.setter
    def ui_mode(self, value: str) -> None:
        self.store.setValue("ui_mode", "advanced" if value == "advanced" else "simple")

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
        return out

    def set_recent_summary(self, path: str, title: str, step: str, pending: str) -> None:
        data = self.recent_summaries()
        norm = str(Path(path))
        data[norm] = {"title": title, "step": step, "pending": pending}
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


class SettingsDialog(QDialog):
    def __init__(self, settings: AppSettings, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.settings = settings
        self.setWindowTitle("Tercihler")
        form = QFormLayout(self)

        self.tesseract = QLineEdit(settings.tesseract_path)
        self.tesseract.setPlaceholderText("Otomatik (paket içi ya da C:\\Program Files\\Tesseract-OCR)")
        browse = QPushButton("Gözat…")
        browse.clicked.connect(self._browse)
        row = QHBoxLayout()
        row.addWidget(self.tesseract, 1)
        row.addWidget(browse)
        form.addRow("Tesseract programı:", row)

        self.workers = QSpinBox()
        self.workers.setRange(1, max(1, os.cpu_count() or 1))
        self.workers.setValue(min(settings.workers, self.workers.maximum()))
        form.addRow("Aynı anda taranan sayfa:", self.workers)

        self.low_conf = QDoubleSpinBox()
        self.low_conf.setRange(0, 100)
        self.low_conf.setDecimals(0)
        self.low_conf.setSuffix(" %")
        self.low_conf.setValue(settings.low_conf)
        form.addRow("Şüpheli kelime güveni (altı):", self.low_conf)

        self.auto_style_scan = QCheckBox("Tarama bitince italik/kalın stil taramasını otomatik başlat")
        self.auto_style_scan.setChecked(settings.auto_style_scan)
        form.addRow("", self.auto_style_scan)

        self.auto_approve_styles = QCheckBox("Yüksek güvenli stil tespitlerini otomatik onayla")
        self.auto_approve_styles.setChecked(settings.auto_approve_styles)
        form.addRow("", self.auto_approve_styles)

        self.scene_break_style = QComboBox()
        for key, label in SCENE_BREAK_CHOICES:
            self.scene_break_style.addItem(label, key)
        idx = self.scene_break_style.findData(settings.scene_break_style)
        if idx >= 0:
            self.scene_break_style.setCurrentIndex(idx)
        form.addRow("Sahne geçişi gösterimi:", self.scene_break_style)

        self.auto_update = QCheckBox("Açılışta yeni sürüm kontrolü yap (günde en fazla bir kez)")
        self.auto_update.setChecked(settings.auto_update_check)
        form.addRow("", self.auto_update)

        self.telemetry_consent = QCheckBox("Anonim hata, çökme ve kelime düzeltme raporu gönderimine izin ver")
        self.telemetry_consent.setChecked(settings.telemetry_consent)
        form.addRow("", self.telemetry_consent)

        buttons = localize_button_box(
            QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def _browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "tesseract.exe seçin", self.tesseract.text(), "Program (*.exe);;Tüm dosyalar (*)")
        if path:
            self.tesseract.setText(str(Path(path)))

    def accept(self) -> None:
        self.settings.tesseract_path = self.tesseract.text().strip()
        self.settings.workers = self.workers.value()
        self.settings.low_conf = self.low_conf.value()
        self.settings.auto_style_scan = self.auto_style_scan.isChecked()
        self.settings.auto_approve_styles = self.auto_approve_styles.isChecked()
        sb_data = self.scene_break_style.currentData()
        if isinstance(sb_data, str):
            self.settings.scene_break_style = sb_data
        self.settings.auto_update_check = self.auto_update.isChecked()
        self.settings.telemetry_consent = self.telemetry_consent.isChecked()
        self.settings.telemetry_consent_asked = True
        super().accept()
