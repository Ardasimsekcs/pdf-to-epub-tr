"""EPUBArchiver arayüzü: PDF'i sayfa sayfa gösterir, tarar ve EPUB'a aktarır.

Çalıştırma:  python EPUBArchiverApp.py [kitap.pdf | kitap.epubproje.json]
"""
from __future__ import annotations

import ctypes
import logging
import sys
import traceback
from pathlib import Path
from types import TracebackType

from epubarchiver.log import setup_logging
from epubarchiver.ocr.postprocess import migrate_user_terms
from epubarchiver.paths import APP_NAME, log_dir, user_terms_path
from epubarchiver.settings import AppSettings
from epubarchiver.watchdog import disable_crash_log, enable_crash_log
from epubarchiver.web.app import run

__all__ = ["main"]

log = logging.getLogger("EPUBArchiverApp")

APP_USER_MODEL_ID = "Ardasimsekcs.EPUBArchiver"
_MB_ERROR_FOREGROUND = 0x10 | 0x10000


def _set_app_user_model_id() -> None:
    """Windows görev çubuğunun python.exe yerine uygulamanın kendi simgesini göstermesi için."""
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except (AttributeError, OSError):
        log.warning("AppUserModelID ayarlanamadı", exc_info=True)


def _excepthook(kind: type[BaseException], value: BaseException, tb: TracebackType | None) -> None:
    log.critical("Beklenmeyen hata:\n%s", "".join(traceback.format_exception(kind, value, tb)))
    text = f"Beklenmeyen bir hata oluştu:\n{value}\n\nAyrıntılar günlük dosyasına yazıldı:\n{log_dir()}"
    ctypes.windll.user32.MessageBoxW(None, text, APP_NAME, _MB_ERROR_FOREGROUND)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv if argv is None else argv
    setup_logging()
    crash_log = enable_crash_log(log_dir())
    sys.excepthook = _excepthook
    log.info("Uygulama başladı")
    _set_app_user_model_id()
    migrate_user_terms(user_terms_path())
    code = run(AppSettings(), Path(argv[1]) if len(argv) > 1 else None)
    log.info("Uygulama kapandı (%d)", code)
    disable_crash_log(crash_log)
    return code


if __name__ == "__main__":
    sys.exit(main())
