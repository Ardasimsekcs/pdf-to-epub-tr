from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from epubarchiver.models import BBox, Line, Page, Word  # noqa: E402
from epubarchiver.turkish import WordList  # noqa: E402

MODAL_AUTO_CLOSE_MS = 2_000


@pytest.fixture(autouse=True)
def _isolated_app_data(monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory) -> None:
    """Tests must never write into the real corrections log, term dictionary or cache of the user."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path_factory.mktemp("appdata")))


@pytest.fixture(autouse=True)
def _real_settings_are_out_of_reach(monkeypatch: pytest.MonkeyPatch) -> None:
    """A test that forgets to pass its own store must fail, not open the user's settings."""
    from epubarchiver.settings import REGISTRY_PATH, RegistryStore

    original = RegistryStore.__init__

    def guarded(self: RegistryStore, path: str = REGISTRY_PATH) -> None:
        assert path != REGISTRY_PATH, "test, kullanıcının gerçek ayarlarını açmaya çalıştı"
        original(self, path)

    monkeypatch.setattr(RegistryStore, "__init__", guarded)


@pytest.fixture(autouse=True)
def _auto_close_unexpected_qt_modals(monkeypatch: pytest.MonkeyPatch) -> None:
    """Prevent any unmocked Qt modal dialog from hanging the test suite indefinitely.

    Schedules a short ``QTimer`` before real ``QDialog.exec`` / ``QMessageBox.exec`` calls;
    if a test explicitly monkeypatches ``exec`` or closes its dialog within 2 seconds, this
    guard stays completely out of the way.
    """
    try:
        from PyQt6.QtCore import QTimer
        from PyQt6.QtWidgets import QDialog, QMessageBox
    except ImportError:
        return

    orig_dialog_exec = QDialog.exec
    orig_msgbox_exec = QMessageBox.exec

    def _safe_dialog_exec(self: QDialog) -> int:
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(self.reject)
        timer.start(MODAL_AUTO_CLOSE_MS)
        try:
            return orig_dialog_exec(self)
        finally:
            timer.stop()

    def _safe_msgbox_exec(self: QMessageBox) -> int:
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(self.reject)
        timer.start(MODAL_AUTO_CLOSE_MS)
        try:
            return orig_msgbox_exec(self)
        finally:
            timer.stop()

    def _make_static_msgbox(icon: QMessageBox.Icon):
        def _static_box(
            parent=None,
            title: str = "",
            text: str = "",
            buttons=QMessageBox.StandardButton.Ok,
            defaultButton=QMessageBox.StandardButton.NoButton,
        ) -> QMessageBox.StandardButton:
            box = QMessageBox(icon, title, text, buttons, parent)
            if defaultButton != QMessageBox.StandardButton.NoButton:
                box.setDefaultButton(defaultButton)
            _safe_msgbox_exec(box)
            return QMessageBox.StandardButton(box.result())

        return _static_box

    monkeypatch.setattr(QDialog, "exec", _safe_dialog_exec)
    monkeypatch.setattr(QMessageBox, "exec", _safe_msgbox_exec)
    monkeypatch.setattr(QMessageBox, "critical", staticmethod(_make_static_msgbox(QMessageBox.Icon.Critical)))
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(_make_static_msgbox(QMessageBox.Icon.Warning)))
    monkeypatch.setattr(QMessageBox, "information", staticmethod(_make_static_msgbox(QMessageBox.Icon.Information)))
    monkeypatch.setattr(QMessageBox, "question", staticmethod(_make_static_msgbox(QMessageBox.Icon.Question)))


@pytest.fixture
def small_wordlist() -> WordList:
    return WordList(
        {
            "için": 1_800_000,
            "simdi": 5_000,
            "şimdi": 480_000,
            "kızıl": 9_000,
            "kizil": 200,
            "gözlerime": 2_000,
            "bir": 6_000_000,
            "adam": 100_000,
            "gelmek": 50_000,
            "ağabeyim": 3_000,
            "çok": 900_000,
            "evet": 500_000,
            "değil": 400_000,
            "dedi": 90_000,
            "kalem": 5_000,
            "kaleme": 400,
            "doğru": 300_000,
            "ve": 2_500_000,
            "modern": 4_000,
            "sen": 1_000_000,
        }
    )


def make_page(texts: list[str], number: int = 1) -> Page:
    lines = []
    y = 100
    for text in texts:
        words = []
        x = 100
        for token in text.split():
            width = 30 * len(token)
            words.append(Word(text=token, bbox=BBox(x, y, x + width, y + 40), conf=95.0))
            x += width + 20
        lines.append(Line.from_words(words))
        y += 60
    page = Page(number=number, pdf_index=number - 1, width=2000, height=3000, lines=lines)
    page.assign_ids()
    return page
