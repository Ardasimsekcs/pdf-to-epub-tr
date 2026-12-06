from __future__ import annotations

from dataclasses import dataclass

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

from ..models import PageStatus, Project, Word
from ..turkish import nfc, tr_casefold
from .undo_commands import WordChange


@dataclass(frozen=True)
class WordMatch:
    page_number: int
    line_index: int
    word_index: int
    word: Word

    @property
    def position(self) -> tuple[int, int, int]:
        return (self.page_number, self.line_index, self.word_index)


def _is_word_char(ch: str) -> bool:
    return ch.isalnum() or ch == "_"


def _fold_with_map(text: str) -> tuple[str, list[int]]:
    """Return ``(tr_casefold(text), char_map)`` mapping each folded index back to ``text``."""
    pieces: list[str] = []
    index_map: list[int] = []
    for idx, ch in enumerate(text):
        folded = tr_casefold(ch)
        pieces.append(folded)
        index_map.extend([idx] * len(folded))
    return "".join(pieces), index_map


def find_spans_in_text(
    text: str,
    query: str,
    *,
    case_sensitive: bool = False,
    whole_word: bool = False,
) -> list[tuple[int, int]]:
    """Find all non-overlapping match spans ``(start, end)`` in ``nfc(text)``."""
    src = nfc(text)
    needle = nfc(query)
    if not needle:
        return []
    if case_sensitive:
        haystack = src
        target = needle
        index_map: list[int] | None = None
    else:
        haystack, index_map = _fold_with_map(src)
        target = tr_casefold(needle)
        if not target:
            return []
    spans: list[tuple[int, int]] = []
    pos = 0
    step = len(target)
    while True:
        found = haystack.find(target, pos)
        if found < 0:
            break
        f_end = found + step
        if index_map is not None:
            orig_start = index_map[found]
            orig_end = index_map[f_end - 1] + 1
        else:
            orig_start = found
            orig_end = f_end
        if whole_word:
            left_bad = orig_start > 0 and _is_word_char(src[orig_start - 1]) and _is_word_char(src[orig_start])
            right_bad = orig_end < len(src) and _is_word_char(src[orig_end - 1]) and _is_word_char(src[orig_end])
            if left_bad or right_bad:
                pos = found + 1
                continue
        spans.append((orig_start, orig_end))
        pos = f_end
    return spans


def word_matches(
    text: str,
    query: str,
    *,
    case_sensitive: bool = False,
    whole_word: bool = False,
) -> bool:
    return bool(find_spans_in_text(text, query, case_sensitive=case_sensitive, whole_word=whole_word))


def replace_in_text(
    text: str,
    query: str,
    replacement: str,
    *,
    case_sensitive: bool = False,
    whole_word: bool = False,
) -> tuple[str, int]:
    """Replace all non-overlapping matches of ``query`` in ``text``."""
    src = nfc(text)
    spans = find_spans_in_text(src, query, case_sensitive=case_sensitive, whole_word=whole_word)
    if not spans:
        return src, 0
    rep = nfc(replacement)
    parts: list[str] = []
    cursor = 0
    for start, end in spans:
        parts.append(src[cursor:start])
        parts.append(rep)
        cursor = end
    parts.append(src[cursor:])
    return nfc("".join(parts)), len(spans)


def find_word_matches(
    project: Project,
    query: str,
    *,
    case_sensitive: bool = False,
    whole_word: bool = False,
) -> list[WordMatch]:
    """Return matching words across all processed pages in reading order."""
    if not query:
        return []
    matches: list[WordMatch] = []
    for page in sorted(project.pages, key=lambda p: p.number):
        if page.status is PageStatus.NEW:
            continue
        for li, line in enumerate(page.lines):
            for wi, word in enumerate(line.words):
                if word_matches(word.text, query, case_sensitive=case_sensitive, whole_word=whole_word):
                    matches.append(WordMatch(page.number, li, wi, word))
    return matches


def collect_replacements(
    project: Project,
    query: str,
    replacement: str,
    *,
    case_sensitive: bool = False,
    whole_word: bool = False,
) -> list[WordChange]:
    """Build ``WordChange`` entries for every word whose text changes on replace-all."""
    changes: list[WordChange] = []
    for match in find_word_matches(project, query, case_sensitive=case_sensitive, whole_word=whole_word):
        new_text, count = replace_in_text(
            match.word.text,
            query,
            replacement,
            case_sensitive=case_sensitive,
            whole_word=whole_word,
        )
        if count and new_text.strip() and new_text != match.word.text:
            changes.append(
                WordChange(
                    page_number=match.page_number,
                    word_id=match.word.id,
                    old_text=match.word.text,
                    old_source=match.word.source,
                    new_text=new_text,
                )
            )
    return changes


class FindReplaceDialog(QDialog):
    """Modeless find/replace dialog; emits signals so MainWindow executes edits via QUndoStack."""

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


__all__ = [
    "FindReplaceDialog",
    "WordMatch",
    "collect_replacements",
    "find_spans_in_text",
    "find_word_matches",
    "replace_in_text",
    "word_matches",
]
