from __future__ import annotations

import json
import logging
import os
import re
import shutil
import tempfile
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from itertools import combinations
from pathlib import Path

from ..models import BBox, Line, LineRole, Word
from ..turkish import (
    APOSTROPHE,
    CLOSE_DQ,
    EM_DASH,
    OPEN_DQ,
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
    tr_upper,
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
_APOSTROPHE_VARIANTS = re.compile(r"['`´‘’′]")


_V4, _V2 = "[ıiuü]", "[ae]"
_NOUN_SUFFIX = re.compile(
    rf"(?:l{_V2}r)?(?:{_V4}m{_V4}z|{_V4}n{_V4}z|{_V4}m|{_V4}n|[sy]?{_V4})?"
    rf"(?:n?{_V4}n|[yn]?{_V4}|[yn]?{_V2}|n?d{_V2}n?|t{_V2}n?|yl{_V2}|l{_V2}|ki)?(?:[dt]{_V4}r)?"
)
SPLIT_SUFFIXES = frozenset(
    "a e ya ye ı i u ü yı yi yu yü ın in un ün nın nin nun nün dan den tan ten nda nde ndan nden la le yla yle".split()
)
_APOSTROPHE_SUFFIXES = SPLIT_SUFFIXES | frozenset(
    "da de ta te ydı ydi ydu ydü ymış ymiş ysa yse dır dir dur dür tır tir tur tür".split()
)
_NAME_FOLD = str.maketrans("çğıöşâîû", "cgiosaiu")
_NAME_PAIRS = frozenset(
    pair
    for a, b in (("q", "g"), ("q", "o"), ("q", "0"), ("q", "c"), ("g", "o"), ("g", "0"), ("o", "0"), ("c", "s"),
                 ("c", "e"), ("m", "n"), ("n", "u"), ("i", "l"), ("i", "1"), ("l", "1"))
    for pair in ((a, b), (b, a))
)
NAME_MIN_LEN = 4
NAME_MAX_COST = 2


def is_noun_suffix(text: str) -> bool:
    """True if `text` can only be an inflection glued to a name (Roque + nun, Quinn + lerle),
    not the rest of a different word: derivational suffixes (-lı, -sız, -cı) are left out."""
    return bool(text) and _NOUN_SUFFIX.fullmatch(tr_lower(text)) is not None


def _fold_letters(word: str) -> tuple[list[str], list[int]]:
    """Letters reduced for look-alike matching and each letter's index in `word`; ü folds to
    "ii" because Tesseract splits it that way in names."""
    letters: list[str] = []
    positions: list[int] = []
    for index, ch in enumerate(tr_lower(word)):
        if ch == "ü":
            letters += ["i", "i"]
            positions += [index, index]
        else:
            letters.append(ch.translate(_NAME_FOLD))
            positions.append(index)
    return letters, positions


TERMS_SCHEMA = 2

# Legacy book-specific defaults shipped in resources/terim_sozlugu.json prior to v0.4.1.
_LEGACY_BUNDLED_TERMS: dict[str, frozenset[str]] = {
    "Darrow": frozenset({"Darroıv", "Darrovv"}),
    "Roque": frozenset({"Rogue"}),
    "Quinn": frozenset({"Ouinn", "Guinn"}),
    "BROWN": frozenset({"BROYVN", "BROVVN"}),
    "PIERCE": frozenset({"PİERCE"}),
}


def migrate_user_terms(path: Path) -> int:
    """Remove exact-match legacy bundled book terms from a v1 user dictionary.

    Any entry the user added or modified (including extra wrong spellings) is preserved
    untouched. Bumps ``surum`` to 2 so the migration runs at most once.
    """
    if not path.is_file():
        return 0
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return 0
    if not isinstance(raw, dict):
        return 0
    try:
        version = int(raw.get("surum", 1))
    except (TypeError, ValueError):
        version = 1
    if version >= TERMS_SCHEMA:
        return 0
    try:
        terms = TermSet.from_data(raw)
    except ValueError:
        return 0
    kept: list[TermEntry] = []
    removed = 0
    for entry in terms.entries:
        legacy_wrongs = _LEGACY_BUNDLED_TERMS.get(entry.right)
        if legacy_wrongs is not None and frozenset(entry.wrongs) == legacy_wrongs and len(entry.wrongs) == len(legacy_wrongs):
            removed += 1
            continue
        kept.append(entry)
    terms.entries = kept
    try:
        terms.save(path)
    except OSError:
        log.warning("Kullanıcı terim sözlüğü göçü kaydedilemedi: %s", path, exc_info=True)
        return 0
    if removed:
        log.info("Kullanıcı terim sözlüğünden %d eski varsayılan kayıt temizlendi: %s", removed, path)
    return removed


def term_core(token: str) -> str:
    """The part of a page word worth putting in the dictionary: no punctuation around it
    and no suffix after an apostrophe ("“Rogue’un," → "Rogue")."""
    match = _CORE.match(token)
    core = match.group(2) if match else token
    core = _APOSTROPHE_VARIANTS.sub(APOSTROPHE, core)
    if APOSTROPHE in core:
        stem, _, suffix = core.rpartition(APOSTROPHE)
        if stem and (not suffix or suffix[0].islower() or len(stem) >= 2):
            return stem
    return core


@dataclass
class TermEntry:
    right: str
    wrongs: list[str] = field(default_factory=list)


@dataclass
class TermSet:
    """The editable form of the dictionary file."""

    entries: list[TermEntry] = field(default_factory=list)
    fuzzy: bool = True

    @classmethod
    def from_data(cls, data: object) -> TermSet:
        if not isinstance(data, dict):
            raise ValueError("Terim sözlüğü bir JSON nesnesi olmalı.")
        if "terimler" not in data:
            grouped: dict[str, list[str]] = {}
            for wrong, right in data.items():
                grouped.setdefault(str(right), []).append(str(wrong))
            terms = cls([TermEntry(r, w) for r, w in grouped.items()], fuzzy=False)
        else:
            raw = data["terimler"]
            if not isinstance(raw, list):
                raise ValueError("Terim sözlüğünde 'terimler' bir liste olmalı.")
            terms = cls(fuzzy=bool(data.get("otomatik_benzer", True)))
            for item in raw:
                if isinstance(item, dict):
                    raw_wrongs = item.get("yanlis", [])
                    if raw_wrongs is not None and not isinstance(raw_wrongs, list):
                        raise ValueError("Terim sözlüğünde 'yanlis' bir liste olmalı.")
                    terms.add(str(item.get("dogru", "")), [str(w) for w in raw_wrongs or []])
        terms.clean()
        return terms

    @classmethod
    def load(cls, path: Path) -> TermSet:
        if not path.exists():
            return cls()
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        try:
            return cls.from_data(data)
        except ValueError as exc:
            raise ValueError(f"{exc} ({path})") from exc

    def to_data(self) -> dict[str, object]:
        return {
            "surum": TERMS_SCHEMA,
            "otomatik_benzer": self.fuzzy,
            "terimler": [{"dogru": e.right, "yanlis": list(e.wrongs)} for e in self.entries],
        }

    def save(self, path: Path) -> None:
        """Atomic write with a ``.bak`` copy of the previous file."""
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(self.to_data(), ensure_ascii=False, indent=2)
        if path.exists():
            shutil.copy2(path, path.with_name(path.name + ".bak"))
        fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
        tmp = Path(tmp_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(payload + "\n")
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)

    def add(self, right: str, wrongs: list[str]) -> None:
        """Add spellings; the same correct term written twice keeps one entry."""
        right = " ".join(kindle_safe(right).split())
        if not right:
            return
        entry = next((e for e in self.entries if e.right == right), None)
        if entry is None:
            entry = TermEntry(right)
            self.entries.append(entry)
        entry.wrongs.extend(wrongs)
        self.clean()

    def clean(self) -> None:
        """Trim spellings and drop empty, repeated and self-referencing ones. A wrong
        spelling claimed by two entries stays with the later one (the newest edit)."""
        owner: dict[str, int] = {}
        for index, entry in enumerate(self.entries):
            entry.right = " ".join(kindle_safe(entry.right).split())
            for wrong in entry.wrongs:
                key = tr_casefold(" ".join(kindle_safe(wrong).split()))
                if key and key != tr_casefold(entry.right):
                    owner[key] = index
        kept: list[TermEntry] = []
        for index, entry in enumerate(self.entries):
            if not entry.right:
                continue
            seen: set[str] = set()
            wrongs: list[str] = []
            for wrong in entry.wrongs:
                wrong = " ".join(kindle_safe(wrong).split())
                key = tr_casefold(wrong)
                if wrong and key not in seen and owner.get(key) == index:
                    seen.add(key)
                    wrongs.append(wrong)
            entry.wrongs = wrongs
            kept.append(entry)
        self.entries = kept

    def dictionary(self) -> TermDictionary:
        entries = {wrong: e.right for e in self.entries for wrong in e.wrongs}
        return TermDictionary(entries, [e.right for e in self.entries], fuzzy=self.fuzzy)

    @classmethod
    def from_project_data(cls, data: dict[str, object] | None) -> TermSet:
        """Load the book-level term dictionary stored inside a ``Project.book_terms`` dict."""
        if not data:
            return cls(fuzzy=True)
        return cls.from_data(data)

    def remove_entry(self, right: str) -> TermEntry | None:
        key = tr_casefold(" ".join(kindle_safe(right).split()))
        for idx, entry in enumerate(self.entries):
            if tr_casefold(entry.right) == key:
                return self.entries.pop(idx)
        return None


def looks_like_proper_noun(text: str) -> bool:
    """True if the term starts with an uppercase letter (character/place/book-specific name)."""
    cleaned = " ".join(kindle_safe(text).split())
    if not cleaned:
        return False
    first = cleaned[0]
    return first.isalpha() and first == tr_upper(first)


def find_proper_noun_entries(terms: TermSet) -> list[TermEntry]:
    """Return entries from a global term dictionary that look like book-specific proper nouns
    (e.g. ``Rogue → Roque``, ``Darrow``, ``Quinn``)."""
    return [entry for entry in terms.entries if looks_like_proper_noun(entry.right)]


_WRONG_SEPARATORS = re.compile(r"[\n,;|]+")


def parse_wrongs(text: str) -> list[str]:
    return [part.strip() for part in _WRONG_SEPARATORS.split(text or "") if part.strip()]


def term_set_from_rows(rows: Iterable[tuple[str, str]], *, fuzzy: bool) -> TermSet:
    """Build a dictionary from edited (correct spelling, wrong readings) rows."""
    result = TermSet(fuzzy=fuzzy)
    for right, wrongs in rows:
        if right.strip():
            result.add(right.strip(), parse_wrongs(wrongs))
    result.clean()
    return result


def term_row_problems(rows: Iterable[tuple[str, str]]) -> list[str]:
    problems: list[str] = []
    for right, text in rows:
        wrongs = parse_wrongs(text)
        if not right.strip() and wrongs:
            problems.append(f"“{', '.join(wrongs)}” için doğru yazım boş.")
        for wrong in wrongs:
            if len(wrong.split()) > 1:
                problems.append(f"“{wrong}”: yanlış okunuş tek kelime olmalı.")
    return problems


def merge_term_sets(book_terms: TermSet, global_terms: TermSet) -> TermSet:
    """Combine book-level and global term sets. Book-level entries are applied last so
    ``clean()`` lets the book dictionary win on any conflicting wrong spelling."""
    merged = TermSet(fuzzy=book_terms.fuzzy or global_terms.fuzzy)
    for entry in global_terms.entries:
        merged.entries.append(TermEntry(entry.right, list(entry.wrongs)))
    for entry in book_terms.entries:
        merged.entries.append(TermEntry(entry.right, list(entry.wrongs)))
    merged.clean()
    return merged


def effective_terms_for_project(
    book_terms_data: dict[str, object] | None,
    global_terms_path: Path,
) -> TermDictionary:
    """Build the effective two-layer ``TermDictionary`` (book overrides global)."""
    global_set = TermSet.load(global_terms_path)
    book_set = TermSet.from_project_data(book_terms_data)
    return merge_term_sets(book_set, global_set).dictionary()


@dataclass(frozen=True)
class TermMatch:
    text: str
    cost: int


class TermDictionary:
    """Known spellings of names and terms.

    Explicit wrong spellings always apply, with or without a suffix. With `fuzzy` on, a
    capitalised word that differs from a correct term only by OCR look-alikes (q/g/o/0,
    m/n, i/l/1, ü/ii…) is also corrected (at most one difference for short names, two
    otherwise); at the start of a sentence a real word or a two-letter difference is left.
    """

    def __init__(self, entries: dict[str, str] | None = None, names: list[str] | None = None, fuzzy: bool = False) -> None:
        self._map: dict[str, str] = {}
        self.fuzzy = fuzzy
        for key, value in (entries or {}).items():
            clean = _APOSTROPHE_VARIANTS.sub(APOSTROPHE, kindle_safe(key).strip())
            if not clean or len(clean.split()) > 1:
                log.warning("Terim sözlüğünde tek kelime olmayan anahtar yok sayıldı: %r", key)
                continue
            self._map[tr_casefold(clean)] = _APOSTROPHE_VARIANTS.sub(APOSTROPHE, kindle_safe(value).strip())
        targets = list(names or []) + list(self._map.values())
        self._names: dict[str, tuple[list[str], list[int]]] = {}
        for name in targets:
            if len(name) >= NAME_MIN_LEN and name.isalpha() and name[:1].isupper() and not is_upper_word(name):
                self._names.setdefault(name, _fold_letters(name))

    @classmethod
    def load(cls, path: Path) -> TermDictionary:
        return TermSet.load(path).dictionary()

    def __len__(self) -> int:
        return len(self._map)

    @property
    def names(self) -> set[str]:
        return set(self._names)

    def _exact(self, core: str) -> str | None:
        key = tr_casefold(core)
        target = self._map.get(key)
        if target is None and is_upper_word(core):
            target = self._map.get(key.replace("ı", "i"))
        if target is None:
            return None
        if is_upper_word(core) and is_upper_word(target):
            return target
        return match_case(core, target)

    def lookup(self, core: str) -> str | None:
        """Explicit wrong spelling, bare, with an apostrophe suffix (Rogue'un → Roque’un),
        or followed by a glued inflection (Darrovvun → Darrowun)."""
        norm = _APOSTROPHE_VARIANTS.sub(APOSTROPHE, core)
        found = self._exact(norm)
        if found is not None:
            return found
        if APOSTROPHE in norm:
            stem, sep, suffix = norm.rpartition(APOSTROPHE)
            if stem:
                found = self._exact(stem)
                if found is not None:
                    return found + sep + suffix
            return None
        for cut in range(len(norm) - 1, NAME_MIN_LEN - 1, -1):
            if not is_noun_suffix(norm[cut:]):
                continue
            found = self._exact(norm[:cut])
            if found is not None:
                return found + norm[cut:]
        return None

    def resemble(self, stem: str, whole: bool) -> TermMatch | None:
        """Closest correct term that `stem` reads as through OCR look-alikes. With `whole`
        the stem must be the term itself (an apostrophe suffix follows); otherwise the
        term may be followed by an inflection glued to it."""
        if not self.fuzzy or not self._names or len(stem) < NAME_MIN_LEN or not stem[:1].isupper():
            return None
        letters, positions = _fold_letters(stem)
        best: tuple[int, str | None, str] | None = None
        for name, (target, _) in self._names.items():
            size = len(target)
            if len(letters) < size or (whole and len(letters) != size):
                continue
            cost = 0
            for a, b in zip(letters, target):
                if a != b:
                    if (a, b) not in _NAME_PAIRS:
                        cost = -1
                        break
                    cost += 1
            if cost < 0 or cost > (NAME_MAX_COST if size >= 5 else 1) or size - cost < 3:
                continue
            if size < len(letters) and positions[size] == positions[size - 1]:
                continue
            end = positions[size - 1] + 1
            remain = stem[end:]
            if remain and not is_noun_suffix(remain):
                continue
            if best is None or cost < best[0]:
                best = (cost, name, remain)
            elif cost == best[0] and name != best[1]:
                best = (cost, None, remain)
        if best is None or best[1] is None:
            return None
        cost, name, remain = best
        if is_upper_word(stem):
            name = "".join(
                src if src in "Iİ" and up in "Iİ" else up for src, up in zip(stem, tr_upper(name))
            ) + tr_upper(name)[len(stem):]
        return TermMatch(name + remain, cost)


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

    def process_word_text(self, text: str, allow_confusion: bool = True, sentence_start: bool = True) -> str:
        match = _CORE.match(text)
        if not match:
            return text
        lead, core, trail = match.groups()
        if not core:
            return text
        norm_core = _APOSTROPHE_VARIANTS.sub(APOSTROPHE, core)
        replacement = self.terms.lookup(norm_core)
        if replacement is not None:
            return lead + replacement + trail
        if APOSTROPHE in norm_core:
            stem, sep, suffix = norm_core.rpartition(APOSTROPHE)
        else:
            stem, sep, suffix = norm_core, "", ""
        resembled = self.terms.resemble(stem, whole=bool(sep))
        if resembled is not None and resembled.text != stem:
            at_start = sentence_start or any(c in lead for c in "“‘\"'—–-")
            if not (at_start and (resembled.cost > 1 or tr_lower(stem) in self.wordlist)):
                return lead + resembled.text + sep + suffix + trail
        if resembled is not None:
            return lead + norm_core + trail
        if allow_confusion:
            norm_core = correct_confusions(norm_core, self.wordlist)
        return lead + norm_core + trail

    def process_lines(self, lines: list[Line], correct: bool = True) -> list[Line]:
        result: list[Line] = []
        previous_hyphenated = False
        after_initial = False
        quote_open = False
        sentence_start = True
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
            words, quote_open = _repair_apostrophes(words, quote_open)
            last = len(words) - 1
            for i, word in enumerate(words):
                skip = (i == last and word.text.endswith("-")) or (i == 0 and (previous_hyphenated or after_initial))
                word.text = self.process_word_text(word.text, allow_confusion=correct and not skip, sentence_start=sentence_start)
                sentence_start = _ends_sentence(word.text)
            words = _merge_split_term_suffixes(words, self.terms.names)
            previous_hyphenated = words[-1].text.endswith("-")
            after_initial = False
            new_line = Line.from_words(words, para_start=line.para_start, role=line.role)
            new_line.height = line.height
            result.append(new_line)
        return result


_NAME_WORD = re.compile(r"^[A-ZÇĞİÖŞÜ][a-zçğıöşüâîû]{2,}$")
_NAME_JUNK_SUFFIX = re.compile(r"^([A-ZÇĞİÖŞÜ][a-zçğıöşüâîû]{2,})([*?”])([a-zçğıöşüâîû]{1,6})$")
_APOSTROPHE_JUNK = "*?”'"
_NOT_NAMES = frozenset(
    "Neden Nerede Nereye Nereden Nasıl Niçin Niye Kimin Hangisi Peki Evet Hayır Belki Tamam Yoksa Sence Sizce Bence "
    "Şimdi Sonra Mesela Yani Halbuki Oysa Çünkü Ama Fakat Lakin Yine Bile Hani Nedir Kimdir Hepsi Herkes".split()
)


def _ends_sentence(text: str) -> bool:
    return text.rstrip("”’\"')]»").endswith((".", "?", "!", "…", ":"))


def _quote_state(text: str, quote_open: bool) -> bool:
    for ch in text:
        if ch == OPEN_DQ:
            quote_open = True
        elif ch == CLOSE_DQ:
            quote_open = False
    return quote_open


def _merge_words(first: Word, second: Word, text: str) -> Word:
    bbox = BBox(min(first.bbox.x0, second.bbox.x0), min(first.bbox.y0, second.bbox.y0),
                max(first.bbox.x1, second.bbox.x1), max(first.bbox.y1, second.bbox.y1))
    return replace(first, text=text, bbox=bbox, conf=min(first.conf, second.conf))


def _repair_apostrophes(words: list[Word], quote_open: bool) -> tuple[list[Word], bool]:
    """The suffix apostrophe after a name is read as *, ?, ” or splits the word
    ("Cassius*a", "Bellona? yı"). Only a capitalised name followed by a case suffix is
    repaired; a ” stays when a quotation is open (“Hükümdar”ın is a quoted title)."""
    out: list[Word] = []
    i = 0
    while i < len(words):
        word = words[i]
        lead, core, trail = _CORE.match(word.text).groups()
        opened = _quote_state(lead, quote_open)
        junk = _NAME_JUNK_SUFFIX.match(core)
        if junk and not (junk.group(2) == CLOSE_DQ and (opened or not is_noun_suffix(junk.group(3)))):
            word = replace(word, text=lead + junk.group(1) + APOSTROPHE + junk.group(3) + trail)
        elif (
            _NAME_WORD.match(core) and core not in _NOT_NAMES and len(trail) == 1 and trail in _APOSTROPHE_JUNK + APOSTROPHE
            and i + 1 < len(words)
        ):
            nxt_lead, nxt_core, nxt_trail = _CORE.match(words[i + 1].text).groups()
            if not nxt_lead and nxt_core in _APOSTROPHE_SUFFIXES:
                mark = CLOSE_DQ if trail == CLOSE_DQ and opened else APOSTROPHE
                word = _merge_words(word, words[i + 1], lead + core + mark + nxt_core + nxt_trail)
                i += 1
        quote_open = _quote_state(word.text, quote_open)
        out.append(word)
        i += 1
    return out, quote_open


def _merge_split_term_suffixes(words: list[Word], names: set[str]) -> list[Word]:
    """A known name followed by a detached case suffix ("Roque a.") becomes "Roque’a."."""
    if not names:
        return words
    folded = {tr_casefold(n) for n in names}
    out: list[Word] = []
    i = 0
    while i < len(words):
        word = words[i]
        if i + 1 < len(words):
            lead, core, trail = _CORE.match(word.text).groups()
            nxt_lead, nxt_core, nxt_trail = _CORE.match(words[i + 1].text).groups()
            if not trail and not nxt_lead and nxt_core in SPLIT_SUFFIXES and tr_casefold(core) in folded:
                out.append(_merge_words(word, words[i + 1], lead + core + APOSTROPHE + nxt_core + nxt_trail))
                i += 2
                continue
        out.append(word)
        i += 1
    return out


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
