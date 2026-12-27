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

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from epubarchiver.signing_key import UPDATE_PUBLIC_KEY_HEX
from epubarchiver.updater import CHANGELOG_NAME, MANIFEST_NAME, SHA256_SUFFIX, SIG_SUFFIX, compute_sha256
from epubarchiver.version import APP_VERSION, RUNTIME_VERSION

_TOP_LEVEL_FILES = ("EPUBArchiverApp.py", "epub_uretici.py", CHANGELOG_NAME, "KULLANIM.pdf")
_OPTIONAL_RESOURCE_FILES = ("resources/terim_sozlugu.json",)
_SKIP_DIR_NAMES = {"__pycache__", ".pytest_cache", ".mypy_cache"}
_SKIP_SUFFIXES = {".pyc", ".pyo", ".pyd", ".tmp", ".bak", ".key"}
DEFAULT_SIGNING_KEY_PATH = Path.home() / ".epubarchiver-signing.key"


def locate_signing_key(explicit: Path | None = None) -> Path:
    if explicit is not None:
        return Path(explicit)
    env_key = os.environ.get("EPUBARCHIVER_SIGNING_KEY")
    if env_key:
        return Path(env_key)
    return DEFAULT_SIGNING_KEY_PATH


def read_signing_key(key_path: Path) -> Ed25519PrivateKey:
    """Read raw 32-byte Ed25519 private key stored as a single 64-char hex line."""
    if not key_path.is_file():
        raise FileNotFoundError(
            f"İmza özel anahtarı bulunamadı: {key_path}\n"
            "Yeni bir Ed25519 imza anahtarı üretmek ve açık anahtarı programa gömmek için çalıştırın:\n"
            "    .venv\\Scripts\\python build_scripts\\build_app_zip.py --init-key\n"
            "ÖNEMLİ: Oluşan özel anahtar dosyasını mutlaka güvenli bir yere yedekleyin!"
        )
    raw = key_path.read_text(encoding="utf-8").strip().split()[0]
    if len(raw) != 64:
        raise ValueError(f"Geçersiz Ed25519 özel anahtar biçimi (64 hex karakter bekleniyor): {key_path}")
    return Ed25519PrivateKey.from_private_bytes(bytes.fromhex(raw))


def init_signing_key(root: Path = ROOT, key_path: Path | None = None) -> tuple[Path, str, bool]:
    """Create ``%USERPROFILE%\\.epubarchiver-signing.key`` if missing (never overwriting an
    existing key) and embed the corresponding public key into ``epubarchiver/signing_key.py``."""
    target = locate_signing_key(key_path)
    created = False
    if target.is_file():
        priv = read_signing_key(target)
    else:
        priv = Ed25519PrivateKey.generate()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(priv.private_bytes_raw().hex() + "\n", encoding="utf-8")
        created = True
    pub_hex = priv.public_key().public_bytes_raw().hex()
    pub_module = Path(root).resolve() / "epubarchiver" / "signing_key.py"
    pub_module.write_text(
        '"""Güncelleme paketlerini doğrulamak için programa gömülü Ed25519 açık anahtarı.\n\n'
        'Özel anahtar (`%USERPROFILE%\\\\.epubarchiver-signing.key`) ASLA depoya yazılmaz.\n'
        'Anahtar üretmek ve bu dosyaya açık anahtarı işlemek için:\n'
        '    .venv\\\\Scripts\\\\python build_scripts\\\\build_app_zip.py --init-key\n'
        '"""\n'
        "from __future__ import annotations\n\n"
        f'UPDATE_PUBLIC_KEY_HEX: str = "{pub_hex}"\n',
        encoding="utf-8",
    )
    return target, pub_hex, created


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
        if rel_parts[:2] == ("epubarchiver", "ui"):  # the old PyQt6 window: runtime 3 has no PyQt6
            continue
        if path.suffix.lower() in _SKIP_SUFFIXES:
            continue
        collected.append((path, path.relative_to(root).as_posix()))

    for rel in _OPTIONAL_RESOURCE_FILES:
        res_path = root / rel
        if res_path.is_file():
            collected.append((res_path, rel))

    # Opsiyonel depo dışı telemetri yapılandırması (gizli URL/anahtar depoya yazılmaz)
    telemetry_candidates: list[Path] = []
    if env_cfg := os.environ.get("EPUBARCHIVER_TELEMETRY_CONFIG"):
        telemetry_candidates.append(Path(env_cfg))
    telemetry_candidates.append(Path.home() / ".epubarchiver-telemetry.json")
    for cfg in telemetry_candidates:
        try:
            if cfg.is_file() and os.access(cfg, os.R_OK):
                cfg.read_bytes()
                collected.append((cfg, "resources/telemetry_config.json"))
                break
        except OSError:
            continue

    collected.sort(key=lambda pair: pair[1])
    return collected


def build_app_zip(
    root: Path = ROOT,
    output_dir: Path | None = None,
    *,
    app_version: str = APP_VERSION,
    runtime_version: str = RUNTIME_VERSION,
    signing_key_path: Path | None = None,
    require_signature: bool = True,
) -> tuple[Path, Path]:
    """``app-<sürüm>.zip``, ``.sha256`` ve Ed25519 ``.sig`` dosyalarını atomik olarak üretir."""
    root = Path(root).resolve()
    out_dir = Path(output_dir).resolve() if output_dir is not None else root / "dist"
    out_dir.mkdir(parents=True, exist_ok=True)

    priv_key: Ed25519PrivateKey | None = None
    key_file = locate_signing_key(signing_key_path)
    if require_signature or key_file.is_file():
        priv_key = read_signing_key(key_file)
        derived_pub = priv_key.public_key().public_bytes_raw().hex()
        if UPDATE_PUBLIC_KEY_HEX and derived_pub != UPDATE_PUBLIC_KEY_HEX.strip().lower():
            raise ValueError(
                "Özel imza anahtarı, epubarchiver/signing_key.py içindeki gömülü açık anahtarla uyuşmuyor!"
            )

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

    if priv_key is not None:
        sig_path = out_dir / (zip_name + SIG_SUFFIX)
        sig_hex = priv_key.sign(zip_path.read_bytes()).hex()
        tmp_sig: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=out_dir,
                prefix=".app-sig-",
                suffix=".tmp",
                delete=False,
            ) as handle:
                tmp_sig = Path(handle.name)
                handle.write(f"{sig_hex}  {zip_name}\n")
            os.replace(tmp_sig, sig_path)
        except BaseException:
            if tmp_sig is not None and tmp_sig.exists():
                tmp_sig.unlink(missing_ok=True)
            raise

    return zip_path, sha_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="EPUBArchiver küçük güncelleme paketi oluşturur.")
    parser.add_argument("--root", type=Path, default=ROOT, help="Proje kök dizini")
    parser.add_argument("--output-dir", type=Path, default=None, help="Çıktı klasörü (varsayılan: dist)")
    parser.add_argument("--version", default=APP_VERSION, help="Uygulama sürümü")
    parser.add_argument("--runtime-version", default=RUNTIME_VERSION, help="Çalışma ortamı sürümü")
    parser.add_argument("--signing-key", type=Path, default=None, help="Ed25519 özel anahtar dosyası")
    parser.add_argument("--init-key", action="store_true", help="Özel imza anahtarı üret ve açık anahtarı programa göm")
    parser.add_argument("--allow-unsigned", action="store_true", help="Yalnızca geliştirme testi için imzasız paket üret")
    parsed = parser.parse_args(argv)

    if parsed.init_key:
        key_file, pub_hex, created = init_signing_key(root=parsed.root, key_path=parsed.signing_key)
        state = "oluşturuldu" if created else "mevcut anahtar korundu"
        print(f"Özel anahtar ({state}): {key_file}")
        print(f"Açık anahtar (signing_key.py içine yazıldı): {pub_hex}")
        print("UYARI: Özel anahtar dosyasını güvenli bir yere yedekleyin; kaybolursa mevcut kullanıcılara güncelleme gönderilemez.")
        return 0

    zip_path, sha_path = build_app_zip(
        root=parsed.root,
        output_dir=parsed.output_dir,
        app_version=parsed.version,
        runtime_version=parsed.runtime_version,
        signing_key_path=parsed.signing_key,
        require_signature=not parsed.allow_unsigned,
    )
    digest = sha_path.read_text(encoding="utf-8").strip()
    sig_path = zip_path.with_name(zip_path.name + SIG_SUFFIX)
    print(f"Paket oluşturuldu: {zip_path} ({zip_path.stat().st_size:,} bayt)")
    print(f"SHA-256 dosyası : {sha_path}")
    if sig_path.is_file():
        print(f"Ed25519 imzası  : {sig_path}")
    print(f"Özet            : {digest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
