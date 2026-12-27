from __future__ import annotations

import copy
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field

from rapidfuzz.distance import Levenshtein

from .models import Line, LineRole, Page, PageStatus, ParaStart, Project, Source, SourceKind, Word
from .turkish import (
    APOSTROPHE,
    WordList,
    is_capitalized,
    is_upper_word,
    kindle_safe,
    tr_capitalize,
    tr_casefold,
    tr_lower,
    tr_upper,
)

DEFAULT_SUSPICIOUS_CONF = 50.0
MIN_NAME_LEN = 4
_FRONT_MATTER_FALLBACK_PAGES = 30
_RICH_BODY_PAGES = 15

_CORE = re.compile(r"^(\W*)(.*?)(\W*)$", re.UNICODE)
_APOSTROPHE_VARIANTS = re.compile(r"['`´‘’′]")
_ROMAN = re.compile(r"^[IVXLCDM]+$")
_RUNNING_HEADER = re.compile(r"^\d+\s*[|1I]\s*|[|1I]\s*\d+[I1]?$")
_ENTRY_SEPARATOR = re.compile(r"^([^—–:]{2,45}?)(?:\s+[—–-]\s+|:\s+)(.+)$")
_PROSE_END = re.compile(r"[.!?…][”\"']?$")

_DP_HEADINGS: tuple[str, ...] = (
    "dramatis personae",
    "dramatis persona",
    "karakterler",
    "karakter listesi",
    "kişiler",
    "şahıslar",
    "şahıs kadrosu",
)

_PARTICLES = frozenset(
    "au av ti tı xe xee ag ac si sı cu de da ve ile bir bu en".split()
)

_TITLE_WORDS = frozenset(
    {
        "senatör",
        "pretor",
        "imparator",
        "imperator",
        "hükümdar",
        "lordu",
        "lord",
        "şövalyesi",
        "şövalye",
        "usta",
        "yaratıcı",
        "dükü",
        "dük",
        "kraliçesi",
        "kralı",
        "lideri",
        "başvali",
        "başimperator",
        "primus",
        "primusu",
        "uluyan",
        "uluyanlar",
        "leoparlar",
        "sessiz",
        "kırpılmamış",
        "eski",
        "yeni",
        "küller",
        "tozlar",
        "fırtına",
        "korku",
        "sevgi",
        "eller",
        "altınlar",
        "kızıllar",
        "obsidiyenler",
        "renkler",
        "karakterler",
        "toplum",
        "cumhuriyet",
        "hanesi",
        "oğulları",
        "imparatorluğu",
        "egemenliği",
        "çeper",
        "güneş",
        "diğer",
        "önemli",
        "orta",
    }
)

_OCR_CONFUSION_PAIRS = frozenset(
    pair
    for a, b in (
        ("q", "g"),
        ("1", "l"),
        ("i", "l"),
        ("ı", "l"),
        ("1", "i"),
        ("1", "ı"),
        ("m", "n"),
        ("o", "0"),
        ("c", "ç"),
        ("s", "ş"),
        ("u", "ü"),
        ("g", "ğ"),
        ("o", "ö"),
        ("i", "ı"),
    )
    for pair in ((a, b), (b, a))
)

_DESC_LEAD_CUES = frozenset(
    "au av ti tı xe uluyan mavi pilot oymacı bağımsız kızıl altın gri yeşil mor pembe gümüş bakır turuncu".split()
)
_GLUED_SINGLE_SUFFIX = frozenset("aeıiuüm")


@dataclass(frozen=True)
class NameCorrection:
    page_number: int
    line_id: str
    word_id: str
    old_text: str
    new_text: str
    matched_name: str
    distance: int
    is_ocr_confusion: bool


@dataclass
class NameCorrectionReport:
    total_corrected: int = 0
    pages_touched: int = 0
    corrections: list[NameCorrection] = field(default_factory=list)


def _is_upper_char(ch: str) -> bool:
    return ch.isalpha() and tr_upper(ch) == ch and tr_lower(ch) != ch


def _is_lower_char(ch: str) -> bool:
    return ch.isalpha() and tr_lower(ch) == ch and tr_upper(ch) != ch


def _fold_i(text: str) -> str:
    return tr_casefold(text).replace("ı", "i").replace("â", "a").replace("î", "i").replace("û", "u")


def _title_from_all_caps(token: str, wordlist: WordList) -> str:
    tr_form = tr_capitalize(token)
    if "I" not in token or tr_lower(token) in wordlist:
        return tr_form
    if not any(ch in "ÇĞİÖŞÜ" for ch in token):
        return tr_capitalize(token.replace("I", "İ"))
    return tr_form


def _is_small_caps_or_all_caps(token: str) -> bool:
    letters = [c for c in token if c.isalpha()]
    if len(letters) < 2:
        return False
    uppers = sum(1 for c in letters if _is_upper_char(c))
    if uppers == len(letters):
        return True
    return uppers >= 2 and any(_is_upper_char(c) for c in letters[1:])


def page_number_of_line(line_id: str) -> int | None:
    head = line_id.split("-", 1)[0]
    try:
        return int(head[1:]) if head.startswith("p") else None
    except ValueError:
        return None


def _is_rn_m_single_edit(a: str, b: str) -> bool:
    for src, dst in (("rn", "m"), ("m", "rn")):
        start = a.find(src)
        while start != -1:
            if a[:start] + dst + a[start + len(src) :] == b:
                return True
            start = a.find(src, start + 1)
    return False


def _best_rn_expansion(
    fk: str,
    pool_by_fold: dict[str, tuple[str, int]],
    body_caps: Counter[str],
    own_cnt: int,
) -> str | None:
    best: tuple[int, str] | None = None
    start = fk.find("m")
    while start != -1:
        expanded = fk[:start] + "rn" + fk[start + 1 :]
        entry = pool_by_fold.get(expanded)
        if entry is not None:
            cand = entry[0]
            cnt = body_caps[cand]
            if cnt >= 5 and cnt >= own_cnt * 0.2:
                if best is None or cnt > best[0]:
                    best = (cnt, cand)
        start = fk.find("m", start + 1)
    return best[1] if best is not None else None


def _edit_relation(a: str, b: str) -> tuple[int, bool] | None:
    """Return ``(priority, is_ocr_confusion)`` for a single-edit match, else ``None``.

    Priority 0 is reserved for known OCR confusions (``q/g``, ``rn/m``, ``1/l``, ``i/l``,
    ``m/n``, ``o/0``, ``c/ç``, ``s/ş``, ``u/ü``, …); priority 1 is any other single
    Levenshtein edit.
    """
    if a == b:
        return None
    if _is_rn_m_single_edit(a, b):
        return (0, True)
    if abs(len(a) - len(b)) > 1:
        return None
    if Levenshtein.distance(a, b) != 1:
        return None
    if len(a) == len(b):
        diffs = [(ca, cb) for ca, cb in zip(a, b) if ca != cb]
        if len(diffs) == 1 and diffs[0] in _OCR_CONFUSION_PAIRS:
            return (0, True)
    return (1, False)


def clean_character_names(names: Iterable[str]) -> list[str]:
    """Normalize whitespace/apostrophes, drop blanks, and deduplicate (Turkish casefold)."""
    seen: dict[str, str] = {}
    for raw in names:
        cleaned = _APOSTROPHE_VARIANTS.sub(APOSTROPHE, " ".join(kindle_safe(raw).split())).strip()
        if not cleaned:
            continue
        key = tr_casefold(cleaned)
        if key not in seen:
            seen[key] = cleaned
    return list(seen.values())


def new_character_names(existing: Iterable[str], found: Iterable[str]) -> list[str]:
    """Names in ``found`` that are not in ``existing`` yet."""
    known = {tr_casefold(n) for n in clean_character_names(existing)}
    return [n for n in clean_character_names(found) if tr_casefold(n) not in known]


def is_dramatis_personae_heading(text: str) -> bool:
    cleaned = " ".join(re.sub(r"[^\w\s]", " ", tr_casefold(text)).split())
    if not cleaned or len(cleaned.split()) > 4:
        return False
    for target in _DP_HEADINGS:
        if cleaned == target:
            return True
        if len(target) >= 12 and Levenshtein.distance(cleaned, target) <= 4:
            return True
    return False


def _is_dp_continuation(page: Page) -> bool:
    content = [
        line
        for line in page.lines
        if line.role not in (LineRole.HEADER, LineRole.FOOTER, LineRole.PAGE_NUMBER, LineRole.ORNAMENT)
    ]
    if not content:
        return False
    if any(line.role is LineRole.DROPCAP for line in content):
        return False
    if len(content) >= 2:
        first_txt = content[0].plain_text().strip()
        second_txt = content[1].plain_text().strip()
        if len(first_txt) <= 2 and second_txt and _is_lower_char(second_txt[0]):
            return False
    texts = [line.plain_text().strip() for line in content if not _RUNNING_HEADER.search(line.plain_text().strip())]
    if not texts:
        return False
    prose_lines = sum(1 for t in texts if _PROSE_END.search(t) or "“" in t or t.startswith("—"))
    if prose_lines / len(texts) > 0.35:
        return False
    entry_lines = 0
    for text in texts:
        first = text.split()[0] if text.split() else ""
        match = _CORE.match(first)
        core = match.group(2) if match else first
        if _is_small_caps_or_all_caps(core) or _ENTRY_SEPARATOR.match(text):
            entry_lines += 1
        elif core and _is_upper_char(core[0]) and "," in text and len(text.split(",")[0].split()) <= 3:
            entry_lines += 1
    return entry_lines >= 2 or (len(texts) <= 6 and entry_lines >= 1)


def find_dramatis_personae_pages(project: Project) -> list[Page]:
    """Locate Dramatis Personae / character list pages in the front matter (before the first chapter)."""
    chapter_pages = [num for ch in project.chapters if (num := page_number_of_line(ch.start_line_id)) is not None]
    first_chap = min(chapter_pages) if chapter_pages else min(len(project.pages), _FRONT_MATTER_FALLBACK_PAGES) + 1
    front_pages = [page for page in project.pages if page.number < first_chap]
    dp_pages: list[Page] = []
    in_dp = False
    for page in front_pages:
        if not in_dp:
            top_lines = [line.plain_text() for line in page.lines[:5]]
            if any(is_dramatis_personae_heading(text) for text in top_lines):
                in_dp = True
                dp_pages.append(page)
        else:
            if _is_dp_continuation(page):
                dp_pages.append(page)
            else:
                break
    return dp_pages


def _strip_lead_core(token: str) -> str:
    match = _CORE.match(token)
    core = match.group(2) if match else token
    core = _APOSTROPHE_VARIANTS.sub(APOSTROPHE, core)
    if APOSTROPHE in core:
        stem, _, suffix = core.rpartition(APOSTROPHE)
        if stem and suffix and (_is_lower_char(suffix[0]) or tr_lower(suffix) in ("lu", "lü", "lı", "li")):
            return stem
    return core


def _parse_dp_lines(dp_pages: list[Page], wordlist: WordList) -> list[tuple[list[str], list[str]]]:
    parsed: list[tuple[list[str], list[str]]] = []
    for page in dp_pages:
        for line_idx, line in enumerate(page.lines):
            text = line.plain_text().strip()
            if not text or line.role in (LineRole.HEADER, LineRole.FOOTER, LineRole.PAGE_NUMBER, LineRole.ORNAMENT):
                continue
            if line_idx == 0 and _RUNNING_HEADER.search(text):
                continue
            if is_dramatis_personae_heading(text):
                continue
            sep_match = _ENTRY_SEPARATOR.match(text)
            if sep_match:
                lead_tokens = [sub for sub in re.split(r"[\s/]+", sep_match.group(1)) if sub]
                desc_tokens = sep_match.group(2).split()
                parsed.append((lead_tokens, desc_tokens))
                continue
            tokens = text.split()
            first_match = _CORE.match(tokens[0]) if tokens else None
            first_core = first_match.group(2) if first_match else ""
            if not first_core or (_is_lower_char(first_core[0]) and not _is_small_caps_or_all_caps(first_core)):
                parsed.append(([], tokens))
                continue
            # Comma-separated entry: "Raskolnikov, eski hukuk öğrencisi"
            if "," in text:
                head_part, _, rest_part = text.partition(",")
                head_words = head_part.split()
                if (
                    1 <= len(head_words) <= 3
                    and rest_part.strip()
                    and all(_is_upper_char(_strip_lead_core(w)[:1]) for w in head_words if _strip_lead_core(w))
                    and not any(_is_small_caps_or_all_caps(_strip_lead_core(w)) for w in head_words)
                ):
                    parsed.append(([sub for w in head_words for sub in w.split("/") if sub], rest_part.split()))
                    continue
            idx = 0
            lead_tokens = []
            while idx < len(tokens):
                tok = tokens[idx]
                match = _CORE.match(tok)
                core = _APOSTROPHE_VARIANTS.sub(APOSTROPHE, match.group(2) if match else tok)
                parts = [part for part in core.split("/") if part]
                if not parts:
                    idx += 1
                    continue
                low0 = tr_casefold(parts[0])
                if idx > 0 and low0 in _PARTICLES:
                    idx += 1
                    continue
                if _is_small_caps_or_all_caps(parts[0]) or (idx == 0 and len(tokens) > 1 and tr_casefold(tokens[1]) in _PARTICLES):
                    lead_tokens.extend(parts)
                    idx += 1
                    continue
                if idx == 0 and APOSTROPHE not in core and _is_upper_char(parts[0][0]):
                    nxt = _APOSTROPHE_VARIANTS.sub(APOSTROPHE, tokens[1]) if idx + 1 < len(tokens) else ""
                    if tr_lower(parts[0]) not in wordlist or (
                        nxt and (APOSTROPHE in nxt or tr_lower(_strip_lead_core(nxt)) in _DESC_LEAD_CUES)
                    ):
                        lead_tokens.extend(parts)
                        idx += 1
                        continue
                break
            parsed.append((lead_tokens, tokens[idx:]))
    return parsed


def extract_character_names(project: Project, wordlist: WordList, *, save: bool = True) -> list[str]:
    """Detect front-matter Dramatis Personae / character list pages, extract and clean
    character names, optionally saving them to ``project.character_names``."""
    dp_pages = find_dramatis_personae_pages(project)
    if not dp_pages:
        if save:
            project.character_names = []
        return []

    chapter_pages = [num for ch in project.chapters if (num := page_number_of_line(ch.start_line_id)) is not None]
    first_chap = min(chapter_pages) if chapter_pages else dp_pages[-1].number + 1
    dp_nums = {page.number for page in dp_pages}
    body_pages = [page for page in project.pages if page.number not in dp_nums and page.number >= first_chap and page.lines]
    has_rich_body = len(body_pages) >= _RICH_BODY_PAGES

    body_caps: Counter[str] = Counter()
    body_lows: Counter[str] = Counter()
    for page in body_pages:
        for line in page.lines:
            if line.role in (LineRole.HEADER, LineRole.FOOTER, LineRole.PAGE_NUMBER, LineRole.ORNAMENT):
                continue
            for word in line.words:
                stem = _strip_lead_core(word.text)
                if len(stem) < 3 or not stem.replace("-", "").replace(APOSTROPHE, "").isalpha():
                    continue
                if _is_upper_char(stem[0]) and not is_upper_word(stem):
                    body_caps[stem] += 1
                elif tr_lower(stem) == stem:
                    body_lows[stem] += 1

    parsed_lines = _parse_dp_lines(dp_pages, wordlist)
    has_descriptions = sum(1 for lead, desc in parsed_lines if lead and desc) >= 3

    dp_desc_caps: Counter[str] = Counter()
    raw_leads: list[str] = []
    for lead_tokens, desc_tokens in parsed_lines:
        for tok in desc_tokens:
            stem = _strip_lead_core(tok)
            if len(stem) >= 3 and stem.replace("-", "").isalpha() and _is_upper_char(stem[0]) and not is_upper_word(stem):
                dp_desc_caps[stem] += 1
        if not lead_tokens:
            continue
        if has_descriptions and not desc_tokens:
            continue
        raw_leads.extend(lead_tokens)

    canon_pool: Counter[str] = Counter(body_caps)
    for word_str, cnt in dp_desc_caps.items():
        if tr_casefold(word_str) not in _TITLE_WORDS:
            canon_pool[word_str] += cnt

    pool_by_fold: dict[str, tuple[str, int]] = {}
    for word_str, cnt in canon_pool.most_common():
        key = _fold_i(word_str)
        if key not in pool_by_fold:
            pool_by_fold[key] = (word_str, cnt)

    def is_common_or_title(name: str) -> bool:
        cf = tr_casefold(name)
        if cf in _TITLE_WORDS or cf in _PARTICLES:
            return True
        low = tr_lower(name)
        cap_cnt = body_caps[name]
        low_cnt = body_lows[low]
        if low_cnt >= 3 and low_cnt >= cap_cnt * 0.25:
            return True
        if has_rich_body and cap_cnt == 0 and wordlist.frequency(low) >= 200:
            return True
        if not has_rich_body and wordlist.frequency(low) >= 15_000:
            return True
        return False

    def best_pool_match(fk: str, min_cnt: int, max_d: int, *, use_body_only: bool = False) -> tuple[str, int] | None:
        best: tuple[tuple[int, int], str, int] | None = None
        for bk, (bw, pool_cnt) in pool_by_fold.items():
            cnt = body_caps[bw] if use_body_only else pool_cnt
            if cnt < min_cnt or bk == fk or abs(len(bk) - len(fk)) > max_d:
                continue
            dist = 1 if _is_rn_m_single_edit(fk, bk) else Levenshtein.distance(fk, bk)
            if dist <= max_d:
                rank = (dist, -cnt)
                if best is None or rank < best[0]:
                    best = (rank, bw, cnt)
        return (best[1], best[2]) if best is not None else None

    resolved: dict[str, str] = {}
    for raw in raw_leads:
        stem = _strip_lead_core(raw)
        if len(stem) < 3 or tr_casefold(stem) in _PARTICLES or tr_casefold(stem) in _TITLE_WORDS:
            continue
        fk = _fold_i(stem)
        if fk in pool_by_fold:
            canon, _ = pool_by_fold[fk]
            if has_rich_body:
                own_cnt = body_caps[canon]
                # Serif OCR frequently merges "rn" into "m" (e.g. Karnus -> Kamus),
                # whereas a genuine "m" rarely splits into "rn" many times.
                rn_expanded = _best_rn_expansion(fk, pool_by_fold, body_caps, own_cnt)
                if rn_expanded is not None:
                    canon = rn_expanded
                else:
                    alt = best_pool_match(fk, min_cnt=max(5, own_cnt * 4), max_d=1, use_body_only=True)
                    if alt is not None:
                        rel = _edit_relation(fk, _fold_i(alt[0]))
                        if rel is not None and (rel[0] == 0 or abs(len(fk) - len(_fold_i(alt[0]))) == 1):
                            canon = alt[0]
            if not is_common_or_title(canon):
                resolved[tr_casefold(canon)] = canon
            continue
        is_garbled = (not stem.replace("-", "").replace(APOSTROPHE, "").isalpha()) or (
            not is_upper_word(stem) and not is_capitalized(stem) and "-" not in stem
        )
        if has_rich_body or is_garbled:
            max_d = 2 if (len(fk) >= 5 and (is_garbled or has_rich_body)) else 1
            min_cnt = 2 if has_rich_body else 1
            alt = best_pool_match(fk, min_cnt=min_cnt, max_d=max_d, use_body_only=has_rich_body)
            if alt is not None and (
                is_garbled or Levenshtein.distance(fk, _fold_i(alt[0])) == 1 or _is_rn_m_single_edit(fk, _fold_i(alt[0])) or alt[1] >= 5
            ):
                canon = alt[0]
                if not is_common_or_title(canon):
                    resolved[tr_casefold(canon)] = canon
                continue
        if stem.replace("-", "").replace(APOSTROPHE, "").isalpha():
            if is_upper_word(stem):
                canon = _title_from_all_caps(stem, wordlist)
            elif is_capitalized(stem) or (_is_upper_char(stem[0]) and "-" in stem):
                canon = stem
            else:
                continue
            if len(canon) >= 3 and "ıı" not in tr_lower(canon) and not is_common_or_title(canon):
                if has_rich_body:
                    continue
                resolved.setdefault(tr_casefold(canon), canon)

    if has_rich_body:
        for key in list(resolved):
            word_str = resolved[key]
            if body_caps[word_str] == 0 and any(
                other_key != key
                and body_caps[resolved[other_key]] > 0
                and Levenshtein.distance(_fold_i(word_str), _fold_i(resolved[other_key])) <= 1
                for other_key in resolved
            ):
                del resolved[key]

    result = sorted(resolved.values(), key=tr_casefold)
    if save:
        project.character_names = result
    return result


def match_character_name(stem: str, names: Iterable[str]) -> tuple[str, bool] | None:
    """Find the unique best single-edit match for ``stem`` in ``names``.

    Known OCR confusions (``q/g``, ``rn/m``, ``1/l``, ``i/l``, ``m/n``, ``o/0``, ``c/ç``,
    ``s/ş``, ``u/ü``, …) beat general Levenshtein-1 edits; an equal-priority tie returns
    ``None`` so ambiguous words are left untouched.
    """
    sf = tr_casefold(stem)
    folded_names = {tr_casefold(n): n for n in names if n}
    if sf in folded_names:
        return None
    if is_upper_word(stem) and _fold_i(stem) in {_fold_i(n) for n in folded_names.values()}:
        return None

    matches: list[tuple[int, bool, str]] = []
    for nf, canon in folded_names.items():
        if len(sf) == len(nf) + 1 and sf.startswith(nf) and sf[-1] in _GLUED_SINGLE_SUFFIX:
            continue
        rel = _edit_relation(sf, nf)
        if rel is None:
            continue
        priority, is_ocr = rel
        if min(len(sf), len(nf)) < MIN_NAME_LEN and not is_ocr:
            continue
        matches.append((priority, is_ocr, canon))

    if not matches:
        return None
    best_prio = min(item[0] for item in matches)
    best = [item for item in matches if item[0] == best_prio]
    if len(best) != 1:
        return None
    _, is_ocr, target = best[0]
    return target, is_ocr


def correct_project_names(
    project: Project,
    wordlist: WordList,
    *,
    suspicious_conf: float = DEFAULT_SUSPICIOUS_CONF,
    names: list[str] | None = None,
    before: dict[int, list[Line]] | None = None,
) -> NameCorrectionReport:
    """Correct capitalized, out-of-vocabulary words that are at edit distance 1 from a
    character name in ``project.character_names`` (preserving apostrophe suffixes and
    lowering ``word.conf`` below the suspicious threshold for user review). ``before``
    receives the old lines of every page that changes."""
    active_names = clean_character_names(project.character_names if names is None else names)
    report = NameCorrectionReport()
    if not active_names:
        return report

    exact_set = {tr_casefold(n) for n in active_names}
    exact_i_set = {_fold_i(n) for n in active_names}
    touched_pages: set[int] = set()

    for page in project.pages:
        if not page.lines or page.source_kind is SourceKind.DIGITAL:
            continue
        for line in page.lines:
            if line.role not in (LineRole.BODY, LineRole.CHAPTER_TITLE):
                continue
            last_idx = len(line.words) - 1
            for wi, word in enumerate(line.words):
                if word.source is Source.MANUAL:
                    continue
                if wi == last_idx and word.text.endswith("-"):
                    continue
                match = _CORE.match(word.text)
                if not match:
                    continue
                lead, core, trail = match.groups()
                if not core:
                    continue
                norm = _APOSTROPHE_VARIANTS.sub(APOSTROPHE, core)
                if tr_casefold(norm) in exact_set:
                    continue
                stem, suffix = norm, ""
                if APOSTROPHE in norm:
                    head, sep, tail = norm.rpartition(APOSTROPHE)
                    if head and tail and (_is_lower_char(tail[0]) or is_upper_word(norm)):
                        stem, suffix = head, sep + tail
                if len(stem) < 3 or _ROMAN.match(stem):
                    continue
                if not _is_upper_char(stem[0]):
                    continue
                if not all(c.isalpha() or c in "01-" + APOSTROPHE for c in stem):
                    continue
                sf = tr_casefold(stem)
                if sf in exact_set:
                    continue
                if is_upper_word(stem) and _fold_i(stem) in exact_i_set:
                    continue
                low = tr_lower(stem)
                if low in wordlist:
                    continue
                if is_upper_word(stem) and low.replace("ı", "i") in wordlist:
                    continue

                matched = match_character_name(stem, active_names)
                if matched is None:
                    continue
                target, is_ocr = matched
                if is_upper_word(stem) and sum(1 for c in stem if c.isalpha()) > 1:
                    replacement = tr_upper(target)
                else:
                    replacement = target
                new_text = lead + replacement + suffix + trail
                if new_text == word.text:
                    continue
                if before is not None and page.number not in before:
                    before[page.number] = copy.deepcopy(page.lines)
                old_text = word.text
                word.text = new_text
                word.conf = min(word.conf, suspicious_conf)
                touched_pages.add(page.number)
                report.corrections.append(
                    NameCorrection(
                        page_number=page.number,
                        line_id=line.id,
                        word_id=word.id,
                        old_text=old_text,
                        new_text=new_text,
                        matched_name=target,
                        distance=1,
                        is_ocr_confusion=is_ocr,
                    )
                )

    report.total_corrected = len(report.corrections)
    report.pages_touched = len(touched_pages)
    return report


_SENTENCE_END_RE = re.compile(r"[.!?…:][”\"'»)]*$")
_DIALOGUE_DASHES = frozenset("—–-")
_MID_SENTENCE_MIN_COUNT = 3
_MID_SENTENCE_PROPER_RATIO = 0.75
_SKIP_SAFE_ROLES = frozenset(
    {LineRole.HEADER, LineRole.FOOTER, LineRole.PAGE_NUMBER, LineRole.ORNAMENT}
)


def _strip_word_stem(text: str) -> str:
    """Strip outer punctuation and Turkish apostrophe suffixes (including ALL-CAPS suffixes)."""
    cleaned = _APOSTROPHE_VARIANTS.sub(APOSTROPHE, kindle_safe(text))
    match = _CORE.match(cleaned)
    core = match.group(2) if match else cleaned
    if APOSTROPHE in core:
        stem, _, suffix = core.partition(APOSTROPHE)
        if stem and suffix:
            return stem
    return core


@dataclass(frozen=True)
class SafeWordFilter:
    """O(1) lookup filter for words that should not be flagged as low-confidence/suspicious:
    character names, book/general term dictionary entries, and mid-sentence proper nouns
    appearing consistently >= 3 times in the book."""

    exact_keys: frozenset[str] = field(default_factory=frozenset)
    ascii_fold_keys: frozenset[str] = field(default_factory=frozenset)

    def is_known(self, text: str) -> bool:
        if not text:
            return False
        stem = _strip_word_stem(text)
        if not stem:
            return False
        cf = tr_casefold(stem)
        if cf in self.exact_keys:
            return True
        if is_upper_word(stem) and not any(ch in "ÇĞİÖŞÜ" for ch in stem):
            if _fold_i(stem) in self.ascii_fold_keys:
                return True
        return False

    def is_suspicious(self, word: Word, threshold: float) -> bool:
        if word.source is Source.MANUAL or word.conf >= threshold:
            return False
        return not self.is_known(word.text)


def _add_known_phrase(phrase: str, exact: set[str], ascii_fold: set[str]) -> None:
    cleaned = _APOSTROPHE_VARIANTS.sub(APOSTROPHE, " ".join(kindle_safe(phrase).split())).strip()
    if not cleaned:
        return
    parts = [p for p in re.split(r"[\s/]+", cleaned) if p]
    for token in ([cleaned] if len(parts) > 1 else []) + parts:
        stem = _strip_word_stem(token)
        if len(stem) < 2:
            continue
        cf = tr_casefold(stem)
        if cf in _PARTICLES:
            continue
        exact.add(cf)
        ascii_fold.add(_fold_i(stem))


def build_safe_word_filter(
    project: Project | None,
    terms: object | None = None,
) -> SafeWordFilter:
    """Build a ``SafeWordFilter`` from ``project.character_names``, ``project.book_terms``,
    optional general ``TermDictionary`` (``terms``), and proper nouns that appear
    consistently capitalized mid-sentence (>= 3 times, proper-noun ratio >= 0.75)."""
    exact: set[str] = set()
    ascii_fold: set[str] = set()

    if terms is not None:
        entries = getattr(terms, "entries", None)
        if entries:
            for entry in entries:
                correct = getattr(entry, "right", "") or getattr(entry, "correct", "")
                if correct:
                    _add_known_phrase(str(correct), exact, ascii_fold)
        else:
            names_attr = getattr(terms, "names", None)
            if names_attr:
                for name in names_attr:
                    _add_known_phrase(str(name), exact, ascii_fold)

    if project is None:
        return SafeWordFilter(frozenset(exact), frozenset(ascii_fold))

    for name in project.character_names:
        _add_known_phrase(name, exact, ascii_fold)

    for raw in project.book_terms:
        if isinstance(raw, dict):
            correct = str(raw.get("dogru", "")).strip()
            if correct:
                _add_known_phrase(correct, exact, ascii_fold)

    mid_cap_counts: Counter[str] = Counter()
    lower_counts: Counter[str] = Counter()
    _tr_casefold = tr_casefold
    _strip_chars = ".,;:!?\"'“”‘’()[]{}—–-…«»"
    _end_punct = frozenset(".!?…:")

    for page in project.pages:
        if page.status is PageStatus.NEW or not page.lines:
            continue
        prev_ended_sentence = True
        for line in page.lines:
            if line.role in _SKIP_SAFE_ROLES or not line.words:
                continue
            if line.role is LineRole.CHAPTER_TITLE:
                prev_ended_sentence = True
                continue
            if line.para_start is ParaStart.FORCED_ON:
                prev_ended_sentence = True
            for wi, word in enumerate(line.words):
                txt = word.text
                if not txt:
                    continue
                first_ch = txt[0]
                at_sentence_start = prev_ended_sentence or (wi == 0 and first_ch in _DIALOGUE_DASHES)
                # Fast punctuation + apostrophe stripping without regex/NFKC per word
                core = txt.strip(_strip_chars)
                if len(core) >= 3:
                    apos_idx = core.find(APOSTROPHE)
                    if apos_idx == -1:
                        apos_idx = core.find("'")
                    stem = core[:apos_idx] if apos_idx > 0 else core
                    if len(stem) >= 3 and (stem.isalpha() or ("-" in stem and stem.replace("-", "").isalpha())):
                        s0 = stem[0]
                        if s0.islower():
                            if stem.islower():
                                lower_counts[_tr_casefold(stem)] += 1
                        elif not at_sentence_start and not stem.isupper() and not _ROMAN.match(stem):
                            mid_cap_counts[_tr_casefold(stem)] += 1
                # Update sentence-end state for next word
                last_ch = txt[-1]
                if txt in _DIALOGUE_DASHES:
                    prev_ended_sentence = True
                elif last_ch in _end_punct:
                    prev_ended_sentence = True
                elif last_ch in "”\"'»)":
                    stripped_q = txt.rstrip("”\"'»)")
                    prev_ended_sentence = bool(stripped_q) and stripped_q[-1] in _end_punct
                else:
                    prev_ended_sentence = False

    for key, cap_cnt in mid_cap_counts.items():
        if cap_cnt < _MID_SENTENCE_MIN_COUNT:
            continue
        low_cnt = lower_counts.get(key, 0)
        if cap_cnt / (cap_cnt + low_cnt) >= _MID_SENTENCE_PROPER_RATIO:
            exact.add(key)
            ascii_fold.add(_fold_i(key))

    return SafeWordFilter(frozenset(exact), frozenset(ascii_fold))
