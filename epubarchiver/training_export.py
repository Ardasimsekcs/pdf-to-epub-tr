from __future__ import annotations

import json
import os
import re
import tempfile
import time
import unicodedata
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import cv2
import pymupdf

import epubarchiver
from .image_processing import PDF_LOCK, PageImageCache
from .models import BBox, LineRole, Page, PageStatus, Project
from .pipeline import PageRef, display_image
from .turkish import nfc, tr_lower

_ASCII_FOLD = str.maketrans({"ı": "i", "ğ": "g", "ş": "s", "ç": "c", "ö": "o", "ü": "u", "â": "a", "î": "i", "û": "u"})
_REPLACE_RETRIES = 5
_REPLACE_DELAY = 0.1


@dataclass(frozen=True)
class TrainingExportResult:
    path: Path
    page_count: int
    line_count: int
    size_bytes: int


def _slug(name: str) -> str:
    folded = tr_lower(unicodedata.normalize("NFC", name or "kitap")).translate(_ASCII_FOLD)
    folded = unicodedata.normalize("NFKD", folded).encode("ascii", "ignore").decode("ascii")
    cleaned = re.sub(r"_+", "_", re.sub(r"[^a-z0-9]", "_", folded)).strip("_")
    return cleaned[:40] or "kitap"


def _line_crop_box(box: BBox, width: int, height: int) -> BBox | None:
    pad_y = max(4, round(box.height * 0.15))
    pad_x = max(6, round(box.height * 0.20))
    x0 = max(0, box.x0 - pad_x)
    y0 = max(0, box.y0 - pad_y)
    x1 = min(width, box.x1 + pad_x)
    y1 = min(height, box.y1 + pad_y)
    if x1 - x0 < 4 or y1 - y0 < 4:
        return None
    return BBox(x0, y0, x1, y1)


def reviewed_pages(project: Project) -> list[Page]:
    return [page for page in project.pages if page.status is PageStatus.REVIEWED and page.lines]


def export_training_data(
    project: Project,
    pdf_path: Path,
    output_zip: Path,
    *,
    cache: PageImageCache | None = None,
    on_progress: Callable[[int, int], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> TrainingExportResult:
    """Export tesstrain-compatible ``.png`` + ``.gt.txt`` line pairs for every page marked
    ``PageStatus.REVIEWED``. Never embeds the source PDF in the archive."""
    pages = reviewed_pages(project)
    if not pages:
        raise ValueError("Dışa aktarılacak gözden geçirilmiş (★) sayfa bulunamadı.")
    if not pdf_path.is_file():
        raise FileNotFoundError(f"PDF dosyası bulunamadı: {pdf_path}")

    slug = _slug(project.metadata.title or pdf_path.stem)
    output_zip.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=output_zip.name + ".", suffix=".tmp", dir=output_zip.parent)
    os.close(fd)
    tmp = Path(tmp_name)

    exported_pages = 0
    exported_lines = 0
    try:
        with PDF_LOCK:
            doc = pymupdf.open(pdf_path)
        try:
            with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                total = len(pages)
                for idx, page in enumerate(pages, start=1):
                    if cancelled is not None and cancelled():
                        raise InterruptedError("Eğitim verisi dışa aktarımı iptal edildi.")
                    if not (0 <= page.pdf_index < len(doc)):
                        continue
                    image = display_image(
                        doc,
                        PageRef(page.pdf_index, page.half),
                        project.settings.dpi,
                        cache,
                        page.deskew_angle,
                    )
                    img_h, img_w = image.shape[:2]
                    page_lines = 0
                    for line_idx, line in enumerate(page.lines, start=1):
                        if not line.words or line.role is LineRole.ORNAMENT:
                            continue
                        text = nfc(line.plain_text()).strip()
                        if not text:
                            continue
                        crop_box = _line_crop_box(line.bbox, img_w, img_h)
                        if crop_box is None:
                            continue
                        crop = image[crop_box.y0 : crop_box.y1, crop_box.x0 : crop_box.x1]
                        ok, encoded = cv2.imencode(".png", crop)
                        if not ok:
                            continue
                        stem = f"{slug}_p{page.number:04d}_l{line_idx:03d}"
                        zf.writestr(f"{stem}.png", encoded.tobytes())
                        zf.writestr(f"{stem}.gt.txt", (text + "\n").encode("utf-8"))
                        page_lines += 1
                        exported_lines += 1
                    if page_lines:
                        exported_pages += 1
                    if on_progress is not None:
                        on_progress(idx, total)

                manifest = {
                    "format": "tesstrain-ground-truth",
                    "app_version": epubarchiver.__version__,
                    "created_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
                    "book_title": project.metadata.title or pdf_path.stem,
                    "language": project.settings.ocr_lang,
                    "dpi": project.settings.dpi,
                    "pages": exported_pages,
                    "lines": exported_lines,
                }
                zf.writestr("manifest.json", (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        finally:
            with PDF_LOCK:
                doc.close()

        for attempt in range(_REPLACE_RETRIES):
            try:
                os.replace(tmp, output_zip)
                break
            except PermissionError:
                if attempt == _REPLACE_RETRIES - 1:
                    raise
                time.sleep(_REPLACE_DELAY)
    finally:
        tmp.unlink(missing_ok=True)

    return TrainingExportResult(
        path=output_zip,
        page_count=exported_pages,
        line_count=exported_lines,
        size_bytes=output_zip.stat().st_size,
    )
