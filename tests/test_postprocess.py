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


def test_term_dictionary_new_format(tmp_path: Path) -> None:
    path = tmp_path / "terimler.json"
    data = {"surum": 1, "otomatik_benzer": True, "terimler": [{"dogru": "Roque", "yanlis": ["Rogue"]}, {"dogru": "Quinn"}]}
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    terms = TermDictionary.load(path)
    assert terms.fuzzy and terms.names == {"Roque", "Quinn"}
    assert terms.lookup("Rogue") == "Roque"
    assert terms.lookup("Roguenun") == "Roquenun"
    assert terms.lookup("Roguelı") is None


def fuzzy_processor(wordlist: WordList) -> PostProcessor:
    return PostProcessor(wordlist, TermDictionary({"Rogue": "Roque"}, names=["Quinn", "Sevro"], fuzzy=True))


@pytest.mark.parametrize(
    ("raw", "start", "expected"),
    [
        ("Ouinn", False, "Quinn"),
        ("Guinn’in", False, "Quinn’in"),
        ("Ouinnle,", False, "Quinnle,"),
        ("OUINN", False, "QUINN"),
        ("Ouinn", True, "Quinn"),
        ("Rogue", True, "Roque"),
        ("Ouinnsiz", False, "Ouinnsiz"),
        ("Qninn", False, "Quinn"),
        ("Sevra", False, "Sevra"),
        ("ouinn", False, "ouinn"),
    ],
)
def test_fuzzy_names(small_wordlist: WordList, raw: str, start: bool, expected: str) -> None:
    assert fuzzy_processor(small_wordlist).process_word_text(raw, sentence_start=start) == expected


def test_fuzzy_names_respect_sentence_start(small_wordlist: WordList) -> None:
    terms = TermDictionary(names=["Çakal", "Quinn"], fuzzy=True)
    wordlist = WordList({"sakal": 1500, "bir": 100})
    proc = PostProcessor(wordlist, terms)
    assert proc.process_word_text("Sakal", sentence_start=True) == "Sakal"
    assert proc.process_word_text("Sakal", sentence_start=False) == "Çakal"
    assert proc.process_word_text("Gninn", sentence_start=True) == "Gninn"
    assert proc.process_word_text("Gninn", sentence_start=False) == "Quinn"


def test_fuzzy_off_by_default(small_wordlist: WordList) -> None:
    proc = PostProcessor(small_wordlist, TermDictionary(names=["Quinn"]))
    assert proc.process_word_text("Ouinn", sentence_start=False) == "Ouinn"


def test_name_apostrophe_repair(small_wordlist: WordList) -> None:
    page = make_page(["dedi Cassius*a ve Bellona? yı gördü.", "“Hükümdar”ın emri Kamus” a gitti", "Neden? de dedi"])
    out = fuzzy_processor(small_wordlist).process_lines(page.lines)
    assert texts(out) == ["dedi Cassius’a ve Bellona’yı gördü.", "“Hükümdar”ın emri Kamus’a gitti", "Neden? de dedi"]
    merged = out[0].words[3]
    assert merged.bbox.x0 == page.lines[0].words[3].bbox.x0
    assert merged.bbox.x1 == page.lines[0].words[4].bbox.x1


def test_open_quote_keeps_closing_mark_on_split_suffix(small_wordlist: WordList) -> None:
    page = make_page(["bir “Maske” yi taktı"])
    out = fuzzy_processor(small_wordlist).process_lines(page.lines)
    assert texts(out) == ["bir “Maske”yi taktı"]


def test_term_with_detached_suffix_merged(small_wordlist: WordList) -> None:
    page = make_page(["dedi Rogue a. Ouinn nın"])
    out = fuzzy_processor(small_wordlist).process_lines(page.lines)
    assert texts(out) == ["dedi Roque’a. Quinn’nın"]


def test_term_set_round_trip_and_cleanup(tmp_path: Path) -> None:
    from epubarchiver.ocr.postprocess import TermEntry, TermSet, term_core

    terms = TermSet([TermEntry(" Roque ", ["Rogue", "rogue", "", "Roque"]), TermEntry("", ["x"]), TermEntry("Quinn", ["Ouinn"])])
    terms.add("Quinn", ["Guinn", "Ouinn"])
    terms.add("Rook", ["Rogue"])
    terms.clean()
    assert [(e.right, e.wrongs) for e in terms.entries] == [("Roque", []), ("Quinn", ["Ouinn", "Guinn"]), ("Rook", ["Rogue"])]
    path = tmp_path / "alt klasör" / "sözlük.json"
    terms.save(path)
    terms.fuzzy = False
    terms.save(path)
    assert path.with_name("sözlük.json.bak").is_file()
    loaded = TermSet.load(path)
    assert not loaded.fuzzy and [(e.right, e.wrongs) for e in loaded.entries] == [(e.right, e.wrongs) for e in terms.entries]
    assert loaded.dictionary().lookup("Guinn’in".partition("’")[0]) == "Quinn"
    legacy = TermSet.from_data({"Darroıv": "Darrow", "Darrovv": "Darrow"})
    assert not legacy.fuzzy and [(e.right, e.wrongs) for e in legacy.entries] == [("Darrow", ["Darroıv", "Darrovv"])]
    assert term_core("“Rogue’un,") == "Rogue"
    with pytest.raises(ValueError):
        TermSet.from_data({"terimler": "yok"})
    with pytest.raises(ValueError):
        TermSet.from_data({"terimler": [{"dogru": "Roque", "yanlis": "Rogue"}]})


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Rogue’un", "Roque’un"),
        ("Rogue’a", "Roque’a"),
        ("Rogue'un", "Roque’un"),
        ("Rogue`un", "Roque’un"),
        ("Rogue´a", "Roque’a"),
        ("Rogue‘un", "Roque’un"),
        ("Rogue′a", "Roque’a"),
        ("“Rogue’un,”", "“Roque’un,”"),
        ("“Rogue'un,”", "“Roque’un,”"),
        ("(Rogue'dan)", "(Roque’dan)"),
        ("ROGUE’UN", "ROQUE’UN"),
        ("ROGUE'A", "ROQUE’A"),
        ("rogue’a", "Roque’a"),
        ("İkaros’a", "İkarus’a"),
        ("İKAROS'UN", "İKARUS’UN"),
        ("O'Faron'ın", "O’Faran’ın"),
        ("Paks'a", "Pax’a"),
    ],
)
def test_suffixed_terms_apostrophe_variants_and_turkish_case(small_wordlist: WordList, raw: str, expected: str) -> None:
    terms = TermDictionary({"Rogue": "Roque", "İkaros": "İkarus", "O'Faron": "O’Faran", "Paks": "Pax"})
    proc = PostProcessor(small_wordlist, terms)
    assert proc.process_word_text(raw) == expected


def test_term_dictionary_lookup_suffixed_and_term_core() -> None:
    from epubarchiver.ocr.postprocess import term_core

    terms = TermDictionary({"Rogue": "Roque", "İkaros": "İkarus"})
    assert terms.lookup("Rogue’un") == "Roque’un"
    assert terms.lookup("Rogue'a") == "Roque’a"
    assert terms.lookup("ROGUE'UN") == "ROQUE’UN"
    assert terms.lookup("İKAROS'A") == "İKARUS’A"
    assert term_core("“Rogue'un,") == "Rogue"
    assert term_core("O’Faran’ın") == "O’Faran"
    assert term_core("O’Faran") == "O’Faran"


def test_fuzzy_resemble_with_straight_apostrophe(small_wordlist: WordList) -> None:
    proc = fuzzy_processor(small_wordlist)
    assert proc.process_word_text("Ouinn'in", sentence_start=False) == "Quinn’in"
    assert proc.process_word_text("“Guinn'e,”", sentence_start=False) == "“Quinn’e,”"

