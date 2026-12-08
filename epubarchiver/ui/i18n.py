from __future__ import annotations

import logging
from pathlib import Path

from PyQt6.QtCore import QLibraryInfo, QTranslator
from PyQt6.QtWidgets import QApplication, QDialogButtonBox, QMessageBox

from ..paths import bundle_root

log = logging.getLogger(__name__)

_BUTTON_TEXTS: dict[QDialogButtonBox.StandardButton, str] = {
    QDialogButtonBox.StandardButton.Ok: "Tamam",
    QDialogButtonBox.StandardButton.Cancel: "Vazgeç",
    QDialogButtonBox.StandardButton.Save: "Kaydet",
    QDialogButtonBox.StandardButton.Discard: "Kaydetme",
    QDialogButtonBox.StandardButton.Close: "Kapat",
    QDialogButtonBox.StandardButton.Yes: "Evet",
    QDialogButtonBox.StandardButton.No: "Hayır",
    QDialogButtonBox.StandardButton.Apply: "Uygula",
    QDialogButtonBox.StandardButton.Reset: "Sıfırla",
    QDialogButtonBox.StandardButton.Help: "Yardım",
}

_MSG_BUTTON_TEXTS: dict[QMessageBox.StandardButton, str] = {
    QMessageBox.StandardButton.Ok: "Tamam",
    QMessageBox.StandardButton.Cancel: "Vazgeç",
    QMessageBox.StandardButton.Save: "Kaydet",
    QMessageBox.StandardButton.Discard: "Kaydetme",
    QMessageBox.StandardButton.Close: "Kapat",
    QMessageBox.StandardButton.Yes: "Evet",
    QMessageBox.StandardButton.No: "Hayır",
    QMessageBox.StandardButton.Apply: "Uygula",
    QMessageBox.StandardButton.Reset: "Sıfırla",
    QMessageBox.StandardButton.Help: "Yardım",
}

_FALLBACK_STRINGS: dict[str, str] = {
    "OK": "Tamam",
    "&OK": "&Tamam",
    "Cancel": "Vazgeç",
    "&Cancel": "&Vazgeç",
    "Yes": "Evet",
    "&Yes": "&Evet",
    "No": "Hayır",
    "&No": "&Hayır",
    "Save": "Kaydet",
    "&Save": "&Kaydet",
    "Discard": "Kaydetme",
    "Don't Save": "Kaydetme",
    "Close": "Kapat",
    "&Close": "&Kapat",
    "Apply": "Uygula",
    "Reset": "Sıfırla",
    "Help": "Yardım",
    "Show Details...": "Ayrıntıları Göster…",
    "Hide Details...": "Ayrıntıları Gizle…",
}


class TurkishFallbackTranslator(QTranslator):
    """Guarantees Turkish standard Qt button labels even if ``qtbase_tr.qm`` is missing."""

    def translate(
        self,
        context: str | None,
        sourceText: str | None,
        disambiguation: str | None = None,
        n: int = -1,
    ) -> str:
        if sourceText is None:
            return ""
        return _FALLBACK_STRINGS.get(sourceText, "")


def localize_button_box(box: QDialogButtonBox) -> QDialogButtonBox:
    """Explicitly assign Turkish labels to every standard button in a ``QDialogButtonBox``."""
    for std, label in _BUTTON_TEXTS.items():
        btn = box.button(std)
        if btn is not None:
            btn.setText(label)
    return box


def localize_message_box(box: QMessageBox) -> QMessageBox:
    """Explicitly assign Turkish labels to every standard button in a ``QMessageBox``."""
    for std, label in _MSG_BUTTON_TEXTS.items():
        btn = box.button(std)
        if btn is not None:
            btn.setText(label)
    return box


def _translation_dirs() -> list[Path]:
    dirs: list[Path] = []
    qt_dir = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    if qt_dir:
        dirs.append(Path(qt_dir))
    dirs.append(bundle_root() / "PyQt6" / "Qt6" / "translations")
    seen: list[Path] = []
    for d in dirs:
        if d.is_dir() and d not in seen:
            seen.append(d)
    return seen


def install_turkish_translations(app: QApplication) -> list[str]:
    """Load Qt's Turkish ``.qm`` catalogs and install a built-in fallback translator.

    Returns the list of loaded catalog names (e.g. ``["qtbase_tr", "qt_tr", "fallback"]``).
    """
    translators: list[QTranslator] = []
    loaded: list[str] = []

    fallback = TurkishFallbackTranslator(app)
    if app.installTranslator(fallback):
        translators.append(fallback)
        loaded.append("fallback")

    search_dirs = _translation_dirs()
    for catalog in ("qtbase_tr", "qt_tr"):
        for directory in search_dirs:
            translator = QTranslator(app)
            if translator.load(catalog, str(directory)):
                app.installTranslator(translator)
                translators.append(translator)
                loaded.append(catalog)
                log.info("Qt çeviri dosyası yüklendi: %s (%s)", catalog, directory)
                break

    setattr(app, "_tr_translators", translators)
    return loaded
