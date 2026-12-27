"""Starts the old PyQt6 window."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QTimer
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QApplication

from ..paths import APP_NAME, resource_path
from ..watchdog import HangWatchdog
from .i18n import install_turkish_translations
from .main_window import MainWindow, open_path
from .settings import AppSettings
from .theme import apply_theme


def run_old_ui(files: list[str]) -> int:
    app = QApplication([APP_NAME, *files])
    install_turkish_translations(app)
    app.setWindowIcon(QIcon(str(resource_path("icon", "icon.ico"))))
    watchdog = HangWatchdog()
    heartbeat = QTimer(app)
    heartbeat.timeout.connect(watchdog.beat)
    heartbeat.start(1000)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(APP_NAME)
    apply_theme(app)
    settings = AppSettings()
    settings.apply_tesseract_path()
    window = MainWindow(settings)
    window.show()
    if files:
        QTimer.singleShot(0, lambda: open_path(window, Path(files[0])))
    else:
        QTimer.singleShot(0, window.restore_last)
    QTimer.singleShot(1500, window.run_startup_telemetry)
    QTimer.singleShot(2500, window.schedule_update_check)
    code = app.exec()
    heartbeat.stop()
    watchdog.stop()
    return code
