from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable
from typing import Any

import numpy as np
from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QKeyEvent,
    QPixmap,
    QTextBlock,
    QTextBlockFormat,
    QTextCharFormat,
    QTextCursor,
    QTextFormat,
)
from PyQt6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ..editor_session import STYLE_NAMES, EditorSession, Item, Place, StyleSpan, token_word_refs
from ..models import Page, Project, SceneBreak, Style, StyleStatus
from ..names import SafeWordFilter
from ..text_editor_sync import EditableParagraph, EditableSection, WordEditRecord
from ..text_flow import is_generic_or_suspect_chapter
from ..turkish import WordList, nfc
from ..undo_commands import UndoStack
from .page_view import PageView, gray_to_qimage

_PROP_PENDING_STYLE = int(QTextFormat.Property.UserProperty) + 1
_PROP_AUTO_STYLE = int(QTextFormat.Property.UserProperty) + 2
_AUTO_STYLE_UNDERLINE = QColor(95, 200, 165, 170)
_AUTO_STYLE_BG = QColor(32, 66, 56, 90)
_PENDING_STYLE_COLORS: dict[Style, tuple[QColor, QColor]] = {
    Style.ITALIC: (QColor(70, 180, 255), QColor(30, 58, 95)),
    Style.BOLD: (QColor(255, 165, 50), QColor(74, 53, 24)),
    Style.BOLD_ITALIC: (QColor(210, 120, 255), QColor(61, 36, 84)),
}

_COMMIT_DEBOUNCE_MS = 350
_PREFETCH_IDLE_MS = 250
_INITIAL_CHUNK_SIZE = 40
_CHUNK_SIZE = 60
_PIXMAP_CACHE_MAX = 12

_EDITOR_CSS = """
QFrame#editor_bar { background: #2c2c33; border-bottom: 1px solid #44444c; }
QPushButton#tool_btn {
    background: #3c3c44;
    color: #e6e6e6;
    border: 1px solid #555560;
    border-radius: 6px;
    padding: 5px 12px;
    font-size: 12px;
}
QPushButton#tool_btn:hover { background: #4a4a54; }
QPushButton#tool_btn:checked {
    background: #2a82da;
    color: #ffffff;
    border: 1px solid #4a9ae8;
}
QPushButton#tool_btn:disabled { color: #787884; background: #2e2e34; }
QFrame#style_review_bar {
    background: #273244;
    border: 1px solid #3c587c;
    border-radius: 6px;
}
QPushButton#style_approve_btn {
    background: #2b7a4b;
    color: #ffffff;
    border: none;
    border-radius: 5px;
    padding: 4px 10px;
    font-size: 12px;
    font-weight: 600;
}
QPushButton#style_approve_btn:hover { background: #34915a; }
QPushButton#style_reject_btn {
    background: #8c3333;
    color: #ffffff;
    border: none;
    border-radius: 5px;
    padding: 4px 10px;
    font-size: 12px;
    font-weight: 600;
}
QPushButton#style_reject_btn:hover { background: #a83d3d; }
QLineEdit#chapter_title_edit {
    background: transparent;
    border: 1px dashed #555566;
    border-radius: 6px;
    font-size: 18px;
    font-weight: 700;
    color: #f4f4f8;
    padding: 6px 10px;
}
QLineEdit#chapter_title_edit:focus {
    background: #1f1f24;
    border: 1px solid #2a82da;
}
QTextEdit#chapter_text_edit {
    background: #1f1f24;
    color: #e8e6df;
    border: 1px solid #44444c;
    border-radius: 8px;
    padding: 14px 18px;
    font-family: Georgia, "Times New Roman", serif;
    font-size: 15px;
}
"""


def _style_from_char_format(fmt: QTextCharFormat) -> Style:
    if fmt.hasProperty(_PROP_PENDING_STYLE) and fmt.property(_PROP_PENDING_STYLE):
        return Style.NORMAL
    italic = fmt.fontItalic()
    bold = fmt.fontWeight() >= QFont.Weight.DemiBold
    if bold and italic:
        return Style.BOLD_ITALIC
    if italic:
        return Style.ITALIC
    if bold:
        return Style.BOLD
    return Style.NORMAL


def extract_block_words(block: QTextBlock) -> list[tuple[str, Style]]:
    """Extract ``(word_text, Style)`` pairs from a ``QTextBlock``'s rich-text fragments."""
    chars: list[tuple[str, Style]] = []
    it = block.begin()
    while not it.atEnd():
        frag = it.fragment()
        if frag.isValid():
            style = _style_from_char_format(frag.charFormat())
            for ch in frag.text():
                chars.append((ch, style))
        it += 1

    words: list[tuple[str, Style]] = []
    cur_chars: list[str] = []
    cur_styles: list[Style] = []
    for ch, st in chars:
        if ch.isspace():
            if cur_chars:
                words.append((nfc("".join(cur_chars)), _dominant_style(cur_styles)))
                cur_chars = []
                cur_styles = []
        else:
            cur_chars.append(ch)
            cur_styles.append(st)
    if cur_chars:
        words.append((nfc("".join(cur_chars)), _dominant_style(cur_styles)))
    return words


def _dominant_style(styles: list[Style]) -> Style:
    has_bold = any(s in (Style.BOLD, Style.BOLD_ITALIC) for s in styles)
    has_italic = any(s in (Style.ITALIC, Style.BOLD_ITALIC) for s in styles)
    if has_bold and has_italic:
        return Style.BOLD_ITALIC
    if has_italic:
        return Style.ITALIC
    if has_bold:
        return Style.BOLD
    return Style.NORMAL


def word_index_at_column(text: str, col: int) -> int:
    """Return the 0-based whitespace-delimited word index containing ``col``."""
    idx = 0
    in_word = False
    word_start = 0
    for pos, ch in enumerate(text):
        if not ch.isspace():
            if not in_word:
                in_word = True
                word_start = pos
        else:
            if in_word:
                if col <= pos:
                    return idx
                idx += 1
                in_word = False
    if in_word and col >= word_start:
        return idx
    return max(0, idx - 1)


def token_index_for_split(text: str, col: int) -> int:
    """Return the word index at which pressing Enter at column ``col`` should split."""
    if col <= 0:
        return 0
    prefix = text[:col]
    tokens_before = prefix.split()
    return len(tokens_before)


class ChapterTextEdit(QTextEdit):
    """QTextEdit subclass that intercepts Enter, paragraph-start Backspace, and Ctrl+I/Ctrl+B."""

    split_requested = pyqtSignal(int, int)  # (block_index, col)
    merge_requested = pyqtSignal(int)  # (block_index,)
    inline_style_requested = pyqtSignal(str)  # "italic" | "bold"
    undo_requested = pyqtSignal()
    redo_requested = pyqtSignal()
    approve_style_requested = pyqtSignal()
    reject_style_requested = pyqtSignal()
    next_pending_style_requested = pyqtSignal()

    def keyPressEvent(self, event: QKeyEvent | None) -> None:
        if event is None:
            return
        mods = event.modifiers()
        key = event.key()
        if key == Qt.Key.Key_F4 and not (mods & Qt.KeyboardModifier.ControlModifier):
            self.next_pending_style_requested.emit()
            event.accept()
            return
        if mods & Qt.KeyboardModifier.ControlModifier:
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.approve_style_requested.emit()
                event.accept()
                return
            if key == Qt.Key.Key_Delete:
                self.reject_style_requested.emit()
                event.accept()
                return
            if key == Qt.Key.Key_Z:
                if mods & Qt.KeyboardModifier.ShiftModifier:
                    self.redo_requested.emit()
                else:
                    self.undo_requested.emit()
                event.accept()
                return
            if key == Qt.Key.Key_Y:
                self.redo_requested.emit()
                event.accept()
                return
            if key == Qt.Key.Key_I:
                self.inline_style_requested.emit("italic")
                event.accept()
                return
            if key == Qt.Key.Key_B:
                self.inline_style_requested.emit("bold")
                event.accept()
                return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not (mods & Qt.KeyboardModifier.ControlModifier):
            cur = self.textCursor()
            self.split_requested.emit(cur.blockNumber(), cur.positionInBlock())
            event.accept()
            return
        if key == Qt.Key.Key_Backspace:
            cur = self.textCursor()
            if not cur.hasSelection() and cur.positionInBlock() == 0 and cur.blockNumber() > 0:
                self.merge_requested.emit(cur.blockNumber())
                event.accept()
                return
        super().keyPressEvent(event)


class TextEditorView(QWidget):
    """Chapter-by-chapter rich text editor paired with a synchronized PDF page preview."""

    back_requested = pyqtSignal()
    page_image_needed = pyqtSignal(int)  # page_number
    prefetch_pages_needed = pyqtSignal(list)  # list[int] neighbor page numbers
    corrections_recorded = pyqtSignal(list)  # list[WordEditRecord]
    model_changed = pyqtSignal(set)  # set[int] affected page numbers

    def __init__(
        self,
        undo_stack: UndoStack,
        get_wordlist: Callable[[], WordList],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setStyleSheet(_EDITOR_CSS)
        self._undo_stack = undo_stack
        self.session = EditorSession(undo_stack, get_wordlist, self._after_command)
        self._loading = False
        self._dirty_blocks: set[int] = set()
        self._active_block = 0
        self._rendered_count = 0
        self._preview_page_num: int | None = None
        self._highlighted_word_id: str | None = None
        self._highlighted_word_ids: list[str] = []
        self._pixmap_cache: OrderedDict[int, QPixmap] = OrderedDict()

        self._char_formats: dict[tuple[Style, Style | None, bool, bool], QTextCharFormat] = self._build_char_formats()
        self._para_fmt = QTextBlockFormat()
        self._para_fmt.setTextIndent(24.0)
        self._para_fmt.setBottomMargin(8.0)
        self._para_fmt.setLineHeight(145.0, 1)  # ProportionalHeight

        self._scene_fmt = QTextBlockFormat()
        self._scene_fmt.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._scene_fmt.setTopMargin(10.0)
        self._scene_fmt.setBottomMargin(10.0)

        self._gap_fmt = QTextBlockFormat()
        self._gap_fmt.setTopMargin(12.0)
        self._gap_fmt.setBottomMargin(6.0)

        self._commit_timer = QTimer(self)
        self._commit_timer.setSingleShot(True)
        self._commit_timer.setInterval(_COMMIT_DEBOUNCE_MS)
        self._commit_timer.timeout.connect(self.commit_pending_edits)

        self._chunk_timer = QTimer(self)
        self._chunk_timer.setSingleShot(True)
        self._chunk_timer.setInterval(0)
        self._chunk_timer.timeout.connect(self._append_next_chunk)

        self._prefetch_timer = QTimer(self)
        self._prefetch_timer.setSingleShot(True)
        self._prefetch_timer.setInterval(_PREFETCH_IDLE_MS)
        self._prefetch_timer.timeout.connect(self._flush_prefetch)
        self._pending_prefetch_page: int | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Toolbar
        bar = QFrame()
        bar.setObjectName("editor_bar")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(12, 8, 12, 8)
        bl.setSpacing(6)

        self.back_btn = QPushButton("← Kontrol Et'e Dön")
        self.back_btn.setObjectName("tool_btn")
        self.back_btn.clicked.connect(self._on_back)
        bl.addWidget(self.back_btn)

        self.chapter_combo = QComboBox()
        self.chapter_combo.setMinimumWidth(210)
        self.chapter_combo.currentIndexChanged.connect(self._on_chapter_combo)
        bl.addWidget(self.chapter_combo)

        self.prev_ch_btn = QPushButton("◀")
        self.prev_ch_btn.setObjectName("tool_btn")
        self.prev_ch_btn.setFixedWidth(34)
        self.prev_ch_btn.setToolTip("Önceki bölüm")
        self.prev_ch_btn.clicked.connect(lambda: self.select_section(self.session.index - 1))
        self.next_ch_btn = QPushButton("▶")
        self.next_ch_btn.setObjectName("tool_btn")
        self.next_ch_btn.setFixedWidth(34)
        self.next_ch_btn.setToolTip("Sonraki bölüm")
        self.next_ch_btn.clicked.connect(lambda: self.select_section(self.session.index + 1))
        bl.addWidget(self.prev_ch_btn)
        bl.addWidget(self.next_ch_btn)

        bl.addSpacing(8)
        self.bold_btn = QPushButton("B")
        self.bold_btn.setObjectName("tool_btn")
        self.bold_btn.setCheckable(True)
        self.bold_btn.setFixedWidth(34)
        self.bold_btn.setToolTip("Kalın (Ctrl+B)")
        self.bold_btn.clicked.connect(lambda: self.toggle_inline_style("bold"))

        self.italic_btn = QPushButton("I")
        self.italic_btn.setObjectName("tool_btn")
        self.italic_btn.setCheckable(True)
        self.italic_btn.setFixedWidth(34)
        self.italic_btn.setToolTip("İtalik (Ctrl+I)")
        self.italic_btn.clicked.connect(lambda: self.toggle_inline_style("italic"))

        self.make_chapter_btn = QPushButton("Bölüm Başlığı Yap")
        self.make_chapter_btn.setObjectName("tool_btn")
        self.make_chapter_btn.setToolTip("İmlecin bulunduğu satırı yeni bölüm başlığı yapar")
        self.make_chapter_btn.clicked.connect(self.promote_current_line_to_chapter)

        self.next_susp_btn = QPushButton("Sonraki Şüpheli (F3)")
        self.next_susp_btn.setObjectName("tool_btn")
        self.next_susp_btn.clicked.connect(self.jump_to_next_suspicious)

        self.pending_styles_btn = QPushButton("Bekleyen Stil (0)")
        self.pending_styles_btn.setObjectName("tool_btn")
        self.pending_styles_btn.setToolTip("Sonraki bekleyen stile git (F4)")
        self.pending_styles_btn.clicked.connect(self.jump_to_next_pending_style)

        self.show_auto_styles_btn = QPushButton("Otomatik Onaylı (0)")
        self.show_auto_styles_btn.setObjectName("tool_btn")
        self.show_auto_styles_btn.setCheckable(True)
        self.show_auto_styles_btn.setToolTip("Otomatik onaylanan stilleri göster ve tek tıkla reddet (F4)")
        self.show_auto_styles_btn.clicked.connect(self._on_toggle_auto_styles_filter)

        self.approve_all_styles_btn = QPushButton("Tümünü Onayla")
        self.approve_all_styles_btn.setObjectName("tool_btn")
        self.approve_all_styles_btn.setToolTip("Kitaptaki tüm bekleyen italik/kalın stilleri onayla")
        self.approve_all_styles_btn.clicked.connect(self.approve_all_pending_styles)

        self.undo_btn = QPushButton("↶ Geri Al")
        self.undo_btn.setObjectName("tool_btn")
        self.undo_btn.setToolTip("Geri Al (Ctrl+Z)")
        self.undo_btn.clicked.connect(self._undo_stack.undo)
        self.redo_btn = QPushButton("↷ Yinele")
        self.redo_btn.setObjectName("tool_btn")
        self.redo_btn.setToolTip("Yinele (Ctrl+Y)")
        self.redo_btn.clicked.connect(self._undo_stack.redo)

        for btn in (
            self.bold_btn,
            self.italic_btn,
            self.make_chapter_btn,
            self.next_susp_btn,
            self.pending_styles_btn,
            self.show_auto_styles_btn,
            self.approve_all_styles_btn,
            self.undo_btn,
            self.redo_btn,
        ):
            bl.addWidget(btn)
        bl.addStretch(1)
        root.addWidget(bar)

        # Main splitter: left text editor, right PDF page preview
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setHandleWidth(6)

        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(16, 12, 8, 10)
        ll.setSpacing(8)

        title_row = QHBoxLayout()
        self.title_edit = QLineEdit()
        self.title_edit.setObjectName("chapter_title_edit")
        self.title_edit.setPlaceholderText("Bölüm başlığı…")
        self.title_edit.editingFinished.connect(self._on_title_edited)
        self.title_hint = QLabel("Başlığı düzeltmek için tıklayın")
        self.title_hint.setStyleSheet("color: #9a9aa6; font-size: 11px;")
        title_row.addWidget(self.title_edit, 1)
        title_row.addWidget(self.title_hint)
        ll.addLayout(title_row)

        # Contextual inline style review bar (visible when cursor is on a pending style)
        self.style_review_bar = QFrame()
        self.style_review_bar.setObjectName("style_review_bar")
        srl = QHBoxLayout(self.style_review_bar)
        srl.setContentsMargins(10, 6, 10, 6)
        srl.setSpacing(8)
        self.style_bar_label = QLabel("")
        self.style_bar_label.setWordWrap(True)
        self.style_bar_label.setStyleSheet("color: #e8eef8; font-size: 12px; font-weight: 600;")
        srl.addWidget(self.style_bar_label, 1)
        self.approve_style_btn = QPushButton("✓ Onayla (Ctrl+Enter)")
        self.approve_style_btn.setObjectName("style_approve_btn")
        self.approve_style_btn.clicked.connect(self.approve_current_pending_style)
        self.complete_sentence_style_btn = QPushButton("")
        self.complete_sentence_style_btn.setObjectName("tool_btn")
        self.complete_sentence_style_btn.setVisible(False)
        self.complete_sentence_style_btn.clicked.connect(self.approve_sentence_style)
        self.reject_style_btn = QPushButton("✕ Reddet (Ctrl+Del)")
        self.reject_style_btn.setObjectName("style_reject_btn")
        self.reject_style_btn.clicked.connect(self.reject_current_pending_style)
        self.next_style_btn = QPushButton("Sonraki (F4)")
        self.next_style_btn.setObjectName("tool_btn")
        self.next_style_btn.clicked.connect(self._jump_to_next_review_style)
        for btn in (self.approve_style_btn, self.complete_sentence_style_btn, self.reject_style_btn, self.next_style_btn):
            srl.addWidget(btn)
        self.style_review_bar.setVisible(False)
        ll.addWidget(self.style_review_bar)

        # Contextual one-click scene break bar (visible on possible_gap or gap blocks)
        self.scene_break_bar = QFrame()
        self.scene_break_bar.setObjectName("style_review_bar")
        sbl = QHBoxLayout(self.scene_break_bar)
        sbl.setContentsMargins(10, 6, 10, 6)
        sbl.setSpacing(8)
        self.scene_break_label = QLabel("")
        self.scene_break_label.setStyleSheet("color: #f4d38a; font-size: 12px; font-weight: 600;")
        sbl.addWidget(self.scene_break_label, 1)
        self.add_scene_break_btn = QPushButton("+ Sahne Geçişi Ekle")
        self.add_scene_break_btn.setObjectName("style_approve_btn")
        self.add_scene_break_btn.clicked.connect(self.accept_current_scene_break)
        self.remove_scene_break_btn = QPushButton("✕ Kaldır")
        self.remove_scene_break_btn.setObjectName("style_reject_btn")
        self.remove_scene_break_btn.clicked.connect(self.dismiss_current_scene_break)
        sbl.addWidget(self.add_scene_break_btn)
        sbl.addWidget(self.remove_scene_break_btn)
        self.scene_break_bar.setVisible(False)
        ll.addWidget(self.scene_break_bar)

        self.editor = ChapterTextEdit()
        self.editor.setObjectName("chapter_text_edit")
        self.editor.setAcceptRichText(False)
        self.editor.setUndoRedoEnabled(False)
        self.editor.textChanged.connect(self._on_text_changed)
        self.editor.cursorPositionChanged.connect(self._on_cursor_moved)
        self.editor.split_requested.connect(self._on_split_paragraph)
        self.editor.merge_requested.connect(self._on_merge_paragraph)
        self.editor.inline_style_requested.connect(self.toggle_inline_style)
        self.editor.undo_requested.connect(self._undo_stack.undo)
        self.editor.redo_requested.connect(self._undo_stack.redo)
        self.editor.approve_style_requested.connect(self.approve_current_pending_style)
        self.editor.reject_style_requested.connect(self.reject_current_pending_style)
        self.editor.next_pending_style_requested.connect(self._jump_to_next_review_style)
        self.editor.verticalScrollBar().valueChanged.connect(self._on_editor_scrolled)
        ll.addWidget(self.editor, 1)

        help_lbl = QLabel(
            "Enter: yeni paragraf · Backspace: birleştir · Ctrl+I/B: italik/kalın · "
            "Ctrl+Enter/Del: stil onayla/reddet · F4: sonraki stil · Ctrl+Z: geri al"
        )
        help_lbl.setStyleSheet("color: #9a9aa6; font-size: 11px;")
        ll.addWidget(help_lbl)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(8, 12, 16, 10)
        rl.setSpacing(6)
        self.preview_label = QLabel("PDF Sayfa Görüntüsü")
        self.preview_label.setStyleSheet("font-size: 13px; font-weight: 600; color: #d0d0dc;")
        rl.addWidget(self.preview_label)

        self.preview = PageView(self)
        self.preview.editable = False
        self.preview.is_suspicious_word = self.session.is_suspicious
        self.preview.set_zoom_controls_visible(True)
        self.preview.page_step_requested.connect(self._on_preview_page_step)
        self.preview.word_clicked.connect(self.jump_to_word_id)
        rl.addWidget(self.preview, 1)

        self.splitter.addWidget(left)
        self.splitter.addWidget(right)
        self.splitter.setSizes([700, 520])
        root.addWidget(self.splitter, 1)

        self._undo_stack.on_change(self._sync_undo_buttons)
        self._sync_undo_buttons()

    def _sync_undo_buttons(self, *_args: Any) -> None:
        try:
            self.undo_btn.setEnabled(self._undo_stack.can_undo())
            self.redo_btn.setEnabled(self._undo_stack.can_redo())
            ut = self._undo_stack.undo_text()
            rt = self._undo_stack.redo_text()
            self.undo_btn.setToolTip(f"Geri Al: {ut} (Ctrl+Z)" if ut else "Geri Al (Ctrl+Z)")
            self.redo_btn.setToolTip(f"Yinele: {rt} (Ctrl+Y)" if rt else "Yinele (Ctrl+Y)")
        except RuntimeError:
            pass

    @staticmethod
    def _build_char_formats() -> dict[tuple[Style, Style | None, bool, bool], QTextCharFormat]:
        formats: dict[tuple[Style, Style | None, bool, bool], QTextCharFormat] = {}
        pending_choices: tuple[Style | None, ...] = (None, Style.ITALIC, Style.BOLD, Style.BOLD_ITALIC)
        for style in (Style.NORMAL, Style.ITALIC, Style.BOLD, Style.BOLD_ITALIC):
            for pending in pending_choices:
                for low_conf in (False, True):
                    for auto_approved in (False, True):
                        fmt = QTextCharFormat()
                        visual_style = pending if pending is not None else style
                        if visual_style in (Style.ITALIC, Style.BOLD_ITALIC):
                            fmt.setFontItalic(True)
                        if visual_style in (Style.BOLD, Style.BOLD_ITALIC):
                            fmt.setFontWeight(QFont.Weight.Bold)
                        if pending is not None:
                            ul_color, bg_color = _PENDING_STYLE_COLORS[pending]
                            fmt.setUnderlineStyle(QTextCharFormat.UnderlineStyle.DashUnderline)
                            fmt.setUnderlineColor(ul_color)
                            fmt.setBackground(QBrush(bg_color))
                            fmt.setProperty(_PROP_PENDING_STYLE, pending.value)
                        elif low_conf:
                            fmt.setUnderlineStyle(QTextCharFormat.UnderlineStyle.SpellCheckUnderline)
                            fmt.setUnderlineColor(QColor(235, 77, 75))
                        elif auto_approved and style is not Style.NORMAL:
                            fmt.setUnderlineStyle(QTextCharFormat.UnderlineStyle.DotLine)
                            fmt.setUnderlineColor(_AUTO_STYLE_UNDERLINE)
                            fmt.setBackground(QBrush(_AUTO_STYLE_BG))
                            fmt.setProperty(_PROP_AUTO_STYLE, style.value)
                        formats[(style, pending, low_conf, auto_approved)] = fmt
        return formats

    def set_low_conf(self, threshold: float) -> None:
        self.session.low_conf = threshold
        self.preview.low_conf = threshold

    def set_safe_word_filter(self, safe_filter: SafeWordFilter | None) -> None:
        self.session.set_safe_filter(safe_filter)

    def load_project(self, project: Project | None, *, section_index: int | None = None) -> None:
        self._commit_timer.stop()
        self._chunk_timer.stop()
        self._prefetch_timer.stop()
        self._pending_prefetch_page = None
        self._dirty_blocks.clear()
        self._pixmap_cache.clear()
        self._rendered_count = 0
        self._preview_page_num = None
        self._highlighted_word_id = None
        self._highlighted_word_ids = []
        self.session.load(project)
        if project is None:
            self._render_empty()
            return
        self._populate_chapter_combo()
        self._update_pending_style_ui()
        if not self.session.metas:
            self._render_empty("Henüz taranmış metin yok.")
            return
        self.select_section(self.session.index if section_index is None else section_index, force=True)

    def refresh_current_section(self, *, keep_block: int | None = None, keep_col: int | None = None) -> None:
        if self.session.project is None:
            return
        cur = self.editor.textCursor()
        block_num = cur.blockNumber() if keep_block is None else keep_block
        col = cur.positionInBlock() if keep_col is None else keep_col
        self._commit_timer.stop()
        self._chunk_timer.stop()
        self._dirty_blocks.clear()

        if self.session.refresh():
            self._populate_chapter_combo()

        if not self.session.metas:
            self._render_empty("Henüz taranmış metin yok.")
            return
        self.select_section(self.session.index, force=True)
        self._restore_cursor(block_num, col)
        self._update_pending_style_ui()
        self._update_style_review_bar()
        self._update_scene_break_bar()

    def _populate_chapter_combo(self) -> None:
        self.chapter_combo.blockSignals(True)
        self.chapter_combo.clear()
        for idx, meta in enumerate(self.session.metas):
            prefix = "  " if meta.level >= 2 else ""
            mark = " ⚠" if is_generic_or_suspect_chapter(meta.title) else ""
            label = f"{prefix}{meta.title or f'Bölüm {idx + 1}'}{mark}"
            self.chapter_combo.addItem(label)
        if 0 <= self.session.index < self.chapter_combo.count():
            self.chapter_combo.setCurrentIndex(self.session.index)
        self.chapter_combo.blockSignals(False)

    def _render_empty(self, message: str = "") -> None:
        self._chunk_timer.stop()
        self._loading = True
        self._rendered_count = 0
        self.chapter_combo.blockSignals(True)
        self.chapter_combo.clear()
        self.chapter_combo.blockSignals(False)
        self.title_edit.setText("")
        self.title_edit.setEnabled(False)
        self.editor.blockSignals(True)
        self.editor.setPlainText(message)
        self.editor.blockSignals(False)
        self.editor.setReadOnly(True)
        self.preview.set_page(None)
        self.preview.set_message("")
        self.preview_label.setText("PDF Sayfa Görüntüsü")
        self._loading = False

    def select_section(self, index: int, *, force: bool = False) -> None:
        if not self.session.metas:
            return
        index = max(0, min(index, len(self.session.metas) - 1))
        if not force:
            self.commit_pending_edits()
            if index == self.session.index:
                return
        self.session.index = index
        self.chapter_combo.blockSignals(True)
        self.chapter_combo.setCurrentIndex(index)
        self.chapter_combo.blockSignals(False)
        self.prev_ch_btn.setEnabled(index > 0)
        self.next_ch_btn.setEnabled(index < len(self.session.metas) - 1)
        sec = self.session.section(index)
        if sec is not None:
            self._render_section(sec)

    def _insert_paragraph_content(self, cur: QTextCursor, para: EditableParagraph) -> None:
        normal_fmt = self._char_formats[(Style.NORMAL, None, False, False)]
        if para.kind == "scene":
            cur.setBlockFormat(self._scene_fmt)
            cur.insertText("* * *", normal_fmt)
            return
        if para.kind == "gap":
            cur.setBlockFormat(self._gap_fmt)
            cur.insertText("· · ·", normal_fmt)
            return
        if para.kind == "possible_gap":
            cur.setBlockFormat(self._gap_fmt)
            hint_fmt = QTextCharFormat(normal_fmt)
            hint_fmt.setForeground(QBrush(QColor(235, 190, 95)))
            hint_fmt.setFontItalic(True)
            cur.insertText("· · · olası sahne geçişi (sayfa sınırı) · · ·", hint_fmt)
            return
        cur.setBlockFormat(self._para_fmt)
        if not para.tokens:
            return

        # Coalesce consecutive tokens with identical visual key into a single insertText
        run_parts: list[str] = []
        run_key: tuple[Style, Style | None, bool, bool] | None = None
        for idx, tok in enumerate(para.tokens):
            is_low = self.session.is_suspicious(tok)
            key = (tok.style, tok.pending_style, is_low, tok.auto_approved)
            if run_key is None:
                run_key = key
                run_parts = [tok.text]
            elif key == run_key and not is_low:
                run_parts.append(" ")
                run_parts.append(tok.text)
            else:
                cur.insertText("".join(run_parts), self._char_formats[run_key])
                cur.insertText(" ", normal_fmt)
                run_key = key
                run_parts = [tok.text]
        if run_key is not None and run_parts:
            cur.insertText("".join(run_parts), self._char_formats[run_key])

    def _render_section(self, section: EditableSection) -> None:
        self._chunk_timer.stop()
        self._loading = True
        self._dirty_blocks.clear()
        self.title_edit.setText(section.title)
        self.title_edit.setEnabled(section.chapter_index is not None)
        self.title_hint.setVisible(section.chapter_index is not None)
        self.editor.setReadOnly(False)

        self.editor.blockSignals(True)
        doc = self.editor.document()
        doc.clear()
        cur = QTextCursor(doc)
        cur.beginEditBlock()

        initial_end = min(len(section.paragraphs), _INITIAL_CHUNK_SIZE)
        for p_idx in range(initial_end):
            if p_idx > 0:
                cur.insertBlock()
            self._insert_paragraph_content(cur, section.paragraphs[p_idx])

        cur.endEditBlock()
        cur.movePosition(QTextCursor.MoveOperation.Start)
        self.editor.setTextCursor(cur)
        self.editor.blockSignals(False)

        self._rendered_count = initial_end
        self._active_block = 0
        self._loading = False
        if self._rendered_count < len(section.paragraphs):
            self._chunk_timer.start(0)
        self._sync_preview_for_cursor()

    def _append_paragraphs(self, sec: EditableSection, target_end: int) -> None:
        target_end = min(target_end, len(sec.paragraphs))
        if target_end <= self._rendered_count:
            return
        self._loading = True
        self.editor.blockSignals(True)
        vbar = self.editor.verticalScrollBar()
        scroll_val = vbar.value()
        doc = self.editor.document()
        cur = QTextCursor(doc)
        cur.movePosition(QTextCursor.MoveOperation.End)
        cur.beginEditBlock()
        for p_idx in range(self._rendered_count, target_end):
            if p_idx > 0:
                cur.insertBlock()
            self._insert_paragraph_content(cur, sec.paragraphs[p_idx])
        cur.endEditBlock()
        self._rendered_count = target_end
        vbar.setValue(scroll_val)
        self.editor.blockSignals(False)
        self._loading = False

    def _append_next_chunk(self) -> None:
        if self._loading:
            return
        sec = self._current_section()
        if sec is None or self._rendered_count >= len(sec.paragraphs):
            return
        self._append_paragraphs(sec, self._rendered_count + _CHUNK_SIZE)
        if self._rendered_count < len(sec.paragraphs):
            self._chunk_timer.start(0)

    def _ensure_blocks_loaded(self, needed: int) -> None:
        sec = self._current_section()
        if sec is None or self._rendered_count >= min(needed, len(sec.paragraphs)):
            return
        self._chunk_timer.stop()
        self._append_paragraphs(sec, needed)
        if self._rendered_count < len(sec.paragraphs):
            self._chunk_timer.start(0)

    def _on_editor_scrolled(self, value: int) -> None:
        if self._loading:
            return
        sec = self._current_section()
        if sec is None or self._rendered_count >= len(sec.paragraphs):
            return
        vbar = self.editor.verticalScrollBar()
        if vbar.maximum() > 0 and value >= vbar.maximum() - 400:
            self._append_paragraphs(sec, self._rendered_count + _CHUNK_SIZE)

    def _replace_blocks(
        self,
        start_block: int,
        end_block: int,
        paragraphs: list[EditableParagraph],
    ) -> None:
        """Replace blocks ``start_block..end_block`` (inclusive) in ``QTextEdit``
        with ``paragraphs`` without touching the rest of the document."""
        doc = self.editor.document()
        first_blk = doc.findBlockByNumber(start_block)
        last_blk = doc.findBlockByNumber(end_block)
        if not first_blk.isValid() or not last_blk.isValid():
            return
        self._loading = True
        self.editor.blockSignals(True)
        cur = QTextCursor(doc)
        cur.setPosition(first_blk.position())
        cur.setPosition(last_blk.position() + max(0, last_blk.length() - 1), QTextCursor.MoveMode.KeepAnchor)
        cur.beginEditBlock()
        cur.removeSelectedText()
        for idx, para in enumerate(paragraphs):
            if idx > 0:
                cur.insertBlock()
            self._insert_paragraph_content(cur, para)
        cur.endEditBlock()
        self.editor.blockSignals(False)
        self._loading = False

    def _restore_cursor(self, block_num: int, col: int) -> None:
        self._ensure_blocks_loaded(block_num + 1)
        doc = self.editor.document()
        block = doc.findBlockByNumber(max(0, min(block_num, doc.blockCount() - 1)))
        if not block.isValid():
            return
        pos = block.position() + max(0, min(col, max(0, block.length() - 1)))
        cur = self.editor.textCursor()
        cur.setPosition(pos)
        self.editor.setTextCursor(cur)

    def _current_section(self) -> EditableSection | None:
        return self.session.current()

    def _current_word(self) -> tuple[int, int]:
        """Paragraph and word number at the cursor, or at the start of the selection."""
        cur = self.editor.textCursor()
        block = self.editor.document().findBlock(cur.selectionStart())
        return block.blockNumber(), word_index_at_column(block.text(), cur.selectionStart() - block.position())

    def _on_chapter_combo(self, index: int) -> None:
        if not self._loading and index >= 0:
            self.select_section(index)

    def _on_back(self) -> None:
        self.commit_pending_edits()
        self.back_requested.emit()

    def _on_title_edited(self) -> None:
        sec = self._current_section()
        if sec is None or sec.chapter_index is None:
            return
        if self.session.rename_chapter(nfc(self.title_edit.text().strip())):
            self._populate_chapter_combo()
        else:
            self.title_edit.setText(sec.title)

    def _on_text_changed(self) -> None:
        if self._loading:
            return
        cur = self.editor.textCursor()
        self._dirty_blocks.add(cur.blockNumber())
        self._commit_timer.start()
        if self._prefetch_timer.isActive():
            self._prefetch_timer.start()

    def _on_cursor_moved(self) -> None:
        if self._loading:
            return
        cur = self.editor.textCursor()
        new_block = cur.blockNumber()
        if new_block != self._active_block and self._dirty_blocks:
            self.commit_pending_edits()
        self._active_block = new_block
        self._update_style_buttons()
        self._update_style_review_bar()
        self._update_scene_break_bar()
        self._sync_preview_for_cursor()

    def _effective_cursor_format(self, cur: QTextCursor) -> QTextCharFormat:
        """Return the format of the first selected character (handling right-to-left selections)
        or the character at the cursor."""
        if cur.hasSelection():
            probe = QTextCursor(self.editor.document())
            probe.setPosition(min(cur.selectionStart() + 1, cur.selectionEnd()))
            return probe.charFormat()
        return cur.charFormat()

    def _update_style_buttons(self) -> None:
        fmt = self._effective_cursor_format(self.editor.textCursor())
        self.italic_btn.blockSignals(True)
        self.bold_btn.blockSignals(True)
        self.italic_btn.setChecked(fmt.fontItalic())
        self.bold_btn.setChecked(fmt.fontWeight() >= QFont.Weight.DemiBold)
        self.italic_btn.blockSignals(False)
        self.bold_btn.blockSignals(False)

    def _emit_prefetch_neighbors(self, page_number: int) -> None:
        if self.session.project is None:
            return
        self._pending_prefetch_page = page_number
        self._prefetch_timer.start()

    def _flush_prefetch(self) -> None:
        page_number = self._pending_prefetch_page
        self._pending_prefetch_page = None
        if self.session.project is None or page_number is None:
            return
        neighbors = [
            n
            for n in (page_number + 1, page_number - 1)
            if n not in self._pixmap_cache and self.session.project.page_by_number(n) is not None
        ]
        if neighbors:
            self.prefetch_pages_needed.emit(neighbors)

    @staticmethod
    def _span_pages(refs: list[tuple[int, str]]) -> list[int]:
        pages: list[int] = []
        for pnum, _wid in refs:
            if pnum not in pages:
                pages.append(pnum)
        return pages

    def _sync_preview_for_cursor(self) -> None:
        at = self._current_word()
        tok = self.session.word(*at)
        if tok is None:
            return
        span = self.session.style_span(*at)
        if span is not None:
            toks = span.tokens
            refs = token_word_refs(toks)
            span_pages = self._span_pages(refs)
            page_word_ids = [wid for pnum, wid in refs if pnum == tok.page_number]
            if not page_word_ids:
                page_word_ids = [tok.word_id]
            if len(span_pages) > 1:
                if tok.page_number == span_pages[0]:
                    cont = f"öbek devamı Sayfa {span_pages[1]}’te →"
                elif tok.page_number == span_pages[-1]:
                    cont = f"← Sayfa {span_pages[-2]}’den devam"
                else:
                    cont = f"← Sayfa {span_pages[0]}–{span_pages[-1]} arası devam →"
                label = f"PDF Sayfa Görüntüsü — Sayfa {tok.page_number} ({cont})"
            elif len(toks) > 1:
                label = f"PDF Sayfa Görüntüsü — Sayfa {tok.page_number} (öbek vurgulu: {len(toks)} kelime)"
            else:
                label = f"PDF Sayfa Görüntüsü — Sayfa {tok.page_number} (vurgulu: “{tok.text}”)"
        else:
            page_word_ids = [tok.word_id]
            label = f"PDF Sayfa Görüntüsü — Sayfa {tok.page_number} (vurgulu: “{tok.text}”)"

        self._highlighted_word_ids = page_word_ids
        self._highlighted_word_id = page_word_ids[0] if page_word_ids else tok.word_id
        self.preview_label.setText(label)
        if self._preview_page_num != tok.page_number:
            self._preview_page_num = tok.page_number
            cached = self._pixmap_cache.get(tok.page_number)
            if cached is not None:
                self._pixmap_cache.move_to_end(tok.page_number)
                page = self.session.project.page_by_number(tok.page_number) if self.session.project is not None else None
                self.preview.set_page_with_pixmap(page, cached, highlight_word_ids=page_word_ids)
                self._emit_prefetch_neighbors(tok.page_number)
            else:
                self.page_image_needed.emit(tok.page_number)
        else:
            self.preview.highlight_words(page_word_ids)

    def set_preview_page(self, page_number: int, image: np.ndarray, page: Page | None) -> None:
        pixmap = QPixmap.fromImage(gray_to_qimage(image))
        self._pixmap_cache[page_number] = pixmap
        self._pixmap_cache.move_to_end(page_number)
        while len(self._pixmap_cache) > _PIXMAP_CACHE_MAX:
            self._pixmap_cache.popitem(last=False)
        if page_number != self._preview_page_num:
            return
        self.preview.set_page_with_pixmap(
            page,
            pixmap,
            highlight_word_ids=self._highlighted_word_ids if self._highlighted_word_ids else None,
        )
        self._emit_prefetch_neighbors(page_number)

    def commit_pending_edits(self) -> bool:
        self._commit_timer.stop()
        blocks = [] if self._loading else sorted(self._dirty_blocks)
        self._dirty_blocks.clear()
        doc = self.editor.document()
        any_changed = False
        all_corrections: list[WordEditRecord] = []
        for number in blocks:
            block = doc.findBlockByNumber(number)
            corrections = self.session.commit_paragraph(number, extract_block_words(block)) if block.isValid() else None
            if corrections is not None:
                any_changed = True
                all_corrections.extend(corrections)
        if all_corrections:
            self.corrections_recorded.emit(all_corrections)
        return any_changed

    def toggle_inline_style(self, kind: str) -> None:
        if self.session.project is None or self._loading:
            return
        cur = self.editor.textCursor()
        if not cur.hasSelection():
            cur.select(QTextCursor.SelectionType.WordUnderCursor)
        if not cur.hasSelection():
            return
        fmt = QTextCharFormat()
        current_fmt = self._effective_cursor_format(cur)
        # Clear any pending-style marker so manual Ctrl+I / Ctrl+B becomes an approved style
        if current_fmt.hasProperty(_PROP_PENDING_STYLE) and current_fmt.property(_PROP_PENDING_STYLE):
            fmt.setProperty(_PROP_PENDING_STYLE, "")
            fmt.setUnderlineStyle(QTextCharFormat.UnderlineStyle.NoUnderline)
            fmt.clearBackground()
        if kind == "italic":
            fmt.setFontItalic(not current_fmt.fontItalic())
        else:
            is_bold = current_fmt.fontWeight() >= QFont.Weight.DemiBold
            fmt.setFontWeight(QFont.Weight.Normal if is_bold else QFont.Weight.Bold)

        start_block = self.editor.document().findBlock(cur.selectionStart()).blockNumber()
        end_block = self.editor.document().findBlock(cur.selectionEnd()).blockNumber()
        self._loading = True
        self.editor.blockSignals(True)
        cur.mergeCharFormat(fmt)
        self.editor.setTextCursor(cur)
        self.editor.blockSignals(False)
        self._loading = False
        for b in range(start_block, end_block + 1):
            self._dirty_blocks.add(b)
        self.commit_pending_edits()
        self._update_style_buttons()

    def _on_split_paragraph(self, block_idx: int, col: int) -> None:
        if self._loading:
            return
        self.commit_pending_edits()
        self._ensure_blocks_loaded(block_idx + 1)
        text = self.editor.document().findBlockByNumber(block_idx).text()
        if not self.session.split(block_idx, token_index_for_split(text, col)):
            return
        sec = self._current_section()
        assert sec is not None
        self._rendered_count += 1
        self._replace_blocks(block_idx, block_idx, sec.paragraphs[block_idx : block_idx + 2])
        self._restore_cursor(block_idx + 1, 0)
        self._active_block = block_idx + 1
        self._sync_preview_for_cursor()

    def _on_merge_paragraph(self, block_idx: int) -> None:
        sec = self._current_section()
        if self._loading or sec is None or not (0 < block_idx < len(sec.paragraphs)):
            return
        self.commit_pending_edits()
        self._ensure_blocks_loaded(block_idx + 1)
        join_col = len(sec.paragraphs[block_idx - 1].plain_text())
        if not self.session.merge_with_previous(block_idx):
            return
        self._rendered_count = max(0, self._rendered_count - 1)
        self._replace_blocks(block_idx - 1, block_idx, [sec.paragraphs[block_idx - 1]])
        self._restore_cursor(block_idx - 1, join_col)
        self._active_block = block_idx - 1
        self._sync_preview_for_cursor()

    def promote_current_line_to_chapter(self) -> bool:
        if self._loading:
            return False
        self.commit_pending_edits()
        if not self.session.make_chapter_title(*self._current_word()):
            return False
        self.load_project(self.session.project, section_index=self.session.index + 1)
        return True

    def jump_to_next_suspicious(self) -> bool:
        """Move to the next low-confidence word in the book (wrapping around)."""
        return self._jump_to_next(Item.SUSPICIOUS)

    def _jump_to_next(self, item: Item) -> bool:
        self.commit_pending_edits()
        cur = self.editor.textCursor()
        word = word_index_at_column(cur.block().text(), cur.positionInBlock())
        return self._show_place(self.session.find_next(item, cur.blockNumber(), word))

    def _show_place(self, place: Place | None) -> bool:
        if place is None:
            return False
        self.select_section(place.section)
        self._focus_word_range_in_editor(place.paragraph, place.start, place.end)
        return True

    def jump_to_suspect_chapter(self) -> bool:
        index = self.session.suspect_chapter()
        if index is None:
            return False
        self.select_section(index)
        self.title_edit.setFocus()
        self.title_edit.selectAll()
        return True

    def _focus_word_range_in_editor(self, block_idx: int, start_word_idx: int, end_word_idx: int) -> None:
        self._ensure_blocks_loaded(block_idx + 1)
        doc = self.editor.document()
        block = doc.findBlockByNumber(block_idx)
        if not block.isValid():
            return
        text = block.text()
        parts = text.split()
        if not parts:
            return
        lo = max(0, min(start_word_idx, len(parts) - 1))
        hi = max(lo, min(end_word_idx, len(parts) - 1))
        offset = 0
        sel_start: int | None = None
        sel_end: int | None = None
        for i, part in enumerate(parts):
            pos = text.find(part, offset)
            if i == lo:
                sel_start = pos
            if i == hi:
                sel_end = pos + len(part)
                break
            offset = pos + len(part)
        if sel_start is None or sel_end is None:
            return
        cur = self.editor.textCursor()
        cur.setPosition(block.position() + sel_start)
        cur.setPosition(block.position() + sel_end, QTextCursor.MoveMode.KeepAnchor)
        self.editor.setTextCursor(cur)
        self.editor.ensureCursorVisible()
        self._sync_preview_for_cursor()

    def _focus_word_in_editor(self, block_idx: int, word_idx: int) -> None:
        self._focus_word_range_in_editor(block_idx, word_idx, word_idx)

    def _after_command(self, pages: set[int]) -> None:
        self._update_pending_style_ui()
        self.model_changed.emit(pages)

    # ------------------------------------------------------------------
    # Inline pending-style review (Ctrl+Enter / Ctrl+Del / F4)
    # ------------------------------------------------------------------

    def pending_style_count(self) -> int:
        return self.session.style_counts()[0]

    def auto_approved_style_count(self) -> int:
        return self.session.style_counts()[1]

    def _update_pending_style_ui(self) -> None:
        count, auto_count = self.session.style_counts()
        self.pending_styles_btn.setText(f"Bekleyen Stil ({count})")
        self.pending_styles_btn.setEnabled(count > 0)
        self.approve_all_styles_btn.setEnabled(count > 0)
        self.show_auto_styles_btn.setText(f"Otomatik Onaylı ({auto_count})")
        self.show_auto_styles_btn.setEnabled(auto_count > 0)
        if auto_count == 0 and self.show_auto_styles_btn.isChecked():
            self.show_auto_styles_btn.setChecked(False)

    def _on_toggle_auto_styles_filter(self, checked: bool) -> None:
        if checked:
            self.jump_to_next_auto_style()
        self._update_style_review_bar()

    def _jump_to_next_review_style(self) -> bool:
        if self.show_auto_styles_btn.isChecked():
            return self.jump_to_next_auto_style()
        return self.jump_to_next_pending_style()

    def _update_style_review_bar(self) -> None:
        span = self.session.style_span(*self._current_word())
        if span is None:
            self.complete_sentence_style_btn.setVisible(False)
            self.style_review_bar.setVisible(False)
            return
        style_name = STYLE_NAMES.get(span.style, "Stil")
        span_pages = self._span_pages(token_word_refs(span.tokens))
        page_note = f" · Sayfa {span_pages[0]}–{span_pages[-1]}" if len(span_pages) > 1 else ""
        full_phrase = " ".join(t.text for t in span.tokens)
        display_text = full_phrase if len(full_phrase) <= 360 else full_phrase[:357] + "…"
        self.style_bar_label.setToolTip(full_phrase)
        if span.auto:
            self.style_bar_label.setText(f"Otomatik onaylandı ({style_name}{page_note}): “{display_text}”")
            self.approve_style_btn.setText("✓ Kalıcı Onayla (Ctrl+Enter)")
            self.next_style_btn.setText("Sonraki otomatik (F4)" if self.show_auto_styles_btn.isChecked() else "Sonraki (F4)")
        else:
            self.style_bar_label.setText(f"Onay bekliyor ({style_name}{page_note}): “{display_text}”")
            self.approve_style_btn.setText("✓ Onayla (Ctrl+Enter)")
            self.next_style_btn.setText("Sonraki (F4)")

        plan = self.session.sentence_plan(span)
        if plan.changes:
            self.complete_sentence_style_btn.setText(f"Cümlenin Tamamını {style_name} Yap ve Onayla")
            parts: list[str] = []
            if plan.newly_styled:
                parts.append(f"{style_name} yapılacak: " + ", ".join(f"“{w}”" for w in plan.newly_styled))
            if plan.extra_approved:
                parts.append("Onaylanacak diğer kelimeler: " + ", ".join(f"“{w}”" for w in plan.extra_approved))
            self.complete_sentence_style_btn.setToolTip("\n".join(parts))
            self.complete_sentence_style_btn.setVisible(True)
        else:
            self.complete_sentence_style_btn.setVisible(False)
        self.style_review_bar.setVisible(True)

    def _decide_current_style(self, decide: Callable[[StyleSpan], bool]) -> bool:
        if self._loading:
            return False
        self.commit_pending_edits()
        span = self.session.style_span(*self._current_word())
        if span is None or not decide(span):
            return False
        sec = self._current_section()
        assert sec is not None
        rebuilt = sec.paragraphs[span.paragraph]
        self._replace_blocks(span.paragraph, span.paragraph, [rebuilt])
        self._focus_word_in_editor(span.paragraph, min(span.start, max(0, len(rebuilt.tokens) - 1)))
        self._update_pending_style_ui()
        if span.auto:
            self._jump_to_next_review_style()
        else:
            self.jump_to_next_pending_style()
        return True

    def approve_current_pending_style(self) -> bool:
        return self._decide_current_style(lambda span: self.session.decide_style(span, StyleStatus.APPROVED))

    def approve_sentence_style(self) -> bool:
        return self._decide_current_style(self.session.complete_sentence)

    def reject_current_pending_style(self) -> bool:
        return self._decide_current_style(lambda span: self.session.decide_style(span, StyleStatus.REJECTED))

    def approve_all_pending_styles(self) -> int:
        if self._loading:
            return 0
        self.commit_pending_edits()
        count = self.session.approve_all_pending()
        if count:
            self.refresh_current_section()
        else:
            self._update_pending_style_ui()
        return count

    def jump_to_next_auto_style(self) -> bool:
        return self._jump_to_next_style(Item.AUTO_STYLE)

    def jump_to_next_pending_style(self) -> bool:
        return self._jump_to_next_style(Item.PENDING_STYLE)

    def _jump_to_next_style(self, item: Item) -> bool:
        found = self._jump_to_next(item)
        self._update_style_review_bar()
        return found

    def _update_scene_break_bar(self) -> None:
        para = self.session.scene_break(self.editor.textCursor().blockNumber())
        if para is None:
            self.scene_break_bar.setVisible(False)
            return
        if para.kind == "possible_gap":
            self.scene_break_label.setText("Olası sahne geçişi (sayfa sınırı)")
            self.add_scene_break_btn.setVisible(True)
            self.remove_scene_break_btn.setText("✕ Yoksay")
        else:
            self.scene_break_label.setText("Sahne geçişi")
            self.add_scene_break_btn.setVisible(False)
            self.remove_scene_break_btn.setText("✕ Sahne Geçişini Kaldır")
        self.scene_break_bar.setVisible(True)

    def _set_current_scene_break(self, value: SceneBreak) -> bool:
        if self._loading:
            return False
        self.commit_pending_edits()
        number = self.editor.textCursor().blockNumber()
        if not self.session.set_scene_break(number, value):
            return False
        self.refresh_current_section(keep_block=number, keep_col=0)
        return True

    def accept_current_scene_break(self) -> bool:
        return self._set_current_scene_break(SceneBreak.FORCED_ON)

    def dismiss_current_scene_break(self) -> bool:
        return self._set_current_scene_break(SceneBreak.FORCED_OFF)

    def _on_preview_page_step(self, step: int) -> None:
        if self.session.project is None or self._preview_page_num is None:
            return
        target = self._preview_page_num + step
        page = self.session.project.page_by_number(target)
        if page is None:
            return
        self._preview_page_num = target
        self._highlighted_word_id = None
        self._highlighted_word_ids = []
        self.preview_label.setText(f"PDF Sayfa Görüntüsü — Sayfa {target}")
        cached = self._pixmap_cache.get(target)
        if cached is not None:
            self._pixmap_cache.move_to_end(target)
            self.preview.set_page_with_pixmap(page, cached, None)
            vbar = self.preview.verticalScrollBar()
            vbar.setValue(vbar.minimum() if step > 0 else vbar.maximum())
            self._emit_prefetch_neighbors(target)
        else:
            self.page_image_needed.emit(target)

    def jump_to_word_id(self, page_number: int, word_id: str) -> bool:
        """Move the text editor cursor to the token corresponding to ``(page_number, word_id)``."""
        self.commit_pending_edits()
        if not self._show_place(self.session.find_word(page_number, word_id)):
            return False
        self._update_style_review_bar()
        self.editor.setFocus()
        return True
