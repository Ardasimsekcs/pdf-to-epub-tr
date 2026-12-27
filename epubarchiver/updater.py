"""İki parçalı güncelleme paketi doğrulama, kurulum ve sürüm çözümleme motoru."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path, PurePosixPath, PureWindowsPath

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .paths import app_updates_dir, log_dir
from .signing_key import UPDATE_PUBLIC_KEY_HEX
from .version import APP_VERSION, RUNTIME_VERSION

log = logging.getLogger(__name__)

GITHUB_REPO = "Ardasimsekcs/pdf-to-epub-tr"
LATEST_RELEASE_API = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
RELEASES_PAGE_URL = f"https://github.com/{GITHUB_REPO}/releases"
MANIFEST_NAME = "manifest.json"
ACTIVE_STATE_NAME = "active.json"
FALLBACK_STATE_NAME = "last_fallback.json"
CHANGELOG_NAME = "CHANGELOG.md"
ENTRY_SCRIPT_NAME = "EPUBArchiverApp.py"
SHA256_SUFFIX = ".sha256"
SIG_SUFFIX = ".sig"

_CHUNK_SIZE = 1024 * 1024
_CREATE_NO_WINDOW = 0x08000000
_DETACHED_PROCESS = 0x00000008
_HEX64 = re.compile(r"^[0-9a-fA-F]{64}$")
_HEX128 = re.compile(r"^[0-9a-fA-F]{128}$")
_SAFE_VERSION = re.compile(r"^[0-9A-Za-z][0-9A-Za-z._+-]{0,63}$")
_HEADING_RE = re.compile(r"^##\s+\[?v?([^\]\s]+)\]?(?:\s|$)")
_LINK_REF_RE = re.compile(r"^\[[^\]]+\]:\s+\S+")


class UpdateError(Exception):
    """Güncelleme paketi doğrulama veya kurulum hatası."""


class Sha256MismatchError(UpdateError):
    """Paketin SHA-256 özeti beklenen değerle uyuşmuyor."""


class SignatureError(UpdateError):
    """Güncelleme paketinin Ed25519 dijital imzası eksik veya geçersiz."""


class UnsafeArchiveError(UpdateError):
    """Arşiv içinde güvenli olmayan dosya yolu (path traversal / mutlak yol / sembolik bağ)."""


class RuntimeMismatchError(UpdateError):
    """Güncelleme paketi farklı bir çalışma ortamı sürümü gerektiriyor."""

    def __init__(self, message: str, info: UpdateInfo | None = None) -> None:
        super().__init__(message)
        self.info = info


@dataclass
class UpdateInfo:
    zip_path: Path
    app_version: str
    runtime_version: str
    current_app_version: str
    current_runtime_version: str
    sha256: str
    sha256_verified: bool
    sha256_source: str | None = None
    changelog: str = ""
    files: list[str] = field(default_factory=list)
    runtime_compatible: bool = True
    signature_verified: bool = False


@dataclass
class InstallResult:
    version: str
    target_dir: Path
    previous_version: str | None
    info: UpdateInfo


@dataclass(frozen=True)
class LaunchFallbackInfo:
    failed_version: str
    error: str = ""
    timestamp: str = ""
    fallback_version: str | None = None
    notified: bool = False


@dataclass(frozen=True)
class RemoteRelease:
    version: str
    notes: str
    release_url: str
    app_zip_url: str | None = None
    app_zip_name: str | None = None
    sha256_url: str | None = None
    sig_url: str | None = None
    installer_url: str | None = None

    @property
    def full_download_url(self) -> str:
        return self.installer_url or self.release_url


def compute_sha256(path: Path) -> str:
    """Dosyanın küçük harfli 64 karakterlik SHA-256 özetini hesaplar."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(_CHUNK_SIZE)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def normalize_sha256(text: str) -> str:
    """Kullanıcı girdisinden veya `.sha256` satırından 64 karakterlik özeti ayıklar."""
    stripped = text.strip()
    if not stripped:
        raise UpdateError("SHA-256 değeri boş.")
    token = stripped.split()[0].strip().lstrip("*")
    if not _HEX64.match(token):
        raise UpdateError(f"Geçersiz SHA-256 biçimi: {token!r}")
    return token.lower()


def sidecar_sha256_path(zip_path: Path) -> Path:
    return zip_path.with_name(zip_path.name + SHA256_SUFFIX)


def sidecar_sig_path(zip_path: Path) -> Path:
    return zip_path.with_name(zip_path.name + SIG_SUFFIX)


def read_sig_file(path: Path) -> bytes:
    """`.sig` dosyasından 64 baytlık Ed25519 imzasını (128 hex karakter) okur."""
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise SignatureError(f"İmza dosyası okunamadı: {exc}") from exc
    for line in raw.splitlines():
        cleaned = line.strip()
        if cleaned and not cleaned.startswith("#"):
            token = cleaned.split()[0].strip()
            if not _HEX128.match(token):
                raise SignatureError("Geçersiz Ed25519 imza biçimi.")
            return bytes.fromhex(token)
    raise SignatureError(f"İmza dosyası boş: {path.name}")


def verify_zip_signature(
    zip_path: Path,
    public_key_hex: str | None = None,
    sig_path: Path | None = None,
) -> bool:
    """`zip_path` dosyasının yanındaki `.sig` Ed25519 imzasını doğrular; hata durumunda `SignatureError` fırlatır."""
    key_hex = (UPDATE_PUBLIC_KEY_HEX if public_key_hex is None else public_key_hex).strip()
    if not key_hex or not _HEX64.match(key_hex):
        raise SignatureError(
            "Bu kurulumda güncelleme doğrulama açık anahtarı tanımlı değil; imzasız paketler kabul edilmez."
        )
    target_sig = sig_path if sig_path is not None else sidecar_sig_path(zip_path)
    if not target_sig.is_file():
        raise SignatureError(
            f"Dijital imza dosyası bulunamadı ({target_sig.name}). İmzasız güncelleme paketleri güvenlik gereği reddedilir."
        )
    signature = read_sig_file(target_sig)
    try:
        public_key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(key_hex))
    except ValueError as exc:
        raise SignatureError(f"Gömülü Ed25519 açık anahtarı geçersiz: {exc}") from exc
    try:
        payload = zip_path.read_bytes()
    except OSError as exc:
        raise SignatureError(f"İmza doğrulaması için paket okunamadı: {exc}") from exc
    try:
        public_key.verify(signature, payload)
    except InvalidSignature as exc:
        raise SignatureError("Güncelleme paketinin Ed25519 dijital imzası geçersiz (paket değiştirilmiş olabilir).") from exc
    return True


def read_sha256_file(path: Path) -> str:
    """`.sha256` dosyasından beklenen özeti okur (`<hash>  <dosya>` veya yalnız `<hash>`)."""
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise UpdateError(f"SHA-256 dosyası okunamadı: {exc}") from exc
    for line in raw.splitlines():
        cleaned = line.strip()
        if cleaned and not cleaned.startswith("#"):
            return normalize_sha256(cleaned)
    raise UpdateError(f"SHA-256 dosyası boş: {path.name}")


def parse_version(version: str) -> tuple[tuple[int, int | str], ...]:
    """Sürüm dizgesini karşılaştırılabilir demete çevirir (`0.10.0` > `0.2.0`)."""
    parts: list[tuple[int, int | str]] = []
    for token in re.split(r"[.\-+]", version.strip()):
        if not token:
            continue
        if token.isdigit():
            parts.append((1, int(token)))
        else:
            parts.append((0, token.lower()))
    return tuple(parts)


def extract_changelog_section(text: str, version: str) -> str:
    """Keep a Changelog metninden yalnızca istenen ``version`` bölümünün notlarını çıkarır."""
    target = version.strip().lstrip("vV")
    if not target:
        return ""
    lines = text.splitlines()
    collecting = False
    collected: list[str] = []
    for line in lines:
        match = _HEADING_RE.match(line)
        if match:
            found = match.group(1).strip()
            if collecting:
                break
            if found == target:
                collecting = True
                continue
        elif collecting:
            if _LINK_REF_RE.match(line):
                continue
            collected.append(line)
    while collected and not collected[0].strip():
        collected.pop(0)
    while collected and not collected[-1].strip():
        collected.pop()
    return "\n".join(collected)


def _validate_version_name(version: str) -> str:
    cleaned = version.strip()
    if not cleaned or cleaned in {".", ".."} or not _SAFE_VERSION.match(cleaned):
        raise UpdateError(f"Geçersiz sürüm adı: {version!r}")
    return cleaned


def _validate_zip_member(info: zipfile.ZipInfo) -> Path | None:
    """Zip girdisinin path traversal veya mutlak yol içermediğini doğrular.

    Klasör girdileri için ``None``, dosya girdileri için güvenli göreli ``Path`` döner.
    """
    raw = info.filename
    if not raw or "\x00" in raw:
        raise UnsafeArchiveError(f"Geçersiz arşiv girdisi: {raw!r}")
    if raw.startswith(("/", "\\")):
        raise UnsafeArchiveError(f"Mutlak arşiv yolu reddedildi: {raw!r}")
    win = PureWindowsPath(raw)
    posix = PurePosixPath(raw.replace("\\", "/"))
    if win.drive or win.is_absolute() or posix.is_absolute():
        raise UnsafeArchiveError(f"Mutlak arşiv yolu reddedildi: {raw!r}")
    parts = [part for part in posix.parts if part not in ("", ".")]
    if any(part == ".." for part in parts):
        raise UnsafeArchiveError(f"Üst dizine çıkan arşiv yolu reddedildi: {raw!r}")
    mode = (info.external_attr >> 16) & 0xFFFF
    if mode and stat.S_ISLNK(mode):
        raise UnsafeArchiveError(f"Sembolik bağ içeren arşiv girdisi reddedildi: {raw!r}")
    if info.is_dir() or raw.endswith(("/", "\\")):
        return None
    if not parts:
        raise UnsafeArchiveError(f"Boş arşiv dosya yolu: {raw!r}")
    return Path(*parts)


def _canonical_member_key(rel_path: Path) -> str:
    return rel_path.as_posix()


def _validate_manifest_files(manifest: dict[str, object], members: dict[str, zipfile.ZipInfo], archive: zipfile.ZipFile) -> list[str]:
    files_obj = manifest.get("files")
    if files_obj is None:
        return sorted(members)
    if isinstance(files_obj, list):
        file_list: list[str] = []
        for entry in files_obj:
            if not isinstance(entry, str) or not entry.strip():
                raise UpdateError("manifest.json içindeki 'files' listesi geçersiz.")
            rel = _validate_zip_member(zipfile.ZipInfo(entry))
            if rel is None:
                raise UpdateError(f"manifest.json içinde geçersiz dosya yolu: {entry!r}")
            key = _canonical_member_key(rel)
            if key not in members:
                raise UpdateError(f"manifest.json dosyasında bildirilen girdi arşivde yok: {key}")
            file_list.append(key)
        extra = sorted(set(members) - set(file_list) - {MANIFEST_NAME})
        if extra:
            raise UpdateError(f"Arşivde manifest.json içinde listelenmeyen dosya var: {extra[0]}")
        return sorted(file_list)
    if isinstance(files_obj, dict):
        file_list = []
        for entry, expected_hash in files_obj.items():
            if not isinstance(entry, str) or not isinstance(expected_hash, str):
                raise UpdateError("manifest.json içindeki 'files' sözlüğü geçersiz.")
            rel = _validate_zip_member(zipfile.ZipInfo(entry))
            if rel is None:
                raise UpdateError(f"manifest.json içinde geçersiz dosya yolu: {entry!r}")
            key = _canonical_member_key(rel)
            if key not in members:
                raise UpdateError(f"manifest.json dosyasında bildirilen girdi arşivde yok: {key}")
            expected = normalize_sha256(expected_hash)
            actual = hashlib.sha256(archive.read(members[key])).hexdigest()
            if actual != expected:
                raise Sha256MismatchError(f"Arşiv içindeki dosya bütünlüğü bozuk: {key}")
            file_list.append(key)
        extra = sorted(set(members) - set(file_list) - {MANIFEST_NAME})
        if extra:
            raise UpdateError(f"Arşivde manifest.json içinde listelenmeyen dosya var: {extra[0]}")
        return sorted(file_list)
    raise UpdateError("manifest.json içindeki 'files' alanı liste veya sözlük olmalıdır.")


def inspect_update(
    zip_path: Path,
    expected_sha256: str | None = None,
    *,
    current_app_version: str = APP_VERSION,
    current_runtime_version: str = RUNTIME_VERSION,
    check_runtime: bool = True,
    require_sha256: bool = False,
    require_signature: bool = True,
    public_key_hex: str | None = None,
    sig_path: Path | None = None,
) -> UpdateInfo:
    """Güncelleme zip paketini doğrular ve üstverisini + yeni sürüm notlarını döndürür."""
    zip_path = Path(zip_path)
    if not zip_path.is_file():
        raise UpdateError(f"Güncelleme dosyası bulunamadı: {zip_path}")

    sig_verified = False
    if require_signature:
        sig_verified = verify_zip_signature(zip_path, public_key_hex=public_key_hex, sig_path=sig_path)

    actual_sha = compute_sha256(zip_path)
    sha_source: str | None = None
    expected_norm: str | None = None
    if expected_sha256 is not None and expected_sha256.strip():
        expected_norm = normalize_sha256(expected_sha256)
        sha_source = "user"
    else:
        sidecar = sidecar_sha256_path(zip_path)
        if sidecar.is_file():
            expected_norm = read_sha256_file(sidecar)
            sha_source = "file"

    if expected_norm is not None:
        if actual_sha != expected_norm:
            raise Sha256MismatchError(
                f"SHA-256 doğrulaması başarısız.\nBeklenen: {expected_norm}\nHesaplanan: {actual_sha}"
            )
        sha_verified = True
    else:
        if require_sha256:
            raise UpdateError("SHA-256 doğrulama dosyası (.sha256) veya değeri bulunamadı.")
        sha_verified = False

    try:
        with zipfile.ZipFile(zip_path, "r") as archive:
            members: dict[str, zipfile.ZipInfo] = {}
            for item in archive.infolist():
                rel = _validate_zip_member(item)
                if rel is not None:
                    members[_canonical_member_key(rel)] = item

            if MANIFEST_NAME not in members:
                raise UpdateError("Geçersiz güncelleme paketi: manifest.json eksik.")
            try:
                manifest_raw = archive.read(members[MANIFEST_NAME]).decode("utf-8")
                manifest = json.loads(manifest_raw)
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise UpdateError(f"manifest.json okunamadı: {exc}") from exc
            if not isinstance(manifest, dict):
                raise UpdateError("manifest.json bir JSON nesnesi olmalıdır.")

            raw_app_ver = manifest.get("app_version")
            raw_runtime_ver = manifest.get("runtime_version")
            if not isinstance(raw_app_ver, str) or not raw_app_ver.strip():
                raise UpdateError("manifest.json içinde 'app_version' eksik.")
            if raw_runtime_ver is None or not str(raw_runtime_ver).strip():
                raise UpdateError("manifest.json içinde 'runtime_version' eksik.")

            app_version = _validate_version_name(raw_app_ver)
            runtime_version = str(raw_runtime_ver).strip()

            if ENTRY_SCRIPT_NAME not in members:
                raise UpdateError(f"Geçersiz güncelleme paketi: {ENTRY_SCRIPT_NAME} eksik.")

            files = _validate_manifest_files(manifest, members, archive)

            changelog = ""
            if CHANGELOG_NAME in members:
                changelog_text = archive.read(members[CHANGELOG_NAME]).decode("utf-8", errors="replace")
                changelog = extract_changelog_section(changelog_text, app_version)
    except zipfile.BadZipFile as exc:
        raise UpdateError(f"Geçersiz veya bozuk zip dosyası: {zip_path.name}") from exc
    except OSError as exc:
        raise UpdateError(f"Güncelleme paketi okunamadı: {exc}") from exc

    compatible = runtime_version == str(current_runtime_version).strip()
    info = UpdateInfo(
        zip_path=zip_path,
        app_version=app_version,
        runtime_version=runtime_version,
        current_app_version=current_app_version,
        current_runtime_version=str(current_runtime_version).strip(),
        sha256=actual_sha,
        sha256_verified=sha_verified,
        sha256_source=sha_source,
        changelog=changelog,
        files=files,
        runtime_compatible=compatible,
        signature_verified=sig_verified,
    )
    if check_runtime and not compatible:
        raise RuntimeMismatchError(
            f"Bu güncelleme için tam paket gerekli "
            f"(güncelleme çalışma ortamı: {runtime_version}, mevcut çalışma ortamı: {current_runtime_version}).",
            info=info,
        )
    return info


def _write_json_atomic(path: Path, payload: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        if tmp_path is not None and tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise


def read_active_state(app_dir: Path | None = None) -> dict[str, object]:
    root = app_dir or app_updates_dir()
    state_file = root / ACTIVE_STATE_NAME
    if not state_file.is_file():
        return {"schema_version": 1, "active": None, "history": [], "broken": []}
    try:
        data = json.loads(state_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        log.warning("active.json okunamadı, varsayılan durum kullanılacak: %s", state_file)
        return {"schema_version": 1, "active": None, "history": [], "broken": []}
    if not isinstance(data, dict):
        return {"schema_version": 1, "active": None, "history": [], "broken": []}
    active = data.get("active")
    history = [v for v in data.get("history", []) if isinstance(v, str) and v.strip()]
    broken = [v for v in data.get("broken", []) if isinstance(v, str) and v.strip()]
    return {
        "schema_version": 1,
        "active": active if isinstance(active, str) and active.strip() else None,
        "history": history,
        "broken": broken,
    }


def _extract_archive_to_dir(zip_path: Path, dest_dir: Path) -> None:
    dest_resolved = dest_dir.resolve()
    with zipfile.ZipFile(zip_path, "r") as archive:
        for item in archive.infolist():
            rel = _validate_zip_member(item)
            if rel is None:
                continue
            target = (dest_resolved / rel).resolve()
            if not target.is_relative_to(dest_resolved):
                raise UnsafeArchiveError(f"Hedef klasör dışına çıkan yol reddedildi: {item.filename!r}")
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(item, "r") as src, target.open("wb") as dst:
                shutil.copyfileobj(src, dst)


def install_update(
    zip_path: Path,
    *,
    app_dir: Path | None = None,
    expected_sha256: str | None = None,
    current_app_version: str = APP_VERSION,
    current_runtime_version: str = RUNTIME_VERSION,
    require_sha256: bool = False,
    require_signature: bool = True,
    public_key_hex: str | None = None,
    sig_path: Path | None = None,
) -> InstallResult:
    """Doğrulanmış güncelleme paketini ``<app_dir>/<X.Y.Z>/`` altına atomik olarak kurar."""
    info = inspect_update(
        zip_path,
        expected_sha256=expected_sha256,
        current_app_version=current_app_version,
        current_runtime_version=current_runtime_version,
        check_runtime=True,
        require_sha256=require_sha256,
        require_signature=require_signature,
        public_key_hex=public_key_hex,
        sig_path=sig_path,
    )
    root = Path(app_dir) if app_dir is not None else app_updates_dir()
    root.mkdir(parents=True, exist_ok=True)
    target_dir = root / info.app_version
    staging_dir = Path(tempfile.mkdtemp(prefix=f".staging-{info.app_version}-", dir=root))
    backup_dir: Path | None = None
    try:
        _extract_archive_to_dir(info.zip_path, staging_dir)
        if target_dir.exists():
            backup_dir = Path(tempfile.mkdtemp(prefix=f".backup-{info.app_version}-", dir=root))
            backup_dir.rmdir()
            os.replace(target_dir, backup_dir)
        os.replace(staging_dir, target_dir)
    except BaseException:
        if staging_dir.exists():
            shutil.rmtree(staging_dir, ignore_errors=True)
        if backup_dir is not None and backup_dir.exists() and not target_dir.exists():
            try:
                os.replace(backup_dir, target_dir)
            except OSError:
                log.exception("Eski sürüm geri alınamadı: %s", target_dir)
        raise
    else:
        if backup_dir is not None and backup_dir.exists():
            shutil.rmtree(backup_dir, ignore_errors=True)

    state = read_active_state(root)
    previous = state["active"] if isinstance(state.get("active"), str) else None
    history = [v for v in state["history"] if isinstance(v, str) and v != info.app_version]
    history.insert(0, info.app_version)
    broken = [v for v in state["broken"] if isinstance(v, str) and v != info.app_version]
    _write_json_atomic(
        root / ACTIVE_STATE_NAME,
        {
            "schema_version": 1,
            "active": info.app_version,
            "history": history,
            "broken": broken,
        },
    )
    log.info("Güncelleme kuruldu: %s → %s", info.app_version, target_dir)
    return InstallResult(version=info.app_version, target_dir=target_dir, previous_version=previous, info=info)


def _is_valid_installed_version(version_dir: Path, runtime_version: str | None) -> bool:
    if not version_dir.is_dir():
        return False
    manifest_file = version_dir / MANIFEST_NAME
    entry_file = version_dir / ENTRY_SCRIPT_NAME
    if not manifest_file.is_file() or not entry_file.is_file():
        return False
    try:
        manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    if not isinstance(manifest, dict):
        return False
    if runtime_version is not None:
        if str(manifest.get("runtime_version", "")).strip() != str(runtime_version).strip():
            return False
    return True


def resolve_launch_versions(
    app_dir: Path | None = None,
    *,
    current_runtime_version: str | None = RUNTIME_VERSION,
) -> list[Path]:
    """Başlatıcının sırayla deneyeceği geçerli kurulu sürüm klasörlerini döndürür."""
    root = Path(app_dir) if app_dir is not None else app_updates_dir()
    if not root.is_dir():
        return []
    state = read_active_state(root)
    broken = set(state["broken"]) if isinstance(state.get("broken"), list) else set()
    ordered_names: list[str] = []

    active = state.get("active")
    if isinstance(active, str) and active not in broken:
        ordered_names.append(active)
    for name in state.get("history", []):
        if isinstance(name, str) and name not in broken and name not in ordered_names:
            ordered_names.append(name)

    discovered = [
        entry.name
        for entry in root.iterdir()
        if entry.is_dir() and not entry.name.startswith(".") and entry.name not in broken and entry.name not in ordered_names
    ]
    discovered.sort(key=parse_version, reverse=True)
    ordered_names.extend(discovered)

    valid: list[Path] = []
    for name in ordered_names:
        candidate = root / name
        if _is_valid_installed_version(candidate, current_runtime_version):
            valid.append(candidate)
    return valid


def mark_version_broken(
    version: str,
    app_dir: Path | None = None,
    *,
    current_runtime_version: str | None = RUNTIME_VERSION,
) -> str | None:
    """Açılışta hata veren sürümü bozuk işaretler ve bir önceki geçerli sürüme geri döner."""
    root = Path(app_dir) if app_dir is not None else app_updates_dir()
    root.mkdir(parents=True, exist_ok=True)
    state = read_active_state(root)
    broken: list[str] = [v for v in state.get("broken", []) if isinstance(v, str)]
    if version not in broken:
        broken.append(version)
    history: list[str] = [v for v in state.get("history", []) if isinstance(v, str)]

    fallback: str | None = None
    for candidate in history:
        if candidate not in broken and _is_valid_installed_version(root / candidate, current_runtime_version):
            fallback = candidate
            break
    if fallback is None:
        remaining = [
            entry.name
            for entry in root.iterdir()
            if entry.is_dir()
            and not entry.name.startswith(".")
            and entry.name not in broken
            and _is_valid_installed_version(entry, current_runtime_version)
        ]
        remaining.sort(key=parse_version, reverse=True)
        if remaining:
            fallback = remaining[0]

    _write_json_atomic(
        root / ACTIVE_STATE_NAME,
        {
            "schema_version": 1,
            "active": fallback,
            "history": history,
            "broken": broken,
        },
    )
    log.warning("Sürüm bozuk işaretlendi: %s → geri dönüş: %s", version, fallback or "gömülü sürüm")
    return fallback


_LOG_LINE_RE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d{3} [A-Z]+ ")


def _extract_launch_error_from_log(version: str, logs_dir: Path | None = None) -> str:
    """Eski başlatıcı tarafından ``app.log`` içine yazılan açılış hatası izini ayıklar."""
    log_path = (Path(logs_dir) if logs_dir is not None else log_dir()) / "app.log"
    if not log_path.is_file():
        return ""
    try:
        text = log_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    marker = f"Sürüm {version} başlatılamadı"
    idx = text.rfind(marker)
    if idx == -1:
        return ""
    lines = text[idx:].splitlines()
    block: list[str] = []
    for pos, line in enumerate(lines):
        if pos > 0 and _LOG_LINE_RE.match(line):
            break
        block.append(line)
    return "\n".join(block).strip()


def record_launch_fallback(
    failed_version: str,
    error: str,
    *,
    app_dir: Path | None = None,
    fallback_version: str | None = None,
    timestamp: str | None = None,
) -> Path:
    """Başlatılamayıp önceki sürüme dönülen sürümün bilgisini ve hata metnini atomik kaydeder."""
    root = Path(app_dir) if app_dir is not None else app_updates_dir()
    root.mkdir(parents=True, exist_ok=True)
    stamp = timestamp or datetime.now().astimezone().isoformat(timespec="seconds")
    payload = {
        "schema_version": 1,
        "failed_version": str(failed_version).strip(),
        "fallback_version": fallback_version,
        "error": str(error or "").strip(),
        "timestamp": stamp,
        "notified": False,
    }
    target = root / FALLBACK_STATE_NAME
    _write_json_atomic(target, payload)
    return target


def read_launch_fallback(
    app_dir: Path | None = None,
    *,
    logs_dir: Path | None = None,
) -> LaunchFallbackInfo | None:
    """Son sürüm geri dönüş kaydını (varsa ``last_fallback.json``, yoksa ``active.json``) okur."""
    root = Path(app_dir) if app_dir is not None else app_updates_dir()
    if not root.is_dir():
        return None
    fallback_path = root / FALLBACK_STATE_NAME
    if fallback_path.is_file():
        try:
            data = json.loads(fallback_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = None
        if isinstance(data, dict):
            failed = str(data.get("failed_version") or "").strip()
            if failed:
                err = str(data.get("error") or "").strip()
                if not err:
                    err = _extract_launch_error_from_log(failed, logs_dir=logs_dir)
                fb = data.get("fallback_version")
                return LaunchFallbackInfo(
                    failed_version=failed,
                    error=err,
                    timestamp=str(data.get("timestamp") or "").strip(),
                    fallback_version=str(fb).strip() if isinstance(fb, str) and fb.strip() else None,
                    notified=bool(data.get("notified", False)),
                )

    state = read_active_state(root)
    broken = [v for v in state.get("broken", []) if isinstance(v, str) and v.strip()]
    if not broken:
        return None
    failed = broken[-1]
    active = state.get("active")
    return LaunchFallbackInfo(
        failed_version=failed,
        error=_extract_launch_error_from_log(failed, logs_dir=logs_dir),
        fallback_version=str(active).strip() if isinstance(active, str) and active.strip() else None,
        notified=False,
    )


def read_pending_launch_fallback(
    app_dir: Path | None = None,
    *,
    logs_dir: Path | None = None,
    seen_versions: Sequence[str] = (),
) -> LaunchFallbackInfo | None:
    """Kullanıcıya henüz gösterilmemiş sürüm geri dönüş bilgisini döndürür."""
    info = read_launch_fallback(app_dir=app_dir, logs_dir=logs_dir)
    if info is None:
        return None
    if info.notified:
        return None
    if info.failed_version in set(seen_versions):
        return None
    return info


def mark_launch_fallback_notified(app_dir: Path | None = None) -> None:
    """``last_fallback.json`` kaydını kullanıcıya gösterildi olarak işaretler."""
    root = Path(app_dir) if app_dir is not None else app_updates_dir()
    fallback_path = root / FALLBACK_STATE_NAME
    if not fallback_path.is_file():
        return
    try:
        data = json.loads(fallback_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return
    if not isinstance(data, dict) or data.get("notified") is True:
        return
    data["notified"] = True
    _write_json_atomic(fallback_path, data)


def parse_github_release(payload: dict[str, object]) -> RemoteRelease | None:
    """Parse a GitHub Releases API JSON object into a ``RemoteRelease``."""
    if not isinstance(payload, dict):
        return None
    if payload.get("draft") or payload.get("prerelease"):
        return None
    raw_tag = str(payload.get("tag_name") or "").strip()
    version = raw_tag.lstrip("vV")
    if not version or not _SAFE_VERSION.match(version):
        return None
    notes = str(payload.get("body") or "").strip()
    release_url = str(payload.get("html_url") or RELEASES_PAGE_URL).strip() or RELEASES_PAGE_URL

    app_zip_url: str | None = None
    app_zip_name: str | None = None
    sha256_url: str | None = None
    sig_url: str | None = None
    installer_url: str | None = None

    assets = payload.get("assets")
    if isinstance(assets, list):
        for asset in assets:
            if not isinstance(asset, dict):
                continue
            name = str(asset.get("name") or "").strip()
            url = str(asset.get("browser_download_url") or "").strip()
            if not name or not url or not url.lower().startswith("https://"):
                continue
            low = name.lower()
            if low.startswith("app-") and low.endswith(".zip"):
                app_zip_url = url
                app_zip_name = name
            elif low.startswith("app-") and low.endswith(".zip.sha256"):
                sha256_url = url
            elif low.startswith("app-") and low.endswith(".zip.sig"):
                sig_url = url
            elif low.startswith("epubarchiver-kurulum-") and low.endswith(".exe"):
                installer_url = url

    return RemoteRelease(
        version=version,
        notes=notes,
        release_url=release_url,
        app_zip_url=app_zip_url,
        app_zip_name=app_zip_name,
        sha256_url=sha256_url,
        sig_url=sig_url,
        installer_url=installer_url,
    )


def check_latest_release(
    *,
    current_app_version: str = APP_VERSION,
    api_url: str = LATEST_RELEASE_API,
    timeout: float = 6.0,
) -> RemoteRelease | None:
    """Query GitHub Releases for a newer version; silently return ``None`` on offline/errors."""
    if not api_url.lower().startswith("https://"):
        log.warning("Güncelleme kontrolü yalnızca HTTPS adreslerine izin verir: %s", api_url)
        return None
    req = urllib.request.Request(
        api_url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"EPUBArchiver/{current_app_version}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        payload = json.loads(raw)
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        log.debug("Otomatik güncelleme kontrolü atlandı: %s", exc)
        return None
    release = parse_github_release(payload)
    if release is None:
        return None
    if parse_version(release.version) <= parse_version(current_app_version):
        return None
    return release


def _download_file(url: str, target: Path, *, user_agent: str, timeout: float = 60.0) -> Path:
    if not url.lower().startswith("https://"):
        raise UpdateError(f"Güncelleme indirme adresi HTTPS olmalıdır: {url}")
    req = urllib.request.Request(url, headers={"User-Agent": user_agent})
    with urllib.request.urlopen(req, timeout=timeout) as resp, target.open("wb") as out:
        shutil.copyfileobj(resp, out)
    return target


def download_and_install_release(
    release: RemoteRelease,
    *,
    app_dir: Path | None = None,
    current_app_version: str = APP_VERSION,
    current_runtime_version: str = RUNTIME_VERSION,
    timeout: float = 60.0,
    public_key_hex: str | None = None,
) -> InstallResult:
    """Download ``release.app_zip_url``, sidecar ``.sha256`` and ``.sig``, verify and install atomically."""
    if not release.app_zip_url:
        raise UpdateError("Bu sürümde küçük güncelleme paketi (app-*.zip) bulunamadı.")
    if not release.sha256_url:
        raise UpdateError("Bu sürümde SHA-256 doğrulama dosyası (.sha256) bulunamadı.")
    if not release.sig_url:
        raise SignatureError("Bu sürümde Ed25519 imza dosyası (.sig) bulunamadı; imzasız güncelleme kurulamaz.")
    ua = f"EPUBArchiver/{current_app_version}"
    zip_name = release.app_zip_name or f"app-{release.version}.zip"
    with tempfile.TemporaryDirectory(prefix="epubarchiver-dl-") as tmp_dir:
        tmp_root = Path(tmp_dir)
        zip_path = tmp_root / zip_name
        try:
            _download_file(release.app_zip_url, zip_path, user_agent=ua, timeout=timeout)
            _download_file(release.sha256_url, sidecar_sha256_path(zip_path), user_agent=ua, timeout=timeout)
            _download_file(release.sig_url, sidecar_sig_path(zip_path), user_agent=ua, timeout=timeout)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise UpdateError(f"Güncelleme indirilemedi: {exc}") from exc
        return install_update(
            zip_path,
            app_dir=app_dir,
            current_app_version=current_app_version,
            current_runtime_version=current_runtime_version,
            require_sha256=True,
            require_signature=True,
            public_key_hex=public_key_hex,
        )


def restart_application(
    args: list[str] | None = None,
    *,
    executable: str | None = None,
    script: Path | None = None,
    starter: Callable[[str, list[str]], bool] | None = None,
) -> bool:
    """Uygulamanın yeni bir örneğini bağımsız süreç olarak başlatır."""
    extra = list(args or [])
    program = executable or sys.executable
    if getattr(sys, "frozen", False):
        cmd_args = extra
    else:
        entry = script or Path(sys.argv[0]).resolve()
        cmd_args = [str(entry), *extra]

    if starter is not None:
        return bool(starter(program, cmd_args))

    flags = (_CREATE_NO_WINDOW | _DETACHED_PROCESS) if sys.platform == "win32" else 0
    try:
        subprocess.Popen([program, *cmd_args], creationflags=flags, close_fds=True)
    except OSError:
        log.exception("Uygulama yeniden başlatılamadı: %s %s", program, cmd_args)
        return False
    return True


__all__ = [
    "ACTIVE_STATE_NAME",
    "CHANGELOG_NAME",
    "ENTRY_SCRIPT_NAME",
    "FALLBACK_STATE_NAME",
    "GITHUB_REPO",
    "InstallResult",
    "LATEST_RELEASE_API",
    "LaunchFallbackInfo",
    "MANIFEST_NAME",
    "RELEASES_PAGE_URL",
    "RemoteRelease",
    "RuntimeMismatchError",
    "SHA256_SUFFIX",
    "SIG_SUFFIX",
    "Sha256MismatchError",
    "SignatureError",
    "UnsafeArchiveError",
    "UpdateError",
    "UpdateInfo",
    "check_latest_release",
    "compute_sha256",
    "download_and_install_release",
    "extract_changelog_section",
    "inspect_update",
    "install_update",
    "restart_application",
    "mark_launch_fallback_notified",
    "mark_version_broken",
    "normalize_sha256",
    "parse_github_release",
    "parse_version",
    "read_active_state",
    "read_launch_fallback",
    "read_pending_launch_fallback",
    "read_sha256_file",
    "read_sig_file",
    "record_launch_fallback",
    "resolve_launch_versions",
    "sidecar_sha256_path",
    "sidecar_sig_path",
    "verify_zip_signature",
]
