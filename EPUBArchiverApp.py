"""EPUBArchiver arayüzü: PDF'i sayfa sayfa gösterir, tarar ve EPUB'a aktarır.

Çalıştırma:  python EPUBArchiverApp.py [--yeni-arayuz] [kitap.pdf | kitap.epubproje.json]
"""
from __future__ import annotations

import logging
import sys
import traceback
from pathlib import Path
from types import TracebackType

from PyQt6.QtCore import QTimer
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QApplication, QMessageBox

from epubarchiver.log import setup_logging
from epubarchiver.ocr.postprocess import migrate_user_terms
from epubarchiver.paths import APP_NAME, log_dir, resource_path, user_terms_path
from epubarchiver.ui.i18n import install_turkish_translations
from epubarchiver.ui.main_window import MainWindow, open_path
from epubarchiver.ui.page_view import PageView
from epubarchiver.ui.settings import AppSettings
from epubarchiver.ui.theme import apply_theme
from epubarchiver.watchdog import HangWatchdog, disable_crash_log, enable_crash_log
from epubarchiver.jobs import BulkWorker

__all__ = ["BulkWorker", "MainWindow", "PageView", "main"]

log = logging.getLogger("EPUBArchiverApp")

APP_USER_MODEL_ID = "Ardasimsekcs.EPUBArchiver"
NEW_UI_OPTION = "--yeni-arayuz"


def _set_app_user_model_id() -> None:
    """Windows görev çubuğunun python.exe yerine uygulamanın kendi simgesini göstermesi için."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except (AttributeError, OSError):
        log.warning("AppUserModelID ayarlanamadı", exc_info=True)


def _app_icon() -> QIcon:
    icon_file = resource_path("icon", "icon.ico")
    return QIcon(str(icon_file)) if icon_file.is_file() else QIcon()


def _excepthook(kind: type[BaseException], value: BaseException, tb: TracebackType | None) -> None:
    log.critical("Beklenmeyen hata:\n%s", "".join(traceback.format_exception(kind, value, tb)))
    app = QApplication.instance()
    if app is not None:
        QMessageBox.critical(
            None,
            APP_NAME,
            f"Beklenmeyen bir hata oluştu:\n{value}\n\nAyrıntılar günlük dosyasına yazıldı (Yardım › Günlük Klasörünü Aç).",
        )


def _run_new_ui(files: list[str]) -> int:
    from epubarchiver.settings import AppSettings as Settings
    from epubarchiver.web.app import run

    return run(Settings(), Path(files[0]) if files else None)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv if argv is None else argv
    setup_logging()
    crash_log = enable_crash_log(log_dir())
    sys.excepthook = _excepthook
    log.info("Uygulama başladı")
    _set_app_user_model_id()
    migrate_user_terms(user_terms_path())
    if NEW_UI_OPTION in argv:
        code = _run_new_ui([a for a in argv[1:] if a != NEW_UI_OPTION])
        log.info("Uygulama kapandı (%d)", code)
        disable_crash_log(crash_log)
        return code
    app = QApplication(argv)
    install_turkish_translations(app)
    app.setWindowIcon(_app_icon())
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
    target = Path(argv[1]) if len(argv) > 1 else None
    if target is not None:
        QTimer.singleShot(0, lambda: open_path(window, target))
    else:
        QTimer.singleShot(0, window.restore_last)
    QTimer.singleShot(1500, window.run_startup_telemetry)
    QTimer.singleShot(2500, window.schedule_update_check)
    code = app.exec()
    heartbeat.stop()
    watchdog.stop()
    log.info("Uygulama kapandı (%d)", code)
    disable_crash_log(crash_log)
    return code


if __name__ == "__main__":
    sys.exit(main())
