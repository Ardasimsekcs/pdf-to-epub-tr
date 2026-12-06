from __future__ import annotations

import html
import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import cv2
import numpy as np
import pymupdf
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QCloseEvent, QFont, QImage, QKeyEvent, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from ..image_processing import PDF_LOCK, PageImageCache
from ..models import BBox, LineRole, PageHalf, Project, Style, StyleStatus
from ..pipeline import PageRef, display_image

log = logging.getLogger(__name__)

CROP_SCALE = 2
_MIN_PAD_X = 24
_MIN_PAD_Y = 16
_PAD_X_RATIO = 0.8
_PAD_Y_RATIO = 0.6

STYLE_NAMES: dict[Style, str] = {
    Style.NORMAL: "Normal",
    Style.ITALIC: "İtalik",
    Style.BOLD: "Kalın",
    Style.BOLD_ITALIC: "Kalın İtalik",
}

_STYLE_COLORS: dict[Style, QColor] = {
    Style.NORMAL: QColor(180, 180, 180),
    Style.ITALIC: QColor(70, 180, 255),
    Style.BOLD: QColor(255, 165, 50),
    Style.BOLD_ITALIC: QColor(210, 120, 255),
}


class StyleBoxLike(Protocol):
    page_number: int
    word_ids: list[str]
    text: str
    context: str
    style: Style
    bbox: BBox
    status: StyleStatus


@dataclass
class _FallbackStyleBox:
    page_number: int
    word_ids: list[str]
    text: str
    context: str
    style: Style
    bbox: BBox
    status: StyleStatus = StyleStatus.PENDING
    score: float = 0.0


def _load_style_detector() -> Any | None:
    try:
        from .. import style_detector  # type: ignore[attr-defined]
    except ImportError:
        return None
    return style_detector


def apply_style_decision(project: Project, box: StyleBoxLike, status: StyleStatus) -> int:
    """Apply ``APPROVED`` or ``REJECTED`` to ``box.word_ids`` without using text offsets."""
    detector = _load_style_detector()
    if detector is not None and hasattr(detector, "apply_box_decision"):
        updated = int(detector.apply_box_decision(project, box, status))
        box.status = status
        return updated
    page = project.page_by_number(box.page_number)
    if page is None:
        return 0
    updated = 0
    for word_id in box.word_ids:
        word = page.word_by_id(word_id)
        if word is None:
            continue
        if status is StyleStatus.APPROVED and word.style is Style.NORMAL:
            word.style = box.style
        word.style_status = status
        updated += 1
    box.status = status
    return updated


def collect_pending_style_boxes(
    project: Project,
    statuses: tuple[StyleStatus, ...] = (StyleStatus.PENDING,),
) -> list[Any]:
    """Collect style boxes from ``style_detector`` when available, or directly from words."""
    detector = _load_style_detector()
    if detector is not None and hasattr(detector, "collect_style_boxes"):
        return list(detector.collect_style_boxes(project, statuses=statuses))
    wanted = set(statuses)
    boxes: list[_FallbackStyleBox] = []
    for page in project.pages:
        for line in page.lines:
            if line.role in (LineRole.HEADER, LineRole.FOOTER, LineRole.PAGE_NUMBER, LineRole.ORNAMENT):
                continue
            context = line.plain_text()
            run_words = []
            run_style: Style | None = None
            run_status: StyleStatus | None = None
            for word in line.words:
                matches = word.style is not Style.NORMAL and word.style_status in wanted
                if matches and (run_style is None or (word.style is run_style and word.style_status is run_status)):
                    run_words.append(word)
                    run_style = word.style
                    run_status = word.style_status
                else:
                    if run_words and run_style is not None and run_status is not None:
                        boxes.append(
                            _FallbackStyleBox(
                                page_number=page.number,
                                word_ids=[w.id for w in run_words],
                                text=" ".join(w.text for w in run_words),
                                context=context,
                                style=run_style,
                                bbox=BBox.enclosing([w.bbox for w in run_words]),
                                status=run_status,
                            )
                        )
                    if matches:
                        run_words = [word]
                        run_style = word.style
                        run_status = word.style_status
                    else:
                        run_words = []
                        run_style = None
                        run_status = None
            if run_words and run_style is not None and run_status is not None:
                boxes.append(
                    _FallbackStyleBox(
                        page_number=page.number,
                        word_ids=[w.id for w in run_words],
                        text=" ".join(w.text for w in run_words),
                        context=context,
                        style=run_style,
                        bbox=BBox.enclosing([w.bbox for w in run_words]),
                        status=run_status,
                    )
                )
    return boxes


def crop_region(image_shape: tuple[int, ...], bbox: BBox, *, min_pad_x: int = _MIN_PAD_X, min_pad_y: int = _MIN_PAD_Y) -> BBox:
    """Padded crop bounds around ``bbox``, clamped to the image dimensions."""
    height, width = int(image_shape[0]), int(image_shape[1])
    if width <= 0 or height <= 0:
        return BBox(0, 0, 0, 0)
    box_h = max(1, bbox.height)
    pad_x = max(min_pad_x, round(box_h * _PAD_X_RATIO))
    pad_y = max(min_pad_y, round(box_h * _PAD_Y_RATIO))
    x0 = max(0, min(width - 1, bbox.x0 - pad_x))
    y0 = max(0, min(height - 1, bbox.y0 - pad_y))
    x1 = max(x0 + 1, min(width, bbox.x1 + pad_x))
    y1 = max(y0 + 1, min(height, bbox.y1 + pad_y))
    return BBox(x0, y0, x1, y1)


def make_crop_pixmap(
    image: np.ndarray,
    bbox: BBox,
    style: Style = Style.ITALIC,
    *,
    scale: int = CROP_SCALE,
) -> tuple[QPixmap, BBox]:
    """Crop ``bbox`` with surrounding margin, enlarge by ``scale`` (default 2×) and frame it."""
    crop = crop_region(image.shape, bbox)
    if crop.width <= 0 or crop.height <= 0:
        return QPixmap(), crop
    patch = image[crop.y0 : crop.y1, crop.x0 : crop.x1]
    target_w = max(1, crop.width * scale)
    target_h = max(1, crop.height * scale)
    enlarged = cv2.resize(patch, (target_w, target_h), interpolation=cv2.INTER_CUBIC)
    if enlarged.ndim == 2:
        rgb = cv2.cvtColor(enlarged, cv2.COLOR_GRAY2RGB)
    elif enlarged.shape[2] == 4:
        rgb = cv2.cvtColor(enlarged, cv2.COLOR_BGRA2RGB)
    else:
        rgb = cv2.cvtColor(enlarged, cv2.COLOR_BGR2RGB)
    rgb = np.ascontiguousarray(rgb)
    qimage = QImage(rgb.data, target_w, target_h, rgb.strides[0], QImage.Format.Format_RGB888).copy()
    painter = QPainter(qimage)
    try:
        color = _STYLE_COLORS.get(style, _STYLE_COLORS[Style.ITALIC])
        painter.setPen(QPen(color, 2))
        rx = max(0, (bbox.x0 - crop.x0) * scale)
        ry = max(0, (bbox.y0 - crop.y0) * scale)
        rw = min(target_w - rx - 1, max(1, bbox.width * scale))
        rh = min(target_h - ry - 1, max(1, bbox.height * scale))
        painter.drawRect(rx, ry, max(1, rw), max(1, rh))
    finally:
        painter.end()
    return QPixmap.fromImage(qimage), crop


def _styled_html(text: str, style: Style) -> str:
    escaped = html.escape(text)
    if style is Style.ITALIC:
        return f"<i>{escaped}</i>"
    if style is Style.BOLD:
        return f"<b>{escaped}</b>"
    if style is Style.BOLD_ITALIC:
        return f"<b><i>{escaped}</i></b>"
    return escaped


def _context_html(context: str, target: str, style: Style) -> str:
    if not context:
        return _styled_html(target, style)
    if target and target in context:
        before, after = context.split(target, 1)
        color = _STYLE_COLORS.get(style, _STYLE_COLORS[Style.ITALIC]).name()
        highlighted = f'<span style="color: {color};">{_styled_html(target, style)}</span>'
        return f"{html.escape(before)}{highlighted}{html.escape(after)}"
    return html.escape(context)


class StyleReviewDialog(QDialog):
    """Queue dialog for approving or rejecting detected italic/bold style spans.

    Only one page image is kept in memory at a time; images are fetched on demand from
    the disk cache or PDF under ``PDF_LOCK``. Keyboard shortcuts: ``Enter`` approves,
    ``Del`` rejects, ``Space`` skips.
    """

    def __init__(
        self,
        project: Project,
        boxes: Sequence[StyleBoxLike],
        *,
        refs: dict[int, PageRef] | None = None,
        apply_decision: Callable[[Project, Any, StyleStatus], int] | None = None,
        image_provider: Callable[[int], np.ndarray | None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.project = project
        self.boxes: list[Any] = list(boxes)
        self._refs = refs or {}
        self._apply_decision = apply_decision or apply_style_decision
        self._image_provider = image_provider
        self._doc: pymupdf.Document | None = None
        self._cache: PageImageCache | None = PageImageCache(project.pdf_sha256) if project.pdf_sha256 else None
        self._cached_page_number: int | None = None
        self._cached_page_image: np.ndarray | None = None

        self.current_index = 0
        self.last_crop_rect: BBox | None = None
        self.approved_count = 0
        self.rejected_count = 0
        self.skipped_count = 0
        self.changed_words = 0
        self.modified = False

        self.setWindowTitle("Stil İnceleme — İtalik / Kalın Doğrulama")
        self.resize(960, 540)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        self._build_ui()
        self._show_current()

    def _build_ui(self) -> None:
        splitter = QSplitter(Qt.Orientation.Horizontal, self)

        left_panel = QWidget(splitter)
        left_layout = QVBoxLayout(left_panel)
        left_layout.setContentsMargins(0, 0, 6, 0)
        crop_header = QLabel("PDF Görsel Kırpıntısı (2×)")
        crop_header.setStyleSheet("font-weight: bold;")
        left_layout.addWidget(crop_header)

        self.crop_label = QLabel()
        self.crop_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.crop_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.crop_label.setStyleSheet("background-color: #191919; padding: 12px;")

        self.crop_scroll = QScrollArea()
        self.crop_scroll.setWidgetResizable(True)
        self.crop_scroll.setFrameShape(QFrame.Shape.StyledPanel)
        self.crop_scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.crop_scroll.setWidget(self.crop_label)
        left_layout.addWidget(self.crop_scroll, 1)

        right_panel = QWidget(splitter)
        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(6, 0, 0, 0)
        right_layout.setSpacing(10)

        meta_row = QHBoxLayout()
        self.progress_label = QLabel()
        self.progress_label.setStyleSheet("font-weight: bold; font-size: 14px;")
        self.page_label = QLabel()
        self.page_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        meta_row.addWidget(self.progress_label)
        meta_row.addStretch(1)
        meta_row.addWidget(self.page_label)
        right_layout.addLayout(meta_row)

        self.style_label = QLabel()
        self.style_label.setStyleSheet("font-weight: bold; font-size: 13px; padding: 4px 8px; border-radius: 4px;")
        self.style_label.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        right_layout.addWidget(self.style_label)

        detected_title = QLabel("Algılanan Metin:")
        detected_title.setStyleSheet("color: #aaaaaa;")
        right_layout.addWidget(detected_title)

        self.text_label = QLabel()
        self.text_label.setWordWrap(True)
        self.text_label.setTextFormat(Qt.TextFormat.RichText)
        text_font = QFont("Segoe UI", 13)
        self.text_label.setFont(text_font)
        self.text_label.setStyleSheet("background-color: #1e1e1e; border: 1px solid #444; padding: 10px; border-radius: 4px;")
        right_layout.addWidget(self.text_label)

        context_title = QLabel("Bağlam:")
        context_title.setStyleSheet("color: #aaaaaa;")
        right_layout.addWidget(context_title)

        self.context_label = QLabel()
        self.context_label.setWordWrap(True)
        self.context_label.setTextFormat(Qt.TextFormat.RichText)
        self.context_label.setStyleSheet("background-color: #1e1e1e; border: 1px solid #3a3a3a; padding: 10px; border-radius: 4px;")
        right_layout.addWidget(self.context_label)

        self.summary_label = QLabel()
        self.summary_label.setStyleSheet("color: #aaaaaa;")
        right_layout.addWidget(self.summary_label)

        right_layout.addStretch(1)

        hint = QLabel("Kısayollar: Enter = Onayla · Del = Reddet · Boşluk = Atla")
        hint.setStyleSheet("color: #999999; font-size: 11px;")
        right_layout.addWidget(hint)

        self.approve_button = self._make_button("Onayla", "Onayla (Enter)", self.approve_current)
        self.reject_button = self._make_button("Reddet", "Reddet (Del)", self.reject_current)
        self.skip_button = self._make_button("Atla", "Atla (Boşluk)", self.skip_current)
        self.approve_all_button = self._make_button("Tümünü Onayla", "Kalan tüm stil öbeklerini onayla", self.approve_all_remaining)
        self.close_button = self._make_button("Kapat", "İncelemeyi kapat (verilen kararlar korunur)", self.reject)

        primary_row = QHBoxLayout()
        primary_row.addWidget(self.approve_button)
        primary_row.addWidget(self.reject_button)
        primary_row.addWidget(self.skip_button)
        right_layout.addLayout(primary_row)

        secondary_row = QHBoxLayout()
        secondary_row.addWidget(self.approve_all_button)
        secondary_row.addStretch(1)
        secondary_row.addWidget(self.close_button)
        right_layout.addLayout(secondary_row)

        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        splitter.setSizes([560, 380])

        root = QVBoxLayout(self)
        root.addWidget(splitter, 1)

    def _make_button(self, label: str, tooltip: str, slot: Callable[[], object]) -> QPushButton:
        button = QPushButton(label, self)
        button.setToolTip(tooltip)
        button.setAutoDefault(False)
        button.setDefault(False)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.clicked.connect(slot)
        return button

    @property
    def current_box(self) -> Any | None:
        if 0 <= self.current_index < len(self.boxes):
            return self.boxes[self.current_index]
        return None

    def _ensure_doc(self) -> pymupdf.Document | None:
        if self._doc is not None:
            return self._doc
        pdf = Path(self.project.pdf_path) if self.project.pdf_path else None
        if pdf is None or not pdf.is_file():
            return None
        with PDF_LOCK:
            self._doc = pymupdf.open(pdf)
        return self._doc

    def _close_doc(self) -> None:
        self._cached_page_number = None
        self._cached_page_image = None
        if self._doc is not None:
            try:
                with PDF_LOCK:
                    self._doc.close()
            except Exception:
                log.warning("Stil inceleme PDF belgesi kapatılırken hata oluştu", exc_info=True)
            self._doc = None

    def _load_page_image(self, page_number: int) -> np.ndarray | None:
        if self._cached_page_number == page_number:
            return self._cached_page_image
        image: np.ndarray | None = None
        if self._image_provider is not None:
            image = self._image_provider(page_number)
        else:
            page = self.project.page_by_number(page_number)
            ref = self._refs.get(page_number)
            if ref is None and page is not None:
                ref = PageRef(page.pdf_index, page.half)
            if ref is not None:
                angle = page.deskew_angle if page is not None else 0.0
                dpi = self.project.settings.dpi
                try:
                    cached = self._cache.get(ref.pdf_index, PageHalf.FULL, dpi) if self._cache is not None else None
                    doc = None if cached is not None else self._ensure_doc()
                    if cached is not None or doc is not None:
                        image = display_image(doc, ref, dpi, self._cache, angle)  # type: ignore[arg-type]
                except Exception:
                    log.warning("Sayfa %d kırpıntı görüntüsü yüklenemedi", page_number, exc_info=True)
                    image = None
        self._cached_page_number = page_number
        self._cached_page_image = image
        return image

    def _update_summary(self) -> None:
        self.summary_label.setText(
            f"Onaylanan: {self.approved_count} · Reddedilen: {self.rejected_count} · Atlanan: {self.skipped_count}"
        )

    def _set_controls_enabled(self, enabled: bool) -> None:
        for button in (self.approve_button, self.reject_button, self.skip_button, self.approve_all_button):
            button.setEnabled(enabled)

    def _show_current(self) -> None:
        self._update_summary()
        box = self.current_box
        total = len(self.boxes)
        if box is None:
            self.last_crop_rect = None
            self.progress_label.setText(f"{total} / {total}")
            self.page_label.setText("")
            self.style_label.setText("")
            self.style_label.setStyleSheet("")
            self.text_label.setText("İncelenecek bekleyen stil bulunmadı." if total == 0 else "Tüm öbekler incelendi.")
            self.context_label.setText("")
            self.crop_label.setPixmap(QPixmap())
            self.crop_label.setText("Kırpıntı yok")
            self._set_controls_enabled(False)
            return

        self._set_controls_enabled(True)
        self.progress_label.setText(f"{self.current_index + 1} / {total}")
        self.page_label.setText(f"Sayfa {box.page_number}")
        style_name = STYLE_NAMES.get(box.style, str(box.style))
        color = _STYLE_COLORS.get(box.style, _STYLE_COLORS[Style.ITALIC]).name()
        self.style_label.setText(f"Stil: {style_name}")
        self.style_label.setStyleSheet(
            f"font-weight: bold; font-size: 13px; padding: 4px 8px; border-radius: 4px; "
            f"color: #111111; background-color: {color};"
        )
        self.text_label.setText(_styled_html(box.text, box.style))
        self.context_label.setText(_context_html(box.context, box.text, box.style))

        image = self._load_page_image(box.page_number)
        if image is not None and image.size > 0:
            pixmap, crop_rect = make_crop_pixmap(image, box.bbox, box.style, scale=CROP_SCALE)
            self.last_crop_rect = crop_rect
            if not pixmap.isNull():
                self.crop_label.setText("")
                self.crop_label.setPixmap(pixmap)
                return
        self.last_crop_rect = None
        self.crop_label.setPixmap(QPixmap())
        self.crop_label.setText("Görüntü yüklenemedi")

    def _advance(self) -> None:
        self.current_index += 1
        self._show_current()
        if self.current_index >= len(self.boxes):
            self.accept()

    def approve_current(self) -> None:
        box = self.current_box
        if box is None:
            return
        updated = self._apply_decision(self.project, box, StyleStatus.APPROVED)
        box.status = StyleStatus.APPROVED
        self.approved_count += 1
        self.changed_words += updated
        self.modified = True
        self._advance()

    def reject_current(self) -> None:
        box = self.current_box
        if box is None:
            return
        updated = self._apply_decision(self.project, box, StyleStatus.REJECTED)
        box.status = StyleStatus.REJECTED
        self.rejected_count += 1
        self.changed_words += updated
        self.modified = True
        self._advance()

    def skip_current(self) -> None:
        if self.current_box is None:
            return
        self.skipped_count += 1
        self._advance()

    def approve_all_remaining(self) -> None:
        if self.current_box is None:
            return
        for box in self.boxes[self.current_index :]:
            updated = self._apply_decision(self.project, box, StyleStatus.APPROVED)
            box.status = StyleStatus.APPROVED
            self.approved_count += 1
            self.changed_words += updated
            self.modified = True
        self.current_index = len(self.boxes)
        self._show_current()
        self.accept()

    def keyPressEvent(self, event: QKeyEvent | None) -> None:
        if event is None:
            return
        key = event.key()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.approve_current()
            event.accept()
            return
        if key == Qt.Key.Key_Delete:
            self.reject_current()
            event.accept()
            return
        if key == Qt.Key.Key_Space:
            self.skip_current()
            event.accept()
            return
        super().keyPressEvent(event)

    def done(self, result: int) -> None:
        self._close_doc()
        super().done(result)

    def closeEvent(self, event: QCloseEvent | None) -> None:
        self._close_doc()
        super().closeEvent(event)
