from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
import pymupdf

from .models import BBox, PageHalf
from .paths import cache_root

REFERENCE_DPI = 300
_SPREAD_ASPECT = 1.15
_GUTTER_BAND = 0.15
_DARK_GUTTER_INK = 0.5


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
    ok, encoded = cv2.imencode(".png", image)
    if not ok:
        raise ValueError(f"Görüntü kodlanamadı: {path}")
    tmp = path.with_name(path.name + ".tmp")
    encoded.tofile(str(tmp))
    tmp.replace(path)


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
    text blocks marks the split.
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
        return SpreadSplit(left_end=start, right_start=end + 1)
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

    def put(self, pdf_index: int, half: PageHalf, dpi: int, image: np.ndarray, stage: str = "render") -> Path:
        path = self.path_for(pdf_index, half, dpi, stage)
        save_image(path, image)
        return path
