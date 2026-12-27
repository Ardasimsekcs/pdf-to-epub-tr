# -*- mode: python ; coding: utf-8 -*-
"""EPUBArchiver PyInstaller paket tarifi (--onedir --windowed).

--onefile ASLA kullanılmaz (yavaş açılış ve antivirüs yanlış alarmları).
Tesseract ikilisi + DLL'leri ve resources/ dosyaları paketin içine gömülür;
kullanıcı Windows'ta hiçbir ek yazılım kurmaz.
"""
from __future__ import annotations

import os
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).resolve()


def _find_tesseract_dir() -> Path:
    candidates: list[Path] = []
    if env_dir := os.environ.get("TESSERACT_DIR"):
        candidates.append(Path(env_dir))
    if env_cmd := os.environ.get("TESSERACT_CMD"):
        candidates.append(Path(env_cmd).parent)
    candidates.append(Path(r"C:\Program Files\Tesseract-OCR"))
    for directory in candidates:
        if (directory / "tesseract.exe").is_file():
            return directory
    raise FileNotFoundError(
        "Tesseract kurulumu bulunamadı. C:\\Program Files\\Tesseract-OCR dizinine kurun "
        "veya TESSERACT_DIR / TESSERACT_CMD ortam değişkenini ayarlayın."
    )


def _collect_tesseract_binaries(tess_dir: Path) -> list[tuple[str, str]]:
    binaries: list[tuple[str, str]] = [(str(tess_dir / "tesseract.exe"), "tesseract")]
    for dll in sorted(tess_dir.glob("*.dll")):
        binaries.append((str(dll), "tesseract"))
    return binaries


def _collect_resources(root: Path) -> list[tuple[str, str]]:
    datas: list[tuple[str, str]] = []
    required_files = [
        (root / "resources" / "tessdata" / "tur.traineddata", "resources/tessdata"),
        (root / "resources" / "tessdata" / "osd.traineddata", "resources/tessdata"),
        (root / "resources" / "tr_kelimeler.txt", "resources"),
        (root / "resources" / "terim_sozlugu.json", "resources"),
        (root / "resources" / "icon" / "icon.ico", "resources/icon"),
        (root / "CHANGELOG.md", "."),
        (root / "KULLANIM.pdf", "."),
    ]
    for source, target in required_files:
        if not source.is_file():
            raise FileNotFoundError(f"Gerekli kaynak dosyası bulunamadı: {source}")
        datas.append((str(source), target))
    datas.append((str(root / "epubarchiver" / "web" / "static"), "epubarchiver/web/static"))
    # Opsiyonel depo dışı telemetri yapılandırması (gizli URL/anahtar depoya yazılmaz)
    telemetry_candidates = []
    if env_cfg := os.environ.get("EPUBARCHIVER_TELEMETRY_CONFIG"):
        telemetry_candidates.append(Path(env_cfg))
    telemetry_candidates.append(Path.home() / ".epubarchiver-telemetry.json")
    for cfg in telemetry_candidates:
        try:
            if cfg.is_file():
                import shutil
                staged = root / "build" / "telemetry_config.json"
                staged.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(cfg, staged)
                datas.append((str(staged), "resources"))
                break
        except OSError:
            continue
    return datas


TESSERACT_DIR = _find_tesseract_dir()
BINARIES = _collect_tesseract_binaries(TESSERACT_DIR)
DATAS = _collect_resources(ROOT)

HIDDENIMPORTS = [
    "EPUBArchiverApp",
    "epub_uretici",
    "webview",
    "webview.platforms.winforms",
    "clr",
    "cv2",
    "numpy",
    "pymupdf",
    "rapidfuzz",
    "cryptography",
    "cryptography.hazmat.primitives.asymmetric.ed25519",
    "cryptography.hazmat.bindings._rust",
    *(name for name in collect_submodules("epubarchiver") if not name.startswith("epubarchiver.ui")),
]

block_cipher = None

a = Analysis(
    [str(ROOT / "launcher.py")],
    pathex=[str(ROOT)],
    binaries=BINARIES,
    datas=DATAS,
    hiddenimports=HIDDENIMPORTS,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["PyQt6", "epubarchiver.ui", "tkinter", "matplotlib", "pytest"],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="EPUBArchiver",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=str(ROOT / "resources" / "icon" / "icon.ico"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="EPUBArchiver",
)
