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
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..ocr.postprocess import TermEntry, TermSet, find_proper_noun_entries, looks_like_proper_noun
from ..turkish import tr_casefold

_SEPARATORS = re.compile(r"[\n,;|]+")
_RIGHT, _WRONG = 0, 1
_INTRO = (
    "OCR'ın sürekli yanlış okuduğu adları ve terimleri buraya yazın. Önce <b>Bu kitap</b> sözlüğü, "
    "ardından <b>Tüm kitaplar</b> sözlüğü uygulanır; çakışmada kitap sözlüğü kazanır. "
    "Kaydedince tüm taranmış sayfalara yeniden tarama gerekmeden uygulanır."
)


def parse_wrongs(text: str) -> list[str]:
    return [part.strip() for part in _SEPARATORS.split(text or "") if part.strip()]


class _TermsTab(QWidget):
    """Single editable term-set tab (used for both 'Bu kitap' and 'Tüm kitaplar')."""

    def __init__(
        self,
        terms: TermSet,
        *,
        move_label: str | None = None,
        on_move: object | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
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
            self.append_row(entry.right, ", ".join(entry.wrongs))

        self.add_button = QPushButton("Yeni Terim")
        self.add_button.clicked.connect(lambda: self.add_row())
        self.remove_button = QPushButton("Seçiliyi Sil")
        self.remove_button.clicked.connect(self.remove_selected)

        row = QHBoxLayout()
        row.addWidget(self.search, 1)
        row.addWidget(self.add_button)
        row.addWidget(self.remove_button)
        self.move_button: QPushButton | None = None
        if move_label and callable(on_move):
            self.move_button = QPushButton(move_label)
            self.move_button.clicked.connect(on_move)
            row.addWidget(self.move_button)

        self.fuzzy = QCheckBox("Benzer okunuşları da düzelt (Ouinn, Guinn, Çuinn → Quinn)")
        self.fuzzy.setChecked(terms.fuzzy)
        self.fuzzy.setToolTip(
            "Büyük harfle başlayan bir kelime, sözlükteki bir doğru yazımdan yalnız OCR'ın karıştırdığı harflerle "
            "(q/g/o/0, c/ç, m/n, i/l/1…) ayrılıyorsa o da düzeltilir."
        )

        layout = QVBoxLayout(self)
        layout.addLayout(row)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.fuzzy)

    def append_row(self, right: str, wrongs: str) -> int:
        index = self.table.rowCount()
        self.table.insertRow(index)
        self.table.setItem(index, _RIGHT, QTableWidgetItem(right))
        self.table.setItem(index, _WRONG, QTableWidgetItem(wrongs))
        return index

    def add_row(self, right: str = "", wrong: str = "") -> int:
        self.search.clear()
        index = self.append_row(right, wrong)
        column = _WRONG if right and not wrong else _RIGHT
        self.table.scrollToItem(self.table.item(index, column))
        self.table.setCurrentCell(index, column)
        self.table.editItem(self.table.item(index, column))
        return index

    def remove_selected(self) -> None:
        for index in sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True):
            self.table.removeRow(index)

    def take_selected_entries(self) -> list[tuple[str, str]]:
        rows = sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True)
        taken: list[tuple[str, str]] = []
        for idx in rows:
            taken.append((self._cell(idx, _RIGHT), self._cell(idx, _WRONG)))
            self.table.removeRow(idx)
        taken.reverse()
        return taken

    def _filter(self, text: str) -> None:
        needle = tr_casefold(text.strip())
        for index in range(self.table.rowCount()):
            cells = " ".join(self._cell(index, c) for c in (_RIGHT, _WRONG))
            self.table.setRowHidden(index, bool(needle) and needle not in tr_casefold(cells))

    def _cell(self, index: int, column: int) -> str:
        item = self.table.item(index, column)
        return item.text() if item is not None else ""

    def to_term_set(self) -> TermSet:
        result = TermSet(fuzzy=self.fuzzy.isChecked())
        for index in range(self.table.rowCount()):
            right = self._cell(index, _RIGHT).strip()
            if right:
                result.add(right, parse_wrongs(self._cell(index, _WRONG)))
        result.clean()
        return result

    def problems(self, prefix: str = "") -> list[str]:
        problems: list[str] = []
        for index in range(self.table.rowCount()):
            right = self._cell(index, _RIGHT).strip()
            wrongs = parse_wrongs(self._cell(index, _WRONG))
            if not right and wrongs:
                problems.append(f"{prefix}“{', '.join(wrongs)}” için doğru yazım boş.")
            for wrong in wrongs:
                if len(wrong.split()) > 1:
                    problems.append(f"{prefix}“{wrong}”: yanlış okunuş tek kelime olmalı.")
        return problems


class TermsDialog(QDialog):
    """Two-layer term dictionary editor: 'Bu kitap' (project) and 'Tüm kitaplar' (global)."""

    def __init__(
        self,
        terms: TermSet,
        parent: QWidget | None = None,
        wrong: str | None = None,
        *,
        book_terms: TermSet | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Terim Sözlüğü")
        self.resize(780, 560)
        self._has_book = book_terms is not None

        intro = QLabel(_INTRO)
        intro.setWordWrap(True)

        self.tabs = QTabWidget()
        self.book_tab: _TermsTab | None = None
        if self._has_book and book_terms is not None:
            self.book_tab = _TermsTab(
                book_terms,
                move_label="Tüm kitaplara taşı →",
                on_move=self.move_book_to_global,
            )
            self.tabs.addTab(self.book_tab, "Bu kitap")

        self.global_tab = _TermsTab(
            terms,
            move_label="← Bu kitaba taşı" if self._has_book else None,
            on_move=self.move_global_to_book if self._has_book else None,
        )
        self.tabs.addTab(self.global_tab, "Tüm kitaplar")

        # Keep legacy attributes pointing to the active primary tab for backward compatibility
        primary = self.book_tab if self.book_tab is not None else self.global_tab
        self.table = primary.table
        self.search = primary.search
        self.fuzzy = primary.fuzzy

        # Optional suggestion bar to migrate proper nouns from global dictionary to this book
        self.migrate_bar = QWidget()
        mig_layout = QHBoxLayout(self.migrate_bar)
        mig_layout.setContentsMargins(6, 4, 6, 4)
        self.migrate_label = QLabel()
        self.migrate_label.setWordWrap(True)
        self.migrate_button = QPushButton("Bu Kitaba Taşı")
        self.migrate_button.clicked.connect(self.migrate_proper_nouns_to_book)
        mig_layout.addWidget(self.migrate_label, 1)
        mig_layout.addWidget(self.migrate_button)
        self.migrate_bar.setVisible(False)
        self._proper_candidates: list[TermEntry] = []
        if self._has_book:
            self._refresh_migrate_banner(terms)

        # Quick-add scope toggle when opened via "Sözlüğe Ekle"
        self.add_to_global_check = QCheckBox("Eklenen terim tüm kitaplarda geçerli olsun")
        self.add_to_global_check.setChecked(False)
        self.add_to_global_check.setVisible(bool(wrong) and self._has_book)
        self._quick_add_row: int | None = None
        self._quick_add_in_global = False
        if wrong and self._has_book:
            if looks_like_proper_noun(wrong):
                self.add_to_global_check.setChecked(False)
            self.add_to_global_check.toggled.connect(self._on_quick_add_scope_toggled)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Kaydet ve Uygula")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Vazgeç")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(intro)
        layout.addWidget(self.migrate_bar)
        layout.addWidget(self.tabs, 1)
        layout.addWidget(self.add_to_global_check)
        layout.addWidget(buttons)

        if wrong:
            target = self.book_tab if self.book_tab is not None else self.global_tab
            self.tabs.setCurrentWidget(target)
            self._quick_add_row = target.add_row(wrong=wrong)
            self._quick_add_in_global = target is self.global_tab

    def _refresh_migrate_banner(self, global_terms: TermSet) -> None:
        self._proper_candidates = find_proper_noun_entries(global_terms)
        if not self._proper_candidates:
            self.migrate_bar.setVisible(False)
            return
        examples = ", ".join(
            f"{e.wrongs[0]} → {e.right}" if e.wrongs else e.right for e in self._proper_candidates[:3]
        )
        self.migrate_label.setText(
            f"Genel sözlükte {len(self._proper_candidates)} özel ad kaydı bulundu "
            f"(ör. {examples}). Bunları yalnızca bu kitabın sözlüğüne taşıyalım mı?"
        )
        self.migrate_bar.setVisible(True)

    def migrate_proper_nouns_to_book(self) -> int:
        if self.book_tab is None:
            return 0
        moved = 0
        for idx in range(self.global_tab.table.rowCount() - 1, -1, -1):
            right = self.global_tab._cell(idx, _RIGHT).strip()
            wrongs = self.global_tab._cell(idx, _WRONG)
            if right and looks_like_proper_noun(right):
                self.book_tab.append_row(right, wrongs)
                self.global_tab.table.removeRow(idx)
                moved += 1
        self.migrate_bar.setVisible(False)
        if moved:
            self.tabs.setCurrentWidget(self.book_tab)
        return moved

    def _on_quick_add_scope_toggled(self, to_global: bool) -> None:
        if self.book_tab is None or self._quick_add_row is None:
            return
        src = self.global_tab if self._quick_add_in_global else self.book_tab
        dst = self.global_tab if to_global else self.book_tab
        if src is dst or not (0 <= self._quick_add_row < src.table.rowCount()):
            return
        right = src._cell(self._quick_add_row, _RIGHT)
        wrong = src._cell(self._quick_add_row, _WRONG)
        src.table.removeRow(self._quick_add_row)
        self.tabs.setCurrentWidget(dst)
        self._quick_add_row = dst.add_row(right=right, wrong=wrong)
        self._quick_add_in_global = dst is self.global_tab

    def move_book_to_global(self) -> int:
        if self.book_tab is None:
            return 0
        entries = self.book_tab.take_selected_entries()
        for right, wrongs in entries:
            self.global_tab.append_row(right, wrongs)
        return len(entries)

    def move_global_to_book(self) -> int:
        if self.book_tab is None:
            return 0
        entries = self.global_tab.take_selected_entries()
        for right, wrongs in entries:
            self.book_tab.append_row(right, wrongs)
        return len(entries)

    def add_row(self, right: str = "", wrong: str = "") -> None:
        current = self.tabs.currentWidget()
        if isinstance(current, _TermsTab):
            current.add_row(right=right, wrong=wrong)

    def remove_selected(self) -> None:
        current = self.tabs.currentWidget()
        if isinstance(current, _TermsTab):
            current.remove_selected()

    def global_terms(self) -> TermSet:
        return self.global_tab.to_term_set()

    def book_terms(self) -> TermSet:
        return self.book_tab.to_term_set() if self.book_tab is not None else TermSet()

    def terms(self) -> TermSet:
        """Legacy helper: returns the global term set when no book tab is active, else global."""
        return self.global_terms()

    def problems(self) -> list[str]:
        issues: list[str] = []
        if self.book_tab is not None:
            issues.extend(self.book_tab.problems(prefix="[Bu kitap] "))
            issues.extend(self.global_tab.problems(prefix="[Tüm kitaplar] "))
        else:
            issues.extend(self.global_tab.problems())
        return issues

    def accept(self) -> None:
        problems = self.problems()
        if problems:
            QMessageBox.warning(self, "Terim sözlüğü", "\n".join(problems[:8]))
            return
        super().accept()
