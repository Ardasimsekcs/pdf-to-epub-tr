from __future__ import annotations

import re
import statistics
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field

from rapidfuzz import fuzz, process

from .models import BBox, Chapter, Line, LineRole, Page, PageStatus, ParaStart, Project, Source, Style, StyleStatus, Word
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
_SANDWICH_GAP = 6.0
_SUBTITLE_GAP = 3.5
_TITLE_MAX_WORDS = 8
_TITLE_LINE_SCORE = 3
_CHAPTER_SCORE = 4
_CENTER_TOLERANCE = 0.12
_TOP_WHITESPACE = 0.12
_SCENE_GAP_PITCH = 1.7
_MIN_LINES_FOR_GAPS = 4
_INDENT_RATIO = 0.8
_SHORT_LINE_RATIO = 2.0
_LONG_LINE_RATIO = 0.8
_REPAIR_WINDOW = 12
_REPAIR_MIN_VOTES = 3

_MARGIN_ROLES = {LineRole.HEADER, LineRole.FOOTER, LineRole.PAGE_NUMBER}
_SKIPPED_ROLES = _MARGIN_ROLES | {LineRole.ORNAMENT}
_KEYWORDS = ("BÖLÜM", "KISIM")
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
_SCENE_SYMBOLS = re.compile(r"^[\*⁂#~•◆◇✦✧·°\s]+$")
_SENTENCE_END = (".", "!", "?", "…", ":")
_CLOSERS = "”’\")»"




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
    if len(long_lines) >= 3:
        left = float(statistics.median(ln.bbox.x0 for ln in long_lines))
        right = float(statistics.median(ln.bbox.x1 for ln in long_lines))
    elif margins and _margin_key(page) in margins:
        left, right = margins[_margin_key(page)]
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


def _mark_running_heads(pages: list[Page], body_h: float, report: AnalysisReport) -> None:
    """The two outermost short lines of each zone (by position, not OCR order) are
    candidates: scans put specks (``il!``, ``kei |``) above the running head, and a
    gutter shadow can stretch the head (``| PIERCE BROWN | 29``), so length is counted in
    words, not width. A tall number-only line is a chapter number, not a page number.
    Specks above a found header (below a footer) are margin too."""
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
            elif sum(c.isalpha() for c in _text(line)) >= 3:
                zone_lines.append(line)
        top.sort(key=lambda ln: ln.bbox.y0)
        bottom.sort(key=lambda ln: -ln.bbox.y1)
        candidates += [(page, ln, LineRole.HEADER.value) for ln in top[:_HEADER_CANDIDATES]]
        candidates += [(page, ln, LineRole.FOOTER.value) for ln in bottom[:_HEADER_CANDIDATES]]
    if not candidates:
        return
    keys = [_header_key(_text(line)) for _, line, _ in candidates]
    matrix = process.cdist(keys, keys, scorer=fuzz.ratio, score_cutoff=_HEADER_SIMILARITY)
    found: list[tuple[Page, Line]] = []
    for (page, line, zone), row in zip(candidates, matrix):
        if int((row > 0).sum()) >= _HEADER_MIN_PAGES:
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


def _is_ornament(line: Line, previous: Line | None, following: Line | None, page: Page, wordlist: WordList, metrics: _Metrics) -> bool:
    """OCR reads a decorative rule (``||||||``) as varying junk: ``DOO``, ``ULU``,
    ``BR AREL ELELLLELELİ``. Three signs: no letters or digits (unless tall: that is a
    misread chapter number); a thin, stretched centred line; or an unknown-word line
    wedged between a chapter number and the title."""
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
        return True
    if (centred and known < 1 or known == 0) and previous is not None and following is not None:
        above = _is_number_line(previous, metrics) and line.bbox.y0 - previous.bbox.y1 <= _SANDWICH_GAP * body_h
        below = _is_centred(following, page, metrics) and following.bbox.y0 - line.bbox.y1 <= _SANDWICH_GAP * body_h
        return above and below
    return False


def _mark_ornaments(page: Page, wordlist: WordList, metrics: _Metrics, report: AnalysisReport) -> None:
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


def _line_score(line: Line, previous: Line | None, page: Page, metrics: _Metrics) -> tuple[int, bool]:
    """Chapter-title score of one line, and whether it is short and centred (required)."""
    text = _text(line)
    if not text or len(line.words) > _TITLE_MAX_WORDS or _is_scene_symbol(line):
        return 0, False
    centred = abs(line.bbox.center_x - metrics.center) <= _CENTER_TOLERANCE * page.width
    if line.bbox.width > 0.75 * (metrics.right - metrics.left):
        centred = False
    upper = tr_upper(text)
    score = 0
    if any(k in upper for k in _KEYWORDS):
        score += 3
    if _number_of(text) is not None:
        score += 2
    if line.height >= _TITLE_HEIGHT_RATIO * metrics.body_height:
        score += 2
    gap_above = line.bbox.y0 - previous.bbox.y1 if previous is not None else line.bbox.y0
    if (previous is None and line.bbox.y0 >= _TOP_WHITESPACE * page.height) or (previous is not None and gap_above >= 2 * metrics.body_height):
        score += 1
    letters = [c for c in text if c.isalpha()]
    if len(letters) >= 2 and all(c == tr_upper(c) for c in letters):
        score += 1
    if centred:
        score += 1
    return score, centred


def _find_title_groups(page: Page, metrics: _Metrics) -> list[tuple[list[Line], int]]:
    content = [ln for ln in page.lines if ln.words and ln.role in (LineRole.BODY, LineRole.CHAPTER_TITLE)]
    groups: list[tuple[list[Line], int]] = []
    current: list[Line] = []
    best = 0
    previous: Line | None = None
    for i, line in enumerate(content):
        score, centred = _line_score(line, previous, page, metrics)
        is_title = centred and score >= _TITLE_LINE_SCORE
        is_subtitle = False
        if not is_title and current and centred and len(line.words) <= _TITLE_MAX_WORDS:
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


def _mark_chapters(page: Page, metrics: _Metrics, report: AnalysisReport) -> None:
    for lines, score in _find_title_groups(page, metrics):
        strong = any(_number_of(_text(ln)) is not None or ln.height >= _TITLE_HEIGHT_RATIO * metrics.body_height or any(k in tr_upper(_text(ln)) for k in _KEYWORDS) for ln in lines)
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
            centred = abs(line.bbox.center_x - metrics.center) <= _CENTER_TOLERANCE * page.width
            if centred or len(_text(line).replace(" ", "")) >= 3:
                line.role = LineRole.SCENE_BREAK


def scene_gaps(page: Page, metrics: _Metrics) -> set[str]:
    """Ids of body lines preceded by an empty line's worth of extra space."""
    body = [ln for ln in page.lines if ln.role is LineRole.BODY and ln.words]
    if len(body) < _MIN_LINES_FOR_GAPS:
        return set()
    result: set[str] = set()
    sequence = [ln for ln in page.lines if ln.words and ln.role not in _MARGIN_ROLES]
    for a, b in zip(sequence, sequence[1:]):
        if a.role is LineRole.BODY and b.role is LineRole.BODY and b.bbox.y0 - a.bbox.y0 >= _SCENE_GAP_PITCH * metrics.pitch:
            result.add(b.id)
    return result


def _reset_roles(page: Page) -> None:
    """Back to ``body``, except drop caps the pipeline recovered from the image (they
    exist only as such a line). Drop caps assigned here are recomputed."""
    for line in page.lines:
        recovered = line.role is LineRole.DROPCAP and all(w.source is Source.OCR for w in line.words)
        if not recovered:
            line.role = LineRole.BODY


def _one_sided_offset(offsets: list[int | None], p: int, before: Counter[int], after: Counter[int]) -> int | None:
    for side, neighbour in ((before, p - 1), (after, p + 1)):
        if not side or not 0 <= neighbour < len(offsets):
            continue
        majority, votes = side.most_common(1)[0]
        if votes >= _REPAIR_MIN_VOTES and offsets[neighbour] == majority:
            return majority
    return None


def _repair_numbers(groups: list[tuple[Page, list[Line]]], body_h: float) -> None:
    """Big chapter numbers are OCR's weakest spot (``25`` → ``29``, ``52`` → ``92``,
    ``36`` → ``326``, unread ``So``). Within a run of correctly read chapters, number minus
    position is constant. A slot whose offset is a minority in the surrounding window,
    while one offset dominates on *both* sides of it, gets that offset's number. Misreads
    in runs (``49, 92, 29, 96, …, 60``) are fixed; a real gap or a restart at 1 changes
    the offset on one side only and is kept. Slots are repaired in order and a repaired
    slot votes with its new offset, so a long run of misreads is fixed from its edge
    inward. An unreadable slot (``ol``, ``0``) at the start or end of the book, where one
    side is empty, takes the offset its direct neighbour shares with that side's majority.
    The slot is the group's first line when it is at most three characters and a number
    or tall; groups whose first line is neither (a part's subtitle) take no position; reviewed
    pages count but are not changed."""
    slots: list[Line | None] = []
    offsets: list[int | None] = []
    for page, lines in groups:
        if any("KISIM" in tr_upper(_text(ln)) for ln in lines):
            continue
        first = lines[0]
        number = _number_of(_text(first)) or None
        short = len(_text(first)) <= 3 and (number is not None or first.height >= _TITLE_HEIGHT_RATIO * body_h)
        if not short and number is None:
            continue
        offsets.append(None if number is None else number - len(offsets))
        slots.append(first if short and page.status is not PageStatus.REVIEWED else None)
    for p, slot in enumerate(slots):
        if slot is None:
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
        slot.words = [slot.words[0]]
        slot.words[0].text = str(p + best)
        offsets[p] = best


def _build_chapters(pages: list[Page], report: AnalysisReport, body_h: float) -> list[Chapter]:
    groups: list[tuple[Page, list[Line]]] = []
    for page in pages:
        current: list[Line] = []
        for line in page.lines:
            if line.role is LineRole.CHAPTER_TITLE:
                current.append(line)
            elif line.role in _SKIPPED_ROLES or not line.words:
                continue
            elif current:
                groups.append((page, current))
                current = []
        if current:
            groups.append((page, current))
    _repair_numbers(groups, body_h)
    has_parts = any(any(k in tr_upper(_text(ln)) for ln in lines for k in ("KISIM",)) for _, lines in groups)
    chapters: list[Chapter] = []
    for page, lines in groups:
        is_part = any("KISIM" in tr_upper(_text(ln)) for ln in lines)
        level = 1 if is_part or not has_parts else 2
        title = _group_title(lines)
        chapters.append(Chapter(title=title, start_line_id=lines[0].id, level=level))
        number = next((n for n in (_number_of(_text(ln)) for ln in lines) if n is not None), None)
        report.chapters.append(ChapterCandidate(page.number, [ln.id for ln in lines], title, 0, level, number))
    return chapters


def _selected(project: Project, numbers: Iterable[int] | None) -> list[Page]:
    if numbers is None:
        return list(project.pages)
    wanted = set(numbers)
    return [p for p in project.pages if p.number in wanted]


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
    _mark_running_heads(fresh, body_h, report)
    margins = book_margins(pages, body_h)
    for page in fresh:
        metrics = _page_metrics(page, body_h, margins)
        _mark_ornaments(page, wordlist, metrics, report)
        _mark_dropcaps(page, metrics, report)
        _mark_scene_symbols(page, metrics)
        _mark_chapters(page, metrics, report)
    for page in pages:
        metrics = _page_metrics(page, body_h, margins)
        report.scene_breaks += [ln.id for ln in page.lines if ln.role is LineRole.SCENE_BREAK]
        report.scene_breaks += sorted(scene_gaps(page, metrics))
    project.chapters = _build_chapters(pages, report, body_h)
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

    def add_title_line(self, line: Line) -> None:
        assert self.section is not None
        self.section.title_lines.append(_runs([_Token(w.text, _effective_style(w)) for w in line.words]))
        if self.section.start_line_id not in self.chapters:
            self.section.title = self.section.title + " — " + _text(line) if self.section.title else _text(line)

    def scene_break(self) -> None:
        self.end_paragraph()
        self._ensure_section().blocks.append(Block("scene", [Run("* * *")]))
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
    here is stored: the document is rebuilt from tokens for every export."""
    pages = _selected(project, numbers)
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
            if line.role is LineRole.CHAPTER_TITLE:
                if in_title:
                    flow.add_title_line(line)
                else:
                    flow.start_section([line])
                    in_title = True
                continue
            in_title = False
            if line.role is LineRole.SCENE_BREAK:
                flow.scene_break()
                continue
            if line.role is LineRole.DROPCAP:
                flow.end_paragraph()
                flow.initial = "".join(w.text for w in line.words)
                flow.initial_box = line.bbox
                flow.last_body = None
                continue
            if line.id in gaps:
                flow.scene_break()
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
