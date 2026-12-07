"""Küçük uygulama güncelleme paketi üreticisi (`dist/app-<sürüm>.zip` + `.sha256`).

Kullanım:
    python build_scripts/build_app_zip.py [--output-dir dist]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from epubarchiver.updater import CHANGELOG_NAME, MANIFEST_NAME, SHA256_SUFFIX, compute_sha256
from epubarchiver.version import APP_VERSION, RUNTIME_VERSION

_TOP_LEVEL_FILES = ("EPUBArchiverApp.py", "epub_uretici.py", CHANGELOG_NAME)
_SKIP_DIR_NAMES = {"__pycache__", ".pytest_cache", ".mypy_cache"}
_SKIP_SUFFIXES = {".pyc", ".pyo", ".pyd", ".tmp", ".bak"}


def collect_app_files(root: Path) -> list[tuple[Path, str]]:
    """Pakete girecek kaynak dosyaları `(mutlak_yol, arşiv_yolu)` olarak toplar."""
    collected: list[tuple[Path, str]] = []
    for name in _TOP_LEVEL_FILES:
        path = root / name
        if not path.is_file():
            raise FileNotFoundError(f"Güncelleme paketi için gerekli dosya bulunamadı: {path}")
        collected.append((path, name))

    pkg_root = root / "epubarchiver"
    if not pkg_root.is_dir():
        raise FileNotFoundError(f"epubarchiver paketi bulunamadı: {pkg_root}")
    for path in sorted(pkg_root.rglob("*")):
        if not path.is_file():
            continue
        rel_parts = path.relative_to(root).parts
        if any(part in _SKIP_DIR_NAMES or part.startswith(".") for part in rel_parts):
            continue
        if path.suffix.lower() in _SKIP_SUFFIXES:
            continue
        collected.append((path, path.relative_to(root).as_posix()))

    # Opsiyonel depo dışı telemetri yapılandırması (gizli URL/anahtar depoya yazılmaz)
    telemetry_candidates: list[Path] = []
    if env_cfg := os.environ.get("EPUBARCHIVER_TELEMETRY_CONFIG"):
        telemetry_candidates.append(Path(env_cfg))
    telemetry_candidates.append(Path.home() / ".epubarchiver-telemetry.json")
    for cfg in telemetry_candidates:
        if cfg.is_file():
            collected.append((cfg, "resources/telemetry_config.json"))
            break

    collected.sort(key=lambda pair: pair[1])
    return collected


def build_app_zip(
    root: Path = ROOT,
    output_dir: Path | None = None,
    *,
    app_version: str = APP_VERSION,
    runtime_version: str = RUNTIME_VERSION,
) -> tuple[Path, Path]:
    """``app-<sürüm>.zip`` ve ``app-<sürüm>.zip.sha256`` dosyalarını atomik olarak üretir."""
    root = Path(root).resolve()
    out_dir = Path(output_dir).resolve() if output_dir is not None else root / "dist"
    out_dir.mkdir(parents=True, exist_ok=True)

    files = collect_app_files(root)
    file_hashes: dict[str, str] = {}
    for source, arcname in files:
        file_hashes[arcname] = hashlib.sha256(source.read_bytes()).hexdigest()

    manifest = {
        "app_version": app_version,
        "runtime_version": str(runtime_version),
        "files": file_hashes,
    }
    manifest_bytes = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")

    zip_name = f"app-{app_version}.zip"
    zip_path = out_dir / zip_name
    sha_path = out_dir / (zip_name + SHA256_SUFFIX)

    tmp_zip: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(dir=out_dir, prefix=".app-zip-", suffix=".tmp", delete=False) as handle:
            tmp_zip = Path(handle.name)
        with zipfile.ZipFile(tmp_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
            archive.writestr(MANIFEST_NAME, manifest_bytes)
            for source, arcname in files:
                archive.write(source, arcname=arcname)
        os.replace(tmp_zip, zip_path)
    except BaseException:
        if tmp_zip is not None and tmp_zip.exists():
            tmp_zip.unlink(missing_ok=True)
        raise

    digest = compute_sha256(zip_path)
    tmp_sha: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=out_dir,
            prefix=".app-sha-",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_sha = Path(handle.name)
            handle.write(f"{digest}  {zip_name}\n")
        os.replace(tmp_sha, sha_path)
    except BaseException:
        if tmp_sha is not None and tmp_sha.exists():
            tmp_sha.unlink(missing_ok=True)
        raise

    return zip_path, sha_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="EPUBArchiver küçük güncelleme paketi oluşturur.")
    parser.add_argument("--root", type=Path, default=ROOT, help="Proje kök dizini")
    parser.add_argument("--output-dir", type=Path, default=None, help="Çıktı klasörü (varsayılan: dist)")
    parser.add_argument("--version", default=APP_VERSION, help="Uygulama sürümü")
    parser.add_argument("--runtime-version", default=RUNTIME_VERSION, help="Çalışma ortamı sürümü")
    parsed = parser.parse_args(argv)

    zip_path, sha_path = build_app_zip(
        root=parsed.root,
        output_dir=parsed.output_dir,
        app_version=parsed.version,
        runtime_version=parsed.runtime_version,
    )
    digest = sha_path.read_text(encoding="utf-8").strip()
    print(f"Paket oluşturuldu: {zip_path} ({zip_path.stat().st_size:,} bayt)")
    print(f"SHA-256 dosyası : {sha_path}")
    print(f"Özet            : {digest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
