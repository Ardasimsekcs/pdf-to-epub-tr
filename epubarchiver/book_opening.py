"""Decisions about opening and saving a book; the window only asks the questions."""

from __future__ import annotations

from collections.abc import Collection
from pathlib import Path

from .image_processing import pdf_sha256
from .models import PageStatus, Project, SourceKind
from .project_store import PROJECT_SUFFIX
from .settings import AppSettings


def project_file_for(pdf: Path) -> Path:
    """The project kept beside the PDF."""
    return pdf.with_name(pdf.stem.strip() + PROJECT_SUFFIX)


def save_as_target(chosen: str) -> Path:
    target = Path(chosen)
    if target.name.lower().endswith(PROJECT_SUFFIX):
        return target
    return target.with_name(target.name.removesuffix(".json") + PROJECT_SUFFIX)


def apply_new_book_defaults(project: Project, settings: AppSettings) -> None:
    project.settings.scene_break_style = settings.scene_break_style
    if settings.default_epub_template:
        project.settings.epub_template = dict(settings.default_epub_template)


def needs_first_scan(project: Project, page_numbers: Collection[int], is_new: bool) -> bool:
    return bool(page_numbers) and (is_new or all(p.status is PageStatus.NEW for p in project.pages))


def has_scanned_pages(project: Project) -> bool:
    """Read pages that are images: only these can need a style scan."""
    return any(p.status is not PageStatus.NEW and p.source_kind is SourceKind.SCANNED for p in project.pages)


def is_projects_pdf(project: Project, pdf: Path) -> bool:
    return pdf_sha256(pdf) == project.pdf_sha256


def relink_pdf(project: Project, pdf: Path) -> None:
    """Point the project at its moved (or knowingly replaced) PDF."""
    project.pdf_path = pdf.resolve().as_posix()
    project.pdf_sha256 = pdf_sha256(pdf)
