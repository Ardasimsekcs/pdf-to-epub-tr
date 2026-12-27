from __future__ import annotations


from epubarchiver.editor_session import EditorSession, Item, Place, StyleSpan, token_word_refs
from epubarchiver.models import (
    BBox,
    Chapter,
    Line,
    LineRole,
    Metadata,
    Page,
    PageStatus,
    ParaStart,
    Project,
    Source,
    Style,
    StyleStatus,
    Word,
)
from epubarchiver.turkish import WordList
from epubarchiver.undo_commands import UndoStack


def _wordlist() -> WordList:
    return WordList(
        {
            "öğrenmesi": 1500,
            "efsaneyi": 800,
            "burada": 5000,
            "yaymış": 400,
            "büyücüler": 600,
            "normal": 4000,
            "sonra": 8000,
            "dedi": 9000,
        }
    )


def _make_line(
    specs: list[tuple[str, Style, StyleStatus, bool]],
    y: int,
    *,
    x_start: int = 100,
    role: LineRole = LineRole.BODY,
    para_start: ParaStart = ParaStart.AUTO,
    height: int = 36,
) -> Line:
    words: list[Word] = []
    x = x_start
    for text, style, status, is_auto in specs:
        w = max(36, len(text) * 16)
        words.append(
            Word(
                text=text,
                bbox=BBox(x, y, x + w, y + height),
                conf=95.0,
                style=style,
                style_status=status,
                style_auto=is_auto,
                source=Source.OCR,
            )
        )
        x += w + 14
    return Line.from_words(words, height=height, role=role, para_start=para_start)


def _session(project: Project) -> tuple[EditorSession, UndoStack]:
    stack = UndoStack()
    session = EditorSession(stack, _wordlist, lambda pages: None)
    session.load(project)
    return session, stack


def _spans(session: EditorSession, item: Item) -> list[StyleSpan]:
    """What ``F4`` visits, until it comes round to the first one."""
    places: list[Place] = []
    at = (0, 0)
    while (place := session.find_next(item, *at)) is not None and place not in places:
        places.append(place)
        session.index, at = place.section, (place.paragraph, place.end)
    found = []
    for place in places:
        session.index = place.section
        span = session.style_span(place.paragraph, place.start)
        assert span is not None
        found.append(span)
    return found


def _text(span: StyleSpan) -> str:
    return " ".join(token.text for token in span.tokens)


def test_hyphenated_word_inside_style_span_decides_both_halves() -> None:
    """A line-end hyphenated word inside a pending span is one word in the text and two on
    the page; both halves are approved and undone."""
    p = StyleStatus.PENDING
    n = StyleStatus.NONE

    l1 = _make_line(
        [("Bunu", Style.NORMAL, n, False), ("çok", Style.ITALIC, p, False), ("öğren-", Style.ITALIC, p, False)],
        200,
        x_start=140,
        para_start=ParaStart.FORCED_ON,
    )
    l2 = _make_line(
        [("mesi", Style.ITALIC, p, False), ("gerekiyordu.", Style.ITALIC, p, False), ("Son.", Style.NORMAL, n, False)],
        250,
        x_start=100,
        para_start=ParaStart.FORCED_OFF,
    )
    page = Page(number=1, pdf_index=0, width=1000, height=1400, lines=[l1, l2], status=PageStatus.PROCESSED)
    page.assign_ids()
    project = Project(pdf_path="t.pdf", pdf_sha256="h2", metadata=Metadata(title="T"), pages=[page])

    session, stack = _session(project)

    (span,) = _spans(session, Item.PENDING_STYLE)
    assert _text(span) == "çok öğrenmesi gerekiyordu." and session.style_counts() == (1, 0)
    assert token_word_refs(span.tokens) == [(1, w.id) for w in (*l1.words[1:], *l2.words[:2])]

    assert session.decide_style(span, StyleStatus.APPROVED)
    for w in (l1.words[1], l1.words[2], l2.words[0], l2.words[1]):
        assert w.style_status is StyleStatus.APPROVED
    assert session.style_counts() == (0, 0)

    stack.undo()
    for w in (l1.words[1], l1.words[2], l2.words[0], l2.words[1]):
        assert w.style_status is StyleStatus.PENDING


def test_single_decision_approves_rejects_and_undoes_entire_span() -> None:
    """An answer decides all words in a multi-line span in one command,
    and a single Undo reverts every word cleanly without touching mixed-status neighbors."""
    p = StyleStatus.PENDING
    a = StyleStatus.APPROVED
    n = StyleStatus.NONE

    l1 = _make_line(
        [("Normal", Style.NORMAL, n, False), ("ilk", Style.ITALIC, p, False), ("satır", Style.ITALIC, p, False)],
        200,
        x_start=140,
        para_start=ParaStart.FORCED_ON,
    )
    l2 = _make_line(
        [("ikinci", Style.ITALIC, p, False), ("satır", Style.ITALIC, p, False), ("veya", Style.NORMAL, n, False), ("oto", Style.ITALIC, a, True)],
        250,
        x_start=100,
        para_start=ParaStart.FORCED_OFF,
    )
    page = Page(number=1, pdf_index=0, width=1000, height=1400, lines=[l1, l2], status=PageStatus.PROCESSED)
    page.assign_ids()
    project = Project(pdf_path="t.pdf", pdf_sha256="h4", metadata=Metadata(title="T"), pages=[page])

    session, stack = _session(project)

    (span,) = _spans(session, Item.PENDING_STYLE)
    assert _text(span) == "ilk satır ikinci satır"

    # Approves the 4 pending words in 1 undo step, leaving normal "veya" & auto "oto" untouched
    assert session.decide_style(span, StyleStatus.APPROVED)
    assert stack.count() == 1
    for w in l1.words[1:] + l2.words[:2]:
        assert w.style_status is StyleStatus.APPROVED
    assert l2.words[2].style is Style.NORMAL and l2.words[2].style_status is StyleStatus.NONE
    assert l2.words[3].style is Style.ITALIC and l2.words[3].style_auto is True

    # Single undo reverts all 4 back to PENDING
    stack.undo()
    for w in l1.words[1:] + l2.words[:2]:
        assert w.style_status is StyleStatus.PENDING


def test_pending_and_auto_counters_match_visited_spans_across_lines_and_pages() -> None:
    """The counts must equal the exact number of distinct spans visited via F4, even when spans wrap across lines, hyphens, or pages."""
    p = StyleStatus.PENDING
    a = StyleStatus.APPROVED
    n = StyleStatus.NONE

    # Page 1: chapter title + 2-line pending span + cross-page auto span start
    p1_ch = _make_line([("1", Style.BOLD, p, False), ("BÖLÜM", Style.BOLD, p, False)], 80, x_start=400, role=LineRole.CHAPTER_TITLE, height=56)
    p1_l1 = _make_line([("Önce", Style.NORMAL, n, False), ("çok", Style.ITALIC, p, False), ("satırlı", Style.ITALIC, p, False)], 200, x_start=140, para_start=ParaStart.FORCED_ON)
    p1_l2 = _make_line([("bekleyen", Style.ITALIC, p, False), ("öbek.", Style.ITALIC, p, False), ("Düz.", Style.NORMAL, n, False)], 250, x_start=100, para_start=ParaStart.FORCED_OFF)
    p1_l3 = _make_line([("Otomatik", Style.BOLD, a, True), ("sayfa", Style.BOLD, a, True)], 1200, x_start=140, para_start=ParaStart.FORCED_ON)

    # Page 2: cross-page auto span continuation + second pending span (single word)
    p2_l1 = _make_line([("geçişli", Style.BOLD, a, True), ("öbek.", Style.BOLD, a, True), ("Tek", Style.ITALIC, p, False), ("son.", Style.NORMAL, n, False)], 180, x_start=100, para_start=ParaStart.FORCED_OFF)

    page1 = Page(number=1, pdf_index=0, width=1000, height=1400, lines=[p1_ch, p1_l1, p1_l2, p1_l3], status=PageStatus.PROCESSED)
    page2 = Page(number=2, pdf_index=1, width=1000, height=1400, lines=[p2_l1], status=PageStatus.PROCESSED)
    page1.assign_ids()
    page2.assign_ids()
    project = Project(
        pdf_path="t.pdf",
        pdf_sha256="h5",
        metadata=Metadata(title="T"),
        pages=[page1, page2],
        chapters=[Chapter(title="1 BÖLÜM", start_line_id=p1_ch.id, level=1)],
    )

    session, stack = _session(project)

    # 2 pending body spans (multiline span 1 + single word "Tek"), 1 auto span (cross-page)
    assert session.style_counts() == (2, 1)
    assert [_text(x) for x in _spans(session, Item.PENDING_STYLE)] == ["çok satırlı bekleyen öbek.", "Tek"]
    (auto,) = _spans(session, Item.AUTO_STYLE)
    assert _text(auto) == "Otomatik sayfa geçişli öbek." and {t.page_number for t in auto.tokens} == {1, 2}

    # Taking back an automatic approval decides both pages in one step
    assert session.decide_style(auto, StyleStatus.REJECTED) and session.style_counts() == (2, 0)
    assert all(w.style_status is StyleStatus.REJECTED for w in (*p1_l3.words, *p2_l1.words[:2]))
    stack.undo()
    session.refresh()
    assert session.style_counts() == (2, 1) and all(w.style_auto for w in (*p1_l3.words, *p2_l1.words[:2]))


def test_complete_sentence_fills_mixed_quote_in_one_undo_and_respects_boundaries() -> None:
    """Offered only when the enclosing quote/sentence has another pending/auto span of the
    same style with different-status words between them; the plan names the changing words;
    it is one undo step; the plain answer still approves only the current span."""
    p = StyleStatus.PENDING
    a = StyleStatus.APPROVED
    n = StyleStatus.NONE

    # Dune example: mixed pending + auto + normal words inside one quote across two lines
    l1 = _make_line(
        [
            ("“Dük’e", Style.ITALIC, a, True),
            ("‘Lordum’", Style.ITALIC, a, True),
            ("veya", Style.NORMAL, n, False),
            ("‘Efendim’", Style.ITALIC, p, False),
            ("diyebilirsin.", Style.ITALIC, p, False),
        ],
        200,
        x_start=140,
        para_start=ParaStart.FORCED_ON,
    )
    l2 = _make_line(
        [
            ("“Soyludoğan’", Style.NORMAL, n, False),
            ("demen", Style.ITALIC, p, False),
            ("de", Style.ITALIC, p, False),
            ("uygun", Style.ITALIC, a, True),
            ("olabilir…”", Style.ITALIC, a, True),
            ("dedi", Style.NORMAL, n, False),
            ("adam.", Style.NORMAL, n, False),
        ],
        250,
        x_start=100,
        para_start=ParaStart.FORCED_OFF,
    )
    # Second paragraph with a single clean pending span -> nothing to complete
    l3 = _make_line(
        [
            ("Başka", Style.NORMAL, n, False),
            ("tek", Style.ITALIC, p, False),
            ("öbek.", Style.ITALIC, p, False),
        ],
        320,
        x_start=140,
        para_start=ParaStart.FORCED_ON,
    )
    page = Page(number=1, pdf_index=0, width=1000, height=1400, lines=[l1, l2, l3], status=PageStatus.PROCESSED)
    page.assign_ids()
    project = Project(pdf_path="dune.pdf", pdf_sha256="h8", metadata=Metadata(title="Dune"), pages=[page])

    session, stack = _session(project)

    spans = _spans(session, Item.PENDING_STYLE)
    plan = session.sentence_plan(spans[0])
    assert _text(spans[0]) == "‘Efendim’ diyebilirsin." and plan.newly_styled == ["veya", "“Soyludoğan’"]
    assert _text(spans[-1]) == "tek öbek." and not session.sentence_plan(spans[-1]).changes
    assert not session.complete_sentence(spans[-1])

    # The plain answer approves ONLY the current span
    assert session.decide_style(spans[0], StyleStatus.APPROVED)
    assert all(w.style_status is StyleStatus.APPROVED for w in l1.words[3:])
    assert l1.words[2].style is l2.words[0].style is Style.NORMAL
    stack.undo()
    session.refresh()

    # The entire quote is styled & approved in 1 undo step,
    # narration ("dedi adam.") and next paragraph ("tek öbek.") untouched!
    assert session.complete_sentence(_spans(session, Item.PENDING_STYLE)[0])
    assert stack.count() == 1, "it took the place of the undone answer"

    for w in l1.words + l2.words[:5]:
        assert w.style is Style.ITALIC, f"{w.text} expected ITALIC"
        assert w.style_status is StyleStatus.APPROVED
        assert w.style_auto is False
    # Narration outside quote & next paragraph stay untouched
    for w in l2.words[5:]:
        assert w.style is Style.NORMAL and w.style_status is StyleStatus.NONE
    assert l3.words[1].style_status is StyleStatus.PENDING

    # Single Undo reverts everything back to exact original mixed state
    stack.undo()
    assert l1.words[0].style_auto is True
    assert l1.words[2].style is Style.NORMAL and l1.words[2].style_status is StyleStatus.NONE
    assert l1.words[3].style_status is StyleStatus.PENDING
    assert l2.words[0].style is Style.NORMAL and l2.words[0].style_status is StyleStatus.NONE
    assert l2.words[1].style_status is StyleStatus.PENDING
    assert l2.words[3].style_auto is True


def test_complete_sentence_style_preserves_manual_rejected_and_other_approved_styles() -> None:
    """Manually REJECTED words and manually APPROVED words of a different style must NOT
    be overwritten when completing a mixed sentence."""
    p = StyleStatus.PENDING
    a = StyleStatus.APPROVED
    r = StyleStatus.REJECTED
    n = StyleStatus.NONE

    l1 = _make_line(
        [
            ("İlk", Style.ITALIC, p, False),
            ("reddedilen", Style.ITALIC, r, False),
            ("kalın", Style.BOLD, a, False),  # manually approved different style
            ("ara", Style.NORMAL, n, False),
            ("son.", Style.ITALIC, p, False),
        ],
        200,
        x_start=140,
        para_start=ParaStart.FORCED_ON,
    )
    page = Page(number=1, pdf_index=0, width=1000, height=1400, lines=[l1], status=PageStatus.PROCESSED)
    page.assign_ids()
    project = Project(pdf_path="t.pdf", pdf_sha256="h9", metadata=Metadata(title="T"), pages=[page])

    session, stack = _session(project)
    span = _spans(session, Item.PENDING_STYLE)[0]
    assert session.sentence_plan(span).newly_styled == ["ara"] and session.complete_sentence(span)
    assert l1.words[0].style is Style.ITALIC and l1.words[0].style_status is StyleStatus.APPROVED
    assert l1.words[1].style_status is StyleStatus.REJECTED  # preserved!
    assert l1.words[2].style is Style.BOLD and l1.words[2].style_status is StyleStatus.APPROVED  # preserved!
    assert l1.words[3].style is Style.ITALIC and l1.words[3].style_status is StyleStatus.APPROVED
    assert l1.words[4].style is Style.ITALIC and l1.words[4].style_status is StyleStatus.APPROVED

    stack.undo()
    assert l1.words[3].style is Style.NORMAL and l1.words[3].style_status is StyleStatus.NONE
    assert l1.words[1].style_status is StyleStatus.REJECTED
    assert l1.words[2].style is Style.BOLD and l1.words[2].style_status is StyleStatus.APPROVED
