from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Iterable, Mapping
from pathlib import Path

_UPPER_SPECIAL = str.maketrans({"i": "İ", "ı": "I"})
_LOWER_SPECIAL = str.maketrans({"I": "ı", "İ": "i"})

TURKISH_LETTERS = "abcçdefgğhıijklmnoöprsştuüvwxyzâîûABCÇDEFGĞHIİJKLMNOÖPRSŞTUÜVWXYZÂÎÛ"

APOSTROPHE = "’"
OPEN_DQ = "“"
CLOSE_DQ = "”"
OPEN_SQ = "‘"
EM_DASH = "—"
TR_UPPER_ALPHABET = "ABCÇDEFGĞHIİJKLMNOÖPRSŞTUÜVYZ"
_CORE_WRAP = re.compile(r"^(\W*)(.*?)(\W*)$", re.UNICODE)
_APOSTROPHE_CHARS = re.compile(r"['`´‘’′]")

_DOUBLE_QUOTES = set('"„“”‟″«»')
_SINGLE_QUOTES = set("'`´‘’′")
_DIALOGUE_DASHES = ("--", "-", "–", "—", "‒", "―")

_INVISIBLE = {"­", "​", "‌", "‍", "⁠", "﻿", "‎", "‏"}
_ODD_SPACES = {" ", " ", " ", " ", " ", " ", " ", " ", " ", " ", " ", " ", " ", "　"}
_LIGATURES = {"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl", "ﬅ": "st", "ﬆ": "st"}

KINDLE_SAFE_EXTRA = set(" \n\t.,;:!?…“”‘’\"'()[]-–—/*%&#+=<>@$€₺°~0123456789\u00a0")


def tr_upper(text: str) -> str:
    return text.translate(_UPPER_SPECIAL).upper()


def tr_lower(text: str) -> str:
    return text.translate(_LOWER_SPECIAL).lower()


def tr_casefold(text: str) -> str:
    return tr_lower(text).casefold()


def tr_capitalize(text: str) -> str:
    if not text:
        return text
    return tr_upper(text[0]) + tr_lower(text[1:])


def is_upper_word(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    return bool(letters) and all(tr_upper(c) == c for c in letters) and any(tr_lower(c) != c for c in letters)


def is_capitalized(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return False
    first = letters[0]
    return tr_upper(first) == first and tr_lower(first) != first and all(tr_lower(c) == c for c in letters[1:])


def match_case(template: str, word: str) -> str:
    if is_upper_word(template) and len([c for c in template if c.isalpha()]) > 1:
        return tr_upper(word)
    if is_capitalized(template):
        return tr_capitalize(word)
    return word


def nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def kindle_safe(text: str) -> str:
    """NFC plus removal of characters that break e-reader rendering or word matching.

    Lowercase i/ı followed by a combining dot above (a frequent artefact of decomposed
    "İ" in PDF text layers after lowercasing) collapses to plain "i".
    """
    text = nfc(text)
    out: list[str] = []
    for ch in text:
        if ch in _INVISIBLE:
            continue
        if ch in _ODD_SPACES:
            out.append(" ")
            continue
        if ch in _LIGATURES:
            out.append(_LIGATURES[ch])
            continue
        if unicodedata.category(ch) == "Cc" and ch not in "\n\t":
            continue
        out.append(ch)
    result = "".join(out)
    result = result.replace("i̇", "i").replace("ı̇", "i")
    return nfc(result)


def kindle_risky_chars(text: str) -> list[str]:
    return [ch for ch in text if ch not in KINDLE_SAFE_EXTRA and ch not in TURKISH_LETTERS and not _is_latin_letter(ch)]


def _is_latin_letter(ch: str) -> bool:
    if not ch.isalpha():
        return False
    try:
        return "LATIN" in unicodedata.name(ch)
    except ValueError:
        return False


def _is_boundary(ch: str | None) -> bool:
    return ch is None or ch.isspace() or ch in "([{" + EM_DASH + "–-"


def collapse_quote_pairs(token: str) -> str:
    return token.replace("''", '"').replace("‘‘", '"').replace("’’", '"').replace(",,", "„").replace("``", '"')


def normalize_quotes(text: str) -> str:
    """Rewrite straight/ambiguous quote marks as typographic ones, one character for one.

    A double quote is opening when it is preceded by a boundary and followed by text,
    closing in the opposite case; a free-standing one alternates by parity. A single quote
    between word characters, or after one, is the Turkish apostrophe (U+2019).
    The length of the string never changes so word boundaries stay intact; run
    collapse_quote_pairs on single tokens first.
    """
    chars = list(text)
    double_seen = 0
    for i, ch in enumerate(chars):
        prev = chars[i - 1] if i > 0 else None
        nxt = chars[i + 1] if i + 1 < len(chars) else None
        if ch in _DOUBLE_QUOTES:
            before_boundary = _is_boundary(prev)
            after_boundary = nxt is None or nxt.isspace()
            if before_boundary and not after_boundary:
                chars[i] = OPEN_DQ
            elif after_boundary and not before_boundary:
                chars[i] = CLOSE_DQ
            elif not before_boundary and not after_boundary:
                chars[i] = CLOSE_DQ
            else:
                chars[i] = OPEN_DQ if double_seen % 2 == 0 else CLOSE_DQ
            double_seen += 1
        elif ch in _SINGLE_QUOTES:
            if prev is not None and prev.isalnum():
                chars[i] = APOSTROPHE
            elif _is_boundary(prev) and nxt is not None and nxt.isalnum():
                chars[i] = OPEN_SQ
            else:
                chars[i] = APOSTROPHE
    return "".join(chars)


def is_dialogue_dash(token: str) -> bool:
    return token in _DIALOGUE_DASHES


def split_leading_dash(token: str) -> tuple[str, str] | None:
    for dash in _DIALOGUE_DASHES:
        if token.startswith(dash) and len(token) > len(dash):
            nxt = token[len(dash)]
            if nxt.isalpha() or nxt in _DOUBLE_QUOTES or nxt in "‘…":
                return dash, token[len(dash):]
    return None


_WORD_CORE = re.compile(r"^[^\w]*(.*?)[^\w]*$", re.UNICODE)


def word_core(token: str) -> str:
    match = _WORD_CORE.match(token)
    return match.group(1) if match else token


class WordList:
    """Case-insensitive (Turkish casefold) word forms with corpus frequencies."""

    def __init__(self, words: Iterable[str] | dict[str, int] = ()) -> None:
        self._freq: dict[str, int] = {}
        items = words.items() if isinstance(words, dict) else ((w, 1) for w in words)
        for word, freq in items:
            key = tr_casefold(nfc(word.strip()))
            if key:
                self._freq[key] = self._freq.get(key, 0) + int(freq)

    @classmethod
    def load(cls, path: Path) -> WordList:
        freqs: dict[str, int] = {}
        with path.open("r", encoding="utf-8") as handle:
            for line in handle:
                parts = line.split()
                if not parts:
                    continue
                freq = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 1
                freqs[parts[0]] = freqs.get(parts[0], 0) + freq
        return cls(freqs)

    def __len__(self) -> int:
        return len(self._freq)

    def __contains__(self, word: str) -> bool:
        return tr_casefold(word) in self._freq

    def frequency(self, word: str) -> int:
        return self._freq.get(tr_casefold(word), 0)

    def add(self, word: str, freq: int = 1) -> None:
        key = tr_casefold(nfc(word))
        self._freq[key] = self._freq.get(key, 0) + freq

    def is_valid(self, token: str) -> bool | None:
        """True/False for a word token, None when the token carries no letters to judge.

        Suffixed proper nouns ("Ares’in") and capitalised unknown words count as valid:
        novels are full of names that no dictionary holds, and the check exists to catch
        garbage text layers, not to judge names.
        """
        core = word_core(token)
        if not any(c.isalpha() for c in core):
            return None
        if any(c.isdigit() for c in core):
            stem = re.split(r"[’']", core, maxsplit=1)[0]
            return None if stem.isdigit() else False
        if APOSTROPHE in core or "'" in core:
            stem = re.split(r"[’']", core, maxsplit=1)[0]
            return stem in self or is_capitalized(stem)
        parts = [p for p in re.split(r"[-–]", core) if p]
        if len(parts) > 1:
            return all(self.is_valid(p) is not False for p in parts)
        if core in self:
            return True
        return is_capitalized(core) and core.isalpha()

    def valid_ratio(self, tokens: Iterable[str]) -> float:
        judged = [v for v in (self.is_valid(t) for t in tokens) if v is not None]
        if not judged:
            return 0.0
        return sum(1 for v in judged if v) / len(judged)


def missing_initial_candidates(
    word_text: str,
    wordlist: WordList,
    extra_names: Iterable[str] | None = None,
) -> list[str]:
    """Return Turkish uppercase letters that turn an out-of-vocabulary lowercase-leading
    word (after stripping punctuation and apostrophe suffixes) into a known word or name."""
    match = _CORE_WRAP.match(nfc(word_text).strip())
    core = match.group(2) if match else word_text.strip()
    if not core:
        return []
    norm = _APOSTROPHE_CHARS.sub(APOSTROPHE, core)
    stem = norm.partition(APOSTROPHE)[0] if APOSTROPHE in norm else norm
    if len(stem) < 2 or not stem[0].isalpha() or stem[0] != tr_lower(stem[0]):
        return []
    if not all(c.isalpha() or c == "-" for c in stem):
        return []

    extra_set = {tr_casefold(n.strip()) for n in (extra_names or ()) if n and n.strip()}
    folded_stem = tr_casefold(stem)
    if folded_stem in wordlist or folded_stem in extra_set:
        return []

    candidates: list[str] = []
    for ch in TR_UPPER_ALPHABET:
        joined = tr_casefold(ch + stem)
        if joined in wordlist or joined in extra_set:
            candidates.append(ch)
    return candidates


def infer_missing_initial(
    word_text: str,
    wordlist: WordList,
    extra_names: Iterable[str] | None = None,
) -> str | None:
    """Return the unique missing Turkish uppercase initial if unambiguous, else ``None``."""
    cands = missing_initial_candidates(word_text, wordlist, extra_names)
    return cands[0] if len(cands) == 1 else None


def select_missing_initial(
    word_text: str,
    wordlist: WordList,
    extra_names: Iterable[str] | None = None,
    book_counts: Mapping[str, int] | None = None,
    ocr_guess: str = "",
) -> tuple[str | None, list[str]]:
    """Choose the best missing uppercase initial and return ``(chosen, remaining_candidates)``.

    Priority when multiple candidates exist:
    1. A unique candidate present in ``extra_names`` (character names / term dictionary) wins.
    2. Using ``book_counts`` (in-book frequency of full words and apostrophe stems), drop
       candidates that never occur in the book; if the top candidate occurs >= 3 times and
       at least 5x as often as the second candidate, choose it.
    3. Otherwise, if ``ocr_guess`` matches one of the remaining candidates, choose it.
    """
    cands = missing_initial_candidates(word_text, wordlist, extra_names)
    if not cands:
        return None, []
    if len(cands) == 1:
        return cands[0], cands

    match = _CORE_WRAP.match(nfc(word_text).strip())
    core = match.group(2) if match else word_text.strip()
    norm = _APOSTROPHE_CHARS.sub(APOSTROPHE, core)
    stem = norm.partition(APOSTROPHE)[0] if APOSTROPHE in norm else norm

    extra_set = {tr_casefold(n.strip()) for n in (extra_names or ()) if n and n.strip()}
    name_hits = [ch for ch in cands if tr_casefold(ch + stem) in extra_set]
    if len(name_hits) == 1:
        return name_hits[0], name_hits

    filtered = list(cands)
    if book_counts:
        scored = [(ch, int(book_counts.get(tr_casefold(ch + stem), 0))) for ch in cands]
        present = [(ch, cnt) for ch, cnt in scored if cnt > 0]
        if present:
            present.sort(key=lambda item: (-item[1], item[0]))
            filtered = [ch for ch, _ in present]
            top_ch, top_cnt = present[0]
            second_cnt = present[1][1] if len(present) > 1 else 0
            if top_cnt >= 3 and (second_cnt == 0 or top_cnt >= 5 * second_cnt):
                return top_ch, filtered

    guess = tr_upper(ocr_guess.strip()) if ocr_guess and len(ocr_guess.strip()) == 1 else ""
    if guess and guess in filtered:
        return guess, filtered
    return None, filtered


def count_word_stems(words: Iterable[str]) -> Counter[str]:
    """Count Turkish-casefolded full words and apostrophe stems across a book."""
    counts: Counter[str] = Counter()
    for raw in words:
        match = _CORE_WRAP.match(nfc(raw).strip())
        core = match.group(2) if match else raw.strip()
        if not core or not any(c.isalpha() for c in core):
            continue
        norm = _APOSTROPHE_CHARS.sub(APOSTROPHE, core)
        folded = tr_casefold(norm)
        counts[folded] += 1
        if APOSTROPHE in norm:
            stem = norm.partition(APOSTROPHE)[0]
            if stem:
                counts[tr_casefold(stem)] += 1
    return counts
