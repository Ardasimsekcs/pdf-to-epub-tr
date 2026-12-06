from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from epubarchiver import project_store  # noqa: E402
from epubarchiver.models import Page  # noqa: E402
from epubarchiver.names import (  # noqa: E402
    correct_project_names,
    extract_character_names,
    find_dramatis_personae_pages,
)
from epubarchiver.paths import resource_path  # noqa: E402
from epubarchiver.turkish import WordList  # noqa: E402
from tools.measure_accuracy import Reference, find_references, lines_text, score  # noqa: E402


@dataclass
class RefComparison:
    book: str
    page: str
    ref_chars: int
    before_char_errors: int
    after_char_errors: int
    ref_words: int
    before_word_errors: int
    after_word_errors: int

    @property
    def before_cer(self) -> float:
        return self.before_char_errors / self.ref_chars if self.ref_chars else 0.0

    @property
    def after_cer(self) -> float:
        return self.after_char_errors / self.ref_chars if self.ref_chars else 0.0

    @property
    def before_wer(self) -> float:
        return self.before_word_errors / self.ref_words if self.ref_words else 0.0

    @property
    def after_wer(self) -> float:
        return self.after_word_errors / self.ref_words if self.ref_words else 0.0


@dataclass
class BookSummary:
    name: str
    total_pages: int
    dp_pages: list[int]
    extracted_count: int
    extracted_names: list[str]
    corrected_words: int
    pages_touched: int
    ocr_confusion_fixes: int
    general_l1_fixes: int
    top_pairs: list[tuple[str, str, int, bool]] = field(default_factory=list)


def _match_book_refs(project_stem: str, refs: list[Reference]) -> list[Reference]:
    slug = project_stem.removesuffix(".epubproje")
    return [ref for ref in refs if ref.slug == slug or ref.slug.startswith(slug + "_")]


def _page_by_ref(pages: list[Page]) -> dict[tuple[int, str], Page]:
    return {(page.pdf_index, page.half.value): page for page in pages}


def measure_books(
    books_dir: Path,
    samples_dir: Path | None = None,
    truth_dir: Path | None = None,
    top: int = 15,
) -> tuple[list[BookSummary], list[RefComparison]]:
    wordlist = WordList.load(resource_path("tr_kelimeler.txt"))
    refs: list[Reference] = []
    if samples_dir is not None and samples_dir.is_dir():
        td = truth_dir or (samples_dir / "dogru")
        if td.is_dir():
            refs = find_references(samples_dir, td)

    summaries: list[BookSummary] = []
    comparisons: list[RefComparison] = []

    for project_path in sorted(books_dir.glob("*.epubproje.json")):
        loaded = project_store.load(project_path, verify_hash=False)
        project = loaded.project
        book_refs = _match_book_refs(project_path.stem, refs)
        by_ref = _page_by_ref(project.pages)

        before_scores: dict[str, tuple[int, int, int, int]] = {}
        for ref in book_refs:
            page = by_ref.get((ref.ref.pdf_index, ref.ref.half.value))
            if page is None:
                continue
            truth = ref.path.read_text(encoding="utf-8")
            before_scores[ref.label] = score(truth, lines_text(page.lines))

        dp_pages = [page.number for page in find_dramatis_personae_pages(project)]
        extracted = extract_character_names(project, wordlist)
        report = correct_project_names(project, wordlist)

        pair_counts: Counter[tuple[str, str, bool]] = Counter()
        for corr in report.corrections:
            pair_counts[(corr.old_text, corr.new_text, corr.is_ocr_confusion)] += 1
        ocr_fixes = sum(1 for c in report.corrections if c.is_ocr_confusion)
        l1_fixes = report.total_corrected - ocr_fixes
        top_pairs = [(old, new, cnt, is_ocr) for (old, new, is_ocr), cnt in pair_counts.most_common(top)]

        summaries.append(
            BookSummary(
                name=project_path.name,
                total_pages=len(project.pages),
                dp_pages=dp_pages,
                extracted_count=len(extracted),
                extracted_names=extracted,
                corrected_words=report.total_corrected,
                pages_touched=report.pages_touched,
                ocr_confusion_fixes=ocr_fixes,
                general_l1_fixes=l1_fixes,
                top_pairs=top_pairs,
            )
        )

        for ref in book_refs:
            if ref.label not in before_scores:
                continue
            page = by_ref[(ref.ref.pdf_index, ref.ref.half.value)]
            truth = ref.path.read_text(encoding="utf-8")
            after_ce, rc, after_we, rw = score(truth, lines_text(page.lines))
            before_ce, _, before_we, _ = before_scores[ref.label]
            comparisons.append(
                RefComparison(
                    book=ref.slug,
                    page=ref.label,
                    ref_chars=rc,
                    before_char_errors=before_ce,
                    after_char_errors=after_ce,
                    ref_words=rw,
                    before_word_errors=before_we,
                    after_word_errors=after_we,
                )
            )

    return summaries, comparisons


def format_report(summaries: list[BookSummary], comparisons: list[RefComparison]) -> str:
    out = ["Kitap bazında Dramatis Personae çıkarımı ve özel ad düzeltmesi:"]
    out.append(f"{'kitap':34} {'sayfa':>5} {'DP':>14} {'ad':>4} {'düzeltilen':>10} {'etk.syf':>7} {'OCR/L1':>9}")
    total_names = 0
    total_fixed = 0
    total_pages_touched = 0
    for s in summaries:
        dp_str = ",".join(map(str, s.dp_pages)) if s.dp_pages else "-"
        out.append(
            f"{s.name:34} {s.total_pages:5d} {dp_str:>14} {s.extracted_count:4d} "
            f"{s.corrected_words:10d} {s.pages_touched:7d} {s.ocr_confusion_fixes:>4d}/{s.general_l1_fixes:<4d}"
        )
        total_names += s.extracted_count
        total_fixed += s.corrected_words
        total_pages_touched += s.pages_touched
    out.append(f"{'TOPLAM':34} {'':5} {'':14} {total_names:4d} {total_fixed:10d} {total_pages_touched:7d}")

    for s in summaries:
        if not s.top_pairs:
            continue
        out.append(f"\n{s.name} — en sık düzeltmeler:")
        for old, new, cnt, is_ocr in s.top_pairs:
            tag = "OCR" if is_ocr else "L1 "
            out.append(f"  [{tag}] {old:22} → {new:22} x{cnt}")

    if comparisons:
        out.append("\nReferans sayfalar — Önce / Sonra CER ve WER:")
        out.append(f"{'sayfa':42} {'Önce CER':>9} {'Sonra CER':>10} {'Önce WER':>9} {'Sonra WER':>10}")
        tot_rc = tot_bce = tot_ace = tot_rw = tot_bwe = tot_awe = 0
        for c in comparisons:
            out.append(
                f"{c.page:42} {c.before_cer:9.2%} {c.after_cer:10.2%} {c.before_wer:9.2%} {c.after_wer:10.2%}"
            )
            tot_rc += c.ref_chars
            tot_bce += c.before_char_errors
            tot_ace += c.after_char_errors
            tot_rw += c.ref_words
            tot_bwe += c.before_word_errors
            tot_awe += c.after_word_errors
        bcer = tot_bce / tot_rc if tot_rc else 0.0
        acer = tot_ace / tot_rc if tot_rc else 0.0
        bwer = tot_bwe / tot_rw if tot_rw else 0.0
        awer = tot_awe / tot_rw if tot_rw else 0.0
        out.append(
            f"{'TOPLAM (' + str(len(comparisons)) + ' sayfa)':42} {bcer:9.4%} {acer:10.4%} {bwer:9.4%} {awer:10.4%}"
        )
    return "\n".join(out)


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(
        description="Örnek kitaplarda Dramatis Personae çıkarımı ve özel ad düzeltme etkisini ölçer."
    )
    parser.add_argument("--books", type=Path, default=ROOT / "build" / "kitaplar")
    parser.add_argument("--samples", type=Path, default=ROOT / "samples")
    parser.add_argument("--dogru", type=Path, default=None)
    parser.add_argument("--top", type=int, default=15)
    parser.add_argument("--json", type=Path, default=None)
    args = parser.parse_args()

    if not args.books.is_dir():
        sys.exit(f"Proje klasörü bulunamadı: {args.books}")
    summaries, comparisons = measure_books(args.books, args.samples, args.dogru, args.top)
    if not summaries:
        sys.exit(f"Proje dosyası bulunamadı: {args.books}")
    print(format_report(summaries, comparisons))
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "books": [asdict(s) for s in summaries],
            "references": [asdict(c) for c in comparisons],
        }
        with args.json.open("w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
