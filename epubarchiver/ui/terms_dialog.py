from __future__ import annotations

import re

from PyQt6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..ocr.postprocess import TermEntry, TermSet
from ..turkish import tr_casefold

_SEPARATORS = re.compile(r"[\n,;|]+")
_RIGHT, _WRONG = 0, 1
_INTRO = (
    "OCR'ın sürekli yanlış okuduğu adları ve terimleri buraya yazın. Kaydedince kitaptaki tüm taranmış "
    "sayfalara hemen uygulanır, yeniden tarama gerekmez. Ekli hâller kendiliğinden düzelir "
    "(Rogue → Roque ise Rogue’un → Roque’un). Sayfada bir kelimeye sağ tıklayıp “Sözlüğe ekle” de diyebilirsiniz."
)


def parse_wrongs(text: str) -> list[str]:
    return [part.strip() for part in _SEPARATORS.split(text or "") if part.strip()]


class TermsDialog(QDialog):
    """Edits a copy of the term dictionary; ``terms()`` returns the result."""

    def __init__(self, terms: TermSet, parent: QWidget | None = None, wrong: str | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Terim Sözlüğü")
        self.resize(720, 520)
        intro = QLabel(_INTRO)
        intro.setWordWrap(True)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Ara…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["Doğru yazım", "Yanlış okunuşlar (virgülle ayırın)"])
        self.table.horizontalHeader().setSectionResizeMode(_RIGHT, QHeaderView.ResizeMode.Interactive)
        self.table.horizontalHeader().setSectionResizeMode(_WRONG, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(_RIGHT, 200)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSortingEnabled(False)
        for entry in terms.entries:
            self._append(entry.right, ", ".join(entry.wrongs))
        add_button = QPushButton("Yeni Terim")
        add_button.clicked.connect(lambda: self.add_row())
        remove_button = QPushButton("Seçiliyi Sil")
        remove_button.clicked.connect(self.remove_selected)
        self.fuzzy = QCheckBox("Benzer okunuşları da düzelt (Ouinn, Guinn, Çuinn → Quinn)")
        self.fuzzy.setChecked(terms.fuzzy)
        self.fuzzy.setToolTip(
            "Büyük harfle başlayan bir kelime, sözlükteki bir doğru yazımdan yalnız OCR'ın karıştırdığı harflerle "
            "(q/g/o/0, c/ç, m/n, i/l/1…) ayrılıyorsa o da düzeltilir."
        )
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Kaydet ve Uygula")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Vazgeç")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        row = QHBoxLayout()
        row.addWidget(self.search, 1)
        row.addWidget(add_button)
        row.addWidget(remove_button)
        layout = QVBoxLayout(self)
        layout.addWidget(intro)
        layout.addLayout(row)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.fuzzy)
        layout.addWidget(buttons)
        if wrong:
            self.add_row(wrong=wrong)

    def _append(self, right: str, wrongs: str) -> int:
        index = self.table.rowCount()
        self.table.insertRow(index)
        self.table.setItem(index, _RIGHT, QTableWidgetItem(right))
        self.table.setItem(index, _WRONG, QTableWidgetItem(wrongs))
        return index

    def add_row(self, right: str = "", wrong: str = "") -> None:
        """Add a row (or extend the row whose correct spelling is ``right``) and start
        editing the cell the user still has to fill."""
        self.search.clear()
        index = self._append(right, wrong)
        column = _WRONG if right and not wrong else _RIGHT
        self.table.scrollToItem(self.table.item(index, column))
        self.table.setCurrentCell(index, column)
        self.table.editItem(self.table.item(index, column))

    def remove_selected(self) -> None:
        for index in sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True):
            self.table.removeRow(index)

    def _filter(self, text: str) -> None:
        needle = tr_casefold(text.strip())
        for index in range(self.table.rowCount()):
            cells = " ".join(self._cell(index, c) for c in (_RIGHT, _WRONG))
            self.table.setRowHidden(index, bool(needle) and needle not in tr_casefold(cells))

    def _cell(self, index: int, column: int) -> str:
        item = self.table.item(index, column)
        return item.text() if item is not None else ""

    def terms(self) -> TermSet:
        result = TermSet(fuzzy=self.fuzzy.isChecked())
        for index in range(self.table.rowCount()):
            right = self._cell(index, _RIGHT).strip()
            if right:
                result.entries.append(TermEntry(right, parse_wrongs(self._cell(index, _WRONG))))
        result.clean()
        return result

    def problems(self) -> list[str]:
        problems: list[str] = []
        for index in range(self.table.rowCount()):
            right = self._cell(index, _RIGHT).strip()
            wrongs = parse_wrongs(self._cell(index, _WRONG))
            if not right and wrongs:
                problems.append(f"“{', '.join(wrongs)}” için doğru yazım boş.")
            for wrong in wrongs:
                if len(wrong.split()) > 1:
                    problems.append(f"“{wrong}”: yanlış okunuş tek kelime olmalı.")
        return problems

    def accept(self) -> None:
        problems = self.problems()
        if problems:
            QMessageBox.warning(self, "Terim sözlüğü", "\n".join(problems[:8]))
            return
        super().accept()

