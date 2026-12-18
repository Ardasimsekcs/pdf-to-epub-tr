from __future__ import annotations

import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from PyQt6.QtCore import Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices, QUndoStack
from PyQt6.QtWidgets import (
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..turkish import WordList
from .text_editor_view import TextEditorView

SEND_TO_KINDLE_URL = "https://www.amazon.com/sendtokindle"

_SIMPLE_CSS = """
QWidget#simple_root { background: #26262a; }
QLabel { border: none; }
QFrame#stepper { background: #1f1f24; border-bottom: 1px solid #3c3c44; }
QFrame#card {
    background: #303036;
    border: 1px solid #44444c;
    border-radius: 10px;
}
QPushButton#primary {
    background: #2a82da;
    color: #ffffff;
    border: none;
    border-radius: 8px;
    padding: 12px 28px;
    font-size: 15px;
    font-weight: 700;
}
QPushButton#primary:hover { background: #3690ea; }
QPushButton#primary:disabled { background: #2b4a69; color: #9eb7cf; }
QPushButton#secondary {
    background: #3c3c44;
    color: #e6e6e6;
    border: 1px solid #555560;
    border-radius: 8px;
    padding: 9px 18px;
    font-size: 13px;
}
QPushButton#secondary:hover { background: #4a4a54; }
QPushButton#link {
    background: transparent;
    color: #7ab8ff;
    border: none;
    font-size: 12px;
    padding: 4px 8px;
}
QPushButton#link:hover { color: #a4d0ff; text-decoration: underline; }
QProgressBar {
    background: #1e1e22;
    border: 1px solid #44444c;
    border-radius: 6px;
    height: 20px;
    text-align: center;
    color: #ffffff;
}
QProgressBar::chunk { background: #2a82da; border-radius: 5px; }
"""


@dataclass(frozen=True)
class ReviewStats:
    pending_styles: int = 0
    chapter_count: int = 0
    suspect_chapters: int = 0
    suspicious_words: int = 0


def format_eta(seconds: float) -> str:
    secs = max(1, int(round(seconds)))
    if secs < 60:
        return f"yaklaşık {secs} sn kaldı"
    mins, rem = divmod(secs, 60)
    if mins < 60:
        return f"yaklaşık {mins} dk {rem} sn kaldı" if rem else f"yaklaşık {mins} dk kaldı"
    hours, rem_m = divmod(mins, 60)
    return f"yaklaşık {hours} sa {rem_m} dk kaldı"


def reveal_in_file_manager(path: Path) -> None:
    if sys.platform == "win32":
        if path.exists():
            subprocess.Popen(["explorer", f"/select,{path}"])
        else:
            subprocess.Popen(["explorer", str(path.parent)])
    else:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))


class KindleGuideDialog(QDialog):
    """Short, reader-friendly Send to Kindle instructions."""

    def __init__(self, epub_path: Path | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Kindle'a Nasıl Gönderirim?")
        self.setMinimumWidth(460)
        layout = QVBoxLayout(self)
        layout.setSpacing(12)

        file_note = f"<p><b>Hazır dosya:</b> {epub_path.name}</p>" if epub_path is not None else ""
        body = QLabel(
            "<h3>Kitabınızı Kindle'a Gönderme (2 Adım)</h3>"
            + file_note
            + "<ol>"
            "<li>Aşağıdaki düğmeyle <b>Send to Kindle</b> web sayfasını açın ve Amazon hesabınızla giriş yapın.</li>"
            "<li>Oluşturduğunuz <b>.epub</b> dosyasını tarayıcı penceresine sürükleyip bırakın ve <b>Send</b> deyin.</li>"
            "</ol>"
            "<p>Birkaç dakika içinde kitabınız Wi-Fi bağlı Kindle cihazınızda ve telefonunuzdaki Kindle uygulamasında görünür.</p>"
        )
        body.setWordWrap(True)
        layout.addWidget(body)

        row = QHBoxLayout()
        open_web = QPushButton("Send to Kindle Sayfasını Aç")
        open_web.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(SEND_TO_KINDLE_URL)))
        close_btn = QPushButton("Kapat")
        close_btn.setDefault(True)
        close_btn.clicked.connect(self.accept)
        row.addWidget(open_web)
        row.addStretch(1)
        row.addWidget(close_btn)
        layout.addLayout(row)


class _ReviewCard(QFrame):
    clicked = pyqtSignal()

    def __init__(self, button_text: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("card")
        row = QHBoxLayout(self)
        row.setContentsMargins(16, 12, 16, 12)
        col = QVBoxLayout()
        col.setSpacing(3)
        self.title_lbl = QLabel()
        self.title_lbl.setStyleSheet("font-size: 14px; font-weight: 600; color: #f0f0f0;")
        self.desc_lbl = QLabel()
        self.desc_lbl.setStyleSheet("font-size: 12px; color: #a4a4b2;")
        self.desc_lbl.setWordWrap(True)
        col.addWidget(self.title_lbl)
        col.addWidget(self.desc_lbl)
        row.addLayout(col, 1)
        self.button = QPushButton(button_text)
        self.button.setObjectName("secondary")
        self.button.clicked.connect(self.clicked.emit)
        row.addWidget(self.button)

    def set_content(self, title: str, desc: str) -> None:
        self.title_lbl.setText(title)
        self.desc_lbl.setText(desc)


class SimpleModeWidget(QWidget):
    """4-step guided Simple Mode view: PDF Seç → Tara → Kontrol Et → EPUB'a Aktar."""

    pick_new_pdf_requested = pyqtSignal()
    advanced_mode_requested = pyqtSignal()
    start_scan_requested = pyqtSignal()
    cancel_scan_requested = pyqtSignal()
    review_styles_requested = pyqtSignal()
    editor_opened = pyqtSignal()
    editor_back_requested = pyqtSignal()
    export_requested = pyqtSignal(str, str, str)  # (output_path, title, author)
    template_requested = pyqtSignal()
    step_changed = pyqtSignal(str)  # "scan" | "review" | "export"

    PAGE_SCAN = 0
    PAGE_REVIEW = 1
    PAGE_EDITOR = 2
    PAGE_EXPORT = 3

    def __init__(
        self,
        undo_stack: QUndoStack,
        get_wordlist: Callable[[], WordList],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("simple_root")
        self.setStyleSheet(_SIMPLE_CSS)
        self._step = "scan"
        self._undo_stack = undo_stack
        self._scan_started_at: float | None = None
        self._scan_start_done = 0
        self._last_exported: Path | None = None
        self._completed_until = 1

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Top 4-step progress bar
        stepper = QFrame()
        self.stepper = stepper
        stepper.setObjectName("stepper")
        sl = QHBoxLayout(stepper)
        sl.setContentsMargins(20, 10, 20, 10)
        sl.setSpacing(8)
        self._step_buttons: list[QPushButton] = []
        step_defs = [
            ("1. PDF Seç", self._on_step_pdf),
            ("2. Tara", lambda: self.show_step("scan")),
            ("3. Kontrol Et", lambda: self.show_step("review")),
            ("4. EPUB'a Aktar", lambda: self.show_step("export")),
        ]
        for idx, (label, handler) in enumerate(step_defs):
            btn = QPushButton(label)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(handler)
            self._step_buttons.append(btn)
            sl.addWidget(btn)
            if idx < len(step_defs) - 1:
                arr = QLabel("→")
                arr.setStyleSheet("color: #666674; font-size: 14px;")
                sl.addWidget(arr)
        sl.addStretch(1)
        self.undo_btn = QPushButton("↶ Geri Al")
        self.undo_btn.setObjectName("secondary")
        self.undo_btn.setToolTip("Geri Al (Ctrl+Z)")
        self.undo_btn.clicked.connect(self._undo_stack.undo)
        self.redo_btn = QPushButton("↷ Yinele")
        self.redo_btn.setObjectName("secondary")
        self.redo_btn.setToolTip("Yinele (Ctrl+Y)")
        self.redo_btn.clicked.connect(self._undo_stack.redo)
        sl.addWidget(self.undo_btn)
        sl.addWidget(self.redo_btn)
        self.advanced_btn = QPushButton("Gelişmiş ↗")
        self.advanced_btn.setObjectName("link")
        self.advanced_btn.clicked.connect(self.advanced_mode_requested.emit)
        sl.addWidget(self.advanced_btn)
        root.addWidget(stepper)

        self._undo_stack.canUndoChanged.connect(self._sync_undo_buttons)
        self._undo_stack.canRedoChanged.connect(self._sync_undo_buttons)
        self._undo_stack.undoTextChanged.connect(self._sync_undo_buttons)
        self._undo_stack.redoTextChanged.connect(self._sync_undo_buttons)
        self._sync_undo_buttons()

        # Inner pages
        self.stack = QStackedWidget()
        self._build_scan_page()
        self._build_review_page()
        self.text_editor = TextEditorView(undo_stack, get_wordlist, self)
        self.text_editor.back_requested.connect(self._on_editor_back)
        self.stack.addWidget(self.text_editor)
        self._build_export_page()
        root.addWidget(self.stack, 1)

        self._refresh_stepper()

    def _build_scan_page(self) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(90, 36, 90, 36)
        layout.setSpacing(18)
        layout.addStretch(1)

        self.scan_title = QLabel("Kitap")
        self.scan_title.setStyleSheet("font-size: 22px; font-weight: 700; color: #f0f0f0;")
        self.scan_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.scan_title)

        self.scan_subtitle = QLabel()
        self.scan_subtitle.setStyleSheet("font-size: 13px; color: #b5b5c0;")
        self.scan_subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.scan_subtitle.setWordWrap(True)
        layout.addWidget(self.scan_subtitle)

        self.scan_progress_card = QFrame()
        self.scan_progress_card.setObjectName("card")
        pl = QVBoxLayout(self.scan_progress_card)
        pl.setContentsMargins(24, 20, 24, 20)
        pl.setSpacing(10)
        self.scan_phase_lbl = QLabel("Taramaya hazır")
        self.scan_phase_lbl.setStyleSheet("font-size: 14px; font-weight: 600; color: #f0f0f0;")
        self.scan_bar = QProgressBar()
        self.scan_bar.setRange(0, 100)
        self.scan_eta_lbl = QLabel("Bölüm başlıkları ve italik/kalın yazılar tarama bitince otomatik bulunur.")
        self.scan_eta_lbl.setStyleSheet("font-size: 12px; color: #a6a6b4;")
        self.scan_eta_lbl.setWordWrap(True)
        pl.addWidget(self.scan_phase_lbl)
        pl.addWidget(self.scan_bar)
        pl.addWidget(self.scan_eta_lbl)
        layout.addWidget(self.scan_progress_card)

        self.scan_btn = QPushButton("Kitabı Tara")
        self.scan_btn.setObjectName("primary")
        self.scan_btn.setMinimumSize(220, 48)
        self.scan_btn.clicked.connect(self.start_scan_requested.emit)
        layout.addWidget(self.scan_btn, alignment=Qt.AlignmentFlag.AlignCenter)

        self.stop_scan_btn = QPushButton("Taramayı Durdur (Kaldığınız yer kaydedilir)")
        self.stop_scan_btn.setObjectName("secondary")
        self.stop_scan_btn.setVisible(False)
        self.stop_scan_btn.clicked.connect(self.cancel_scan_requested.emit)
        layout.addWidget(self.stop_scan_btn, alignment=Qt.AlignmentFlag.AlignCenter)

        layout.addStretch(1)
        self.stack.addWidget(page)

    def _build_review_page(self) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(80, 26, 80, 26)
        layout.setSpacing(12)

        self.review_title = QLabel("Kontrol Et")
        self.review_title.setStyleSheet("font-size: 22px; font-weight: 700; color: #f0f0f0;")
        layout.addWidget(self.review_title)

        self.review_sub = QLabel("İsterseniz aşağıdaki kısa kontrolleri yapın, isterseniz doğrudan EPUB'a aktarın.")
        self.review_sub.setStyleSheet("font-size: 13px; color: #b5b5c0;")
        self.review_sub.setWordWrap(True)
        layout.addWidget(self.review_sub)

        self.all_good_lbl = QLabel("✓  Bekleyen uyarı yok — kitabınız aktarıma hazır görünüyor.")
        self.all_good_lbl.setStyleSheet(
            "font-size: 14px; font-weight: 600; color: #8ee6a8; "
            "background: #233b2d; border: 1px solid #356647; border-radius: 8px; padding: 12px 16px;"
        )
        self.all_good_lbl.setVisible(False)
        layout.addWidget(self.all_good_lbl)

        self.card_styles = _ReviewCard("İncele")
        self.card_styles.clicked.connect(self.open_editor_for_styles)
        layout.addWidget(self.card_styles)

        self.card_chapters = _ReviewCard("Bölümlere Bak")
        self.card_chapters.clicked.connect(self.open_editor_for_chapters)
        layout.addWidget(self.card_chapters)

        self.card_suspicious = _ReviewCard("Kontrol Et")
        self.card_suspicious.clicked.connect(self.open_editor_for_suspicious)
        layout.addWidget(self.card_suspicious)

        self.card_editor = _ReviewCard("Düzenleyiciyi Aç")
        self.card_editor.set_content(
            "Metni Düzenle",
            "Kitabı bölüm bölüm, yanında PDF görüntüsüyle doğrudan düzenleyin (yazım, italik, paragraf, başlık).",
        )
        self.card_editor.clicked.connect(self.open_editor)
        layout.addWidget(self.card_editor)

        layout.addStretch(1)

        foot = QHBoxLayout()
        self.skip_export_btn = QPushButton("Atla ve Aktar")
        self.skip_export_btn.setObjectName("secondary")
        self.skip_export_btn.clicked.connect(lambda: self.show_step("export"))
        self.to_export_btn = QPushButton("EPUB'a Aktar  →")
        self.to_export_btn.setObjectName("primary")
        self.to_export_btn.clicked.connect(lambda: self.show_step("export"))
        foot.addWidget(self.skip_export_btn)
        foot.addStretch(1)
        foot.addWidget(self.to_export_btn)
        layout.addLayout(foot)

        self.stack.addWidget(page)

    def _build_export_page(self) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(110, 32, 110, 32)
        layout.setSpacing(18)

        # Form card
        self.export_form_card = QFrame()
        self.export_form_card.setObjectName("card")
        fl = QVBoxLayout(self.export_form_card)
        fl.setContentsMargins(26, 22, 26, 22)
        fl.setSpacing(14)

        eh = QLabel("EPUB Olarak Kaydet")
        eh.setStyleSheet("font-size: 20px; font-weight: 700; color: #f0f0f0;")
        fl.addWidget(eh)

        form = QFormLayout()
        form.setSpacing(10)
        self.export_title_edit = QLineEdit()
        self.export_author_edit = QLineEdit()
        self.export_path_edit = QLineEdit()
        browse_btn = QPushButton("Gözat…")
        browse_btn.setObjectName("secondary")
        browse_btn.clicked.connect(self._browse_export_path)
        path_row = QHBoxLayout()
        path_row.addWidget(self.export_path_edit, 1)
        path_row.addWidget(browse_btn)
        form.addRow("Kitap adı:", self.export_title_edit)
        form.addRow("Yazar:", self.export_author_edit)
        form.addRow("Kayıt yeri:", path_row)
        fl.addLayout(form)

        export_actions = QHBoxLayout()
        self.export_template_btn = QPushButton("EPUB görünümünü özelleştir (gelişmiş)")
        self.export_template_btn.setObjectName("link_btn")
        self.export_template_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.export_template_btn.clicked.connect(self.template_requested.emit)
        export_actions.addWidget(self.export_template_btn, alignment=Qt.AlignmentFlag.AlignLeft)
        export_actions.addStretch(1)
        self.export_btn = QPushButton("EPUB Oluştur")
        self.export_btn.setObjectName("primary")
        self.export_btn.setMinimumSize(210, 46)
        self.export_btn.clicked.connect(self._on_export_clicked)
        export_actions.addWidget(self.export_btn)
        fl.addLayout(export_actions)
        layout.addWidget(self.export_form_card)

        # Success card
        self.export_done_card = QFrame()
        self.export_done_card.setObjectName("card")
        dl = QVBoxLayout(self.export_done_card)
        dl.setContentsMargins(28, 26, 28, 26)
        dl.setSpacing(12)
        ok = QLabel("✓  Kitabınız Hazır!")
        ok.setStyleSheet("font-size: 22px; font-weight: 700; color: #7be89c;")
        ok.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.export_done_path = QLabel()
        self.export_done_path.setStyleSheet("font-size: 13px; color: #c8c8d4;")
        self.export_done_path.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.export_done_path.setWordWrap(True)
        dl.addWidget(ok)
        dl.addWidget(self.export_done_path)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(12)
        self.open_folder_btn = QPushButton("Klasörü Aç")
        self.open_folder_btn.setObjectName("primary")
        self.open_folder_btn.clicked.connect(self._open_export_folder)
        self.kindle_help_btn = QPushButton("Kindle'a Nasıl Gönderirim?")
        self.kindle_help_btn.setObjectName("secondary")
        self.kindle_help_btn.clicked.connect(self._show_kindle_help)
        btn_row.addStretch(1)
        btn_row.addWidget(self.open_folder_btn)
        btn_row.addWidget(self.kindle_help_btn)
        btn_row.addStretch(1)
        dl.addLayout(btn_row)

        another_btn = QPushButton("Başka Bir Kitap Dönüştür")
        another_btn.setObjectName("link")
        another_btn.clicked.connect(self.pick_new_pdf_requested.emit)
        dl.addWidget(another_btn, alignment=Qt.AlignmentFlag.AlignCenter)
        self.export_done_card.setVisible(False)
        layout.addWidget(self.export_done_card)

        layout.addStretch(1)
        self.stack.addWidget(page)

    def _sync_undo_buttons(self, *_args: object) -> None:
        try:
            can_u = self._undo_stack.canUndo()
            can_r = self._undo_stack.canRedo()
            self.undo_btn.setEnabled(can_u)
            self.redo_btn.setEnabled(can_r)
            ut = self._undo_stack.undoText()
            rt = self._undo_stack.redoText()
            self.undo_btn.setToolTip(f"Geri Al: {ut} (Ctrl+Z)" if ut else "Geri Al (Ctrl+Z)")
            self.redo_btn.setToolTip(f"Yinele: {rt} (Ctrl+Y)" if rt else "Yinele (Ctrl+Y)")
        except RuntimeError:
            pass

    @property
    def current_step(self) -> str:
        return self._step

    def _on_step_pdf(self) -> None:
        self.text_editor.commit_pending_edits()
        self.pick_new_pdf_requested.emit()

    def show_step(self, step: str) -> None:
        self.text_editor.commit_pending_edits()
        if step not in ("scan", "review", "export"):
            step = "scan"
        self._step = step
        mapping = {"scan": self.PAGE_SCAN, "review": self.PAGE_REVIEW, "export": self.PAGE_EXPORT}
        self.stack.setCurrentIndex(mapping[step])
        if step == "export":
            self.export_done_card.setVisible(self._last_exported is not None)
        self._refresh_stepper()
        self.step_changed.emit(step)

    def _on_editor_back(self) -> None:
        self.show_step("review")
        self.editor_back_requested.emit()

    def open_editor(self) -> None:
        self._step = "review"
        self.stack.setCurrentIndex(self.PAGE_EDITOR)
        self._refresh_stepper()
        self.editor_opened.emit()

    def open_editor_for_styles(self) -> None:
        self.open_editor()
        self.text_editor.jump_to_next_pending_style()

    def open_editor_for_chapters(self) -> None:
        self.open_editor()
        self.text_editor.jump_to_suspect_chapter()

    def open_editor_for_suspicious(self) -> None:
        self.open_editor()
        self.text_editor.jump_to_next_suspicious()

    def _refresh_stepper(self) -> None:
        active_idx = {"scan": 1, "review": 2, "export": 3}.get(self._step, 1)
        for idx, btn in enumerate(self._step_buttons):
            base = ["1. PDF Seç", "2. Tara", "3. Kontrol Et", "4. EPUB'a Aktar"][idx]
            done = idx < self._completed_until and idx != active_idx
            btn.setText(("✓ " if done else "") + base)
            if idx == active_idx:
                btn.setStyleSheet(
                    "background: #2a82da; color: #ffffff; font-weight: 700; "
                    "border: none; padding: 6px 14px; border-radius: 14px; font-size: 13px;"
                )
            elif done:
                btn.setStyleSheet(
                    "background: #274a35; color: #8ee6a8; font-weight: 600; "
                    "border: none; padding: 6px 14px; border-radius: 14px; font-size: 13px;"
                )
            else:
                btn.setStyleSheet(
                    "background: #2e2e34; color: #9a9aa8; "
                    "border: none; padding: 6px 14px; border-radius: 14px; font-size: 13px;"
                )

    def update_scan_summary(self, title: str, scanned: int, total: int, *, busy: bool = False) -> None:
        self.scan_title.setText(title or "Kitap")
        self.scan_subtitle.setText(f"{total} sayfa · {scanned} sayfa tarandı")
        pct = int(round(100 * scanned / total)) if total > 0 else 0
        self.scan_bar.setRange(0, max(1, total))
        self.scan_bar.setValue(min(scanned, max(1, total)))
        self.scan_bar.setFormat(f"%{pct}")
        self.scan_btn.setVisible(not busy)
        self.stop_scan_btn.setVisible(busy)
        if not busy:
            self._scan_started_at = None
            if scanned >= total and total > 0:
                self.scan_phase_lbl.setText(f"Tarama tamamlandı ({total} / {total} sayfa)")
                self.scan_btn.setText("Yeniden Tara")
                self._completed_until = max(self._completed_until, 2)
            elif scanned > 0:
                self.scan_phase_lbl.setText(f"{scanned} / {total} sayfa tarandı")
                self.scan_btn.setText("Taramaya Devam Et")
                self._completed_until = 1
            else:
                self.scan_phase_lbl.setText("Taramaya hazır")
                self.scan_btn.setText("Kitabı Tara")
                self._completed_until = 1
            self.scan_eta_lbl.setText("Bölüm başlıkları ve italik/kalın yazılar tarama bitince otomatik bulunur.")
        self._refresh_stepper()

    def set_scan_running(self, done: int, total: int, phase_text: str | None = None) -> None:
        if self._scan_started_at is None:
            self._scan_started_at = time.monotonic()
            self._scan_start_done = done
        self.scan_btn.setVisible(False)
        self.stop_scan_btn.setVisible(True)
        if total > 0:
            self.scan_bar.setRange(0, total)
            self.scan_bar.setValue(min(done, total))
            pct = int(round(100 * done / total))
            self.scan_bar.setFormat(f"%{pct}")
            self.scan_phase_lbl.setText(phase_text or f"Sayfalar taranıyor: {done} / {total}")
            elapsed = time.monotonic() - self._scan_started_at
            progressed = done - self._scan_start_done
            if progressed >= 2 and elapsed > 0.5 and done < total:
                rate = elapsed / progressed
                remaining = rate * (total - done)
                self.scan_eta_lbl.setText(
                    f"Tahmini kalan süre: {format_eta(remaining)} · Tarama bitince bölüm ve stil analizi otomatik başlar."
                )
            else:
                self.scan_eta_lbl.setText("Kalan süre hesaplanıyor…")
        else:
            self.scan_bar.setRange(0, 0)
            self.scan_phase_lbl.setText(phase_text or "İşleniyor…")
            self.scan_eta_lbl.setText("Lütfen bekleyin…")

    def update_review_cards(self, title: str, stats: ReviewStats) -> None:
        self.review_title.setText(f"Kontrol Et — {title}" if title else "Kontrol Et")

        has_styles = stats.pending_styles > 0
        self.card_styles.setVisible(has_styles)
        if has_styles:
            self.card_styles.set_content(
                f"{stats.pending_styles} italik / kalın öbek onay bekliyor",
                "Düzenleyicide Ctrl+Enter ile onaylayın, Ctrl+Del ile reddedin.",
            )

        has_chapters_card = stats.chapter_count > 0 or stats.suspect_chapters > 0
        self.card_chapters.setVisible(has_chapters_card)
        if has_chapters_card:
            if stats.suspect_chapters > 0:
                ch_head = f"{stats.chapter_count} bölüm bulundu ({stats.suspect_chapters} şüpheli)"
                ch_desc = "Eksik veya adı okunamayan başlıkları kontrol edin."
            else:
                ch_head = f"{stats.chapter_count} bölüm bulundu"
                ch_desc = "Bölüm başlıkları düzenli görünüyor; isterseniz düzenleyicide göz atın."
            self.card_chapters.set_content(ch_head, ch_desc)

        has_susp = stats.suspicious_words > 0
        self.card_suspicious.setVisible(has_susp)
        if has_susp:
            self.card_suspicious.set_content(
                f"{stats.suspicious_words} şüpheli kelime",
                "Programın emin olamadığı kelimeleri hızlıca kontrol edin.",
            )

        any_work = has_styles or stats.suspect_chapters > 0 or has_susp
        self.all_good_lbl.setVisible(not any_work)

    def set_export_defaults(self, title: str, author: str, output_path: Path) -> None:
        self.export_title_edit.setText(title)
        self.export_author_edit.setText(author)
        self.export_path_edit.setText(str(output_path))
        self._last_exported = None
        self.export_done_card.setVisible(False)
        self.export_form_card.setVisible(True)
        self.export_btn.setEnabled(True)

    def set_export_busy(self, busy: bool) -> None:
        self.export_btn.setEnabled(not busy)
        self.export_btn.setText("EPUB Oluşturuluyor…" if busy else "EPUB Oluştur")

    def show_export_done(self, output_path: Path) -> None:
        self._last_exported = output_path
        self._completed_until = 4
        self.export_btn.setEnabled(True)
        self.export_btn.setText("EPUB Oluştur")
        self.export_done_path.setText(f"{output_path.name}\n{output_path}")
        self.export_done_card.setVisible(True)
        self._refresh_stepper()

    def _browse_export_path(self) -> None:
        current = self.export_path_edit.text().strip()
        target, _ = QFileDialog.getSaveFileName(self, "EPUB kaydet", current, "EPUB (*.epub)")
        if target:
            if not target.lower().endswith(".epub"):
                target += ".epub"
            self.export_path_edit.setText(target)

    def _on_export_clicked(self) -> None:
        out = self.export_path_edit.text().strip()
        if not out:
            self._browse_export_path()
            out = self.export_path_edit.text().strip()
        if not out:
            return
        self.export_requested.emit(out, self.export_title_edit.text().strip(), self.export_author_edit.text().strip())

    def _open_export_folder(self) -> None:
        if self._last_exported is not None:
            reveal_in_file_manager(self._last_exported)

    def _show_kindle_help(self) -> None:
        KindleGuideDialog(self._last_exported, self).exec()
