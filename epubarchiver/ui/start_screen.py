from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

STEP_LABELS: dict[str, str] = {
    "scan": "Tara",
    "review": "Kontrol Et",
    "export": "EPUB'a Aktar",
}

START_SCREEN_CSS = """
QWidget#start_root { background: #26262a; }
QLabel { border: none; }
QFrame#continue_card {
    background: #283546;
    border: 1px solid #4278b8;
    border-radius: 12px;
}
QFrame#dropzone {
    background: #2c2c32;
    border: 2px dashed #4e8fd8;
    border-radius: 14px;
}
QPushButton#primary {
    background: #2a82da;
    color: #ffffff;
    border: none;
    border-radius: 9px;
    padding: 12px 28px;
    font-size: 16px;
    font-weight: 700;
}
QPushButton#primary:hover { background: #3690ea; }
QPushButton#continue_btn {
    background: #2e8b57;
    color: #ffffff;
    border: none;
    border-radius: 8px;
    padding: 10px 22px;
    font-size: 14px;
    font-weight: 700;
}
QPushButton#continue_btn:hover { background: #37a166; }
QPushButton#link {
    background: transparent;
    color: #7ab8ff;
    border: none;
    font-size: 12px;
    padding: 4px 8px;
}
QPushButton#link:hover { color: #a4d0ff; text-decoration: underline; }
QListWidget#recent_list {
    background: #303036;
    border: 1px solid #44444c;
    border-radius: 10px;
    padding: 4px;
}
QListWidget#recent_list::item {
    padding: 9px 12px;
    border-bottom: 1px solid #3c3c44;
    color: #e8e8f0;
}
QListWidget#recent_list::item:selected {
    background: #2a82da;
    border-radius: 6px;
}
"""


@dataclass(frozen=True)
class RecentBookInfo:
    path: str
    title: str
    step: str  # "scan" | "review" | "export"
    pending_text: str


class StartScreen(QWidget):
    """Welcome/start screen shown in Simple Mode when no book is open.

    Shows a prominent "Devam Et" card for the most recent book (if any),
    a large "PDF Seç" button with drag-and-drop hint, a 4-step summary line,
    and a list of recently opened books.
    """

    pdf_pick_requested = pyqtSignal()
    project_open_requested = pyqtSignal(str, str)  # (project_path, target_step)
    advanced_mode_requested = pyqtSignal()
    manual_requested = pyqtSignal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("start_root")
        self.setStyleSheet(START_SCREEN_CSS)
        self._continue_book: RecentBookInfo | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Top header
        top_bar = QHBoxLayout()
        top_bar.setContentsMargins(24, 14, 24, 4)
        brand = QLabel("EPUBArchiver")
        brand.setStyleSheet("font-size: 16px; font-weight: 700; color: #e8e8f0;")
        top_bar.addWidget(brand)
        top_bar.addStretch(1)
        self.manual_btn = QPushButton("Kullanım Kılavuzu")
        self.manual_btn.setObjectName("link")
        self.manual_btn.clicked.connect(self.manual_requested.emit)
        self.advanced_btn = QPushButton("Gelişmiş ↗")
        self.advanced_btn.setObjectName("link")
        self.advanced_btn.clicked.connect(self.advanced_mode_requested.emit)
        top_bar.addWidget(self.manual_btn)
        top_bar.addWidget(self.advanced_btn)
        root.addLayout(top_bar)

        body = QVBoxLayout()
        body.setContentsMargins(90, 18, 90, 24)
        body.setSpacing(18)

        # Prominent "Devam Et" card for the most recent book
        self.continue_card = QFrame()
        self.continue_card.setObjectName("continue_card")
        cl = QHBoxLayout(self.continue_card)
        cl.setContentsMargins(22, 16, 22, 16)
        cl.setSpacing(16)
        ctext = QVBoxLayout()
        ctext.setSpacing(4)
        self.continue_kicker = QLabel("KALDIĞINIZ YERDEN DEVAM EDİN")
        self.continue_kicker.setStyleSheet("font-size: 11px; font-weight: 700; color: #8fc4ff; letter-spacing: 0.6px;")
        self.continue_title = QLabel()
        self.continue_title.setStyleSheet("font-size: 18px; font-weight: 700; color: #ffffff;")
        self.continue_meta = QLabel()
        self.continue_meta.setStyleSheet("font-size: 13px; color: #c7d9ee;")
        ctext.addWidget(self.continue_kicker)
        ctext.addWidget(self.continue_title)
        ctext.addWidget(self.continue_meta)
        cl.addLayout(ctext, 1)
        self.continue_btn = QPushButton("Devam Et  →")
        self.continue_btn.setObjectName("continue_btn")
        self.continue_btn.clicked.connect(self._on_continue)
        cl.addWidget(self.continue_btn, alignment=Qt.AlignmentFlag.AlignVCenter)
        self.continue_card.setVisible(False)
        body.addWidget(self.continue_card)

        # Central PDF dropzone + big "PDF Seç" button
        drop = QFrame()
        drop.setObjectName("dropzone")
        dl = QVBoxLayout(drop)
        dl.setContentsMargins(36, 30, 36, 30)
        dl.setSpacing(12)
        dl.setAlignment(Qt.AlignmentFlag.AlignCenter)

        headline = QLabel("Roman PDF'inizi Kindle & Telefon Uyumlu EPUB'a Dönüştürün")
        headline.setStyleSheet("font-size: 20px; font-weight: 700; color: #f0f0f4;")
        headline.setAlignment(Qt.AlignmentFlag.AlignCenter)
        headline.setWordWrap(True)
        dl.addWidget(headline)

        self.pick_pdf_btn = QPushButton("PDF Seç")
        self.pick_pdf_btn.setObjectName("primary")
        self.pick_pdf_btn.setMinimumSize(230, 52)
        self.pick_pdf_btn.clicked.connect(self.pdf_pick_requested.emit)
        dl.addWidget(self.pick_pdf_btn, alignment=Qt.AlignmentFlag.AlignCenter)

        drag_hint = QLabel("veya bir PDF dosyasını bu pencereye sürükleyip bırakın")
        drag_hint.setStyleSheet("font-size: 13px; color: #b5b5c0;")
        drag_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        dl.addWidget(drag_hint)

        steps_line = QLabel("1. PDF Seç   →   2. Tara   →   3. Kontrol Et   →   4. EPUB'a Aktar")
        steps_line.setStyleSheet(
            "color: #9ecbff; font-size: 13px; font-weight: 600; "
            "background: #232a36; padding: 7px 16px; border-radius: 8px;"
        )
        steps_line.setAlignment(Qt.AlignmentFlag.AlignCenter)
        dl.addWidget(steps_line, alignment=Qt.AlignmentFlag.AlignCenter)
        body.addWidget(drop)

        # Recent books list
        self.recent_heading = QLabel("Son Açılan Kitaplar")
        self.recent_heading.setStyleSheet("font-size: 14px; font-weight: 600; color: #dcdce4;")
        body.addWidget(self.recent_heading)

        self.recent_list = QListWidget()
        self.recent_list.setObjectName("recent_list")
        self.recent_list.itemClicked.connect(self._on_recent_clicked)
        self.recent_list.setMaximumHeight(190)
        body.addWidget(self.recent_list)
        body.addStretch(1)

        root.addLayout(body, 1)

    def set_recent_books(self, books: list[RecentBookInfo]) -> None:
        self.recent_list.clear()
        existing = [b for b in books if Path(b.path).is_file()]
        if existing:
            first = existing[0]
            self._continue_book = first
            step_label = STEP_LABELS.get(first.step, "Tara")
            self.continue_title.setText(first.title or Path(first.path).stem)
            meta = f"Kaldığı adım: {step_label}"
            if first.pending_text:
                meta += f"  ·  {first.pending_text}"
            self.continue_meta.setText(meta)
            self.continue_btn.setText(f"{step_label} Adımına Devam Et  →")
            self.continue_card.setVisible(True)
        else:
            self._continue_book = None
            self.continue_card.setVisible(False)

        self.recent_heading.setVisible(bool(existing))
        self.recent_list.setVisible(bool(existing))
        for info in existing:
            step_label = STEP_LABELS.get(info.step, "Tara")
            title = info.title or Path(info.path).stem
            detail = f"{step_label} · {info.pending_text}" if info.pending_text else step_label
            item = QListWidgetItem(f"{title}   ({detail})")
            item.setData(Qt.ItemDataRole.UserRole, (info.path, info.step))
            item.setToolTip(info.path)
            self.recent_list.addItem(item)

    def _on_continue(self) -> None:
        if self._continue_book is not None:
            self.project_open_requested.emit(self._continue_book.path, self._continue_book.step)

    def _on_recent_clicked(self, item: QListWidgetItem) -> None:
        data = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(data, tuple) and len(data) == 2:
            self.project_open_requested.emit(str(data[0]), str(data[1]))
