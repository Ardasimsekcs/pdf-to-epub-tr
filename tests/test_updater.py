from __future__ import annotations

import ast
import hashlib
import json
import os
import sys
import types
import zipfile
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

import build_scripts.build_app_zip as build_app_zip_mod
from build_scripts.build_app_zip import build_app_zip, init_signing_key
import epubarchiver
from epubarchiver import updater as updater_mod
from epubarchiver.paths import app_updates_dir
from epubarchiver.turkish import tr_lower
from epubarchiver.updater import (
    ACTIVE_STATE_NAME,
    CHANGELOG_NAME,
    MANIFEST_NAME,
    RuntimeMismatchError,
    Sha256MismatchError,
    SignatureError,
    UnsafeArchiveError,
    UpdateError,
    compute_sha256,
    extract_changelog_section,
    inspect_update,
    install_update,
    mark_version_broken,
    read_active_state,
    read_sha256_file,
    resolve_launch_versions,
    sidecar_sha256_path,
    sidecar_sig_path,
)
from epubarchiver.version import APP_VERSION, RUNTIME_VERSION
import launcher

ROOT = Path(__file__).resolve().parent.parent
TEST_SIGNING_SEED = bytes.fromhex("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60")
TEST_PUBLIC_KEY_HEX = Ed25519PrivateKey.from_private_bytes(TEST_SIGNING_SEED).public_key().public_bytes_raw().hex()


@pytest.fixture(autouse=True)
def _patch_test_public_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(updater_mod, "UPDATE_PUBLIC_KEY_HEX", TEST_PUBLIC_KEY_HEX)
    monkeypatch.setattr(build_app_zip_mod, "UPDATE_PUBLIC_KEY_HEX", TEST_PUBLIC_KEY_HEX)

SAMPLE_CHANGELOG = """# Değişiklik Günlüğü

## [0.2.1] - 2026-12-07

### Düzeltilenler
- Özel adlarda kesme işareti düzeltildi.
- Türkçe büyük/küçük harf hatası giderildi.

## [0.2.0] - 2026-12-06

### Eklenenler
- İki parçalı paketleme sistemi eklendi.

## [0.1.0] - 2026-12-05

### Eklenenler
- İlk sürüm.

[0.2.1]: https://example.com/v0.2.1
"""


def _make_update_zip(
    dest: Path,
    *,
    app_version: str = "0.2.1",
    runtime_version: str = RUNTIME_VERSION,
    changelog: str = SAMPLE_CHANGELOG,
    entry_code: str = "def main(argv=None):\n    return 0\n",
    extra_files: dict[str, bytes | str] | None = None,
    write_sidecar: bool = True,
    sidecar_override: str | None = None,
    write_sig: bool = True,
    sig_seed: bytes = TEST_SIGNING_SEED,
    files_as_list: bool = False,
) -> Path:
    payloads: dict[str, bytes] = {
        "EPUBArchiverApp.py": entry_code.encode("utf-8"),
        "epub_uretici.py": b"VERSION_MARKER = True\n",
        "epubarchiver/__init__.py": f'__version__ = "{app_version}"\n'.encode("utf-8"),
        CHANGELOG_NAME: changelog.encode("utf-8"),
    }
    if extra_files:
        for rel, content in extra_files.items():
            payloads[rel] = content.encode("utf-8") if isinstance(content, str) else content

    if files_as_list:
        files_field: object = sorted(payloads)
    else:
        files_field = {rel: hashlib.sha256(data).hexdigest() for rel, data in sorted(payloads.items())}

    manifest = {
        "app_version": app_version,
        "runtime_version": runtime_version,
        "files": files_field,
    }
    dest.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(MANIFEST_NAME, json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"))
        for rel, data in sorted(payloads.items()):
            archive.writestr(rel, data)

    if write_sidecar:
        digest = sidecar_override if sidecar_override is not None else compute_sha256(dest)
        sidecar_sha256_path(dest).write_text(f"{digest}  {dest.name}\n", encoding="utf-8")
    if write_sig:
        sig_hex = Ed25519PrivateKey.from_private_bytes(sig_seed).sign(dest.read_bytes()).hex()
        sidecar_sig_path(dest).write_text(f"{sig_hex}  {dest.name}\n", encoding="utf-8")
    return dest


@pytest.fixture()
def preserve_app_modules():
    """``launcher.launch`` testlerinde ``sys.modules`` bütünlüğünü korur."""
    prefixes = ("EPUBArchiverApp", "epub_uretici", "epubarchiver")
    saved_modules = {
        name: mod
        for name, mod in sys.modules.items()
        if any(name == p or name.startswith(p + ".") for p in prefixes)
    }
    saved_path = list(sys.path)
    saved_meta = list(sys.meta_path)
    try:
        yield
    finally:
        for name in list(sys.modules):
            if any(name == p or name.startswith(p + ".") for p in prefixes):
                sys.modules.pop(name, None)
        sys.modules.update(saved_modules)
        sys.path[:] = saved_path
        sys.meta_path[:] = saved_meta


def test_version_source_and_changelog_exist() -> None:
    assert APP_VERSION
    assert RUNTIME_VERSION == "3"
    assert epubarchiver.__version__ == APP_VERSION
    assert epubarchiver.RUNTIME_VERSION == RUNTIME_VERSION
    changelog_path = ROOT / CHANGELOG_NAME
    assert changelog_path.is_file()
    text = changelog_path.read_text(encoding="utf-8")
    sec_cur = extract_changelog_section(text, APP_VERSION)
    sec_010 = extract_changelog_section(text, "0.1.0")
    assert sec_cur and any(h in sec_cur for h in ("### Eklenenler", "### Düzeltilenler", "### İyileştirilenler", "### Değiştirilenler"))
    assert sec_010 and "motor çekirdeği" in tr_lower(sec_010)
    assert "motor çekirdeği" not in tr_lower(sec_cur)


def test_app_updates_dir_uses_localappdata(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Şükrü AppData"))
    assert app_updates_dir() == tmp_path / "Şükrü AppData" / "EPUBArchiver" / "app"


def test_build_app_zip_produces_valid_archive_and_sha256(tmp_path: Path) -> None:
    out_dir = tmp_path / "Şükrü Dağıtım"
    key_file = tmp_path / "test-signing.key"
    key_file.write_text(TEST_SIGNING_SEED.hex() + "\n", encoding="utf-8")
    zip_path, sha_path = build_app_zip(root=ROOT, output_dir=out_dir, signing_key_path=key_file)
    sig_path = sidecar_sig_path(zip_path)
    assert zip_path == out_dir / f"app-{APP_VERSION}.zip"
    assert sha_path == out_dir / f"app-{APP_VERSION}.zip.sha256"
    assert zip_path.is_file() and sha_path.is_file() and sig_path.is_file()
    assert read_sha256_file(sha_path) == compute_sha256(zip_path)

    with zipfile.ZipFile(zip_path, "r") as archive:
        names = set(archive.namelist())
    assert MANIFEST_NAME in names
    assert "EPUBArchiverApp.py" in names
    assert "epub_uretici.py" in names
    assert CHANGELOG_NAME in names
    assert "epubarchiver/__init__.py" in names
    assert "epubarchiver/updater.py" in names
    assert not any("__pycache__" in n or n.endswith(".pyc") or n.endswith(".key") for n in names)

    info = inspect_update(zip_path)
    assert info.app_version == APP_VERSION
    assert info.runtime_version == RUNTIME_VERSION
    assert info.sha256_verified is True
    assert info.signature_verified is True
    assert info.sha256_source == "file"
    assert any(h in info.changelog for h in ("### Eklenenler", "### Düzeltilenler", "### İyileştirilenler", "### Değiştirilenler"))
    assert "motor çekirdeği" not in info.changelog


def test_sha256_verification_valid_wrong_and_missing(tmp_path: Path) -> None:
    zip_path = _make_update_zip(tmp_path / "app-0.2.1.zip", write_sidecar=True)
    digest = compute_sha256(zip_path)

    # 1) Otomatik yan .sha256 dosyası
    info = inspect_update(zip_path)
    assert info.sha256_verified is True
    assert info.sha256_source == "file"
    assert info.sha256 == digest

    # 2) Kullanıcı tarafından verilen büyük harfli SHA-256
    info_user = inspect_update(zip_path, expected_sha256=digest.upper())
    assert info_user.sha256_verified is True
    assert info_user.sha256_source == "user"

    # 3) Yanlış kullanıcı SHA-256
    wrong_hash = "0" * 64
    with pytest.raises(Sha256MismatchError):
        inspect_update(zip_path, expected_sha256=wrong_hash)

    # 4) Yanlış yan .sha256 dosyası
    sidecar_sha256_path(zip_path).write_text(f"{wrong_hash}  app-0.2.1.zip\n", encoding="utf-8")
    with pytest.raises(Sha256MismatchError):
        inspect_update(zip_path)

    # 5) Eksik .sha256 dosyası
    sidecar_sha256_path(zip_path).unlink()
    info_missing = inspect_update(zip_path)
    assert info_missing.sha256_verified is False
    assert info_missing.sha256_source is None
    with pytest.raises(UpdateError):
        inspect_update(zip_path, require_sha256=True)


def test_runtime_version_mismatch_raises_clear_error(tmp_path: Path) -> None:
    zip_path = _make_update_zip(tmp_path / "app-0.3.0.zip", app_version="0.3.0", runtime_version="2")
    with pytest.raises(RuntimeMismatchError) as exc_info:
        inspect_update(zip_path, current_runtime_version="1")
    assert "tam paket gerekli" in tr_lower(str(exc_info.value))
    assert exc_info.value.info is not None
    assert exc_info.value.info.runtime_compatible is False
    assert exc_info.value.info.runtime_version == "2"


def test_extract_changelog_section_returns_only_target_version() -> None:
    notes_021 = extract_changelog_section(SAMPLE_CHANGELOG, "0.2.1")
    assert "Özel adlarda kesme işareti düzeltildi." in notes_021
    assert "Türkçe büyük/küçük harf hatası giderildi." in notes_021
    assert "İki parçalı paketleme" not in notes_021
    assert "İlk sürüm" not in notes_021
    assert "https://example.com" not in notes_021

    notes_020 = extract_changelog_section(SAMPLE_CHANGELOG, "0.2.0")
    assert "İki parçalı paketleme sistemi eklendi." in notes_020
    assert "Özel adlarda" not in notes_020
    assert "İlk sürüm" not in notes_020

    assert extract_changelog_section(SAMPLE_CHANGELOG, "9.9.9") == ""


@pytest.mark.parametrize(
    "bad_entry",
    [
        "../disari.py",
        "epubarchiver/../../disari.py",
        r"..\disari.py",
        "/etc/passwd",
        r"C:\Windows\evil.py",
        r"\\server\share\evil.py",
    ],
)
def test_path_traversal_and_absolute_paths_rejected(tmp_path: Path, bad_entry: str) -> None:
    zip_path = tmp_path / "kotu.zip"
    manifest = {"app_version": "0.2.1", "runtime_version": RUNTIME_VERSION, "files": ["EPUBArchiverApp.py"]}
    with zipfile.ZipFile(zip_path, "w") as archive:
        archive.writestr(MANIFEST_NAME, json.dumps(manifest))
        archive.writestr("EPUBArchiverApp.py", "def main(): return 0\n")
        archive.writestr(bad_entry, "kotu kod")

    with pytest.raises(UnsafeArchiveError):
        inspect_update(zip_path, require_signature=False)
    with pytest.raises(UnsafeArchiveError):
        install_update(zip_path, app_dir=tmp_path / "app", require_signature=False)
    assert not (tmp_path / "disari.py").exists()


def test_symlink_in_archive_rejected(tmp_path: Path) -> None:
    zip_path = tmp_path / "symlink.zip"
    manifest = {"app_version": "0.2.1", "runtime_version": RUNTIME_VERSION, "files": ["EPUBArchiverApp.py"]}
    with zipfile.ZipFile(zip_path, "w") as archive:
        archive.writestr(MANIFEST_NAME, json.dumps(manifest))
        archive.writestr("EPUBArchiverApp.py", "def main(): return 0\n")
        link_info = zipfile.ZipInfo("epubarchiver/link.py")
        link_info.external_attr = (0o120777 << 16)
        archive.writestr(link_info, "/etc/passwd")

    with pytest.raises(UnsafeArchiveError):
        inspect_update(zip_path, require_signature=False)


def test_unsafe_manifest_version_rejected(tmp_path: Path) -> None:
    zip_path = tmp_path / "badver.zip"
    manifest = {"app_version": "../kacis", "runtime_version": RUNTIME_VERSION, "files": ["EPUBArchiverApp.py"]}
    with zipfile.ZipFile(zip_path, "w") as archive:
        archive.writestr(MANIFEST_NAME, json.dumps(manifest))
        archive.writestr("EPUBArchiverApp.py", "def main(): return 0\n")
    with pytest.raises(UpdateError):
        inspect_update(zip_path, require_signature=False)


def test_install_update_atomic_state_and_version_resolution(tmp_path: Path) -> None:
    app_dir = tmp_path / "app"
    zip_20 = _make_update_zip(tmp_path / "app-0.2.0.zip", app_version="0.2.0", files_as_list=True)
    zip_21 = _make_update_zip(tmp_path / "app-0.2.1.zip", app_version="0.2.1")

    res_20 = install_update(zip_20, app_dir=app_dir)
    assert res_20.version == "0.2.0"
    assert res_20.previous_version is None
    assert (app_dir / "0.2.0" / "EPUBArchiverApp.py").is_file()

    res_21 = install_update(zip_21, app_dir=app_dir)
    assert res_21.version == "0.2.1"
    assert res_21.previous_version == "0.2.0"

    state = read_active_state(app_dir)
    assert state["active"] == "0.2.1"
    assert state["history"] == ["0.2.1", "0.2.0"]
    assert state["broken"] == []

    # Geçici staging/backup klasörü kalmamış olmalı
    leftovers = [p.name for p in app_dir.iterdir() if p.name.startswith(".")]
    assert leftovers == []

    # Aynı sürümü yeniden kurma (üzerine atomik yazma)
    res_21_again = install_update(zip_21, app_dir=app_dir)
    assert res_21_again.target_dir == app_dir / "0.2.1"

    resolved = resolve_launch_versions(app_dir, current_runtime_version=RUNTIME_VERSION)
    assert [p.name for p in resolved] == ["0.2.1", "0.2.0"]

    fallback = mark_version_broken("0.2.1", app_dir=app_dir)
    assert fallback == "0.2.0"
    resolved_after = resolve_launch_versions(app_dir, current_runtime_version=RUNTIME_VERSION)
    assert [p.name for p in resolved_after] == ["0.2.0"]


def test_launcher_falls_back_from_broken_to_previous_version(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    preserve_app_modules: None,
) -> None:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    app_dir = tmp_path / "app"

    good_code = (
        "import epubarchiver\n"
        "def main(argv=None):\n"
        "    assert epubarchiver.__version__ == '0.2.1'\n"
        "    return 42\n"
    )
    broken_code = "raise ImportError('kasti bozuk surum')\n"

    zip_good = _make_update_zip(tmp_path / "app-0.2.1.zip", app_version="0.2.1", entry_code=good_code)
    zip_bad = _make_update_zip(tmp_path / "app-0.2.2.zip", app_version="0.2.2", entry_code=broken_code)
    install_update(zip_good, app_dir=app_dir)
    install_update(zip_bad, app_dir=app_dir)

    fallback_called: list[list[str]] = []
    rc = launcher.launch(
        ["EPUBArchiver.exe"],
        app_dir=app_dir,
        runtime_version=RUNTIME_VERSION,
        fallback_main=lambda argv: (fallback_called.append(argv), 99)[1],
    )
    assert rc == 42
    assert fallback_called == []

    state = read_active_state(app_dir)
    assert "0.2.2" in state["broken"]
    assert state["active"] == "0.2.1"


def test_launcher_falls_back_to_bundled_when_all_updates_fail(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    preserve_app_modules: None,
) -> None:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    app_dir = tmp_path / "app"
    zip_bad = _make_update_zip(
        tmp_path / "app-0.2.9.zip",
        app_version="0.2.9",
        entry_code="def main(argv=None):\n    raise RuntimeError('acilis coktu')\n",
    )
    install_update(zip_bad, app_dir=app_dir)

    calls: list[list[str]] = []
    rc = launcher.launch(
        ["EPUBArchiver.exe", "kitap.pdf"],
        app_dir=app_dir,
        runtime_version=RUNTIME_VERSION,
        fallback_main=lambda argv: (calls.append(argv), 7)[1],
    )
    assert rc == 7
    assert calls == [["EPUBArchiver.exe", "kitap.pdf"]]
    state = read_active_state(app_dir)
    assert state["active"] is None
    assert "0.2.9" in state["broken"]


def test_update_dialog_verification_changelog_mismatch_and_install(tmp_path: Path) -> None:
    pytest.importorskip("PyQt6.QtWidgets")
    from PyQt6.QtCore import QSettings
    from PyQt6.QtWidgets import QApplication

    from epubarchiver.ui.main_window import MainWindow
    from epubarchiver.ui.settings import AppSettings
    from epubarchiver.ui.update_dialog import UpdateDialog, restart_application

    app = QApplication.instance() or QApplication([])
    assert isinstance(app, QApplication)

    app_dir = tmp_path / "updates"
    dialog = UpdateDialog(app_dir=app_dir, current_app_version="0.2.0", current_runtime_version="1")
    assert not dialog.install_button.isEnabled()

    # 1) Geçerli paket + yan .sha256: yalnızca yeni sürümün notları görünür
    good_zip = _make_update_zip(tmp_path / "app-0.2.1.zip", app_version="0.2.1", runtime_version="1")
    dialog.set_zip_path(good_zip)
    assert dialog.install_button.isEnabled()
    assert dialog.inspected_info is not None
    assert dialog.inspected_info.sha256_verified is True
    notes = dialog.changelog_view.toPlainText()
    assert "Özel adlarda kesme işareti düzeltildi." in notes
    assert "İki parçalı paketleme" not in notes
    assert "İlk sürüm" not in notes

    # 2) Yanlış SHA-256: yükleme düğmesi kapanır
    dialog.sha_edit.setText("f" * 64)
    dialog.verify()
    assert not dialog.install_button.isEnabled()
    assert "SHA-256" in dialog.status_label.text()

    # 3) Çalışma ortamı uyuşmazlığı: açık "Tam paket gerekli" uyarısı
    mismatch_zip = _make_update_zip(tmp_path / "app-0.3.0.zip", app_version="0.3.0", runtime_version="2")
    dialog.set_zip_path(mismatch_zip)
    assert not dialog.install_button.isEnabled()
    assert dialog.runtime_mismatch is True
    assert "tam paket gerekli" in tr_lower(dialog.status_label.text())

    # 4) Geçerli paketi kurma
    dialog.set_zip_path(good_zip)
    assert dialog.install_button.isEnabled()
    dialog.install_and_accept()
    assert dialog.restart_requested is True
    assert dialog.install_result is not None
    assert dialog.install_result.version == "0.2.1"
    assert (app_dir / "0.2.1" / "EPUBArchiverApp.py").is_file()
    assert (app_dir / ACTIVE_STATE_NAME).is_file()

    # 5) MainWindow Yardım menüsünde "Güncelleme Yükle…" komutu mevcut
    window = MainWindow(AppSettings(QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)))
    assert window.act_update.text() == "Güncelleme Yükle…"
    assert window.act_update.isEnabled()
    window.close()

    # 6) restart_application komutu doğru argümanlarla başlatıcıyı çağırır
    captured: list[tuple[str, list[str]]] = []
    ok = restart_application(
        ["ornek.pdf"],
        executable="C:/Python312/python.exe",
        script=ROOT / "launcher.py",
        starter=lambda prog, args: (captured.append((prog, args)), True)[1],
    )
    assert ok is True
    assert captured == [("C:/Python312/python.exe", [str(ROOT / "launcher.py"), "ornek.pdf"])]


def test_pyinstaller_spec_syntax_and_onedir_windowed_structure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    spec_path = ROOT / "epubarchiver.spec"
    source = spec_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(spec_path))
    code = compile(tree, str(spec_path), "exec")

    # Sahte Tesseract klasörüyle .spec dosyasını kuru çalıştır
    fake_tess = tmp_path / "Tesseract-OCR"
    fake_tess.mkdir()
    (fake_tess / "tesseract.exe").write_bytes(b"MZ")
    (fake_tess / "libtesseract-5.dll").write_bytes(b"MZ")
    (fake_tess / "libleptonica-6.dll").write_bytes(b"MZ")
    monkeypatch.setenv("TESSERACT_DIR", str(fake_tess))

    recorded: dict[str, object] = {}

    class StubAnalysis:
        def __init__(self, scripts, **kwargs):
            recorded["analysis_scripts"] = scripts
            recorded["analysis_kwargs"] = kwargs
            self.pure = []
            self.zipped_data = []
            self.scripts = scripts
            self.binaries = kwargs["binaries"]
            self.zipfiles = []
            self.datas = kwargs["datas"]

    def stub_pyz(*args, **kwargs):
        recorded["pyz"] = True
        return object()

    def stub_exe(*args, **kwargs):
        recorded["exe_kwargs"] = kwargs
        return object()

    def stub_collect(*args, **kwargs):
        recorded["collect_kwargs"] = kwargs
        return object()

    fake_hooks = types.ModuleType("PyInstaller.utils.hooks")
    fake_hooks.collect_submodules = lambda pkg: [pkg, f"{pkg}.updater", f"{pkg}.ui.update_dialog"]
    fake_utils = types.ModuleType("PyInstaller.utils")
    fake_utils.hooks = fake_hooks
    fake_pyi = types.ModuleType("PyInstaller")
    fake_pyi.utils = fake_utils

    monkeypatch.setitem(sys.modules, "PyInstaller", fake_pyi)
    monkeypatch.setitem(sys.modules, "PyInstaller.utils", fake_utils)
    monkeypatch.setitem(sys.modules, "PyInstaller.utils.hooks", fake_hooks)

    namespace = {
        "SPECPATH": str(ROOT),
        "Analysis": StubAnalysis,
        "PYZ": stub_pyz,
        "EXE": stub_exe,
        "COLLECT": stub_collect,
    }
    exec(code, namespace)

    assert recorded["analysis_scripts"] == [str(ROOT / "launcher.py")]
    exe_kwargs = recorded["exe_kwargs"]
    assert isinstance(exe_kwargs, dict)
    assert exe_kwargs["exclude_binaries"] is True  # --onedir (asla --onefile değil)
    assert exe_kwargs["console"] is False          # --windowed
    assert recorded["collect_kwargs"] is not None  # COLLECT çağrıldı

    analysis_kwargs = recorded["analysis_kwargs"]
    assert isinstance(analysis_kwargs, dict)
    binary_names = {Path(src).name: dst for src, dst in analysis_kwargs["binaries"]}
    assert binary_names["tesseract.exe"] == "tesseract"
    assert binary_names["libtesseract-5.dll"] == "tesseract"
    assert binary_names["libleptonica-6.dll"] == "tesseract"

    data_targets = {Path(src).name: dst for src, dst in analysis_kwargs["datas"]}
    assert data_targets["tur.traineddata"] == "resources/tessdata"
    assert data_targets["osd.traineddata"] == "resources/tessdata"
    assert data_targets["tr_kelimeler.txt"] == "resources"
    assert data_targets["terim_sozlugu.json"] == "resources"
    assert data_targets["CHANGELOG.md"] == "."
    static = {Path(src): dst for src, dst in analysis_kwargs["datas"]}
    assert static[ROOT / "epubarchiver" / "web" / "static"] == "epubarchiver/web/static"
    assert "webview" in namespace["HIDDENIMPORTS"] and "PyQt6" in analysis_kwargs["excludes"]
    assert not any(name.startswith(("PyQt6", "epubarchiver.ui")) for name in namespace["HIDDENIMPORTS"])
    assert "cryptography" in namespace["HIDDENIMPORTS"]
    assert "cryptography.hazmat.primitives.asymmetric.ed25519" in namespace["HIDDENIMPORTS"]

    bat_text = (ROOT / "build.bat").read_text(encoding="utf-8")
    assert "epubarchiver.spec" in bat_text
    assert "build_app_zip.py" in bat_text
    assert "pyinstaller" in bat_text.lower()


def test_unlisted_file_in_archive_rejected(tmp_path: Path) -> None:
    zip_path = tmp_path / "unlisted.zip"
    entry_bytes = b"def main(argv=None): return 0\n"
    manifest = {
        "app_version": "0.2.1",
        "runtime_version": RUNTIME_VERSION,
        "files": {
            "EPUBArchiverApp.py": hashlib.sha256(entry_bytes).hexdigest(),
        },
    }
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("manifest.json", json.dumps(manifest))
        zf.writestr("EPUBArchiverApp.py", entry_bytes)
        zf.writestr("gizli.py", b"print('unexpected')\n")

    with pytest.raises(UpdateError, match="listelenmeyen dosya"):
        inspect_update(zip_path, current_runtime_version=RUNTIME_VERSION, require_signature=False)


def test_parse_github_release_and_offline_check(monkeypatch: pytest.MonkeyPatch) -> None:
    import urllib.error

    from epubarchiver.updater import check_latest_release, parse_github_release

    assert parse_github_release({"tag_name": "v0.4.0", "draft": True}) is None
    assert parse_github_release({"tag_name": "v0.4.0-rc1", "prerelease": True}) is None

    payload = {
        "tag_name": "v0.4.0",
        "draft": False,
        "prerelease": False,
        "body": "### Yenilikler\n- Yeni özellik",
        "html_url": "https://github.com/Ardasimsekcs/pdf-to-epub-tr/releases/tag/v0.4.0",
        "assets": [
            {"name": "app-0.4.0.zip", "browser_download_url": "https://example.invalid/app-0.4.0.zip"},
            {"name": "app-0.4.0.zip.sha256", "browser_download_url": "https://example.invalid/app-0.4.0.zip.sha256"},
            {"name": "app-0.4.0.zip.sig", "browser_download_url": "https://example.invalid/app-0.4.0.zip.sig"},
            {"name": "EPUBArchiver-Kurulum-0.4.0.exe", "browser_download_url": "https://example.invalid/setup.exe"},
        ],
    }
    rel = parse_github_release(payload)
    assert rel is not None
    assert rel.version == "0.4.0"
    assert rel.app_zip_name == "app-0.4.0.zip"
    assert rel.sha256_url == "https://example.invalid/app-0.4.0.zip.sha256"
    assert rel.sig_url == "https://example.invalid/app-0.4.0.zip.sig"
    assert rel.full_download_url == "https://example.invalid/setup.exe"

    # Non-HTTPS API URL is rejected
    assert check_latest_release(current_app_version="0.3.0", api_url="http://example.invalid/latest") is None

    # Offline / network error returns None silently
    def fail_open(*_a: object, **_k: object) -> object:
        raise urllib.error.URLError("offline")

    monkeypatch.setattr("urllib.request.urlopen", fail_open)
    assert check_latest_release(current_app_version="0.3.0") is None


def test_download_and_install_release_verifies_sha_sig_and_runtime(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import io

    from epubarchiver.updater import RemoteRelease, download_and_install_release

    zip_path = _make_update_zip(tmp_path / "app-0.9.0.zip", app_version="0.9.0", runtime_version=RUNTIME_VERSION, write_sidecar=True)
    sha_path = sidecar_sha256_path(zip_path)
    sig_path = sidecar_sig_path(zip_path)
    bad_zip = _make_update_zip(tmp_path / "app-1.0.0.zip", app_version="1.0.0", runtime_version="99", write_sidecar=True)
    bad_sha = sidecar_sha256_path(bad_zip)
    bad_sig = sidecar_sig_path(bad_zip)

    files_map = {
        "https://example.invalid/app-0.9.0.zip": zip_path.read_bytes(),
        "https://example.invalid/app-0.9.0.zip.sha256": sha_path.read_bytes(),
        "https://example.invalid/app-0.9.0.zip.sig": sig_path.read_bytes(),
        "https://example.invalid/app-1.0.0.zip": bad_zip.read_bytes(),
        "https://example.invalid/app-1.0.0.zip.sha256": bad_sha.read_bytes(),
        "https://example.invalid/app-1.0.0.zip.sig": bad_sig.read_bytes(),
    }

    class _FakeResp(io.BytesIO):
        def __enter__(self) -> _FakeResp:
            return self

        def __exit__(self, *_a: object) -> None:
            pass

    def _fake_open(req: object, timeout: float = 0.0) -> _FakeResp:
        url = req.full_url  # type: ignore[attr-defined]
        return _FakeResp(files_map[url])

    monkeypatch.setattr("urllib.request.urlopen", _fake_open)

    rel = RemoteRelease(
        version="0.9.0",
        notes="Notlar",
        release_url="https://example.invalid/rel",
        app_zip_url="https://example.invalid/app-0.9.0.zip",
        app_zip_name=zip_path.name,
        sha256_url="https://example.invalid/app-0.9.0.zip.sha256",
        sig_url="https://example.invalid/app-0.9.0.zip.sig",
    )
    app_dir = tmp_path / "app"
    res = download_and_install_release(rel, app_dir=app_dir, current_app_version="0.3.0", current_runtime_version=RUNTIME_VERSION)
    assert res.version == "0.9.0"
    assert res.info.sha256_verified is True
    assert res.info.signature_verified is True
    assert (app_dir / "0.9.0" / "EPUBArchiverApp.py").is_file()

    # Missing .sig or .sha256 must fail
    with pytest.raises(SignatureError):
        download_and_install_release(
            RemoteRelease("0.9.0", "", "https://example.invalid/rel", rel.app_zip_url, rel.app_zip_name, rel.sha256_url, sig_url=None),
            app_dir=app_dir,
        )
    with pytest.raises(UpdateError):
        download_and_install_release(
            RemoteRelease("0.9.0", "", "https://example.invalid/rel", rel.app_zip_url, rel.app_zip_name, sha256_url=None, sig_url=rel.sig_url),
            app_dir=app_dir,
        )

    # Runtime mismatch raises RuntimeMismatchError
    bad_rel = RemoteRelease(
        version="1.0.0",
        notes="Büyük sürüm",
        release_url="https://example.invalid/rel",
        app_zip_url="https://example.invalid/app-1.0.0.zip",
        app_zip_name=bad_zip.name,
        sha256_url="https://example.invalid/app-1.0.0.zip.sha256",
        sig_url="https://example.invalid/app-1.0.0.zip.sig",
        installer_url="https://example.invalid/EPUBArchiver-Kurulum-1.0.0.exe",
    )
    with pytest.raises(RuntimeMismatchError):
        download_and_install_release(bad_rel, app_dir=app_dir, current_app_version="0.3.0", current_runtime_version=RUNTIME_VERSION)


def test_ed25519_rfc8032_vectors_and_signature_rejection(tmp_path: Path) -> None:
    # RFC 8032 Section 7.1 TEST 1 (empty message)
    seed1 = bytes.fromhex("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60")
    pub1 = bytes.fromhex("d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a")
    sig1 = bytes.fromhex(
        "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e06522490155"
        "5fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b"
    )
    priv1 = Ed25519PrivateKey.from_private_bytes(seed1)
    assert priv1.public_key().public_bytes_raw() == pub1
    assert priv1.sign(b"") == sig1
    Ed25519PublicKey.from_public_bytes(pub1).verify(sig1, b"")
    with pytest.raises(InvalidSignature):
        Ed25519PublicKey.from_public_bytes(pub1).verify(sig1, b"x")

    # Unsigned package rejected by both inspect_update and install_update
    unsigned = _make_update_zip(tmp_path / "unsigned.zip", write_sig=False)
    with pytest.raises(SignatureError):
        inspect_update(unsigned)
    with pytest.raises(SignatureError):
        install_update(unsigned, app_dir=tmp_path / "app")

    # Wrong key signature rejected (inspect_update + install_update)
    wrong_seed = Ed25519PrivateKey.generate().private_bytes_raw()
    wrong_signed = _make_update_zip(tmp_path / "wrong.zip", sig_seed=wrong_seed)
    with pytest.raises(SignatureError):
        inspect_update(wrong_signed)
    with pytest.raises(SignatureError):
        install_update(wrong_signed, app_dir=tmp_path / "app")

    # Single-bit flip in signature rejected
    flipped = _make_update_zip(tmp_path / "flipped.zip", write_sig=True)
    sig_file = sidecar_sig_path(flipped)
    sig_raw = bytearray(bytes.fromhex(sig_file.read_text(encoding="utf-8").split()[0]))
    sig_raw[0] ^= 0x01
    sig_file.write_text(f"{bytes(sig_raw).hex()}  {flipped.name}\n", encoding="utf-8")
    with pytest.raises(SignatureError):
        inspect_update(flipped)
    with pytest.raises(SignatureError):
        install_update(flipped, app_dir=tmp_path / "app")

    # Tampered zip rejected even if .sig exists
    tampered = _make_update_zip(tmp_path / "tampered.zip", write_sig=True)
    with tampered.open("ab") as handle:
        handle.write(b"\x00")
    with pytest.raises(SignatureError):
        inspect_update(tampered)

    # build_app_zip fails clearly when signing key is missing
    with pytest.raises(FileNotFoundError, match="--init-key"):
        build_app_zip(root=ROOT, output_dir=tmp_path / "out", signing_key_path=tmp_path / "nonexistent.key")

    # init_signing_key creates key outside repo and writes public key module
    fake_root = tmp_path / "repo"
    (fake_root / "epubarchiver").mkdir(parents=True)
    key_out = tmp_path / ".epubarchiver-signing.key"
    created_path, pub_hex, created = init_signing_key(root=fake_root, key_path=key_out)
    assert created is True and created_path == key_out and len(pub_hex) == 64
    assert pub_hex in (fake_root / "epubarchiver" / "signing_key.py").read_text(encoding="utf-8")
    # Second call preserves existing key
    _, pub_hex2, created2 = init_signing_key(root=fake_root, key_path=key_out)
    assert created2 is False and pub_hex2 == pub_hex


def test_daily_update_check_setting_and_inno_setup_script(tmp_path: Path) -> None:
    from datetime import date

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PyQt6.QtWidgets")
    from PyQt6.QtCore import QSettings
    from PyQt6.QtWidgets import QApplication

    from epubarchiver.startup import should_check_updates_today
    from epubarchiver.ui.settings import AppSettings, SettingsDialog

    app = QApplication.instance() or QApplication([])
    assert app is not None

    settings = AppSettings(QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat))
    today = date(2026, 12, 7)
    assert settings.auto_update_check is True
    assert should_check_updates_today(settings, today) is True
    settings.last_update_check = today.isoformat()
    assert should_check_updates_today(settings, today) is False
    assert should_check_updates_today(settings, date(2026, 12, 8)) is True

    dlg = SettingsDialog(settings)
    assert dlg.auto_update.isChecked() is True
    dlg.auto_update.setChecked(False)
    dlg.accept()
    assert settings.auto_update_check is False
    assert should_check_updates_today(settings, date(2026, 12, 8)) is False

    iss_text = (ROOT / "build_scripts" / "installer.iss").read_text(encoding="utf-8")
    assert "PrivilegesRequired=lowest" in iss_text
    assert "Turkish.isl" in iss_text
    assert "EPUBArchiver-Kurulum-" in iss_text
    assert r"{localappdata}\Programs\{#AppName}" in iss_text
    assert iss_text.count("Check: WebView2Missing") == 2  # only copied and run when it is not there
    assert (ROOT / "build_scripts" / "MicrosoftEdgeWebview2Setup.exe").is_file()


def test_launcher_records_fallback_and_shows_once_in_ui(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    preserve_app_modules: None,
) -> None:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    from epubarchiver.updater import (
        FALLBACK_STATE_NAME,
        mark_launch_fallback_notified,
        read_launch_fallback,
        read_pending_launch_fallback,
    )

    app_dir = tmp_path / "app"
    old_zip = _make_update_zip(
        tmp_path / "app-0.5.1.zip",
        app_version="0.5.1",
        entry_code="def main(argv=None):\n    return 0\n",
    )
    broken_zip = _make_update_zip(
        tmp_path / "app-0.6.0.zip",
        app_version="0.6.0",
        entry_code="raise ModuleNotFoundError(\"No module named 'xml.etree'\")\n",
    )
    install_update(old_zip, app_dir=app_dir)
    install_update(broken_zip, app_dir=app_dir)

    rc = launcher.launch(["EPUBArchiver"], app_dir=app_dir)
    assert rc == 0
    assert (app_dir / FALLBACK_STATE_NAME).is_file()

    pending = read_pending_launch_fallback(app_dir=app_dir)
    assert pending is not None
    assert pending.failed_version == "0.6.0"
    assert pending.fallback_version == "0.5.1"
    assert "xml.etree" in pending.error

    # Legacy launcher compatibility: without last_fallback.json, active.json + app.log works
    (app_dir / FALLBACK_STATE_NAME).unlink()
    logs_dir = tmp_path / "logs"
    logs_dir.mkdir()
    (logs_dir / "app.log").write_text(
        "2026-12-18 20:00:00,000 ERROR EPUBArchiver.launcher: Sürüm 0.6.0 başlatılamadı; önceki sürüme geri dönülüyor\n"
        "Traceback (most recent call last):\n"
        "ModuleNotFoundError: No module named 'xml.etree'\n",
        encoding="utf-8",
    )
    legacy = read_pending_launch_fallback(app_dir=app_dir, logs_dir=logs_dir)
    assert legacy is not None
    assert legacy.failed_version == "0.6.0"
    assert "xml.etree" in legacy.error
    assert read_pending_launch_fallback(app_dir=app_dir, logs_dir=logs_dir, seen_versions=["0.6.0"]) is None

    # Restore last_fallback.json and verify MainWindow shows the warning exactly once
    updater_mod.record_launch_fallback("0.6.0", "ModuleNotFoundError: xml.etree", app_dir=app_dir, fallback_version="0.5.1")

    pytest.importorskip("PyQt6.QtWidgets")
    from PyQt6.QtCore import QSettings
    from PyQt6.QtWidgets import QApplication, QMessageBox

    from epubarchiver.ui.main_window import MainWindow
    from epubarchiver.ui.settings import AppSettings

    app = QApplication.instance() or QApplication([])
    assert app is not None

    settings = AppSettings(QSettings(str(tmp_path / "ui.ini"), QSettings.Format.IniFormat))
    settings.telemetry_consent_asked = True
    settings.welcome_shown = True
    win = MainWindow(settings=settings)
    shown_texts: list[str] = []

    def _fake_exec(self: QMessageBox) -> int:
        shown_texts.append(self.text())
        return 0

    monkeypatch.setattr(QMessageBox, "exec", _fake_exec)
    try:
        win.run_startup_telemetry(logs_dir=logs_dir, app_dir=app_dir)
        win.run_startup_telemetry(logs_dir=logs_dir, app_dir=app_dir)
    finally:
        win.close()

    assert shown_texts == [
        "Güncelleme (0.6.0) açılamadı, önceki sürüm kullanılıyor. Lütfen geliştiriciye bildirin."
    ]
    assert read_pending_launch_fallback(app_dir=app_dir) is None
    # Error text remains readable for bug reports even after being shown once
    stored = read_launch_fallback(app_dir=app_dir)
    assert stored is not None
    assert "xml.etree" in stored.error
    mark_launch_fallback_notified(app_dir=app_dir)

