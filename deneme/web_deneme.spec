# -*- mode: python ; coding: utf-8 -*-
"""Aşama 2 deneme paketi. Yayın paketine (epubarchiver.spec, build.bat) dokunmaz."""
from pathlib import Path

KLASOR = Path(SPECPATH).resolve()

a = Analysis(
    [str(KLASOR / "web_deneme.py")],
    pathex=[str(KLASOR.parent), str(KLASOR)],
    datas=[(str(KLASOR / "arayuz"), "arayuz")],
    hiddenimports=["olc"],
    excludes=["PyQt6", "tkinter", "matplotlib", "pytest"],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="WebDeneme", console=False, upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name="WebDeneme", upx=False)
