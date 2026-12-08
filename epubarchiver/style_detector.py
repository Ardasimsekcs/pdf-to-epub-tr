from __future__ import annotations

import logging
import math
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
import pymupdf

from .image_processing import PDF_LOCK, PageImageCache, binarize, enhance
from .models import BBox, Line, LineRole, Page, PageStatus, Project, SourceKind, Style, StyleStatus, Word
from .pipeline import PageRef, display_image
from .turkish import tr_upper

log = logging.getLogger(__name__)

StyleProgressCallback = Callable[[int, int, int], None]

_SKIP_DETECT_ROLES = {LineRole.ORNAMENT, LineRole.DROPCAP}
_MARGIN_ROLES = {LineRole.HEADER, LineRole.FOOTER, LineRole.PAGE_NUMBER}

# Italic shear search grid (§3.4: -20°…+5°)
_SLANT_ANGLES = np.arange(-20.0, 5.5, 1.0)
_SLANT_MIN_ANGLE = -6.0
_SLANT_MIN_GAIN = 1.05
_SLANT_MIN_ASYM = 1.45
_SLANT_MIN_L2_ASYM = 1.05
_SLANT_NEIGHBOR_ANGLE = -3.0
_SLANT_NEIGHBOR_ASYM = 1.15
_PUNCT_HEIGHT_RATIO = 0.42
_OPEN_QUOTES = "“\"‘'«("
_CLOSE_QUOTES = "”\"’'»)"
_APOSTROPHES = ("’", "'")

# Bold stroke-thickness parameters (§3.4: distance transform relative to page median)
_BOLD_SCALE_EXPONENT = 0.65
_BOLD_THRESHOLD = 1.22
_BOLD_ITALIC_THRESHOLD = 1.15
_BOLD_NEIGHBOR_THRESHOLD = 1.15
_BOLD_MIN_RAW_RATIO = 1.02
_BODY_LINE_SCALE_TOLERANCE = 1.25
_DEFAULT_CAP_TO_BODY_RATIO = 0.68


@dataclass
class StyleBox:
    page_number: int
    word_ids: list[str]
    text: str
    context: str
    style: Style
    bbox: BBox
    status: StyleStatus = StyleStatus.PENDING
    score: float = 0.0


@dataclass
class _WordMetrics:
    line_idx: int
    word_idx: int
    word: Word
    alnum_len: int
    has_alpha: bool
    all_upper_or_digit: bool
    dt_mean: float
    letter_h: float
    max_letter_h: float
    best_angle: float
    gain_vs_zero: float
    asym_df: float
    asym_l2: float
    rel_angle: float = 0.0
    bold_ratio: float = 0.0
    bold_raw_ratio: float = 0.0
    is_italic: bool = False
    is_bold: bool = False


def _to_grayscale(image: np.ndarray) -> np.ndarray:
    if image.ndim == 3:
        return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    return image


def _is_all_upper_or_digit(text: str) -> bool:
    has_alnum = False
    for ch in text:
        if ch.isalnum():
            has_alnum = True
            if ch.isalpha() and ch != tr_upper(ch):
                return False
    return has_alnum


def _starts_upper_no_descender(text: str) -> bool:
    for ch in text:
        if ch.isalpha():
            if ch != tr_upper(ch):
                return False
            return not any(c in text for c in "gjpqyğçŞÇ")
    return False


def _projection_sharpness(
    xf: np.ndarray,
    yc: np.ndarray,
    weights: np.ndarray,
    width: int,
    height: int,
    angle_deg: float,
) -> tuple[float, float]:
    """Vertical projection sharpness (diff energy and L2 energy) after horizontal shear."""
    tan_a = math.tan(math.radians(angle_deg))
    pad = int(math.ceil(abs(tan_a) * height)) + 3
    nbins = width + 2 * pad + 2
    shifted = xf - yc * tan_a + pad
    lo = np.floor(shifted).astype(np.int32)
    frac = shifted - lo
    profile = np.bincount(lo, weights=weights * (1.0 - frac), minlength=nbins)
    profile += np.bincount(lo + 1, weights=weights * frac, minlength=nbins)
    l2 = float(np.dot(profile, profile))
    diff = np.diff(profile)
    df = float(np.dot(diff, diff))
    return df, l2


def _strip_small_punctuation(crop_bin: np.ndarray, crop_gray: np.ndarray) -> np.ndarray:
    """Suppress small punctuation blobs (quotes, commas, dots) so roman punctuation does
    not pull an italic word's optimal shear angle back toward 0°."""
    count, labels, stats, _ = cv2.connectedComponentsWithStats(crop_bin, connectivity=8)
    if count <= 2:
        return crop_gray
    heights = [int(stats[i, cv2.CC_STAT_HEIGHT]) for i in range(1, count)]
    max_h = max(heights)
    if max_h <= 0:
        return crop_gray
    keep = np.zeros(count, dtype=bool)
    min_h = _PUNCT_HEIGHT_RATIO * max_h
    for i in range(1, count):
        if int(stats[i, cv2.CC_STAT_HEIGHT]) >= min_h:
            keep[i] = True
    if not keep.any():
        return crop_gray
    return np.where(keep[labels], crop_gray, 0.0)


def _measure_slant(page_bin: np.ndarray, inv_gray: np.ndarray, bbox: BBox) -> tuple[float, float, float, float]:
    """Sweep shear angle in [-20°, +5°] to maximize vertical projection sharpness.

    Comparing sharpness at ``best_angle`` against its mirror ``-best_angle`` separates
    true right-leaning italic strokes from symmetric diagonal letters like roman ``v``/``V``.
    """
    h_img, w_img = inv_gray.shape[:2]
    x0, y0 = max(0, bbox.x0), max(0, bbox.y0)
    x1, y1 = min(w_img, bbox.x1), min(h_img, bbox.y1)
    if x1 - x0 < 4 or y1 - y0 < 6:
        return 0.0, 1.0, 1.0, 1.0
    crop_bin = page_bin[y0:y1, x0:x1]
    crop_gray = _strip_small_punctuation(crop_bin, inv_gray[y0:y1, x0:x1])
    ys, xs = np.nonzero(crop_gray > 0)
    if ys.size < 12:
        return 0.0, 1.0, 1.0, 1.0
    weights = crop_gray[ys, xs].astype(np.float64)
    h, w = crop_gray.shape[:2]
    yc = ys.astype(np.float64) - h / 2.0
    xf = xs.astype(np.float64)

    df_scores = np.empty(len(_SLANT_ANGLES), dtype=np.float64)
    l2_scores = np.empty(len(_SLANT_ANGLES), dtype=np.float64)
    for i, angle in enumerate(_SLANT_ANGLES):
        df_scores[i], l2_scores[i] = _projection_sharpness(xf, yc, weights, w, h, float(angle))

    idx0 = int(np.argmin(np.abs(_SLANT_ANGLES - 0.0)))
    best_idx = int(np.argmax(df_scores))
    best_angle = float(_SLANT_ANGLES[best_idx])
    gain_vs_zero = df_scores[best_idx] / max(1e-9, df_scores[idx0])
    if best_angle < -1.0:
        mirror_df, mirror_l2 = _projection_sharpness(xf, yc, weights, w, h, -best_angle)
        asym_df = df_scores[best_idx] / max(1e-9, mirror_df)
        asym_l2 = l2_scores[best_idx] / max(1e-9, mirror_l2)
    else:
        asym_df = 1.0
        asym_l2 = 1.0
    return best_angle, float(gain_vs_zero), float(asym_df), float(asym_l2)


def _measure_word_slant(page_bin: np.ndarray, inv_gray: np.ndarray, word: Word) -> tuple[float, float, float, float]:
    """Measure slant on the whole word; when a Turkish apostrophe separates an italic
    proper noun from a roman suffix (``Solgun’dan``, ``Arşi’yi``), also test the stem."""
    best = _measure_slant(page_bin, inv_gray, word.bbox)
    for sep in _APOSTROPHES:
        pos = word.text.find(sep)
        if pos >= 3 and len(word.text) - pos >= 2:
            b = word.bbox
            frac = pos / len(word.text)
            sub_x1 = b.x0 + max(8, round(b.width * frac))
            if sub_x1 < b.x1:
                stem = _measure_slant(page_bin, inv_gray, BBox(b.x0, b.y0, sub_x1, b.y1))
                if stem[0] <= _SLANT_MIN_ANGLE and stem[2] > best[2]:
                    best = stem
            break
    return best


def _extract_page_metrics(page: Page, image: np.ndarray) -> list[_WordMetrics]:
    gray = _to_grayscale(image)
    if gray.size == 0 or not page.lines:
        return []
    enhanced = enhance(gray)
    page_bin = binarize(enhanced)
    if not page_bin.any():
        return []

    dt_map = cv2.distanceTransform((page_bin > 0).astype(np.uint8), cv2.DIST_L2, 5)
    inv_gray = np.where(page_bin > 0, (255 - enhanced).astype(np.float32), 0.0)
    h_img, w_img = page_bin.shape[:2]

    metrics: list[_WordMetrics] = []
    for li, line in enumerate(page.lines):
        if line.role in _SKIP_DETECT_ROLES or not line.words:
            continue
        for wi, word in enumerate(line.words):
            b = word.bbox
            x0, y0 = max(0, b.x0), max(0, b.y0)
            x1, y1 = min(w_img, b.x1), min(h_img, b.y1)
            alnum_len = sum(1 for c in word.text if c.isalnum())
            has_alpha = any(c.isalpha() for c in word.text)
            all_upper = _is_all_upper_or_digit(word.text)

            if x1 - x0 < 2 or y1 - y0 < 4:
                dt_mean = 0.0
                letter_h = float(max(0, y1 - y0))
                max_letter_h = letter_h
                ang, g0, asym_df, asym_l2 = 0.0, 1.0, 1.0, 1.0
            else:
                crop_bin = page_bin[y0:y1, x0:x1]
                crop_dt = dt_map[y0:y1, x0:x1]
                mask = crop_bin > 0
                dt_mean = float(crop_dt[mask].mean()) if mask.any() else 0.0
                count, _, stats, _ = cv2.connectedComponentsWithStats(crop_bin, connectivity=8)
                cc_heights = [int(stats[i, cv2.CC_STAT_HEIGHT]) for i in range(1, count) if int(stats[i, cv2.CC_STAT_AREA]) >= 8]
                letter_h = float(np.percentile(cc_heights, 75)) if cc_heights else float(y1 - y0)
                max_letter_h = float(max(cc_heights)) if cc_heights else float(y1 - y0)
                ang, g0, asym_df, asym_l2 = _measure_word_slant(page_bin, inv_gray, word)

            metrics.append(
                _WordMetrics(
                    line_idx=li,
                    word_idx=wi,
                    word=word,
                    alnum_len=alnum_len,
                    has_alpha=has_alpha,
                    all_upper_or_digit=all_upper,
                    dt_mean=dt_mean,
                    letter_h=letter_h,
                    max_letter_h=max_letter_h,
                    best_angle=ang,
                    gain_vs_zero=g0,
                    asym_df=asym_df,
                    asym_l2=asym_l2,
                )
            )
    return metrics


def _quote_boundary_between(left_text: str, right_text: str) -> bool:
    """True when punctuation separates two adjacent words across a quotation boundary."""
    return left_text.rstrip().endswith(tuple(_CLOSE_QUOTES)) or right_text.lstrip().startswith(tuple(_OPEN_QUOTES))


def _classify_metrics(page: Page, metrics: list[_WordMetrics]) -> None:
    if not metrics:
        return

    active_lines = [ln for ln in page.lines if ln.words and ln.role not in _SKIP_DETECT_ROLES]
    body_h = float(np.median([ln.height for ln in active_lines])) if active_lines else 40.0

    body_ref = [
        m
        for m in metrics
        if m.alnum_len >= 3 and page.lines[m.line_idx].height <= 1.25 * body_h and m.dt_mean > 0
    ]
    if not body_ref:
        body_ref = [m for m in metrics if m.alnum_len >= 1 and m.dt_mean > 0]
    if not body_ref:
        return

    med_dt = float(np.median([m.dt_mean for m in body_ref]))
    page_med_angle = float(np.median([m.best_angle for m in body_ref]))

    cap_samples = [m.max_letter_h for m in body_ref if _starts_upper_no_descender(m.word.text) and m.max_letter_h > 0]
    body_cap_h = float(np.median(cap_samples)) if len(cap_samples) >= 2 else body_h * _DEFAULT_CAP_TO_BODY_RATIO

    by_line: dict[int, list[_WordMetrics]] = {}
    for m in metrics:
        by_line.setdefault(m.line_idx, []).append(m)

    # Line-level baseline slant (captures curved scans where a single line tilts slightly)
    line_base_angle: dict[int, float] = {}
    line_all_upper: dict[int, bool] = {}
    line_cap_h: dict[int, float] = {}
    for li, lmetrics in by_line.items():
        alnum = [m for m in lmetrics if m.alnum_len > 0]
        line_all_upper[li] = bool(alnum) and all(m.all_upper_or_digit for m in alnum)
        line_cap_h[li] = float(np.median([m.letter_h for m in alnum])) if alnum else body_cap_h
        if len(alnum) >= 5:
            med_line_ang = float(np.median([m.best_angle for m in alnum]))
            # Only use line median as baseline when the line itself isn't predominantly italic
            line_base_angle[li] = med_line_ang if abs(med_line_ang - page_med_angle) <= 4.0 else page_med_angle
        else:
            line_base_angle[li] = page_med_angle

    # 1. Per-word bold and italic scoring
    for m in metrics:
        ln_h = page.lines[m.line_idx].height
        m.rel_angle = m.best_angle - line_base_angle[m.line_idx]
        raw_ratio = m.dt_mean / max(1e-6, med_dt)
        m.bold_raw_ratio = raw_ratio

        if line_all_upper[m.line_idx]:
            scale = max(0.5, line_cap_h[m.line_idx] / max(1.0, body_cap_h))
        else:
            # Body-sized lines vary in height due to ascenders/descenders (e.g. 'g', 'y');
            # only apply font-size thickness normalization to genuinely larger heading lines.
            h_ratio = ln_h / max(1.0, body_h)
            scale = h_ratio if h_ratio > _BODY_LINE_SCALE_TOLERANCE else 1.0
        m.bold_ratio = raw_ratio / (scale ** _BOLD_SCALE_EXPONENT)

        # Italic requires alphabetic content (pure digits like page number '87' with slanted '7' are excluded)
        # and avoids boundary-clamped -20° false hits on 2-letter words like 'ya'.
        if m.has_alpha and m.alnum_len >= 1:
            strong_italic = (
                m.rel_angle <= _SLANT_MIN_ANGLE
                and m.gain_vs_zero >= _SLANT_MIN_GAIN
                and m.asym_df >= _SLANT_MIN_ASYM
                and m.asym_l2 >= _SLANT_MIN_L2_ASYM
            )
            if strong_italic and m.alnum_len <= 2 and m.rel_angle <= -19.5 and m.asym_df < 2.5:
                strong_italic = False
            m.is_italic = strong_italic

        # Italic serif faces are naturally slightly thinner than upright roman; use a
        # slightly lower bold threshold when strong italic slant is already confirmed.
        bold_thresh = _BOLD_ITALIC_THRESHOLD if m.is_italic else _BOLD_THRESHOLD
        m.is_bold = m.alnum_len >= 1 and m.bold_ratio >= bold_thresh and raw_ratio >= _BOLD_MIN_RAW_RATIO

    # 2. Same-line neighbor smoothing (handles weak-signal words inside italic/bold phrases,
    # e.g. 'O', 'se-', '“Asteroit' in italic speech or '|' inside bold '240 | ALTIN OĞUL')
    for lmetrics in by_line.values():
        n = len(lmetrics)
        # Italic neighbor promotion
        promote_italic: list[int] = []
        for i, m in enumerate(lmetrics):
            if m.is_italic or not m.has_alpha:
                continue
            left_it = i > 0 and lmetrics[i - 1].is_italic and not _quote_boundary_between(lmetrics[i - 1].word.text, m.word.text)
            right_it = i + 1 < n and lmetrics[i + 1].is_italic and not _quote_boundary_between(m.word.text, lmetrics[i + 1].word.text)
            if left_it and right_it:
                promote_italic.append(i)
            elif (left_it or right_it) and (
                (m.rel_angle <= _SLANT_NEIGHBOR_ANGLE and m.asym_df >= _SLANT_NEIGHBOR_ASYM)
                or (m.alnum_len <= 2 and m.rel_angle <= -1.0)
            ):
                promote_italic.append(i)
        for i in promote_italic:
            lmetrics[i].is_italic = True

        # Bold neighbor promotion (weak-border bold word adjacent to a strong bold word on same line)
        promote_bold: list[int] = []
        for i, m in enumerate(lmetrics):
            if m.is_bold or m.alnum_len == 0:
                continue
            left_bd = i > 0 and lmetrics[i - 1].is_bold
            right_bd = i + 1 < n and lmetrics[i + 1].is_bold
            if (left_bd and right_bd and m.bold_raw_ratio >= _BOLD_MIN_RAW_RATIO) or (
                (left_bd or right_bd)
                and m.bold_ratio >= _BOLD_NEIGHBOR_THRESHOLD
                and m.bold_raw_ratio >= _BOLD_MIN_RAW_RATIO
            ):
                promote_bold.append(i)
        for i in promote_bold:
            lmetrics[i].is_bold = True

        # Bold bridge across non-alphanumeric separators (e.g. '|' in 'PIERCE BROWN | 49')
        for i, m in enumerate(lmetrics):
            if m.is_bold or m.alnum_len > 0:
                continue
            if i > 0 and i + 1 < n and lmetrics[i - 1].is_bold and lmetrics[i + 1].is_bold:
                m.is_bold = True


def _metrics_style(m: _WordMetrics) -> Style:
    if m.is_bold and m.is_italic:
        return Style.BOLD_ITALIC
    if m.is_italic:
        return Style.ITALIC
    if m.is_bold:
        return Style.BOLD
    return Style.NORMAL


def _metrics_score(m: _WordMetrics) -> float:
    if m.is_bold and m.is_italic:
        return round(max(m.bold_ratio, m.asym_df), 3)
    if m.is_italic:
        return round(m.asym_df, 3)
    if m.is_bold:
        return round(m.bold_ratio, 3)
    return 0.0


def _collect_line_boxes(
    page_number: int,
    line: Line,
    statuses: set[StyleStatus],
    scores: dict[str, float] | None = None,
) -> list[StyleBox]:
    boxes: list[StyleBox] = []
    context = line.plain_text()
    group: list[Word] = []

    def flush() -> None:
        if not group:
            return
        style = group[0].style
        status = group[0].style_status
        box_scores = [scores[w.id] for w in group if scores and w.id in scores]
        avg_score = round(sum(box_scores) / len(box_scores), 3) if box_scores else 0.0
        boxes.append(
            StyleBox(
                page_number=page_number,
                word_ids=[w.id for w in group],
                text=" ".join(w.text for w in group),
                context=context,
                style=style,
                bbox=BBox.enclosing([w.bbox for w in group]),
                status=status,
                score=avg_score,
            )
        )
        group.clear()

    for word in line.words:
        eligible = word.style is not Style.NORMAL and word.style_status in statuses
        if not eligible:
            flush()
            continue
        if group and (group[-1].style is not word.style or group[-1].style_status is not word.style_status):
            flush()
        group.append(word)
    flush()
    return boxes


def _collect_page_boxes(
    page: Page,
    statuses: tuple[StyleStatus, ...],
    *,
    include_margins: bool = False,
    scores: dict[str, float] | None = None,
) -> list[StyleBox]:
    allowed = set(statuses)
    skip_roles = _SKIP_DETECT_ROLES if include_margins else (_SKIP_DETECT_ROLES | _MARGIN_ROLES)
    boxes: list[StyleBox] = []
    for line in page.lines:
        if line.role in skip_roles or not line.words:
            continue
        boxes.extend(_collect_line_boxes(page.number, line, allowed, scores))
    return boxes


def detect_page_styles(
    page: Page,
    image: np.ndarray,
    *,
    overwrite_decided: bool = False,
) -> list[StyleBox]:
    """Detect italic and bold words on a page from its image (§3.4).

    Born-digital pages keep their trusted text-layer styles (``APPROVED``) untouched.
    Scanned and mixed pages run distance-transform bold and shear-projection italic
    detection, marking newly detected words ``PENDING`` while preserving already
    ``APPROVED``/``REJECTED`` decisions unless ``overwrite_decided=True``.
    """
    if any(not w.id for ln in page.lines for w in ln.words):
        page.assign_ids()

    if page.source_kind is SourceKind.DIGITAL:
        return _collect_page_boxes(page, (StyleStatus.PENDING,))

    if not page.lines or image is None or image.size == 0:
        return []

    metrics = _extract_page_metrics(page, image)
    _classify_metrics(page, metrics)

    scores: dict[str, float] = {}
    for m in metrics:
        word = m.word
        decided = word.style_status in (StyleStatus.APPROVED, StyleStatus.REJECTED)
        if decided and not overwrite_decided:
            continue
        detected = _metrics_style(m)
        word.style = detected
        word.style_status = StyleStatus.PENDING if detected is not Style.NORMAL else StyleStatus.NONE
        if detected is not Style.NORMAL:
            scores[word.id] = _metrics_score(m)

    return _collect_page_boxes(page, (StyleStatus.PENDING,), scores=scores)


def collect_style_boxes(
    project: Project,
    statuses: tuple[StyleStatus, ...] = (StyleStatus.PENDING,),
) -> list[StyleBox]:
    """Group neighbouring styled words across the project into ``StyleBox`` items."""
    boxes: list[StyleBox] = []
    for page in project.pages:
        if page.status is PageStatus.NEW or not page.lines:
            continue
        boxes.extend(_collect_page_boxes(page, statuses))
    return boxes


def scan_project_styles(
    project: Project,
    *,
    progress: StyleProgressCallback | None = None,
    cancel: threading.Event | None = None,
    overwrite_decided: bool = False,
) -> list[StyleBox]:
    """Run image-based style detection across all processed scanned/mixed pages.

    Digital pages are skipped without rendering. Images are fetched through
    ``display_image`` + ``PageImageCache`` under ``PDF_LOCK`` one page at a time so
    page bitmaps are never accumulated in memory.
    """
    candidates = [p for p in project.pages if p.status is not PageStatus.NEW and p.lines]
    total = len(candidates)
    if total == 0:
        return []

    needs_pdf = any(p.source_kind is not SourceKind.DIGITAL for p in candidates)
    doc: pymupdf.Document | None = None
    cache = PageImageCache(project.pdf_sha256) if project.pdf_sha256 else None
    if needs_pdf:
        pdf = Path(project.pdf_path)
        if not pdf.is_file():
            raise FileNotFoundError(f"PDF bulunamadı: {pdf}")
        with PDF_LOCK:
            doc = pymupdf.open(pdf)

    try:
        for done, page in enumerate(candidates, start=1):
            if cancel is not None and cancel.is_set():
                break
            if page.source_kind is not SourceKind.DIGITAL and doc is not None:
                ref = PageRef(page.pdf_index, page.half)
                image = display_image(doc, ref, project.settings.dpi, cache, page.deskew_angle)
                detect_page_styles(page, image, overwrite_decided=overwrite_decided)
            if progress is not None:
                progress(done, total, page.number)
    finally:
        if doc is not None:
            with PDF_LOCK:
                doc.close()

    return collect_style_boxes(project, statuses=(StyleStatus.PENDING,))


def apply_box_decision(project: Project, box: StyleBox, status: StyleStatus) -> int:
    """Apply an approval/rejection decision to every word in ``box`` by ``word.id``."""
    page = project.page_by_number(box.page_number)
    if page is None:
        return 0
    by_id = {w.id: w for line in page.lines for w in line.words if w.id}
    updated = 0
    for wid in box.word_ids:
        word = by_id.get(wid)
        if word is None:
            continue
        if status is StyleStatus.APPROVED and word.style is Style.NORMAL and box.style is not Style.NORMAL:
            word.style = box.style
        word.style_status = status
        updated += 1
    box.status = status
    return updated
