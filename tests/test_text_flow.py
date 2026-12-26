from __future__ import annotations

from epubarchiver.models import BBox, Line, LineRole, Page, PageStatus, ParaStart, Project, Source, Style, StyleStatus, Word
from epubarchiver.text_flow import analyze, body_height, book_margins, build_document, join_hyphenated
from epubarchiver.turkish import WordList

LEFT, RIGHT, H, PITCH = 200, 1800, 40, 60


def ln(text: str, x0: int = LEFT, y: int = 300, h: int = H, x1: int | None = None, styles: dict[int, Style] | None = None) -> Line:
    tokens = text.split()
    end = x1 if x1 is not None else RIGHT
    step = (end - x0) / max(1, len(tokens))
    words = []
    for i, token in enumerate(tokens):
        style = (styles or {}).get(i, Style.NORMAL)
        status = StyleStatus.APPROVED if style is not Style.NORMAL else StyleStatus.NONE
        wx0 = round(x0 + i * step)
        words.append(Word(token, BBox(wx0, y, round(wx0 + step * 0.8), y + h), 95.0, style, status))
    return Line.from_words(words)


def centred(text: str, y: int, h: int = H, width: int = 300) -> Line:
    mid = (LEFT + RIGHT) // 2
    return ln(text, mid - width // 2, y, h, mid + width // 2)


def body(texts: list[str], y0: int = 300, indent_first: bool = False) -> list[Line]:
    lines = []
    for i, text in enumerate(texts):
        x0 = LEFT + 80 if indent_first and i == 0 else LEFT
        lines.append(ln(text, x0, y0 + i * PITCH))
    return lines


def page(number: int, lines: list[Line]) -> Page:
    p = Page(number=number, pdf_index=number - 1, width=2000, height=3000, lines=lines)
    p.assign_ids()
    return p


def header(number: int) -> Line:
    if number % 2:
        return ln(f"PIERCE BROWN | {number}", 1300, 120, 30, RIGHT)
    return ln(f"{number} | KIZIL YÜKSELİŞ", LEFT, 120, 30, 700)


FILLER = [
    "bir adam geldi ve şimdi dedi ki sen çok doğru değil",
    "evet dedi adam ve bir kalem aldı şimdi geldi",
    "sen ve ben bir adam gibi çok doğru değil evet",
    "bir kalem ve bir adam şimdi geldi dedi evet sen",
    "doğru değil dedi adam ve bir kalem aldı çok",
    "evet şimdi bir adam geldi ve sen dedi doğru.",
]


def project_of(pages: list[Page]) -> Project:
    return Project(pdf_path="x.pdf", pdf_sha256="0", pages=pages)


def texts(doc) -> list[list[str]]:
    return [[b.plain_text() for b in s.blocks] for s in doc.sections]


def test_running_heads_and_page_numbers_are_removed(small_wordlist: WordList) -> None:
    pages = [page(n, [header(n)] + body(FILLER, indent_first=True)) for n in range(10, 16)]
    pages.append(page(16, body(FILLER, indent_first=True) + [ln("16", 950, 2900, 30, 1050)]))
    report = analyze(project_of(pages), small_wordlist)
    assert report.headers == 6 and report.page_numbers == 1
    assert all(p.lines[0].role is LineRole.HEADER for p in pages[:6])
    assert pages[6].lines[-1].role is LineRole.PAGE_NUMBER
    assert report.scene_breaks == [] and report.chapters == []
    doc = build_document(project_of(pages), small_wordlist)
    assert "PIERCE" not in " ".join(b.plain_text() for s in doc.sections for b in s.blocks)


def _chapter_page(number: int) -> Page:
    lines = [
        centred("3", 500, 110, 90),
        centred("DOO", 750, 25),
        centred("DEFNE", 800, 45, 400),
        Line([Word("D", BBox(LEFT, 1490, LEFT + 120, 1625), 92.0)], BBox(LEFT, 1490, LEFT + 120, 1625), role=LineRole.DROPCAP),
        ln("iğerleriyle bir adam geldi ve şimdi dedi", LEFT + 150, 1495),
        ln("doğru el ele evet dedi adam ve bir kalem", LEFT + 150, 1555),
    ] + body(FILLER[2:], 1615)
    return page(number, lines)


def test_chapter_group_ornament_and_dropcap(small_wordlist: WordList) -> None:
    project = project_of([_chapter_page(5)])
    report = analyze(project, small_wordlist)
    p = project.pages[0]
    assert [ln.role for ln in p.lines[:4]] == [LineRole.CHAPTER_TITLE, LineRole.ORNAMENT, LineRole.CHAPTER_TITLE, LineRole.DROPCAP]
    assert [c.title for c in project.chapters] == ["3 — DEFNE"]
    assert report.chapters[0].number == 3 and report.ornaments == 1
    doc = build_document(project, small_wordlist)
    section = doc.sections[0]
    assert [[r.text for r in line] for line in section.title_lines] == [["3"], ["DEFNE"]]
    assert section.title == "3 — DEFNE"
    first = section.blocks[0].plain_text()
    assert first.startswith("Diğerleriyle bir adam") and "doğru el ele" in first


def test_ocr_one_read_as_l_and_split_initial(small_wordlist: WordList) -> None:
    lines = [centred("l", 400, 90, 60), centred("SADECE KARANLIK", 700, 50, 700)]
    initial = ln("K örlüğün bir adam geldi ve şimdi dedi", LEFT, 1000)
    initial.words[0].bbox = BBox(LEFT, 990, LEFT + 100, 1140)
    lines += [initial, ln("puslu evet dedi adam ve bir kalem", LEFT + 150, 1060)] + body(FILLER[2:], 1120)
    project = project_of([page(1, lines)])
    report = analyze(project, small_wordlist)
    assert project.chapters[0].title == "1 — SADECE KARANLIK"
    assert report.dropcaps == 1
    doc = build_document(project, small_wordlist)
    assert doc.sections[0].blocks[0].plain_text().startswith("Körlüğün bir adam")
    assert len(doc.sections[0].blocks) == 1


def test_part_level_and_numbering_gap(small_wordlist: WordList) -> None:
    part = page(1, [centred("1. KISIM", 500, 50), centred("DİKENLER", 700, 70, 500)])
    ch1 = page(2, [centred("1", 500, 90, 60), centred("BİR", 700, 45)] + body(FILLER, 1200, True))
    ch3 = page(3, [centred("3", 500, 90, 60), centred("ÜÇ", 700, 45)] + body(FILLER, 1200, True))
    project = project_of([part, ch1, ch3])
    report = analyze(project, small_wordlist)
    assert [c.level for c in project.chapters] == [1, 2, 2]
    assert report.numbering_gaps() == [(1, 3)]


def test_uppercase_body_sentence_is_not_a_chapter(small_wordlist: WordList) -> None:
    lines = body(FILLER[:3], indent_first=True) + [ln("EVET DEDİ ADAM", LEFT + 80, 480, x1=900)] + body(FILLER[3:], 540)
    project = project_of([page(1, lines)])
    analyze(project, small_wordlist)
    assert project.chapters == []


def test_scene_breaks_symbol_and_gap(small_wordlist: WordList) -> None:
    lines = body(FILLER[:3], 300, True) + [centred("* * *", 500, 30, 100)] + body(FILLER[3:], 560, True)
    lines += body(FILLER[:3], 560 + 3 * PITCH + PITCH, True)
    project = project_of([page(1, lines)])
    report = analyze(project, small_wordlist)
    assert len(report.scene_breaks) == 2
    doc = build_document(project, small_wordlist)
    kinds = [b.kind for b in doc.sections[0].blocks]
    assert kinds == ["paragraph", "scene", "paragraph", "gap", "paragraph"]


def test_hyphenation_rules(small_wordlist: WordList) -> None:
    assert join_hyphenated("ka-", "lem", small_wordlist) == "kalem"
    assert join_hyphenated("ken-", "dimi", small_wordlist) == "kendimi"
    assert join_hyphenated("Ankara-", "İstanbul", small_wordlist) == "Ankara-İstanbul"
    small_wordlist.add("ekranda")
    assert join_hyphenated("“Ek-", "randa", small_wordlist) == "“Ekranda"
    assert join_hyphenated("Bab-", "Xqz", small_wordlist) == "Bab-Xqz"
    assert join_hyphenated("Alexan-", "dar’ı", small_wordlist) == "Alexandar’ı"
    assert join_hyphenated("X-", "15", small_wordlist) == "X-15"


def test_paragraphs_indent_dialogue_short_line_and_forced(small_wordlist: WordList) -> None:
    lines = [
        ln("bir adam geldi ve şimdi dedi ki sen çok", LEFT + 80, 300),
        ln("doğru değil evet dedi adam.", LEFT, 360, x1=900),
        ln("evet şimdi bir adam geldi ve sen dedi ka-", LEFT, 420),
        ln("lem aldı adam çok doğru değil evet dedi", LEFT, 480),
        ln("— Evet dedi adam ve bir kalem aldı şimdi", LEFT, 540),
        ln("sen ve ben bir adam gibi çok doğru değil", LEFT + 80, 600),
        ln("bir kalem ve bir adam şimdi geldi dedi evet", LEFT, 660),
    ]
    lines[5].para_start = ParaStart.FORCED_OFF
    lines[6].para_start = ParaStart.FORCED_ON
    project = project_of([page(1, lines)])
    analyze(project, small_wordlist)
    paragraphs = texts(build_document(project, small_wordlist))[0]
    assert len(paragraphs) == 4
    assert "ka- lem" not in paragraphs[1] and "kalem aldı" in paragraphs[1]
    assert paragraphs[2].startswith("— Evet") and "sen ve ben" in paragraphs[2]


def test_cross_page_join_and_break(small_wordlist: WordList) -> None:
    first = page(1, body(FILLER[:5], 300, True) + [ln("evet şimdi bir adam geldi ve sen dedi", LEFT, 600)])
    second = page(2, body(["doğru değil ve bir kalem aldı adam çok"] + FILLER[1:4], 300) + [ln("doğru değil dedi.", LEFT, 540, x1=700)])
    third = page(3, body(FILLER, 300, True))
    project = project_of([first, second, third])
    analyze(project, small_wordlist)
    paragraphs = texts(build_document(project, small_wordlist))[0]
    assert len(paragraphs) == 2
    assert "sen dedi doğru değil ve bir" in paragraphs[0]


def test_only_approved_styles_become_runs(small_wordlist: WordList) -> None:
    line = ln("bir adam şimdi geldi ve dedi", LEFT + 80, 300, styles={2: Style.ITALIC, 3: Style.ITALIC})
    line.words[4].style = Style.BOLD
    line.words[4].style_status = StyleStatus.PENDING
    project = project_of([page(1, [line] + body(FILLER[1:], 360))])
    analyze(project, small_wordlist)
    runs = build_document(project, small_wordlist).sections[0].blocks[0].runs
    assert [(r.text, r.style) for r in runs[:2]] == [("bir adam", Style.NORMAL), ("şimdi geldi", Style.ITALIC)]
    assert runs[2].style is Style.NORMAL and runs[2].text.startswith("ve dedi evet")
    assert len(runs) == 3


def test_reviewed_page_roles_are_kept(small_wordlist: WordList) -> None:
    p = page(1, [header(1)] + body(FILLER, indent_first=True))
    p.lines[1].role = LineRole.ORNAMENT
    p.status = PageStatus.REVIEWED
    project = project_of([p])
    analyze(project, small_wordlist)
    assert p.lines[1].role is LineRole.ORNAMENT and p.lines[0].role is LineRole.BODY


def test_analyze_is_idempotent(small_wordlist: WordList) -> None:
    project = project_of([_chapter_page(5)])
    analyze(project, small_wordlist)
    first = [ln.role for ln in project.pages[0].lines]
    analyze(project, small_wordlist)
    assert [ln.role for ln in project.pages[0].lines] == first
    assert len(project.chapters) == 1


def test_ornament_variants(small_wordlist: WordList) -> None:
    wedged = [centred("12", 400, 90, 80), ln("BR AREL ELELLLELELİ", 860, 560, 40, 1160), centred("YIKILIŞ", 700, 55, 350)]
    thin = [centred("ULU", 550, 20, 300), centred("SAVAŞ LORDLARI", 680, 70, 800)]
    junk = [centred("||| ;", 560, 30, 300), centred("DEFNE", 700, 70, 300)]
    for title_lines, expected in ((wedged, "12 — YIKILIŞ"), (thin, "SAVAŞ LORDLARI"), (junk, "DEFNE")):
        project = project_of([page(1, title_lines + body(FILLER, 1100, True))])
        analyze(project, small_wordlist)
        assert [c.title for c in project.chapters] == [expected]


def test_chapter_number_sequence_repair(small_wordlist: WordList) -> None:
    pages = []
    for i, number in enumerate(["24", "29", "26", ")", "28"], start=1):
        pages.append(page(i, [centred(number, 400, 90, 80), centred(f"BAŞLIK {i}", 700, 50, 400)] + body(FILLER, 1100, True)))
    project = project_of(pages)
    report = analyze(project, small_wordlist)
    assert [c.number for c in report.chapters] == [24, 25, 26, 27, 28]
    assert project.chapters[1].title == "25 — BAŞLIK 2"
    assert report.numbering_gaps() == []


def test_punctuation_only_dialogue_is_text_not_ornament(small_wordlist: WordList) -> None:
    lines = body(FILLER[:3], 300, True) + [ln("“…”", LEFT + 80, 480, x1=LEFT + 200)] + body(FILLER[3:], 540, True)
    project = project_of([page(1, lines)])
    report = analyze(project, small_wordlist)
    assert report.ornaments == 0 and report.scene_breaks == []
    assert project.pages[0].lines[3].role is LineRole.BODY
    assert any(b.plain_text() == "“…”" for b in build_document(project, small_wordlist).sections[0].blocks)


def test_ornament_between_lines_is_not_a_scene_gap(small_wordlist: WordList) -> None:
    lines = body(FILLER[:3], 300, True) + [centred("|||| ||||", 520, 20, 300)] + body(FILLER[3:], 600, True)
    project = project_of([page(1, lines)])
    report = analyze(project, small_wordlist)
    assert report.ornaments == 1 and report.scene_breaks == []


def test_text_layer_dropcap_is_recomputed_and_centred_letter_is_not_one(small_wordlist: WordList) -> None:
    letter = Line([Word("A", BBox(950, 400, 1050, 560), 99.0, source=Source.TEXTLAYER)], BBox(950, 400, 1050, 560), role=LineRole.DROPCAP)
    project = project_of([page(1, [letter] + body(FILLER, 1100, True))])
    report = analyze(project, small_wordlist)
    assert project.pages[0].lines[0].role is not LineRole.DROPCAP and report.dropcaps == 0


def test_page_numbers_need_a_real_roman_numeral(small_wordlist: WordList) -> None:
    roman = page(1, body(FILLER, indent_first=True) + [ln("xii", 950, 2900, 30, 1050)])
    junk = page(2, body(FILLER, indent_first=True) + [ln("ILC", 950, 2900, 30, 1050)])
    report = analyze(project_of([roman, junk]), small_wordlist)
    assert report.page_numbers == 1 and roman.lines[-1].role is LineRole.PAGE_NUMBER


def test_book_margins_by_page_parity(small_wordlist: WordList) -> None:
    odd = page(1, body(FILLER, indent_first=True))
    even = page(2, [ln(t, LEFT - 100, 300 + i * PITCH, x1=RIGHT - 100) for i, t in enumerate(FILLER)])
    margins = book_margins([odd, even], body_height([odd, even]))
    assert margins[("full", 1)][0] == LEFT and margins[("full", 0)][0] == LEFT - 100


def test_chapter_number_runs_of_misreads_and_real_gaps(small_wordlist: WordList) -> None:
    pages = []
    for i, number in enumerate(["49", "92", "51", "29", "96", "54", "56", "57"], start=1):
        pages.append(page(i, [centred(number, 400, 90, 80), centred(f"BAŞLIK {i}", 700, 50, 400)] + body(FILLER, 1100, True)))
    report = analyze(project_of(pages), small_wordlist)
    assert [c.number for c in report.chapters] == [49, 50, 51, 52, 53, 54, 56, 57]
    assert report.numbering_gaps() == [(54, 56)]


def test_long_run_of_misread_numbers_is_fixed_on_first_analysis(small_wordlist: WordList) -> None:
    raw = [str(n) for n in range(40, 50)] + ["So", "sıl", "92", "Sİ", "DA", "29", "96", "YI", "Öte", "99"] + [str(n) for n in range(60, 66)]
    pages = [page(i, [centred(n, 400, 90, 80), centred(f"BAŞLIK {i}", 700, 50, 400)] + body(FILLER, 1100, True)) for i, n in enumerate(raw, start=1)]
    report = analyze(project_of(pages), small_wordlist)
    assert [c.number for c in report.chapters] == list(range(40, 66))


def test_unreadable_numbers_at_book_end_and_short_titles(small_wordlist: WordList) -> None:
    raw = [str(n) for n in range(45, 50)] + ["0", "ol"]
    pages = [page(i, [centred(n, 400, 90, 80), centred(f"BAŞLIK {i}", 700, 50, 400)] + body(FILLER, 1100, True)) for i, n in enumerate(raw, start=1)]
    pages.append(page(8, [centred("AY", 400, 45, 80), centred("SON SÖZ", 500, 50, 400)] + body(FILLER, 1100, True)))
    report = analyze(project_of(pages), small_wordlist)
    assert [c.number for c in report.chapters][:7] == list(range(45, 52))
    assert all("AY" not in c.title or c.number is None for c in report.chapters)


def test_running_head_below_specks_and_low_on_page(small_wordlist: WordList) -> None:
    pages = []
    for n in range(10, 16):
        speck = ln("il!", 900, 20, 25, 960)
        head = header(n)
        for w in head.words:
            w.bbox = BBox(w.bbox.x0, 230, w.bbox.x1, 260)
        head = Line.from_words(head.words)
        pages.append(page(n, [speck, head] + body(FILLER, 400, indent_first=True)))
    report = analyze(project_of(pages), small_wordlist)
    assert report.headers == 6
    assert all(p.lines[0].role is LineRole.HEADER and p.lines[1].role is LineRole.HEADER for p in pages)
    assert "il!" not in " ".join(b.plain_text() for s in build_document(project_of(pages), small_wordlist).sections for b in s.blocks)


def _prose(y0: int, n: int) -> list[Line]:
    return [ln(FILLER[i % len(FILLER)], LEFT, y0 + i * PITCH) for i in range(n)]


def _chapter(number: int, title: str, prose_pages: int) -> list[Page]:
    pages = [page(number, [centred(title, 500, 50, 400)] + _prose(1100, 30))]
    return pages + [page(number + k, _prose(300, 40)) for k in range(1, prose_pages)]


def _renumber(pages: list[Page]) -> list[Page]:
    for i, p in enumerate(pages, start=1):
        p.number, p.pdf_index = i, i - 1
        p.assign_ids()
    return pages


def test_front_matter_back_cover_and_repeated_heading(small_wordlist: WordList) -> None:
    title_page = page(0, [centred("KİTAP ADI", 900, 70, 600), centred("YAZAR", 1100, 50, 300)])
    imprint = page(0, [centred("ISBN 978", 500, 70, 400)] + _prose(700, 5))
    part = page(0, [centred("1. KISIM", 500, 50), centred("DİKENLER", 700, 70, 500)])
    prologue = page(0, [centred("GİRİŞ", 400, 70, 300), centred("KAN KIZIL", 520, 60, 400)] + _prose(1100, 30))
    pages = [title_page, imprint, part, prologue] + [page(0, _prose(300, 40)) for _ in range(5)]
    for n in (1, 2):
        pages.append(page(0, [centred(str(n), 400, 90, 80), centred(f"BAŞLIK {n}", 700, 50, 400)] + _prose(1100, 30)))
    pages.append(page(0, [centred("TEŞEKKÜRLER", 500, 70, 500)] + _prose(700, 20)))
    pages.append(page(0, [centred("TEŞEKKÜRLER", 400, 70, 500)] + _prose(300, 20)))
    pages.append(page(0, [centred("ARKA KAPAK SÖZÜ", 900, 70, 600)] + _prose(1100, 3)))
    project = project_of(_renumber(pages))
    report = analyze(project, small_wordlist)
    titles = [c.title for c in project.chapters]
    assert titles == ["1. KISIM — DİKENLER", "GİRİŞ — KAN KIZIL", "1 — BAŞLIK 1", "2 — BAŞLIK 2", "TEŞEKKÜRLER"]
    assert [c.title for c in report.front_matter] == ["KİTAP ADI — YAZAR", "ISBN 978"]
    assert [c.title for c in report.back_matter] == ["ARKA KAPAK SÖZÜ"]
    assert project.pages[-2].lines[0].role is LineRole.HEADER


def test_rejected_heading_that_closes_a_gap_becomes_a_chapter(small_wordlist: WordList) -> None:
    pages: list[Page] = []
    for n in (1, 2, 3, 4, 5):
        if n == 3:
            lines = [centred("— İKARUS", 700, 50, 400)]
        else:
            lines = [centred(str(n), 400, 90, 80), centred(f"BAŞLIK {n}", 700, 50, 400)]
        pages.append(page(n, lines + _prose(1100, 30)))
    project = project_of(pages)
    report = analyze(project, small_wordlist)
    assert [c.title for c in report.promoted] == ["— İKARUS"]
    assert [c.number for c in report.chapters] == [1, 2, 3, 4, 5]
    assert project.chapters[2].title == "3 İKARUS"


def test_heading_junk_is_dropped_but_real_titles_stay(small_wordlist: WordList) -> None:
    junk = centred("HATIR KDA ADO YO O DEREEDEDI", 560, 45, 600)
    latin = centred("HIC SUNT LEONES", 700, 60, 500)
    lines = [centred("7", 400, 90, 80), junk, latin] + _prose(1100, 30)
    project = project_of([page(1, lines)])
    analyze(project, small_wordlist)
    assert project.chapters[0].title == "7 — HIC SUNT LEONES"
    assert junk.role is LineRole.ORNAMENT


def test_part_title_on_epigraph_page_is_found(small_wordlist: WordList) -> None:
    normal = [page(n, _prose(300, 40)) for n in (1, 3, 5)]
    part = page(7, [centred("2. KISIM", 480, 48, 260), centred("İşler kötü gidiyor.", 1040, 45, 320),
                    centred("evet dedi adam ve bir", 1100, 45, 320), centred("— SEVRO", 1160, 30, 320)])
    project = project_of(normal + [part])
    analyze(project, small_wordlist)
    assert [c.title for c in project.chapters] == ["2. KISIM"]


def test_front_matter_is_left_out_unless_asked(small_wordlist: WordList) -> None:
    dedication = page(1, [centred("Bana konuşmayı öğreten", 900, 40, 600), centred("anneme", 960, 40, 200)])
    chapter = page(2, [centred("1", 300, 120, 80), centred("BÖLÜM BİR", 500, 60, 500)] + body(FILLER, 700, True))
    project = project_of([dedication, chapter])
    analyze(project, small_wordlist)
    assert len(project.chapters) == 1
    doc = build_document(project, small_wordlist)
    assert [s.title for s in doc.sections] == [project.chapters[0].title]
    assert "anneme" not in " ".join(sum(texts(doc), []))
    project.settings.include_front_matter = True
    doc = build_document(project, small_wordlist)
    assert doc.sections[0].title == "Başlangıç" and "anneme" in " ".join(texts(doc)[0])


def test_scan_speck_read_as_asterisk_is_not_a_scene_break(small_wordlist: WordList) -> None:
    speck = Line.from_words([Word("*", BBox(1000, 500, 1008, 510))])
    lines = body(FILLER[:3], 300, True) + [speck] + body(FILLER[3:], 300 + 3 * PITCH, False)
    project = project_of([page(1, lines)])
    analyze(project, small_wordlist)
    assert speck.role is LineRole.ORNAMENT
    doc = build_document(project, small_wordlist)
    assert all(b.kind == "paragraph" for b in doc.sections[0].blocks)
    assert "*" not in " ".join(texts(doc)[0])


def test_scene_break_forced_on_off_and_possible_page_boundary(small_wordlist: WordList) -> None:
    from epubarchiver.models import SceneBreak
    from epubarchiver.text_flow import body_height, book_margins, possible_page_boundary_scene_breaks

    # Page 1: 8 body lines ending with a short finished non-dialogue sentence
    p1_lines = [
        Line.from_words([Word(f"Satır {i} normal metin devam ediyor.", BBox(200, 200 + i * PITCH, 1300, 240 + i * PITCH))])
        for i in range(7)
    ]
    p1_lines.append(
        Line.from_words([Word("Her şey bitti.", BBox(200, 200 + 7 * PITCH, 520, 240 + 7 * PITCH))])
    )
    # Page 2: starts flush-left (x0=200) with uppercase non-dialogue sentence (possible boundary scene break!)
    p2_lines = [
        Line.from_words([Word("Ertesi sabah güneş doğduğunda yola çıktık.", BBox(200, 200, 1280, 240))]),
        Line.from_words([Word("Uzun yol boyunca kimse konuşmadı.", BBox(200, 200 + PITCH, 1250, 240 + PITCH))]),
    ]
    p1 = page(1, p1_lines)
    p2 = page(2, p2_lines)
    proj = project_of([p1, p2])

    bh = body_height(proj.pages)
    margins = book_margins(proj.pages, bh)
    cands = possible_page_boundary_scene_breaks(proj.pages, bh, margins)
    assert (2, p2.lines[0].id) in cands

    # Default AUTO: no gap emitted yet at boundary
    doc_auto = build_document(proj, small_wordlist)
    assert all(b.kind == "paragraph" for b in doc_auto.sections[0].blocks)

    # FORCED_ON: emits a gap before p2.lines[0] and removes from possible candidates
    p2.lines[0].scene_break = SceneBreak.FORCED_ON
    assert (2, p2.lines[0].id) not in possible_page_boundary_scene_breaks(proj.pages, bh, margins)
    doc_on = build_document(proj, small_wordlist)
    assert "gap" in [b.kind for b in doc_on.sections[0].blocks]

    # FORCED_OFF: suppresses even a mid-page auto gap
    p2.lines[1].bbox = BBox(200, 200 + 2 * PITCH, 1250, 240 + 2 * PITCH)
    p2.lines[0].scene_break = SceneBreak.FORCED_OFF
    p2.lines[1].scene_break = SceneBreak.FORCED_OFF
    doc_off = build_document(proj, small_wordlist)
    assert all(b.kind == "paragraph" for b in doc_off.sections[0].blocks)


def test_short_prose_lines_not_marked_ornament_and_kept_in_document(small_wordlist: WordList) -> None:
    """Short low-ascender/descender lines (height ~0.70–0.74× body_h, OOV names, hyphen
    continuations, dialogue, sound effects) must stay BODY and enter EPUB without creating
    spurious scene gaps."""
    short_h = 28  # 0.70 × 40 (body_h)
    samples = [
        ("“Hazırlanmazsın. Ka-", "bullenirsin.”", LEFT),
        ("“Katil. Oysa sen na-", "ziksin.”", LEFT),
        ("diye yanıtladı Di-", "omedes.", LEFT),
        ("diye karşılık verdi", "Daxo.", LEFT),
        ("diye homurdandı", "Sevro.", LEFT),
        ("bana bakamayarak.", "“Kavax...”", LEFT + 70),
        ("sonra sustu.", "Daaat. Daaaaaat.", LEFT + 70),
        ("zorunda kalabi-", "lirdin.”", LEFT),
        ("gözleri koca-", "mandı.", LEFT),
        ("öğrenmek istiyorum.”", "“Ravka.”", LEFT),
        ("korkulukta ona ka-", "tılınca.", LEFT),
        ("Dişlerimi sıktım.", "Eevecet.", LEFT + 60),
        ("Azrail’dir. Ha ha!”", "“Sevro!”", LEFT + 60),
        ("görebiliyordum.", "“Victra...”", LEFT + 60),
        ("gövdeyi yarmıştı.", "Baaaaaaaaaaaaaaam", LEFT + 70),
        ("Aeterna!", "Victrix!", LEFT + 70),
        ("öncü olduğuma inan-", "dırdılar.”", LEFT),
        ("konuşarak.", "“K-ko-korkutucu.”", LEFT + 60),
        ("diye emretti", "Tactus.", LEFT),
        ("“Herkes da-", "vetli.”", LEFT),
        ("e ederlerse tam uya-", "nacaklardı.", LEFT),
    ]
    pages_list: list[Page] = []
    for p_idx, (prev_txt, short_txt, short_x0) in enumerate(samples, start=1):
        lines = body(FILLER[:3], 240, True)
        y = 240 + 3 * PITCH
        lines.append(ln(prev_txt, LEFT, y, H, RIGHT))
        lines.append(ln(short_txt, short_x0, y + PITCH, short_h, short_x0 + 260))
        lines.extend(body(FILLER[3:], y + 2 * PITCH, True))
        pages_list.append(page(p_idx, lines))

    proj = project_of(pages_list)
    report = analyze(proj, small_wordlist)
    assert report.ornaments == 0
    assert report.scene_breaks == []

    doc = build_document(proj, small_wordlist)
    full_text = "\n".join(b.plain_text() for s in doc.sections for b in s.blocks)
    for _prev_txt, short_txt, _x0 in samples:
        if _prev_txt.endswith("-"):
            # Hyphen continuation joins onto previous word
            assert short_txt.rstrip(".”!?") in full_text
        else:
            assert short_txt in full_text


def test_old_project_recovers_false_prose_ornaments_while_preserving_real_and_reviewed(
    small_wordlist: WordList,
) -> None:
    """Re-running analyze() on a previously saved project recovers falsely-marked short
    prose lines from ORNAMENT back to BODY, while preserving image-detected bar ornaments,
    tiny non-alpha specks, floating low-conf watermarks, and REVIEWED pages."""
    short_h = 28
    # Page 1 (PROCESSED): real chapter bar ornament + false prose ornaments + speck + watermark
    bar_orn = centred("ULU", 220, 22, 300)
    bar_orn.words[0].conf = 55.0
    bar_orn.role = LineRole.ORNAMENT

    prose_prev = ln("diye karşılık verdi", LEFT, 420, H, RIGHT)
    false_daxo = ln("Daxo.", LEFT, 420 + PITCH, short_h, LEFT + 120)
    false_daxo.role = LineRole.ORNAMENT
    false_sevro = ln("“Sevro!”", LEFT + 60, 420 + 2 * PITCH, short_h, LEFT + 200)
    false_sevro.role = LineRole.ORNAMENT

    speck = ln("29", RIGHT - 40, 420 + 3 * PITCH, 12, RIGHT)
    speck.words[0].conf = 68.0
    speck.role = LineRole.ORNAMENT

    watermark = ln("£ibrary", LEFT + 380, 420 + 4 * PITCH, 20, LEFT + 520)
    watermark.words[0].conf = 12.0
    watermark.role = LineRole.ORNAMENT

    p1 = page(
        1,
        [centred("3", 120, 75, 90), bar_orn, centred("DEFNE", 300, 65, 320), prose_prev, false_daxo, false_sevro, speck, watermark]
        + body(FILLER, 420 + 5 * PITCH, True),
    )

    # Page 2 (REVIEWED): manually marked ORNAMENT must NEVER be touched
    manual_orn = ln("Sevro.", LEFT, 420, short_h, LEFT + 120)
    manual_orn.role = LineRole.ORNAMENT
    p2 = page(2, body(FILLER[:2], 240, True) + [manual_orn] + body(FILLER[2:], 420 + PITCH, True))
    p2.status = PageStatus.REVIEWED

    proj = project_of([p1, p2])
    analyze(proj, small_wordlist)

    assert false_daxo.role is LineRole.BODY
    assert false_sevro.role is LineRole.BODY
    assert bar_orn.role is LineRole.ORNAMENT
    assert speck.role is LineRole.ORNAMENT
    assert watermark.role is LineRole.ORNAMENT
    assert manual_orn.role is LineRole.ORNAMENT

    # Idempotent on second analyze()
    roles_first = [line.role for line in p1.lines]
    analyze(proj, small_wordlist)
    assert [line.role for line in p1.lines] == roles_first


def test_tall_narrator_heading_between_number_and_title_not_ornament(small_wordlist: WordList) -> None:
    """A title-sized narrator heading (>= 1.4x body_h, e.g. LYRIA or noisy OCR EPHRAMM)
    sandwiched between a chapter number and chapter title must join the chapter title just
    like known narrators, both on fresh pages and when re-analyzing old projects, while
    real bar ornaments and REVIEWED pages stay ORNAMENT."""
    # Page 1: fresh page with OOV narrator LYRIA (1.65x body_h = 66px for H=40)
    lyria = centred("LYRIA", 240, 66, 220)
    lyria.words[0].conf = 85.0
    p1 = page(
        1,
        [centred("4", 120, 80, 90), lyria, centred("Dünyalara Hoş Geldiniz", 350, 56, 520)]
        + body(FILLER, 500, True),
    )

    # Page 2: old saved project where noisy EPHRAMM (1.65x, conf=45) was previously marked ORNAMENT
    ephramm = centred("EPHRAMM", 240, 66, 260)
    ephramm.words[0].conf = 45.0
    ephramm.role = LineRole.ORNAMENT
    p2 = page(
        2,
        [centred("5", 120, 80, 90), ephramm, centred("Eller Dükü", 350, 56, 360)]
        + body(FILLER, 500, True),
    )

    # Page 3: real thin bar ornament ("ULUĞ", 0.5x, conf=23) + multi-word junk ("TANK DTAKSESAYLLLLU", 0.52x)
    ulug = centred("ULUĞ", 230, 20, 260)
    ulug.words[0].conf = 23.0
    ulug.role = LineRole.ORNAMENT
    p3 = page(
        3,
        [centred("6", 120, 80, 90), ulug, centred("TANRI KATİLLERİ", 320, 64, 480)]
        + body(FILLER, 500, True),
    )

    # Page 4: REVIEWED page where user explicitly marked a tall line ORNAMENT -> must stay ORNAMENT
    rev_lyria = centred("LYRIA", 240, 66, 220)
    rev_lyria.words[0].conf = 88.0
    rev_lyria.role = LineRole.ORNAMENT
    p4 = page(
        4,
        [centred("7", 120, 80, 90), rev_lyria, centred("Kurban", 350, 56, 260)]
        + body(FILLER, 500, True),
    )
    p4.lines[0].role = LineRole.CHAPTER_TITLE
    p4.lines[2].role = LineRole.CHAPTER_TITLE
    p4.status = PageStatus.REVIEWED

    proj = project_of([p1, p2, p3, p4])
    analyze(proj, small_wordlist)

    assert lyria.role is LineRole.CHAPTER_TITLE
    assert ephramm.role is LineRole.CHAPTER_TITLE
    assert ulug.role is LineRole.ORNAMENT
    assert rev_lyria.role is LineRole.ORNAMENT
    assert [c.title for c in proj.chapters[:3]] == [
        "4 — LYRIA — Dünyalara Hoş Geldiniz",
        "5 — EPHRAMM — Eller Dükü",
        "6 — TANRI KATİLLERİ",
    ]


def test_speck_between_body_lines_does_not_hide_scene_gap_and_matches_editor(small_wordlist: WordList) -> None:
    """Tiny non-alphanumeric scan specks (e.g. '|' 2x2px ORNAMENT on Kargalar Meclisi s.313
    or 6x18px BODY edge speck on Altın Oğul s.474) must not hide a real scene gap between
    two body lines, and editor + EPUB must agree; real text lines must never be skipped."""
    from epubarchiver.text_editor_sync import build_editable_sections

    # Case 1: tiny 2x2 px ORNAMENT speck '|' in the middle of a 2.5*PITCH scene gap
    speck_orn = Line.from_words([Word("|", BBox(800, 300 + 3 * PITCH, 802, 300 + 3 * PITCH + 2), 45.0)], role=LineRole.ORNAMENT)
    p1_lines = body(FILLER[:3], 300, True) + [speck_orn] + body(FILLER[3:], 300 + int(4.5 * PITCH), False)
    p1 = page(1, p1_lines)

    # Case 2: tiny 6x18 px right-edge BODY speck '|' splitting a 2.0*PITCH scene gap
    speck_body = Line.from_words([Word("|", BBox(1780, 300 + 3 * PITCH, 1786, 300 + 3 * PITCH + 18), 55.0)], role=LineRole.BODY)
    p2_lines = body(FILLER[:3], 300, True) + [speck_body] + body(FILLER[3:], 300 + int(4.2 * PITCH), False)
    p2 = page(2, p2_lines)

    # Case 3: real 1-word text line ("O") at same vertical position must NEVER be skipped
    real_word = ln("O", LEFT, 300 + 3 * PITCH, H, LEFT + 40)
    p3_lines = body(FILLER[:3], 300, True) + [real_word] + body(FILLER[3:], 300 + 4 * PITCH, False)
    p3 = page(3, p3_lines)

    # Case 4: tiny bottom smudge (< 0.5*H) after a speck must NOT produce a false scene gap
    smudge_speck = Line.from_words([Word("&", BBox(362, 300 + 4 * PITCH, 375, 300 + 4 * PITCH + 12), 40.0)], role=LineRole.BODY)
    tiny_smudge = Line.from_words([Word("SER", BBox(266, 300 + 4 * PITCH + 18, 386, 300 + 4 * PITCH + 36), 45.0)], role=LineRole.BODY)
    p4_lines = body(FILLER[:3], 300, True) + [smudge_speck, tiny_smudge]
    p4 = page(4, p4_lines)

    proj = project_of([p1, p2, p3, p4])
    report = analyze(proj, small_wordlist)

    # Both speck-split gaps (p1 and p2) detected; p3 and p4 have 0 gaps
    assert p1_lines[4].id in report.scene_breaks
    assert p2_lines[4].id in report.scene_breaks
    assert not any(gid.startswith("p0003-") for gid in report.scene_breaks)
    assert not any(gid.startswith("p0004-") for gid in report.scene_breaks)

    # EPUB document and editable text editor sections emit the exact same gap count (2)
    doc = build_document(proj, small_wordlist)
    epub_gaps = [b for s in doc.sections for b in s.blocks if b.kind == "gap"]
    sections = build_editable_sections(proj, small_wordlist)
    editor_gaps = [p for s in sections for p in s.paragraphs if p.kind == "gap"]
    assert len(epub_gaps) == 2
    assert len(editor_gaps) == 2
