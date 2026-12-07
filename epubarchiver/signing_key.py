"""Güncelleme paketlerini doğrulamak için programa gömülü Ed25519 açık anahtarı.

Özel anahtar (`%USERPROFILE%\\.epubarchiver-signing.key`) ASLA depoya yazılmaz.
Anahtar üretmek ve bu dosyaya açık anahtarı işlemek için:
    .venv\\Scripts\\python build_scripts\\build_app_zip.py --init-key
"""
from __future__ import annotations

UPDATE_PUBLIC_KEY_HEX: str = "02f1e63909a9bb7d655d828f2ae4cb6739e93047a5fedbc05decf197081b7b2d"
