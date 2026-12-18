from __future__ import annotations

import json
import os
import platform
import re
import sys
import tempfile
import time
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pymupdf

import epubarchiver
from .image_processing import PDF_LOCK, PageImageCache
from .models import Page, PageStatus, Project
from .paths import log_dir
from .pipeline import PageRef, display_image
from .updater import read_launch_fallback

MAX_LOG_BYTES = 2 * 1024 * 1024
_REPLACE_RETRIES = 5
_REPLACE_DELAY = 0.1
_TRACEBACK_START = re.compile(
    r"^(?:Traceback \(most recent call last\):|Fatal Python error:|Windows fatal exception:)",
    re.MULTILINE,
)
_LOG_LINE_START = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d{3} [A-Z]+ ")
_WIN_USERS_PATH = re.compile(r"([A-Za-z]:[\\/]+Users[\\/]+)([^\\/\s\"'<>|]+)", re.IGNORECASE)
_MASKED_USER = "<kullanıcı>"


def sanitize_personal_paths(
    text: str,
    *,
    username: str | None = None,
    home: Path | None = None,
) -> str:
    """Mask Windows user profile paths (``C:\\Users\\<kullanıcı>\\...``) and username
    occurrences in logs and report JSON before packaging."""
    if not text:
        return text
    out = _WIN_USERS_PATH.sub(rf"\1{_MASKED_USER}", text)
    home_path = home if home is not None else Path.home()
    for variant in (str(home_path), home_path.as_posix()):
        if variant and len(variant) > 3:
            masked_home = _WIN_USERS_PATH.sub(rf"\1{_MASKED_USER}", variant)
            if masked_home != variant:
                out = out.replace(variant, masked_home)
    user = (username if username is not None else (os.environ.get("USERNAME") or home_path.name or "")).strip()
    if len(user) >= 3:
        out = re.sub(
            rf"(?<=[\\/]){re.escape(user)}(?=[\\/]|$)",
            _MASKED_USER,
            out,
            flags=re.IGNORECASE,
        )
    return out


def _sanitize_value(value: Any, *, username: str | None = None, home: Path | None = None) -> Any:
    if isinstance(value, str):
        return sanitize_personal_paths(value, username=username, home=home)
    if isinstance(value, list):
        return [_sanitize_value(v, username=username, home=home) for v in value]
    if isinstance(value, dict):
        return {k: _sanitize_value(v, username=username, home=home) for k, v in value.items()}
    return value


@dataclass(frozen=True)
class BugReportResult:
    path: Path
    included_files: tuple[str, ...]
    has_page_image: bool
    has_traceback: bool
    size_bytes: int


@dataclass
class BugReportInfo:
    app_version: str
    created_at: str
    windows_version: dict[str, Any]
    python_version: str
    pyqt_version: str | None
    qt_version: str | None
    pdf_filename: str | None = None
    active_page: int | None = None
    neighbor_pages: list[int] = field(default_factory=list)
    toc_pages: list[int] = field(default_factory=list)
    page_summary: dict[str, Any] | None = None
    project_summary: dict[str, Any] | None = None
    last_traceback: str | None = None
    launch_fallback: dict[str, Any] | None = None
    included_files: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "app_version": self.app_version,
            "created_at": self.created_at,
            "windows_version": self.windows_version,
            "python_version": self.python_version,
            "pyqt_version": self.pyqt_version,
            "qt_version": self.qt_version,
            "pdf_filename": self.pdf_filename,
            "active_page": self.active_page,
            "neighbor_pages": list(self.neighbor_pages),
            "toc_pages": list(self.toc_pages),
            "page_summary": self.page_summary,
            "project_summary": self.project_summary,
            "last_traceback": self.last_traceback,
            "launch_fallback": self.launch_fallback,
            "included_files": list(self.included_files),
        }


def default_report_filename(now: datetime | None = None) -> str:
    stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
    return f"EPUBArchiver-hata-raporu-{stamp}.zip"


def collect_windows_version() -> dict[str, Any]:
    info: dict[str, Any] = {
        "platform": platform.platform(),
        "system": platform.system(),
        "release": platform.release(),
        "version": platform.version(),
    }
    getter = getattr(sys, "getwindowsversion", None)
    if callable(getter):
        try:
            ver = getter()
            info["major"] = ver.major
            info["minor"] = ver.minor
            info["build"] = ver.build
            info["platform_id"] = ver.platform
            info["service_pack"] = ver.service_pack
            if hasattr(ver, "product_type"):
                info["product_type"] = ver.product_type
        except OSError:
            pass
    return info


def collect_pyqt_versions() -> tuple[str | None, str | None]:
    try:
        from PyQt6.QtCore import PYQT_VERSION_STR, QT_VERSION_STR

        return str(PYQT_VERSION_STR), str(QT_VERSION_STR)
    except Exception:
        return None, None


def extract_last_traceback(text: str) -> str | None:
    """Return the last Python traceback or fatal crash stack found in ``text``."""
    matches = list(_TRACEBACK_START.finditer(text))
    if not matches:
        return None
    start = matches[-1].start()
    lines = text[start:].splitlines()
    block: list[str] = []
    for idx, line in enumerate(lines):
        if idx > 0 and _LOG_LINE_START.match(line):
            break
        block.append(line)
    result = "\n".join(block).strip()
    return result or None


def read_log_tail(path: Path, max_bytes: int = MAX_LOG_BYTES) -> str | None:
    if not path.is_file():
        return None
    size = path.stat().st_size
    if size <= max_bytes:
        return path.read_text(encoding="utf-8", errors="replace")
    with path.open("rb") as handle:
        handle.seek(max(0, size - max_bytes))
        raw = handle.read(max_bytes)
    text = raw.decode("utf-8", errors="replace")
    newline = text.find("\n")
    if newline != -1:
        text = text[newline + 1 :]
    return f"[... önceki kısımlar kırpıldı (toplam {size} bayt) ...]\n{text}"


def summarize_page(page: Page | None) -> dict[str, Any] | None:
    if page is None:
        return None
    word_count = sum(len(line.words) for line in page.lines)
    return {
        "number": page.number,
        "pdf_index": page.pdf_index,
        "half": page.half.value,
        "status": page.status.value,
        "source_kind": page.source_kind.value,
        "width": page.width,
        "height": page.height,
        "line_count": len(page.lines),
        "word_count": word_count,
        "has_roi": page.roi is not None,
        "deskew_angle": page.deskew_angle,
    }


def summarize_project(project: Project | None) -> dict[str, Any] | None:
    if project is None:
        return None
    processed = sum(1 for p in project.pages if p.status is not PageStatus.NEW)
    reviewed = sum(1 for p in project.pages if p.status is PageStatus.REVIEWED)
    return {
        "pages_recorded": len(project.pages),
        "processed_pages": processed,
        "reviewed_pages": reviewed,
        "chapter_count": len(project.chapters),
        "dpi": project.settings.dpi,
        "ocr_engine": project.settings.ocr_engine,
        "include_front_matter": project.settings.include_front_matter,
    }


def _encode_page_image_png(image: Any) -> bytes | None:
    if image is None:
        return None
    if isinstance(image, (bytes, bytearray)):
        return bytes(image) if image else None
    if isinstance(image, np.ndarray):
        if image.size == 0:
            return None
        ok, encoded = cv2.imencode(".png", image)
        return encoded.tobytes() if ok else None
    try:
        from PyQt6.QtCore import QBuffer, QIODevice
        from PyQt6.QtGui import QImage, QPixmap

        qimage: QImage | None = None
        if isinstance(image, QPixmap):
            qimage = image.toImage() if not image.isNull() else None
        elif isinstance(image, QImage):
            qimage = image if not image.isNull() else None
        if qimage is not None:
            buf = QBuffer()
            buf.open(QIODevice.OpenModeFlag.WriteOnly)
            try:
                if qimage.save(buf, "PNG"):
                    return bytes(buf.data())
            finally:
                buf.close()
    except Exception:
        return None
    return None


def _cached_page_png(
    project: Project | None,
    page: Page | None,
    cache_dir: Path | None = None,
) -> bytes | None:
    if project is None or page is None or not project.pdf_sha256:
        return None
    cache = PageImageCache(project.pdf_sha256, root=cache_dir)
    for stage in ("deskew", "render"):
        arr = cache.get(page.pdf_index, page.half, project.settings.dpi, stage=stage)
        if arr is not None:
            encoded = _encode_page_image_png(arr)
            if encoded is not None:
                return encoded
    return None


def _page_png_from_project(
    project: Project | None,
    page: Page | None,
    cache_dir: Path | None = None,
) -> bytes | None:
    """Fetch a page PNG from the disk cache, falling back to rendering one PDF page."""
    png = _cached_page_png(project, page, cache_dir=cache_dir)
    if png is not None or project is None or page is None or not project.pdf_path:
        return png
    pdf = Path(project.pdf_path)
    if not pdf.is_file():
        return None
    cache = PageImageCache(project.pdf_sha256, root=cache_dir) if project.pdf_sha256 else None
    try:
        with PDF_LOCK, pymupdf.open(pdf) as doc:
            if not (0 <= page.pdf_index < doc.page_count):
                return None
            ref = PageRef(page.pdf_index, page.half)
            arr = display_image(doc, ref, project.settings.dpi, cache, page.deskew_angle)
            return _encode_page_image_png(arr)
    except Exception:
        return None


def _pdf_basename(project: Project | None) -> str | None:
    if project is None or not project.pdf_path:
        return None
    raw = project.pdf_path.replace("\\", "/")
    name = raw.rsplit("/", 1)[-1].strip()
    return name or None


def create_bug_report(
    output: Path,
    description: str,
    *,
    project: Project | None = None,
    active_page: int | None = None,
    page_image: Any = None,
    include_page_image: bool = True,
    include_neighbor_pages: bool = True,
    toc_pages: Sequence[int] | None = None,
    logs_dir: Path | None = None,
    cache_dir: Path | None = None,
    app_dir: Path | None = None,
    last_traceback: str | None = None,
    max_log_bytes: int = MAX_LOG_BYTES,
    now: datetime | None = None,
) -> BugReportResult:
    """Package diagnostics into a single UTF-8 ``.zip`` written atomically.

    The source PDF file itself is never copied into the archive and only its
    filename (never its directory path) is recorded in ``rapor.json``.
    """
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    log_root = Path(logs_dir) if logs_dir is not None else log_dir()

    page_obj = project.page_by_number(active_page) if (project is not None and active_page is not None) else None
    app_log_raw = read_log_tail(log_root / "app.log", max_bytes=max_log_bytes)
    crash_log_raw = read_log_tail(log_root / "crash.log", max_bytes=max_log_bytes)
    fallback_info = read_launch_fallback(app_dir=app_dir, logs_dir=log_root)

    detected_tb = last_traceback
    if detected_tb is None and app_log_raw:
        detected_tb = extract_last_traceback(app_log_raw)
    if detected_tb is None and crash_log_raw:
        detected_tb = extract_last_traceback(crash_log_raw)
    if detected_tb is None and fallback_info is not None and fallback_info.error:
        detected_tb = fallback_info.error

    app_log_text = sanitize_personal_paths(app_log_raw) if app_log_raw is not None else None
    crash_log_text = sanitize_personal_paths(crash_log_raw) if crash_log_raw is not None else None
    safe_tb = sanitize_personal_paths(detected_tb) if detected_tb is not None else None
    safe_desc = sanitize_personal_paths(description or "")
    fallback_error_text = (
        sanitize_personal_paths(fallback_info.error)
        if (fallback_info is not None and fallback_info.error)
        else None
    )
    launch_fallback_dict: dict[str, Any] | None = None
    if fallback_info is not None:
        launch_fallback_dict = {
            "failed_version": fallback_info.failed_version,
            "fallback_version": fallback_info.fallback_version,
            "timestamp": fallback_info.timestamp,
            "error": fallback_error_text or "",
        }

    png_bytes: bytes | None = None
    extra_images: list[tuple[str, bytes]] = []
    included_neighbors: list[int] = []
    included_toc: list[int] = []

    if include_page_image:
        png_bytes = _encode_page_image_png(page_image)
        if png_bytes is None:
            png_bytes = _page_png_from_project(project, page_obj, cache_dir=cache_dir)
        if include_neighbor_pages and project is not None and active_page is not None:
            for delta, arcname in ((-1, "sayfa_onceki.png"), (1, "sayfa_sonraki.png")):
                neighbor_num = active_page + delta
                neighbor_obj = project.page_by_number(neighbor_num)
                if neighbor_obj is None:
                    continue
                neighbor_png = _page_png_from_project(project, neighbor_obj, cache_dir=cache_dir)
                if neighbor_png is not None:
                    extra_images.append((arcname, neighbor_png))
                    included_neighbors.append(neighbor_num)

    if toc_pages and project is not None:
        unique_toc = list(dict.fromkeys(int(n) for n in toc_pages if int(n) > 0))
        for idx, toc_num in enumerate(unique_toc, start=1):
            toc_obj = project.page_by_number(toc_num)
            if toc_obj is None:
                continue
            toc_png = _page_png_from_project(project, toc_obj, cache_dir=cache_dir)
            if toc_png is not None:
                arcname = "sayfa_icindekiler.png" if len(unique_toc) == 1 else f"sayfa_icindekiler_{idx}.png"
                extra_images.append((arcname, toc_png))
                included_toc.append(toc_num)

    included: list[str] = ["rapor.json", "aciklama.txt"]
    if app_log_text is not None:
        included.append("logs/app.log")
    if crash_log_text is not None:
        included.append("logs/crash.log")
    if fallback_error_text is not None:
        included.append("logs/launch_fallback.txt")
    if png_bytes is not None:
        included.append("sayfa.png")
    for arcname, _ in extra_images:
        included.append(arcname)

    pyqt_ver, qt_ver = collect_pyqt_versions()
    created_at = (now or datetime.now().astimezone()).isoformat(timespec="seconds")
    info = BugReportInfo(
        app_version=str(getattr(epubarchiver, "__version__", "0.0.0")),
        created_at=created_at,
        windows_version=collect_windows_version(),
        python_version=platform.python_version(),
        pyqt_version=pyqt_ver,
        qt_version=qt_ver,
        pdf_filename=_pdf_basename(project),
        active_page=active_page,
        neighbor_pages=included_neighbors,
        toc_pages=included_toc,
        page_summary=summarize_page(page_obj),
        project_summary=summarize_project(project),
        last_traceback=safe_tb,
        launch_fallback=launch_fallback_dict,
        included_files=included,
    )

    fd, tmp_name = tempfile.mkstemp(prefix=output.name + ".", suffix=".tmp", dir=output.parent)
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(
                "rapor.json",
                json.dumps(_sanitize_value(info.to_dict()), ensure_ascii=False, indent=2).encode("utf-8"),
            )
            archive.writestr("aciklama.txt", safe_desc.encode("utf-8"))
            if app_log_text is not None:
                archive.writestr("logs/app.log", app_log_text.encode("utf-8"))
            if crash_log_text is not None:
                archive.writestr("logs/crash.log", crash_log_text.encode("utf-8"))
            if fallback_error_text is not None:
                archive.writestr("logs/launch_fallback.txt", fallback_error_text.encode("utf-8"))
            if png_bytes is not None:
                archive.writestr("sayfa.png", png_bytes)
            for arcname, img_bytes in extra_images:
                archive.writestr(arcname, img_bytes)
        for attempt in range(_REPLACE_RETRIES):
            try:
                os.replace(tmp, output)
                break
            except PermissionError:
                if attempt == _REPLACE_RETRIES - 1:
                    raise
                time.sleep(_REPLACE_DELAY)
    finally:
        tmp.unlink(missing_ok=True)

    return BugReportResult(
        path=output,
        included_files=tuple(included),
        has_page_image=png_bytes is not None,
        has_traceback=detected_tb is not None,
        size_bytes=output.stat().st_size,
    )
