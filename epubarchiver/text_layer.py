from __future__ import annotations

from dataclasses import dataclass, field

import pymupdf

from .image_processing import REFERENCE_DPI, SpreadSplit
from .models import BBox, Line, PageHalf, Source, SourceKind, Style, StyleStatus, Word
from .turkish import WordList, kindle_safe

_ITALIC_FLAG = 1 << 1
_BOLD_FLAG = 1 << 4
_SOFT_HYPHEN = "­"
_IMAGE_COVERAGE = 0.5
_MIN_WORDS = 5
_MAX_MERGE_HEIGHT_RATIO = 1.5


@dataclass
class TextLayerResult:
    lines: list[Line] = field(default_factory=list)
    valid_ratio: float = 0.0
    word_count: int = 0
    source_kind: SourceKind = SourceKind.SCANNED
    usable: bool = False


def span_style(flags: int, font: str) -> Style:
    name = font.lower()
    # Split font suffix tokens like "MinionPro-BoldIt", "Times-BdIt", "Georgia-SemiboldItalic"
    suffix = name.rsplit("-", 1)[-1] if "-" in name else name
    italic = (
        bool(flags & _ITALIC_FLAG)
        or "italic" in name
        or "oblique" in name
        or suffix.endswith("it")
        or suffix.endswith("bi")
    )
    bold = (
        bool(flags & _BOLD_FLAG)
        or "bold" in name
        or "black" in name
        or "heavy" in name
        or "demi" in name
        or "semibold" in name
        or suffix.startswith("bd")
        or suffix.endswith("bi")
    )
    if italic and bold:
        return Style.BOLD_ITALIC
    if italic:
        return Style.ITALIC
    if bold:
        return Style.BOLD
    return Style.NORMAL


def classify_page(page: pymupdf.Page, has_text: bool) -> SourceKind:
    area = abs(page.rect)
    covered = 0.0
    for info in page.get_image_info():
        covered = max(covered, abs(pymupdf.Rect(info["bbox"]) & page.rect))
    has_scan = area > 0 and covered / area >= _IMAGE_COVERAGE
    if has_text and has_scan:
        return SourceKind.MIXED
    if has_text:
        return SourceKind.DIGITAL
    return SourceKind.SCANNED


@dataclass
class _Char:
    c: str
    bbox: tuple[float, float, float, float]
    style: Style


class _WordBuilder:
    def __init__(self, scale: float) -> None:
        self.scale = scale
        self.chars: list[_Char] = []

    def add(self, char: _Char) -> None:
        self.chars.append(char)

    def flush(self, words: list[Word], trust_styles: bool) -> None:
        if not self.chars:
            return
        text = "".join(ch.c for ch in self.chars)
        x0 = min(ch.bbox[0] for ch in self.chars)
        y0 = min(ch.bbox[1] for ch in self.chars)
        x1 = max(ch.bbox[2] for ch in self.chars)
        y1 = max(ch.bbox[3] for ch in self.chars)
        counts: dict[Style, int] = {}
        for ch in self.chars:
            if not ch.c.isspace():
                counts[ch.style] = counts.get(ch.style, 0) + 1
        style = max(counts, key=lambda s: counts[s]) if counts and trust_styles else Style.NORMAL
        self.chars = []
        bbox = BBox(round(x0 * self.scale), round(y0 * self.scale), round(x1 * self.scale), round(y1 * self.scale))
        words.append(
            Word(
                text=text,
                bbox=bbox,
                conf=100.0,
                style=style,
                style_status=StyleStatus.NONE if style is Style.NORMAL else StyleStatus.APPROVED,
                source=Source.TEXTLAYER,
            )
        )


def _finish_word_text(word: Word, at_line_end: bool) -> str:
    text = word.text
    if at_line_end and text.endswith(_SOFT_HYPHEN):
        text = text[:-1] + "-"
    return kindle_safe(text).strip()


def _raw_lines(page: pymupdf.Page, scale: float, trust_styles: bool) -> list[list[Word]]:
    """Words in the coordinates of the rendered (rotation-applied) page.

    Text extraction reports unrotated coordinates, so every glyph box is mapped through
    the page's rotation matrix; glyphs outside the visible page are dropped.
    """
    raw = page.get_text("rawdict")
    matrix = page.rotation_matrix
    visible = page.rect
    result: list[list[Word]] = []
    for block in raw.get("blocks", []):
        for line in block.get("lines", []):
            words: list[Word] = []
            builder = _WordBuilder(scale)
            for span in line.get("spans", []):
                style = span_style(span.get("flags", 0), span.get("font", ""))
                for ch in span.get("chars", []):
                    c = ch["c"]
                    if c.isspace():
                        builder.flush(words, trust_styles)
                        continue
                    box = pymupdf.Rect(ch["bbox"]) * matrix
                    box.normalize()
                    if not box.intersects(visible):
                        continue
                    builder.add(_Char(c, (box.x0, box.y0, box.x1, box.y1), style))
            builder.flush(words, trust_styles)
            cleaned: list[Word] = []
            for i, word in enumerate(words):
                word.text = _finish_word_text(word, at_line_end=i == len(words) - 1)
                if word.text:
                    cleaned.append(word)
            if cleaned:
                result.append(cleaned)
    return result


def _merge_rows(rows: list[list[Word]]) -> list[Line]:
    """Join fragments that sit on the same baseline (e.g. a letter-spaced running head
    split into several PDF lines) and order the result top to bottom. Fragments of very
    different height (a drop cap beside body lines) are never joined."""
    lines = [Line.from_words(sorted(words, key=lambda w: w.bbox.x0)) for words in rows]
    lines.sort(key=lambda ln: (ln.bbox.y0 + ln.bbox.y1) / 2)
    merged: list[Line] = []
    for line in lines:
        if merged:
            last = merged[-1]
            overlap = min(last.bbox.y1, line.bbox.y1) - max(last.bbox.y0, line.bbox.y0)
            short, tall = sorted((max(1, last.bbox.height), max(1, line.bbox.height)))
            if tall / short < _MAX_MERGE_HEIGHT_RATIO and overlap > 0.5 * short and not last.bbox.intersects(line.bbox):
                last.words = sorted(last.words + line.words, key=lambda w: w.bbox.x0)
                last.refresh_bbox()
                last.height = last.bbox.height
                continue
        merged.append(line)
    return merged


def _select_half(lines: list[Line], half: PageHalf, split: SpreadSplit | None) -> list[Line]:
    if half is PageHalf.FULL or split is None:
        return lines
    offset = split.half_offset(half)
    selected: list[Line] = []
    for line in lines:
        if half is PageHalf.LEFT:
            words = [w for w in line.words if (w.bbox.x0 + w.bbox.x1) / 2 < split.left_end]
        else:
            words = [w for w in line.words if (w.bbox.x0 + w.bbox.x1) / 2 >= split.right_start]
        for w in words:
            w.bbox = w.bbox.shifted(-offset, 0)
        if words:
            selected.append(Line.from_words(words, height=line.height))
    return selected


def extract(
    doc: pymupdf.Document,
    index: int,
    wordlist: WordList,
    dpi: int = REFERENCE_DPI,
    half: PageHalf = PageHalf.FULL,
    split: SpreadSplit | None = None,
    min_valid: float = 0.85,
) -> TextLayerResult:
    """Read the PDF text layer as Line/Word tokens in pixel coordinates at ``dpi``.

    Styles from a born-digital layer are trusted and approved. Font flags of an OCR layer
    laid over a scan (MIXED) are another engine's guess and are ignored: every word comes
    back as normal style, and italics/bold are detected from the image instead.
    """
    page = doc[index]
    scale = dpi / 72.0
    has_text = bool(page.get_text("text").strip())
    kind = classify_page(page, has_text)
    trust_styles = kind is SourceKind.DIGITAL
    lines = _select_half(_merge_rows(_raw_lines(page, scale, trust_styles)), half, split) if has_text else []
    tokens = [w.text for line in lines for w in line.words]
    ratio = wordlist.valid_ratio(tokens)
    judged = sum(1 for t in tokens if wordlist.is_valid(t) is not None)
    return TextLayerResult(
        lines=lines,
        valid_ratio=ratio,
        word_count=len(tokens),
        source_kind=kind,
        usable=ratio >= min_valid and (judged >= _MIN_WORDS or (kind is SourceKind.DIGITAL and judged > 0)),
    )
