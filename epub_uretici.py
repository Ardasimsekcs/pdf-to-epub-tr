"""EPUBArchiver motoru: PDF → proje → metin akışı → EPUB.

Komut satırı:  python epub_uretici.py kitap.pdf -o kitap.epub
"""
from __future__ import annotations

import argparse
import logging
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from epubarchiver.converter import (
    ConvertError,
    ConvertOptions,
    ConvertResult,
    convert,
    default_project_file,
    default_workers,
    failed_pages_message,
    prepare_project,
)
from epubarchiver.epub_builder import build_epub
from epubarchiver.log import setup_logging
from epubarchiver.models import Project
from epubarchiver.paths import bundle_root
from epubarchiver.project_store import ProjectFileError
from epubarchiver.text_flow import AnalysisReport, Document, analyze, build_document
from epubarchiver.turkish import tr_lower

__all__ = [
    "ConvertError",
    "ConvertOptions",
    "ConvertResult",
    "Document",
    "Project",
    "analyze",
    "build_document",
    "build_epub",
    "convert",
    "prepare_project",
    "run_epubcheck",
]

log = logging.getLogger("epub_uretici")


def parse_range(text: str) -> tuple[int, int]:
    first, sep, last = text.partition("-")
    try:
        start = int(first)
        end = int(last) if sep else start
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"Geçersiz sayfa aralığı: {text} (ör. 15-432)") from exc
    if start < 1 or end < start:
        raise argparse.ArgumentTypeError(f"Geçersiz sayfa aralığı: {text}")
    return start, end


def parse_cover(text: str) -> int | None:
    if tr_lower(text.strip()) in ("yok", "none", "0"):
        return None
    try:
        return int(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Kapak bir sayfa numarası ya da 'yok' olmalı") from exc


def run_epubcheck(epub: Path) -> tuple[int, int, str]:
    """(errors, warnings, output) from epubcheck; raises FileNotFoundError without Java."""
    jar = bundle_root() / "tools" / "epubcheck" / "epubcheck.jar"
    java = shutil.which("java")
    if java is None or not jar.is_file():
        raise FileNotFoundError("epubcheck için Java ve tools/epubcheck/epubcheck.jar gerekli")
    completed = subprocess.run([java, "-jar", str(jar), str(epub)], capture_output=True, check=False)
    output = (completed.stdout + completed.stderr).decode("utf-8", errors="replace")
    errors = sum(1 for line in output.splitlines() if line.startswith(("ERROR", "FATAL")))
    warnings = sum(1 for line in output.splitlines() if line.startswith("WARNING"))
    return errors, warnings, output


def format_report(report: AnalysisReport) -> str:
    lines = [
        f"Üstbilgi/altbilgi: {report.headers}, sayfa numarası: {report.page_numbers}, "
        f"süs satırı: {report.ornaments}, büyük ilk harf: {report.dropcaps}, sahne arası: {len(report.scene_breaks)}",
        f"Bulunan bölümler ({len(report.chapters)}):",
    ]
    for chapter in report.chapters:
        number = "" if chapter.number is None else f"#{chapter.number} "
        lines.append(f"  s.{chapter.page:4d}  {'  ' * (chapter.level - 1)}{number}{chapter.title}")
    for label, items in (
        ("Ön madde sayıldı (bölüm değil)", report.front_matter),
        ("Arka kapak sayıldı (bölüm değil)", report.back_matter),
        ("Numara boşluğunu kapattığı için bölüm sayıldı", report.promoted),
    ):
        if items:
            lines.append(f"{label} ({len(items)}):")
            lines += [f"  s.{c.page:4d}  {c.title}" for c in items]
    gaps = report.numbering_gaps()
    if gaps:
        lines.append("Numara dizisindeki boşluklar (kaçırılmış olabilir): " + ", ".join(f"{a} → {b}" for a, b in gaps))
    if report.rejected:
        lines.append(f"Eşiğin hemen altında kalan adaylar ({len(report.rejected)}):")
        lines += [f"  s.{c.page:4d}  skor {c.score}  {c.title}" for c in report.rejected]
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="epub_uretici", description="Türkçe PDF'i EPUB 2.0.1'e dönüştürür.")
    parser.add_argument("pdf", type=Path, help="Kaynak PDF")
    parser.add_argument("-o", "--cikti", type=Path, help="EPUB dosyası (varsayılan: PDF'in yanında)")
    parser.add_argument("--proje", type=Path, help="Proje dosyası (varsayılan: EPUB'ın yanında .epubproje.json)")
    parser.add_argument("--sayfalar", type=parse_range, help="Yalnız bu PDF sayfaları, ör. 15-432")
    parser.add_argument("--baslik", default="", help="Kitap adı (varsayılan: dosya adından)")
    parser.add_argument("--yazar", default="", help="Yazar")
    parser.add_argument("--kapak", type=parse_cover, default=1, help="Kapak olacak PDF sayfası ya da 'yok' (varsayılan: 1)")
    parser.add_argument("--is", dest="workers", type=int, default=default_workers(), help="Paralel OCR iş parçacığı sayısı")
    parser.add_argument("--yeniden-tara", action="store_true", help="İşlenmiş sayfaları da yeniden OCR'la")
    parser.add_argument("--epubcheck", action="store_true", help="Çıktıyı epubcheck ile doğrula")
    parser.add_argument("--rapor", action="store_true", help="Bölüm ve temizlik raporunu yazdır")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    setup_logging()
    output = args.cikti or args.pdf.with_suffix(".epub")
    options = ConvertOptions(
        project_file=args.proje or default_project_file(output),
        pages=args.sayfalar,
        title=args.baslik,
        author=args.yazar,
        cover_page=args.kapak,
        workers=max(1, args.workers),
        rescan=args.yeniden_tara,
    )
    started = time.monotonic()

    def progress(done: int, total: int, number: int) -> None:
        print(f"\rTaranıyor: {done}/{total} (sayfa {number})", end="", file=sys.stderr, flush=True)

    cancel = threading.Event()
    outcome: dict[str, object] = {}

    def work() -> None:
        try:
            outcome["result"] = convert(args.pdf, output, options, progress, cancel)
        except BaseException as exc:
            outcome["error"] = exc

    worker = threading.Thread(target=work, name="donusturucu")
    worker.start()
    try:
        while worker.is_alive():
            worker.join(0.5)
    except KeyboardInterrupt:
        cancel.set()
        print("\nİptal ediliyor; süren sayfalar bitince proje kaydedilecek…", file=sys.stderr)
        worker.join()
        print("İptal edildi; taranan sayfalar proje dosyasında.", file=sys.stderr)
        return 130
    try:
        if "error" in outcome:
            raise outcome["error"]  # type: ignore[misc]
        result = outcome["result"]
        assert isinstance(result, ConvertResult)
    except (ConvertError, ProjectFileError) as exc:
        print(f"\nHata: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        log.exception("Beklenmeyen hata")
        print(f"\nBeklenmeyen hata: {exc}. Ayrıntı günlük dosyasında.", file=sys.stderr)
        return 1
    print(file=sys.stderr)
    print(f"EPUB: {result.epub}  ({result.page_count} sayfa, {result.scanned} yeni tarandı, {time.monotonic() - started:.0f} sn)")
    print(f"Proje: {result.project_file}")
    if result.failed:
        print("Uyarı: " + failed_pages_message(result.failed), file=sys.stderr)
    if args.rapor:
        print(format_report(result.report))
    if args.epubcheck:
        try:
            errors, warnings, output_text = run_epubcheck(result.epub)
        except FileNotFoundError as exc:
            print(f"epubcheck çalıştırılamadı: {exc}", file=sys.stderr)
            return 1
        print(f"epubcheck: {errors} hata, {warnings} uyarı")
        if errors or warnings:
            print(output_text)
        if errors:
            return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
