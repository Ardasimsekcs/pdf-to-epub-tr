from __future__ import annotations

import ast
import importlib.util
import sys
from pathlib import Path

import pytest

from epubarchiver.version import RUNTIME_VERSION

ROOT = Path(__file__).resolve().parent.parent
RUNTIME_MODULES_FILE = Path(__file__).resolve().parent / "data" / f"runtime_{RUNTIME_VERSION}_modules.txt"
APP_PREFIXES = ("EPUBArchiverApp", "epub_uretici", "epubarchiver")
NEW_UI_MODULES = {"webview", "webview.dom", "webview.platforms", "webview.platforms.winforms", "webview.util", "clr", "System", "Microsoft.Web.WebView2.Core"}
"""Only the new interface may use these until the installer of stage 11 brings them."""
TOP_LEVEL_FILES = ("EPUBArchiverApp.py", "epub_uretici.py", "launcher.py")


def _is_app_module(name: str) -> bool:
    return any(name == prefix or name.startswith(prefix + ".") for prefix in APP_PREFIXES)


def _is_known_module(name: str) -> bool:
    if name in sys.builtin_module_names:
        return True
    try:
        return importlib.util.find_spec(name) is not None
    except (ModuleNotFoundError, ValueError, ImportError):
        return False


def load_runtime_modules(path: Path = RUNTIME_MODULES_FILE) -> set[str]:
    assert path.is_file(), (
        f"Çalışma ortamı modül listesi bulunamadı: {path}. "
        f"RUNTIME_VERSION {RUNTIME_VERSION!r} için modül listesi oluşturulmalıdır."
    )
    modules: set[str] = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            modules.add(stripped)
    return modules


def collect_external_imports(source: str, filename: str = "<string>") -> list[tuple[int, str]]:
    """Return ``(lineno, module_name)`` pairs for all non-app imports in ``source``."""
    tree = ast.parse(source, filename=filename)
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                name = alias.name
                if name and not _is_app_module(name):
                    found.append((node.lineno, name))
        elif isinstance(node, ast.ImportFrom):
            if node.level > 0 or not node.module:
                continue
            mod = node.module
            if _is_app_module(mod):
                continue
            found.append((node.lineno, mod))
            for alias in node.names:
                if alias.name == "*":
                    continue
                submod = f"{mod}.{alias.name}"
                if _is_known_module(submod):
                    found.append((node.lineno, submod))
    return found


def iter_app_python_files(root: Path = ROOT) -> list[Path]:
    files = sorted((root / "epubarchiver").rglob("*.py"))
    for rel in TOP_LEVEL_FILES:
        path = root / rel
        if path.is_file():
            files.append(path)
    return files


def find_missing_runtime_imports(
    sources: list[tuple[str, str]],
    allowed_modules: set[str],
) -> list[tuple[str, int, str]]:
    allowed = allowed_modules | set(sys.builtin_module_names)
    missing: list[tuple[str, int, str]] = []
    for label, source in sources:
        for lineno, mod_name in collect_external_imports(source, filename=label):
            if mod_name not in allowed:
                missing.append((label, lineno, mod_name))
    missing.sort()
    return missing


def format_missing_error(missing: list[tuple[str, int, str]]) -> str:
    details = "\n".join(f"  - {label}:{lineno} -> {mod}" for label, lineno, mod in missing)
    return (
        f"RUNTIME_VERSION {RUNTIME_VERSION!r} ortamında bulunmayan modüller içe aktarılıyor. "
        f"RUNTIME_VERSION artırılmalı ve yeni kurulum dağıtılmalı (veya gömülü bir alternatif kullanılmalı):\n"
        f"{details}"
    )


def test_all_app_imports_exist_in_runtime() -> None:
    runtime_modules = load_runtime_modules()
    sources = [
        (path.relative_to(ROOT).as_posix(), path.read_text(encoding="utf-8"))
        for path in iter_app_python_files()
    ]
    missing = [
        found
        for found in find_missing_runtime_imports(sources, runtime_modules)
        if not (found[0].startswith("epubarchiver/web/") and found[2] in NEW_UI_MODULES)
    ]
    assert not missing, format_missing_error(missing)


def test_missing_module_reports_runtime_version_bump() -> None:
    runtime_modules = load_runtime_modules()
    missing = find_missing_runtime_imports(
        [("epubarchiver/epub_template.py", "from xml.etree import ElementTree as ET\n")],
        runtime_modules,
    )
    assert missing == [
        ("epubarchiver/epub_template.py", 1, "xml.etree"),
        ("epubarchiver/epub_template.py", 1, "xml.etree.ElementTree"),
    ]
    message = format_missing_error(missing)
    assert "RUNTIME_VERSION artırılmalı ve yeni kurulum dağıtılmalı" in message
