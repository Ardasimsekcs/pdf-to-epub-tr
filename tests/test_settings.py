from __future__ import annotations

import json
import uuid
import winreg
from collections.abc import Iterator
from pathlib import Path

import pytest

from epubarchiver.settings import REGISTRY_PATH, AppSettings, RegistryStore


@pytest.fixture
def key() -> Iterator[str]:
    """A throwaway registry key; the user's own settings are never opened."""
    org = f"EPUBArchiverTest-{uuid.uuid4().hex}"
    yield org

    def remove(path: str) -> None:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as handle:
            children = [winreg.EnumKey(handle, i) for i in range(winreg.QueryInfoKey(handle)[0])]
        for child in children:
            remove(f"{path}\\{child}")
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)

    remove(f"Software\\{org}")


def _fill(settings: AppSettings) -> None:
    settings.last_project = "D:/Şükrü'nün Kitapları/ığdır.epubproje.json"
    settings.last_dir = "@garip/klasör"
    settings.add_recent("C:/kitap bir.epubproje.json")
    settings.add_recent("@C:/İkinci.epubproje.json")
    settings.set_last_page("ab" * 32, 137)
    settings.workers = 3
    settings.low_conf = 72.5
    settings.auto_update_check = False
    settings.auto_style_scan = True
    settings.auto_approve_styles = False
    settings.scene_break_style = "asterism"
    settings.default_epub_template = {"css": "p { color: red; }\n/* ığ */"}
    settings.welcome_shown = True
    settings.telemetry_consent_asked = True
    settings.telemetry_consent = False
    settings.last_corrections_lines = 12
    settings.add_notified_broken_version("0.6.1")
    settings.set_recent_summary("C:/kitap bir.epubproje.json", "Kızıl", "review", "7 italik onay bekliyor")


def _read(settings: AppSettings) -> dict[str, object]:
    names = [n for n, v in vars(AppSettings).items() if isinstance(v, property)]
    return {n: getattr(settings, n) for n in names} | {
        "last_page": settings.last_page("ab" * 32),
        "summaries": settings.recent_summaries(),
    }


def _raw(path: str) -> dict[str, tuple[object, int]]:
    out: dict[str, tuple[object, int]] = {}
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as handle:
        subkeys, values, _ = winreg.QueryInfoKey(handle)
        for i in range(values):
            name, value, kind = winreg.EnumValue(handle, i)
            out[name] = (value, kind)
        for child in [winreg.EnumKey(handle, i) for i in range(subkeys)]:
            out |= {f"{child}/{k}": v for k, v in _raw(f"{path}\\{child}").items()}
    return out


def test_settings_are_kept_the_way_older_versions_did(key: str) -> None:
    """``ayarlar_0_6.json`` was written to the registry by ``QSettings`` of 0.6."""
    expected = json.loads((Path(__file__).parent / "data" / "ayarlar_0_6.json").read_text(encoding="utf-8"))
    new = AppSettings(RegistryStore(rf"Software\{key}\yeni"))
    _fill(new)
    assert len(new.install_id) == 32
    new.store.setValue("telemetry/install_id", "0" * 32)
    assert {name: list(value) for name, value in _raw(rf"Software\{key}\yeni").items()} == expected

    for name, (value, kind) in expected.items():
        group, _, last = rf"Software\{key}\eski/{name}".replace("/", "\\").rpartition("\\")
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, group) as handle:
            winreg.SetValueEx(handle, last, 0, kind, value)
    assert _read(AppSettings(RegistryStore(rf"Software\{key}\eski"))) == _read(new)


def test_empty_registry_gives_defaults_without_creating_keys(key: str) -> None:
    path = rf"Software\{key}\bos"
    settings = AppSettings(RegistryStore(path))
    assert settings.recent_projects == [] and settings.last_page("x") == 1 and settings.low_conf == 70.0
    assert settings.auto_update_check and not settings.telemetry_consent
    with pytest.raises(FileNotFoundError):
        winreg.OpenKey(winreg.HKEY_CURRENT_USER, path)
    settings.workers = 2
    assert settings.workers == 2 and settings.default_epub_template == {}


def test_settings_keep_the_place_used_by_older_versions() -> None:
    assert REGISTRY_PATH == r"Software\EPUBArchiver\EPUBArchiver"


def test_remove_recent_updates_list_summary_and_last_project(key: str) -> None:
    settings = AppSettings(RegistryStore(rf"Software\{key}\sil"))
    first = r"C:\Kitaplar\Birinci.epubproje.json"
    second = r"C:\Kitaplar\Ikinci.epubproje.json"
    settings.add_recent(first)
    settings.add_recent(second)
    settings.set_recent_summary(first, "Birinci", "review", "2 kontrol bekliyor")
    settings.set_recent_summary(second, "İkinci", "export", "EPUB hazır", r"C:\Kitaplar\Ikinci.epub")
    settings.last_project = first
    settings.set_last_page("aa" * 32, 42)

    assert not settings.remove_recent(r"C:\Kitaplar\Yok.epubproje.json")
    assert settings.remove_recent("C:/kitaplar/birinci.epubproje.json")
    assert settings.recent_projects == [second]
    assert list(settings.recent_summaries().keys()) == [str(Path(second))]
    assert settings.recent_summaries()[str(Path(second))]["title"] == "İkinci"
    assert settings.last_project == ""
    assert settings.last_page("aa" * 32) == 42

    # Removing a book that is not last_project keeps last_project intact
    settings.last_project = r"C:\Kitaplar\Baska.epubproje.json"
    assert settings.remove_recent(second)
    assert settings.recent_projects == []
    assert settings.recent_summaries() == {}
    assert settings.last_project == r"C:\Kitaplar\Baska.epubproje.json"
