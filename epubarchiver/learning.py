from __future__ import annotations

import json
import logging
import os
import tempfile
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from .models import Project
from .ocr.postprocess import TermSet, merge_term_sets, term_core
from .paths import corrections_log_path, dismissed_suggestions_path
from .turkish import nfc, tr_casefold

log = logging.getLogger(__name__)

SUGGESTION_MIN_COUNT = 3
SUGGESTION_MIN_PAGES = 2
_MIN_ROOT_LEN = 2


@dataclass(frozen=True)
class CorrectionRecord:
    ocr_text: str
    corrected_text: str
    book: str
    page: int
    word_id: str
    timestamp: str

    def to_dict(self) -> dict[str, object]:
        return {
            "ocr_text": self.ocr_text,
            "corrected_text": self.corrected_text,
            "book": self.book,
            "page": self.page,
            "word_id": self.word_id,
            "timestamp": self.timestamp,
        }

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> CorrectionRecord | None:
        try:
            ocr_text = str(data["ocr_text"])
            corrected_text = str(data["corrected_text"])
            book = str(data.get("book", ""))
            page = int(data["page"])  # type: ignore[arg-type]
            word_id = str(data.get("word_id", ""))
            timestamp = str(data.get("timestamp", ""))
        except (KeyError, TypeError, ValueError):
            return None
        if not ocr_text or not corrected_text:
            return None
        return cls(
            ocr_text=ocr_text,
            corrected_text=corrected_text,
            book=book,
            page=page,
            word_id=word_id,
            timestamp=timestamp,
        )


@dataclass(frozen=True)
class TermSuggestion:
    wrong: str
    right: str
    count: int
    pages: int


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


_GLUED_SUFFIXES: tuple[str, ...] = (
    "ların", "lerin", "lardan", "lerden", "larda", "lerde", "larla", "lerle",
    "ları", "leri", "ndan", "nden", "nın", "nin", "nun", "nün",
    "dan", "den", "tan", "ten", "nda", "nde", "yla", "yle", "lar", "ler",
)


def _strip_common_noun_suffix(a: str, b: str) -> tuple[str, str]:
    """If two inflected tokens share an unambiguous glued Turkish noun suffix
    (e.g. ``Roguenun`` / ``Roquenun``), strip it so they aggregate under their stem
    (``Rogue`` / ``Roque``)."""
    la, lb = tr_casefold(a), tr_casefold(b)
    for suffix in _GLUED_SUFFIXES:
        if (
            la.endswith(suffix)
            and lb.endswith(suffix)
            and len(a) - len(suffix) >= 3
            and len(b) - len(suffix) >= 3
        ):
            return a[: -len(suffix)], b[: -len(suffix)]
    return a, b


def root_pair(ocr_text: str, corrected_text: str) -> tuple[str, str] | None:
    """Reduce an (OCR, corrected) token pair to dictionary-ready stems by stripping
    punctuation, apostrophe suffixes (``’un``, ``’a``) and shared glued Turkish noun suffixes."""
    raw_a = nfc(ocr_text).strip()
    raw_b = nfc(corrected_text).strip()
    wrong = term_core(raw_a)
    right = term_core(raw_b)
    if not wrong or not right or len(wrong.split()) > 1 or len(right.split()) > 1:
        return None
    had_apostrophe = ("’" in raw_a or "'" in raw_a) and ("’" in raw_b or "'" in raw_b)
    if not had_apostrophe:
        wrong, right = _strip_common_noun_suffix(wrong, right)
    if len(wrong) < _MIN_ROOT_LEN or len(right) < _MIN_ROOT_LEN:
        return None
    if tr_casefold(wrong) == tr_casefold(right):
        return None
    if not any(c.isalpha() for c in wrong) or not any(c.isalpha() for c in right):
        return None
    return wrong, right


def append_corrections(records: Iterable[CorrectionRecord], path: Path | None = None) -> int:
    target = path or corrections_log_path()
    items = [r for r in records if r.ocr_text and r.corrected_text and r.ocr_text != r.corrected_text]
    if not items:
        return 0
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8", newline="\n") as handle:
        for rec in items:
            handle.write(json.dumps(rec.to_dict(), ensure_ascii=False) + "\n")
    return len(items)


def append_correction(record: CorrectionRecord, path: Path | None = None) -> bool:
    return append_corrections([record], path=path) == 1


def load_corrections(path: Path | None = None) -> list[CorrectionRecord]:
    target = path or corrections_log_path()
    if not target.is_file():
        return []
    records: list[CorrectionRecord] = []
    try:
        with target.open("r", encoding="utf-8") as handle:
            for line in handle:
                raw = line.strip()
                if not raw:
                    continue
                try:
                    parsed = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if isinstance(parsed, dict):
                    rec = CorrectionRecord.from_dict(parsed)
                    if rec is not None:
                        records.append(rec)
    except OSError:
        log.warning("Düzeltme günlüğü okunamadı: %s", target, exc_info=True)
    return records


def load_dismissed(path: Path | None = None) -> set[tuple[str, str]]:
    target = path or dismissed_suggestions_path()
    if not target.is_file():
        return set()
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return set()
    if not isinstance(data, list):
        return set()
    result: set[tuple[str, str]] = set()
    for item in data:
        if isinstance(item, list) and len(item) == 2:
            result.add((tr_casefold(str(item[0])), tr_casefold(str(item[1]))))
    return result


def dismiss_suggestion(wrong: str, right: str, path: Path | None = None) -> None:
    target = path or dismissed_suggestions_path()
    current = load_dismissed(target)
    current.add((tr_casefold(wrong), tr_casefold(right)))
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(sorted([list(pair) for pair in current]), ensure_ascii=False, indent=2)
    fd, tmp_name = tempfile.mkstemp(prefix=target.name + ".", suffix=".tmp", dir=target.parent)
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(payload + "\n")
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)


def find_term_suggestions(
    records: Iterable[CorrectionRecord],
    *,
    existing_terms: TermSet | None = None,
    dismissed: set[tuple[str, str]] | None = None,
    min_count: int = SUGGESTION_MIN_COUNT,
    min_pages: int = SUGGESTION_MIN_PAGES,
) -> list[TermSuggestion]:
    """Return stem-grouped (wrong → right) pairs that occurred at least ``min_count`` times
    across at least ``min_pages`` distinct (book, page) locations and are not already in
    ``existing_terms`` or ``dismissed``."""
    known_wrongs: set[str] = set()
    if existing_terms is not None:
        for entry in existing_terms.entries:
            for w in entry.wrongs:
                known_wrongs.add(tr_casefold(w))
    blocked = dismissed or set()

    counts: Counter[tuple[str, str]] = Counter()
    pages_by_pair: dict[tuple[str, str], set[tuple[str, int]]] = {}
    forms: dict[tuple[str, str], Counter[tuple[str, str]]] = {}

    for rec in records:
        pair = root_pair(rec.ocr_text, rec.corrected_text)
        if pair is None:
            continue
        wrong, right = pair
        key = (tr_casefold(wrong), tr_casefold(right))
        counts[key] += 1
        pages_by_pair.setdefault(key, set()).add((rec.book, rec.page))
        forms.setdefault(key, Counter())[(wrong, right)] += 1

    suggestions: list[TermSuggestion] = []
    for key, total in counts.items():
        if total < min_count:
            continue
        page_count = len(pages_by_pair[key])
        if page_count < min_pages:
            continue
        wrong_cf, _right_cf = key
        if wrong_cf in known_wrongs or key in blocked:
            continue
        best_wrong, best_right = forms[key].most_common(1)[0][0]
        suggestions.append(TermSuggestion(wrong=best_wrong, right=best_right, count=total, pages=page_count))

    suggestions.sort(key=lambda s: (-s.count, -s.pages, tr_casefold(s.wrong)))
    return suggestions


def record_manual_corrections(edits: Iterable[tuple[str, str, int, str]], book: str, log_path: Path) -> bool:
    """Log ``(old, new, page, word_id)`` edits; ``False`` when nothing was written."""
    ts = now_iso()
    records = [
        CorrectionRecord(ocr_text=old, corrected_text=new, book=book, page=page, word_id=word_id, timestamp=ts)
        for old, new, page, word_id in edits
        if old and new and old != new
    ]
    if not records:
        return False
    try:
        append_corrections(records, path=log_path)
    except OSError:
        log.warning("Elle düzeltme kaydı yazılamadı", exc_info=True)
        return False
    return True


def _load_terms(path: Path) -> TermSet:
    try:
        return TermSet.load(path)
    except (OSError, ValueError):
        return TermSet()


def next_term_suggestion(
    project: Project | None, *, terms_path: Path, log_path: Path, dismissed_path: Path
) -> TermSuggestion | None:
    """The next dictionary suggestion that neither the general nor the book dictionary has."""
    terms = _load_terms(terms_path)
    if project is not None and project.book_terms:
        terms = merge_term_sets(TermSet.from_project_data(project.book_terms), terms)
    suggestions = find_term_suggestions(
        load_corrections(log_path), existing_terms=terms, dismissed=load_dismissed(dismissed_path)
    )
    return suggestions[0] if suggestions else None


def add_suggestion_to_book(project: Project, suggestion: TermSuggestion) -> None:
    terms = TermSet.from_project_data(project.book_terms)
    terms.add(suggestion.right, [suggestion.wrong])
    project.book_terms = terms.to_data()


def add_suggestion_to_general(suggestion: TermSuggestion, *, terms_path: Path, save_path: Path) -> None:
    terms = _load_terms(terms_path)
    terms.add(suggestion.right, [suggestion.wrong])
    terms.save(save_path)
