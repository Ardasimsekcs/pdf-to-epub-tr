from __future__ import annotations

import re
import statistics
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field

from rapidfuzz import fuzz, process

from .models import BBox, Chapter, Line, LineRole, Page, PageStatus, ParaStart, Project, SceneBreak, Source, Style, StyleStatus, Word
from .turkish import WordList, is_dialogue_dash, tr_casefold, tr_upper, word_core

_MARGIN_ZONE = 0.13
_HEADER_SIMILARITY = 80
_HEADER_MIN_PAGES = 3
_HEADER_CANDIDATES = 2
_HEADER_MAX_WORDS = 7
_TITLE_HEIGHT_RATIO = 1.4
_DROPCAP_HEIGHT_RATIO = 1.8
_ORNAMENT_HEIGHT_RATIO = 0.75
_THIN_RATIO = 0.6
_PROSE_INDENT_MAX = 3.2
_PROSE_MIN_HEIGHT_RATIO = 0.40
_PROSE_RECOVER_MIN_CONF = 55.0
_PROSE_START_QUOTES = ("“", "«", "—")
_SANDWICH_GAP = 6.0
_SUBTITLE_GAP = 3.5
_TITLE_MAX_WORDS = 8
_TITLE_LINE_SCORE = 3
_CHAPTER_SCORE = 4
_CENTER_TOLERANCE = 0.12
_TOP_WHITESPACE = 0.12
_SCENE_GAP_PITCH = 1.7
_SPECK_RATIO = 0.35
_MIN_LINES_FOR_GAPS = 4
_INDENT_RATIO = 0.8
_SHORT_LINE_RATIO = 2.0
_LONG_LINE_RATIO = 0.8
_NARROW_BLOCK = 0.6
_REPAIR_WINDOW = 12
_REPAIR_MIN_VOTES = 3
_FRONT_MATTER_PROSE = 150
_RARE_FREQUENCY = 100
_JUNK_TOKEN_LENGTH = 12

_MARGIN_ROLES = {LineRole.HEADER, LineRole.FOOTER, LineRole.PAGE_NUMBER}
_SKIPPED_ROLES = _MARGIN_ROLES | {LineRole.ORNAMENT}
_KEYWORDS = ("BÖLÜM", "KISIM", "KİSİM")
_SECTION_KEYWORDS = frozenset({
    "TEŞEKKÜR",
    "TEŞEKKÜRLER",
    "ÖNSÖZ",
    "SONSÖZ",
    "GİRİŞ",
    "EPİLOG",
    "YAZAR HAKKINDA",
})
_GENERIC_CHAPTER_RE = re.compile(r"^Bölüm\s+\d+(?:\s*\?)?$")
_PART_JUNK_RE = re.compile(r"[©®™|]+")
_ORDINALS = {
    "BİRİNCİ": 1, "İKİNCİ": 2, "ÜÇÜNCÜ": 3, "DÖRDÜNCÜ": 4, "BEŞİNCİ": 5,
    "ALTINCI": 6, "YEDİNCİ": 7, "SEKİZİNCİ": 8, "DOKUZUNCU": 9, "ONUNCU": 10,
    "ON BİRİNCİ": 11, "ON İKİNCİ": 12, "ON ÜÇÜNCÜ": 13, "ON DÖRDÜNCÜ": 14, "ON BEŞİNCİ": 15,
    "ON ALTINCI": 16, "ON YEDİNCİ": 17, "ON SEKİZİNCİ": 18, "ON DOKUZUNCU": 19, "YİRMİNCİ": 20,
}
_ROMAN = re.compile(r"^(?=[IVXLC])M{0,3}(C[MD]|D?C{0,3})(X[CL]|L?X{0,3})(I[XV]|V?I{0,3})\.?$")
_ARABIC = re.compile(r"^\d{1,3}\.?$")
_OCR_ONE = {"l", "|", "l."}
_PAGE_NUMBER = re.compile(r"^[-–—\s]*(\d{1,4}|[ivxlc]{1,7}|[IVXLC]{1,7})[-–—\s]*$")
_LOWER_ROMAN = str.maketrans("ivxlc", "IVXLC")
_SPEECH_MARKS = "“”\"‘’'«»…—–-!?"
_TRIPLED = re.compile(r"(\w)\1\1")
_SCENE_SYMBOLS = re.compile(r"^[\*⁂#~•◆◇✦✧·°\s]+$")
_SENTENCE_END = (".", "!", "?", "…", ":")
_CLOSERS = "”’\")»"
_TOC_HEADINGS = ("İÇİNDEKİLER", "CONTENTS", "BÖLÜM LİSTESİ")
_TOC_IGNORE_TITLES = {"içindekiler", "contents", "künye", "telif", "kapak", "iç kapak", "ithaf"}
_TOC_LINE_WITH_PAGE = re.compile(r"^(.+?)\s*(?:[.\-·•…_]{2,}|\s{2,}|\s+)(\d{1,4})\s*$")
_TOC_FRONT_SCAN = 25
_TOC_BACK_SCAN = 10
_LEARN_MIN_SAMPLES = 3
_LEARN_HEIGHT_RATIO = 1.25


@dataclass(frozen=True)
class ChapterPattern:
    alignment: str  # "center" | "left" | "right"
    kind: str  # "keyword" | "arabic" | "roman" | "ordinal" | "caps" | "large"
    min_height_ratio: float
    sample_count: int
    uses_ornament: bool = False

    def describe(self) -> str:
        align_tr = {"center": "ortalanmış", "left": "sola yaslı", "right": "sağa yaslı"}.get(self.alignment, self.alignment)
        kind_tr = {
            "keyword": "BÖLÜM/KISIM",
            "arabic": "sayısal",
            "roman": "Roma rakamı",
            "ordinal": "sıra sayısı",
            "caps": "büyük harf",
            "large": "büyük punto",
        }.get(self.kind, self.kind)
        orn = ", süs çizgili" if self.uses_ornament else ""
        return f"{align_tr} · {kind_tr} (≥{self.min_height_ratio:.2f}×{orn}, {self.sample_count} aday)"


@dataclass(frozen=True)
class TocEntry:
    title: str
    number: int | None
    page_ref: int | None
    source_page: int


@dataclass
class TocComparison:
    toc_pages: list[int]
    entries: list[TocEntry]
    expected_count: int
    found_count: int
    missing_entries: list[TocEntry] = field(default_factory=list)
    extra_chapter_ids: list[str] = field(default_factory=list)
    warning: str | None = None


@dataclass
class ChapterCandidate:
    page: int
    line_ids: list[str]
    title: str
    score: int
    level: int = 1
    number: int | None = None


@dataclass
class AnalysisReport:
    headers: int = 0
    page_numbers: int = 0
    ornaments: int = 0
    dropcaps: int = 0
    chapters: list[ChapterCandidate] = field(default_factory=list)
    rejected: list[ChapterCandidate] = field(default_factory=list)
    scene_breaks: list[str] = field(default_factory=list)
    front_matter: list[ChapterCandidate] = field(default_factory=list)
    back_matter: list[ChapterCandidate] = field(default_factory=list)
    promoted: list[ChapterCandidate] = field(default_factory=list)
    learned_pattern: str | None = None
    toc_comparison: TocComparison | None = None

    def numbering_gaps(self) -> list[tuple[int, int]]:
        """(after, before) pairs where the chapter numbers jump; a restart at 1 is fine."""
        gaps: list[tuple[int, int]] = []
        previous: int | None = None
        for chapter in self.chapters:
            if chapter.number is None or chapter.level == 1 and any(c.level == 2 for c in self.chapters):
                continue
            if previous is not None and chapter.number not in (previous + 1, 1):
                gaps.append((previous, chapter.number))
            previous = chapter.number
        return gaps




@dataclass
class _Metrics:
    body_height: float
    left: float
    right: float
    pitch: float

    @property
    def center(self) -> float:
        return (self.left + self.right) / 2


def _text(line: Line) -> str:
    return line.plain_text().strip()


def body_height(pages: Iterable[Page]) -> float:
    heights = [ln.height for p in pages for ln in p.lines if ln.role is LineRole.BODY and len(ln.words) >= 4]
    if not heights:
        heights = [ln.height for p in pages for ln in p.lines if ln.words]
    return float(statistics.median(heights)) if heights else 40.0


_Margins = dict[tuple[str, int], tuple[float, float]]


def _long_lines(page: Page, body_h: float) -> list[Line]:
    lines = [ln for ln in page.lines if ln.role is LineRole.BODY and ln.words and ln.height < 1.5 * body_h]
    widest = max((ln.bbox.width for ln in lines), default=0)
    return [ln for ln in lines if widest and ln.bbox.width >= _LONG_LINE_RATIO * widest]


def _margin_key(page: Page) -> tuple[str, int]:
    return page.half.value, page.number % 2


def book_margins(pages: Iterable[Page], body_h: float) -> _Margins:
    """Median text-block edges per page kind (spread half, odd/even): the fallback for
    pages with too few full lines to measure their own (chapter ends, epigraphs)."""
    samples: dict[tuple[str, int], tuple[list[float], list[float]]] = {}
    for page in pages:
        long_lines = _long_lines(page, body_h)
        if len(long_lines) >= 3:
            lefts, rights = samples.setdefault(_margin_key(page), ([], []))
            lefts.append(float(statistics.median(ln.bbox.x0 for ln in long_lines)))
            rights.append(float(statistics.median(ln.bbox.x1 for ln in long_lines)))
    return {key: (float(statistics.median(ls)), float(statistics.median(rs))) for key, (ls, rs) in samples.items()}


def _page_metrics(page: Page, body_h: float, margins: _Margins | None = None) -> _Metrics:
    lines = [ln for ln in page.lines if ln.role is LineRole.BODY and ln.words and ln.height < 1.5 * body_h]
    long_lines = _long_lines(page, body_h)
    book = margins.get(_margin_key(page)) if margins else None
    own: tuple[float, float] | None = None
    if len(long_lines) >= 3:
        own = float(statistics.median(ln.bbox.x0 for ln in long_lines)), float(statistics.median(ln.bbox.x1 for ln in long_lines))
        if book is not None and own[1] - own[0] < _NARROW_BLOCK * (book[1] - book[0]):
            own = None
    if own is not None:
        left, right = own
    elif book is not None:
        left, right = book
    else:
        left, right = page.width * 0.1, page.width * 0.9
    steps = [b.bbox.y0 - a.bbox.y0 for a, b in zip(lines, lines[1:]) if 0 < b.bbox.y0 - a.bbox.y0 < 3 * body_h]
    pitch = float(statistics.median(steps)) if steps else 1.3 * body_h
    return _Metrics(body_h, left, right, pitch)




def _is_page_number(text: str) -> bool:
    match = _PAGE_NUMBER.match(text)
    if not match:
        return False
    token = match.group(1)
    return token.isdigit() or bool(_ROMAN.match(token.translate(_LOWER_ROMAN)))


def _header_key(text: str) -> str:
    key = tr_casefold(text)
    key = re.sub(r"\d+", "#", key)
    return re.sub(r"\s+", " ", key).strip()


def _is_decorated_page_number(line: Line, body_h: float, wordlist: WordList) -> bool:
    """Catch page numbers flanked by decorative flourishes OCR reads as 1–3 char junk
    (e.g. ``❧ 15 ❧`` → ``SR 15 46``, ``7 AE``, ``AN 131 45``, ``“U 2g LL``)."""
    text = _text(line)
    if not text or len(line.words) > 4 or line.height >= _TITLE_HEIGHT_RATIO * body_h:
        return False
    if not any(c.isdigit() for c in text):
        return False
    upper = tr_upper(text)
    if any(k in upper for k in _KEYWORDS):
        return False
    letters = [c for c in text if c.isalpha()]
    if len(letters) > 6:
        return False
    for word in line.words:
        core = word_core(word.text)
        if len(core) >= 4 and core.isalpha() and core in wordlist:
            return False
    return True


def _mark_running_heads(pages: list[Page], body_h: float, report: AnalysisReport, wordlist: WordList | None = None) -> None:
    """The two outermost short lines of each zone (top/bottom, by position, not OCR order)
    are candidates. Repetition is checked separately per ``(zone, odd/even parity)`` so
    books with distinct verso/recto headers or footers are matched accurately, and also
    within each zone as a whole for uniform headers/footers on short samples. Specks above
    a found header (or below a footer) are margin too."""
    candidates: list[tuple[Page, Line, str]] = []
    for page in pages:
        top: list[Line] = []
        bottom: list[Line] = []
        for line in page.lines:
            if not line.words or line.role is not LineRole.BODY or len(line.words) > _HEADER_MAX_WORDS:
                continue
            middle = (line.bbox.y0 + line.bbox.y1) / 2
            if middle <= _MARGIN_ZONE * page.height:
                zone_lines = top
            elif middle >= (1 - _MARGIN_ZONE) * page.height:
                zone_lines = bottom
            else:
                continue
            if _is_page_number(_text(line)) and line.height < _TITLE_HEIGHT_RATIO * body_h:
                line.role = LineRole.PAGE_NUMBER
                report.page_numbers += 1
            elif wordlist is not None and _is_decorated_page_number(line, body_h, wordlist):
                line.role = LineRole.PAGE_NUMBER
                report.page_numbers += 1
            elif sum(c.isalpha() for c in _text(line)) >= 3:
                zone_lines.append(line)
        top.sort(key=lambda ln: ln.bbox.y0)
        bottom.sort(key=lambda ln: -ln.bbox.y1)
        candidates += [(page, ln, LineRole.HEADER.value) for ln in top[:_HEADER_CANDIDATES]]
        candidates += [(page, ln, LineRole.FOOTER.value) for ln in bottom[:_HEADER_CANDIDATES]]
    if not candidates:
        return

    matched_ids: set[int] = set()

    def mark_group(group: list[tuple[int, Page, Line, str]]) -> None:
        if len(group) < _HEADER_MIN_PAGES:
            return
        keys = [_header_key(_text(line)) for _, _, line, _ in group]
        matrix = process.cdist(keys, keys, scorer=fuzz.ratio, score_cutoff=_HEADER_SIMILARITY)
        for (idx, _, _, _), row in zip(group, matrix):
            if int((row > 0).sum()) >= _HEADER_MIN_PAGES:
                matched_ids.add(idx)

    by_zone_parity: dict[tuple[str, int], list[tuple[int, Page, Line, str]]] = {}
    by_zone: dict[str, list[tuple[int, Page, Line, str]]] = {}
    for idx, (page, line, zone) in enumerate(candidates):
        item = (idx, page, line, zone)
        by_zone_parity.setdefault((zone, page.number % 2), []).append(item)
        by_zone.setdefault(zone, []).append(item)

    for group in by_zone_parity.values():
        mark_group(group)
    for group in by_zone.values():
        mark_group(group)

    found: list[tuple[Page, Line]] = []
    for idx, (page, line, zone) in enumerate(candidates):
        if idx in matched_ids:
            line.role = LineRole(zone)
            report.headers += 1
            found.append((page, line))
    for page, head in found:
        for line in page.lines:
            if line.role is not LineRole.BODY or not line.words:
                continue
            middle = (line.bbox.y0 + line.bbox.y1) / 2
            if head.role is LineRole.HEADER and middle < head.bbox.y0 or head.role is LineRole.FOOTER and middle > head.bbox.y1:
                line.role = head.role


def _is_scene_symbol(line: Line) -> bool:
    text = _text(line)
    return bool(text) and bool(_SCENE_SYMBOLS.match(text))


def _known_ratio(line: Line, wordlist: WordList) -> float:
    cores = [word_core(w.text) for w in line.words]
    cores = [c for c in cores if any(ch.isalpha() for ch in c)]
    if not cores:
        return 0.0
    return sum(1 for c in cores if c in wordlist) / len(cores)


def _is_centred(line: Line, page: Page, metrics: _Metrics) -> bool:
    return abs(line.bbox.center_x - metrics.center) <= _CENTER_TOLERANCE * page.width


def _is_number_line(line: Line, metrics: _Metrics) -> bool:
    return _number_of(_text(line)) is not None and line.height >= _TITLE_HEIGHT_RATIO * metrics.body_height


def _ends_prose_punct(text: str) -> bool:
    s = text.rstrip()
    return bool(s) and (s.endswith(_SENTENCE_END) or s[-1] in _CLOSERS)


def _is_ornament(line: Line, previous: Line | None, following: Line | None, page: Page, wordlist: WordList, metrics: _Metrics) -> bool:
    """OCR reads a decorative rule (``||||||``) as varying junk: ``DOO``, ``ULU``,
    ``BR AREL ELELLLELELİ``. Signs: no letters or digits (unless tall: a misread chapter
    number); a thin centred line; a short non-alphabetic speck or floating low-confidence
    watermark; or an unknown-word line wedged between a chapter number and the title."""
    text = _text(line)
    body_h = metrics.body_height
    if not any(c.isalnum() for c in text):
        speech = any(c in _SPEECH_MARKS for c in text)
        return not speech and _is_centred(line, page, metrics) and line.height < _TITLE_HEIGHT_RATIO * body_h
    known = _known_ratio(line, wordlist)
    chars = max(1, len(text.replace(" ", "")))
    stretched = line.bbox.width / chars / max(1, line.height) >= 2.0
    centred = _is_centred(line, page, metrics)
    if centred and len(line.words) <= 6 and line.height <= _THIN_RATIO * body_h and (known < 1 or stretched):
        return True
    if len(line.words) <= 3 and line.height <= _ORNAMENT_HEIGHT_RATIO * body_h and known == 0:
        if not any(c.isalpha() for c in text):
            quoted_num = (
                text.lstrip().startswith(_PROSE_START_QUOTES)
                and line.mean_conf >= _PROSE_RECOVER_MIN_CONF
                and line.height > 0.55 * body_h
            )
            return not quoted_num
        prev_hyphen = previous is not None and _text(previous).rstrip().endswith("-")
        at_prose_margin = not centred and line.bbox.x0 <= metrics.left + _PROSE_INDENT_MAX * body_h
        prose_cue = (
            prev_hyphen
            or at_prose_margin
            or _ends_prose_punct(text)
            or text.lstrip().startswith(_PROSE_START_QUOTES)
        )
        if not prose_cue and line.mean_conf < _PROSE_RECOVER_MIN_CONF:
            return True
    if (
        (centred and known < 1 or known == 0)
        and line.height < _TITLE_HEIGHT_RATIO * body_h
        and previous is not None
        and following is not None
    ):
        above = _is_number_line(previous, metrics) and line.bbox.y0 - previous.bbox.y1 <= _SANDWICH_GAP * body_h
        below = _is_centred(following, page, metrics) and following.bbox.y0 - line.bbox.y1 <= _SANDWICH_GAP * body_h
        return above and below
    return False


def _is_recoverable_prose_ornament(
    line: Line,
    previous: Line | None,
    following: Line | None,
    page: Page,
    metrics: _Metrics,
) -> bool:
    """True when an existing ORNAMENT line on a non-reviewed page clearly has body-prose
    geometry or is a title-sized heading sandwiched between a chapter number and title."""
    text = _text(line)
    if not any(c.isalpha() for c in text):
        return False
    body_h = metrics.body_height
    if (
        line.height >= _TITLE_HEIGHT_RATIO * body_h
        and len(line.words) <= 3
        and line.mean_conf >= 35.0
        and not _TRIPLED.search(text)
        and previous is not None
        and following is not None
        and _is_number_line(previous, metrics)
        and line.bbox.y0 - previous.bbox.y1 <= _SANDWICH_GAP * body_h
        and _is_centred(following, page, metrics)
        and following.bbox.y0 - line.bbox.y1 <= _SANDWICH_GAP * body_h
    ):
        return True
    if _is_centred(line, page, metrics):
        return False
    if line.bbox.x0 > metrics.left + _PROSE_INDENT_MAX * body_h:
        return False
    if line.height < _PROSE_MIN_HEIGHT_RATIO * body_h:
        return False
    prev_hyphen = previous is not None and _text(previous).rstrip().endswith("-")
    return line.mean_conf >= _PROSE_RECOVER_MIN_CONF or prev_hyphen or _ends_prose_punct(text)


def _mark_ornaments(page: Page, wordlist: WordList, metrics: _Metrics, report: AnalysisReport) -> None:
    non_margin = [ln for ln in page.lines if ln.words and ln.role not in _MARGIN_ROLES]
    for i, line in enumerate(non_margin):
        if line.role is LineRole.ORNAMENT:
            previous = non_margin[i - 1] if i else None
            following = non_margin[i + 1] if i + 1 < len(non_margin) else None
            if _is_recoverable_prose_ornament(line, previous, following, page, metrics):
                line.role = LineRole.BODY
    content = [ln for ln in page.lines if ln.role is LineRole.BODY and ln.words]
    for i, line in enumerate(content):
        if _is_scene_symbol(line):
            continue
        previous = content[i - 1] if i else None
        following = content[i + 1] if i + 1 < len(content) else None
        if _is_ornament(line, previous, following, page, wordlist, metrics):
            line.role = LineRole.ORNAMENT
            report.ornaments += 1


def _single_initial(word: Word, body_h: float) -> bool:
    text = word.text.strip()
    return len(text) == 1 and text.isalpha() and text == tr_upper(text) and word.bbox.height >= _DROPCAP_HEIGHT_RATIO * body_h


def _at_left_margin(box: BBox, metrics: _Metrics) -> bool:
    return abs(box.x0 - metrics.left) <= metrics.body_height


def _beside(box: BBox, line: Line) -> bool:
    return box.y0 <= (line.bbox.y0 + line.bbox.y1) / 2 <= box.y1


def _mark_dropcaps(page: Page, metrics: _Metrics, report: AnalysisReport) -> None:
    """A tall single capital at the left margin with body text beside it. Centred or
    stand-alone letters (a part letter, a big ``A`` title) are not drop caps."""
    for i, line in enumerate(page.lines):
        if line.role is LineRole.DROPCAP:
            report.dropcaps += 1
            continue
        if line.role is not LineRole.BODY or not line.words or not _single_initial(line.words[0], metrics.body_height):
            continue
        if not _at_left_margin(line.words[0].bbox, metrics):
            continue
        if len(line.words) == 1:
            if not any(ln.role is LineRole.BODY and ln.words and _beside(line.bbox, ln) for ln in page.lines[i + 1 :]):
                continue
            line.role = LineRole.DROPCAP
        report.dropcaps += 1


def _number_of(text: str) -> int | None:
    token = text.strip()
    upper = tr_upper(token)
    for word in _KEYWORDS:
        upper = upper.replace(word, " ")
    upper = " ".join(upper.split())
    if upper in _ORDINALS:
        return _ORDINALS[upper]
    if token in _OCR_ONE:
        return 1
    candidate = upper.split(" ")[0] if upper else ""
    if _ARABIC.match(candidate):
        return int(candidate.rstrip("."))
    if _ROMAN.match(candidate):
        return _roman_value(candidate.rstrip("."))
    return None


def _roman_value(text: str) -> int:
    values = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}
    total = 0
    for a, b in zip(text, text[1:] + " "):
        v = values[a]
        total += -v if b != " " and values.get(b, 0) > v else v
    return total


def _line_alignment(line: Line, page: Page, metrics: _Metrics) -> str | None:
    """Return ``center``, ``left`` or ``right`` for short lines, else ``None``."""
    block_w = max(1.0, metrics.right - metrics.left)
    if line.bbox.width > 0.75 * block_w:
        return None
    if abs(line.bbox.center_x - metrics.center) <= _CENTER_TOLERANCE * page.width:
        return "center"
    if abs(line.bbox.x0 - metrics.left) <= max(metrics.body_height * 2.0, 0.08 * page.width):
        return "left"
    if abs(line.bbox.x1 - metrics.right) <= max(metrics.body_height * 2.0, 0.08 * page.width):
        return "right"
    return None


def _line_pattern_kind(line: Line, metrics: _Metrics) -> str | None:
    text = _text(line)
    if not text:
        return None
    upper = tr_upper(text)
    if any(k in upper for k in _KEYWORDS):
        return "keyword"
    stripped = upper.strip()
    if stripped in _ORDINALS:
        return "ordinal"
    first = stripped.split(" ")[0] if stripped else ""
    if _ARABIC.match(first):
        return "arabic"
    if _ROMAN.match(first):
        return "roman"
    letters = [c for c in text if c.isalpha()]
    if line.height >= _LEARN_HEIGHT_RATIO * metrics.body_height:
        if len(letters) >= 2 and all(c == tr_upper(c) for c in letters):
            return "caps"
        return "large"
    return None


def _learn_chapter_pattern(pages: list[Page], body_h: float, margins: _Margins) -> ChapterPattern | None:
    """Learn the book's dominant chapter-heading layout (alignment, height ratio,
    numbering/keyword style, ornament usage) from strong candidates across all pages."""
    samples: list[tuple[str, str, float, bool]] = []
    for page in pages:
        metrics = _page_metrics(page, body_h, margins)
        content = [ln for ln in page.lines if ln.words and ln.role not in _MARGIN_ROLES]
        for idx, line in enumerate(content):
            if line.role is LineRole.ORNAMENT or len(line.words) > _TITLE_MAX_WORDS or _is_scene_symbol(line):
                continue
            align = _line_alignment(line, page, metrics)
            if align is None:
                continue
            kind = _line_pattern_kind(line, metrics)
            if kind is None:
                continue
            prev = content[idx - 1] if idx > 0 else None
            nxt = content[idx + 1] if idx + 1 < len(content) else None
            gap_above = line.bbox.y0 - prev.bbox.y1 if prev is not None else line.bbox.y0
            has_gap = (prev is None and line.bbox.y0 >= _TOP_WHITESPACE * page.height) or (
                prev is not None and gap_above >= 1.8 * metrics.body_height
            )
            h_ratio = line.height / max(1.0, metrics.body_height)
            # Only learn from strong, unambiguous candidates
            if kind not in ("keyword", "ordinal") and not (h_ratio >= _LEARN_HEIGHT_RATIO and (has_gap or prev is None)):
                continue
            has_orn = (prev is not None and prev.role is LineRole.ORNAMENT) or (nxt is not None and nxt.role is LineRole.ORNAMENT)
            samples.append((align, kind, h_ratio, has_orn))

    if len(samples) < _LEARN_MIN_SAMPLES:
        return None

    align_counts = Counter(a for a, _, _, _ in samples)
    center_n = align_counts["center"]
    best_align, best_align_n = align_counts.most_common(1)[0]
    # Keep centred default unless a non-centred alignment clearly dominates the book
    if best_align != "center" and not (best_align_n >= _LEARN_MIN_SAMPLES and best_align_n >= max(3, center_n * 2)):
        best_align = "center"
    aligned_samples = [s for s in samples if s[0] == best_align]
    if len(aligned_samples) < _LEARN_MIN_SAMPLES:
        return None
    best_kind, _ = Counter(k for _, k, _, _ in aligned_samples).most_common(1)[0]
    ratios = [r for _, _, r, _ in aligned_samples]
    min_h = max(_LEARN_HEIGHT_RATIO, round(statistics.median(ratios) * 0.85, 2))
    uses_orn = sum(1 for _, _, _, o in aligned_samples if o) >= max(2, len(aligned_samples) // 3)
    return ChapterPattern(
        alignment=best_align,
        kind=best_kind,
        min_height_ratio=min_h,
        sample_count=len(aligned_samples),
        uses_ornament=uses_orn,
    )


def _is_section_keyword(text: str) -> bool:
    cleaned = re.sub(r"[^\w\s]", "", tr_upper(text)).strip()
    return cleaned in _SECTION_KEYWORDS


def _clean_part_title(title: str) -> str:
    """Strip OCR symbol junk (``©``, ``|``, stray ``—``, lone 1-2 char fragments) from part
    titles and normalize ``KİSİM`` → ``KISIM``."""
    raw_parts = [p.strip() for p in title.split("—")]
    cleaned_parts: list[str] = []
    for part in raw_parts:
        s = re.sub(r"^\s*[Il|]\.?\s+(?=(?:KISIM|KİSİM)\b)", "1. ", part)
        s = _PART_JUNK_RE.sub("", s).strip()
        s = s.lstrip("( ").rstrip(") ").strip()
        s = re.sub(r"^\.\s*", "", s)
        s = re.sub(r"\bKİSİM\b", "KISIM", s)
        s = re.sub(r"\bKisim\b", "Kısım", s)
        s = re.sub(r"^(\d+)\s+(KISIM\b)", r"\1. \2", s)
        s = re.sub(r"\s{2,}", " ", s)
        if not s:
            continue
        letters = [c for c in s if c.isalpha()]
        if not letters:
            continue
        # Drop isolated 1-2 lowercase OCR noise segments (e.g. "sk") inside a part title
        if len(letters) <= 2 and all(c != tr_upper(c) for c in letters):
            continue
        cleaned_parts.append(s)
    return " — ".join(cleaned_parts) if cleaned_parts else title


def is_generic_or_suspect_chapter(title: str) -> bool:
    """Return True if a chapter title is a generic placeholder (``Bölüm 12``) or looks OCR-garbled."""
    t = title.strip()
    if not t or _GENERIC_CHAPTER_RE.match(t):
        return True
    if any(ch in t for ch in "©®™|"):
        return True
    letters = [c for c in t if c.isalpha()]
    digits = [c for c in t if c.isdigit()]
    if not letters and not digits:
        return True
    if len(letters) <= 2 and not digits:
        return True
    return False


def _line_score(
    line: Line,
    previous: Line | None,
    page: Page,
    metrics: _Metrics,
    pattern: ChapterPattern | None = None,
) -> tuple[int, bool]:
    """Chapter-title score of one line, and whether it matches the book's title alignment."""
    text = _text(line)
    if not text or len(line.words) > _TITLE_MAX_WORDS or _is_scene_symbol(line):
        return 0, False
    if page.height > 0 and (line.bbox.y0 + line.bbox.y1) / 2 >= 0.85 * page.height:
        return 0, False
    upper = tr_upper(text)
    has_keyword = any(k in upper for k in _KEYWORDS) or _is_section_keyword(text)
    has_number = _number_of(text) is not None
    letters = [c for c in text if c.isalpha()]
    all_upper = len(letters) >= 2 and all(c == tr_upper(c) for c in letters)
    if len(line.words) >= 4 and _ends_sentence(text) and not all_upper and not has_keyword:
        return 0, False
    align = _line_alignment(line, page, metrics)
    centred = align == "center"
    learned_non_center = pattern is not None and pattern.alignment != "center" and align == pattern.alignment
    aligned = centred or learned_non_center
    score = 0
    if has_keyword:
        score += 3
    if has_number:
        score += 2
    height_thresh = (
        min(_TITLE_HEIGHT_RATIO, pattern.min_height_ratio)
        if (learned_non_center and pattern is not None)
        else _TITLE_HEIGHT_RATIO
    )
    if line.height >= height_thresh * metrics.body_height:
        score += 2
    gap_above = line.bbox.y0 - previous.bbox.y1 if previous is not None else line.bbox.y0
    if (previous is None and line.bbox.y0 >= _TOP_WHITESPACE * page.height) or (previous is not None and gap_above >= 2 * metrics.body_height):
        score += 1
    if all_upper:
        score += 1
    if aligned:
        score += 1
    if learned_non_center and pattern is not None and _line_pattern_kind(line, metrics) == pattern.kind:
        score += 1
    return score, aligned


def _find_title_groups(
    page: Page,
    metrics: _Metrics,
    pattern: ChapterPattern | None = None,
) -> list[tuple[list[Line], int]]:
    content = [ln for ln in page.lines if ln.words and ln.role in (LineRole.BODY, LineRole.CHAPTER_TITLE)]
    groups: list[tuple[list[Line], int]] = []
    current: list[Line] = []
    best = 0
    previous: Line | None = None
    for i, line in enumerate(content):
        score, aligned = _line_score(line, previous, page, metrics, pattern)
        is_title = aligned and score >= _TITLE_LINE_SCORE
        is_subtitle = False
        if not is_title and current and aligned and len(line.words) <= _TITLE_MAX_WORDS:
            nxt = content[i + 1] if i + 1 < len(content) else None
            near = line.bbox.y0 - current[-1].bbox.y1 <= 4 * metrics.body_height
            isolated = nxt is None or nxt.bbox.y0 - line.bbox.y1 >= _SUBTITLE_GAP * metrics.body_height
            is_subtitle = near and isolated
        if is_title or is_subtitle:
            if current and line.bbox.y0 - current[-1].bbox.y1 > 6 * metrics.body_height:
                groups.append((current, best))
                current, best = [], 0
            current.append(line)
            best = max(best, score)
        elif current:
            groups.append((current, best))
            current, best = [], 0
        previous = line
    if current:
        groups.append((current, best))
    return groups


def _group_title(lines: list[Line]) -> str:
    return " — ".join(_text(line) for line in lines)


def _mark_chapters(
    page: Page,
    metrics: _Metrics,
    report: AnalysisReport,
    pattern: ChapterPattern | None = None,
) -> None:
    height_thresh = (
        min(_TITLE_HEIGHT_RATIO, pattern.min_height_ratio)
        if (pattern is not None and pattern.alignment != "center")
        else _TITLE_HEIGHT_RATIO
    )
    for lines, score in _find_title_groups(page, metrics, pattern):
        group_letters = sum(1 for ln in lines for c in _text(ln) if c.isalpha())
        has_num_or_kw = any(
            _number_of(_text(ln)) is not None
            or any(k in tr_upper(_text(ln)) for k in _KEYWORDS)
            or _is_section_keyword(_text(ln))
            for ln in lines
        )
        if not has_num_or_kw and group_letters < 3:
            continue
        strong = has_num_or_kw or any(ln.height >= height_thresh * metrics.body_height for ln in lines)
        candidate = ChapterCandidate(page.number, [ln.id for ln in lines], _group_title(lines), score)
        if score >= _CHAPTER_SCORE and strong:
            for line in lines:
                line.role = LineRole.CHAPTER_TITLE
                if _text(line) in _OCR_ONE:
                    line.words[0].text = "1"
                first = line.words[0]
                if len(line.words) > 1 and re.fullmatch(r"\d{1,2},", first.text) and "KISIM" in tr_upper(line.words[1].text):
                    first.text = first.text[:-1] + "."
        elif score >= _CHAPTER_SCORE - 1:
            report.rejected.append(candidate)


def _mark_scene_symbols(page: Page, metrics: _Metrics) -> None:
    for line in page.lines:
        if line.role is LineRole.BODY and _is_scene_symbol(line):
            if max(line.bbox.width, line.bbox.height) < _SPECK_RATIO * metrics.body_height:
                line.role = LineRole.ORNAMENT
                continue
            centred = abs(line.bbox.center_x - metrics.center) <= _CENTER_TOLERANCE * page.width
            if centred or len(_text(line).replace(" ", "")) >= 3:
                line.role = LineRole.SCENE_BREAK


def _is_gap_speck(line: Line, body_h: float) -> bool:
    """Tiny non-alphanumeric scan speck (e.g. ``|``, ``.``) that splits a real scene gap.
    Wide decorative rules (``|||| ||||``), speech marks, and real text are never skipped."""
    text = _text(line)
    if any(c.isalnum() for c in text) or any(c in _SPEECH_MARKS for c in text):
        return False
    compact = text.replace(" ", "")
    if not compact or len(compact) > 2:
        return False
    return line.bbox.width < _SPECK_RATIO * body_h and line.bbox.height < body_h


def scene_gaps(page: Page, metrics: _Metrics) -> set[str]:
    """Ids of body lines preceded by an empty line's worth of extra space."""
    body = [ln for ln in page.lines if ln.role is LineRole.BODY and ln.words]
    if len(body) < _MIN_LINES_FOR_GAPS:
        return set()
    result: set[str] = set()
    sequence = [
        ln
        for ln in page.lines
        if ln.words and ln.role not in _MARGIN_ROLES and not _is_gap_speck(ln, metrics.body_height)
    ]
    for a, b in zip(sequence, sequence[1:]):
        if (
            a.role is LineRole.BODY
            and b.role is LineRole.BODY
            and b.bbox.height >= 0.5 * metrics.body_height
            and b.bbox.y0 - a.bbox.y0 >= _SCENE_GAP_PITCH * metrics.pitch
        ):
            result.add(b.id)
    return result


def _is_dialogue_text(text: str) -> bool:
    stripped = text.lstrip()
    return bool(stripped) and stripped[0] in ("—", "–", "-", "“", '"', "«")


def _starts_with_upper_alpha(text: str) -> bool:
    for ch in text.lstrip("“\"‘'«(—–- "):
        if ch.isalpha():
            return ch == tr_upper(ch)
        if ch.isdigit():
            return False
    return False


def possible_page_boundary_scene_breaks(
    pages: list[Page],
    body_h: float,
    margins: tuple[float, float],
    chapter_line_ids: set[str] | None = None,
) -> set[tuple[int, str]]:
    """Return ``(page_number, line_id)`` pairs for the first body line of a page that
    may follow a scene break hidden at the page boundary (bottom of previous page or top
    of this page). Excludes chapter boundaries and short dialogue lines."""
    if len(pages) < 2:
        return set()
    ch_ids = chapter_line_ids or set()
    bottoms: list[int] = []
    for page in pages:
        body = [ln for ln in page.lines if ln.role is LineRole.BODY and ln.words]
        if len(body) >= 12:
            bottoms.append(body[-1].bbox.y1)
    book_bottom = float(sorted(bottoms)[int(0.75 * (len(bottoms) - 1))]) if bottoms else 0.0

    candidates: set[tuple[int, str]] = set()
    for prev_page, next_page in zip(pages, pages[1:]):
        prev_content = [ln for ln in prev_page.lines if ln.words and ln.role not in _MARGIN_ROLES and ln.role is not LineRole.ORNAMENT]
        next_content = [ln for ln in next_page.lines if ln.words and ln.role not in _MARGIN_ROLES and ln.role is not LineRole.ORNAMENT]
        if not prev_content or not next_content:
            continue
        prev_last = prev_content[-1]
        next_first = next_content[0]
        if prev_last.role is not LineRole.BODY or next_first.role is not LineRole.BODY:
            continue
        if next_first.id in ch_ids or next_first.scene_break is not SceneBreak.AUTO:
            continue

        prev_text = _text(prev_last)
        next_text = _text(next_first)
        if not _ends_sentence(prev_text) or not _starts_with_upper_alpha(next_text):
            continue
        if _is_dialogue_text(prev_text) or _is_dialogue_text(next_text):
            continue

        prev_metrics = _page_metrics(prev_page, body_h, margins)
        next_metrics = _page_metrics(next_page, body_h, margins)
        prev_body_count = sum(1 for ln in prev_content if ln.role is LineRole.BODY)
        if prev_body_count < 6:
            continue

        early_bottom = book_bottom > 0 and (book_bottom - prev_last.bbox.y1) >= 1.5 * prev_metrics.pitch
        prev_short = (prev_metrics.right - prev_last.bbox.x1) >= 2.0 * prev_metrics.body_height
        next_flush_left = next_first.bbox.x0 <= next_metrics.left + 0.55 * next_metrics.body_height
        if (early_bottom or prev_short) and next_flush_left:
            candidates.add((next_page.number, next_first.id))
    return candidates


def _reset_roles(page: Page) -> None:
    """Back to ``body``, except drop caps and geometric ornaments recovered from the image."""
    for line in page.lines:
        recovered_dc = line.role is LineRole.DROPCAP and all(w.source is Source.OCR for w in line.words)
        if not recovered_dc and line.role is not LineRole.ORNAMENT:
            line.role = LineRole.BODY


def _one_sided_offset(offsets: list[int | None], p: int, before: Counter[int], after: Counter[int]) -> int | None:
    for side, neighbour in ((before, p - 1), (after, p + 1)):
        if not side or not 0 <= neighbour < len(offsets):
            continue
        majority, votes = side.most_common(1)[0]
        if votes >= _REPAIR_MIN_VOTES and offsets[neighbour] == majority:
            return majority
    return None


_Group = tuple[Page, list[Line]]


@dataclass
class _Slot:
    group: int
    line: Line | None
    number: int | None
    prefix: bool = False


def _is_part(lines: list[Line]) -> bool:
    return any("KISIM" in tr_upper(_text(ln)) or "KİSİM" in tr_upper(_text(ln)) for ln in lines)


def _slots(groups: list[_Group], body_h: float) -> list[_Slot]:
    """Number positions of the chapter sequence: every chapter that is not a part takes
    one, numbered or not. The editable slot is the group's first line when it is at most
    three characters and a number or tall, or its first word when that has no letter or
    digit (``— İKARUS``: the number read as a dash); reviewed pages count but are not
    edited."""
    slots: list[_Slot] = []
    for index, (page, lines) in enumerate(groups):
        if _is_part(lines):
            continue
        first = lines[0]
        number = _number_of(_text(first)) or None
        short = len(_text(first)) <= 3 and (number is not None or first.height >= _TITLE_HEIGHT_RATIO * body_h)
        prefix = not short and number is None and len(first.words) > 1 and not any(c.isalnum() for c in first.words[0].text)
        editable = (short or prefix) and page.status is not PageStatus.REVIEWED
        slots.append(_Slot(index, first if editable else None, number, prefix))
    return slots


def _repaired(slots: list[_Slot]) -> list[int | None]:
    """Big chapter numbers are OCR's weakest spot (``25`` → ``29``, ``52`` → ``92``,
    ``36`` → ``326``, unread ``So``). Within a run of correctly read chapters, number minus
    position is constant. A slot whose offset is a minority in the surrounding window,
    while one offset dominates on *both* sides of it, gets that offset's number. Misreads
    in runs (``49, 92, 29, 96, …, 60``) are fixed; a real gap or a restart at 1 changes
    the offset on one side only and is kept. Slots are repaired in order and a repaired
    slot votes with its new offset, so a long run of misreads is fixed from its edge
    inward. An unreadable slot (``ol``, ``0``) at the start or end of the book, where one
    side is empty, takes the offset its direct neighbour shares with that side's majority."""
    numbers = [slot.number for slot in slots]
    offsets: list[int | None] = [None if n is None else n - p for p, n in enumerate(numbers)]
    for p, slot in enumerate(slots):
        if slot.line is None:
            continue
        before = Counter(o for o in offsets[max(0, p - _REPAIR_WINDOW) : p] if o is not None)
        after = Counter(o for o in offsets[p + 1 : p + 1 + _REPAIR_WINDOW] if o is not None)
        total = before + after
        own = total[offsets[p]] if offsets[p] is not None else 0
        best = max((o for o in total if before[o] and after[o]), key=lambda o: total[o], default=None)
        if best is None and offsets[p] is None:
            best = _one_sided_offset(offsets, p, before, after)
        if best is None or best == offsets[p] or total[best] < _REPAIR_MIN_VOTES or own >= total[best] or p + best < 1:
            continue
        numbers[p] = p + best
        offsets[p] = best
    return numbers


def _repair_numbers(groups: list[_Group], body_h: float) -> None:
    """Write the repaired numbers into the slot lines (they stay in the project)."""
    slots = _slots(groups, body_h)
    for slot, number in zip(slots, _repaired(slots)):
        if slot.line is not None and number is not None and number != slot.number:
            if not slot.prefix:
                slot.line.words = [slot.line.words[0]]
            slot.line.words[0].text = str(number)


def _numbering_faults(groups: list[_Group], body_h: float) -> int:
    """Jumps in the repaired sequence, plus chapters missing before the first number
    (``3`` with only one unnumbered chapter before it lacks ``2``)."""
    slots = _slots(groups, body_h)
    numbers = _repaired(slots)
    faults = 0
    previous: int | None = None
    for number in numbers:
        if number is None:
            continue
        if previous is not None and number not in (previous + 1, 1):
            faults += 1
        previous = number
    first = next(((slot, n) for slot, n in zip(slots, numbers) if n is not None), None)
    if first is not None:
        slot, number = first
        leading = sum(1 for _, lines in groups[: slot.group] if not _is_part(lines))
        faults += max(0, number - 1 - leading)
    return faults


def _bridgeable(lines: list[Line], wordlist: WordList, after_part: bool) -> bool:
    return len(lines) <= 2 and (after_part or all(len(ln.words) <= 3 or _known_ratio(ln, wordlist) < 0.5 for ln in lines))


def _collect_groups(pages: list[Page], wordlist: WordList) -> list[_Group]:
    """Runs of chapter-title lines per page. Two runs on one page with nothing, or only
    one or two very short or mostly unknown-word lines (a misread rule) between them, are
    one heading; after a part title any one or two lines bridge (``GİRİŞ`` + ``DARROW — Kan Kızıl``, ``3. KISIM`` + ``HATIR KDA ADO…`` +
    ``GÖRKEM``)."""
    groups: list[_Group] = []
    for page in pages:
        current: list[Line] = []
        between: list[Line] = []
        for line in page.lines:
            if not line.words or line.role in _SKIPPED_ROLES:
                continue
            if line.role is LineRole.CHAPTER_TITLE:
                if between:
                    for bridge in between:
                        bridge.role = LineRole.CHAPTER_TITLE
                    current += between
                    between = []
                current.append(line)
            elif current:
                between.append(line)
                if not _bridgeable(between, wordlist, _is_part(current)):
                    groups.append((page, current))
                    current, between = [], []
        if current:
            groups.append((page, current))
    return [(page, _without_junk(lines, wordlist)) for page, lines in groups]


def _is_title_junk(line: Line, wordlist: WordList, last: bool = False) -> bool:
    """A misread rule inside a heading: an all-caps line of three or more words, half of
    them rare (``HATIR KDA ADO YO O DEREEDEDI``, ``MİR RR RTE ELER``: the word list holds
    such fragments, so frequency is the test, not membership), or a long token mixing
    digits and letters (``(30193810$1140…``). Mixed-case subtitles full of names
    (``Apollonius au Valii-Rath``) and one- or two-word names are kept. The group's last
    line is where the title sits (``HIC SUNT LEONES``), so there the rare words must also
    look broken: a letter tripled or a 15+ letter run."""
    text = _text(line)
    if _number_of(text) is not None or any(k in tr_upper(text) for k in _KEYWORDS):
        return False
    if any(len(w.text) >= _JUNK_TOKEN_LENGTH and any(c.isdigit() for c in w.text) and any(c.isalpha() for c in w.text) for w in line.words):
        return True
    letters = [c for c in text if c.isalpha()]
    if len(line.words) < 3 or not letters or any(c != tr_upper(c) for c in letters):
        return False
    words = [word_core(w.text) for w in line.words if any(c.isalpha() for c in w.text)]
    rare = sum(1 for w in words if wordlist.frequency(w) < _RARE_FREQUENCY)
    if len(words) < 3 or rare * 2 < len(words):
        return False
    return not last or any(len(w) >= 15 or _TRIPLED.search(w) for w in words)


def _clean_title(lines: list[Line], wordlist: WordList) -> list[Line]:
    return [line for i, line in enumerate(lines) if not _is_title_junk(line, wordlist, last=i == len(lines) - 1)] or lines


def _without_junk(lines: list[Line], wordlist: WordList) -> list[Line]:
    kept = [line for i, line in enumerate(lines) if not _is_title_junk(line, wordlist, last=i == len(lines) - 1)]
    if not kept:
        return lines
    for line in lines:
        if not any(line is k for k in kept):
            line.role = LineRole.ORNAMENT
    return kept


def _demote(lines: list[Line], role: LineRole = LineRole.BODY) -> None:
    for line in lines:
        line.role = role


def _prose_after(groups: list[_Group], pages: list[Page], body_h: float, margins: _Margins) -> list[int]:
    """Full-width body lines between each heading and the next: real chapters have
    hundreds, title pages, imprint and character lists a few dozen."""
    starts = {lines[0].id: i for i, (_, lines) in enumerate(groups)}
    counts = [0] * len(groups)
    current: int | None = None
    for page in pages:
        metrics = _page_metrics(page, body_h, margins)
        width = metrics.right - metrics.left
        for line in page.lines:
            if line.id in starts:
                current = starts[line.id]
            elif current is not None and line.role is LineRole.BODY and line.words and line.bbox.width >= _LONG_LINE_RATIO * width:
                counts[current] += 1
    return counts


def _drop_front_and_back(groups: list[_Group], pages: list[Page], body_h: float, margins: _Margins, report: AnalysisReport) -> list[_Group]:
    """Front matter: before the first part (or, without parts, the first numbered
    chapter) a heading followed by little prose is a title page, imprint or character
    list. Back matter: headings on the last PDF page after the last numbered chapter are
    the back cover. A heading repeating the previous one is a running head."""
    if not groups:
        return groups
    has_parts = any(_is_part(lines) for _, lines in groups)
    numbered = [i for i, (_, lines) in enumerate(groups) if not _is_part(lines) and _number_of(_text(lines[0])) is not None]
    if has_parts:
        anchor = next(i for i, (_, lines) in enumerate(groups) if _is_part(lines))
    else:
        anchor = numbered[0] if numbered else None
    prose = _prose_after(groups, pages, body_h, margins)
    last_index = max(p.pdf_index for p in pages)
    last_numbered = numbered[-1] if numbered else len(groups)
    kept: list[_Group] = []
    for i, (page, lines) in enumerate(groups):
        title = _group_title(lines)
        unnumbered = _number_of(_text(lines[0])) is None
        pm = _page_metrics(page, body_h, margins)
        full_w_on_page = sum(
            1
            for ln in page.lines
            if ln.role is LineRole.BODY and ln.words and ln.bbox.width >= _LONG_LINE_RATIO * (pm.right - pm.left)
        )
        total_body_on_page = sum(1 for ln in page.lines if ln.role is LineRole.BODY and ln.words)
        is_sparse_art_page = full_w_on_page == 0 and total_body_on_page <= 15 and not _is_section_keyword(title)
        front = (
            anchor is not None
            and i < anchor
            and (prose[i] < _FRONT_MATTER_PROSE or is_sparse_art_page)
            and (has_parts or unnumbered)
        )
        back = i > last_numbered and page.pdf_index == last_index and not _is_section_keyword(title)
        repeat = bool(kept) and tr_casefold(title) == tr_casefold(_group_title(kept[-1][1]))
        if page.status is PageStatus.REVIEWED or not (front or back or repeat):
            kept.append((page, lines))
            continue
        candidate = ChapterCandidate(page.number, [ln.id for ln in lines], title, 0)
        if repeat:
            _demote(lines, LineRole.HEADER)
        else:
            _demote(lines)
            (report.front_matter if front else report.back_matter).append(candidate)
    return kept


def _title_like(lines: list[Line]) -> bool:
    def caps(line: Line) -> bool:
        letters = [c for c in _text(line) if c.isalpha()]
        return len(letters) >= 3 and all(c == tr_upper(c) for c in letters)

    return len(_text(lines[0])) <= 3 or any(caps(line) and len(line.words) <= 4 for line in lines)


def _fill_gaps(groups: list[_Group], pages: list[Page], body_h: float, report: AnalysisReport, wordlist: WordList) -> list[_Group]:
    """A heading that scored just under the threshold (its number read as ``—`` or junk)
    becomes a chapter when it is title-like and adding it closes a gap in the numbering.
    Only after the first kept heading: front matter never fills a gap."""
    if not report.rejected:
        return groups
    by_id = {line.id: (page, line) for page in pages for line in page.lines}
    order = {line.id: (page.number, i) for page in pages for i, line in enumerate(page.lines)}
    faults = _numbering_faults(groups, body_h)
    remaining: list[ChapterCandidate] = []
    for candidate in report.rejected:
        found = [by_id[i] for i in candidate.line_ids if i in by_id]
        if not found or faults == 0:
            remaining.append(candidate)
            continue
        page, lines = found[0][0], [line for _, line in found]
        if not groups or page.number <= groups[0][0].number or page.status is PageStatus.REVIEWED or any(ln.role is not LineRole.BODY for ln in lines) or not _title_like(lines):
            remaining.append(candidate)
            continue
        clean = _clean_title(lines, wordlist)
        trial = sorted(groups + [(page, clean)], key=lambda g: order[g[1][0].id])
        trial_faults = _numbering_faults(trial, body_h)
        if trial_faults < faults:
            _demote(lines, LineRole.ORNAMENT)
            _demote(clean, LineRole.CHAPTER_TITLE)
            groups, faults = trial, trial_faults
            report.promoted.append(candidate)
        else:
            remaining.append(candidate)
    report.rejected = remaining
    return groups


def _is_top_banner_noise(line: Line, page_h: int, body_h: float) -> bool:
    """Short low-confidence or undersized OCR specks leaked from an illustrated banner."""
    if line.bbox.y0 >= 0.35 * page_h:
        return False
    txt = _text(line)
    letters = sum(1 for c in txt if c.isalpha())
    return len(line.words) <= 2 and (line.height < 0.9 * body_h or line.mean_conf < 65.0 or letters <= 3)


def _detect_illustrated_chapters(
    pages: list[Page],
    existing_pages: set[int],
    body_h: float,
    margins: _Margins,
) -> list[tuple[Page, Line, str | None]]:
    """Detect chapter starts whose headings live inside dark/inverted illustrations OCR
    cannot read: no running header, no existing chapter title, >= 4 body lines (at least 2
    full-width so front-matter dedications/maps are ignored), and the first real body line
    starts deep on the page (``y0 >= 0.35 * height``) after ignoring short top-zone OCR
    noise. Only activates when a book exhibits at least 5 such pages."""
    candidates: list[tuple[Page, Line, str | None]] = []
    for page in pages:
        if page.number in existing_pages or page.height <= 0:
            continue
        if any(ln.role in (LineRole.HEADER, LineRole.CHAPTER_TITLE) for ln in page.lines):
            continue
        body = [
            ln
            for ln in page.lines
            if ln.words
            and ln.role is LineRole.BODY
            and ln.bbox.y0 < 0.85 * page.height
            and not _is_top_banner_noise(ln, page.height, body_h)
        ]
        if len(body) < 4 or body[0].bbox.y0 < 0.35 * page.height:
            continue
        pm = _page_metrics(page, body_h, margins)
        block_w = max(1.0, pm.right - pm.left)
        full_lines = sum(1 for ln in body if ln.bbox.width >= 0.55 * block_w)
        if full_lines < 4:
            continue
        first = body[0]
        first_txt = _text(first)
        letters = [c for c in first_txt if c.isalpha()]
        is_short_upper = (
            len(first.words) <= 5
            and len(letters) >= 3
            and all(c == tr_upper(c) for c in letters)
        )
        candidates.append((page, first, first_txt if is_short_upper else None))
    return candidates if len(candidates) >= 5 else []


def _repair_part_numbers(entries: list[tuple[int, Chapter, ChapterCandidate]]) -> None:
    """Fill missing part numbers (e.g. ``©. KISIM`` cleaned to ``KISIM``) from sequence."""
    parts = [(idx, ch, cand) for idx, (_, ch, cand) in enumerate(entries) if ch.level == 1 and ("KISIM" in tr_upper(ch.title) or "KİSİM" in tr_upper(ch.title))]
    if len(parts) < 2:
        return
    for pos, (entry_idx, ch, cand) in enumerate(parts):
        if cand.number is not None:
            continue
        prev_num = parts[pos - 1][2].number if pos > 0 else None
        next_num = parts[pos + 1][2].number if pos + 1 < len(parts) else None
        inferred: int | None = None
        if prev_num is not None and next_num is not None and next_num == prev_num + 2:
            inferred = prev_num + 1
        elif prev_num is not None and pos == len(parts) - 1:
            inferred = prev_num + 1
        elif next_num is not None and pos == 0 and next_num > 1:
            inferred = next_num - 1
        if inferred is not None:
            new_title = f"{inferred}. {ch.title}"
            ch.title = new_title
            cand.title = new_title
            cand.number = inferred


def _build_chapters(pages: list[Page], report: AnalysisReport, body_h: float, margins: _Margins, wordlist: WordList) -> list[Chapter]:
    groups = _collect_groups(pages, wordlist)
    groups = _drop_front_and_back(groups, pages, body_h, margins, report)
    groups = _fill_gaps(groups, pages, body_h, report, wordlist)
    _repair_numbers(groups, body_h)
    has_parts = any(_is_part(lines) for _, lines in groups)

    existing_pages = {page.number for page, _ in groups}
    illustrated = _detect_illustrated_chapters(pages, existing_pages, body_h, margins)

    entries: list[tuple[int, Chapter, ChapterCandidate]] = []
    for page, lines in groups:
        is_part = _is_part(lines)
        level = 1 if is_part or not has_parts else 2
        title = _clean_part_title(_group_title(lines)) if is_part else _group_title(lines)
        number = next((n for n in (_number_of(_text(ln)) for ln in lines) if n is not None), None)
        ch = Chapter(title=title, start_line_id=lines[0].id, level=level)
        cand = ChapterCandidate(page.number, [ln.id for ln in lines], title, 0, level, number)
        entries.append((page.number, ch, cand))

    if illustrated:
        ill_level = 2 if has_parts else 1
        for idx, (page, first_line, short_title) in enumerate(illustrated, start=1):
            if short_title is not None:
                first_line.role = LineRole.CHAPTER_TITLE
                title = f"{idx} — {short_title}"
            else:
                title = f"Bölüm {idx}"
            ch = Chapter(title=title, start_line_id=first_line.id, level=ill_level)
            cand = ChapterCandidate(page.number, [first_line.id], title, 0, ill_level, idx)
            entries.append((page.number, ch, cand))

    entries.sort(key=lambda item: item[0])
    if has_parts:
        _repair_part_numbers(entries)
    chapters: list[Chapter] = []
    for _, ch, cand in entries:
        chapters.append(ch)
        report.chapters.append(cand)
    return chapters


def _selected(project: Project, numbers: Iterable[int] | None) -> list[Page]:
    if numbers is None:
        return list(project.pages)
    wanted = set(numbers)
    return [p for p in project.pages if p.number in wanted]


def _is_toc_heading(text: str) -> bool:
    cleaned = re.sub(r"[^\w\s]", "", tr_upper(text)).strip()
    return cleaned in _TOC_HEADINGS


def _toc_entry_line_ratio(page: Page) -> float:
    if any(ln.role in (LineRole.CHAPTER_TITLE, LineRole.DROPCAP) for ln in page.lines):
        return 0.0
    content = [ln for ln in page.lines if ln.words and ln.role not in _SKIPPED_ROLES]
    if not content:
        return 0.0
    hits = 0
    for ln in content:
        txt = _text(ln)
        if len(ln.words) <= 10 and _TOC_LINE_WITH_PAGE.match(txt):
            hits += 1
    return hits / len(content)


def find_toc_pages(pages: list[Page]) -> list[Page]:
    """Locate Table of Contents (İçindekiler) pages in the front or back matter."""
    if not pages:
        return []
    ordered = sorted(pages, key=lambda p: p.number)
    front = ordered[:_TOC_FRONT_SCAN]
    back = ordered[-_TOC_BACK_SCAN:] if len(ordered) > _TOC_FRONT_SCAN else []

    for region in (front, back):
        for idx, page in enumerate(region):
            top_lines = [ln for ln in page.lines if ln.words and ln.role not in _SKIPPED_ROLES][:5]
            if any(_is_toc_heading(_text(ln)) for ln in top_lines):
                toc_pages = [page]
                for cont in region[idx + 1 :]:
                    if _toc_entry_line_ratio(cont) >= 0.45:
                        toc_pages.append(cont)
                    else:
                        break
                return toc_pages
    return []


def parse_toc_entries(toc_pages: list[Page]) -> list[TocEntry]:
    """Extract chapter entries (title, optional number, optional printed page ref) from TOC pages."""
    entries: list[TocEntry] = []
    for page in toc_pages:
        for line in page.lines:
            if not line.words or line.role in _SKIPPED_ROLES:
                continue
            text = _text(line)
            if not text or _is_toc_heading(text):
                continue
            page_ref: int | None = None
            title = text
            match = _TOC_LINE_WITH_PAGE.match(text)
            if match:
                title = match.group(1).strip(" .·•…-–—:")
                page_ref = int(match.group(2))
            else:
                if _number_of(text) is None and not any(k in tr_upper(text) for k in _KEYWORDS):
                    continue
                title = text.strip(" .·•…-–—:")
            if not title or not any(c.isalpha() or c.isdigit() for c in title):
                continue
            if tr_casefold(title) in _TOC_IGNORE_TITLES:
                continue
            entries.append(TocEntry(title=title, number=_number_of(title), page_ref=page_ref, source_page=page.number))
    return entries


def _norm_title_for_match(text: str) -> str:
    cleaned = re.sub(r"[^\w\s]", " ", tr_casefold(text))
    return " ".join(cleaned.split())


def compare_with_toc(chapters: list[Chapter], pages: list[Page]) -> TocComparison | None:
    """Compare detected ``chapters`` against a book's Table of Contents if one exists."""
    toc_pages = find_toc_pages(pages)
    if not toc_pages:
        return None
    entries = parse_toc_entries(toc_pages)
    if len(entries) < 2:
        return None

    matched_chapter_indices: set[int] = set()
    missing: list[TocEntry] = []

    chap_norms = [_norm_title_for_match(ch.title) for ch in chapters]
    chap_nums = [_number_of(ch.title) for ch in chapters]

    for entry in entries:
        e_norm = _norm_title_for_match(entry.title)
        best_idx: int | None = None
        best_score = 0.0
        for idx, (c_norm, c_num) in enumerate(zip(chap_norms, chap_nums)):
            if idx in matched_chapter_indices:
                continue
            sim = float(fuzz.token_set_ratio(e_norm, c_norm))
            if entry.number is not None and c_num == entry.number:
                sim = max(sim, 85.0)
            if sim > best_score:
                best_score = sim
                best_idx = idx
        if best_idx is not None and best_score >= 65.0:
            matched_chapter_indices.add(best_idx)
        else:
            missing.append(entry)

    extra_ids = [ch.start_line_id for idx, ch in enumerate(chapters) if idx not in matched_chapter_indices]
    expected = len(entries)
    found = len(chapters)
    warning: str | None = None
    if expected != found or missing or extra_ids:
        warning = f"İçindekilerde {expected} bölüm var, {found} bulundu"
    return TocComparison(
        toc_pages=[p.number for p in toc_pages],
        entries=entries,
        expected_count=expected,
        found_count=found,
        missing_entries=missing,
        extra_chapter_ids=extra_ids,
        warning=warning,
    )


def analyze(project: Project, wordlist: WordList, numbers: Iterable[int] | None = None) -> AnalysisReport:
    """Assign line roles (§3.5 steps 1–4) and rebuild ``project.chapters``.

    Pages marked ``reviewed`` keep the roles the user set; their chapter titles still
    count. Analysis is idempotent: roles of other pages are recomputed from scratch.
    """
    pages = _selected(project, numbers)
    report = AnalysisReport()
    fresh = [p for p in pages if p.status is not PageStatus.REVIEWED]
    for page in fresh:
        _reset_roles(page)
    body_h = body_height(pages)
    _mark_running_heads(fresh, body_h, report, wordlist)
    margins = book_margins(pages, body_h)
    for page in fresh:
        metrics = _page_metrics(page, body_h, margins)
        _mark_ornaments(page, wordlist, metrics, report)
        _mark_dropcaps(page, metrics, report)
        _mark_scene_symbols(page, metrics)
    pattern = _learn_chapter_pattern(pages, body_h, margins)
    if pattern is not None:
        report.learned_pattern = pattern.describe()
    for page in fresh:
        metrics = _page_metrics(page, body_h, margins)
        _mark_chapters(page, metrics, report, pattern)
    for page in pages:
        metrics = _page_metrics(page, body_h, margins)
        report.scene_breaks += [ln.id for ln in page.lines if ln.role is LineRole.SCENE_BREAK]
        report.scene_breaks += sorted(scene_gaps(page, metrics))
    project.chapters = _build_chapters(pages, report, body_h, margins, wordlist)
    report.toc_comparison = compare_with_toc(project.chapters, pages)
    return report




@dataclass
class Run:
    text: str
    style: Style = Style.NORMAL


@dataclass
class Block:
    kind: str
    runs: list[Run] = field(default_factory=list)

    def plain_text(self) -> str:
        return " ".join(run.text for run in self.runs)


@dataclass
class Section:
    title: str = ""
    title_lines: list[list[Run]] = field(default_factory=list)
    level: int = 1
    start_line_id: str = ""
    blocks: list[Block] = field(default_factory=list)


@dataclass
class Document:
    sections: list[Section] = field(default_factory=list)


@dataclass
class _Token:
    text: str
    style: Style
    height: int = 0


def _effective_style(word: Word) -> Style:
    return word.style if word.style_status is StyleStatus.APPROVED else Style.NORMAL


def _runs(tokens: list[_Token]) -> list[Run]:
    runs: list[Run] = []
    for token in tokens:
        if runs and runs[-1].style is token.style:
            runs[-1].text += " " + token.text
        else:
            runs.append(Run(token.text, token.style))
    return runs


def _starts_upper(text: str) -> bool:
    core = word_core(text)
    return bool(core) and core[0].isalpha() and core[0] == tr_upper(core[0])


def join_hyphenated(left: str, right: str, wordlist: WordList) -> str:
    """§3.5.5: ``ken-`` + ``dimi`` → ``kendimi``; ``Alexan-`` + ``dar’ı`` → ``Alexandar’ı``
    (a word split at the line end continues in lower case); ``Ankara-`` + ``İstanbul``
    keeps the hyphen."""
    stem = left[:-1]
    if _starts_upper(stem) and _starts_upper(right):
        return stem + "-" + right
    combined = stem + right
    core = word_core(combined)
    right_core = word_core(right)
    lower_right = right_core[:1].isalpha() and tr_upper(right_core[:1]) != right_core[:1]
    if core in wordlist or lower_right or (core[:1].isalpha() and tr_upper(core[:1]) != core[:1]):
        return combined
    return stem + "-" + right


def _ends_sentence(text: str) -> bool:
    return text.rstrip(_CLOSERS).endswith(_SENTENCE_END)


class _Flow:
    def __init__(self, wordlist: WordList, chapters: dict[str, Chapter]) -> None:
        self.wordlist = wordlist
        self.chapters = chapters
        self.document = Document()
        self.section: Section | None = None
        self.paragraph: list[_Token] = []
        self.line_end_hyphen = False
        self.initial: str | None = None
        self.initial_box: BBox | None = None
        self.last_body: tuple[Line, _Metrics] | None = None

    def _ensure_section(self) -> Section:
        if self.section is None:
            self.section = Section(title="Başlangıç")
            self.document.sections.append(self.section)
        return self.section

    def end_paragraph(self) -> None:
        if self.paragraph:
            self._ensure_section().blocks.append(Block("paragraph", _runs(self.paragraph)))
        self.paragraph = []
        self.line_end_hyphen = False

    def start_section(self, lines: list[Line]) -> None:
        self.end_paragraph()
        chapter = self.chapters.get(lines[0].id)
        title_lines = [_runs([_Token(w.text, _effective_style(w)) for w in ln.words]) for ln in lines]
        self.section = Section(
            title=chapter.title if chapter else _group_title(lines),
            title_lines=title_lines,
            level=chapter.level if chapter else 1,
            start_line_id=lines[0].id,
        )
        self.document.sections.append(self.section)
        self.last_body = None

    def start_body_section(self, chapter: Chapter) -> None:
        self.end_paragraph()
        self.section = Section(
            title=chapter.title,
            title_lines=[[Run(chapter.title)]],
            level=chapter.level,
            start_line_id=chapter.start_line_id,
        )
        self.document.sections.append(self.section)
        self.last_body = None

    def add_title_line(self, line: Line) -> None:
        assert self.section is not None
        self.section.title_lines.append(_runs([_Token(w.text, _effective_style(w)) for w in line.words]))
        if self.section.start_line_id not in self.chapters:
            self.section.title = self.section.title + " — " + _text(line) if self.section.title else _text(line)

    def scene_break(self, symbol: bool) -> None:
        """A printed separator (``* * *``, ``⁂``) is kept as a separator; a scene change
        the book marks only with blank space stays blank space (``gap``)."""
        self.end_paragraph()
        blocks = self._ensure_section().blocks
        if symbol:
            blocks.append(Block("scene", [Run("* * *")]))
        elif blocks and blocks[-1].kind == "paragraph":
            blocks.append(Block("gap"))
        self.last_body = None

    def add_body_line(self, line: Line, new_paragraph: bool, metrics: _Metrics) -> None:
        if new_paragraph:
            self.end_paragraph()
        tokens = [_Token(w.text, _effective_style(w), w.bbox.height) for w in line.words]
        if self.initial is not None and tokens:
            tokens[0].text = self.initial + tokens[0].text
            self.initial = None
        if len(tokens) > 1 and _single_initial(line.words[0], metrics.body_height) and _at_left_margin(line.words[0].bbox, metrics):
            self.initial_box = line.words[0].bbox
            tokens[1].text = tokens[0].text + tokens[1].text
            tokens = tokens[1:]
        if self.line_end_hyphen and self.paragraph and tokens:
            last = self.paragraph[-1]
            last.text = join_hyphenated(last.text, tokens[0].text, self.wordlist)
            tokens = tokens[1:]
        self.paragraph.extend(tokens)
        self.line_end_hyphen = bool(self.paragraph) and self.paragraph[-1].text.endswith("-") and len(word_core(self.paragraph[-1].text)) > 0
        self.last_body = (line, metrics)


def _auto_para_start(line: Line, previous: tuple[Line, _Metrics] | None, metrics: _Metrics, beside_initial: bool) -> bool:
    first = line.words[0].text if line.words else ""
    if is_dialogue_dash(first) or first.startswith("—"):
        return True
    if beside_initial:
        return False
    if line.bbox.x0 - metrics.left >= _INDENT_RATIO * metrics.body_height:
        return True
    if previous is None:
        return True
    prev_line, prev_metrics = previous
    short = prev_metrics.right - prev_line.bbox.x1 >= _SHORT_LINE_RATIO * prev_metrics.body_height
    return short and _ends_sentence(_text(prev_line))


def build_document(project: Project, wordlist: WordList, numbers: Iterable[int] | None = None) -> Document:
    """Flow the analysed pages into sections and paragraphs (§3.5 steps 5–7). Nothing
    here is stored: the document is rebuilt from tokens for every export.

    Everything before the first chapter (title pages, imprint, dedication, lists) is
    left out unless ``settings.include_front_matter``; a book without chapters keeps it."""
    pages = _selected(project, numbers)
    skip_front = not project.settings.include_front_matter and bool(project.chapters)
    body_h = body_height(pages)
    chapters = {c.start_line_id: c for c in project.chapters}
    flow = _Flow(wordlist, chapters)
    margins = book_margins(pages, body_h)
    for page in pages:
        metrics = _page_metrics(page, body_h, margins)
        gaps = scene_gaps(page, metrics)
        in_title = False
        for line in page.lines:
            if not line.words or line.role in _SKIPPED_ROLES:
                continue
            if skip_front and flow.section is None and line.role is not LineRole.CHAPTER_TITLE and line.id not in chapters:
                continue
            if line.role is LineRole.CHAPTER_TITLE:
                if in_title:
                    flow.add_title_line(line)
                else:
                    flow.start_section([line])
                    in_title = True
                continue
            in_title = False
            if line.id in chapters:
                flow.start_body_section(chapters[line.id])
            if line.role is LineRole.SCENE_BREAK:
                flow.scene_break(symbol=True)
                continue
            if line.role is LineRole.DROPCAP:
                flow.end_paragraph()
                flow.initial = "".join(w.text for w in line.words)
                flow.initial_box = line.bbox
                flow.last_body = None
                continue
            is_gap = line.scene_break is SceneBreak.FORCED_ON or (
                line.scene_break is SceneBreak.AUTO and line.id in gaps
            )
            if is_gap:
                flow.scene_break(symbol=False)
            box = flow.initial_box
            beside = box is not None and box.y0 <= (line.bbox.y0 + line.bbox.y1) / 2 <= box.y1 and flow.initial is None
            if box is not None and not beside and flow.initial is None and line.bbox.y0 > box.y1:
                flow.initial_box = None
            if line.para_start is ParaStart.FORCED_ON:
                new = True
            elif line.para_start is ParaStart.FORCED_OFF:
                new = False
            elif flow.initial is not None:
                new = True
            else:
                new = _auto_para_start(line, flow.last_body, metrics, beside)
            flow.add_body_line(line, new, metrics)
        flow.initial_box = None
        flow.initial = None
    flow.end_paragraph()
    return flow.document


def _edit_distance(a: str, b: str) -> int:
    if a == b:
        return 0
    if abs(len(a) - len(b)) > 2:
        return 3
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, start=1):
        curr = [i]
        for j, cb in enumerate(b, start=1):
            cost = 0 if ca == cb else 1
            curr.append(min(curr[-1] + 1, prev[j] + 1, prev[j - 1] + cost))
        prev = curr
    return prev[-1]


_COMMON_WORD_FREQ = 10_000


def _collect_proper_names(
    pages: Iterable[Page],
    wordlist: WordList | None = None,
) -> tuple[Counter[str], dict[str, str]]:
    """Collect proper-name frequencies and their most common original casing from
    mid-sentence capitalized words. Uses mid-sentence capitalization ratio rather than
    raw wordlist membership so character names that happen to appear in subtitle-derived
    wordlists (``Kaz``, ``Nina``, ``Matthias``, ``Wylan``, ``Jesper``) are kept while
    ordinary Turkish words (``fakat``, ``geri``, ``işin``, ``peki``) are excluded."""
    cap_counts: Counter[str] = Counter()
    lower_counts: Counter[str] = Counter()
    forms: dict[str, Counter[str]] = {}
    for page in pages:
        for line in page.lines:
            if line.role not in (LineRole.BODY, LineRole.CHAPTER_TITLE):
                continue
            for idx, word in enumerate(line.words):
                if idx == 0:
                    continue
                prev_raw = line.words[idx - 1].text.rstrip(_CLOSERS)
                if prev_raw.endswith(_SENTENCE_END):
                    continue
                raw = word.text.strip("“”\"‘’'«»()[].,;:!?—–-")
                if not raw:
                    continue
                stem = re.split(r"[’']", raw, maxsplit=1)[0]
                if not (len(stem) >= 3 and stem[0].isalpha() and all(c.isalpha() for c in stem)):
                    continue
                if all(c == tr_upper(c) for c in stem):
                    continue
                cf = tr_casefold(stem)
                if stem[0] == tr_upper(stem[0]):
                    cap_counts[cf] += 1
                    forms.setdefault(cf, Counter())[stem] += 1
                else:
                    lower_counts[cf] += 1
    counts: Counter[str] = Counter()
    canonical: dict[str, str] = {}
    for cf, cap in cap_counts.items():
        low = lower_counts.get(cf, 0)
        ratio = cap / (cap + low)
        if ratio < 0.85:
            continue
        if wordlist is not None and wordlist.frequency(cf) >= _COMMON_WORD_FREQ:
            if cap < 15 or ratio < 0.92:
                continue
        counts[cf] = cap
        canonical[cf] = forms[cf].most_common(1)[0][0]
    return counts, canonical


def _banner_norm(text: str) -> str:
    """Case-fold and neutralize Turkish dotless-i (``ı``/``i``) so ALL-CAPS foreign names
    like ``MATTHIAS`` or ``INEJ`` match ``Matthias`` / ``Inej`` without a spurious edit cost."""
    return tr_casefold(text).replace("ı", "i")


def match_banner_name(
    raw_text: str,
    local_names: Counter[str],
    book_names: Counter[str],
    character_names: Iterable[str] = (),
    *,
    canonical_forms: dict[str, str] | None = None,
    wordlist: WordList | None = None,
) -> str | None:
    """Match noisy OCR text from an inverted chapter banner strictly against character names
    and frequent mid-sentence proper names (never ordinary Turkish words). Returns the
    character-list or natural proper-name casing (e.g. ``Matthias``, ``Inej``), never
    ``tr_upper``."""
    raw_tokens = [re.sub(r"[^A-Za-zÇĞİÖŞÜçğıöşü]", "", tok) for tok in raw_text.split()]
    tokens = [t for t in raw_tokens if len(t) >= 2]
    if not tokens:
        return None
    probes: list[str] = list(tokens)
    for a, b in zip(tokens, tokens[1:]):
        combined = a + b
        if 4 <= len(combined) <= 18:
            probes.append(combined)

    char_map: dict[str, str] = {}
    for name in character_names:
        for part in name.split():
            clean = re.sub(r"[^A-Za-zÇĞİÖŞÜçğıöşü]", "", part)
            if len(clean) >= 3:
                char_map[_banner_norm(clean)] = clean

    def _allowed(cf: str, book_freq: int = 0) -> bool:
        n = _banner_norm(cf)
        if n in char_map:
            return True
        if wordlist is not None:
            wfreq = wordlist.frequency(cf)
            if wfreq >= _COMMON_WORD_FREQ:
                return False
            if wfreq >= 100 and book_freq < 80:
                return False
            if wfreq > 0 and book_freq < 10:
                return False
        return True

    forms: dict[str, tuple[int, str]] = {}
    for cf, orig in (canonical_forms or {}).items():
        nk = _banner_norm(cf)
        score = book_names.get(cf, 0) * 10 + local_names.get(cf, 0)
        if nk not in forms or score > forms[nk][0]:
            forms[nk] = (score, orig)

    book_vocab: dict[str, int] = {}
    for k, v in book_names.items():
        if len(k) >= 3 and v >= 5 and _allowed(k, book_freq=v):
            nk = _banner_norm(k)
            book_vocab[nk] = book_vocab.get(nk, 0) + v

    # Local names only boost names already verified as character names or frequent book proper names
    local_vocab: dict[str, int] = {}
    for k, v in local_names.items():
        nk = _banner_norm(k)
        if len(k) >= 3 and v >= 1 and (nk in char_map or nk in book_vocab):
            local_vocab[nk] = local_vocab.get(nk, 0) + v

    best: tuple[int, int, str] | None = None  # (score_rank, freq, matched_norm)

    def _consider(rank: int, freq: int, matched_norm: str) -> None:
        nonlocal best
        cand = (rank, freq, matched_norm)
        if best is None or cand[:2] > best[:2]:
            best = cand

    for probe in probes:
        p = _banner_norm(probe)
        if len(p) < 3:
            continue
        # 3-letter tokens (e.g. "Kaz") must appear ALL-CAPS in the banner to avoid mixed-case OCR noise ("Van", "Per")
        if len(p) == 3 and probe != tr_upper(probe):
            continue
        if p in char_map:
            _consider(100, book_vocab.get(p, 100), p)
        if p in local_vocab:
            _consider(90, local_vocab[p] * 10 + book_vocab.get(p, 0), p)
        if p in book_vocab:
            _consider(70, book_vocab[p], p)

        # No fuzzy matching for 3-letter tokens (prevents random OCR noise hitting "Kaz"/"Van")
        if len(p) <= 3:
            continue
        max_d = 1 if len(p) <= 5 else 2
        for vocab, base_rank in ((char_map, 60), (local_vocab, 50), (book_vocab, 30)):
            for target in vocab:
                if len(target) < 4 or abs(len(target) - len(p)) > max_d:
                    continue
                d = _edit_distance(p, target)
                if 0 < d <= max_d:
                    sim = 1.0 - d / max(len(p), len(target))
                    if sim < (0.75 if len(target) <= 5 else 0.65):
                        continue
                    freq = local_vocab.get(target, 0) * 10 + book_vocab.get(target, 1)
                    _consider(base_rank - d * 10, freq, target)

    if best is None:
        return None
    matched_norm = best[2]
    if matched_norm in char_map:
        return char_map[matched_norm]
    if matched_norm in forms:
        return forms[matched_norm][1]
    return matched_norm[:1].upper() + matched_norm[1:]


def _clean_dark_part_image(gray: Any) -> Any:
    """Isolate bright white text on textured dark/starry part divider pages by
    thresholding bright pixels and removing small speckles and page-edge strips."""
    import cv2
    import numpy as np

    h, w = gray.shape[:2]
    margin = int(w * 0.06)
    crop = gray[:, margin : w - margin] if w > 2 * margin else gray
    mask = (crop > 170).astype(np.uint8) * 255
    num, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    clean = np.full_like(crop, 255)
    for i in range(1, num):
        area = int(stats[i, cv2.CC_STAT_AREA])
        cw = int(stats[i, cv2.CC_STAT_WIDTH])
        ch = int(stats[i, cv2.CC_STAT_HEIGHT])
        if area >= 15 and ch >= 6 and cw < crop.shape[1] * 0.5:
            clean[labels == i] = 0
    return clean


def _resolve_dark_part_pages(
    project: Project,
    doc: Any,
    engine_psm6: Any,
    report: AnalysisReport | None = None,
) -> int:
    """Recover full-page inverted (white-on-black) part divider pages such as
    ``1. KISIM / TERK EDİLMİŞ`` or ``6. KISIM / ETKİ VE TEPKİ`` that standard OCR skips."""
    import numpy as np
    import pymupdf

    chapter_by_page: dict[int, Chapter] = {}
    for ch in project.chapters:
        m = re.match(r"^p(\d+)-", ch.start_line_id)
        if m:
            chapter_by_page[int(m.group(1))] = ch

    recovered = 0
    for page in project.pages:
        if page.number <= 4 or not (0 <= page.pdf_index < len(doc)):
            continue
        existing = chapter_by_page.get(page.number)
        if existing is not None and existing.level == 1 and ("KISIM" in tr_upper(existing.title) or "KİSİM" in tr_upper(existing.title)):
            continue
        if len(page.lines) > 4:
            continue
        pix = doc[page.pdf_index].get_pixmap(dpi=150, colorspace=pymupdf.csGRAY)
        gray = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width)
        if float(gray.mean()) >= 100.0:
            continue
        cleaned = _clean_dark_part_image(gray)
        lines = engine_psm6.recognize(cleaned, project.settings.ocr_lang)
        texts = [ln.plain_text().strip() for ln in lines if ln.words]
        joined_upper = tr_upper(" ".join(texts))
        if "KISIM" not in joined_upper and "KİSİM" not in joined_upper:
            continue
        part_lines = [t for t in texts if any(c.isalpha() or c.isdigit() for c in t)]
        title = _clean_part_title(" — ".join(part_lines))
        if existing is not None:
            existing.title = title
            existing.level = 1
        else:
            start_id = page.lines[0].id if page.lines else f"p{page.number:04d}-l001"
            new_ch = Chapter(title=title, start_line_id=start_id, level=1)
            project.chapters.append(new_ch)
            if report is not None:
                report.chapters.append(ChapterCandidate(page.number, [start_id], title, 0, 1, _number_of(title)))
        recovered += 1

    if recovered:
        def _pnum(ch: Chapter) -> int:
            m = re.match(r"^p(\d+)-", ch.start_line_id)
            return int(m.group(1)) if m else 0
        project.chapters.sort(key=_pnum)
        if report is not None:
            report.chapters.sort(key=lambda c: c.page)
    return recovered


def resolve_illustrated_titles(
    project: Project,
    pdf_path: Path,
    engine: Any | None = None,
    report: AnalysisReport | None = None,
    wordlist: WordList | None = None,
) -> int:
    """For chapters detected geometrically with generic titles (``Bölüm N``), attempt
    connected-component inverted-banner OCR on those pages only and resolve the name
    against character names and mid-sentence proper names. Unresolved banners are marked
    ``Bölüm N ?``. Also recovers full-page inverted (white-on-black) part divider pages.
    Returns the number of resolved titles."""
    generic_chapters = [ch for ch in project.chapters if _GENERIC_CHAPTER_RE.match(ch.title.strip())]
    if not generic_chapters or not pdf_path.is_file():
        return 0

    import numpy as np
    import pymupdf

    from epubarchiver.image_processing import extract_inverted_banner
    from epubarchiver.ocr import create_engine

    if engine is None:
        engine = create_engine(project.settings.ocr_engine, options={"psm": 11}, reread_threshold=0.0)
    engine_psm6 = create_engine(project.settings.ocr_engine, options={"psm": 6}, reread_threshold=0.0)

    book_names, book_forms = _collect_proper_names(project.pages, wordlist)
    page_by_num = {p.number: p for p in project.pages}
    report_by_line = {c.line_ids[0]: c for c in report.chapters if c.line_ids} if report is not None else {}

    resolved = 0
    doc = pymupdf.open(pdf_path)
    try:
        resolved += _resolve_dark_part_pages(project, doc, engine_psm6, report=report)
        for ch in generic_chapters:
            m = re.match(r"^p(\d+)-", ch.start_line_id)
            if not m:
                continue
            pno = int(m.group(1))
            page = page_by_num.get(pno)
            if page is None or not (0 <= page.pdf_index < len(doc)):
                continue
            seq_num = ch.title.split()[1]
            pix = doc[page.pdf_index].get_pixmap(dpi=300, colorspace=pymupdf.csGRAY)
            gray = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width)
            banner = extract_inverted_banner(gray)
            matched: str | None = None
            if banner is not None:
                lines = engine.recognize(banner, project.settings.ocr_lang)
                raw_text = " ".join(ln.plain_text() for ln in lines)
                if raw_text.strip():
                    local_pages = [p for n in (pno, pno + 1) if (p := page_by_num.get(n)) is not None]
                    local_names, local_forms = _collect_proper_names(local_pages, wordlist)
                    merged_forms = {**book_forms, **local_forms}
                    matched = match_banner_name(
                        raw_text,
                        local_names,
                        book_names,
                        project.character_names,
                        canonical_forms=merged_forms,
                        wordlist=wordlist,
                    )
            if matched:
                new_title = f"{seq_num} — {matched}"
                resolved += 1
            else:
                new_title = f"Bölüm {seq_num} ?"
            ch.title = new_title
            if ch.start_line_id in report_by_line:
                report_by_line[ch.start_line_id].title = new_title
    finally:
        doc.close()
    return resolved
