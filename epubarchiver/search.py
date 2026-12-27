"""Finding words in a book: search / replace and the suspicious-word list."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from .models import LineRole, PageStatus, Project, Word
from .names import SafeWordFilter
from .ocr.postprocess import TermDictionary
from .turkish import WordList, count_word_stems, missing_initial_candidates, nfc, select_missing_initial, tr_casefold
from .undo_commands import WordChange

NOT_READ = (LineRole.HEADER, LineRole.FOOTER, LineRole.PAGE_NUMBER, LineRole.ORNAMENT)


@dataclass(frozen=True)
class WordMatch:
    page_number: int
    line_index: int
    word_index: int
    word: Word

    @property
    def position(self) -> tuple[int, int, int]:
        return (self.page_number, self.line_index, self.word_index)


def _is_word_char(ch: str) -> bool:
    return ch.isalnum() or ch == "_"


def _fold_with_map(text: str) -> tuple[str, list[int]]:
    """Return ``(tr_casefold(text), char_map)`` mapping each folded index back to ``text``."""
    pieces: list[str] = []
    index_map: list[int] = []
    for idx, ch in enumerate(text):
        folded = tr_casefold(ch)
        pieces.append(folded)
        index_map.extend([idx] * len(folded))
    return "".join(pieces), index_map


def find_spans_in_text(
    text: str,
    query: str,
    *,
    case_sensitive: bool = False,
    whole_word: bool = False,
) -> list[tuple[int, int]]:
    """Find all non-overlapping match spans ``(start, end)`` in ``nfc(text)``."""
    src = nfc(text)
    needle = nfc(query)
    if not needle:
        return []
    if case_sensitive:
        haystack = src
        target = needle
        index_map: list[int] | None = None
    else:
        target = tr_casefold(needle)
        if not target or target not in tr_casefold(src):
            return []
        haystack, index_map = _fold_with_map(src)
    spans: list[tuple[int, int]] = []
    pos = 0
    step = len(target)
    while True:
        found = haystack.find(target, pos)
        if found < 0:
            break
        f_end = found + step
        if index_map is not None:
            orig_start = index_map[found]
            orig_end = index_map[f_end - 1] + 1
        else:
            orig_start = found
            orig_end = f_end
        if whole_word:
            left_bad = orig_start > 0 and _is_word_char(src[orig_start - 1]) and _is_word_char(src[orig_start])
            right_bad = orig_end < len(src) and _is_word_char(src[orig_end - 1]) and _is_word_char(src[orig_end])
            if left_bad or right_bad:
                pos = found + 1
                continue
        spans.append((orig_start, orig_end))
        pos = f_end
    return spans


def word_matches(
    text: str,
    query: str,
    *,
    case_sensitive: bool = False,
    whole_word: bool = False,
) -> bool:
    return bool(find_spans_in_text(text, query, case_sensitive=case_sensitive, whole_word=whole_word))


def replace_in_text(
    text: str,
    query: str,
    replacement: str,
    *,
    case_sensitive: bool = False,
    whole_word: bool = False,
) -> tuple[str, int]:
    """Replace all non-overlapping matches of ``query`` in ``text``."""
    src = nfc(text)
    spans = find_spans_in_text(src, query, case_sensitive=case_sensitive, whole_word=whole_word)
    if not spans:
        return src, 0
    rep = nfc(replacement)
    parts: list[str] = []
    cursor = 0
    for start, end in spans:
        parts.append(src[cursor:start])
        parts.append(rep)
        cursor = end
    parts.append(src[cursor:])
    return nfc("".join(parts)), len(spans)


def find_word_matches(
    project: Project,
    query: str,
    *,
    case_sensitive: bool = False,
    whole_word: bool = False,
) -> list[WordMatch]:
    """Return matching words across all processed pages in reading order."""
    if not query:
        return []
    matches: list[WordMatch] = []
    for page in sorted(project.pages, key=lambda p: p.number):
        if page.status is PageStatus.NEW:
            continue
        for li, line in enumerate(page.lines):
            for wi, word in enumerate(line.words):
                if word_matches(word.text, query, case_sensitive=case_sensitive, whole_word=whole_word):
                    matches.append(WordMatch(page.number, li, wi, word))
    return matches


def collect_replacements(
    project: Project,
    query: str,
    replacement: str,
    *,
    case_sensitive: bool = False,
    whole_word: bool = False,
) -> list[WordChange]:
    """Build ``WordChange`` entries for every word whose text changes on replace-all."""
    changes: list[WordChange] = []
    for match in find_word_matches(project, query, case_sensitive=case_sensitive, whole_word=whole_word):
        new_text, count = replace_in_text(
            match.word.text,
            query,
            replacement,
            case_sensitive=case_sensitive,
            whole_word=whole_word,
        )
        if count and new_text.strip() and new_text != match.word.text:
            changes.append(
                WordChange(
                    page_number=match.page_number,
                    word_id=match.word.id,
                    old_text=match.word.text,
                    old_source=match.word.source,
                    new_text=new_text,
                )
            )
    return changes


def word_position(project: Project, page_number: int, word_id: str) -> tuple[int, int, int] | None:
    page = project.page_by_number(page_number)
    if page is None:
        return None
    for li, line in enumerate(page.lines):
        for wi, word in enumerate(line.words):
            if word.id == word_id:
                return (page_number, li, wi)
    return None


def pick_match_index(
    project: Project,
    matches: Sequence[WordMatch],
    step: int,
    *,
    page_number: int | None,
    word_id: str | None,
    anchor_pos: tuple[int, int, int] | None = None,
) -> int:
    """Index of the match to show next, seen from the current page and selected word."""
    if anchor_pos is None and word_id is not None:
        for idx, match in enumerate(matches):
            if match.word.id == word_id:
                return (idx + step) % len(matches)
    pos = anchor_pos
    if pos is None and word_id is not None and page_number is not None:
        pos = word_position(project, page_number, word_id)
    if pos is not None:
        if step >= 0:
            for idx, match in enumerate(matches):
                if match.position > pos:
                    return idx
            return 0
        for idx in range(len(matches) - 1, -1, -1):
            if matches[idx].position < pos:
                return idx
        return len(matches) - 1
    cur = page_number or 0
    if step >= 0:
        for idx, match in enumerate(matches):
            if match.page_number >= cur:
                return idx
        return 0
    for idx in range(len(matches) - 1, -1, -1):
        if matches[idx].page_number <= cur:
            return idx
    return len(matches) - 1


def suspicious_words(project: Project, safe_words: SafeWordFilter, threshold: float) -> list[WordMatch]:
    items: list[WordMatch] = []
    for page in sorted(project.pages, key=lambda p: p.number):
        if page.status is PageStatus.NEW:
            continue
        for li, line in enumerate(page.lines):
            if line.role in NOT_READ:
                continue
            for wi, word in enumerate(line.words):
                if safe_words.is_suspicious(word, threshold):
                    items.append(WordMatch(page.number, li, wi, word))
    return items


def missing_initials(
    project: Project, text: str, wordlist: WordList, terms: TermDictionary, book_counts: Counter[str] | None = None
) -> list[str]:
    """Letters that may have been lost in front of a word starting in lowercase, best first.
    ``book_counts`` is filled when it is given empty: counting a long book takes a second."""
    if not text or not text[0].islower():
        return []
    names = list(project.character_names) + list(terms.names)
    if len(found := missing_initial_candidates(text, wordlist, names)) < 2:
        return found
    book_counts = Counter() if book_counts is None else book_counts
    if not book_counts:
        book_counts.update(count_word_stems(
            w.text for p in project.pages if p.status is not PageStatus.NEW for ln in p.lines for w in ln.words
        ))
    _, candidates = select_missing_initial(
        text,
        wordlist,
        names,
        book_counts=book_counts or None,
    )
    return list(candidates)
