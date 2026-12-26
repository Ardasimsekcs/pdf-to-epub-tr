from __future__ import annotations

import argparse
import json
import re
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pymupdf  # noqa: E402
from rapidfuzz.distance import Levenshtein  # noqa: E402

from epubarchiver import project_store  # noqa: E402
from epubarchiver.models import LineRole, Page, ProjectSettings, Style, StyleStatus, Word  # noqa: E402
from epubarchiver.pipeline import PageProcessor, display_image, load_language_resources  # noqa: E402
from epubarchiver.style_detector import detect_page_styles  # noqa: E402
from epubarchiver.turkish import kindle_safe  # noqa: E402
from tools.measure_accuracy import Reference, book_slug, find_references  # noqa: E402

_TAG_SPLIT = re.compile(r"(</?[ib]>)")
_SKIP_ROLES = {LineRole.ORNAMENT, LineRole.DROPCAP}
_MARGIN_ROLES = {LineRole.HEADER, LineRole.FOOTER, LineRole.PAGE_NUMBER}


@dataclass
class StyleCounts:
    tp: int = 0
    fp: int = 0
    fn: int = 0

    def add(self, other: StyleCounts) -> None:
        self.tp += other.tp
        self.fp += other.fp
        self.fn += other.fn

    @property
    def precision(self) -> float:
        denom = self.tp + self.fp
        return self.tp / denom if denom else 1.0

    @property
    def recall(self) -> float:
        denom = self.tp + self.fn
        return self.tp / denom if denom else 1.0

    @property
    def f1(self) -> float:
        p, r = self.precision, self.recall
        return 2 * p * r / (p + r) if (p + r) else 0.0

    def to_dict(self) -> dict[str, int | float]:
        return {
            "tp": self.tp,
            "fp": self.fp,
            "fn": self.fn,
            "precision": round(self.precision, 4),
            "recall": round(self.recall, 4),
            "f1": round(self.f1, 4),
        }


@dataclass
class PageStyleScore:
    book: str
    page: str
    words: int
    italic: StyleCounts
    bold: StyleCounts
    bold_content: StyleCounts
    italic_approved: StyleCounts
    bold_approved: StyleCounts
    bold_content_approved: StyleCounts
    seconds: float
    errors: list[str]


def parse_truth_chars(text: str) -> tuple[str, list[Style]]:
    """Parse ``<i>``/``<b>`` markup into normalized text and a Style per character."""
    chars: list[str] = []
    styles: list[Style] = []
    italic = False
    bold = False
    for tok in _TAG_SPLIT.split(text):
        if tok == "<i>":
            italic = True
        elif tok == "</i>":
            italic = False
        elif tok == "<b>":
            bold = True
        elif tok == "</b>":
            bold = False
        else:
            st = (
                Style.BOLD_ITALIC
                if italic and bold
                else Style.ITALIC
                if italic
                else Style.BOLD
                if bold
                else Style.NORMAL
            )
            cleaned = kindle_safe(tok).replace("...", "…")
            for ch in cleaned:
                if ch.isspace():
                    if chars and chars[-1] != " ":
                        chars.append(" ")
                        styles.append(Style.NORMAL)
                else:
                    chars.append(ch)
                    styles.append(st)
    if chars and chars[-1] == " ":
        chars.pop()
        styles.pop()
    return "".join(chars), styles


def align_truth_words(truth_text: str, page: Page) -> list[tuple[Word, LineRole, Style]]:
    """Align OCR words on ``page`` to ground-truth character spans via Levenshtein opcodes."""
    t_str, t_styles = parse_truth_chars(truth_text)
    ocr_items: list[tuple[Word, LineRole, str]] = []
    for line in page.lines:
        if line.role in _SKIP_ROLES:
            continue
        for word in line.words:
            cleaned = kindle_safe(word.text).replace("...", "…").strip()
            if cleaned:
                ocr_items.append((word, line.role, cleaned))

    o_chars: list[str] = []
    o_word_idx: list[int] = []
    for wi, (_, _, cleaned) in enumerate(ocr_items):
        if o_chars:
            o_chars.append(" ")
            o_word_idx.append(-1)
        for ch in cleaned:
            o_chars.append(ch)
            o_word_idx.append(wi)
    o_str = "".join(o_chars)

    all_votes: list[dict[Style, int]] = [{} for _ in ocr_items]
    alnum_votes: list[dict[Style, int]] = [{} for _ in ocr_items]
    for op in Levenshtein.opcodes(t_str, o_str):
        if op.tag == "equal":
            for ti, oi in zip(range(op.src_start, op.src_end), range(op.dest_start, op.dest_end)):
                wi = o_word_idx[oi]
                if wi >= 0:
                    st = t_styles[ti]
                    all_votes[wi][st] = all_votes[wi].get(st, 0) + 1
                    if o_str[oi].isalnum():
                        alnum_votes[wi][st] = alnum_votes[wi].get(st, 0) + 1
        elif op.tag == "replace":
            non_space = [t_styles[ti] for ti in range(op.src_start, op.src_end) if t_str[ti] != " "]
            st = max(set(non_space), key=non_space.count) if non_space else Style.NORMAL
            for oi in range(op.dest_start, op.dest_end):
                wi = o_word_idx[oi]
                if wi >= 0:
                    all_votes[wi][st] = all_votes[wi].get(st, 0) + 1
                    if o_str[oi].isalnum():
                        alnum_votes[wi][st] = alnum_votes[wi].get(st, 0) + 1

    aligned: list[tuple[Word, LineRole, Style]] = []
    for wi, (word, role, _) in enumerate(ocr_items):
        votes = alnum_votes[wi] or all_votes[wi]
        st = max(votes, key=lambda s: votes[s]) if votes else Style.NORMAL
        aligned.append((word, role, st))
    return aligned


def _has_italic(style: Style) -> bool:
    return style in (Style.ITALIC, Style.BOLD_ITALIC)


def _has_bold(style: Style) -> bool:
    return style in (Style.BOLD, Style.BOLD_ITALIC)


def _load_projects(projects_dir: Path | None) -> dict[str, tuple[int, dict[tuple[int, str], Page]]]:
    loaded: dict[str, tuple[int, dict[tuple[int, str], Page]]] = {}
    if projects_dir is None or not projects_dir.is_dir():
        return loaded
    for path in sorted(projects_dir.glob("*.epubproje.json")):
        project = project_store.load(path).project
        slug = book_slug(Path(project.pdf_path).stem)
        pages = {(p.pdf_index, p.half.value): p for p in project.pages}
        loaded[slug] = (project.settings.dpi, pages)
    return loaded


def evaluate(refs: list[Reference], projects_dir: Path | None, dpi: int) -> list[PageStyleScore]:
    preloaded = _load_projects(projects_dir)
    wordlist = terms = None
    docs: dict[Path, pymupdf.Document] = {}
    scores: list[PageStyleScore] = []
    try:
        for ref in refs:
            if ref.pdf not in docs:
                docs[ref.pdf] = pymupdf.open(ref.pdf)
            doc = docs[ref.pdf]

            page: Page | None = None
            page_dpi = dpi
            if ref.slug in preloaded:
                page_dpi, pages = preloaded[ref.slug]
                page = pages.get((ref.ref.pdf_index, ref.ref.half.value))
            if page is None:
                if wordlist is None or terms is None:
                    wordlist, terms = load_language_resources()
                processor = PageProcessor(doc, ProjectSettings(dpi=dpi), wordlist, terms)
                page = processor.process(ref.ref, number=1)

            start = time.perf_counter()
            image = display_image(doc, ref.ref, page_dpi, None, page.deskew_angle)
            detect_page_styles(page, image, overwrite_decided=True, auto_approve=True)
            elapsed = time.perf_counter() - start

            aligned = align_truth_words(ref.path.read_text(encoding="utf-8"), page)
            it_counts = StyleCounts()
            bd_counts = StyleCounts()
            bd_content = StyleCounts()
            it_approved = StyleCounts()
            bd_approved = StyleCounts()
            bd_content_approved = StyleCounts()
            errors: list[str] = []

            for word, role, truth in aligned:
                approved_style = word.style if word.style_status is StyleStatus.APPROVED else Style.NORMAL

                t_it, p_it, a_it = _has_italic(truth), _has_italic(word.style), _has_italic(approved_style)
                if t_it and p_it:
                    it_counts.tp += 1
                elif not t_it and p_it:
                    it_counts.fp += 1
                    errors.append(f"FP-I {word.text} ({role.value}, {word.style_status.value})")
                elif t_it and not p_it:
                    it_counts.fn += 1
                    errors.append(f"FN-I {word.text} ({role.value})")

                if t_it and a_it:
                    it_approved.tp += 1
                elif not t_it and a_it:
                    it_approved.fp += 1
                elif t_it and not a_it:
                    it_approved.fn += 1
                    if p_it:
                        errors.append(f"PENDING-I {word.text} ({role.value})")

                t_bd, p_bd, a_bd = _has_bold(truth), _has_bold(word.style), _has_bold(approved_style)
                if t_bd and p_bd:
                    bd_counts.tp += 1
                    if role not in _MARGIN_ROLES:
                        bd_content.tp += 1
                elif not t_bd and p_bd:
                    bd_counts.fp += 1
                    errors.append(f"FP-B {word.text} ({role.value}, {word.style_status.value})")
                    if role not in _MARGIN_ROLES:
                        bd_content.fp += 1
                elif t_bd and not p_bd:
                    bd_counts.fn += 1
                    errors.append(f"FN-B {word.text} ({role.value})")
                    if role not in _MARGIN_ROLES:
                        bd_content.fn += 1

                if t_bd and a_bd:
                    bd_approved.tp += 1
                    if role not in _MARGIN_ROLES:
                        bd_content_approved.tp += 1
                elif not t_bd and a_bd:
                    bd_approved.fp += 1
                    if role not in _MARGIN_ROLES:
                        bd_content_approved.fp += 1
                elif t_bd and not a_bd:
                    bd_approved.fn += 1
                    if role not in _MARGIN_ROLES:
                        bd_content_approved.fn += 1
                    if p_bd:
                        errors.append(f"PENDING-B {word.text} ({role.value})")

            scores.append(
                PageStyleScore(
                    book=ref.slug,
                    page=ref.label,
                    words=len(aligned),
                    italic=it_counts,
                    bold=bd_counts,
                    bold_content=bd_content,
                    italic_approved=it_approved,
                    bold_approved=bd_approved,
                    bold_content_approved=bd_content_approved,
                    seconds=round(elapsed, 2),
                    errors=errors,
                )
            )
    finally:
        for doc in docs.values():
            doc.close()
    return scores


def _fmt_counts(c: StyleCounts) -> str:
    if c.tp == 0 and c.fp == 0 and c.fn == 0:
        return "   —   /   —   /   —   (0/0/0)"
    return f"{c.precision:6.1%} / {c.recall:6.1%} / {c.f1:6.1%} ({c.tp}/{c.fp}/{c.fn})"


def format_report(scores: list[PageStyleScore], details: bool = False) -> str:
    n_pages = len(scores)
    lines = [
        "Sayfa bazında — TESPİT (word.style) (İsabet / Kapsama / F1 (TP/FP/FN)):",
        f"{'sayfa':40} {'sn':>5}  {'İTALİK (tespit)':34}  {'KALIN (tespit, tümü)':34}",
    ]
    total_it = StyleCounts()
    total_bd = StyleCounts()
    total_bd_content = StyleCounts()
    total_it_app = StyleCounts()
    total_bd_app = StyleCounts()
    total_bd_content_app = StyleCounts()
    by_book_it: dict[str, StyleCounts] = {}
    by_book_bd: dict[str, StyleCounts] = {}
    by_book_it_app: dict[str, StyleCounts] = {}
    by_book_bd_app: dict[str, StyleCounts] = {}

    for s in scores:
        lines.append(f"{s.page:40} {s.seconds:5.2f}  {_fmt_counts(s.italic):34}  {_fmt_counts(s.bold):34}")
        total_it.add(s.italic)
        total_bd.add(s.bold)
        total_bd_content.add(s.bold_content)
        total_it_app.add(s.italic_approved)
        total_bd_app.add(s.bold_approved)
        total_bd_content_app.add(s.bold_content_approved)
        by_book_it.setdefault(s.book, StyleCounts()).add(s.italic)
        by_book_bd.setdefault(s.book, StyleCounts()).add(s.bold)
        by_book_it_app.setdefault(s.book, StyleCounts()).add(s.italic_approved)
        by_book_bd_app.setdefault(s.book, StyleCounts()).add(s.bold_approved)
        if details and s.errors:
            for err in s.errors:
                lines.append(f"    {err}")

    lines += [
        "",
        "Sayfa bazında — ONAYLI (APPROVED / EPUB) (İsabet / Kapsama / F1 (TP/FP/FN)):",
        f"{'sayfa':40} {'':5}  {'İTALİK (onaylı)':34}  {'KALIN (onaylı, gövde+başlık)':34}",
    ]
    for s in scores:
        lines.append(f"{s.page:40} {'':5}  {_fmt_counts(s.italic_approved):34}  {_fmt_counts(s.bold_content_approved):34}")

    lines += ["", "Kitap bazında (TESPİT):"]
    for book in sorted(by_book_it):
        lines.append(f"{book:40}        {_fmt_counts(by_book_it[book]):34}  {_fmt_counts(by_book_bd[book]):34}")

    lines += ["", "Kitap bazında (ONAYLI):"]
    for book in sorted(by_book_it_app):
        lines.append(f"{book:40}        {_fmt_counts(by_book_it_app[book]):34}  {_fmt_counts(by_book_bd_app[book]):34}")

    lines += [
        "",
        f"{f'TOPLAM TESPİT ({n_pages} sayfa)':40}        {_fmt_counts(total_it):34}  {_fmt_counts(total_bd):34}",
        f"{'TOPLAM TESPİT KALIN (gövde+başlık)':40}        {'':34}  {_fmt_counts(total_bd_content):34}",
        f"{f'TOPLAM ONAYLI ({n_pages} sayfa)':40}        {_fmt_counts(total_it_app):34}  {_fmt_counts(total_bd_app):34}",
        f"{'TOPLAM ONAYLI KALIN (gövde+başlık)':40}        {'':34}  {_fmt_counts(total_bd_content_app):34}",
    ]
    return "\n".join(lines)


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="samples/dogru/ altındaki <i> ve <b> etiketlerine göre stil tespit doğruluğunu ölçer.")
    parser.add_argument("--samples", type=Path, default=ROOT / "samples")
    parser.add_argument("--dogru", type=Path, default=None, help="Referans klasörü (varsayılan: <samples>/dogru)")
    parser.add_argument("--projeler", type=Path, default=ROOT / "build" / "kitaplar", help="Önceden taranmış .epubproje.json klasörü")
    parser.add_argument("--dpi", type=int, default=300)
    parser.add_argument("--kitap", default=None, help="Yalnızca bu kısa adla başlayan kitaplar")
    parser.add_argument("--detay", action="store_true", help="Sayfa bazında FP/FN kelimelerini listele")
    parser.add_argument("--json", type=Path, default=None)
    args = parser.parse_args()

    truth_dir = args.dogru or args.samples / "dogru"
    refs = find_references(args.samples, truth_dir)
    if args.kitap:
        refs = [r for r in refs if r.slug.startswith(args.kitap)]
    if not refs:
        sys.exit(f"Referans sayfa bulunamadı: {truth_dir}")

    scores = evaluate(refs, args.projeler, args.dpi)
    print(format_report(scores, details=args.detay))

    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        total_it, total_bd, total_bd_c = StyleCounts(), StyleCounts(), StyleCounts()
        total_it_a, total_bd_a, total_bd_ca = StyleCounts(), StyleCounts(), StyleCounts()
        for s in scores:
            total_it.add(s.italic)
            total_bd.add(s.bold)
            total_bd_c.add(s.bold_content)
            total_it_a.add(s.italic_approved)
            total_bd_a.add(s.bold_approved)
            total_bd_ca.add(s.bold_content_approved)
        payload = {
            "total_italic": total_it.to_dict(),
            "total_bold": total_bd.to_dict(),
            "total_bold_content": total_bd_c.to_dict(),
            "total_italic_approved": total_it_a.to_dict(),
            "total_bold_approved": total_bd_a.to_dict(),
            "total_bold_content_approved": total_bd_ca.to_dict(),
            "pages": [
                {
                    "book": s.book,
                    "page": s.page,
                    "words": s.words,
                    "seconds": s.seconds,
                    "italic": s.italic.to_dict(),
                    "bold": s.bold.to_dict(),
                    "bold_content": s.bold_content.to_dict(),
                    "italic_approved": s.italic_approved.to_dict(),
                    "bold_approved": s.bold_approved.to_dict(),
                    "bold_content_approved": s.bold_content_approved.to_dict(),
                }
                for s in scores
            ],
        }
        args.json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
