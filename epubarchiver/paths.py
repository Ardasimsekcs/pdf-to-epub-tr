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


def cache_root() -> Path:
    return app_data_dir() / "cache"


def log_dir() -> Path:
    return app_data_dir() / "logs"
