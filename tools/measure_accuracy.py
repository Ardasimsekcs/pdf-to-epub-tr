from __future__ import annotations

import argparse
import json
import re
import sys
import time
import unicodedata
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pymupdf  # noqa: E402
from rapidfuzz.distance import Levenshtein  # noqa: E402

from epubarchiver.models import Line, PageHalf, ProjectSettings, SourceKind  # noqa: E402
from epubarchiver.ocr import create_engine  # noqa: E402
from epubarchiver.pipeline import PageProcessor, PageRef, load_language_resources  # noqa: E402
from epubarchiver.turkish import kindle_risky_chars, kindle_safe, tr_lower  # noqa: E402

_ASCII_FOLD = str.maketrans({"ı": "i", "ğ": "g", "ş": "s", "ç": "c", "ö": "o", "ü": "u", "â": "a", "î": "i", "û": "u"})
_REF_NAME = re.compile(r"^(?P<slug>.+)_s(?P<page>\d{3,4})(?P<half>[LR]?)$")
_TAGS = re.compile(r"</?[ib]>")
SOURCES = ("ocr", "ocr_ham", "textlayer")


def book_slug(name: str) -> str:
    folded = tr_lower(unicodedata.normalize("NFC", name)).translate(_ASCII_FOLD)
    folded = unicodedata.normalize("NFKD", folded).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"_+", "_", re.sub(r"[^a-z0-9]", "_", folded)).strip("_")


def normalize_for_compare(text: str) -> str:
    text = kindle_safe(_TAGS.sub("", text)).replace("...", "…")
    return " ".join(text.split())


def lines_text(lines: list[Line]) -> str:
    return "\n".join(line.plain_text() for line in lines)


@dataclass
class PageScore:
    book: str
    page: str
    source: str
    cer: float
    wer: float
    ref_chars: int
    char_errors: int
    ref_words: int
    word_errors: int
    seconds: float
    kindle_risky: int
    extra: dict[str, float | bool] = field(default_factory=dict)


def score(reference: str, hypothesis: str) -> tuple[int, int, int, int]:
    ref, hyp = normalize_for_compare(reference), normalize_for_compare(hypothesis)
    ref_words, hyp_words = ref.split(), hyp.split()
    return Levenshtein.distance(ref, hyp), len(ref), Levenshtein.distance(ref_words, hyp_words), len(ref_words)


def char_confusions(reference: str, hypothesis: str) -> Counter[tuple[str, str]]:
    ref, hyp = normalize_for_compare(reference), normalize_for_compare(hypothesis)
    counts: Counter[tuple[str, str]] = Counter()
    for op in Levenshtein.editops(ref, hyp):
        if op.tag == "replace":
            counts[(ref[op.src_pos], hyp[op.dest_pos])] += 1
        elif op.tag == "delete":
            counts[(ref[op.src_pos], "")] += 1
        else:
            counts[("", hyp[op.dest_pos])] += 1
    return counts


def word_errors(reference: str, hypothesis: str) -> Counter[tuple[str, str]]:
    ref, hyp = normalize_for_compare(reference).split(), normalize_for_compare(hypothesis).split()
    counts: Counter[tuple[str, str]] = Counter()
    for op in Levenshtein.opcodes(ref, hyp):
        if op.tag == "equal":
            continue
        counts[(" ".join(ref[op.src_start : op.src_end]), " ".join(hyp[op.dest_start : op.dest_end]))] += 1
    return counts


@dataclass
class Reference:
    path: Path
    slug: str
    pdf: Path
    ref: PageRef

    @property
    def label(self) -> str:
        return self.path.stem


def find_references(samples: Path, truth_dir: Path) -> list[Reference]:
    pdfs = {book_slug(p.stem): p for p in samples.glob("*.pdf")}
    found: list[Reference] = []
    for path in sorted(truth_dir.glob("*.txt")):
        match = _REF_NAME.match(path.stem)
        if not match:
            continue
        slug = match["slug"]
        if slug not in pdfs:
            print(f"uyarı: {path.name} için PDF bulunamadı", file=sys.stderr)
            continue
        half = {"L": PageHalf.LEFT, "R": PageHalf.RIGHT}.get(match["half"], PageHalf.FULL)
        found.append(Reference(path, slug, pdfs[slug], PageRef(int(match["page"]) - 1, half)))
    return found


def measure(refs: list[Reference], sources: list[str], psm: int, dpi: int) -> tuple[list[PageScore], dict[str, Counter], dict[str, Counter]]:
    wordlist, terms = load_language_resources()
    settings = ProjectSettings(dpi=dpi, ocr_options={"psm": psm})
    engine = create_engine(settings.ocr_engine, settings.ocr_options, settings.reread_conf_threshold) if {"ocr", "ocr_ham"} & set(sources) else None
    scores: list[PageScore] = []
    confusions: dict[str, Counter] = {s: Counter() for s in sources}
    words: dict[str, Counter] = {s: Counter() for s in sources}
    docs: dict[Path, pymupdf.Document] = {}
    try:
        for ref in refs:
            if ref.pdf not in docs:
                docs[ref.pdf] = pymupdf.open(ref.pdf)
            doc = docs[ref.pdf]
            processor = PageProcessor(doc, settings, wordlist, terms, engine=engine)
            truth = ref.path.read_text(encoding="utf-8")
            hypotheses: dict[str, tuple[str, float, dict[str, float | bool]]] = {}
            if engine is not None:
                start = time.perf_counter()
                image, _ = processor.page_image(ref.ref)
                raw, angle = processor.recognize(image)
                ocr_seconds = time.perf_counter() - start
                raw_text = lines_text(raw)
                post_text = lines_text(processor.post.process_lines(raw))
                hypotheses["ocr_ham"] = (raw_text, ocr_seconds, {"deskew": angle})
                hypotheses["ocr"] = (post_text, ocr_seconds, {"deskew": angle})
            if "textlayer" in sources:
                start = time.perf_counter()
                _, split = processor.page_image(ref.ref)
                layer = processor.read_text_layer(ref.ref, split)
                correct = layer.source_kind is not SourceKind.DIGITAL
                text = lines_text(processor.post.process_lines(layer.lines, correct=correct))
                hypotheses["textlayer"] = (text, time.perf_counter() - start, {"valid_ratio": round(layer.valid_ratio, 3), "usable": layer.usable})
            for source in sources:
                hyp, seconds, extra = hypotheses[source]
                ce, rc, we, rw = score(truth, hyp)
                scores.append(
                    PageScore(
                        book=ref.slug,
                        page=ref.label,
                        source=source,
                        cer=ce / rc if rc else 0.0,
                        wer=we / rw if rw else 0.0,
                        ref_chars=rc,
                        char_errors=ce,
                        ref_words=rw,
                        word_errors=we,
                        seconds=round(seconds, 2),
                        kindle_risky=len(kindle_risky_chars(hyp)),
                        extra=extra,
                    )
                )
                confusions[source].update(char_confusions(truth, hyp))
                words[source].update(word_errors(truth, hyp))
    finally:
        for doc in docs.values():
            doc.close()
    return scores, confusions, words


def aggregate(scores: list[PageScore]) -> dict[tuple[str, str], dict[str, float]]:
    totals: dict[tuple[str, str], dict[str, float]] = {}
    for s in scores:
        for key in ((s.book, s.source), ("TOPLAM", s.source)):
            t = totals.setdefault(key, {"char_errors": 0, "ref_chars": 0, "word_errors": 0, "ref_words": 0, "pages": 0})
            t["char_errors"] += s.char_errors
            t["ref_chars"] += s.ref_chars
            t["word_errors"] += s.word_errors
            t["ref_words"] += s.ref_words
            t["pages"] += 1
    for t in totals.values():
        t["cer"] = t["char_errors"] / t["ref_chars"] if t["ref_chars"] else 0.0
        t["wer"] = t["word_errors"] / t["ref_words"] if t["ref_words"] else 0.0
    return totals


def _show(ch: str) -> str:
    return "∅" if ch == "" else ("␣" if ch == " " else ch)


def report(scores: list[PageScore], confusions: dict[str, Counter], words: dict[str, Counter], top: int) -> str:
    out = ["Sayfa bazında:", f"{'sayfa':42} {'kaynak':10} {'CER':>7} {'WER':>7} {'sn':>6}  ek"]
    for s in scores:
        extra = " ".join(f"{k}={v}" for k, v in s.extra.items())
        out.append(f"{s.page:42} {s.source:10} {s.cer:7.2%} {s.wer:7.2%} {s.seconds:6.1f}  {extra} kindle_riskli={s.kindle_risky}")
    out += ["", "Kitap bazında:"]
    for (book, source), t in sorted(aggregate(scores).items()):
        out.append(f"{book:42} {source:10} CER {t['cer']:7.2%}  WER {t['wer']:7.2%}  ({int(t['pages'])} sayfa)")
    for source, counter in confusions.items():
        out += ["", f"En sık karakter karışıklıkları ({source}; beklenen → okunan):"]
        out += [f"  {_show(a)} → {_show(b)}: {n}" for (a, b), n in counter.most_common(top)]
    for source, counter in words.items():
        out += ["", f"En sık kelime hataları ({source}; beklenen → okunan):"]
        out += [f"  {a or '∅'} → {b or '∅'}: {n}" for (a, b), n in counter.most_common(top)]
    return "\n".join(out)


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="samples/dogru/ altındaki referans sayfalara göre OCR ve metin katmanı doğruluğunu ölçer (CER/WER).")
    parser.add_argument("--samples", type=Path, default=ROOT / "samples")
    parser.add_argument("--dogru", type=Path, default=None, help="Referans klasörü (varsayılan: <samples>/dogru)")
    parser.add_argument("--kaynak", choices=["ocr", "textlayer", "ikisi"], default="ikisi")
    parser.add_argument("--psm", type=int, default=4)
    parser.add_argument("--dpi", type=int, default=300)
    parser.add_argument("--kitap", default=None, help="Yalnızca bu kısa adla başlayan kitaplar")
    parser.add_argument("--top", type=int, default=10)
    parser.add_argument("--json", type=Path, default=None)
    args = parser.parse_args()

    truth_dir = args.dogru or args.samples / "dogru"
    refs = find_references(args.samples, truth_dir)
    if args.kitap:
        refs = [r for r in refs if r.slug.startswith(args.kitap)]
    if not refs:
        sys.exit(f"Referans sayfa bulunamadı: {truth_dir}")
    sources = {"ocr": ["ocr", "ocr_ham"], "textlayer": ["textlayer"], "ikisi": ["ocr", "ocr_ham", "textlayer"]}[args.kaynak]
    scores, confusions, words = measure(refs, sources, args.psm, args.dpi)
    print(report(scores, confusions, words, args.top))
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "psm": args.psm,
            "dpi": args.dpi,
            "pages": [asdict(s) for s in scores],
            "books": {f"{b}|{s}": t for (b, s), t in aggregate(scores).items()},
            "confusions": {src: [[a, b, n] for (a, b), n in c.most_common(args.top)] for src, c in confusions.items()},
        }
        with args.json.open("w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
