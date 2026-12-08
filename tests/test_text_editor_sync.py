from __future__ import annotations

import unicodedata
from pathlib import Path

from PyQt6.QtGui import QUndoStack

from epubarchiver.learning import CorrectionRecord, append_corrections, load_corrections, now_iso
from epubarchiver.models import (
    BBox,
    Chapter,
    Line,
    LineRole,
    Page,
    PageStatus,
    ParaStart,
    Project,
    Source,
    Style,
    StyleStatus,
    Word,
)
from epubarchiver.text_editor_sync import (
    build_editable_sections,
    diff_paragraph_tokens,
    make_line_chapter_title,
    merge_paragraph_with_previous,
    split_paragraph_at,
)
from epubarchiver.text_flow import build_document
from epubarchiver.turkish import WordList
from epubarchiver.ui.undo_commands import ParagraphEditCommand


def _wordlist() -> WordList:
    return WordList({"kendimi": 5000, "karanlık": 3000, "gökyüzü": 2000, "şarkı": 1500, "istanbul": 8000})


def _make_line(
    words_text: list[str],
    y: int,
    *,
    x_start: int = 100,
    role: LineRole = LineRole.BODY,
    para_start: ParaStart = ParaStart.AUTO,
    height: int = 36,
) -> Line:
    words: list[Word] = []
    x = x_start
    for text in words_text:
        w = max(30, len(text) * 18)
        words.append(Word(text=text, bbox=BBox(x, y, x + w, y + height), conf=92.0, source=Source.OCR))
        x += w + 14
    return Line.from_words(words, height=height, role=role, para_start=para_start)


def _make_project(lines: list[Line], chapters: list[Chapter] | None = None) -> Project:
    page = Page(number=1, pdf_index=0, width=1200, height=1800, lines=lines, status=PageStatus.PROCESSED)
    page.assign_ids()
    project = Project(pdf_path="kitap.pdf", pdf_sha256="abc", pages=[page], chapters=chapters or [])
    if chapters is None and lines and lines[0].role is LineRole.CHAPTER_TITLE:
        project.chapters = [Chapter(title=lines[0].plain_text(), start_line_id=lines[0].id, level=1)]
    return project


def test_spell_fix_preserves_unchanged_ids_and_bboxes() -> None:
    lines = [
        _make_line(["1", "—", "DEFNE"], 100, x_start=450, role=LineRole.CHAPTER_TITLE, height=56),
        _make_line(["Rogue", "eski", "bir", "şarkı", "söyledi."], 220, x_start=150, para_start=ParaStart.FORCED_ON),
    ]
    project = _make_project(lines)
    wl = _wordlist()
    sections = build_editable_sections(project, wl)
    para = sections[0].paragraphs[0]
    orig_words = list(project.pages[0].lines[1].words)
    orig_ids = [w.id for w in orig_words]
    orig_bboxes = [w.bbox for w in orig_words]

    new_tokens = [
        ("Roque", Style.NORMAL),
        ("eski", Style.NORMAL),
        ("bir", Style.NORMAL),
        ("şarkı", Style.NORMAL),
        ("söyledi.", Style.NORMAL),
    ]
    res = diff_paragraph_tokens(project, para, new_tokens)

    assert res.changed
    assert res.affected_pages == {1}
    assert len(res.corrections) == 1
    assert res.corrections[0].old_text == "Rogue"
    assert res.corrections[0].new_text == "Roque"
    assert res.corrections[0].word_id == orig_ids[0]

    updated = project.pages[0].lines[1].words
    assert [w.id for w in updated] == orig_ids
    assert [w.bbox for w in updated] == orig_bboxes
    assert updated[0].text == "Roque"
    assert updated[0].source is Source.MANUAL
    assert all(w.source is Source.OCR for w in updated[1:])


def test_insert_and_delete_words() -> None:
    lines = [
        _make_line(["1", "—", "GİRİŞ"], 100, x_start=450, role=LineRole.CHAPTER_TITLE, height=56),
        _make_line(["Hava", "çok", "soğuktu."], 220, x_start=150, para_start=ParaStart.FORCED_ON),
    ]
    project = _make_project(lines)
    wl = _wordlist()

    # Insert at middle and end
    para = build_editable_sections(project, wl)[0].paragraphs[0]
    orig_hava_id = para.tokens[0].word_id
    orig_soguktu_id = para.tokens[2].word_id
    res = diff_paragraph_tokens(
        project,
        para,
        [
            ("Hava", Style.NORMAL),
            ("bugün", Style.NORMAL),
            ("çok", Style.NORMAL),
            ("soğuktu.", Style.NORMAL),
            ("Gerçekten.", Style.NORMAL),
        ],
    )
    assert res.changed
    words = project.pages[0].lines[1].words
    assert [w.text for w in words] == ["Hava", "bugün", "çok", "soğuktu.", "Gerçekten."]
    assert words[0].id == orig_hava_id
    assert words[3].id == orig_soguktu_id
    assert words[1].source is Source.MANUAL
    assert words[4].source is Source.MANUAL
    assert len({w.id for w in words}) == 5

    # Delete words
    para2 = build_editable_sections(project, wl)[0].paragraphs[0]
    res2 = diff_paragraph_tokens(
        project,
        para2,
        [("Hava", Style.NORMAL), ("soğuktu.", Style.NORMAL)],
    )
    assert res2.changed
    words2 = project.pages[0].lines[1].words
    assert [w.text for w in words2] == ["Hava", "soğuktu."]
    assert words2[0].id == orig_hava_id
    assert words2[1].id == orig_soguktu_id


def test_italic_and_bold_approved_and_reflected_in_document() -> None:
    lines = [
        _make_line(["1", "—", "BÖLÜM"], 100, x_start=450, role=LineRole.CHAPTER_TITLE, height=56),
        _make_line(["Bu", "gece", "dans", "edeceğiz."], 220, x_start=150, para_start=ParaStart.FORCED_ON),
    ]
    project = _make_project(lines)
    wl = _wordlist()
    para = build_editable_sections(project, wl)[0].paragraphs[0]

    res = diff_paragraph_tokens(
        project,
        para,
        [
            ("Bu", Style.ITALIC),
            ("gece", Style.ITALIC),
            ("dans", Style.BOLD),
            ("edeceğiz.", Style.NORMAL),
        ],
    )
    assert res.changed
    words = project.pages[0].lines[1].words
    assert words[0].style is Style.ITALIC and words[0].style_status is StyleStatus.APPROVED
    assert words[1].style is Style.ITALIC and words[1].style_status is StyleStatus.APPROVED
    assert words[2].style is Style.BOLD and words[2].style_status is StyleStatus.APPROVED
    assert words[3].style is Style.NORMAL and words[3].style_status is StyleStatus.NONE
    # Style-only edit does not overwrite OCR source or pollute spelling corrections log
    assert words[0].source is Source.OCR
    assert res.corrections == []

    doc = build_document(project, wl)
    runs = doc.sections[0].blocks[0].runs
    assert [(r.text, r.style) for r in runs] == [
        ("Bu gece", Style.ITALIC),
        ("dans", Style.BOLD),
        ("edeceğiz.", Style.NORMAL),
    ]


def test_paragraph_split_midline_and_linestart_and_merge() -> None:
    lines = [
        _make_line(["1", "—", "BÖLÜM"], 100, x_start=450, role=LineRole.CHAPTER_TITLE, height=56),
        _make_line(["Birinci", "cümle.", "İkinci", "cümle."], 220, x_start=150, para_start=ParaStart.FORCED_ON),
        _make_line(["Üçüncü", "satır", "devamı."], 270, x_start=100, para_start=ParaStart.FORCED_OFF),
    ]
    project = _make_project(lines)
    wl = _wordlist()

    # Mid-line split before "İkinci"
    para = build_editable_sections(project, wl)[0].paragraphs[0]
    ikinci_id = para.tokens[2].word_id
    ikinci_bbox = project.pages[0].word_by_id(ikinci_id).bbox  # type: ignore[union-attr]
    affected = split_paragraph_at(project, para, 2)
    assert affected == {1}

    doc = build_document(project, wl)
    assert [b.plain_text() for b in doc.sections[0].blocks] == [
        "Birinci cümle.",
        "İkinci cümle. Üçüncü satır devamı.",
    ]
    # Word id and bbox preserved across line split
    kept = project.pages[0].word_by_id(ikinci_id)
    assert kept is not None and kept.bbox == ikinci_bbox

    # Line-start split before "Üçüncü"
    sections2 = build_editable_sections(project, wl)
    second_para = sections2[0].paragraphs[1]
    affected2 = split_paragraph_at(project, second_para, 2)
    assert affected2 == {1}
    doc2 = build_document(project, wl)
    assert [b.plain_text() for b in doc2.sections[0].blocks] == [
        "Birinci cümle.",
        "İkinci cümle.",
        "Üçüncü satır devamı.",
    ]

    # Merge third paragraph back with second (Backspace at paragraph start)
    sections3 = build_editable_sections(project, wl)
    affected3 = merge_paragraph_with_previous(project, sections3[0].paragraphs[2])
    assert affected3 == {1}
    doc3 = build_document(project, wl)
    assert [b.plain_text() for b in doc3.sections[0].blocks] == [
        "Birinci cümle.",
        "İkinci cümle. Üçüncü satır devamı.",
    ]


def test_turkish_characters_nfc_and_apostrophe_suffixes() -> None:
    lines = [
        _make_line(["1", "—", "İSTANBUL"], 100, x_start=450, role=LineRole.CHAPTER_TITLE, height=56),
        _make_line(["Darrow'un", "Için", "gokyuzu", "çok", "güzeldi."], 220, x_start=150, para_start=ParaStart.FORCED_ON),
    ]
    project = _make_project(lines)
    wl = _wordlist()
    para = build_editable_sections(project, wl)[0].paragraphs[0]

    # Pass NFD decomposed Turkish characters to verify NFC normalization
    nfd_gokyuzu = unicodedata.normalize("NFD", "gökyüzü")
    nfd_icin = unicodedata.normalize("NFD", "İçin")
    res = diff_paragraph_tokens(
        project,
        para,
        [
            ("Darrow’un", Style.NORMAL),
            (nfd_icin, Style.NORMAL),
            (nfd_gokyuzu, Style.NORMAL),
            ("çok", Style.NORMAL),
            ("güzeldi.", Style.NORMAL),
        ],
    )
    assert res.changed
    words = project.pages[0].lines[1].words
    assert words[0].text == "Darrow’un"
    assert words[1].text == "İçin"
    assert words[2].text == "gökyüzü"
    assert unicodedata.is_normalized("NFC", words[1].text)
    assert unicodedata.is_normalized("NFC", words[2].text)
    assert len(res.corrections) == 3


def test_hyphenated_word_edit_removes_second_fragment() -> None:
    lines = [
        _make_line(["1", "—", "BÖLÜM"], 100, x_start=450, role=LineRole.CHAPTER_TITLE, height=56),
        _make_line(["Bunu", "ken-"], 220, x_start=150, para_start=ParaStart.FORCED_ON),
        _make_line(["dimi", "bildim."], 270, x_start=100, para_start=ParaStart.FORCED_OFF),
    ]
    project = _make_project(lines)
    wl = _wordlist()
    para = build_editable_sections(project, wl)[0].paragraphs[0]
    assert [t.text for t in para.tokens] == ["Bunu", "kendimi", "bildim."]

    res = diff_paragraph_tokens(
        project,
        para,
        [("Bunu", Style.NORMAL), ("kendim", Style.ITALIC), ("bildim.", Style.NORMAL)],
    )
    assert res.changed
    doc = build_document(project, wl)
    assert doc.sections[0].blocks[0].plain_text() == "Bunu kendim bildim."
    assert [(r.text, r.style) for r in doc.sections[0].blocks[0].runs] == [
        ("Bunu", Style.NORMAL),
        ("kendim", Style.ITALIC),
        ("bildim.", Style.NORMAL),
    ]


def test_dropcap_edit_avoids_duplication() -> None:
    lines = [
        _make_line(["1", "—", "BÖLÜM"], 100, x_start=450, role=LineRole.CHAPTER_TITLE, height=56),
        _make_line(["K"], 220, x_start=100, role=LineRole.DROPCAP, height=96),
        _make_line(["aranlık", "çöktü."], 220, x_start=180, para_start=ParaStart.AUTO),
    ]
    project = _make_project(lines)
    wl = _wordlist()
    para = build_editable_sections(project, wl)[0].paragraphs[0]
    assert [t.text for t in para.tokens] == ["Karanlık", "çöktü."]

    res = diff_paragraph_tokens(project, para, [("Kızıllık", Style.NORMAL), ("çöktü.", Style.NORMAL)])
    assert res.changed
    doc = build_document(project, wl)
    assert doc.sections[0].blocks[0].plain_text() == "Kızıllık çöktü."


def test_make_line_chapter_title_and_undo_redo_with_learning_log(tmp_path: Path) -> None:
    lines = [
        _make_line(["1", "—", "BİRİNCİ"], 100, x_start=450, role=LineRole.CHAPTER_TITLE, height=56),
        _make_line(["İlk", "paragraf."], 220, x_start=150, para_start=ParaStart.FORCED_ON),
        _make_line(["İKİNCİ", "BÖLÜM"], 320, x_start=450, para_start=ParaStart.FORCED_ON),
        _make_line(["Rogue’un", "dönüşü."], 400, x_start=150, para_start=ParaStart.FORCED_ON),
    ]
    project = _make_project(lines)
    wl = _wordlist()
    stack = QUndoStack()
    notified: list[set[int]] = []

    # 1. Promote line 2 to chapter title via undoable command
    target_line = project.pages[0].lines[2]
    cmd_ch = ParagraphEditCommand.capture(
        project,
        {1},
        "Bölüm başlığı yap",
        lambda: make_line_chapter_title(project, 1, target_line.id)[1],
        include_chapters=True,
        on_change=lambda pages: notified.append(pages),
    )
    assert cmd_ch is not None
    stack.push(cmd_ch)
    assert len(project.chapters) == 2
    assert project.chapters[1].title == "İKİNCİ BÖLÜM"
    assert project.pages[0].lines[2].role is LineRole.CHAPTER_TITLE
    assert project.pages[0].status is PageStatus.REVIEWED

    # 2. Edit word in new chapter via undoable command + log to learning.py
    sections = build_editable_sections(project, wl)
    assert len(sections) == 2
    para = sections[1].paragraphs[0]
    captured_records: list[CorrectionRecord] = []

    def _mutate() -> set[int]:
        res = diff_paragraph_tokens(project, para, [("Roque’un", Style.NORMAL), ("dönüşü.", Style.NORMAL)])
        for c in res.corrections:
            captured_records.append(CorrectionRecord(c.old_text, c.new_text, "kitap.pdf", c.page_number, c.word_id, now_iso()))
        return res.affected_pages

    cmd_edit = ParagraphEditCommand.capture(project, {1}, "Metin düzenle", _mutate, on_change=lambda p: notified.append(p))
    assert cmd_edit is not None
    stack.push(cmd_edit)
    log_path = tmp_path / "corrections.jsonl"
    assert append_corrections(captured_records, path=log_path) == 1
    loaded = load_corrections(log_path)
    assert len(loaded) == 1 and loaded[0].ocr_text == "Rogue’un" and loaded[0].corrected_text == "Roque’un"

    # Undo word edit
    stack.undo()
    assert project.pages[0].lines[3].words[0].text == "Rogue’un"
    assert project.pages[0].lines[3].words[0].source is Source.OCR

    # Undo chapter promotion
    stack.undo()
    assert len(project.chapters) == 1
    assert project.pages[0].lines[2].role is LineRole.BODY
    assert project.pages[0].status is PageStatus.PROCESSED

    # Redo both
    stack.redo()
    stack.redo()
    assert len(project.chapters) == 2
    assert project.pages[0].lines[3].words[0].text == "Roque’un"
