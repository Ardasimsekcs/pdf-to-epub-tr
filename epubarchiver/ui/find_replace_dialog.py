from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class FindReplaceDialog(QDialog):
    """Modeless find/replace dialog; emits signals so MainWindow executes edits via UndoStack."""

    find_next_requested = pyqtSignal()
    find_prev_requested = pyqtSignal()
    replace_requested = pyqtSignal()
    replace_all_requested = pyqtSignal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Bul / Değiştir")
        self.setModal(False)
        self.setWindowFlag(Qt.WindowType.Tool, False)
        self.setMinimumWidth(440)

        self.find_edit = QLineEdit()
        self.find_edit.setPlaceholderText("Aranacak metin…")
        self.find_edit.setClearButtonEnabled(True)
        self.replace_edit = QLineEdit()
        self.replace_edit.setPlaceholderText("Yeni metin…")
        self.replace_edit.setClearButtonEnabled(True)

        self.case_check = QCheckBox("Büyük/küçük harf duyarlı")
        self.case_check.setChecked(False)
        self.whole_word_check = QCheckBox("Tam kelime")
        self.whole_word_check.setChecked(False)

        self.btn_next = QPushButton("Sonrakini Bul")
        self.btn_prev = QPushButton("Öncekini Bul")
        self.btn_replace = QPushButton("Değiştir")
        self.btn_replace_all = QPushButton("Tümünü Değiştir")
        for button in (self.btn_next, self.btn_prev, self.btn_replace, self.btn_replace_all):
            button.setAutoDefault(False)

        self.status_label = QLabel("")
        self.status_label.setWordWrap(True)

        form = QFormLayout()
        form.addRow("Ara:", self.find_edit)
        form.addRow("Değiştir:", self.replace_edit)

        options = QHBoxLayout()
        options.addWidget(self.case_check)
        options.addWidget(self.whole_word_check)
        options.addStretch(1)

        find_buttons = QHBoxLayout()
        find_buttons.addWidget(self.btn_prev)
        find_buttons.addWidget(self.btn_next)

        replace_buttons = QHBoxLayout()
        replace_buttons.addWidget(self.btn_replace)
        replace_buttons.addWidget(self.btn_replace_all)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addLayout(options)
        layout.addLayout(find_buttons)
        layout.addLayout(replace_buttons)
        layout.addWidget(self.status_label)

        self.btn_next.clicked.connect(self.find_next_requested.emit)
        self.btn_prev.clicked.connect(self.find_prev_requested.emit)
        self.btn_replace.clicked.connect(self.replace_requested.emit)
        self.btn_replace_all.clicked.connect(self.replace_all_requested.emit)
        self.find_edit.returnPressed.connect(self.find_next_requested.emit)
        self.replace_edit.returnPressed.connect(self.replace_requested.emit)

    def query(self) -> str:
        return self.find_edit.text()

    def replacement(self) -> str:
        return self.replace_edit.text()

    def case_sensitive(self) -> bool:
        return self.case_check.isChecked()

    def whole_word(self) -> bool:
        return self.whole_word_check.isChecked()

    def set_status(self, text: str) -> None:
        self.status_label.setText(text)

    def set_editing_enabled(self, enabled: bool) -> None:
        self.btn_replace.setEnabled(enabled)
        self.btn_replace_all.setEnabled(enabled)
        self.btn_next.setEnabled(enabled)
        self.btn_prev.setEnabled(enabled)

    def focus_find(self) -> None:
        self.find_edit.setFocus()
        self.find_edit.selectAll()

    def focus_replace(self) -> None:
        if not self.find_edit.text():
            self.focus_find()
        else:
            self.replace_edit.setFocus()
            self.replace_edit.selectAll()


__all__ = ["FindReplaceDialog"]
