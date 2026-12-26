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
    QUndoStack,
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

from ..models import LineRole, Page, Project, SceneBreak, Source, Style, StyleStatus, Word
from ..names import SafeWordFilter, build_safe_word_filter
from ..style_detector import collect_style_boxes, excluded_style_pages
from ..text_editor_sync import (
    EditableParagraph,
    EditableSection,
    EditableToken,
    LineRef,
    SectionMeta,
    WordEditRecord,
    build_section_index,
    build_single_editable_section,
    count_section_style_spans,
    diff_paragraph_tokens,
    make_line_chapter_title,
    merge_editable_paragraphs,
    rebuild_paragraph_tokens,
    split_editable_paragraph,
)
from ..text_flow import is_generic_or_suspect_chapter
from ..turkish import WordList, nfc, tr_lower
from .page_view import PageView, gray_to_qimage
from .undo_commands import (
    ParagraphEditCommand,
    RenameChapterCommand,
    SetSceneBreakCommand,
    StyleChange,
    StyleDecisionCommand,
)

_PROP_PENDING_STYLE = int(QTextFormat.Property.UserProperty) + 1
_PROP_AUTO_STYLE = int(QTextFormat.Property.UserProperty) + 2
_AUTO_STYLE_UNDERLINE = QColor(95, 200, 165, 170)
_AUTO_STYLE_BG = QColor(32, 66, 56, 90)
_STYLE_TR_NAMES: dict[Style, str] = {
    Style.ITALIC: "İtalik",
    Style.BOLD: "Kalın",
    Style.BOLD_ITALIC: "Kalın İtalik",
}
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
        undo_stack: QUndoStack,
        get_wordlist: Callable[[], WordList],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setStyleSheet(_EDITOR_CSS)
        self._undo_stack = undo_stack
        self._get_wordlist = get_wordlist
        self._project: Project | None = None
        self._section_metas: list[SectionMeta] = []
        self._section_cache: dict[int, EditableSection] = {}
        self._section_style_counts: dict[int, tuple[int, int]] = {}
        self._page_to_sections: dict[int, list[int]] = {}
        self._page_by_num: dict[int, Page] = {}
        self._excluded_style_pages_cache: set[int] = set()
        self._chapter_start_ids_cache: frozenset[str] = frozenset()
        self._body_h: float = 36.0
        self._margins: tuple[float, float] = (0.0, 0.0)
        self._section_index = 0
        self._low_conf = 70.0
        self._safe_filter: SafeWordFilter = SafeWordFilter()
        self._external_safe_filter = False
        self._loading = False
        self._applying_own_push = False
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
        self.prev_ch_btn.clicked.connect(lambda: self.select_section(self._section_index - 1))
        self.next_ch_btn = QPushButton("▶")
        self.next_ch_btn.setObjectName("tool_btn")
        self.next_ch_btn.setFixedWidth(34)
        self.next_ch_btn.setToolTip("Sonraki bölüm")
        self.next_ch_btn.clicked.connect(lambda: self.select_section(self._section_index + 1))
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
        self.preview.is_suspicious_word = self._is_word_suspicious
        self.preview.set_zoom_controls_visible(True)
        self.preview.page_step_requested.connect(self._on_preview_page_step)
        self.preview.word_clicked.connect(self.jump_to_word_id)
        rl.addWidget(self.preview, 1)

        self.splitter.addWidget(left)
        self.splitter.addWidget(right)
        self.splitter.setSizes([700, 520])
        root.addWidget(self.splitter, 1)

        self._undo_stack.canUndoChanged.connect(self._sync_undo_buttons)
        self._undo_stack.canRedoChanged.connect(self._sync_undo_buttons)
        self._undo_stack.undoTextChanged.connect(self._sync_undo_buttons)
        self._undo_stack.redoTextChanged.connect(self._sync_undo_buttons)
        self._sync_undo_buttons()

    def _sync_undo_buttons(self, *_args: Any) -> None:
        try:
            self.undo_btn.setEnabled(self._undo_stack.canUndo())
            self.redo_btn.setEnabled(self._undo_stack.canRedo())
            ut = self._undo_stack.undoText()
            rt = self._undo_stack.redoText()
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

    @staticmethod
    def _paragraph_line_refs(para: EditableParagraph) -> list[LineRef]:
        refs: list[LineRef] = []
        seen: set[LineRef] = set()
        for ref in para.line_refs:
            if ref not in seen:
                seen.add(ref)
                refs.append(ref)
        for tok in para.tokens:
            ref = (tok.page_number, tok.line_id)
            if ref not in seen:
                seen.add(ref)
                refs.append(ref)
            if tok.hyphen_second is not None:
                href = (tok.hyphen_second[0], tok.hyphen_second[1])
                if href not in seen:
                    seen.add(href)
                    refs.append(href)
            if tok.dropcap_ref is not None:
                dref = (tok.dropcap_ref[0], tok.dropcap_ref[1])
                if dref not in seen:
                    seen.add(dref)
                    refs.append(dref)
        return refs

    def set_low_conf(self, threshold: float) -> None:
        self._low_conf = threshold
        self.preview.low_conf = threshold

    def set_safe_word_filter(self, safe_filter: SafeWordFilter | None) -> None:
        if safe_filter is None:
            self._external_safe_filter = False
            self._safe_filter = build_safe_word_filter(self._project) if self._project is not None else SafeWordFilter()
        else:
            self._external_safe_filter = True
            self._safe_filter = safe_filter

    def _is_word_suspicious(self, word: Word) -> bool:
        return self._safe_filter.is_suspicious(word, self._low_conf)

    def _is_token_suspicious(self, tok: EditableToken) -> bool:
        if tok.source is Source.MANUAL or tok.conf >= self._low_conf:
            return False
        return not self._safe_filter.is_known(tok.text)

    def _get_section(self, index: int) -> EditableSection | None:
        if self._project is None or not (0 <= index < len(self._section_metas)):
            return None
        cached = self._section_cache.get(index)
        if cached is not None:
            return cached
        meta = self._section_metas[index]
        sec = build_single_editable_section(
            self._project,
            self._get_wordlist(),
            meta,
            body_h=self._body_h,
            margins=self._margins,
        )
        self._section_cache[index] = sec
        return sec

    def load_project(self, project: Project | None, *, section_index: int | None = None) -> None:
        self._commit_timer.stop()
        self._chunk_timer.stop()
        self._prefetch_timer.stop()
        self._pending_prefetch_page = None
        self._dirty_blocks.clear()
        self._project = project
        self._section_metas = []
        self._section_cache.clear()
        self._pixmap_cache.clear()
        self._section_style_counts.clear()
        self._page_to_sections.clear()
        self._page_by_num.clear()
        self._excluded_style_pages_cache.clear()
        self._chapter_start_ids_cache = frozenset()
        self._rendered_count = 0
        self._preview_page_num = None
        self._highlighted_word_id = None
        self._highlighted_word_ids = []
        if project is None:
            self._safe_filter = SafeWordFilter()
            self._render_empty()
            return
        if not self._external_safe_filter:
            self._safe_filter = build_safe_word_filter(project)
        self._section_metas, self._body_h, self._margins = build_section_index(project)
        self._rebuild_section_lookup()
        self._populate_chapter_combo()
        self._update_pending_style_ui()
        if not self._section_metas:
            self._render_empty("Henüz taranmış metin yok.")
            return
        target = self._section_index if section_index is None else section_index
        target = max(0, min(target, len(self._section_metas) - 1))
        self.select_section(target, force=True)

    def refresh_current_section(self, *, keep_block: int | None = None, keep_col: int | None = None) -> None:
        if self._project is None:
            return
        cur = self.editor.textCursor()
        block_num = cur.blockNumber() if keep_block is None else keep_block
        col = cur.positionInBlock() if keep_col is None else keep_col
        self._commit_timer.stop()
        self._chunk_timer.stop()
        self._dirty_blocks.clear()

        if not self._section_metas or len(self._project.chapters) != sum(
            1 for m in self._section_metas if m.chapter_index is not None
        ):
            self._section_metas, self._body_h, self._margins = build_section_index(self._project)
            self._section_cache.clear()
            self._rebuild_section_lookup()
            self._populate_chapter_combo()
        else:
            self._section_cache.pop(self._section_index, None)

        if not self._section_metas:
            self._render_empty("Henüz taranmış metin yok.")
            return
        self._section_index = max(0, min(self._section_index, len(self._section_metas) - 1))
        self.select_section(self._section_index, force=True)
        self._restore_cursor(block_num, col)
        self._invalidate_page_style_counts()
        self._update_pending_style_ui()
        self._update_style_review_bar()
        self._update_scene_break_bar()

    def _populate_chapter_combo(self) -> None:
        self.chapter_combo.blockSignals(True)
        self.chapter_combo.clear()
        for idx, meta in enumerate(self._section_metas):
            prefix = "  " if meta.level >= 2 else ""
            mark = " ⚠" if is_generic_or_suspect_chapter(meta.title) else ""
            label = f"{prefix}{meta.title or f'Bölüm {idx + 1}'}{mark}"
            self.chapter_combo.addItem(label)
        if 0 <= self._section_index < self.chapter_combo.count():
            self.chapter_combo.setCurrentIndex(self._section_index)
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
        if not self._section_metas:
            return
        index = max(0, min(index, len(self._section_metas) - 1))
        if not force:
            self.commit_pending_edits()
            if index == self._section_index:
                return
        self._section_index = index
        self.chapter_combo.blockSignals(True)
        self.chapter_combo.setCurrentIndex(index)
        self.chapter_combo.blockSignals(False)
        self.prev_ch_btn.setEnabled(index > 0)
        self.next_ch_btn.setEnabled(index < len(self._section_metas) - 1)
        sec = self._get_section(index)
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
            is_low = self._is_token_suspicious(tok)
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
        return self._get_section(self._section_index)

    def _current_token(self) -> tuple[EditableParagraph, int, EditableToken] | None:
        sec = self._current_section()
        if sec is None:
            return None
        cur = self.editor.textCursor()
        if cur.hasSelection():
            block = self.editor.document().findBlock(cur.selectionStart())
            b_idx = block.blockNumber()
            col = cur.selectionStart() - block.position()
        else:
            block = cur.block()
            b_idx = cur.blockNumber()
            col = cur.positionInBlock()
        if not (0 <= b_idx < len(sec.paragraphs)):
            return None
        para = sec.paragraphs[b_idx]
        if para.kind != "paragraph" or not para.tokens:
            return None
        w_idx = word_index_at_column(block.text(), col)
        w_idx = max(0, min(w_idx, len(para.tokens) - 1))
        return para, w_idx, para.tokens[w_idx]

    def _on_chapter_combo(self, index: int) -> None:
        if not self._loading and index >= 0:
            self.select_section(index)

    def _on_back(self) -> None:
        self.commit_pending_edits()
        self.back_requested.emit()

    def _on_title_edited(self) -> None:
        sec = self._current_section()
        if self._project is None or sec is None or sec.chapter_index is None:
            return
        new_title = nfc(self.title_edit.text().strip())
        if not new_title or new_title == sec.title:
            self.title_edit.setText(sec.title)
            return
        self._push_command(
            RenameChapterCommand(
                self._project,
                sec.chapter_index,
                new_title,
                on_change=lambda pages: self._after_command(pages),
            )
        )
        sec.title = new_title
        old_meta = self._section_metas[self._section_index]
        self._section_metas[self._section_index] = SectionMeta(
            chapter_index=old_meta.chapter_index,
            title=new_title,
            level=old_meta.level,
            start_line_id=old_meta.start_line_id,
            page_numbers=old_meta.page_numbers,
        )
        self._populate_chapter_combo()

    def _push_command(self, cmd: Any) -> None:
        self._applying_own_push = True
        try:
            self._undo_stack.push(cmd)
        finally:
            self._applying_own_push = False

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
        if self._project is None:
            return
        self._pending_prefetch_page = page_number
        self._prefetch_timer.start()

    def _flush_prefetch(self) -> None:
        page_number = self._pending_prefetch_page
        self._pending_prefetch_page = None
        if self._project is None or page_number is None:
            return
        neighbors = [
            n
            for n in (page_number + 1, page_number - 1)
            if n not in self._pixmap_cache and self._project.page_by_number(n) is not None
        ]
        if neighbors:
            self.prefetch_pages_needed.emit(neighbors)

    @staticmethod
    def _span_word_refs(tokens: list[EditableToken]) -> list[tuple[int, str]]:
        refs: list[tuple[int, str]] = []
        seen: set[tuple[int, str]] = set()
        for tok in tokens:
            for item in (
                (tok.page_number, tok.word_id),
                (tok.hyphen_second[0], tok.hyphen_second[2]) if tok.hyphen_second is not None else None,
                (tok.dropcap_ref[0], tok.dropcap_ref[2]) if tok.dropcap_ref is not None else None,
            ):
                if item is not None and item not in seen:
                    seen.add(item)
                    refs.append(item)
        return refs

    @staticmethod
    def _span_pages(refs: list[tuple[int, str]]) -> list[int]:
        pages: list[int] = []
        for pnum, _wid in refs:
            if pnum not in pages:
                pages.append(pnum)
        return pages

    def _sync_preview_for_cursor(self) -> None:
        hit = self._current_token()
        if hit is None:
            return
        _para, _w_idx, tok = hit
        span = self._current_pending_span() or self._current_auto_approved_span()
        if span is not None:
            _b, _s, _e, _st, toks = span
            refs = self._span_word_refs(toks)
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
                page = self._project.page_by_number(tok.page_number) if self._project is not None else None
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
        if self._loading or self._project is None or not self._dirty_blocks:
            self._dirty_blocks.clear()
            return False
        sec = self._current_section()
        if sec is None:
            self._dirty_blocks.clear()
            return False

        blocks_to_sync = sorted(self._dirty_blocks)
        self._dirty_blocks.clear()
        doc = self.editor.document()
        any_changed = False
        all_corrections: list[WordEditRecord] = []
        wl = self._get_wordlist()

        for b_idx in blocks_to_sync:
            if not (0 <= b_idx < len(sec.paragraphs)):
                continue
            para = sec.paragraphs[b_idx]
            if para.kind != "paragraph":
                continue
            block = doc.findBlockByNumber(b_idx)
            if not block.isValid():
                continue
            new_words = extract_block_words(block)
            if not new_words:
                continue
            line_refs = self._paragraph_line_refs(para)
            if not line_refs:
                continue

            holder: list[WordEditRecord] = []

            def _mutate(
                p: EditableParagraph = para,
                nw: list[tuple[str, Style]] = new_words,
                out: list[WordEditRecord] = holder,
            ) -> set[int]:
                assert self._project is not None
                res = diff_paragraph_tokens(self._project, p, nw)
                out.extend(res.corrections)
                return res.affected_pages if res.changed else set()

            cmd = ParagraphEditCommand.capture_lines(
                self._project,
                line_refs,
                "Metin düzenle",
                _mutate,
                on_change=lambda pages: self._after_command(pages),
            )
            if cmd is not None:
                self._push_command(cmd)
                sec.paragraphs[b_idx] = rebuild_paragraph_tokens(self._project, para, wl)
                all_corrections.extend(holder)
                any_changed = True

        if all_corrections:
            self.corrections_recorded.emit(all_corrections)
        return any_changed

    def toggle_inline_style(self, kind: str) -> None:
        if self._project is None or self._loading:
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
        if self._project is None or self._loading:
            return
        self.commit_pending_edits()
        self._ensure_blocks_loaded(block_idx + 1)
        sec = self._current_section()
        if sec is None or not (0 <= block_idx < len(sec.paragraphs)):
            return
        para = sec.paragraphs[block_idx]
        if para.kind != "paragraph" or not para.tokens:
            return
        block = self.editor.document().findBlockByNumber(block_idx)
        split_idx = token_index_for_split(block.text(), col)
        if split_idx <= 0 or split_idx >= len(para.tokens):
            return
        line_refs = self._paragraph_line_refs(para)
        split_out: list[tuple[EditableParagraph, EditableParagraph]] = []

        def _mutate() -> set[int]:
            assert self._project is not None
            res = split_editable_paragraph(self._project, para, split_idx)
            if res is None:
                return set()
            split_out.append((res[0], res[1]))
            return res[2]

        cmd = ParagraphEditCommand.capture_lines(
            self._project,
            line_refs,
            "Paragrafı böl",
            _mutate,
            on_change=lambda pages: self._after_command(pages),
        )
        if cmd is not None and split_out:
            left_para, right_para = split_out[0]
            self._push_command(cmd)
            sec.paragraphs[block_idx : block_idx + 1] = [left_para, right_para]
            self._rendered_count += 1
            self._replace_blocks(block_idx, block_idx, [left_para, right_para])
            self._restore_cursor(block_idx + 1, 0)
            self._active_block = block_idx + 1
            self._sync_preview_for_cursor()

    def _on_merge_paragraph(self, block_idx: int) -> None:
        if self._project is None or self._loading or block_idx <= 0:
            return
        self.commit_pending_edits()
        self._ensure_blocks_loaded(block_idx + 1)
        sec = self._current_section()
        if sec is None or not (0 < block_idx < len(sec.paragraphs)):
            return
        prev_para = sec.paragraphs[block_idx - 1]
        para = sec.paragraphs[block_idx]
        if para.kind != "paragraph" or not para.tokens or prev_para.kind != "paragraph":
            return
        line_refs = self._paragraph_line_refs(prev_para) + self._paragraph_line_refs(para)
        wl = self._get_wordlist()
        merge_out: list[EditableParagraph] = []

        def _mutate() -> set[int]:
            assert self._project is not None
            res = merge_editable_paragraphs(self._project, prev_para, para, wl)
            if res is None:
                return set()
            merge_out.append(res[0])
            return res[1]

        cmd = ParagraphEditCommand.capture_lines(
            self._project,
            line_refs,
            "Paragrafı öncekiyle birleştir",
            _mutate,
            on_change=lambda pages: self._after_command(pages),
        )
        if cmd is not None and merge_out:
            merged_para = merge_out[0]
            join_col = len(prev_para.plain_text())
            self._push_command(cmd)
            sec.paragraphs[block_idx - 1 : block_idx + 1] = [merged_para]
            self._rendered_count = max(0, self._rendered_count - 1)
            self._replace_blocks(block_idx - 1, block_idx, [merged_para])
            self._restore_cursor(block_idx - 1, join_col)
            self._active_block = block_idx - 1
            self._sync_preview_for_cursor()

    def promote_current_line_to_chapter(self) -> bool:
        if self._project is None or self._loading:
            return False
        self.commit_pending_edits()
        hit = self._current_token()
        if hit is None:
            return False
        _para, _w_idx, tok = hit
        cmd = ParagraphEditCommand.capture(
            self._project,
            {tok.page_number},
            "Bölüm başlığı yap",
            lambda: make_line_chapter_title(self._project, tok.page_number, tok.line_id)[1],  # type: ignore[arg-type]
            include_chapters=True,
            on_change=lambda pages: self._after_command(pages),
        )
        if cmd is None:
            return False
        self._push_command(cmd)
        self.load_project(self._project, section_index=self._section_index + 1)
        return True

    def _section_has_suspicious(self, meta: SectionMeta) -> bool:
        if self._project is None:
            return False
        for pnum in meta.page_numbers:
            page = self._project.page_by_number(pnum)
            if page is None:
                continue
            for line in page.lines:
                for w in line.words:
                    if self._is_word_suspicious(w):
                        return True
        return False

    def jump_to_next_suspicious(self) -> bool:
        """Move to the next low-confidence word in the book (wrapping around)."""
        if self._project is None or not self._section_metas:
            return False
        self.commit_pending_edits()
        cur = self.editor.textCursor()
        cur_sec = self._section_index
        cur_blk = cur.blockNumber()
        cur_w = word_index_at_column(cur.block().text(), cur.positionInBlock())

        n_secs = len(self._section_metas)
        order = list(range(cur_sec, n_secs)) + list(range(0, cur_sec + 1))
        for pass_idx, s_idx in enumerate(order):
            meta = self._section_metas[s_idx]
            if not self._section_has_suspicious(meta):
                continue
            sec = self._get_section(s_idx)
            if sec is None:
                continue
            is_first_pass_cur = pass_idx == 0 and s_idx == cur_sec
            for p_idx, para in enumerate(sec.paragraphs):
                if para.kind != "paragraph":
                    continue
                for w_idx, tok in enumerate(para.tokens):
                    if self._is_token_suspicious(tok):
                        if is_first_pass_cur and (p_idx, w_idx) <= (cur_blk, cur_w):
                            continue
                        self.select_section(s_idx)
                        self._focus_word_in_editor(p_idx, w_idx)
                        return True
        return False

    def jump_to_suspect_chapter(self) -> bool:
        for idx, meta in enumerate(self._section_metas):
            if is_generic_or_suspect_chapter(meta.title):
                self.select_section(idx)
                self.title_edit.setFocus()
                self.title_edit.selectAll()
                return True
        return False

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
        self._invalidate_page_style_counts(pages)
        self._update_pending_style_ui()
        self.model_changed.emit(pages)

    # ------------------------------------------------------------------
    # Inline pending-style review (Ctrl+Enter / Ctrl+Del / F4)
    # ------------------------------------------------------------------

    def _rebuild_section_lookup(self) -> None:
        self._section_style_counts.clear()
        self._page_to_sections.clear()
        for s_idx, meta in enumerate(self._section_metas):
            for pnum in meta.page_numbers:
                self._page_to_sections.setdefault(pnum, []).append(s_idx)
        if self._project is not None:
            self._page_by_num = {p.number: p for p in self._project.pages}
            self._excluded_style_pages_cache = excluded_style_pages(self._project)
            self._chapter_start_ids_cache = frozenset(ch.start_line_id for ch in self._project.chapters)
        else:
            self._page_by_num.clear()
            self._excluded_style_pages_cache = set()
            self._chapter_start_ids_cache = frozenset()

    def _invalidate_page_style_counts(self, pages: set[int] | None = None) -> None:
        if pages is None:
            self._rebuild_section_lookup()
            return
        for pnum in pages:
            for s_idx in self._page_to_sections.get(pnum, ()):
                self._section_style_counts.pop(s_idx, None)

    def _section_counts(self, s_idx: int) -> tuple[int, int]:
        if self._project is None or not (0 <= s_idx < len(self._section_metas)):
            return 0, 0
        cached = self._section_style_counts.get(s_idx)
        if cached is None:
            cached = count_section_style_spans(
                self._project,
                self._section_metas[s_idx],
                body_h=self._body_h,
                margins=self._margins,
                excluded_pages=self._excluded_style_pages_cache,
                chapter_start_ids=self._chapter_start_ids_cache,
                page_by_num=self._page_by_num,
            )
            self._section_style_counts[s_idx] = cached
        return cached

    def _style_run_counts(self) -> tuple[int, int]:
        """Count (pending, auto_approved_body) paragraph-merged spans using an incremental per-section cache."""
        if self._project is None:
            return 0, 0
        pending_total = 0
        auto_total = 0
        for s_idx in range(len(self._section_metas)):
            p_cnt, a_cnt = self._section_counts(s_idx)
            pending_total += p_cnt
            auto_total += a_cnt
        return pending_total, auto_total

    def pending_style_count(self) -> int:
        """Count pending italic/bold/bold-italic runs without allocating StyleBox/BBox objects."""
        return self._style_run_counts()[0]

    def auto_approved_style_count(self) -> int:
        """Count auto-approved italic/bold/bold-italic body runs shown in the editor."""
        return self._style_run_counts()[1]

    def _update_pending_style_ui(self) -> None:
        count, auto_count = self._style_run_counts()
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

    def _current_pending_span(self) -> tuple[int, int, int, Style, list[EditableToken]] | None:
        hit = self._current_token()
        if hit is None:
            return None
        para, w_idx, tok = hit
        excluded = self._excluded_style_pages_cache
        if tok.pending_style is None or tok.page_number in excluded:
            return None
        target_style = tok.pending_style
        start = w_idx
        while (
            start > 0
            and para.tokens[start - 1].pending_style is target_style
            and para.tokens[start - 1].page_number not in excluded
        ):
            start -= 1
        end = w_idx
        while (
            end + 1 < len(para.tokens)
            and para.tokens[end + 1].pending_style is target_style
            and para.tokens[end + 1].page_number not in excluded
        ):
            end += 1
        cur = self.editor.textCursor()
        block_idx = self.editor.document().findBlock(cur.selectionStart()).blockNumber() if cur.hasSelection() else cur.blockNumber()
        return block_idx, start, end, target_style, para.tokens[start : end + 1]

    def _current_auto_approved_span(self) -> tuple[int, int, int, Style, list[EditableToken]] | None:
        hit = self._current_token()
        if hit is None:
            return None
        para, w_idx, tok = hit
        excluded = self._excluded_style_pages_cache
        if not tok.auto_approved or tok.style is Style.NORMAL or tok.page_number in excluded:
            return None
        target_style = tok.style
        start = w_idx
        while (
            start > 0
            and para.tokens[start - 1].auto_approved
            and para.tokens[start - 1].style is target_style
            and para.tokens[start - 1].page_number not in excluded
        ):
            start -= 1
        end = w_idx
        while (
            end + 1 < len(para.tokens)
            and para.tokens[end + 1].auto_approved
            and para.tokens[end + 1].style is target_style
            and para.tokens[end + 1].page_number not in excluded
        ):
            end += 1
        cur = self.editor.textCursor()
        block_idx = self.editor.document().findBlock(cur.selectionStart()).blockNumber() if cur.hasSelection() else cur.blockNumber()
        return block_idx, start, end, target_style, para.tokens[start : end + 1]

    @staticmethod
    def _enclosing_quote_or_sentence_bounds(
        tokens: list[EditableToken],
        span_start: int,
        span_end: int,
    ) -> tuple[int, int]:
        """Return ``(lo, hi)`` inclusive bounds of the enclosing quote (``“…”`` / ``«…»``)
        or sentence around ``span_start..span_end`` within a single paragraph."""
        open_q = ("“", "«")
        close_q = ("”", "»")
        q_start: int | None = None
        for idx, tok in enumerate(tokens):
            txt = tok.text.strip()
            starts_open = txt.startswith(open_q)
            ends_close = txt.endswith(close_q)
            if q_start is None:
                if starts_open:
                    if ends_close and len(txt) >= 2:
                        if idx <= span_start and span_end <= idx:
                            return idx, idx
                    else:
                        q_start = idx
            elif ends_close:
                if q_start <= span_start and span_end <= idx:
                    return q_start, idx
                q_start = None
        if q_start is not None and q_start <= span_start:
            return q_start, len(tokens) - 1

        def _ends_sentence(text: str) -> bool:
            core = text.rstrip("”’\"'»)]")
            return bool(core) and core[-1] in ".!?…"

        lo = span_start
        while lo > 0 and not _ends_sentence(tokens[lo - 1].text):
            lo -= 1
        hi = span_end
        while hi + 1 < len(tokens) and not _ends_sentence(tokens[hi].text):
            hi += 1
        return lo, hi

    def _sentence_completion_plan(
        self,
        para: EditableParagraph,
        span_start: int,
        span_end: int,
        target_style: Style,
    ) -> tuple[list[StyleChange], list[str], list[str]]:
        """Collect changes to unify and approve all eligible words between same-style
        pending/auto spans within the enclosing quote or sentence."""
        if self._project is None or not para.tokens:
            return [], [], []
        excluded = self._excluded_style_pages_cache
        lo, hi = self._enclosing_quote_or_sentence_bounds(para.tokens, span_start, span_end)
        same_style_indices = [
            i
            for i in range(lo, hi + 1)
            if para.tokens[i].page_number not in excluded
            and (
                para.tokens[i].pending_style is target_style
                or (para.tokens[i].auto_approved and para.tokens[i].style is target_style)
            )
        ]
        if not same_style_indices:
            return [], [], []
        first_idx = same_style_indices[0]
        last_idx = same_style_indices[-1]
        if first_idx == span_start and last_idx == span_end:
            return [], [], []

        changes: list[StyleChange] = []
        newly_styled: list[str] = []
        extra_approved: list[str] = []
        seen: set[tuple[int, str]] = set()

        for idx in range(first_idx, last_idx + 1):
            tok = para.tokens[idx]
            if tok.page_number in excluded:
                continue
            in_current = span_start <= idx <= span_end
            refs: list[tuple[int, str]] = [(tok.page_number, tok.word_id)]
            if tok.hyphen_second is not None:
                refs.append((tok.hyphen_second[0], tok.hyphen_second[2]))
            if tok.dropcap_ref is not None:
                refs.append((tok.dropcap_ref[0], tok.dropcap_ref[2]))
            tok_newly_styled = False
            tok_extra_approved = False
            for pnum, wid in refs:
                if (pnum, wid) in seen or pnum in excluded:
                    continue
                seen.add((pnum, wid))
                page = self._project.page_by_number(pnum)
                word = page.word_by_id(wid) if page is not None else None
                if word is None:
                    continue
                if word.style_status is StyleStatus.REJECTED:
                    continue
                if word.style_status is StyleStatus.APPROVED and not word.style_auto and word.style is not target_style:
                    continue
                if word.style is target_style and word.style_status is StyleStatus.APPROVED and not word.style_auto:
                    continue
                if word.style is Style.NORMAL:
                    tok_newly_styled = True
                elif not in_current:
                    tok_extra_approved = True
                changes.append(
                    StyleChange(
                        pnum,
                        wid,
                        word.style,
                        word.style_status,
                        target_style,
                        StyleStatus.APPROVED,
                        old_auto=word.style_auto,
                        new_auto=False,
                    )
                )
            if tok_newly_styled:
                newly_styled.append(tok.text)
            elif tok_extra_approved:
                extra_approved.append(tok.text)

        if not newly_styled and not extra_approved:
            return [], [], []
        return changes, newly_styled, extra_approved

    def _update_style_review_bar(self) -> None:
        span = self._current_pending_span()
        is_auto = False
        if span is None:
            span = self._current_auto_approved_span()
            is_auto = span is not None
        if span is None:
            self.complete_sentence_style_btn.setVisible(False)
            self.style_review_bar.setVisible(False)
            return
        b_idx, s_w, e_w, pstyle, toks = span
        style_name = _STYLE_TR_NAMES.get(pstyle, "Stil")
        refs = self._span_word_refs(toks)
        span_pages = self._span_pages(refs)
        page_note = f" · Sayfa {span_pages[0]}–{span_pages[-1]}" if len(span_pages) > 1 else ""
        full_phrase = " ".join(t.text for t in toks)
        display_text = full_phrase if len(full_phrase) <= 360 else full_phrase[:357] + "…"
        self.style_bar_label.setToolTip(full_phrase)
        if is_auto:
            self.style_bar_label.setText(f"Otomatik onaylandı ({style_name}{page_note}): “{display_text}”")
            self.approve_style_btn.setText("✓ Kalıcı Onayla (Ctrl+Enter)")
            self.next_style_btn.setText("Sonraki otomatik (F4)" if self.show_auto_styles_btn.isChecked() else "Sonraki (F4)")
        else:
            self.style_bar_label.setText(f"Onay bekliyor ({style_name}{page_note}): “{display_text}”")
            self.approve_style_btn.setText("✓ Onayla (Ctrl+Enter)")
            self.next_style_btn.setText("Sonraki (F4)")

        sec = self._current_section()
        para = sec.paragraphs[b_idx] if sec is not None and 0 <= b_idx < len(sec.paragraphs) else None
        changes, newly_styled, extra_approved = (
            self._sentence_completion_plan(para, s_w, e_w, pstyle) if para is not None else ([], [], [])
        )
        if changes:
            self.complete_sentence_style_btn.setText(f"Cümlenin Tamamını {style_name} Yap ve Onayla")
            parts: list[str] = []
            if newly_styled:
                parts.append(f"{style_name} yapılacak: " + ", ".join(f"“{w}”" for w in newly_styled))
            if extra_approved:
                parts.append(f"Onaylanacak diğer kelimeler: " + ", ".join(f"“{w}”" for w in extra_approved))
            self.complete_sentence_style_btn.setToolTip("\n".join(parts))
            self.complete_sentence_style_btn.setVisible(True)
        else:
            self.complete_sentence_style_btn.setVisible(False)
        self.style_review_bar.setVisible(True)

    def _collect_token_style_changes(
        self,
        tokens: list[EditableToken],
        new_status: StyleStatus,
    ) -> list[StyleChange]:
        if self._project is None:
            return []
        changes: list[StyleChange] = []
        seen: set[tuple[int, str]] = set()
        for tok in tokens:
            refs: list[tuple[int, str, bool]] = [(tok.page_number, tok.word_id, True)]
            if tok.hyphen_second is not None:
                refs.append((tok.hyphen_second[0], tok.hyphen_second[2], False))
            if tok.dropcap_ref is not None:
                refs.append((tok.dropcap_ref[0], tok.dropcap_ref[2], False))
            for pnum, wid, is_primary in refs:
                if (pnum, wid) in seen:
                    continue
                seen.add((pnum, wid))
                page = self._project.page_by_number(pnum)
                word = page.word_by_id(wid) if page is not None else None
                if word is None:
                    continue
                if not is_primary and word.style is Style.NORMAL:
                    continue
                changes.append(
                    StyleChange(
                        pnum,
                        wid,
                        word.style,
                        word.style_status,
                        word.style,
                        new_status,
                        old_auto=word.style_auto,
                        new_auto=False,
                    )
                )
        return changes

    def _decide_current_pending_style(self, new_status: StyleStatus) -> bool:
        if self._project is None or self._loading:
            return False
        self.commit_pending_edits()
        span = self._current_pending_span()
        was_auto = False
        if span is None:
            span = self._current_auto_approved_span()
            was_auto = span is not None
        if span is None:
            return False
        block_idx, start_w, _end_w, pstyle, toks = span
        changes = self._collect_token_style_changes(toks, new_status)
        if not changes:
            return False
        verb = "Stili onayla" if new_status is StyleStatus.APPROVED else "Stili reddet"
        style_name = _STYLE_TR_NAMES.get(pstyle, "")
        cmd = StyleDecisionCommand(
            self._project,
            changes,
            description=f"{verb} ({style_name})",
            on_change=lambda pages: self._after_command(pages),
        )
        self._push_command(cmd)
        sec = self._current_section()
        if sec is not None and 0 <= block_idx < len(sec.paragraphs):
            rebuilt = rebuild_paragraph_tokens(self._project, sec.paragraphs[block_idx], self._get_wordlist())
            sec.paragraphs[block_idx] = rebuilt
            self._replace_blocks(block_idx, block_idx, [rebuilt])
            self._focus_word_in_editor(block_idx, min(start_w, max(0, len(rebuilt.tokens) - 1)))
        self._update_pending_style_ui()
        jumped = self.jump_to_next_auto_style() if (was_auto and self.show_auto_styles_btn.isChecked()) else self.jump_to_next_pending_style()
        if not jumped:
            self._update_style_review_bar()
        return True

    def approve_current_pending_style(self) -> bool:
        return self._decide_current_pending_style(StyleStatus.APPROVED)

    def approve_sentence_style(self) -> bool:
        """Apply the current span's style and approve all eligible words across the
        enclosing quote/sentence as one undoable command."""
        if self._project is None or self._loading:
            return False
        self.commit_pending_edits()
        span = self._current_pending_span()
        was_auto = False
        if span is None:
            span = self._current_auto_approved_span()
            was_auto = span is not None
        if span is None:
            return False
        block_idx, start_w, end_w, pstyle, _toks = span
        sec = self._current_section()
        if sec is None or not (0 <= block_idx < len(sec.paragraphs)):
            return False
        para = sec.paragraphs[block_idx]
        changes, _newly, _extra = self._sentence_completion_plan(para, start_w, end_w, pstyle)
        if not changes:
            return False
        style_name = _STYLE_TR_NAMES.get(pstyle, "Stil")
        cmd = StyleDecisionCommand(
            self._project,
            changes,
            description=f"Cümlenin tamamını {tr_lower(style_name)} yap ve onayla",
            on_change=lambda pages: self._after_command(pages),
        )
        self._push_command(cmd)
        rebuilt = rebuild_paragraph_tokens(self._project, sec.paragraphs[block_idx], self._get_wordlist())
        sec.paragraphs[block_idx] = rebuilt
        self._replace_blocks(block_idx, block_idx, [rebuilt])
        self._focus_word_in_editor(block_idx, min(start_w, max(0, len(rebuilt.tokens) - 1)))
        self._update_pending_style_ui()
        jumped = self.jump_to_next_auto_style() if (was_auto and self.show_auto_styles_btn.isChecked()) else self.jump_to_next_pending_style()
        if not jumped:
            self._update_style_review_bar()
        return True

    def reject_current_pending_style(self) -> bool:
        return self._decide_current_pending_style(StyleStatus.REJECTED)

    def approve_all_pending_styles(self) -> int:
        if self._project is None or self._loading:
            return 0
        self.commit_pending_edits()
        boxes = collect_style_boxes(self._project, statuses=(StyleStatus.PENDING,))
        if not boxes:
            self._update_pending_style_ui()
            return 0
        changes: list[StyleChange] = []
        for box in boxes:
            page = self._project.page_by_number(box.page_number)
            if page is None:
                continue
            for wid in box.word_ids:
                word = page.word_by_id(wid)
                if word is not None and word.style_status is StyleStatus.PENDING:
                    changes.append(
                        StyleChange(
                            box.page_number,
                            wid,
                            word.style,
                            word.style_status,
                            word.style,
                            StyleStatus.APPROVED,
                            old_auto=word.style_auto,
                            new_auto=False,
                        )
                    )
        if not changes:
            return 0
        cmd = StyleDecisionCommand(
            self._project,
            changes,
            description=f"Tüm stilleri onayla ({len(boxes)} öbek)",
            on_change=lambda pages: self._after_command(pages),
        )
        self._push_command(cmd)
        self._section_cache.clear()
        self.refresh_current_section()
        return len(boxes)

    def jump_to_next_auto_style(self) -> bool:
        """Jump to the next auto-approved italic/bold/bold-italic span in the book."""
        if self._project is None or not self._section_metas:
            return False
        self.commit_pending_edits()
        cur = self.editor.textCursor()
        cur_sec = self._section_index
        cur_blk = cur.blockNumber()
        cur_w = word_index_at_column(cur.block().text(), cur.positionInBlock())
        cur_span = self._current_auto_approved_span()
        skip_until_w = cur_span[2] if cur_span is not None else cur_w

        excluded = self._excluded_style_pages_cache
        n_secs = len(self._section_metas)
        order = list(range(cur_sec, n_secs)) + list(range(0, cur_sec + 1))
        for pass_idx, s_idx in enumerate(order):
            if self._section_counts(s_idx)[1] == 0:
                continue
            sec = self._get_section(s_idx)
            if sec is None:
                continue
            is_first_pass_cur = pass_idx == 0 and s_idx == cur_sec
            for p_idx, para in enumerate(sec.paragraphs):
                if para.kind != "paragraph":
                    continue
                w_idx = 0
                while w_idx < len(para.tokens):
                    tok = para.tokens[w_idx]
                    if not tok.auto_approved or tok.style is Style.NORMAL or tok.page_number in excluded:
                        w_idx += 1
                        continue
                    span_start = w_idx
                    span_end = w_idx
                    while (
                        span_end + 1 < len(para.tokens)
                        and para.tokens[span_end + 1].auto_approved
                        and para.tokens[span_end + 1].style is tok.style
                        and para.tokens[span_end + 1].page_number not in excluded
                    ):
                        span_end += 1
                    if is_first_pass_cur and (p_idx < cur_blk or (p_idx == cur_blk and span_start <= skip_until_w)):
                        w_idx = span_end + 1
                        continue
                    self.select_section(s_idx)
                    self._focus_word_range_in_editor(p_idx, span_start, span_end)
                    self._update_style_review_bar()
                    return True
        self._update_style_review_bar()
        return False

    def jump_to_next_pending_style(self) -> bool:
        """Jump to the next pending italic/bold/bold-italic span in the book."""
        if self._project is None or not self._section_metas:
            return False
        self.commit_pending_edits()
        cur = self.editor.textCursor()
        cur_sec = self._section_index
        cur_blk = cur.blockNumber()
        cur_w = word_index_at_column(cur.block().text(), cur.positionInBlock())
        cur_span = self._current_pending_span()
        skip_until_w = cur_span[2] if cur_span is not None else cur_w

        excluded = self._excluded_style_pages_cache
        n_secs = len(self._section_metas)
        order = list(range(cur_sec, n_secs)) + list(range(0, cur_sec + 1))
        for pass_idx, s_idx in enumerate(order):
            if self._section_counts(s_idx)[0] == 0:
                continue
            sec = self._get_section(s_idx)
            if sec is None:
                continue
            is_first_pass_cur = pass_idx == 0 and s_idx == cur_sec
            for p_idx, para in enumerate(sec.paragraphs):
                if para.kind != "paragraph":
                    continue
                w_idx = 0
                while w_idx < len(para.tokens):
                    tok = para.tokens[w_idx]
                    if tok.pending_style is None or tok.page_number in excluded:
                        w_idx += 1
                        continue
                    span_start = w_idx
                    span_end = w_idx
                    while (
                        span_end + 1 < len(para.tokens)
                        and para.tokens[span_end + 1].pending_style is tok.pending_style
                        and para.tokens[span_end + 1].page_number not in excluded
                    ):
                        span_end += 1
                    if is_first_pass_cur and (p_idx < cur_blk or (p_idx == cur_blk and span_start <= skip_until_w)):
                        w_idx = span_end + 1
                        continue
                    self.select_section(s_idx)
                    self._focus_word_range_in_editor(p_idx, span_start, span_end)
                    self._update_style_review_bar()
                    return True
        self._update_style_review_bar()
        return False

    def _current_scene_break_para(self) -> tuple[int, EditableParagraph] | None:
        sec = self._current_section()
        if sec is None:
            return None
        b_idx = self.editor.textCursor().blockNumber()
        if not (0 <= b_idx < len(sec.paragraphs)):
            return None
        para = sec.paragraphs[b_idx]
        if para.kind in ("possible_gap", "gap") and para.line_refs:
            return b_idx, para
        return None

    def _update_scene_break_bar(self) -> None:
        hit = self._current_scene_break_para()
        if hit is None:
            self.scene_break_bar.setVisible(False)
            return
        _b_idx, para = hit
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
        if self._project is None or self._loading:
            return False
        self.commit_pending_edits()
        hit = self._current_scene_break_para()
        if hit is None:
            return False
        b_idx, para = hit
        pnum, line_id = para.line_refs[0]
        cmd = SetSceneBreakCommand(
            self._project,
            pnum,
            line_id,
            value,
            on_change=lambda pages: self._after_command(pages),
        )
        self._push_command(cmd)
        self._section_cache.pop(self._section_index, None)
        self.refresh_current_section(keep_block=b_idx, keep_col=0)
        return True

    def accept_current_scene_break(self) -> bool:
        return self._set_current_scene_break(SceneBreak.FORCED_ON)

    def dismiss_current_scene_break(self) -> bool:
        return self._set_current_scene_break(SceneBreak.FORCED_OFF)

    def _on_preview_page_step(self, step: int) -> None:
        if self._project is None or self._preview_page_num is None:
            return
        target = self._preview_page_num + step
        page = self._project.page_by_number(target)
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
        if self._project is None or not self._section_metas:
            return False
        self.commit_pending_edits()

        def _find_in_section(s_idx: int) -> tuple[int, int] | None:
            sec = self._get_section(s_idx)
            if sec is None:
                return None
            for p_idx, para in enumerate(sec.paragraphs):
                if para.kind != "paragraph":
                    continue
                for w_idx, tok in enumerate(para.tokens):
                    if tok.page_number == page_number and tok.word_id == word_id:
                        return p_idx, w_idx
                    if tok.hyphen_second is not None and tok.hyphen_second[0] == page_number and tok.hyphen_second[2] == word_id:
                        return p_idx, w_idx
                    if tok.dropcap_ref is not None and tok.dropcap_ref[0] == page_number and tok.dropcap_ref[2] == word_id:
                        return p_idx, w_idx
            return None

        candidates = [self._section_index] + [
            i for i, meta in enumerate(self._section_metas) if i != self._section_index and page_number in meta.page_numbers
        ]
        for s_idx in candidates:
            hit = _find_in_section(s_idx)
            if hit is not None:
                self.select_section(s_idx)
                self._focus_word_in_editor(hit[0], hit[1])
                self._update_style_review_bar()
                self.editor.setFocus()
                return True
        return False
