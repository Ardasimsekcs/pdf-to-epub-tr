from __future__ import annotations

import os
import subprocess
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


def reveal_in_file_manager(path: Path) -> None:
    """The folder of the file, with the file selected."""
    subprocess.Popen(["explorer", f"/select,{path}" if path.exists() else str(path.parent)])


def user_terms_path() -> Path:
    """The user's own term dictionary; until it exists the bundled one is used."""
    return app_data_dir() / "terim_sozlugu.json"


def active_terms_path() -> Path:
    user = user_terms_path()
    if user.exists():
        return user
    code_terms = Path(__file__).resolve().parent.parent / "resources" / "terim_sozlugu.json"
    if code_terms.is_file():
        return code_terms
    return resource_path("terim_sozlugu.json")


def cache_root() -> Path:
    return app_data_dir() / "cache"


def log_dir() -> Path:
    return app_data_dir() / "logs"


def app_updates_dir() -> Path:
    return app_data_dir() / "app"


def corrections_log_path() -> Path:
    """Append-only JSONL log of manual word corrections made by the user."""
    return app_data_dir() / "duzeltmeler.jsonl"


def dismissed_suggestions_path() -> Path:
    """Pairs the user explicitly dismissed from term-dictionary suggestions."""
    return app_data_dir() / "reddedilen_oneriler.json"


def telemetry_queue_dir() -> Path:
    """Offline queue for pending report uploads when the network is unavailable."""
    return app_data_dir() / "rapor_kuyrugu"


def telemetry_config_path() -> Path | None:
    """Locate the telemetry endpoint/secret JSON outside the repo or inside the packaged bundle."""
    candidates: list[Path] = [resource_path("telemetry_config.json")]
    env_path = os.environ.get("EPUBARCHIVER_TELEMETRY_CONFIG")
    if env_path:
        candidates.append(Path(env_path))
    candidates.append(Path.home() / ".epubarchiver-telemetry.json")
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def manual_pdf_path() -> Path | None:
    """Locate KULLANIM.pdf in the active code/update dir, next to the frozen exe, or in the bundle."""
    candidates: list[Path] = [Path(__file__).resolve().parent.parent / "KULLANIM.pdf"]
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).resolve().parent / "KULLANIM.pdf")
    candidates.append(bundle_root() / "KULLANIM.pdf")
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None
