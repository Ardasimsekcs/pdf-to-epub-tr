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
from .paths import resource_path
from .pipeline import PageRef, display_image
from .turkish import WordList, tr_upper, word_core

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

# OCR garbage filtering & high-confidence auto-approval thresholds
_GARBAGE_WORD_CONF = 50.0
_GARBAGE_LINE_CONF = 55.0
_GARBAGE_LINE_MIN_VALID = 0.40
_AUTO_ITALIC_MIN_SCORE = 2.6
_AUTO_ITALIC_MIN_ANGLE = -8.0
_AUTO_ITALIC_MIN_GAIN = 1.15
_AUTO_ITALIC_MIN_CONF = 65.0
_AUTO_BOLD_MIN_SCORE = 1.42
_AUTO_BOLD_MIN_WORD_SCORE = 1.28
_AUTO_BOLD_MIN_CONF = 70.0

_WORDLIST_CACHE: WordList | None = None
_WORDLIST_LOADED = False


def _default_wordlist() -> WordList | None:
    global _WORDLIST_CACHE, _WORDLIST_LOADED
    if not _WORDLIST_LOADED:
        _WORDLIST_LOADED = True
        path = resource_path("tr_kelimeler.txt")
        if path.is_file():
            try:
                _WORDLIST_CACHE = WordList.load(path)
            except OSError:
                _WORDLIST_CACHE = None
    return _WORDLIST_CACHE


def _word_in_wordlist(text: str, wordlist: WordList | None) -> bool:
    if wordlist is None:
        return True
    core = word_core(text)
    if not core:
        return False
    if core in wordlist:
        return True
    for sep in _APOSTROPHES:
        pos = text.find(sep)
        if pos >= 2:
            stem = word_core(text[:pos])
            if stem and stem in wordlist:
                return True
    return False


def _is_ocr_gibberish_word(word: Word, wordlist: WordList | None) -> bool:
    """True for low-confidence OCR junk or mixed-case/digit gibberish (e.g. ``bDb0oOÜu``, ``1/3-A``, ``fâaPierce``)."""
    text = word.text.strip()
    if not text:
        return True
    has_digit = any(c.isdigit() for c in text)
    has_alpha = any(c.isalpha() for c in text)
    if has_digit and has_alpha:
        # Allow Turkish ordinal/number suffixes like "3’üncü", "1984’te", "1."
        before_apos = text
        for sep in _APOSTROPHES:
            pos = text.find(sep)
            if pos > 0:
                before_apos = text[:pos]
                break
        if any(c.isalpha() for c in before_apos) and any(c.isdigit() for c in before_apos):
            return True

    # Internal lower→upper transitions before apostrophe (e.g. "bDb0oOÜu", "fâaPierce")
    stem = text
    for sep in _APOSTROPHES:
        pos = text.find(sep)
        if pos > 0:
            stem = text[:pos]
            break
    letters = [c for c in stem if c.isalpha()]
    if len(letters) >= 3:
        lower_to_upper = sum(
            1 for a, b in zip(letters, letters[1:]) if a != tr_upper(a) and b == tr_upper(b)
        )
        if lower_to_upper >= 2:
            return True
        if lower_to_upper >= 1 and (word.conf < 85.0 or not _word_in_wordlist(text, wordlist)):
            return True

    if word.conf < _GARBAGE_WORD_CONF and has_alpha and not _word_in_wordlist(text, wordlist):
        return True
    return False


def _is_ocr_garbage_line(line: Line, wordlist: WordList | None) -> bool:
    """True when a line has very low OCR confidence and mostly out-of-vocabulary tokens."""
    if not line.words or line.mean_conf >= _GARBAGE_LINE_CONF:
        return False
    alpha_words = [w for w in line.words if any(c.isalpha() for c in w.text)]
    if len(alpha_words) < 2:
        return all(_is_ocr_gibberish_word(w, wordlist) for w in alpha_words)
    if wordlist is None:
        return False
    valid = sum(1 for w in alpha_words if _word_in_wordlist(w.text, wordlist))
    return (valid / len(alpha_words)) < _GARBAGE_LINE_MIN_VALID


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
    wordlist = _default_wordlist()
    garbage_lines = {
        li for li in by_line if page.lines[li].role is LineRole.BODY and _is_ocr_garbage_line(page.lines[li], wordlist)
    }
    for m in metrics:
        line_role = page.lines[m.line_idx].role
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

        if m.line_idx in garbage_lines or (line_role is LineRole.BODY and _is_ocr_gibberish_word(m.word, wordlist)):
            continue

        # Single-character body tokens do not independently trigger style detection
        # (they can still be promoted by adjacent styled neighbors in step 2).
        min_independent_len = 2 if line_role is LineRole.BODY else 1

        # Italic requires alphabetic content (pure digits like page number '87' with slanted '7' are excluded)
        # and avoids boundary-clamped -20° false hits on 2-letter words like 'ya'.
        if m.has_alpha and m.alnum_len >= min_independent_len:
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
        m.is_bold = m.alnum_len >= min_independent_len and m.bold_ratio >= bold_thresh and raw_ratio >= _BOLD_MIN_RAW_RATIO

    # 2. Joint evaluation of line-end hyphenated fragments (e.g. "Az-" + next line's first word)
    # before same-line neighbor smoothing so an orphan fragment cannot promote a 1-char neighbor.
    _reconcile_hyphenated_pairs(page, by_line, garbage_lines)

    # 3. Same-line neighbor smoothing (handles weak-signal words inside italic/bold phrases,
    # e.g. 'O', 'se-', '“Asteroit' in italic speech or '|' inside bold '240 | ALTIN OĞUL')
    for li, lmetrics in by_line.items():
        if li in garbage_lines:
            continue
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

    # 4. Suppress any remaining standalone 1-char body hits that lack a styled neighbor
    for li, lmetrics in by_line.items():
        if page.lines[li].role is not LineRole.BODY:
            continue
        n = len(lmetrics)
        for i, m in enumerate(lmetrics):
            if m.alnum_len > 1:
                continue
            if m.is_italic:
                has_it_nb = (i > 0 and lmetrics[i - 1].is_italic) or (i + 1 < n and lmetrics[i + 1].is_italic)
                if not has_it_nb:
                    m.is_italic = False
            if m.is_bold:
                has_bd_nb = (i > 0 and lmetrics[i - 1].is_bold) or (i + 1 < n and lmetrics[i + 1].is_bold)
                if not has_bd_nb:
                    m.is_bold = False


def _reconcile_hyphenated_pairs(
    page: Page,
    by_line: dict[int, list[_WordMetrics]],
    garbage_lines: set[int],
) -> None:
    """Evaluate a line-end hyphenated fragment together with the next line's continuation.

    Prevents orphan fragments like ``Az-`` from becoming standalone style candidates when
    the rest of the word on the next line is normal, and harmonizes genuine styled splits.
    """
    ordered = sorted(by_line)
    for pos in range(len(ordered) - 1):
        li = ordered[pos]
        next_li = ordered[pos + 1]
        if li in garbage_lines or next_li in garbage_lines:
            continue
        if page.lines[li].role is not LineRole.BODY or page.lines[next_li].role is not LineRole.BODY:
            continue
        cur_line = by_line[li]
        nxt_line = by_line[next_li]
        if not cur_line or not nxt_line:
            continue
        last_m = cur_line[-1]
        first_m = nxt_line[0]
        raw_last = last_m.word.text.rstrip()
        if not raw_last.endswith("-") or last_m.alnum_len < 1 or first_m.alnum_len < 1:
            continue

        prev_it = len(cur_line) >= 2 and cur_line[-2].is_italic
        next_it = len(nxt_line) >= 2 and nxt_line[1].is_italic
        prev_bd = len(cur_line) >= 2 and cur_line[-2].is_bold
        next_bd = len(nxt_line) >= 2 and nxt_line[1].is_bold
        total_len = last_m.alnum_len + first_m.alnum_len

        if last_m.is_italic != first_m.is_italic:
            comb_asym = (last_m.asym_df * last_m.alnum_len + first_m.asym_df * first_m.alnum_len) / total_len
            comb_ang = (last_m.rel_angle * last_m.alnum_len + first_m.rel_angle * first_m.alnum_len) / total_len
            if last_m.is_italic and not first_m.is_italic:
                if prev_it or (comb_asym >= _SLANT_MIN_ASYM and comb_ang <= _SLANT_MIN_ANGLE):
                    if first_m.has_alpha and (first_m.rel_angle <= _SLANT_NEIGHBOR_ANGLE or first_m.alnum_len <= 3):
                        first_m.is_italic = True
                else:
                    last_m.is_italic = False
            elif first_m.is_italic and not last_m.is_italic:
                if next_it or (comb_asym >= _SLANT_MIN_ASYM and comb_ang <= _SLANT_MIN_ANGLE):
                    if last_m.has_alpha and (last_m.rel_angle <= _SLANT_NEIGHBOR_ANGLE or last_m.alnum_len <= 3):
                        last_m.is_italic = True

        if last_m.is_bold != first_m.is_bold:
            comb_bold = (last_m.bold_ratio * last_m.alnum_len + first_m.bold_ratio * first_m.alnum_len) / total_len
            if last_m.is_bold and not first_m.is_bold:
                if prev_bd or comb_bold >= _BOLD_THRESHOLD:
                    if first_m.bold_ratio >= _BOLD_NEIGHBOR_THRESHOLD and first_m.bold_raw_ratio >= _BOLD_MIN_RAW_RATIO:
                        first_m.is_bold = True
                    elif not prev_bd:
                        last_m.is_bold = False
                else:
                    last_m.is_bold = False
            elif first_m.is_bold and not last_m.is_bold:
                if next_bd or comb_bold >= _BOLD_THRESHOLD:
                    if last_m.bold_ratio >= _BOLD_NEIGHBOR_THRESHOLD and last_m.bold_raw_ratio >= _BOLD_MIN_RAW_RATIO:
                        last_m.is_bold = True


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


def _should_auto_approve_run(line_role: LineRole, style: Style, run: list[_WordMetrics]) -> bool:
    """Return True when a contiguous detected style run is high-confidence enough to auto-approve."""
    if not run:
        return False
    if line_role is LineRole.CHAPTER_TITLE and style is Style.BOLD:
        return True
    alnum_words = [m for m in run if m.alnum_len > 0]
    if not alnum_words:
        return False
    if min(m.word.conf for m in alnum_words) < _AUTO_ITALIC_MIN_CONF:
        return False

    def italic_ok() -> bool:
        alpha = [m for m in alnum_words if m.has_alpha]
        if not alpha:
            return False
        avg_asym = sum(m.asym_df for m in alpha) / len(alpha)
        avg_ang = sum(m.rel_angle for m in alpha) / len(alpha)
        avg_gain = sum(m.gain_vs_zero for m in alpha) / len(alpha)
        return (
            avg_asym >= _AUTO_ITALIC_MIN_SCORE
            and avg_ang <= _AUTO_ITALIC_MIN_ANGLE
            and avg_gain >= _AUTO_ITALIC_MIN_GAIN
        )

    def bold_ok() -> bool:
        if min(m.word.conf for m in alnum_words) < _AUTO_BOLD_MIN_CONF:
            return False
        avg_bold = sum(m.bold_ratio for m in alnum_words) / len(alnum_words)
        min_bold = min(m.bold_ratio for m in alnum_words)
        return avg_bold >= _AUTO_BOLD_MIN_SCORE and min_bold >= _AUTO_BOLD_MIN_WORD_SCORE

    if style is Style.ITALIC:
        return italic_ok()
    if style is Style.BOLD:
        return bold_ok()
    if style is Style.BOLD_ITALIC:
        return italic_ok() and bold_ok()
    return False


def _collect_line_boxes(
    page_number: int,
    line: Line,
    statuses: set[StyleStatus],
    scores: dict[str, float] | None = None,
    *,
    auto_only: bool = False,
) -> list[StyleBox]:
    boxes: list[StyleBox] = []
    context = line.plain_text()
    group: list[Word] = []

    def flush() -> None:
        if not group:
            return
        style = group[0].style
        status = group[0].style_status
        box_scores: list[float] = []
        for w in group:
            if scores and w.id in scores:
                box_scores.append(scores[w.id])
            elif w.style_score > 0.0:
                box_scores.append(w.style_score)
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
        if eligible and auto_only and not word.style_auto:
            eligible = False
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
    auto_only: bool = False,
) -> list[StyleBox]:
    allowed = set(statuses)
    skip_roles = _SKIP_DETECT_ROLES if include_margins else (_SKIP_DETECT_ROLES | _MARGIN_ROLES)
    boxes: list[StyleBox] = []
    for line in page.lines:
        if line.role in skip_roles or not line.words:
            continue
        boxes.extend(_collect_line_boxes(page.number, line, allowed, scores, auto_only=auto_only))
    return boxes


def excluded_style_pages(project: Project) -> set[int]:
    """Page numbers excluded from style scanning and review.

    - The front cover (lowest ``pdf_index``) and back cover (highest ``pdf_index``) are
      always excluded when the project spans at least 3 PDF pages, regardless of
      ``include_front_matter`` or whether chapters have been detected.
    - Front-matter pages before the first chapter are excluded unless
      ``settings.include_front_matter`` is enabled.
    """
    excluded: set[int] = set()
    if not project.pages:
        return excluded

    pdf_indices = {p.pdf_index for p in project.pages}
    if len(pdf_indices) >= 3:
        min_idx = min(pdf_indices)
        max_idx = max(pdf_indices)
        for p in project.pages:
            if p.pdf_index == min_idx or p.pdf_index == max_idx:
                excluded.add(p.number)

    if project.chapters and not project.settings.include_front_matter:
        first_lid = project.chapters[0].start_line_id
        first_page_num: int | None = None
        for p in project.pages:
            if any(ln.id == first_lid for ln in p.lines):
                first_page_num = p.number
                break
        if first_page_num is not None:
            for p in project.pages:
                if p.number < first_page_num:
                    excluded.add(p.number)

    return excluded


def detect_page_styles(
    page: Page,
    image: np.ndarray,
    *,
    overwrite_decided: bool = False,
    auto_approve: bool = False,
) -> list[StyleBox]:
    """Detect italic and bold words on a page from its image (§3.4).

    Born-digital pages keep their trusted text-layer styles (``APPROVED``) untouched.
    Scanned and mixed pages run distance-transform bold and shear-projection italic
    detection, marking newly detected words ``PENDING`` (or ``APPROVED`` with
    ``style_auto=True`` when ``auto_approve=True`` and confidence is high) while
    preserving already ``APPROVED``/``REJECTED`` decisions unless ``overwrite_decided=True``.
    """
    if any(not w.id for ln in page.lines for w in ln.words):
        page.assign_ids()

    if page.source_kind is SourceKind.DIGITAL:
        return _collect_page_boxes(page, (StyleStatus.PENDING,))

    if not page.lines or image is None or image.size == 0:
        return []

    metrics = _extract_page_metrics(page, image)
    _classify_metrics(page, metrics)

    # Group contiguous newly-detected runs per line so auto-approval is decided per phrase
    by_line: dict[int, list[_WordMetrics]] = {}
    for m in metrics:
        by_line.setdefault(m.line_idx, []).append(m)

    scores: dict[str, float] = {}
    for li, lmetrics in by_line.items():
        line_role = page.lines[li].role
        run: list[_WordMetrics] = []
        run_style = Style.NORMAL

        def flush_run() -> None:
            if not run:
                return
            approve = auto_approve and _should_auto_approve_run(line_role, run_style, run)
            status = StyleStatus.APPROVED if approve else StyleStatus.PENDING
            for rm in run:
                w = rm.word
                sc = _metrics_score(rm)
                w.style = run_style
                w.style_status = status
                w.style_score = sc
                w.style_auto = approve
                scores[w.id] = sc
            run.clear()

        for m in lmetrics:
            word = m.word
            decided = word.style_status in (StyleStatus.APPROVED, StyleStatus.REJECTED)
            if decided and not overwrite_decided:
                flush_run()
                run_style = Style.NORMAL
                continue
            detected = _metrics_style(m)
            if detected is Style.NORMAL:
                flush_run()
                run_style = Style.NORMAL
                word.style = Style.NORMAL
                word.style_status = StyleStatus.NONE
                word.style_score = 0.0
                word.style_auto = False
                continue
            if run and detected is not run_style:
                flush_run()
            run_style = detected
            run.append(m)
        flush_run()

    return _collect_page_boxes(page, (StyleStatus.PENDING,), scores=scores)


def collect_style_boxes(
    project: Project,
    statuses: tuple[StyleStatus, ...] = (StyleStatus.PENDING,),
    *,
    auto_only: bool = False,
) -> list[StyleBox]:
    """Group neighbouring styled words across the project into ``StyleBox`` items."""
    excluded = excluded_style_pages(project)
    boxes: list[StyleBox] = []
    for page in project.pages:
        if page.status is PageStatus.NEW or not page.lines or page.number in excluded:
            continue
        boxes.extend(_collect_page_boxes(page, statuses, auto_only=auto_only))
    return boxes


def scan_project_styles(
    project: Project,
    *,
    progress: StyleProgressCallback | None = None,
    cancel: threading.Event | None = None,
    overwrite_decided: bool = False,
    auto_approve: bool = True,
) -> list[StyleBox]:
    """Run image-based style detection across all processed scanned/mixed pages.

    Digital pages and excluded cover/front-matter pages are skipped without rendering.
    Images are fetched through ``display_image`` + ``PageImageCache`` under ``PDF_LOCK``
    one page at a time so page bitmaps are never accumulated in memory.
    """
    excluded = excluded_style_pages(project)
    candidates = [p for p in project.pages if p.status is not PageStatus.NEW and p.lines and p.number not in excluded]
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
                detect_page_styles(page, image, overwrite_decided=overwrite_decided, auto_approve=auto_approve)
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
        word.style_auto = False
        updated += 1
    box.status = status
    return updated
