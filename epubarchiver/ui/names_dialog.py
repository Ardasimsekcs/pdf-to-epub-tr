from __future__ import annotations

from collections.abc import Callable, Iterable

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..names import clean_character_names
from ..turkish import tr_casefold

_INTRO = (
    "Bu kitaba özel karakter ve yer adları. “Kaydet ve Kitaba Uygula” dediğinizde kelime listesinde "
    "bulunmayan ve buradaki bir addan tek harf farklı olan büyük harfli kelimeler otomatik düzeltilir; "
    "kontrol edebilmeniz için şüpheli (kırmızı çerçeveli) olarak işaretlenir."
)


class NamesDialog(QDialog):
    """Edits the book-specific character name list (``Project.character_names``)."""

    def __init__(
        self,
        names: Iterable[str],
        parent: QWidget | None = None,
        *,
        extractor: Callable[[], list[str]] | None = None,
    ) -> None:
        super().__init__(parent)
        self._extractor = extractor
        self.setWindowTitle("Karakter Adları")
        self.resize(560, 520)

        intro = QLabel(_INTRO)
        intro.setWordWrap(True)

        self.search = QLineEdit()
        self.search.setPlaceholderText("Ara…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)

        self.list_widget = QListWidget()
        self.list_widget.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list_widget.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed
        )
        for name in clean_character_names(names):
            self._append(name)

        self.add_button = QPushButton("Yeni Ad")
        self.add_button.clicked.connect(lambda: self.add_name())
        self.edit_button = QPushButton("Düzenle")
        self.edit_button.clicked.connect(self.edit_selected)
        self.remove_button = QPushButton("Seçiliyi Sil")
        self.remove_button.clicked.connect(self.remove_selected)

        self.extract_button = QPushButton("Ön Maddeden Otomatik Çıkar")
        self.extract_button.setEnabled(extractor is not None)
        self.extract_button.setToolTip("İlk bölümden önceki Dramatis Personae / karakter listesi sayfalarından adları çıkarır.")
        self.extract_button.clicked.connect(self.extract_from_front_matter)

        self.info_label = QLabel()
        self.info_label.setWordWrap(True)
        self._update_count()

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Kaydet ve Kitaba Uygula")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Vazgeç")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        toolbar = QHBoxLayout()
        toolbar.addWidget(self.search, 1)
        toolbar.addWidget(self.add_button)
        toolbar.addWidget(self.edit_button)
        toolbar.addWidget(self.remove_button)

        extract_row = QHBoxLayout()
        extract_row.addWidget(self.extract_button)
        extract_row.addWidget(self.info_label, 1)

        layout = QVBoxLayout(self)
        layout.addWidget(intro)
        layout.addLayout(toolbar)
        layout.addWidget(self.list_widget, 1)
        layout.addLayout(extract_row)
        layout.addWidget(buttons)

    def _append(self, name: str) -> QListWidgetItem:
        item = QListWidgetItem(name)
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
        self.list_widget.addItem(item)
        return item

    def _update_count(self, note: str = "") -> None:
        count = len(self.names())
        base = f"{count} karakter adı"
        self.info_label.setText(f"{base} · {note}" if note else base)

    def add_name(self, name: str = "") -> QListWidgetItem:
        self.search.clear()
        item = self._append(name)
        self.list_widget.setCurrentItem(item)
        self.list_widget.scrollToItem(item)
        if not name:
            self.list_widget.editItem(item)
        self._update_count()
        return item

    def edit_selected(self) -> None:
        item = self.list_widget.currentItem()
        if item is not None:
            self.list_widget.editItem(item)

    def remove_selected(self) -> None:
        rows = sorted({self.list_widget.row(item) for item in self.list_widget.selectedItems()}, reverse=True)
        for row in rows:
            self.list_widget.takeItem(row)
        self._update_count()

    def extract_from_front_matter(self) -> int:
        if self._extractor is None:
            return 0
        self.search.clear()
        extracted = clean_character_names(self._extractor())
        if not extracted:
            self._update_count("ön maddede karakter listesi bulunamadı.")
            return 0
        existing = {tr_casefold(n) for n in self.names()}
        added = 0
        for name in extracted:
            if tr_casefold(name) not in existing:
                self._append(name)
                existing.add(tr_casefold(name))
                added += 1
        self._update_count(f"ön maddeden {len(extracted)} ad bulundu ({added} yeni).")
        return added

    def _filter(self, text: str) -> None:
        needle = tr_casefold(text.strip())
        for index in range(self.list_widget.count()):
            item = self.list_widget.item(index)
            if item is not None:
                item.setHidden(bool(needle) and needle not in tr_casefold(item.text()))

    def names(self) -> list[str]:
        raw = [
            item.text()
            for index in range(self.list_widget.count())
            if (item := self.list_widget.item(index)) is not None
        ]
        return clean_character_names(raw)
