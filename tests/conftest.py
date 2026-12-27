from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from epubarchiver.models import BBox, Line, Page, Word  # noqa: E402
from epubarchiver.turkish import WordList  # noqa: E402


@pytest.fixture(autouse=True)
def _isolated_app_data(monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory) -> None:
    """Tests must never write into the real corrections log, term dictionary or cache of the user."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path_factory.mktemp("appdata")))


@pytest.fixture(autouse=True)
def _real_settings_are_out_of_reach(monkeypatch: pytest.MonkeyPatch) -> None:
    """A test that forgets to pass its own store must fail, not open the user's settings."""
    from epubarchiver.settings import REGISTRY_PATH, RegistryStore

    original = RegistryStore.__init__

    def guarded(self: RegistryStore, path: str = REGISTRY_PATH) -> None:
        assert path != REGISTRY_PATH, "test, kullanıcının gerçek ayarlarını açmaya çalıştı"
        original(self, path)

    monkeypatch.setattr(RegistryStore, "__init__", guarded)


@pytest.fixture
def small_wordlist() -> WordList:
    return WordList(
        {
            "için": 1_800_000,
            "simdi": 5_000,
            "şimdi": 480_000,
            "kızıl": 9_000,
            "kizil": 200,
            "gözlerime": 2_000,
            "bir": 6_000_000,
            "adam": 100_000,
            "gelmek": 50_000,
            "ağabeyim": 3_000,
            "çok": 900_000,
            "evet": 500_000,
            "değil": 400_000,
            "dedi": 90_000,
            "kalem": 5_000,
            "kaleme": 400,
            "doğru": 300_000,
            "ve": 2_500_000,
            "modern": 4_000,
            "sen": 1_000_000,
        }
    )


def make_page(texts: list[str], number: int = 1) -> Page:
    lines = []
    y = 100
    for text in texts:
        words = []
        x = 100
        for token in text.split():
            width = 30 * len(token)
            words.append(Word(text=token, bbox=BBox(x, y, x + width, y + 40), conf=95.0))
            x += width + 20
        lines.append(Line.from_words(words))
        y += 60
    page = Page(number=number, pdf_index=number - 1, width=2000, height=3000, lines=lines)
    page.assign_ids()
    return page
