"""Safe removal of an EPUBArchiver project file, its ``.bak``, and (when safe) its image cache.

This is the ONLY module in the application that deletes user files. Every check fails closed:
when in doubt, nothing is deleted.
"""
from __future__ import annotations

import ctypes
import json
import logging
import os
import re
import shutil
from collections.abc import Callable, Sequence
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path

from .paths import cache_root
from .project_store import PROJECT_SUFFIX

log = logging.getLogger(__name__)

_FO_DELETE = 0x0003
_FOF_ALLOWUNDO = 0x0040
_FOF_WANTNUKEWARNING = 0x4000
_RECYCLE_FLAGS = _FOF_ALLOWUNDO | _FOF_WANTNUKEWARNING

_ERROR_ACCESS_DENIED = 5
_ERROR_SHARING_VIOLATION = 32
_ERROR_LOCK_VIOLATION = 33
_DE_INVALIDFILES = 124
_ERROR_FILENAME_EXCED_RANGE = 206
_ERROR_CANCELLED = 1223

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_WILDCARD_CHARS = frozenset("*?\x00")


@dataclass(frozen=True)
class RecycleOutcome:
    code: int
    aborted: bool


@dataclass(frozen=True)
class DeleteBookResult:
    status: str  # "deleted" | "already_gone" | "aborted" | "partial" | "failed"
    remaining: tuple[Path, ...] = ()
    error: str = ""
    cache_deleted: bool = False


Recycler = Callable[[Sequence[Path]], RecycleOutcome]


class _SHFILEOPSTRUCTW(ctypes.Structure):
    if ctypes.sizeof(ctypes.c_void_p) == 4:
        _pack_ = 1
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("wFunc", wintypes.UINT),
        ("pFrom", ctypes.c_void_p),
        ("pTo", ctypes.c_void_p),
        ("fFlags", wintypes.WORD),
        ("fAnyOperationsAborted", wintypes.BOOL),
        ("hNameMappings", wintypes.LPVOID),
        ("lpszProgressTitle", wintypes.LPCWSTR),
    ]


def _is_junction(path: Path) -> bool:
    isjunction = getattr(os.path, "isjunction", None)
    return bool(isjunction(path)) if isjunction is not None else False


def _has_forbidden_chars(path: Path) -> bool:
    return any(ch in _WILDCARD_CHARS for ch in str(path))


def _is_safe_regular_file(path: Path) -> bool:
    if _has_forbidden_chars(path):
        return False
    try:
        if path.is_symlink() or _is_junction(path):
            return False
        return path.is_file()
    except OSError:
        return False


def _is_valid_project_name(path: Path) -> bool:
    return not _has_forbidden_chars(path) and path.name.lower().endswith(PROJECT_SUFFIX)


def _strip_extended_prefix(abs_path: str) -> str:
    if abs_path.startswith("\\\\?\\UNC\\"):
        return "\\\\" + abs_path[8:]
    if abs_path.startswith("\\\\?\\"):
        return abs_path[4:]
    return abs_path


def files_to_delete(project_file: Path) -> list[Path]:
    """Return existing safe regular files to delete: ``project_file`` and its exact ``.bak``."""
    if not _is_valid_project_name(project_file) or not _is_safe_regular_file(project_file):
        return []
    result = [project_file]
    backup = project_file.with_name(project_file.name + ".bak")
    if (
        backup.parent == project_file.parent
        and backup.name.lower().endswith(PROJECT_SUFFIX + ".bak")
        and _is_safe_regular_file(backup)
    ):
        result.append(backup)
    return result


def send_to_recycle_bin(paths: Sequence[Path], *, hwnd: int | None = None) -> RecycleOutcome:
    """Send ``paths`` to the Windows Recycle Bin with ``SHFileOperationW``.

    Uses ``FOF_ALLOWUNDO | FOF_WANTNUKEWARNING`` (0x4040) without ``FOF_NOCONFIRMATION``,
    ``FOF_SILENT``, or ``FOF_NOERRORUI``: local drives with a Recycle Bin recycle quietly,
    while network shares or ``subst`` drives without a Recycle Bin still show Windows'
    permanent-delete warning (which ``FOF_NOCONFIRMATION`` would suppress).
    """
    abs_paths = [_strip_extended_prefix(os.path.abspath(str(p))) for p in paths]
    if not abs_paths or any(any(ch in _WILDCARD_CHARS for ch in p) for p in abs_paths):
        return RecycleOutcome(code=_DE_INVALIDFILES, aborted=False)

    buf = ctypes.create_unicode_buffer("\0".join(abs_paths) + "\0\0")
    op = _SHFILEOPSTRUCTW()
    op.hwnd = hwnd
    op.wFunc = _FO_DELETE
    op.pFrom = ctypes.addressof(buf)
    op.pTo = None
    op.fFlags = _RECYCLE_FLAGS
    op.fAnyOperationsAborted = False
    op.hNameMappings = None
    op.lpszProgressTitle = None

    shell32 = ctypes.windll.shell32
    shell32.SHFileOperationW.argtypes = [ctypes.POINTER(_SHFILEOPSTRUCTW)]
    shell32.SHFileOperationW.restype = ctypes.c_int
    code = int(shell32.SHFileOperationW(ctypes.byref(op)))
    aborted = bool(op.fAnyOperationsAborted) or code == _ERROR_CANCELLED
    return RecycleOutcome(code=code, aborted=aborted)


def _valid_sha256(value: object) -> str | None:
    if isinstance(value, str) and _SHA256_RE.fullmatch(value):
        return value
    return None


def _read_project_cache_info(project_file: Path) -> tuple[str | None, Path | None]:
    try:
        data = json.loads(project_file.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return None, None
    if not isinstance(data, dict):
        return None, None
    sha = _valid_sha256(data.get("pdf_sha256"))
    raw_pdf = data.get("pdf_path")
    if sha is None or not isinstance(raw_pdf, str) or not raw_pdf.strip() or "\x00" in raw_pdf:
        return None, None
    try:
        stored = Path(raw_pdf)
        pdf_path = stored if stored.is_absolute() else (project_file.resolve().parent / stored).resolve()
    except (OSError, ValueError):
        return None, None
    return sha, pdf_path


def _read_other_project_sha(project_file: Path) -> str | None:
    if not _is_valid_project_name(project_file) or not _is_safe_regular_file(project_file):
        return None
    try:
        data = json.loads(project_file.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return None
    if not isinstance(data, dict):
        return None
    return _valid_sha256(data.get("pdf_sha256"))


def _safe_cache_dir(sha: str, base: Path) -> Path | None:
    if _valid_sha256(sha) is None:
        return None
    try:
        root = base.resolve()
        target = root / sha
        if target.is_symlink() or _is_junction(target):
            return None
        if not target.is_dir():
            return None
        if target.parent != root or target.resolve().parent != root:
            return None
    except (OSError, ValueError):
        return None
    return target


def _resolve_deletable_cache(
    sha: str | None,
    pdf_path: Path | None,
    other_projects: Sequence[Path],
    base: Path,
) -> Path | None:
    if sha is None or pdf_path is None:
        return None
    try:
        if not pdf_path.is_file():
            return None
    except (OSError, ValueError):
        return None
    for other in other_projects:
        other_sha = _read_other_project_sha(other)
        if other_sha is None or other_sha == sha:
            return None
    return _safe_cache_dir(sha, base)


def _shell_error_message(code: int) -> str:
    if code in (_ERROR_SHARING_VIOLATION, _ERROR_LOCK_VIOLATION):
        return "Dosya başka bir program tarafından kullanılıyor olabilir."
    if code == _ERROR_ACCESS_DENIED:
        return "Bu dosyayı silme izni yok."
    if code in (_ERROR_FILENAME_EXCED_RANGE, _DE_INVALIDFILES):
        return "Dosya yolu çok uzun ya da geçersiz."
    return "Dosya Geri Dönüşüm Kutusu'na gönderilemedi."


def _remove_cache_dir(cache_dir: Path | None, base: Path) -> bool:
    if cache_dir is None:
        return False
    verified = _safe_cache_dir(cache_dir.name, base)
    if verified is None or verified != cache_dir:
        return False
    try:
        shutil.rmtree(verified)
    except OSError:
        log.warning("Önbellek klasörü silinemedi: %s", verified, exc_info=True)
        return False
    return True


def delete_book_files(
    project_file: Path,
    other_projects: Sequence[Path],
    *,
    cache_base: Path | None = None,
    recycler: Recycler | None = None,
    hwnd: int | None = None,
) -> DeleteBookResult:
    """Send ``project_file`` first, then its ``.bak`` only if ``project_file`` is actually gone.

    If ``project_file`` stays on disk (locked, aborted, or error), ``.bak`` and the image cache
    are never touched.
    """
    if not _is_valid_project_name(project_file):
        return DeleteBookResult(status="failed", error="Geçersiz proje dosyası yolu.")

    try:
        exists = project_file.exists()
    except OSError as exc:
        return DeleteBookResult(status="failed", error=f"Dosya denetlenemedi: {exc}")

    if not exists:
        return DeleteBookResult(status="already_gone")

    targets = files_to_delete(project_file)
    if not targets:
        return DeleteBookResult(status="failed", error="Proje dosyası normal bir dosya değil; silinmedi.")

    base = cache_base if cache_base is not None else cache_root()
    sha, pdf_path = _read_project_cache_info(project_file)
    norm_self = os.path.normcase(os.path.abspath(str(project_file)))
    others = [p for p in other_projects if os.path.normcase(os.path.abspath(str(p))) != norm_self]
    cache_target = _resolve_deletable_cache(sha, pdf_path, others, base)

    def do_recycle(batch: Sequence[Path]) -> RecycleOutcome:
        if recycler is not None:
            return recycler(batch)
        return send_to_recycle_bin(batch, hwnd=hwnd)

    proj_outcome = do_recycle([project_file])
    if project_file.exists():
        still = tuple(p for p in targets if p.exists())
        if proj_outcome.aborted:
            return DeleteBookResult(status="aborted", remaining=still)
        return DeleteBookResult(status="failed", remaining=still, error=_shell_error_message(proj_outcome.code))

    # Project file is really gone; now try its .bak in a separate call
    bak = targets[1] if len(targets) > 1 else None
    remaining: tuple[Path, ...] = ()
    if bak is not None and bak.exists():
        do_recycle([bak])
        if bak.exists():
            remaining = (bak,)

    cache_deleted = _remove_cache_dir(cache_target, base)
    if remaining:
        return DeleteBookResult(status="partial", remaining=remaining, cache_deleted=cache_deleted)
    return DeleteBookResult(status="deleted", cache_deleted=cache_deleted)
