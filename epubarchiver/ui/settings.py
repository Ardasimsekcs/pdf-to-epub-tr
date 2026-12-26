from __future__ import annotations

import os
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

from .. import settings
from ..paths import APP_NAME
from .i18n import localize_button_box

SCENE_BREAK_CHOICES: tuple[tuple[str, str], ...] = (
    ("asterisks", "* * * (önerilen)"),
    ("asterism", "⁂ (bazı Kindle'larda görünmeyebilir)"),
    ("space", "Boşluk"),
)


class AppSettings(settings.AppSettings):
    """Adds the old window's Qt layout, which only ``QSettings`` can read."""

    def __init__(self, store: QSettings | None = None) -> None:
        super().__init__(store)
        self._layout = store or QSettings(APP_NAME, APP_NAME)

    @property
    def geometry(self) -> QByteArray | None:
        value = self._layout.value("window/geometry")
        return value if isinstance(value, QByteArray) else None

    @geometry.setter
    def geometry(self, value: QByteArray) -> None:
        self._layout.setValue("window/geometry", value)

    @property
    def window_state(self) -> QByteArray | None:
        value = self._layout.value("window/state")
        return value if isinstance(value, QByteArray) else None

    @window_state.setter
    def window_state(self, value: QByteArray) -> None:
        self._layout.setValue("window/state", value)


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
