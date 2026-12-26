from __future__ import annotations

from collections.abc import Callable, Sequence

import numpy as np
from PyQt6.QtCore import QPoint, QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QContextMenuEvent, QFont, QImage, QMouseEvent, QPainter, QPen, QPixmap, QResizeEvent, QWheelEvent
from PyQt6.QtWidgets import (
    QFrame,
    QGraphicsPixmapItem,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsSimpleTextItem,
    QGraphicsView,
    QHBoxLayout,
    QMenu,
    QPushButton,
    QWidget,
)

from ..models import BBox, Line, LineRole, Page, ParaStart, Source, Word
from ..ocr.postprocess import term_core
from .theme import HIGHLIGHT_COLOR, LOW_CONF_COLOR, PARA_OFF_COLOR, PARA_ON_COLOR, ROI_COLOR, ROLE_COLORS, ROLE_NAMES

_PARA_CYCLE = {ParaStart.AUTO: ParaStart.FORCED_ON, ParaStart.FORCED_ON: ParaStart.FORCED_OFF, ParaStart.FORCED_OFF: ParaStart.AUTO}
MIN_ROI = 40
_MIN_ROI = MIN_ROI
_HIT_PAD = 6
_ZOOM_STEP = 1.15
_MIN_ZOOM = 0.05
_MAX_ZOOM = 4.0


def next_para_start(value: ParaStart) -> ParaStart:
    return _PARA_CYCLE[value]


def gray_to_qimage(image: np.ndarray) -> QImage:
    data = np.ascontiguousarray(image)
    height, width = data.shape[:2]
    return QImage(data.data, width, height, data.strides[0], QImage.Format.Format_Grayscale8).copy()


def _rect(box: BBox) -> QRectF:
    return QRectF(box.x0, box.y0, box.width, box.height)


def line_at(page: Page, x: float, y: float) -> Line | None:
    """The line under a point; when boxes overlap, the one whose centre is closest."""
    hits = [
        line
        for line in page.lines
        if line.words and line.bbox.x0 - _HIT_PAD <= x <= line.bbox.x1 + _HIT_PAD and line.bbox.y0 - _HIT_PAD <= y <= line.bbox.y1 + _HIT_PAD
    ]
    if not hits:
        return None
    return min(hits, key=lambda ln: abs((ln.bbox.y0 + ln.bbox.y1) / 2 - y))


def word_at(line: Line, x: float) -> Word | None:
    for word in line.words:
        if word.bbox.x0 - _HIT_PAD <= x <= word.bbox.x1 + _HIT_PAD:
            return word
    return None


class PageView(QGraphicsView):
    """Shows one page with its line roles, low-confidence words, ROI and paragraph
    marks. It only emits signals; the window changes the model."""

    roi_drawn = pyqtSignal(object)
    para_start_clicked = pyqtSignal(str)
    role_chosen = pyqtSignal(str, object)
    hovered = pyqtSignal(str)
    term_requested = pyqtSignal(str)
    word_edit_requested = pyqtSignal(str)
    word_clicked = pyqtSignal(int, str)  # (page_number, word_id)
    page_step_requested = pyqtSignal(int)  # +1 next page, -1 prev page

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setScene(QGraphicsScene(self))
        self.setRenderHints(QPainter.RenderHint.SmoothPixmapTransform | QPainter.RenderHint.Antialiasing)
        self.setBackgroundBrush(QBrush(QColor(25, 25, 25)))
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setMouseTracking(True)
        self.page: Page | None = None
        self.editable = True
        self.low_conf = 70.0
        self.is_suspicious_word: Callable[[Word], bool] | None = None
        self._pixmap_item: QGraphicsPixmapItem | None = None
        self._size: tuple[int, int] | None = None
        self._fit = True
        self._drag_start: QPointF | None = None
        self._drag_item: QGraphicsRectItem | None = None
        self._highlighted_word_id: str | None = None
        self._highlighted_word_ids: list[str] = []
        self._highlight_item: QGraphicsRectItem | None = None
        self._highlight_items: list[QGraphicsRectItem] = []
        self._pending_focus = False
        self._message = ""
        self._pan_start: QPoint | None = None
        self._pan_moved = False
        self._pan_h0 = 0
        self._pan_v0 = 0
        self._edge_wheel_dir = 0

        # Floating corner zoom controls (shown in interactive preview mode)
        self._zoom_overlay = QFrame(self.viewport())
        self._zoom_overlay.setStyleSheet(
            "QFrame { background: rgba(30, 30, 36, 215); border: 1px solid #555562; border-radius: 6px; }"
            "QPushButton { background: transparent; color: #f0f0f5; border: none; padding: 4px 8px; font-size: 12px; font-weight: 600; }"
            "QPushButton:hover { background: rgba(255, 255, 255, 28); border-radius: 4px; }"
        )
        zl = QHBoxLayout(self._zoom_overlay)
        zl.setContentsMargins(4, 3, 4, 3)
        zl.setSpacing(2)
        self.zoom_out_btn = QPushButton("−")
        self.zoom_out_btn.setToolTip("Uzaklaştır (Ctrl+Tekerlek)")
        self.zoom_out_btn.clicked.connect(lambda: self.zoom(1 / _ZOOM_STEP))
        self.zoom_in_btn = QPushButton("+")
        self.zoom_in_btn.setToolTip("Yakınlaştır (Ctrl+Tekerlek)")
        self.zoom_in_btn.clicked.connect(lambda: self.zoom(_ZOOM_STEP))
        self.fit_btn = QPushButton("Sığdır")
        self.fit_btn.setToolTip("Genişliğe sığdır (Çift tık)")
        self.fit_btn.clicked.connect(self.fit_width)
        for btn in (self.zoom_out_btn, self.zoom_in_btn, self.fit_btn):
            zl.addWidget(btn)
        self._zoom_overlay.adjustSize()
        self._zoom_overlay.setVisible(False)

    def set_zoom_controls_visible(self, visible: bool) -> None:
        self._zoom_overlay.setVisible(visible)
        if visible:
            self._position_zoom_overlay()

    def _position_zoom_overlay(self) -> None:
        if not self._zoom_overlay.isVisible():
            return
        self._zoom_overlay.adjustSize()
        vp = self.viewport()
        margin = 10
        x = max(margin, vp.width() - self._zoom_overlay.width() - margin)
        y = max(margin, vp.height() - self._zoom_overlay.height() - margin)
        self._zoom_overlay.move(x, y)
        self._zoom_overlay.raise_()

    def set_page(self, page: Page | None, size: tuple[int, int] | None = None) -> None:
        """Show ``page`` (None: an unprocessed page of ``size``) without an image yet."""
        self.page = page
        self._pixmap_item = None
        self._highlighted_word_id = None
        self._highlighted_word_ids = []
        self._highlight_item = None
        self._highlight_items = []
        self._pending_focus = False
        self._size = (page.width, page.height) if page is not None else size
        self._redraw(None)

    @property
    def highlighted_word_id(self) -> str | None:
        return self._highlighted_word_id

    @property
    def highlighted_word_ids(self) -> list[str]:
        return list(self._highlighted_word_ids)

    @staticmethod
    def _line_highlight_boxes(page: Page, word_ids: Sequence[str]) -> tuple[list[str], list[BBox]]:
        target = set(word_ids)
        if not target:
            return [], []
        matched_ids: list[str] = []
        line_boxes: list[BBox] = []
        for line in page.lines:
            hits = [w for w in line.words if w.id in target]
            if not hits:
                continue
            matched_ids.extend(w.id for w in hits)
            line_boxes.append(BBox.enclosing([w.bbox for w in hits]))
        return matched_ids, line_boxes

    def _clear_highlight_items(self) -> None:
        scene = self.scene()
        for item in self._highlight_items:
            scene.removeItem(item)
        self._highlight_items.clear()
        self._highlight_item = None

    def highlight_words(self, word_ids: Sequence[str] | None) -> bool:
        self._clear_highlight_items()
        self._pending_focus = False
        if not word_ids or self.page is None:
            self._highlighted_word_ids = []
            self._highlighted_word_id = None
            return False
        matched_ids, boxes = self._line_highlight_boxes(self.page, word_ids)
        if not boxes:
            self._highlighted_word_ids = []
            self._highlighted_word_id = None
            return False
        self._highlighted_word_ids = matched_ids
        self._highlighted_word_id = matched_ids[0]
        self._highlight_items = [self._add_highlight_item(box) for box in boxes]
        self._highlight_item = self._highlight_items[0]
        self._focus_box(BBox.enclosing(boxes))
        if self._pixmap_item is None:
            self._pending_focus = True
        return True

    def highlight_word(self, word_id: str | None) -> bool:
        return self.highlight_words([word_id] if word_id is not None else None)

    def _add_highlight_item(self, box: BBox) -> QGraphicsRectItem:
        pad = 4
        rect = QRectF(box.x0 - pad, box.y0 - pad, box.width + 2 * pad, box.height + 2 * pad)
        fill = QColor(HIGHLIGHT_COLOR)
        fill.setAlpha(85)
        item = self.scene().addRect(rect, QPen(HIGHLIGHT_COLOR, 5), QBrush(fill))
        item.setZValue(10)
        return item

    def _focus_box(self, box: BBox) -> None:
        rect = _rect(box).adjusted(-20, -20, 20, 20)
        self.ensureVisible(rect, 80, 80)
        self.centerOn(rect.center())

    @property
    def image_size(self) -> tuple[int, int] | None:
        return self._size

    def set_image(self, image: QImage) -> None:
        self._size = (image.width(), image.height())
        self._redraw(QPixmap.fromImage(image))
        if self._pending_focus and self._highlighted_word_ids and self.page is not None:
            _matched, boxes = self._line_highlight_boxes(self.page, self._highlighted_word_ids)
            if boxes:
                self._focus_box(BBox.enclosing(boxes))
            self._pending_focus = False

    def set_page_with_pixmap(
        self,
        page: Page | None,
        pixmap: QPixmap,
        highlight_word_id: str | None = None,
        *,
        highlight_word_ids: Sequence[str] | None = None,
    ) -> None:
        """Set ``page``, ``pixmap``, and optional highlighted word(s) in a single
        scene redraw instead of redrawing twice (``set_page`` + ``set_image``)."""
        self.page = page
        raw_ids = list(highlight_word_ids) if highlight_word_ids is not None else ([highlight_word_id] if highlight_word_id is not None else [])
        if page is not None and raw_ids:
            matched_ids, boxes = self._line_highlight_boxes(page, raw_ids)
        else:
            matched_ids, boxes = [], []
        self._highlighted_word_ids = matched_ids
        self._highlighted_word_id = matched_ids[0] if matched_ids else None
        self._highlight_items = []
        self._highlight_item = None
        self._pending_focus = False
        self._size = (pixmap.width(), pixmap.height())
        self._redraw(pixmap)
        if boxes:
            self._focus_box(BBox.enclosing(boxes))

    def set_message(self, text: str) -> None:
        self._message = text
        if self._pixmap_item is None:
            self._redraw(None)

    def refresh(self) -> None:
        pixmap = self._pixmap_item.pixmap() if self._pixmap_item is not None else None
        self._redraw(pixmap)

    def _redraw(self, pixmap: QPixmap | None) -> None:
        scene = self.scene()
        scene.clear()
        self._drag_item = None
        self._highlight_items = []
        self._highlight_item = None
        self._pixmap_item = scene.addPixmap(pixmap) if pixmap is not None else None
        if self._size is None:
            scene.setSceneRect(QRectF(0, 0, 100, 100))
            return
        width, height = self._size
        if pixmap is None:
            scene.addRect(QRectF(0, 0, width, height), QPen(QColor(80, 80, 80)), QBrush(QColor(55, 55, 55)))
            if self._message:
                label = scene.addSimpleText(self._message, QFont("Segoe UI", 28))
                label.setBrush(QBrush(QColor(200, 200, 200)))
                label.setPos(width * 0.08, height * 0.45)
        if self.page is not None:
            self._draw_overlays(self.page)
        scene.setSceneRect(QRectF(0, 0, width, height))
        if self._drag_start is not None:
            self._drag_item = scene.addRect(QRectF(self._drag_start, self._drag_start), QPen(ROI_COLOR, 3, Qt.PenStyle.DashLine))
        if self._fit:
            self.fit_page()

    def _draw_overlays(self, page: Page) -> None:
        scene = self.scene()
        low_pen = QPen(LOW_CONF_COLOR, 3)
        for line in page.lines:
            if not line.words:
                continue
            color = ROLE_COLORS.get(line.role)
            if color is not None:
                fill = QColor(color)
                fill.setAlpha(60)
                scene.addRect(_rect(line.bbox), QPen(color, 3), QBrush(fill))
            for word in line.words:
                is_susp = (
                    self.is_suspicious_word(word)
                    if self.is_suspicious_word is not None
                    else (word.source is not Source.MANUAL and word.conf < self.low_conf)
                )
                if is_susp:
                    scene.addRect(_rect(word.bbox), low_pen)
            if line.para_start is not ParaStart.AUTO:
                mark_color = PARA_ON_COLOR if line.para_start is ParaStart.FORCED_ON else PARA_OFF_COLOR
                mark = QGraphicsSimpleTextItem("¶")
                mark.setFont(QFont("Segoe UI", max(12, line.height // 2), QFont.Weight.Bold))
                mark.setBrush(QBrush(mark_color))
                mark.setPos(max(0, line.bbox.x0 - line.height * 1.2), line.bbox.y0 - line.height * 0.2)
                scene.addItem(mark)
                scene.addLine(line.bbox.x0 - 8, line.bbox.y0, line.bbox.x0 - 8, line.bbox.y1, QPen(mark_color, 5))
        if page.roi is not None:
            pen = QPen(ROI_COLOR, 4, Qt.PenStyle.DashLine)
            scene.addRect(_rect(page.roi), pen)
        if self._highlighted_word_ids:
            _matched, boxes = self._line_highlight_boxes(page, self._highlighted_word_ids)
            self._highlight_items = [self._add_highlight_item(box) for box in boxes]
            self._highlight_item = self._highlight_items[0] if self._highlight_items else None

    def fit_page(self) -> None:
        self._fit = True
        rect = self.scene().sceneRect()
        if rect.width() > 0:
            self.fitInView(rect, Qt.AspectRatioMode.KeepAspectRatio)

    def fit_width(self) -> None:
        self._fit = False
        rect = self.scene().sceneRect()
        available = self.viewport().width() - 4
        if rect.width() <= 0 or available <= 0:
            return
        scale = max(_MIN_ZOOM, available / rect.width())
        self.resetTransform()
        self.scale(scale, scale)
        self.centerOn(rect.center().x(), rect.top())

    def zoom(self, factor: float) -> None:
        current = self.transform().m11()
        if current <= 0:
            return
        target = min(_MAX_ZOOM, max(_MIN_ZOOM, current * factor))
        self._fit = False
        self.scale(target / current, target / current)

    def resizeEvent(self, event: QResizeEvent | None) -> None:
        super().resizeEvent(event)
        if self._fit:
            self.fit_page()
        self._position_zoom_overlay()

    def wheelEvent(self, event: QWheelEvent | None) -> None:
        if event is None:
            return
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self._edge_wheel_dir = 0
            self.zoom(_ZOOM_STEP if event.angleDelta().y() > 0 else 1 / _ZOOM_STEP)
            event.accept()
            return
        dy = event.angleDelta().y()
        if not self.editable and dy != 0:
            vbar = self.verticalScrollBar()
            at_bottom = vbar.value() >= vbar.maximum()
            at_top = vbar.value() <= vbar.minimum()
            direction = 1 if dy < 0 else -1
            at_edge = (direction == 1 and at_bottom) or (direction == -1 and at_top)
            if at_edge:
                if self._edge_wheel_dir == direction:
                    self._edge_wheel_dir = 0
                    self.page_step_requested.emit(direction)
                else:
                    self._edge_wheel_dir = direction
                event.accept()
                return
            self._edge_wheel_dir = 0
        super().wheelEvent(event)

    def _scene_point(self, event: QMouseEvent) -> QPointF:
        return self.mapToScene(event.position().toPoint())

    def _clamped_box(self, a: QPointF, b: QPointF) -> BBox:
        width, height = self._size or (0, 0)
        x0, x1 = sorted((a.x(), b.x()))
        y0, y1 = sorted((a.y(), b.y()))
        return BBox(max(0, round(x0)), max(0, round(y0)), min(width, round(x1)), min(height, round(y1)))

    def mousePressEvent(self, event: QMouseEvent | None) -> None:
        if event is None or event.button() is not Qt.MouseButton.LeftButton or self._size is None:
            super().mousePressEvent(event)
            return
        point = self._scene_point(event)
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            if self.editable and self.page is not None:
                line = line_at(self.page, point.x(), point.y())
                if line is not None:
                    self.para_start_clicked.emit(line.id)
            event.accept()
            return
        if self.editable and self._pixmap_item is not None:
            self._drag_start = point
            self._drag_item = self.scene().addRect(QRectF(point, point), QPen(ROI_COLOR, 3, Qt.PenStyle.DashLine))
            event.accept()
            return
        if not self.editable:
            self._pan_start = event.position().toPoint()
            self._pan_moved = False
            self._pan_h0 = self.horizontalScrollBar().value()
            self._pan_v0 = self.verticalScrollBar().value()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent | None) -> None:
        if event is None:
            return
        point = self._scene_point(event)
        if self._drag_start is not None and self._drag_item is not None:
            self._drag_item.setRect(QRectF(self._drag_start, point).normalized())
            event.accept()
            return
        if self._pan_start is not None:
            delta = event.position().toPoint() - self._pan_start
            if not self._pan_moved and (abs(delta.x()) > 4 or abs(delta.y()) > 4):
                self._pan_moved = True
                self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            if self._pan_moved:
                self.horizontalScrollBar().setValue(self._pan_h0 - delta.x())
                self.verticalScrollBar().setValue(self._pan_v0 - delta.y())
                event.accept()
                return
        self.hovered.emit(self._describe(point))
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent | None) -> None:
        if event is not None and event.button() is Qt.MouseButton.LeftButton and self._drag_start is not None:
            start, self._drag_start = self._drag_start, None
            if self._drag_item is not None:
                self.scene().removeItem(self._drag_item)
                self._drag_item = None
            box = self._clamped_box(start, self._scene_point(event))
            if box.width >= _MIN_ROI and box.height >= _MIN_ROI:
                self.roi_drawn.emit(box)
            event.accept()
            return
        if event is not None and event.button() is Qt.MouseButton.LeftButton and self._pan_start is not None:
            moved = self._pan_moved
            self._pan_start = None
            self._pan_moved = False
            self.viewport().unsetCursor()
            if not moved and self.page is not None:
                point = self._scene_point(event)
                line = line_at(self.page, point.x(), point.y())
                word = word_at(line, point.x()) if line is not None else None
                if word is not None and word.id:
                    self.highlight_word(word.id)
                    self.word_clicked.emit(self.page.number, word.id)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent | None) -> None:
        if event is not None and event.button() is Qt.MouseButton.LeftButton:
            if not self.editable:
                self._pan_start = None
                self._pan_moved = False
                self.viewport().unsetCursor()
                self.fit_width()
                event.accept()
                return
            if self.editable and self.page is not None:
                if self._drag_item is not None:
                    self.scene().removeItem(self._drag_item)
                    self._drag_item = None
                self._drag_start = None
                point = self._scene_point(event)
                line = line_at(self.page, point.x(), point.y())
                word = word_at(line, point.x()) if line is not None else None
                if word is not None:
                    self.highlight_word(word.id)
                    self.word_edit_requested.emit(word.id)
                    event.accept()
                    return
        super().mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event: QContextMenuEvent | None) -> None:
        if event is None or self.page is None or not self.editable:
            return
        point = self.mapToScene(event.pos())
        line = line_at(self.page, point.x(), point.y())
        if line is None:
            return
        menu = QMenu(self)
        word = word_at(line, point.x())
        edit_action = menu.addAction("Kelimeyi Düzenle…") if word is not None else None
        core = term_core(word.text) if word is not None else ""
        term_action = menu.addAction(f"“{core}” Sözlüğe Ekle…") if any(c.isalpha() for c in core) else None
        if edit_action is not None or term_action is not None:
            menu.addSeparator()
        header = menu.addAction(f"Satır rolü: {ROLE_NAMES[line.role]}")
        header.setEnabled(False)
        menu.addSeparator()
        actions = {}
        for role, name in ROLE_NAMES.items():
            if role is LineRole.DROPCAP:
                continue
            action = menu.addAction(name)
            action.setCheckable(True)
            action.setChecked(role is line.role)
            actions[action] = role
        chosen = menu.exec(event.globalPos())
        if chosen is not None and chosen is edit_action and word is not None:
            self.highlight_word(word.id)
            self.word_edit_requested.emit(word.id)
            return
        if chosen is not None and chosen is term_action:
            self.term_requested.emit(core)
            return
        role = actions.get(chosen) if chosen is not None else None
        if role is not None and role is not line.role:
            self.role_chosen.emit(line.id, role)

    def _describe(self, point: QPointF) -> str:
        if self.page is None or not self.editable:
            return ""
        line = line_at(self.page, point.x(), point.y())
        if line is None:
            return ""
        word = word_at(line, point.x())
        if word is not None:
            return f"“{word.text}”  güven %{word.conf:.0f}  ·  {ROLE_NAMES[line.role]}  ·  paragraf: {_PARA_NAMES[line.para_start]}"
        return f"{ROLE_NAMES[line.role]}  ·  paragraf: {_PARA_NAMES[line.para_start]}"


_PARA_NAMES = {ParaStart.AUTO: "otomatik", ParaStart.FORCED_ON: "zorla başlat", ParaStart.FORCED_OFF: "zorla birleştir"}
