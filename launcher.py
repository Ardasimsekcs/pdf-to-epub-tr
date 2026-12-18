"""EPUBArchiver başlatıcısı — PyInstaller (--onedir --windowed) giriş noktası.

%LOCALAPPDATA%\\EPUBArchiver\\app\\ altındaki en yeni geçerli uygulama sürümünü
``sys.path`` başına ekleyip ``EPUBArchiverApp.main()`` çağırır. İçe aktarma veya
başlangıç hatası olursa sürümü bozuk işaretleyip bir önceki geçerli sürüme,
hepsi başarısızsa paket içindeki gömülü sürüme otomatik geri döner.
"""
from __future__ import annotations

import importlib
import importlib.abc
import importlib.machinery
import logging
import sys
import traceback
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

from epubarchiver.log import setup_logging
from epubarchiver.paths import app_updates_dir
from epubarchiver.updater import mark_version_broken, record_launch_fallback, resolve_launch_versions
from epubarchiver.version import RUNTIME_VERSION

log = logging.getLogger("EPUBArchiver.launcher")

_OVERRIDE_PREFIXES = ("EPUBArchiverApp", "epub_uretici", "epubarchiver")


class _UpdatePathFinder(importlib.abc.MetaPathFinder):
    """Yalnızca uygulama modüllerini kurulu güncelleme klasöründen yükler.

    PyInstaller paketlerinde ``PyiFrozenImporter`` ``PathFinder``'dan önce yer
    aldığı için güncelleme klasörünü ``sys.meta_path[0]`` üzerinden öne geçirir.
    """

    def __init__(self, root: Path) -> None:
        self.root = root

    def find_spec(
        self,
        fullname: str,
        path: object = None,
        target: ModuleType | None = None,
    ) -> importlib.machinery.ModuleSpec | None:
        if not any(fullname == p or fullname.startswith(p + ".") for p in _OVERRIDE_PREFIXES):
            return None
        search_path = list(path) if path is not None else [str(self.root)]
        return importlib.machinery.PathFinder.find_spec(fullname, search_path, target)


def _purge_app_modules() -> None:
    for name in list(sys.modules):
        if any(name == prefix or name.startswith(prefix + ".") for prefix in _OVERRIDE_PREFIXES):
            sys.modules.pop(name, None)
    importlib.invalidate_caches()


def _run_bundled(argv: list[str]) -> int:
    import EPUBArchiverApp

    result = EPUBArchiverApp.main(argv)
    return 0 if result is None else int(result)


def _run_candidate(candidate_dir: Path, argv: list[str]) -> int:
    candidate_str = str(candidate_dir)
    finder = _UpdatePathFinder(candidate_dir)
    saved_path = list(sys.path)
    sys.path.insert(0, candidate_str)
    sys.meta_path.insert(0, finder)
    try:
        _purge_app_modules()
        module = importlib.import_module("EPUBArchiverApp")
        entry = getattr(module, "main", None)
        if not callable(entry):
            raise RuntimeError(f"EPUBArchiverApp.main bulunamadı: {candidate_dir}")
        result = entry(argv)
        return 0 if result is None else int(result)
    finally:
        if finder in sys.meta_path:
            sys.meta_path.remove(finder)
        sys.path[:] = saved_path


def launch(
    argv: list[str] | None = None,
    *,
    app_dir: Path | None = None,
    runtime_version: str = RUNTIME_VERSION,
    fallback_main: Callable[[list[str]], int] | None = None,
) -> int:
    args = list(sys.argv if argv is None else argv)
    setup_logging()
    root = Path(app_dir) if app_dir is not None else app_updates_dir()
    candidates = resolve_launch_versions(root, current_runtime_version=runtime_version)

    for candidate_dir in candidates:
        version = candidate_dir.name
        log.info("Kurulu sürüm başlatılıyor: %s (%s)", version, candidate_dir)
        try:
            return _run_candidate(candidate_dir, args)
        except Exception:
            error_text = traceback.format_exc()
            log.exception("Sürüm %s başlatılamadı; önceki sürüme geri dönülüyor", version)
            _purge_app_modules()
            fallback = mark_version_broken(version, app_dir=root, current_runtime_version=runtime_version)
            try:
                record_launch_fallback(version, error_text, app_dir=root, fallback_version=fallback)
            except OSError:
                log.warning("Sürüm geri dönüş bilgisi kaydedilemedi", exc_info=True)

    log.info("Gömülü uygulama sürümü başlatılıyor")
    _purge_app_modules()
    if fallback_main is not None:
        return int(fallback_main(args))
    return _run_bundled(args)


if __name__ == "__main__":
    sys.exit(launch())
