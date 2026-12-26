from __future__ import annotations

import hashlib
import logging
import os
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
import pymupdf

from .models import BBox, Line, PageHalf
from .paths import cache_root

REFERENCE_DPI = 300
_SPREAD_ASPECT = 1.15
_GUTTER_BAND = 0.15
_DARK_GUTTER_INK = 0.5
_MAX_GUTTER = 0.07
_BAR_MIN_COUNT = 6
_BAR_MIN_RATIO = 0.90
_BAR_MIN_ASPECT = 1.8
_BAR_HEIGHT_TOL = 0.30
_BAR_GAP_TOL = 0.65


log = logging.getLogger(__name__)

PDF_LOCK = threading.RLock()
"""PyMuPDF is not thread-safe even across documents: every render or text read holds this."""
_REPLACE_RETRIES = 5
_REPLACE_DELAY = 0.1


def pdf_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def render_page(doc: pymupdf.Document, index: int, dpi: int = REFERENCE_DPI) -> np.ndarray:
    page = doc[index]
    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY, alpha=False)
    buffer = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.stride)
    return buffer[:, : pix.width].copy()


def load_image(path: Path) -> np.ndarray:
    data = np.fromfile(str(path), dtype=np.uint8)
    image = cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)
    if image is None:
        raise ValueError(f"Görüntü okunamadı: {path}")
    return image


def save_image(path: Path, image: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    ok, encoded = cv2.imencode(path.suffix, image)
    if not ok:
        raise ValueError(f"Görüntü kodlanamadı: {path}")
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        encoded.tofile(str(tmp))
        for attempt in range(_REPLACE_RETRIES):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                if attempt == _REPLACE_RETRIES - 1:
                    raise
                time.sleep(_REPLACE_DELAY)
    finally:
        tmp.unlink(missing_ok=True)


def enhance(image: np.ndarray, brightness: int = 0, contrast: float = 1.0, auto: bool = True) -> np.ndarray:
    """Percentile contrast stretch (1–99 %), then optional manual brightness/contrast."""
    result = image
    if auto:
        lo, hi = np.percentile(image, (1, 99))
        if hi - lo > 10:
            scaled = (image.astype(np.float32) - lo) * (255.0 / (hi - lo))
            result = np.clip(scaled, 0, 255).astype(np.uint8)
    if brightness or contrast != 1.0:
        result = cv2.convertScaleAbs(result, alpha=contrast, beta=brightness)
    return result


def binarize(image: np.ndarray) -> np.ndarray:
    _, ink = cv2.threshold(image, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)
    return ink


def rotate(image: np.ndarray, angle: float, border: int = 255) -> np.ndarray:
    if abs(angle) < 1e-3:
        return image
    h, w = image.shape[:2]
    matrix = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    return cv2.warpAffine(image, matrix, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=border)


def _projection_score(ink: np.ndarray, angle: float) -> float:
    rows = rotate(ink, angle, border=0).sum(axis=1, dtype=np.float64)
    return float(np.square(np.diff(rows)).sum())


def estimate_skew(image: np.ndarray, max_angle: float = 5.0) -> float:
    """Horizontal projection profile method.

    Text lines produce the sharpest row-sum profile when they are horizontal, so the
    rotation maximising the energy of the profile's first difference is chosen:
    a coarse 0.5° sweep followed by a 0.05° refinement around the best value.
    """
    ink = binarize(image)
    scale = min(1.0, 1200 / max(ink.shape))
    if scale < 1.0:
        ink = cv2.resize(ink, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    if not ink.any():
        return 0.0
    coarse = np.arange(-max_angle, max_angle + 1e-6, 0.5)
    best = max(coarse, key=lambda a: _projection_score(ink, float(a)))
    fine = np.arange(best - 0.5, best + 0.5 + 1e-6, 0.05)
    best = max(fine, key=lambda a: _projection_score(ink, float(a)))
    return round(float(best), 2)


def deskew(image: np.ndarray, max_angle: float = 5.0) -> tuple[np.ndarray, float]:
    angle = estimate_skew(image, max_angle)
    return rotate(image, angle), angle


@dataclass(frozen=True)
class SpreadSplit:
    left_end: int
    right_start: int

    def half_offset(self, half: PageHalf) -> int:
        return self.right_start if half is PageHalf.RIGHT else 0


def detect_spread(image: np.ndarray) -> SpreadSplit | None:
    """Find the binding of a two-page scan.

    Only landscape images are considered. In the central band either a dark gutter shadow
    (columns that are mostly ink) or, failing that, the emptiest column between the two
    text blocks marks the split. A dark band wider than a gutter is a page printed on
    black: the split is its sharpest edge, where black meets the facing page.
    """
    h, w = image.shape[:2]
    if w / h < _SPREAD_ASPECT:
        return None
    ink = binarize(image) > 0
    column_ink = ink.mean(axis=0)
    lo, hi = int(w * (0.5 - _GUTTER_BAND)), int(w * (0.5 + _GUTTER_BAND))
    band = np.convolve(column_ink, np.ones(9) / 9, mode="same")[lo:hi]
    dark = np.where(band > _DARK_GUTTER_INK)[0]
    if dark.size:
        center = lo + int(np.median(dark))
        start = center
        while start > lo and column_ink[start - 1] > _DARK_GUTTER_INK * 0.6:
            start -= 1
        end = center
        while end < hi - 1 and column_ink[end + 1] > _DARK_GUTTER_INK * 0.6:
            end += 1
        if end + 1 - start <= _MAX_GUTTER * w:
            return SpreadSplit(left_end=start, right_start=end + 1)
        edge = lo + int(np.abs(np.diff(band)).argmax())
        return SpreadSplit(left_end=edge, right_start=edge)
    quiet = band <= band.min() + 0.005
    best_start = best_len = run_start = 0
    run_len = 0
    for i, flag in enumerate(quiet):
        if flag:
            if run_len == 0:
                run_start = i
            run_len += 1
            if run_len > best_len:
                best_start, best_len = run_start, run_len
        else:
            run_len = 0
    split = lo + best_start + best_len // 2
    return SpreadSplit(left_end=split, right_start=split)


def split_spread(image: np.ndarray, split: SpreadSplit) -> tuple[np.ndarray, np.ndarray]:
    return image[:, : split.left_end].copy(), image[:, split.right_start :].copy()


def crop_roi(image: np.ndarray, roi: BBox | None) -> tuple[np.ndarray, BBox]:
    h, w = image.shape[:2]
    if roi is None:
        return image, BBox(0, 0, w, h)
    clipped = BBox(max(0, roi.x0), max(0, roi.y0), min(w, roi.x1), min(h, roi.y1))
    if clipped.width <= 0 or clipped.height <= 0:
        raise ValueError(f"ROI sayfanın dışında: {roi}")
    return image[clipped.y0 : clipped.y1, clipped.x0 : clipped.x1].copy(), clipped


_DROPCAP_MIN_LINES = 1.8
_DROPCAP_MAX_LINES = 5.0
_GLYPH_HEIGHT = 100
_TITLE_MARK_MIN = 1.4
_TITLE_MARK_MAX = 6.0
_TITLE_MARK_ZONE = 0.45
_TITLE_MARK_CENTER = 0.15


def find_dropcap(image: np.ndarray, lines: list[Line]) -> BBox | None:
    """Locate a drop cap: a glyph 1.8–5 line heights tall that sits on the body's left
    margin while at least two text lines start to its right, beside it."""
    texts = [line for line in lines if line.words]
    if len(texts) < 3:
        return None
    body_h = float(np.median([line.height for line in texts]))
    normal = [line for line in texts if line.height < 1.5 * body_h] or texts
    widest = max(line.bbox.width for line in normal)
    left = float(np.median([line.bbox.x0 for line in normal if line.bbox.width >= 0.8 * widest]))
    ink = binarize(image)
    count, _, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    candidates = []
    for i in range(1, count):
        x, y, w, h, _ = (int(v) for v in stats[i])
        if not (_DROPCAP_MIN_LINES * body_h <= h <= _DROPCAP_MAX_LINES * body_h):
            continue
        if not (0.3 * body_h <= w <= 4 * body_h) or abs(x - left) > 0.6 * body_h:
            continue
        box = BBox(x, y, x + w, y + h)
        beside = [
            line
            for line in normal
            if y <= (line.bbox.y0 + line.bbox.y1) / 2 <= y + h and line.bbox.x1 > box.x1 + 2 * body_h
        ]
        if len(beside) >= 2 or (beside and any(box.contains_center_of(wd.bbox) for ln in texts for wd in ln.words)):
            candidates.append(box)
    return min(candidates, key=lambda b: b.y0) if candidates else None


def find_unread_marks(image: np.ndarray, lines: list[Line]) -> list[BBox]:
    """Large centred marks in the upper part of the page that no OCR word covers, such
    as chapter numbers line OCR skips. Neighbouring glyphs (``1`` ``2``) are merged."""
    texts = [line for line in lines if line.words]
    if not texts:
        return []
    body_h = float(np.median([line.height for line in texts]))
    height, width = image.shape[:2]
    words = [w.bbox for line in texts for w in line.words]
    count, _, stats, _ = cv2.connectedComponentsWithStats(binarize(image), connectivity=8)
    boxes: list[BBox] = []
    for i in range(1, count):
        x, y, w, h, _ = (int(v) for v in stats[i])
        box = BBox(x, y, x + w, y + h)
        if not (_TITLE_MARK_MIN * body_h <= h <= _TITLE_MARK_MAX * body_h) or w > 4 * h:
            continue
        if (y + h / 2) > _TITLE_MARK_ZONE * height or abs(x + w / 2 - width / 2) > _TITLE_MARK_CENTER * width:
            continue
        if any(box.intersects(word) for word in words):
            continue
        boxes.append(box)
    boxes.sort(key=lambda b: b.x0)
    merged: list[BBox] = []
    for box in boxes:
        if merged:
            last = merged[-1]
            overlap = min(last.y1, box.y1) - max(last.y0, box.y0)
            if overlap > 0.5 * min(last.height, box.height) and box.x0 - last.x1 <= 0.6 * max(last.height, box.height):
                merged[-1] = last.union(box)
                continue
        merged.append(box)
    return merged


def is_bar_ornament(image: np.ndarray, box: BBox) -> bool:
    """Detect decorative vertical-bar rule lines (``||||||||||``) purely from geometry.

    Requires at least 6 narrow vertical bars (``h/w >= 1.8``) of uniform height and
    regular horizontal spacing, making up at least 90% of all non-speck components in
    the line box so Roman numerals (``III``), digits (``1111``) and ``l``/``I``-heavy
    body lines are never misclassified.
    """
    h_img, w_img = image.shape[:2]
    pad = 4
    x0 = max(0, box.x0 - pad)
    y0 = max(0, box.y0 - pad)
    x1 = min(w_img, box.x1 + pad)
    y1 = min(h_img, box.y1 + pad)
    if x1 - x0 < 20 or y1 - y0 < 8:
        return False
    crop = image[y0:y1, x0:x1]
    if crop.ndim == 3:
        crop = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    ink = binarize(crop) if float(crop.mean()) > 127.0 else (crop > 0).astype(np.uint8) * 255
    count, _, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    components: list[tuple[int, int, int, int]] = []
    for i in range(1, count):
        cx, cy, cw, ch, area = (int(v) for v in stats[i])
        if area < 8 or ch < 6:
            continue
        components.append((cx, cy, cw, ch))
    if len(components) < _BAR_MIN_COUNT:
        return False

    heights = [ch for _, _, _, ch in components]
    med_h = float(np.median(heights))
    if med_h < 8.0:
        return False

    bars = [
        (cx, cy, cw, ch)
        for cx, cy, cw, ch in components
        if ch / max(1, cw) >= _BAR_MIN_ASPECT
        and abs(ch - med_h) <= _BAR_HEIGHT_TOL * med_h
    ]
    if len(bars) < _BAR_MIN_COUNT or len(bars) / len(components) < _BAR_MIN_RATIO:
        return False

    bars.sort(key=lambda b: b[0])
    centers_y = [cy + ch / 2.0 for _, cy, _, ch in bars]
    if float(np.std(centers_y)) > 0.35 * med_h:
        return False

    gaps = [bars[i + 1][0] - (bars[i][0] + bars[i][2]) for i in range(len(bars) - 1)]
    positive_gaps = [g for g in gaps if g > 0]
    if len(positive_gaps) < len(gaps) * 0.8:
        return False
    med_gap = float(np.median(positive_gaps))
    if med_gap <= 0 or med_gap > 2.5 * med_h:
        return False
    regular = sum(1 for g in positive_gaps if abs(g - med_gap) <= _BAR_GAP_TOL * max(med_gap, 2.0))
    return regular / len(positive_gaps) >= 0.75


def isolate_glyph(image: np.ndarray, box: BBox) -> np.ndarray:
    """Ink components lying wholly inside ``box`` (always at least the largest one) on a
    white canvas, scaled to a height a single-character recogniser handles well. Bits of
    neighbouring text that reach into the box are left out."""
    region = image[box.y0 : box.y1, box.x0 : box.x1]
    ink = binarize(region)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    if count < 2:
        return region.copy()
    h, w = region.shape[:2]
    keep = [i for i in range(1, count) if stats[i, 0] > 0 and stats[i, 1] > 0 and stats[i, 0] + stats[i, 2] < w and stats[i, 1] + stats[i, 3] < h]
    keep.append(1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA])))
    clean = np.where(np.isin(labels, keep), 0, 255).astype(np.uint8)
    scale = min(1.0, _GLYPH_HEIGHT / max(1, clean.shape[0]))
    if scale < 1.0:
        clean = cv2.resize(clean, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    pad = max(20, clean.shape[0] // 2)
    return cv2.copyMakeBorder(clean, pad, pad, 2 * pad, 2 * pad, cv2.BORDER_CONSTANT, value=255)


def extract_inverted_banner(image: np.ndarray) -> np.ndarray | None:
    """Extract white-on-black text inside a dark decorative chapter banner in the top 42%
    of a page, returning black text on a clean white canvas ready for OCR. Returns ``None``
    when no large dark banner component exists."""
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
    h, w = gray.shape[:2]
    if h < 100 or w < 100:
        return None
    top = gray[: int(h * 0.42), :]
    dark = (top < 120).astype(np.uint8) * 255
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9))
    closed = cv2.morphologyEx(dark, cv2.MORPH_CLOSE, kernel)

    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(closed, connectivity=8)
    best_label = -1
    best_area = 0
    for lbl in range(1, num_labels):
        cw = int(stats[lbl, cv2.CC_STAT_WIDTH])
        ch = int(stats[lbl, cv2.CC_STAT_HEIGHT])
        area = int(stats[lbl, cv2.CC_STAT_AREA])
        if cw >= w * 0.15 and ch >= h * 0.04 and area > best_area:
            best_area = area
            best_label = lbl
    if best_label < 0:
        return None

    cloud = (labels == best_label).astype(np.uint8) * 255
    ff = cloud.copy()
    ff_mask = np.zeros((ff.shape[0] + 2, ff.shape[1] + 2), np.uint8)
    cv2.floodFill(ff, ff_mask, (0, 0), 255)
    filled = cv2.bitwise_or(cloud, cv2.bitwise_not(ff))

    x, y, bw, bh = (int(v) for v in stats[best_label, :4])
    pad = 20
    x0, y0 = max(0, x - pad), max(0, y - pad)
    x1, y1 = min(w, x + bw + pad), min(top.shape[0], y + bh + pad)

    roi_gray = top[y0:y1, x0:x1]
    roi_filled = filled[y0:y1, x0:x1]
    erode_k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    inner = cv2.erode(roi_filled, erode_k) > 0

    text_mask = (inner & (roi_gray > 140)).astype(np.uint8) * 255
    # Drop tiny speckle noise (< 15 px) while preserving letters and punctuation
    c_num, c_lbl, c_stats, _ = cv2.connectedComponentsWithStats(text_mask, connectivity=8)
    clean_mask = np.zeros_like(text_mask)
    kept_any = False
    for i in range(1, c_num):
        if int(c_stats[i, cv2.CC_STAT_AREA]) >= 15:
            clean_mask[c_lbl == i] = 255
            kept_any = True
    if not kept_any:
        return None

    out = np.full_like(roi_gray, 255)
    out[clean_mask > 0] = 0
    return out


class PageImageCache:
    def __init__(self, pdf_sha256: str, root: Path | None = None) -> None:
        self.directory = (root or cache_root()) / pdf_sha256

    def path_for(self, pdf_index: int, half: PageHalf, dpi: int, stage: str = "render") -> Path:
        return self.directory / f"{pdf_index:04d}_{half.value}_{dpi}_{stage}.png"

    def get(self, pdf_index: int, half: PageHalf, dpi: int, stage: str = "render") -> np.ndarray | None:
        path = self.path_for(pdf_index, half, dpi, stage)
        if not path.exists():
            return None
        try:
            return load_image(path)
        except ValueError:
            path.unlink(missing_ok=True)
            return None

    def put(self, pdf_index: int, half: PageHalf, dpi: int, image: np.ndarray, stage: str = "render") -> Path | None:
        """A cache that cannot be written (disk full, file held by another reader) only
        costs a later re-render, so the failure is logged and swallowed."""
        path = self.path_for(pdf_index, half, dpi, stage)
        try:
            save_image(path, image)
        except OSError:
            log.warning("Önbelleğe yazılamadı: %s", path, exc_info=True)
            return None
        return path
