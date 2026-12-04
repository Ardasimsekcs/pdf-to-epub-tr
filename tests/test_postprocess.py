from __future__ import annotations

import json
from pathlib import Path

import pytest

from epubarchiver.models import ParaStart
from epubarchiver.ocr.postprocess import PostProcessor, TermDictionary, _candidates, correct_confusions
from epubarchiver.turkish import WordList
from tests.conftest import make_page


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("lçin", "için"),
        ("1çin", "için"),
        ("Için", "İçin"),
        ("sımdi", "şimdi"),
        ("simdi", "simdi"),
        ("kizil", "kizil"),
        ("SIMDI", "ŞİMDİ"),
        ("KIZIL", "KIZIL"),
        ("DEGIL", "DEĞİL"),
        ("II", "II"),
        ("XIV", "XIV"),
        ("Isparta", "Isparta"),
        ("Ian", "Ian"),
        ("gozlerime", "gözlerime"),
        ("adarn", "adam"),
        ("ağabeylm", "ağabeyim"),
        ("çok", "çok"),
        ("kaleme", "kaleme"),
        ("modern", "modern"),
        ("xyz", "xyz"),
        ("12", "12"),
        ("a", "a"),
    ],
)
def test_correct_confusions(raw: str, expected: str, small_wordlist: WordList) -> None:
    assert correct_confusions(raw, small_wordlist) == expected


REAL_LIST = Path(__file__).resolve().parent.parent / "resources" / "tr_kelimeler.txt"


@pytest.fixture(scope="module")
def real_wordlist() -> WordList:
    if not REAL_LIST.exists():
        pytest.skip("resources/tr_kelimeler.txt yok")
    return WordList.load(REAL_LIST)


@pytest.mark.parametrize(
    "word",
    ["ölür", "peş", "yaslandım", "acısından", "takıp", "kor", "Asık", "dondu", "II", "IV", "VI", "XXI", "XL", "Isparta", "Ilgaz", "Ivan", "Ian", "Igor"],
)
def test_real_list_keeps_valid_words(word: str, real_wordlist: WordList) -> None:
    assert correct_confusions(word, real_wordlist) == word


@pytest.mark.parametrize(("raw", "expected"), [("1çin", "için"), ("gözlerirne", "gözlerime")])
def test_real_list_fixes_ocr_errors(raw: str, expected: str, real_wordlist: WordList) -> None:
    assert correct_confusions(raw, real_wordlist) == expected


def test_candidates_limit_edits() -> None:
    cands = _candidates("sisis")
    assert "şişis" in cands and "şişiş" not in cands
    assert "sisis" not in cands


def test_term_dictionary_case_preserved(tmp_path: Path) -> None:
    path = tmp_path / "terim sözlüğü.json"
    path.write_text(json.dumps({"Darroıv": "Darrow", "kizil yukselis": "x"}, ensure_ascii=False), encoding="utf-8")
    terms = TermDictionary.load(path)
    assert terms.lookup("darroıv") == "Darrow"
    assert terms.lookup("DARROIV") == "DARROW"
    names = TermDictionary({"PİERCE": "PIERCE"})
    assert names.lookup("PIERCE") == "PIERCE"
    assert names.lookup("PİERCE") == "PIERCE"
    assert TermDictionary({"Pıerce": "Pierce"}).lookup("PIERCE") == "PİERCE"
    assert terms.lookup("Darroıv") == "Darrow"
    assert TermDictionary.load(tmp_path / "yok.json").lookup("x") is None


def test_term_dictionary_rejects_non_object(tmp_path: Path) -> None:
    path = tmp_path / "liste.json"
    path.write_text("[1, 2]", encoding="utf-8")
    with pytest.raises(ValueError):
        TermDictionary.load(path)


def processor(wordlist: WordList) -> PostProcessor:
    return PostProcessor(wordlist, TermDictionary({"Darroıv": "Darrow"}))


def texts(lines) -> list[str]:
    return [line.plain_text() for line in lines]


def test_process_lines_quotes_dialogue_and_terms(small_wordlist: WordList) -> None:
    page = make_page(['"Sımdi gel," dedi Darroıv.', "-Evet, dedi.", "- Hayır", "''Kızıl'' dedi"])
    page.lines[1].para_start = ParaStart.FORCED_ON
    out = processor(small_wordlist).process_lines(page.lines)
    assert texts(out) == ["“Şimdi gel,” dedi Darrow.", "— Evet, dedi.", "— Hayır", "“Kızıl” dedi"]
    assert out[1].para_start is ParaStart.FORCED_ON
    dash, rest = out[1].words[0], out[1].words[1]
    assert dash.bbox.x0 == page.lines[1].words[0].bbox.x0
    assert dash.bbox.x1 == rest.bbox.x0
    assert page.lines[0].words[0].text == '"Sımdi'


def test_hyphen_fragments_are_not_corrected(small_wordlist: WordList) -> None:
    page = make_page(["bir adam ko-", "nuşu sımdi"])
    out = processor(small_wordlist).process_lines(page.lines)
    assert texts(out) == ["bir adam ko-", "nuşu şimdi"]


def test_empty_words_and_lines_removed(small_wordlist: WordList) -> None:
    page = make_page(["­", "bir ​ adam"])
    out = processor(small_wordlist).process_lines(page.lines)
    assert texts(out) == ["bir adam"]


def test_lone_dash_line_kept(small_wordlist: WordList) -> None:
    page = make_page(["-", "-ler eki", "- ve sonra"])
    out = processor(small_wordlist).process_lines(page.lines)
    assert texts(out) == ["-", "-ler eki", "- ve sonra"]


def test_terms_apply_to_suffixed_names_and_skip_phrases(small_wordlist: WordList) -> None:
    proc = PostProcessor(small_wordlist, TermDictionary({"Darrovv": "Darrow", "iki kelime": "x"}))
    assert len(proc.terms) == 1
    assert proc.process_word_text("Darrovv’un,") == "Darrow’un,"


def test_quotes_across_many_words(small_wordlist: WordList) -> None:
    page = make_page(['"Bir adam" dedi, "ve sen?"'])
    out = processor(small_wordlist).process_lines(page.lines)
    assert texts(out) == ["“Bir adam” dedi, “ve sen?”"]
