from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "EPUBArchiver"


def bundle_root() -> Path:
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle:
        return Path(bundle)
    return Path(__file__).resolve().parent.parent


def resource_path(*parts: str) -> Path:
    return bundle_root().joinpath("resources", *parts)


def app_data_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA")
    root = Path(base) if base else Path.home() / "AppData" / "Local"
    return root / APP_NAME


def user_terms_path() -> Path:
    """The user's own term dictionary; until it exists the bundled one is used."""
    return app_data_dir() / "terim_sozlugu.json"


def active_terms_path() -> Path:
    user = user_terms_path()
    return user if user.exists() else resource_path("terim_sozlugu.json")


def cache_root() -> Path:
    return app_data_dir() / "cache"


def log_dir() -> Path:
    return app_data_dir() / "logs"


def app_updates_dir() -> Path:
    return app_data_dir() / "app"
