"""Token-level synchronization between the editable chapter text view and the
Project -> Page -> Line -> Word model (CLAUDE.md §3.1).

Nothing in this module stores character offsets or raw chapter strings on disk:
the editable view is rebuilt from tokens on demand and edits are mapped back
to Word/Line objects via paragraph-level word diffing.
"""
from __future__ import annotations

import difflib
from collections.abc import Iterable
from dataclasses import dataclass, field

from .models import BBox, Chapter, Line, LineRole, Page, PageStatus, ParaStart, Project, SceneBreak, Source, Style, StyleStatus, Word
from .text_flow import (
    _SKIPPED_ROLES,
    _at_left_margin,
    _auto_para_start,
    _effective_style,
    _page_metrics,
    _selected,
    _single_initial,
    body_height,
    book_margins,
    join_hyphenated,
    possible_page_boundary_scene_breaks,
    scene_gaps,
)
from .turkish import WordList, nfc, word_core

WordRef = tuple[int, str, str]  # (page_number, line_id, word_id)
LineRef = tuple[int, str]  # (page_number, line_id)


@dataclass
class EditableToken:
    text: str
    style: Style
    page_number: int
    line_id: str
    word_id: str
    conf: float = 100.0
    source: Source = Source.OCR
    hyphen_second: WordRef | None = None
    dropcap_ref: WordRef | None = None
    pending_style: Style | None = None
    auto_approved: bool = False


def _pending_style(word: Word) -> Style | None:
    if word.style_status is StyleStatus.PENDING and word.style is not Style.NORMAL:
        return word.style
    return None


def _is_auto_approved(word: Word) -> bool:
    return word.style_auto and word.style_status is StyleStatus.APPROVED and word.style is not Style.NORMAL


@dataclass
class EditableParagraph:
    kind: str  # "paragraph" | "scene" | "gap"
    tokens: list[EditableToken] = field(default_factory=list)
    line_refs: list[LineRef] = field(default_factory=list)

    def plain_text(self) -> str:
        return " ".join(tok.text for tok in self.tokens)


@dataclass(frozen=True)
class SectionMeta:
    chapter_index: int | None
    title: str
    level: int
    start_line_id: str
    page_numbers: tuple[int, ...]


@dataclass
class EditableSection:
    chapter_index: int | None
    title: str
    level: int
    start_line_id: str
    paragraphs: list[EditableParagraph] = field(default_factory=list)


@dataclass(frozen=True)
class WordEditRecord:
    old_text: str
    new_text: str
    page_number: int
    word_id: str


@dataclass
class ParagraphSyncResult:
    changed: bool
    affected_pages: set[int] = field(default_factory=set)
    corrections: list[WordEditRecord] = field(default_factory=list)


def _find_line(page: Page, line_id: str) -> tuple[int, Line] | None:
    for idx, line in enumerate(page.lines):
        if line.id == line_id:
            return idx, line
    return None


def _find_word(project: Project, ref: WordRef) -> tuple[Page, Line, int, Word] | None:
    page_number, line_id, word_id = ref
    page = project.page_by_number(page_number)
    if page is None:
        return None
    found_line = _find_line(page, line_id)
    if found_line is not None:
        _li, line = found_line
        for wi, word in enumerate(line.words):
            if word.id == word_id:
                return page, line, wi, word
    # Fallback scan in case a line split moved the word to a sibling line on the same page
    for line in page.lines:
        for wi, word in enumerate(line.words):
            if word.id == word_id:
                return page, line, wi, word
    return None


def _next_manual_word_id(page: Page, line: Line) -> str:
    existing = {w.id for ln in page.lines for w in ln.words}
    seq = 1
    while True:
        candidate = f"{line.id}-m{seq:03d}"
        if candidate not in existing:
            return candidate
        seq += 1


def _next_manual_line_id(page: Page) -> str:
    existing = {ln.id for ln in page.lines}
    seq = 1
    while True:
        candidate = f"{page.key}-m{seq:03d}"
        if candidate not in existing:
            return candidate
        seq += 1


def _apply_style(word: Word, style: Style) -> bool:
    if style is Style.NORMAL and word.style_status is StyleStatus.PENDING:
        return False
    target_status = StyleStatus.NONE if style is Style.NORMAL else StyleStatus.APPROVED
    if word.style is style and word.style_status is target_status:
        return False
    word.style = style
    word.style_status = target_status
    return True


def _remove_word_ref(project: Project, ref: WordRef) -> set[int]:
    found = _find_word(project, ref)
    if found is None:
        return set()
    page, line, wi, _word = found
    line.words.pop(wi)
    if line.words:
        line.refresh_bbox()
    return {page.number}


def _neighbor_bbox(line: Line, insert_at: int) -> BBox:
    if not line.words:
        return line.bbox
    if insert_at <= 0:
        first = line.words[0].bbox
        return BBox(max(0, first.x0 - 12), first.y0, first.x0, first.y1)
    prev = line.words[min(insert_at - 1, len(line.words) - 1)].bbox
    return BBox(prev.x1, prev.y0, prev.x1 + max(12, min(40, prev.width)), prev.y1)


def _insert_word(
    project: Project,
    page_number: int,
    line_id: str,
    insert_at: int,
    text: str,
    style: Style,
) -> tuple[Word | None, set[int]]:
    page = project.page_by_number(page_number)
    if page is None:
        return None, set()
    found_line = _find_line(page, line_id)
    if found_line is None:
        return None, set()
    _li, line = found_line
    pos = max(0, min(insert_at, len(line.words)))
    bbox = _neighbor_bbox(line, pos)
    new_word = Word(
        text=nfc(text),
        bbox=bbox,
        conf=100.0,
        style=style,
        style_status=StyleStatus.NONE if style is Style.NORMAL else StyleStatus.APPROVED,
        source=Source.MANUAL,
        id=_next_manual_word_id(page, line),
    )
    line.words.insert(pos, new_word)
    line.refresh_bbox()
    return new_word, {page.number}


def build_section_index(
    project: Project,
    numbers: Iterable[int] | None = None,
) -> tuple[list[SectionMeta], float, tuple[float, float]]:
    """Build lightweight section metadata (titles, levels, page ranges) without
    materializing tokens for the whole book. Also returns ``(body_h, margins)``
    so individual sections can be built lazily on demand."""
    pages = _selected(project, numbers)
    skip_front = not project.settings.include_front_matter and bool(project.chapters)
    body_h = body_height(pages)
    margins = book_margins(pages, body_h)
    chapters_by_id: dict[str, tuple[int, Chapter]] = {
        ch.start_line_id: (idx, ch) for idx, ch in enumerate(project.chapters)
    }

    raw: list[list[object]] = []  # [ch_idx, title, level, start_line_id, list[int]]
    cur: list[object] | None = None

    def ensure_cur(page_num: int) -> list[object]:
        nonlocal cur
        if cur is None:
            cur = [None, "Başlangıç", 1, "", [page_num]]
            raw.append(cur)
        else:
            pnums: list[int] = cur[4]  # type: ignore[assignment]
            if not pnums or pnums[-1] != page_num:
                pnums.append(page_num)
        return cur

    for page in pages:
        in_title = False
        for line in page.lines:
            if not line.words or line.role in _SKIPPED_ROLES:
                continue
            if (
                skip_front
                and cur is None
                and line.role is not LineRole.CHAPTER_TITLE
                and line.id not in chapters_by_id
            ):
                continue
            if line.role is LineRole.CHAPTER_TITLE:
                if in_title and cur is not None:
                    if cur[3] not in chapters_by_id:
                        extra = line.plain_text().strip()
                        cur[1] = f"{cur[1]} — {extra}" if cur[1] else extra
                else:
                    ch_entry = chapters_by_id.get(line.id)
                    if ch_entry is not None:
                        ch_idx, ch = ch_entry
                        cur = [ch_idx, ch.title, ch.level, line.id, [page.number]]
                    else:
                        cur = [None, line.plain_text().strip(), 1, line.id, [page.number]]
                    raw.append(cur)
                    in_title = True
                continue
            in_title = False
            if line.id in chapters_by_id:
                ch_idx, ch = chapters_by_id[line.id]
                cur = [ch_idx, ch.title, ch.level, ch.start_line_id, [page.number]]
                raw.append(cur)
            ensure_cur(page.number)

    metas = [
        SectionMeta(
            chapter_index=r[0],  # type: ignore[arg-type]
            title=str(r[1]),
            level=int(r[2]),  # type: ignore[arg-type]
            start_line_id=str(r[3]),
            page_numbers=tuple(r[4]),  # type: ignore[arg-type]
        )
        for r in raw
    ]
    return metas, body_h, margins


def build_single_editable_section(
    project: Project,
    wordlist: WordList,
    meta: SectionMeta,
    *,
    body_h: float,
    margins: tuple[float, float],
) -> EditableSection:
    """Materialize a single ``EditableSection`` from its ``SectionMeta`` without
    scanning the rest of the book."""
    chapters_by_id: dict[str, tuple[int, Chapter]] = {
        ch.start_line_id: (idx, ch) for idx, ch in enumerate(project.chapters)
    }
    section = EditableSection(
        chapter_index=meta.chapter_index,
        title=meta.title,
        level=meta.level,
        start_line_id=meta.start_line_id,
    )
    pages = [p for num in meta.page_numbers if (p := project.page_by_number(num)) is not None]
    if not pages:
        return section

    para_tokens: list[EditableToken] = []
    para_lines: list[LineRef] = []
    line_end_hyphen = False
    initial: str | None = None
    initial_ref: WordRef | None = None
    initial_box: BBox | None = None
    last_body: tuple[Line, object] | None = None

    active = meta.start_line_id == ""
    done = False

    def end_paragraph() -> None:
        nonlocal para_tokens, para_lines, line_end_hyphen
        if para_tokens:
            section.paragraphs.append(
                EditableParagraph(kind="paragraph", tokens=para_tokens, line_refs=para_lines)
            )
        para_tokens = []
        para_lines = []
        line_end_hyphen = False

    def scene_break(symbol: bool, page_number: int, line_id: str) -> None:
        nonlocal last_body
        end_paragraph()
        paras = section.paragraphs
        if symbol:
            paras.append(EditableParagraph(kind="scene", tokens=[], line_refs=[(page_number, line_id)]))
        elif paras and paras[-1].kind == "paragraph":
            paras.append(EditableParagraph(kind="gap", tokens=[], line_refs=[(page_number, line_id)]))
        last_body = None

    def possible_scene_break(page_number: int, line_id: str) -> None:
        end_paragraph()
        paras = section.paragraphs
        if paras and paras[-1].kind == "paragraph":
            paras.append(EditableParagraph(kind="possible_gap", tokens=[], line_refs=[(page_number, line_id)]))

    possible_breaks = possible_page_boundary_scene_breaks(pages, body_h, margins, set(chapters_by_id))

    for page in pages:
        if done:
            break
        metrics = _page_metrics(page, body_h, margins)
        gaps = scene_gaps(page, metrics)
        in_title = False
        for line in page.lines:
            if not line.words or line.role in _SKIPPED_ROLES:
                continue
            if line.role is LineRole.CHAPTER_TITLE:
                if not active:
                    if line.id == meta.start_line_id:
                        active = True
                        in_title = True
                    continue
                if in_title:
                    continue
                done = True
                break
            in_title = False
            if line.id in chapters_by_id:
                if not active:
                    if line.id == meta.start_line_id:
                        active = True
                    else:
                        continue
                else:
                    done = True
                    break
            if not active:
                continue

            if line.role is LineRole.SCENE_BREAK:
                scene_break(True, page.number, line.id)
                continue
            if line.role is LineRole.DROPCAP:
                end_paragraph()
                initial = "".join(w.text for w in line.words)
                initial_ref = (page.number, line.id, line.words[0].id)
                initial_box = line.bbox
                last_body = None
                continue
            is_gap = line.scene_break is SceneBreak.FORCED_ON or (
                line.scene_break is SceneBreak.AUTO and line.id in gaps
            )
            if is_gap:
                scene_break(False, page.number, line.id)
            elif (page.number, line.id) in possible_breaks:
                possible_scene_break(page.number, line.id)
            box = initial_box
            beside = box is not None and box.y0 <= (line.bbox.y0 + line.bbox.y1) / 2 <= box.y1 and initial is None
            if box is not None and not beside and initial is None and line.bbox.y0 > box.y1:
                initial_box = None
            if line.para_start is ParaStart.FORCED_ON:
                new_para = True
            elif line.para_start is ParaStart.FORCED_OFF:
                new_para = False
            elif initial is not None:
                new_para = True
            else:
                new_para = _auto_para_start(line, last_body, metrics, beside)  # type: ignore[arg-type]

            if new_para:
                end_paragraph()

            tokens = [
                EditableToken(
                    text=w.text,
                    style=_effective_style(w),
                    page_number=page.number,
                    line_id=line.id,
                    word_id=w.id,
                    conf=w.conf,
                    source=w.source,
                    pending_style=_pending_style(w),
                    auto_approved=_is_auto_approved(w),
                )
                for w in line.words
            ]
            if initial is not None and tokens:
                tokens[0].text = initial + tokens[0].text
                tokens[0].dropcap_ref = initial_ref
                initial = None
                initial_ref = None
            if (
                len(tokens) > 1
                and _single_initial(line.words[0], metrics.body_height)
                and _at_left_margin(line.words[0].bbox, metrics)
            ):
                initial_box = line.words[0].bbox
                tokens[1].text = tokens[0].text + tokens[1].text
                tokens[1].dropcap_ref = (page.number, line.id, line.words[0].id)
                tokens = tokens[1:]
            if line_end_hyphen and para_tokens and tokens:
                last = para_tokens[-1]
                second = tokens[0]
                last.text = join_hyphenated(last.text, second.text, wordlist)
                last.hyphen_second = (second.page_number, second.line_id, second.word_id)
                last.conf = min(last.conf, second.conf)
                tokens = tokens[1:]
            para_tokens.extend(tokens)
            para_lines.append((page.number, line.id))
            line_end_hyphen = (
                bool(para_tokens)
                and para_tokens[-1].text.endswith("-")
                and len(word_core(para_tokens[-1].text)) > 0
            )
            last_body = (line, metrics)
        initial_box = None
        initial = None
        initial_ref = None

    end_paragraph()
    return section


def count_section_style_spans(
    project: Project,
    meta: SectionMeta,
    *,
    body_h: float,
    margins: tuple[float, float],
    excluded_pages: set[int] | frozenset[int],
    chapter_start_ids: set[str] | frozenset[str],
    page_by_num: dict[int, Page] | None = None,
) -> tuple[int, int]:
    """Count (pending, auto_approved) contiguous style spans in a section exactly as
    visited by ``TextEditorView`` navigation, without allocating ``EditableToken`` objects."""
    if page_by_num is not None:
        pages = [p for num in meta.page_numbers if (p := page_by_num.get(num)) is not None]
    else:
        pages = [p for num in meta.page_numbers if (p := project.page_by_number(num)) is not None]
    if not pages:
        return 0, 0

    normal = Style.NORMAL
    pending_st = StyleStatus.PENDING
    approved_st = StyleStatus.APPROVED

    # Fast check: identify pages that actually contain at least one pending/auto BODY word
    page_has_styled: list[bool] = []
    any_styled = False
    for page in pages:
        found = False
        if page.number not in excluded_pages:
            for line in page.lines:
                if line.role is not LineRole.BODY or not line.words:
                    continue
                for w in line.words:
                    if w.style is not normal and (
                        w.style_status is pending_st or (w.style_auto and w.style_status is approved_st)
                    ):
                        found = True
                        break
                if found:
                    break
        page_has_styled.append(found)
        if found:
            any_styled = True
    if not any_styled:
        return 0, 0

    pending_count = 0
    auto_count = 0
    prev_pending: Style | None = None
    prev_auto: Style | None = None
    has_para_tokens = False
    line_end_hyphen = False
    initial_present = False
    initial_box: BBox | None = None
    last_body: tuple[Line, object] | None = None
    last_page: Page | None = None

    active = meta.start_line_id == ""
    done = False
    possible_breaks: set[tuple[int, str]] | None = None

    def end_paragraph() -> None:
        nonlocal prev_pending, prev_auto, has_para_tokens, line_end_hyphen
        prev_pending = None
        prev_auto = None
        has_para_tokens = False
        line_end_hyphen = False

    for p_idx, page in enumerate(pages):
        if done:
            break
        # Fast-skip pages with no styled words when no active styled run can cross into them
        if active and not page_has_styled[p_idx] and prev_pending is None and prev_auto is None:
            stopped = False
            last_body_word = ""
            for line in page.lines:
                if not line.words or line.role in _SKIPPED_ROLES:
                    continue
                if line.role is LineRole.CHAPTER_TITLE or line.id in chapter_start_ids:
                    stopped = True
                    break
                if line.role is LineRole.BODY:
                    last_body_word = line.words[-1].text
            if stopped:
                break
            if not (p_idx + 1 < len(pages) and page_has_styled[p_idx + 1] and last_body_word.endswith("-")):
                end_paragraph()
                last_body = None
                last_page = page
                continue

        metrics = _page_metrics(page, body_h, margins)
        gaps = scene_gaps(page, metrics)
        in_title = False
        is_excluded = page.number in excluded_pages

        for line in page.lines:
            if not line.words or line.role in _SKIPPED_ROLES:
                continue
            if line.role is LineRole.CHAPTER_TITLE:
                if not active:
                    if line.id == meta.start_line_id:
                        active = True
                        in_title = True
                    continue
                if in_title:
                    continue
                done = True
                break
            in_title = False
            if line.id in chapter_start_ids:
                if not active:
                    if line.id == meta.start_line_id:
                        active = True
                    else:
                        continue
                else:
                    done = True
                    break
            if not active:
                continue

            if line.role is LineRole.SCENE_BREAK:
                end_paragraph()
                last_body = None
                continue
            if line.role is LineRole.DROPCAP:
                end_paragraph()
                initial_present = True
                initial_box = line.bbox
                last_body = None
                continue

            is_gap = line.scene_break is SceneBreak.FORCED_ON or (
                line.scene_break is SceneBreak.AUTO and line.id in gaps
            )
            if is_gap:
                end_paragraph()
                last_body = None
            elif (
                (prev_pending is not None or prev_auto is not None)
                and last_page is not None
                and last_page is not page
            ):
                if possible_breaks is None:
                    possible_breaks = possible_page_boundary_scene_breaks(
                        pages, body_h, margins, set(chapter_start_ids)
                    )
                if (page.number, line.id) in possible_breaks:
                    end_paragraph()

            box = initial_box
            beside = box is not None and box.y0 <= (line.bbox.y0 + line.bbox.y1) / 2 <= box.y1 and not initial_present
            if box is not None and not beside and not initial_present and line.bbox.y0 > box.y1:
                initial_box = None

            if line.para_start is ParaStart.FORCED_ON:
                new_para = True
            elif line.para_start is ParaStart.FORCED_OFF:
                new_para = False
            elif initial_present:
                new_para = True
            else:
                new_para = _auto_para_start(line, last_body, metrics, beside)  # type: ignore[arg-type]

            if new_para:
                end_paragraph()

            words = line.words
            start_i = 0
            if initial_present:
                initial_present = False
            elif (
                len(words) > 1
                and _single_initial(words[0], metrics.body_height)
                and _at_left_margin(words[0].bbox, metrics)
            ):
                initial_box = words[0].bbox
                start_i = 1

            # Hyphenated first word on continuation line is absorbed into previous token
            if line_end_hyphen and has_para_tokens and start_i < len(words):
                start_i += 1

            for wi in range(start_i, len(words)):
                w = words[wi]
                has_para_tokens = True
                if is_excluded or w.style is normal:
                    prev_pending = None
                    prev_auto = None
                    continue
                st = w.style
                status = w.style_status
                if status is pending_st:
                    if st is not prev_pending:
                        pending_count += 1
                        prev_pending = st
                    prev_auto = None
                elif w.style_auto and status is approved_st:
                    if st is not prev_auto:
                        auto_count += 1
                        prev_auto = st
                    prev_pending = None
                else:
                    prev_pending = None
                    prev_auto = None

            last_text = words[-1].text
            line_end_hyphen = has_para_tokens and last_text.endswith("-") and len(word_core(last_text)) > 0
            last_body = (line, metrics)

        initial_box = None
        initial_present = False
        last_page = page

    return pending_count, auto_count


def build_editable_sections(
    project: Project,
    wordlist: WordList,
    numbers: Iterable[int] | None = None,
) -> list[EditableSection]:
    """Mirror ``text_flow.build_document`` while preserving source ``(page, line, word)``
    references for every rendered token."""
    pages = _selected(project, numbers)
    skip_front = not project.settings.include_front_matter and bool(project.chapters)
    body_h = body_height(pages)
    chapters_by_id: dict[str, tuple[int, Chapter]] = {
        ch.start_line_id: (idx, ch) for idx, ch in enumerate(project.chapters)
    }
    margins = book_margins(pages, body_h)

    sections: list[EditableSection] = []
    current_section: EditableSection | None = None
    para_tokens: list[EditableToken] = []
    para_lines: list[LineRef] = []
    line_end_hyphen = False
    initial: str | None = None
    initial_ref: WordRef | None = None
    initial_box: BBox | None = None
    last_body: tuple[Line, object] | None = None

    def ensure_section() -> EditableSection:
        nonlocal current_section
        if current_section is None:
            current_section = EditableSection(
                chapter_index=None,
                title="Başlangıç",
                level=1,
                start_line_id="",
            )
            sections.append(current_section)
        return current_section

    def end_paragraph() -> None:
        nonlocal para_tokens, para_lines, line_end_hyphen
        if para_tokens:
            ensure_section().paragraphs.append(
                EditableParagraph(kind="paragraph", tokens=para_tokens, line_refs=para_lines)
            )
        para_tokens = []
        para_lines = []
        line_end_hyphen = False

    def start_section(line: Line) -> None:
        nonlocal current_section, last_body
        end_paragraph()
        ch_entry = chapters_by_id.get(line.id)
        if ch_entry is not None:
            ch_idx, ch = ch_entry
            title = ch.title
            level = ch.level
        else:
            ch_idx = None
            title = line.plain_text().strip()
            level = 1
        current_section = EditableSection(
            chapter_index=ch_idx,
            title=title,
            level=level,
            start_line_id=line.id,
        )
        sections.append(current_section)
        last_body = None

    def start_body_section(ch_idx: int, ch: Chapter) -> None:
        nonlocal current_section, last_body
        end_paragraph()
        current_section = EditableSection(
            chapter_index=ch_idx,
            title=ch.title,
            level=ch.level,
            start_line_id=ch.start_line_id,
        )
        sections.append(current_section)
        last_body = None

    def scene_break(symbol: bool, page_number: int, line_id: str) -> None:
        nonlocal last_body
        end_paragraph()
        paras = ensure_section().paragraphs
        if symbol:
            paras.append(EditableParagraph(kind="scene", tokens=[], line_refs=[(page_number, line_id)]))
        elif paras and paras[-1].kind == "paragraph":
            paras.append(EditableParagraph(kind="gap", tokens=[], line_refs=[(page_number, line_id)]))
        last_body = None

    def possible_scene_break(page_number: int, line_id: str) -> None:
        end_paragraph()
        paras = ensure_section().paragraphs
        if paras and paras[-1].kind == "paragraph":
            paras.append(EditableParagraph(kind="possible_gap", tokens=[], line_refs=[(page_number, line_id)]))

    possible_breaks = possible_page_boundary_scene_breaks(pages, body_h, margins, set(chapters_by_id))

    for page in pages:
        metrics = _page_metrics(page, body_h, margins)
        gaps = scene_gaps(page, metrics)
        in_title = False
        for line in page.lines:
            if not line.words or line.role in _SKIPPED_ROLES:
                continue
            if skip_front and current_section is None and line.role is not LineRole.CHAPTER_TITLE and line.id not in chapters_by_id:
                continue
            if line.role is LineRole.CHAPTER_TITLE:
                if in_title:
                    assert current_section is not None
                    if current_section.start_line_id not in chapters_by_id:
                        extra = line.plain_text().strip()
                        current_section.title = (
                            f"{current_section.title} — {extra}" if current_section.title else extra
                        )
                else:
                    start_section(line)
                    in_title = True
                continue
            in_title = False
            if line.id in chapters_by_id:
                ch_idx, ch = chapters_by_id[line.id]
                start_body_section(ch_idx, ch)
            if line.role is LineRole.SCENE_BREAK:
                scene_break(True, page.number, line.id)
                continue
            if line.role is LineRole.DROPCAP:
                end_paragraph()
                initial = "".join(w.text for w in line.words)
                initial_ref = (page.number, line.id, line.words[0].id)
                initial_box = line.bbox
                last_body = None
                continue
            is_gap = line.scene_break is SceneBreak.FORCED_ON or (
                line.scene_break is SceneBreak.AUTO and line.id in gaps
            )
            if is_gap:
                scene_break(False, page.number, line.id)
            elif (page.number, line.id) in possible_breaks:
                possible_scene_break(page.number, line.id)
            box = initial_box
            beside = box is not None and box.y0 <= (line.bbox.y0 + line.bbox.y1) / 2 <= box.y1 and initial is None
            if box is not None and not beside and initial is None and line.bbox.y0 > box.y1:
                initial_box = None
            if line.para_start is ParaStart.FORCED_ON:
                new_para = True
            elif line.para_start is ParaStart.FORCED_OFF:
                new_para = False
            elif initial is not None:
                new_para = True
            else:
                new_para = _auto_para_start(line, last_body, metrics, beside)  # type: ignore[arg-type]

            if new_para:
                end_paragraph()

            tokens = [
                EditableToken(
                    text=w.text,
                    style=_effective_style(w),
                    page_number=page.number,
                    line_id=line.id,
                    word_id=w.id,
                    conf=w.conf,
                    source=w.source,
                    pending_style=_pending_style(w),
                    auto_approved=_is_auto_approved(w),
                )
                for w in line.words
            ]
            if initial is not None and tokens:
                tokens[0].text = initial + tokens[0].text
                tokens[0].dropcap_ref = initial_ref
                initial = None
                initial_ref = None
            if (
                len(tokens) > 1
                and _single_initial(line.words[0], metrics.body_height)
                and _at_left_margin(line.words[0].bbox, metrics)
            ):
                initial_box = line.words[0].bbox
                tokens[1].text = tokens[0].text + tokens[1].text
                tokens[1].dropcap_ref = (page.number, line.id, line.words[0].id)
                tokens = tokens[1:]
            if line_end_hyphen and para_tokens and tokens:
                last = para_tokens[-1]
                second = tokens[0]
                last.text = join_hyphenated(last.text, second.text, wordlist)
                last.hyphen_second = (second.page_number, second.line_id, second.word_id)
                last.conf = min(last.conf, second.conf)
                tokens = tokens[1:]
            para_tokens.extend(tokens)
            para_lines.append((page.number, line.id))
            line_end_hyphen = (
                bool(para_tokens)
                and para_tokens[-1].text.endswith("-")
                and len(word_core(para_tokens[-1].text)) > 0
            )
            last_body = (line, metrics)
        initial_box = None
        initial = None
        initial_ref = None

    end_paragraph()
    return sections


def diff_paragraph_tokens(
    project: Project,
    paragraph: EditableParagraph,
    new_words: list[tuple[str, Style]],
) -> ParagraphSyncResult:
    """Apply word-level diff from edited ``(text, style)`` pairs back onto the
    underlying ``Word`` tokens of ``paragraph``.

    Unchanged words keep their ``id`` and ``bbox``; edited/inserted words become
    ``Source.MANUAL``; deleted words are removed from their lines.
    """
    normalized: list[tuple[str, Style]] = []
    for raw_text, style in new_words:
        cleaned = nfc(raw_text.strip())
        if cleaned:
            normalized.append((cleaned, style))

    old_tokens = paragraph.tokens
    if [(t.text, t.style) for t in old_tokens] == normalized:
        return ParagraphSyncResult(changed=False)

    old_texts = [t.text for t in old_tokens]
    new_texts = [text for text, _ in normalized]
    matcher = difflib.SequenceMatcher(a=old_texts, b=new_texts, autojunk=False)

    affected: set[int] = set()
    corrections: list[WordEditRecord] = []
    changed = False

    def _update_existing(tok: EditableToken, new_text: str, new_style: Style, text_changed: bool) -> None:
        nonlocal changed
        found = _find_word(project, (tok.page_number, tok.line_id, tok.word_id))
        if found is None:
            return
        page, _line, _wi, word = found
        if text_changed:
            old_visible = tok.text
            word.text = new_text
            word.source = Source.MANUAL
            word.conf = 100.0
            _apply_style(word, new_style)
            affected.add(page.number)
            changed = True
            if tok.hyphen_second is not None:
                affected.update(_remove_word_ref(project, tok.hyphen_second))
            if tok.dropcap_ref is not None:
                affected.update(_remove_word_ref(project, tok.dropcap_ref))
            if old_visible != new_text:
                corrections.append(WordEditRecord(old_visible, new_text, page.number, word.id))
        else:
            if _apply_style(word, new_style):
                affected.add(page.number)
                changed = True
            if tok.hyphen_second is not None:
                sec = _find_word(project, tok.hyphen_second)
                if sec is not None and _apply_style(sec[3], new_style):
                    affected.add(sec[0].number)
                    changed = True

    def _delete_token(tok: EditableToken) -> None:
        nonlocal changed
        removed = _remove_word_ref(project, (tok.page_number, tok.line_id, tok.word_id))
        if removed:
            affected.update(removed)
            changed = True
        if tok.hyphen_second is not None:
            affected.update(_remove_word_ref(project, tok.hyphen_second))
        if tok.dropcap_ref is not None:
            affected.update(_remove_word_ref(project, tok.dropcap_ref))

    def _insert_after_anchor(anchor_ref: WordRef | None, before_ref: WordRef | None, items: list[tuple[str, Style]]) -> None:
        nonlocal changed
        if not items:
            return
        target_page: int | None = None
        target_line_id: str | None = None
        insert_pos = 0

        if anchor_ref is not None:
            found = _find_word(project, anchor_ref)
            if found is not None:
                target_page = found[0].number
                target_line_id = found[1].id
                insert_pos = found[2] + 1
        if target_page is None and before_ref is not None:
            found = _find_word(project, before_ref)
            if found is not None:
                target_page = found[0].number
                target_line_id = found[1].id
                insert_pos = found[2]
        if target_page is None and paragraph.line_refs:
            target_page, target_line_id = paragraph.line_refs[0]
            insert_pos = 0
        if target_page is None or target_line_id is None:
            return

        for offset, (txt, sty) in enumerate(items):
            _w, pages = _insert_word(project, target_page, target_line_id, insert_pos + offset, txt, sty)
            if pages:
                affected.update(pages)
                changed = True

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for oi, ni in zip(range(i1, i2), range(j1, j2)):
                _update_existing(old_tokens[oi], normalized[ni][0], normalized[ni][1], text_changed=False)
        elif tag == "replace":
            old_slice = old_tokens[i1:i2]
            new_slice = normalized[j1:j2]
            common = min(len(old_slice), len(new_slice))
            for idx in range(common):
                _update_existing(old_slice[idx], new_slice[idx][0], new_slice[idx][1], text_changed=True)
            if len(new_slice) > common:
                last_tok = old_slice[common - 1]
                _insert_after_anchor(
                    (last_tok.page_number, last_tok.line_id, last_tok.word_id),
                    None,
                    new_slice[common:],
                )
            elif len(old_slice) > common:
                for extra_tok in old_slice[common:]:
                    _delete_token(extra_tok)
        elif tag == "insert":
            anchor: WordRef | None = None
            before: WordRef | None = None
            if i1 > 0:
                prev = old_tokens[i1 - 1]
                anchor = prev.hyphen_second or (prev.page_number, prev.line_id, prev.word_id)
            elif i1 < len(old_tokens):
                nxt = old_tokens[i1]
                before = (nxt.page_number, nxt.line_id, nxt.word_id)
            _insert_after_anchor(anchor, before, normalized[j1:j2])
        elif tag == "delete":
            for oi in range(i1, i2):
                _delete_token(old_tokens[oi])

    return ParagraphSyncResult(changed=changed, affected_pages=affected, corrections=corrections)


def _split_paragraph_core(
    project: Project,
    paragraph: EditableParagraph,
    token_index: int,
) -> tuple[set[int], tuple[int, str, str] | None]:
    """Core implementation for paragraph splitting.

    Returns ``(affected_pages, line_split_info)`` where ``line_split_info`` is
    ``(page_number, old_line_id, new_line_id)`` when a mid-line split created a
    new ``Line``, or ``None`` for a line-start split.
    """
    if token_index <= 0 or token_index >= len(paragraph.tokens):
        return set(), None
    tok = paragraph.tokens[token_index]
    found = _find_word(project, (tok.page_number, tok.line_id, tok.word_id))
    if found is None:
        return set(), None
    page, line, wi, _word = found
    if wi == 0:
        if line.para_start is ParaStart.FORCED_ON:
            return set(), None
        line.para_start = ParaStart.FORCED_ON
        return {page.number}, None

    line_idx_pair = _find_line(page, line.id)
    if line_idx_pair is None:
        return set(), None
    line_idx, _ = line_idx_pair
    left_words = line.words[:wi]
    right_words = line.words[wi:]
    line.words = left_words
    line.refresh_bbox()
    new_line = Line.from_words(
        right_words,
        height=line.height,
        para_start=ParaStart.FORCED_ON,
        role=LineRole.BODY,
        id=_next_manual_line_id(page),
    )
    page.lines.insert(line_idx + 1, new_line)
    return {page.number}, (page.number, line.id, new_line.id)


def split_paragraph_at(project: Project, paragraph: EditableParagraph, token_index: int) -> set[int]:
    """Split a paragraph at ``token_index`` (Enter key).

    If the split lands on the first word of a line, sets ``line.para_start = FORCED_ON``.
    If it lands mid-line, splits the ``Line`` into two lines while preserving all
    ``Word.id`` and ``Word.bbox`` values.
    """
    affected, _ = _split_paragraph_core(project, paragraph, token_index)
    return affected


def _ordered_line_refs(tokens: list[EditableToken]) -> list[LineRef]:
    refs: list[LineRef] = []
    seen: set[LineRef] = set()
    for tok in tokens:
        ref = (tok.page_number, tok.line_id)
        if ref not in seen:
            seen.add(ref)
            refs.append(ref)
        if tok.hyphen_second is not None:
            href = (tok.hyphen_second[0], tok.hyphen_second[1])
            if href not in seen:
                seen.add(href)
                refs.append(href)
    return refs


def split_editable_paragraph(
    project: Project,
    paragraph: EditableParagraph,
    token_index: int,
) -> tuple[EditableParagraph, EditableParagraph, set[int]] | None:
    """Split ``paragraph`` at ``token_index`` and return the two updated
    ``EditableParagraph`` objects without rebuilding the chapter."""
    affected, split_info = _split_paragraph_core(project, paragraph, token_index)
    if not affected:
        return None
    left_tokens = list(paragraph.tokens[:token_index])
    right_tokens: list[EditableToken] = []
    for tok in paragraph.tokens[token_index:]:
        if split_info is not None and tok.page_number == split_info[0] and tok.line_id == split_info[1]:
            new_href = tok.hyphen_second
            if new_href is not None and new_href[0] == split_info[0] and new_href[1] == split_info[1]:
                new_href = (new_href[0], split_info[2], new_href[2])
            right_tokens.append(
                EditableToken(
                    text=tok.text,
                    style=tok.style,
                    page_number=tok.page_number,
                    line_id=split_info[2],
                    word_id=tok.word_id,
                    conf=tok.conf,
                    source=tok.source,
                    hyphen_second=new_href,
                    dropcap_ref=tok.dropcap_ref,
                    pending_style=tok.pending_style,
                    auto_approved=tok.auto_approved,
                )
            )
        else:
            right_tokens.append(tok)
    left_para = EditableParagraph(
        kind="paragraph",
        tokens=left_tokens,
        line_refs=_ordered_line_refs(left_tokens),
    )
    right_para = EditableParagraph(
        kind="paragraph",
        tokens=right_tokens,
        line_refs=_ordered_line_refs(right_tokens),
    )
    return left_para, right_para, affected


def merge_paragraph_with_previous(project: Project, paragraph: EditableParagraph) -> set[int]:
    """Merge ``paragraph`` with the preceding paragraph (Backspace at paragraph start)
    by setting its first line's ``para_start = FORCED_OFF``."""
    target_ref: LineRef | None = None
    if paragraph.tokens:
        first = paragraph.tokens[0]
        target_ref = (first.page_number, first.line_id)
    elif paragraph.line_refs:
        target_ref = paragraph.line_refs[0]
    if target_ref is None:
        return set()
    page = project.page_by_number(target_ref[0])
    if page is None:
        return set()
    found_line = _find_line(page, target_ref[1])
    if found_line is None:
        return set()
    _li, line = found_line
    if line.para_start is ParaStart.FORCED_OFF:
        return set()
    line.para_start = ParaStart.FORCED_OFF
    return {page.number}


def merge_editable_paragraphs(
    project: Project,
    prev_paragraph: EditableParagraph,
    paragraph: EditableParagraph,
    wordlist: WordList,
) -> tuple[EditableParagraph, set[int]] | None:
    """Merge ``paragraph`` into ``prev_paragraph`` and return the combined
    ``EditableParagraph`` without rebuilding the chapter."""
    affected = merge_paragraph_with_previous(project, paragraph)
    if not affected:
        return None
    merged_tokens = list(prev_paragraph.tokens)
    right_tokens = list(paragraph.tokens)
    if (
        merged_tokens
        and right_tokens
        and merged_tokens[-1].text.endswith("-")
        and len(word_core(merged_tokens[-1].text)) > 0
    ):
        last = merged_tokens[-1]
        second = right_tokens[0]
        merged_tokens[-1] = EditableToken(
            text=join_hyphenated(last.text, second.text, wordlist),
            style=last.style,
            page_number=last.page_number,
            line_id=last.line_id,
            word_id=last.word_id,
            conf=min(last.conf, second.conf),
            source=last.source,
            hyphen_second=(second.page_number, second.line_id, second.word_id),
            dropcap_ref=last.dropcap_ref,
            pending_style=last.pending_style,
            auto_approved=last.auto_approved or second.auto_approved,
        )
        merged_tokens.extend(right_tokens[1:])
    else:
        merged_tokens.extend(right_tokens)
    merged_refs = _ordered_line_refs(merged_tokens)
    return EditableParagraph(kind="paragraph", tokens=merged_tokens, line_refs=merged_refs), affected


def rebuild_paragraph_tokens(
    project: Project,
    paragraph: EditableParagraph,
    wordlist: WordList,
) -> EditableParagraph:
    """Refresh ``paragraph.tokens`` from its underlying ``line_refs`` after a
    local ``diff_paragraph_tokens`` mutation without rebuilding the chapter."""
    if paragraph.kind != "paragraph" or not paragraph.line_refs:
        return paragraph

    dropcap_ref = paragraph.tokens[0].dropcap_ref if paragraph.tokens else None
    dropcap_prefix: str | None = None
    if dropcap_ref is not None:
        found_dc = _find_word(project, dropcap_ref)
        if found_dc is not None:
            dropcap_prefix = found_dc[3].text
        else:
            dropcap_ref = None

    para_tokens: list[EditableToken] = []
    para_lines: list[LineRef] = []
    line_end_hyphen = False

    for page_num, line_id in paragraph.line_refs:
        page = project.page_by_number(page_num)
        if page is None:
            continue
        found_line = _find_line(page, line_id)
        if found_line is None:
            continue
        _li, line = found_line
        if not line.words:
            continue
        tokens = [
            EditableToken(
                text=w.text,
                style=_effective_style(w),
                page_number=page.number,
                line_id=line.id,
                word_id=w.id,
                conf=w.conf,
                source=w.source,
                pending_style=_pending_style(w),
                auto_approved=_is_auto_approved(w),
            )
            for w in line.words
            if dropcap_ref is None or (page.number, line.id, w.id) != dropcap_ref
        ]
        if not tokens:
            continue
        if dropcap_prefix is not None and not para_tokens:
            tokens[0].text = dropcap_prefix + tokens[0].text
            tokens[0].dropcap_ref = dropcap_ref
            dropcap_prefix = None
        if line_end_hyphen and para_tokens and tokens:
            last = para_tokens[-1]
            second = tokens[0]
            last.text = join_hyphenated(last.text, second.text, wordlist)
            last.hyphen_second = (second.page_number, second.line_id, second.word_id)
            last.conf = min(last.conf, second.conf)
            tokens = tokens[1:]
        para_tokens.extend(tokens)
        para_lines.append((page.number, line.id))
        line_end_hyphen = (
            bool(para_tokens)
            and para_tokens[-1].text.endswith("-")
            and len(word_core(para_tokens[-1].text)) > 0
        )

    return EditableParagraph(kind="paragraph", tokens=para_tokens, line_refs=para_lines)


def _chapter_sort_key(chapter: Chapter) -> tuple[int, str]:
    lid = chapter.start_line_id
    if lid.startswith("p") and "-" in lid:
        try:
            return int(lid[1:].split("-", 1)[0]), lid
        except ValueError:
            pass
    return 0, lid


def make_line_chapter_title(
    project: Project,
    page_number: int,
    line_id: str,
    title: str | None = None,
) -> tuple[Chapter | None, set[int]]:
    """Promote ``(page_number, line_id)`` to ``LineRole.CHAPTER_TITLE``, mark its page
    ``REVIEWED`` so automatic analysis preserves the choice, and insert a ``Chapter``
    entry if one is not already present for that line."""
    page = project.page_by_number(page_number)
    if page is None:
        return None, set()
    found_line = _find_line(page, line_id)
    if found_line is None:
        return None, set()
    _li, line = found_line
    line.role = LineRole.CHAPTER_TITLE
    page.status = PageStatus.REVIEWED

    chapter_title = nfc((title if title is not None else line.plain_text()).strip()) or "Bölüm"
    for existing in project.chapters:
        if existing.start_line_id == line.id:
            existing.title = chapter_title
            return existing, {page.number}

    level = 2 if any(c.level == 1 for c in project.chapters) else 1
    new_chapter = Chapter(title=chapter_title, start_line_id=line.id, level=level)
    key = _chapter_sort_key(new_chapter)
    idx = 0
    for existing in project.chapters:
        if _chapter_sort_key(existing) <= key:
            idx += 1
        else:
            break
    project.chapters.insert(idx, new_chapter)
    return new_chapter, {page.number}
