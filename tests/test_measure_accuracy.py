from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import measure_accuracy as ma  # noqa: E402
from epubarchiver.models import PageHalf  # noqa: E402


def test_book_slug() -> None:
    assert ma.book_slug("Altın Oğul (Kızıl Yükseliş 2)") == "altin_ogul_kizil_yukselis_2"
    assert ma.book_slug("Demir Altın (Kızıl Yükseliş 4).") == "demir_altin_kizil_yukselis_4"
    assert ma.book_slug("Kızıl Yükseliş (Kızıl Yükseliş 1) ") == "kizil_yukselis_kizil_yukselis_1"
    assert ma.book_slug("İÇİNDE Şükrü") == "icinde_sukru"


def test_normalize_strips_tags_and_whitespace() -> None:
    assert ma.normalize_for_compare("<i>Şimdi</i>  gel,\n de­ğil") == "Şimdi gel, değil"


def test_score_counts_char_and_word_errors() -> None:
    ce, rc, we, rw = ma.score("Bir adam geldi.", "Bir adarn geldi.")
    assert (rc, rw) == (15, 3)
    assert ce == 2 and we == 1
    assert ma.score("aynı metin", "aynı\nmetin")[0] == 0


def test_char_confusions_and_word_errors() -> None:
    conf = ma.char_confusions("şimdi gel", "simdi ge")
    assert conf[("ş", "s")] == 1 and conf[("l", "")] == 1
    words = ma.word_errors("bir adam geldi", "bir adarn geldi")
    assert words[("adam", "adarn")] == 1


def test_find_references(tmp_path: Path) -> None:
    samples = tmp_path / "samples"
    truth = samples / "dogru"
    truth.mkdir(parents=True)
    (samples / "Altın Oğul (Kızıl Yükseliş 2).pdf").write_bytes(b"%PDF")
    (truth / "altin_ogul_kizil_yukselis_2_s050L.txt").write_text("x", encoding="utf-8")
    (truth / "altin_ogul_kizil_yukselis_2_s051.txt").write_text("x", encoding="utf-8")
    (truth / "baska_kitap_s001.txt").write_text("x", encoding="utf-8")
    (truth / "NOTLAR.txt").write_text("x", encoding="utf-8")
    refs = ma.find_references(samples, truth)
    assert [(r.ref.pdf_index, r.ref.half) for r in refs] == [(49, PageHalf.LEFT), (50, PageHalf.FULL)]


def test_aggregate_weights_by_length() -> None:
    a = ma.PageScore("k", "p1", "ocr", 0.1, 0.0, 100, 10, 20, 0, 1.0, 0)
    b = ma.PageScore("k", "p2", "ocr", 0.0, 0.0, 300, 0, 60, 0, 1.0, 0)
    totals = ma.aggregate([a, b])
    assert totals[("k", "ocr")]["cer"] == pytest.approx(10 / 400)
    assert totals[("TOPLAM", "ocr")]["pages"] == 2
