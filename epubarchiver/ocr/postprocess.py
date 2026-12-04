from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, replace
from itertools import combinations
from pathlib import Path

from ..models import BBox, Line, LineRole, Word
from ..turkish import (
    APOSTROPHE,
    EM_DASH,
    WordList,
    collapse_quote_pairs,
    is_dialogue_dash,
    is_upper_word,
    kindle_safe,
    match_case,
    normalize_quotes,
    split_leading_dash,
    tr_casefold,
    tr_lower,
)

CONFUSIONS: tuple[tuple[str, str], ...] = (
    ("ı", "i"), ("i", "ı"),
    ("ş", "s"), ("s", "ş"),
    ("ğ", "g"), ("g", "ğ"),
    ("ç", "c"), ("c", "ç"),
    ("ö", "o"), ("o", "ö"),
    ("ü", "u"), ("u", "ü"),
    ("rn", "m"), ("m", "rn"),
    ("0", "o"), ("1", "l"), ("1", "ı"), ("1", "i"), ("l", "ı"), ("ı", "l"), ("l", "i"),
)
log = logging.getLogger(__name__)

FIRST_LETTER_MIN_FREQ = 20_000
MAX_EDITS = 2
_ROMAN = re.compile(r"^[IVXLCDM]+$")
_CORE = re.compile(r"^(\W*)(.*?)(\W*)$", re.UNICODE)


class TermDictionary:
    def __init__(self, entries: dict[str, str] | None = None) -> None:
        self._map: dict[str, str] = {}
        for key, value in (entries or {}).items():
            clean = kindle_safe(key).strip()
            if not clean or len(clean.split()) > 1:
                log.warning("Terim sözlüğünde tek kelime olmayan anahtar yok sayıldı: %r", key)
                continue
            self._map[tr_casefold(clean)] = kindle_safe(value)

    @classmethod
    def load(cls, path: Path) -> TermDictionary:
        if not path.exists():
            return cls()
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        if not isinstance(data, dict):
            raise ValueError(f"Terim sözlüğü bir JSON nesnesi olmalı: {path}")
        return cls({str(k): str(v) for k, v in data.items()})

    def __len__(self) -> int:
        return len(self._map)

    def lookup(self, core: str) -> str | None:
        key = tr_casefold(core)
        target = self._map.get(key)
        if target is None and is_upper_word(core):
            target = self._map.get(key.replace("ı", "i"))
        if target is None:
            return None
        if is_upper_word(core) and is_upper_word(target):
            return target
        return match_case(core, target)


def _candidates(word: str) -> set[str]:
    sites: list[tuple[int, str, str]] = []
    for src, dst in CONFUSIONS:
        start = word.find(src)
        while start != -1:
            sites.append((start, src, dst))
            start = word.find(src, start + 1)
    result: set[str] = set()
    for count in range(1, MAX_EDITS + 1):
        for combo in combinations(sites, count):
            spans = sorted(combo)
            if any(a[0] + len(a[1]) > b[0] for a, b in zip(spans, spans[1:])):
                continue
            out, cursor = [], 0
            for pos, src, dst in spans:
                out.append(word[cursor:pos])
                out.append(dst)
                cursor = pos + len(src)
            out.append(word[cursor:])
            result.add("".join(out))
    result.discard(word)
    return result


def correct_confusions(core: str, wordlist: WordList) -> str:
    """Fix Turkish OCR look-alikes inside a bare word, validated by the word list.

    A candidate replaces the original only if the original is not in the list and the
    candidate is (the most frequent one wins). Roman numerals are never touched. A word
    starting with a capital I/l keeps its first letter unless the candidate is a very
    common word: names such as "Isparta" or "Ian" are absent from the list, while the
    subtitle-derived list holds their dotted or l-forms.
    """
    if len(core) < 2 or core.isdigit() or not any(c.isalpha() for c in core) or _ROMAN.match(core):
        return core
    lowered = tr_lower(core)
    if wordlist.frequency(lowered) > 0:
        return core
    bases = {lowered}
    if is_upper_word(core):
        bases.add(lowered.replace("ı", "i"))
    guard_first = core[0] in "IİlL1"
    best, best_freq = None, 0
    for base in bases:
        for candidate in _candidates(base) | ({base} - {lowered}):
            freq = wordlist.frequency(candidate)
            if guard_first and candidate[:1] != lowered[:1] and freq < FIRST_LETTER_MIN_FREQ:
                continue
            if freq > best_freq:
                best, best_freq = candidate, freq
    if best is None:
        return core
    return match_case(core, best)


@dataclass
class PostProcessor:
    wordlist: WordList
    terms: TermDictionary

    def process_word_text(self, text: str, allow_confusion: bool = True) -> str:
        match = _CORE.match(text)
        if not match:
            return text
        lead, core, trail = match.groups()
        if not core:
            return text
        replacement = self.terms.lookup(core)
        if replacement is not None:
            return lead + replacement + trail
        stem, sep, suffix = core.partition(APOSTROPHE)
        if sep and stem:
            stem_replacement = self.terms.lookup(stem)
            if stem_replacement is not None:
                return lead + stem_replacement + sep + suffix + trail
        if allow_confusion:
            core = correct_confusions(core, self.wordlist)
        return lead + core + trail

    def process_lines(self, lines: list[Line], correct: bool = True) -> list[Line]:
        result: list[Line] = []
        previous_hyphenated = False
        after_initial = False
        for line in lines:
            words = [replace(w, text=collapse_quote_pairs(kindle_safe(w.text)).strip()) for w in line.words]
            words = [w for w in words if w.text]
            if not words:
                continue
            if line.role is LineRole.DROPCAP:
                result.append(Line.from_words(words, height=line.height, para_start=line.para_start, role=line.role))
                after_initial = True
                continue
            words = _normalize_leading_dash(words)
            _apply_line_quotes(words)
            last = len(words) - 1
            for i, word in enumerate(words):
                skip = (i == last and word.text.endswith("-")) or (i == 0 and (previous_hyphenated or after_initial))
                word.text = self.process_word_text(word.text, allow_confusion=correct and not skip)
            previous_hyphenated = words[-1].text.endswith("-")
            after_initial = False
            new_line = Line.from_words(words, para_start=line.para_start, role=line.role)
            new_line.height = line.height
            result.append(new_line)
        return result


def _starts_utterance(text: str) -> bool:
    head = text[:1]
    return bool(head) and (head in "\"“„'‘…" or (head.isalpha() and tr_lower(head) != head))


def _normalize_leading_dash(words: list[Word]) -> list[Word]:
    """A dash opening a line is a dialogue dash only when speech follows it (a capital
    letter or a quote), so a line starting with a suffix such as "-ler" stays as it is."""
    first = words[0]
    if is_dialogue_dash(first.text):
        if len(words) > 1 and _starts_utterance(words[1].text):
            first.text = EM_DASH
        return words
    parts = split_leading_dash(first.text)
    if parts is None or not _starts_utterance(parts[1]):
        return words
    dash, rest = parts
    split_x = first.bbox.x0 + max(1, round(first.bbox.width * len(dash) / len(first.text)))
    dash_word = replace(first, text=EM_DASH, bbox=BBox(first.bbox.x0, first.bbox.y0, split_x, first.bbox.y1), id="")
    rest_word = replace(first, text=rest, bbox=BBox(split_x, first.bbox.y0, first.bbox.x1, first.bbox.y1), id="")
    return [dash_word, rest_word, *words[1:]]


def _apply_line_quotes(words: list[Word]) -> None:
    joined = " ".join(w.text for w in words)
    normalized = normalize_quotes(joined)
    cursor = 0
    for word in words:
        word.text = normalized[cursor : cursor + len(word.text)]
        cursor += len(word.text) + 1
