from __future__ import annotations

import json
import logging
import os
import shutil
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .image_processing import pdf_sha256
from .models import Chapter, Metadata, Page, Project, ProjectSettings

log = logging.getLogger(__name__)

SCHEMA_VERSION = 3
PROJECT_SUFFIX = ".epubproje.json"
REQUIRED_KEYS: tuple[str, ...] = ("pdf_path", "pdf_sha256")
_SAVE_LOCK = threading.Lock()
_REPLACE_RETRIES = 5
_REPLACE_DELAY = 0.2


class ProjectFileError(Exception):
    pass


@dataclass
class LoadResult:
    project: Project
    pdf_abspath: Path
    pdf_found: bool
    hash_matches: bool | None


def _v0_to_v1(data: dict[str, Any]) -> dict[str, Any]:
    settings = dict(data.get("settings", {}))
    options = dict(settings.pop("ocr_options", {}))
    if "psm" in settings:
        options["psm"] = int(settings.pop("psm"))
    settings.pop("tesseract_cmd", None)
    if settings.get("ocr_lang") in ("tur", None):
        settings["ocr_lang"] = "tr"
    settings["ocr_options"] = options
    data["settings"] = settings
    for page in data.get("pages", []):
        page.setdefault("half", "full")
        page.setdefault("pdf_index", int(page.get("number", 1)) - 1)
    return data


def _v1_to_v2(data: dict[str, Any]) -> dict[str, Any]:
    data.setdefault("character_names", [])
    return data


def _v2_to_v3(data: dict[str, Any]) -> dict[str, Any]:
    data.setdefault("book_terms", {})
    return data


MIGRATIONS: dict[int, Callable[[dict[str, Any]], dict[str, Any]]] = {
    0: _v0_to_v1,
    1: _v1_to_v2,
    2: _v2_to_v3,
}


def _validate_required_fields(data: dict[str, Any]) -> None:
    missing = [key for key in REQUIRED_KEYS if not isinstance(data.get(key), str) or not str(data.get(key)).strip()]
    if missing:
        joined = ", ".join(f"'{k}'" for k in missing)
        raise ProjectFileError(f"Proje dosyası bozuk veya geçerli bir EPUBArchiver projesi değil (eksik alan: {joined}).")


def migrate(data: dict[str, Any]) -> dict[str, Any]:
    raw_version = data.get("schema_version", 0)
    try:
        version = int(raw_version)
    except (TypeError, ValueError) as exc:
        raise ProjectFileError(f"Proje şema sürümü geçersiz: {raw_version!r}") from exc
    if version > SCHEMA_VERSION:
        raise ProjectFileError(
            f"Proje dosyası bu sürümden daha yeni (şema {version}, desteklenen {SCHEMA_VERSION}). Uygulamayı güncelleyin."
        )
    if version < 0:
        raise ProjectFileError(f"Proje şema sürümü geçersiz: {version}")
    _validate_required_fields(data)
    while version < SCHEMA_VERSION:
        data = MIGRATIONS[version](data)
        version += 1
        log.info("Proje şeması %d sürümüne taşındı", version)
    data["schema_version"] = SCHEMA_VERSION
    return data


def project_to_dict(project: Project, project_file: Path | None = None) -> dict[str, Any]:
    pdf_path = project.pdf_path
    if project_file is not None and Path(pdf_path).is_absolute():
        pdf_path = relative_pdf_path(Path(pdf_path), project_file)
    return {
        "schema_version": SCHEMA_VERSION,
        "pdf_path": pdf_path,
        "pdf_sha256": project.pdf_sha256,
        "metadata": project.metadata.to_dict(),
        "settings": project.settings.to_dict(),
        "pages": [page.to_dict() for page in project.pages],
        "chapters": [chapter.to_dict() for chapter in project.chapters],
        "character_names": list(project.character_names),
        "book_terms": dict(project.book_terms) if project.book_terms else {},
    }


def project_from_dict(data: dict[str, Any]) -> Project:
    try:
        data = migrate(dict(data))
        raw_names = data.get("character_names", [])
        if not isinstance(raw_names, list):
            raise TypeError("character_names bir liste olmalı")
        raw_book_terms = data.get("book_terms", {})
        if not isinstance(raw_book_terms, dict):
            raise TypeError("book_terms bir sözlük olmalı")
        return Project(
            pdf_path=data["pdf_path"],
            pdf_sha256=data["pdf_sha256"],
            metadata=Metadata.from_dict(data.get("metadata", {})),
            settings=ProjectSettings.from_dict(data.get("settings", {})),
            pages=sorted((Page.from_dict(p) for p in data.get("pages", [])), key=lambda p: p.number),
            chapters=[Chapter.from_dict(c) for c in data.get("chapters", [])],
            character_names=[str(name) for name in raw_names],
            book_terms=dict(raw_book_terms),
        )
    except (KeyError, ValueError, TypeError, AttributeError) as exc:
        raise ProjectFileError(f"Proje dosyası bozuk: {exc}") from exc


def relative_pdf_path(pdf: Path, project_file: Path) -> str:
    try:
        return Path(os.path.relpath(pdf.resolve(), project_file.resolve().parent)).as_posix()
    except ValueError:
        return pdf.resolve().as_posix()


def resolve_pdf_path(project: Project, project_file: Path) -> Path:
    stored = Path(project.pdf_path)
    if stored.is_absolute():
        return stored
    return (project_file.resolve().parent / stored).resolve()


def _replace_with_retry(source: Path, target: Path) -> None:
    for attempt in range(_REPLACE_RETRIES):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == _REPLACE_RETRIES - 1:
                raise
            time.sleep(_REPLACE_DELAY)


def save_dict(data: dict[str, Any], path: Path) -> None:
    """Write a pre-built project dict atomically (see ``save``)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, ensure_ascii=False, indent=1)
    with _SAVE_LOCK:
        if path.exists():
            shutil.copy2(path, path.with_name(path.name + ".bak"))
        fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
        tmp = Path(tmp_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            _replace_with_retry(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def save(project: Project, path: Path) -> None:
    """Write atomically: back up the previous file to ``.bak``, write a uniquely named
    temporary file next to it, fsync it and swap it in with ``os.replace`` (retried
    briefly, because antivirus or sync tools may hold the target on Windows).

    The in-memory ``pdf_path`` stays absolute; only the file stores it relative to the
    project file, so saving the same project under another folder keeps the link.
    """
    save_dict(project_to_dict(project, path), path)


def backup_corrupt_project(path: Path) -> Path:
    """Move a corrupt project file aside as ``<name>.bak`` so a clean project can be created."""
    source = Path(path)
    backup = source.with_name(source.name + ".bak")
    if backup.exists():
        backup.unlink(missing_ok=True)
    shutil.move(str(source), str(backup))
    log.info("Bozuk proje dosyası yedeklendi: %s -> %s", source.resolve(), backup.resolve())
    return backup


def load(path: Path, verify_hash: bool = True) -> LoadResult:
    path = Path(path)
    resolved = path.resolve()
    log.info("Proje dosyası okunuyor: %s", resolved)
    if not path.name.lower().endswith(PROJECT_SUFFIX):
        log.warning("Geçersiz proje dosyası uzantısı: %s", resolved)
        raise ProjectFileError(f"Proje dosyası uzantısı '{PROJECT_SUFFIX}' olmalıdır: {path.name}")
    backup = path.with_name(path.name + ".bak")
    hint = f" Yedek dosya mevcut: {backup.name}" if backup.exists() else ""
    try:
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
    except json.JSONDecodeError as exc:
        log.warning("Proje JSON ayrıştırılamadı (%s): %s", resolved, exc)
        raise ProjectFileError(f"Proje dosyası okunamadı ({exc.msg}, satır {exc.lineno}).{hint}") from exc
    except UnicodeDecodeError as exc:
        log.warning("Proje dosyası UTF-8 değil (%s)", resolved)
        raise ProjectFileError(f"Proje dosyası UTF-8 değil.{hint}") from exc
    except OSError as exc:
        log.warning("Proje dosyası açılamadı (%s): %s", resolved, exc)
        raise ProjectFileError(f"Proje dosyası açılamadı: {exc}") from exc
    if not isinstance(data, dict):
        log.warning("Proje dosyası JSON nesnesi değil: %s", resolved)
        raise ProjectFileError("Proje dosyası bir JSON nesnesi değil.")
    try:
        project = project_from_dict(data)
    except ProjectFileError as exc:
        log.warning("Proje dosyası doğrulama hatası (%s): %s", resolved, exc)
        raise
    pdf = resolve_pdf_path(project, path)
    project.pdf_path = pdf.as_posix()
    found = pdf.is_file()
    matches: bool | None = None
    if found and verify_hash:
        matches = pdf_sha256(pdf) == project.pdf_sha256
        if not matches:
            log.warning("PDF özeti uyuşmuyor: %s", pdf)
    return LoadResult(project=project, pdf_abspath=pdf, pdf_found=found, hash_matches=matches)


def new_project(pdf: Path, title: str = "", author: str = "") -> Project:
    return Project(
        pdf_path=pdf.resolve().as_posix(),
        pdf_sha256=pdf_sha256(pdf),
        metadata=Metadata(title=title or pdf.stem, author=author),
    )
