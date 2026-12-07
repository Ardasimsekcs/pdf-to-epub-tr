"""Güncelleme paketlerini doğrulamak için programa gömülü Ed25519 açık anahtarı.

Özel anahtar (`%USERPROFILE%\\.epubarchiver-signing.key`) ASLA depoya yazılmaz.
Anahtar üretmek ve bu dosyaya açık anahtarı işlemek için:
    .venv\\Scripts\\python build_scripts\\build_app_zip.py --init-key
"""
from __future__ import annotations

# 64 hex karakterlik (32 bayt) Ed25519 açık anahtarı.
# `--init-key` çalıştırılıp gerçek açık anahtar gömülene kadar boştur ve
# bu hâlde tüm güncelleme paketleri güvenlik gereği reddedilir.
UPDATE_PUBLIC_KEY_HEX: str = ""
