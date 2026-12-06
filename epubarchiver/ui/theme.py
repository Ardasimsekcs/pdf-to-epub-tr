from __future__ import annotations

from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import QApplication

from ..models import LineRole

ROLE_COLORS: dict[LineRole, QColor | None] = {
    LineRole.BODY: None,
    LineRole.HEADER: QColor(140, 140, 140),
    LineRole.FOOTER: QColor(140, 140, 140),
    LineRole.PAGE_NUMBER: QColor(140, 140, 140),
    LineRole.CHAPTER_TITLE: QColor(255, 150, 40),
    LineRole.SCENE_BREAK: QColor(170, 110, 255),
    LineRole.DROPCAP: QColor(40, 200, 220),
    LineRole.ORNAMENT: QColor(90, 90, 90),
}

ROLE_NAMES: dict[LineRole, str] = {
    LineRole.BODY: "Gövde",
    LineRole.CHAPTER_TITLE: "Bölüm başlığı",
    LineRole.HEADER: "Üstbilgi",
    LineRole.FOOTER: "Altbilgi",
    LineRole.PAGE_NUMBER: "Sayfa numarası",
    LineRole.SCENE_BREAK: "Sahne ayracı",
    LineRole.DROPCAP: "Büyük ilk harf",
    LineRole.ORNAMENT: "Süs",
}

LOW_CONF_COLOR = QColor(235, 60, 60)
HIGHLIGHT_COLOR = QColor(255, 220, 40)
ROI_COLOR = QColor(60, 170, 255)
PARA_ON_COLOR = QColor(70, 200, 90)
PARA_OFF_COLOR = QColor(235, 60, 60)


def dark_palette() -> QPalette:
    palette = QPalette()
    window = QColor(45, 45, 48)
    base = QColor(30, 30, 30)
    text = QColor(225, 225, 225)
    disabled = QColor(120, 120, 120)
    accent = QColor(42, 130, 218)
    roles = {
        QPalette.ColorRole.Window: window,
        QPalette.ColorRole.WindowText: text,
        QPalette.ColorRole.Base: base,
        QPalette.ColorRole.AlternateBase: window,
        QPalette.ColorRole.ToolTipBase: QColor(60, 60, 60),
        QPalette.ColorRole.ToolTipText: text,
        QPalette.ColorRole.PlaceholderText: disabled,
        QPalette.ColorRole.Text: text,
        QPalette.ColorRole.Button: window,
        QPalette.ColorRole.ButtonText: text,
        QPalette.ColorRole.BrightText: QColor(255, 80, 80),
        QPalette.ColorRole.Link: accent,
        QPalette.ColorRole.Highlight: accent,
        QPalette.ColorRole.HighlightedText: QColor(255, 255, 255),
    }
    for role, color in roles.items():
        palette.setColor(role, color)
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText, QPalette.ColorRole.WindowText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, disabled)
    return palette


def apply_theme(app: QApplication) -> None:
    app.setStyle("Fusion")
    app.setPalette(dark_palette())
