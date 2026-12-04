from __future__ import annotations

import unicodedata

import pytest

from epubarchiver.turkish import (
    WordList,
    collapse_quote_pairs,
    is_capitalized,
    is_upper_word,
    kindle_risky_chars,
    kindle_safe,
    match_case,
    normalize_quotes,
    split_leading_dash,
    tr_capitalize,
    tr_casefold,
    tr_lower,
    tr_upper,
    word_core,
)


@pytest.mark.parametrize(
    ("lower", "upper"),
    [("istanbul", "İSTANBUL"), ("ılık", "ILIK"), ("şöyle güzel", "ŞÖYLE GÜZEL"), ("çiğdem", "ÇİĞDEM")],
)
def test_upper_lower_round_trip(lower: str, upper: str) -> None:
    assert tr_upper(lower) == upper
    assert tr_lower(upper) == lower


def test_casefold_keeps_dotted_and_dotless_apart() -> None:
    assert tr_casefold("IŞIK") == "ışık"
    assert tr_casefold("İzmir") == "izmir"
    assert tr_casefold("IZMIR") != tr_casefold("İZMİR")


def test_capitalize_and_match_case() -> None:
    assert tr_capitalize("istanbul") == "İstanbul"
    assert tr_capitalize("ırmak") == "Irmak"
    assert match_case("İSTANBUL", "izmir") == "İZMİR"
    assert match_case("Darroıv", "darrow") == "Darrow"
    assert match_case("kelime", "doğru") == "doğru"
    assert match_case("A", "ali") == "Ali"
    assert is_upper_word("ÇİĞ") and not is_upper_word("Çiğ")
    assert is_capitalized("Ilık") and not is_capitalized("ılık")


def test_kindle_safe_cleans_text_layer_artifacts() -> None:
    decomposed = "İstanbul"
    assert kindle_safe(decomposed) == "İstanbul"
    assert kindle_safe("de­ğilsin") == "değilsin"
    assert kindle_safe("﻿za​man") == "zaman"
    assert kindle_safe("ﬁlm ve") == "film ve"
    assert kindle_safe("ki̇tap") == "kitap"
    assert kindle_safe("a\x07b\nc") == "ab\nc"
    assert kindle_safe("çay saati") == "çay saati"
    s = kindle_safe("üzüm")
    assert s == "üzüm" and unicodedata.is_normalized("NFC", s)


def test_kindle_risky_chars() -> None:
    assert kindle_risky_chars("“Sen yaşlı değilsin,” dedi — Âşık…") == []
    assert kindle_risky_chars("Yıldız ⁂ ve ★") == ["⁂", "★"]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ('"Sen yaşlı değilsin," dedi.', "“Sen yaşlı değilsin,” dedi."),
        ("Ares'in Oğulları", "Ares’in Oğulları"),
        ("Ares`in ve Ares´in", "Ares’in ve Ares’in"),
        ("„Hayır“ dedi", "“Hayır” dedi"),
        ('" Hayır " dedi', "“ Hayır ” dedi"),
        ("'kelime' dedi", "‘kelime’ dedi"),
        ('("Gel")', "(“Gel”)"),
    ],
)
def test_normalize_quotes(raw: str, expected: str) -> None:
    out = normalize_quotes(raw)
    assert out == expected
    assert len(out) == len(raw)


def test_collapse_quote_pairs() -> None:
    assert collapse_quote_pairs("''Evet") == '"Evet'
    assert collapse_quote_pairs(",,Evet") == "„Evet"


def test_split_leading_dash() -> None:
    assert split_leading_dash("-Evet,") == ("-", "Evet,")
    assert split_leading_dash("--Evet") == ("--", "Evet")
    assert split_leading_dash("–“Gel") == ("–", "“Gel")
    assert split_leading_dash("-") is None
    assert split_leading_dash("---") is None
    assert split_leading_dash("kara-kuru") is None


def test_word_core_strips_punctuation() -> None:
    assert word_core("“Sen,") == "Sen"
    assert word_core("Ares’in.”") == "Ares’in"
    assert word_core("...") == ""


def test_wordlist_frequency_and_validity(small_wordlist: WordList) -> None:
    assert "İÇİN" in small_wordlist
    assert small_wordlist.frequency("Şimdi") == 480_000
    assert small_wordlist.frequency("yok-böyle") == 0
    assert small_wordlist.is_valid("“Şimdi,") is True
    assert small_wordlist.is_valid("Ares’in") is True
    assert small_wordlist.is_valid("Darrow") is True
    assert small_wordlist.is_valid("BROYVN") is False
    assert small_wordlist.is_valid("lçin") is False
    assert small_wordlist.is_valid("12") is None
    assert small_wordlist.is_valid("1923’te") is None
    assert small_wordlist.is_valid("1çin") is False
    assert small_wordlist.is_valid("—") is None
    assert small_wordlist.is_valid("kızıl-kalem") is True


def test_wordlist_valid_ratio(small_wordlist: WordList) -> None:
    assert small_wordlist.valid_ratio(["bir", "adam", "xqzv", "—", "12"]) == pytest.approx(2 / 3)
    assert small_wordlist.valid_ratio([]) == 0.0


def test_wordlist_load(tmp_path) -> None:
    path = tmp_path / "Şükrü kelimeler.txt"
    path.write_text("için\t10\nşimdi\t5\nyalın\n", encoding="utf-8")
    wl = WordList.load(path)
    assert len(wl) == 3
    assert wl.frequency("İÇİN") == 10
    assert wl.frequency("yalın") == 1
