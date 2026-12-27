from __future__ import annotations

import zipfile
from pathlib import Path

import numpy as np
import pymupdf
import pytest

from epubarchiver.epub_builder import build_epub
from epubarchiver.models import (
    BBox,
    Line,
    LineRole,
    Metadata,
    Page,
    PageStatus,
    ParaStart,
    Project,
    Source,
    SourceKind,
    Style,
    StyleStatus,
    Word,
)
from epubarchiver.style_detector import apply_box_decision, detect_page_styles
from epubarchiver.text_flow import build_document
from epubarchiver.text_layer import span_style
from epubarchiver.turkish import WordList
from epubarchiver.undo_commands import UndoStack


def _wordlist() -> WordList:
    return WordList(
        {
            "normal": 5000,
            "metin": 4000,
            "satır": 3000,
            "kelime": 6000,
            "burada": 8000,
            "italik": 2000,
            "kalın": 2000,
            "vurgulu": 1500,
            "sonra": 9000,
            "bu": 90000,
            "ama": 80000,
            "bir": 600000,
            "ve": 250000,
            "gün": 30000,
        }
    )


def _render_truetype_page(family: str, specs: list[list[tuple[str, bool, bool]]]) -> tuple[Page, np.ndarray]:
    """Render a synthetic scanned page using PyMuPDF built-in serif/sans fonts
    (independent of Qt QPA platform) at 300 DPI."""
    font_map = {
        "Times": {(False, False): "tiro", (False, True): "tiit", (True, False): "tibo", (True, True): "tibi"},
        "Helvetica": {(False, False): "helv", (False, True): "heit", (True, False): "hebo", (True, True): "hebi"},
    }[family]
    doc = pymupdf.open()
    pdf_page = doc.new_page(width=450, height=220)
    scale = 300.0 / 72.0
    fontsize = 14.0
    lines: list[Line] = []
    y = 45.0
    for row in specs:
        x = 30.0
        words: list[Word] = []
        for txt, is_bold, is_italic in row:
            fname = font_map[(is_bold, is_italic)]
            pdf_page.insert_text((x, y), txt, fontname=fname, fontsize=fontsize, color=(0, 0, 0))
            adv = pymupdf.get_text_length(txt, fontname=fname, fontsize=fontsize)
            # Tight approximate box in 300 DPI pixel coordinates (refined from rendered ink below)
            x0 = max(0, int((x - 1) * scale))
            x1 = int((x + adv + 2) * scale)
            y0 = max(0, int((y - fontsize * 0.9) * scale))
            y1 = int((y + fontsize * 0.35) * scale)
            words.append(Word(text=txt, bbox=BBox(x0, y0, x1, y1)))
            x += adv + 9.0
        lines.append(Line.from_words(words))
        y += 32.0
    pix = pdf_page.get_pixmap(dpi=300, colorspace=pymupdf.csGRAY)
    arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape((pix.height, pix.width)).copy()
    doc.close()
    # Tighten word bboxes to actual ink so line heights match real OCR word boxes
    for line in lines:
        for w in line.words:
            crop = arr[w.bbox.y0 : w.bbox.y1, w.bbox.x0 : w.bbox.x1]
            ys, xs = np.nonzero(crop < 200)
            if ys.size > 0:
                w.bbox = BBox(
                    w.bbox.x0 + int(xs.min()),
                    w.bbox.y0 + int(ys.min()),
                    w.bbox.x0 + int(xs.max()) + 1,
                    w.bbox.y0 + int(ys.max()) + 1,
                )
        line.refresh_bbox()
    page = Page(
        number=1,
        pdf_index=0,
        width=arr.shape[1],
        height=arr.shape[0],
        lines=lines,
        source_kind=SourceKind.SCANNED,
        status=PageStatus.PROCESSED,
    )
    page.assign_ids()
    return page, arr


# ---------------------------------------------------------------------------
# 2) KALIN-İTALİK (tespit -> onay -> EPUB + düzenleyici Ctrl+I / Ctrl+B)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("family", ["Times", "Helvetica"])
def test_bold_italic_detected_approved_and_exported_to_epub(family: str, tmp_path: Path) -> None:
    page, arr = _render_truetype_page(
        family,
        [
            [("Normal", False, False), ("metin", False, False), ("satir", False, False), ("kelime", False, False), ("burada", False, False)],
            [("Normal", False, False), ("italik", False, True), ("kelime", False, True), ("sonra", False, False)],
            [("Normal", False, False), ("kalin", True, False), ("kelime", True, False), ("sonra", False, False)],
            [("Normal", False, False), ("kalinitalik", True, True), ("vurgulu", True, True), ("sonra", False, False)],
        ],
    )
    boxes = detect_page_styles(page, arr)
    by_text = {b.text: b for b in boxes}

    assert "italik kelime" in by_text and by_text["italik kelime"].style is Style.ITALIC
    assert "kalin kelime" in by_text and by_text["kalin kelime"].style is Style.BOLD
    assert "kalinitalik vurgulu" in by_text and by_text["kalinitalik vurgulu"].style is Style.BOLD_ITALIC

    project = Project(
        pdf_path="test.pdf",
        pdf_sha256="bi_hash",
        metadata=Metadata(title="Test", author="Yazar"),
        pages=[page],
    )
    for box in boxes:
        apply_box_decision(project, box, StyleStatus.APPROVED)

    doc = build_document(project, _wordlist())
    out_epub = tmp_path / f"bi_{family.replace(' ', '_')}.epub"
    build_epub(doc, project.metadata, out_epub)
    with zipfile.ZipFile(out_epub) as zf:
        xhtml_files = [n for n in zf.namelist() if n.endswith(".xhtml")]
        combined = "\n".join(zf.read(n).decode("utf-8") for n in xhtml_files)
    assert "<b><i>kalinitalik vurgulu</i></b>" in combined


def test_text_layer_span_style_handles_bold_italic_abbreviations() -> None:
    assert span_style(0, "Garamond-BoldItalic") is Style.BOLD_ITALIC
    assert span_style(0, "MinionPro-BoldIt") is Style.BOLD_ITALIC
    assert span_style(0, "Times-BdIt") is Style.BOLD_ITALIC
    assert span_style(0, "Georgia-SemiboldItalic") is Style.BOLD_ITALIC


# ---------------------------------------------------------------------------
# 5) ŞÜPHELİ KELİME FİLTRESİ (karakter adları, sözlük, cümle ortası 3+ özel ad)
# ---------------------------------------------------------------------------


def test_suspicious_filter_excludes_character_names_terms_and_mid_sentence_proper_nouns() -> None:
    from epubarchiver.names import build_safe_word_filter
    from epubarchiver.ocr.postprocess import TermEntry, TermSet

    def _mk_line(words_spec: list[tuple[str, float]], y: int) -> Line:
        ws = []
        x = 100
        for txt, conf in words_spec:
            ws.append(Word(text=txt, bbox=BBox(x, y, x + 80, y + 36), conf=conf, source=Source.OCR))
            x += 95
        return Line.from_words(ws, height=36, role=LineRole.BODY)

    # Page 1: Dramatis Personae with low-conf ALL-CAPS names (HOLIDAY, AQUARII, MICKEY)
    p1 = Page(
        number=1,
        pdf_index=0,
        width=1200,
        height=1600,
        lines=[
            _mk_line([("HOLIDAY", 42.0), ("ti", 90.0), ("Nakamura", 90.0)], 100),
            _mk_line([("AQUARII", 38.0), ("—", 95.0), ("Altın", 92.0)], 160),
            _mk_line([("MICKEY", 45.0), ("—", 95.0), ("Oymacı", 92.0)], 220),
        ],
        status=PageStatus.PROCESSED,
    )
    # Page 2: Body text where "Holiday", "Aquarii", "Mickey" appear mid-sentence 3+ times,
    # while "Bu" and "Ama" only appear at sentence starts (must STILL be suspicious if low-conf),
    # and "Xyzzyq" is a genuine low-conf typo (must remain suspicious).
    p2 = Page(
        number=2,
        pdf_index=1,
        width=1200,
        height=1600,
        lines=[
            _mk_line([("Bu", 40.0), ("gün", 95.0), ("Aquarii", 92.0), ("geldi.", 95.0)], 100),
            _mk_line([("Bu", 95.0), ("kez", 95.0), ("Aquarii’nin", 45.0), ("sesi", 95.0), ("duyuldu.", 95.0)], 160),
            _mk_line([("Bu", 95.0), ("sırada", 95.0), ("Aquarii", 94.0), ("ve", 95.0), ("Mickey", 93.0), ("girdi.", 95.0)], 220),
            _mk_line([("Ama", 44.0), ("sonra", 95.0), ("Mickey’ye", 48.0), ("baktı.", 95.0)], 280),
            _mk_line([("Ama", 95.0), ("bir", 95.0), ("an", 95.0), ("Mickey", 91.0), ("durdu.", 95.0)], 340),
            _mk_line([("Ama", 95.0), ("orada", 95.0), ("Roque’a", 46.0), ("ve", 95.0), ("Xyzzyq", 42.0), ("vardı.", 95.0)], 400),
        ],
        status=PageStatus.PROCESSED,
    )
    for p in (p1, p2):
        p.assign_ids()

    project = Project(
        pdf_path="test.pdf",
        pdf_sha256="susp_hash",
        metadata=Metadata(title="Test"),
        pages=[p1, p2],
        character_names=["Holiday ti Nakamura"],
        book_terms=[{"dogru": "Sevro", "yanlis": []}],
    )
    general_terms = TermSet(entries=[TermEntry(right="Roque", wrongs=["Rogue"])])
    safe_filter = build_safe_word_filter(project, general_terms)

    # Character name (ALL-CAPS + inflected) -> NOT suspicious
    assert not safe_filter.is_suspicious(p1.lines[0].words[0], 70.0)  # HOLIDAY
    assert safe_filter.is_known("Holiday’in")
    # Mid-sentence 3+ proper nouns (ALL-CAPS + inflected) -> NOT suspicious
    assert not safe_filter.is_suspicious(p1.lines[1].words[0], 70.0)  # AQUARII
    assert not safe_filter.is_suspicious(p2.lines[1].words[2], 70.0)  # Aquarii’nin
    assert not safe_filter.is_suspicious(p1.lines[2].words[0], 70.0)  # MICKEY
    assert not safe_filter.is_suspicious(p2.lines[3].words[2], 70.0)  # Mickey’ye
    # General & book terms -> NOT suspicious
    assert not safe_filter.is_suspicious(p2.lines[5].words[2], 70.0)  # Roque’a
    assert safe_filter.is_known("Sevro’nun")
    # Sentence-start words ("Bu", "Ama") appear 3x at sentence start only -> MUST stay suspicious!
    assert safe_filter.is_suspicious(p2.lines[0].words[0], 70.0)  # Bu (conf=40)
    assert safe_filter.is_suspicious(p2.lines[3].words[0], 70.0)  # Ama (conf=44)
    # Real OCR error -> MUST stay suspicious!
    assert safe_filter.is_suspicious(p2.lines[5].words[4], 70.0)  # Xyzzyq (conf=42)


# ---------------------------------------------------------------------------
# 3) GERİ/İLERİ AL GÖRÜNÜR OLSUN + STİL ONAY/RED UNDO
# ---------------------------------------------------------------------------


def test_style_decision_command_undo_and_redo() -> None:
    from epubarchiver.undo_commands import StyleChange, StyleDecisionCommand

    w1 = Word(text="italik", bbox=BBox(100, 100, 180, 136), style=Style.ITALIC, style_status=StyleStatus.PENDING)
    w2 = Word(text="kalin", bbox=BBox(190, 100, 270, 136), style=Style.BOLD, style_status=StyleStatus.PENDING)
    line = Line.from_words([w1, w2], height=36)
    page = Page(number=1, pdf_index=0, width=1000, height=1400, lines=[line], status=PageStatus.PROCESSED)
    page.assign_ids()
    project = Project(pdf_path="t.pdf", pdf_sha256="h", pages=[page])

    touched: list[set[int]] = []
    stack = UndoStack()
    cmd = StyleDecisionCommand(
        project,
        [
            StyleChange(1, w1.id, Style.ITALIC, StyleStatus.PENDING, Style.ITALIC, StyleStatus.APPROVED),
            StyleChange(1, w2.id, Style.BOLD, StyleStatus.PENDING, Style.BOLD, StyleStatus.REJECTED),
        ],
        description="Stil kararı",
        on_change=lambda pages: touched.append(set(pages)),
    )
    stack.push(cmd)
    assert w1.style_status is StyleStatus.APPROVED
    assert w2.style_status is StyleStatus.REJECTED
    assert touched[-1] == {1}

    stack.undo()
    assert w1.style_status is StyleStatus.PENDING
    assert w2.style_status is StyleStatus.PENDING

    stack.redo()
    assert w1.style_status is StyleStatus.APPROVED
    assert w2.style_status is StyleStatus.REJECTED


# ---------------------------------------------------------------------------
# 1) STİL ONAYI METİN DÜZENLEYİCİDE (Ctrl+Enter / Ctrl+Del / F4, düz Enter böler)
# ---------------------------------------------------------------------------


def _make_pending_style_project() -> Project:
    w1 = Word(text="Normal", bbox=BBox(100, 100, 180, 136), conf=95.0, source=Source.OCR)
    w2 = Word(
        text="italik",
        bbox=BBox(190, 100, 260, 136),
        conf=95.0,
        style=Style.ITALIC,
        style_status=StyleStatus.PENDING,
        source=Source.OCR,
    )
    w3 = Word(
        text="öbek",
        bbox=BBox(270, 100, 330, 136),
        conf=95.0,
        style=Style.ITALIC,
        style_status=StyleStatus.PENDING,
        source=Source.OCR,
    )
    w4 = Word(text="sonra", bbox=BBox(340, 100, 410, 136), conf=95.0, source=Source.OCR)
    w5 = Word(
        text="vurgulu",
        bbox=BBox(420, 100, 510, 136),
        conf=95.0,
        style=Style.BOLD_ITALIC,
        style_status=StyleStatus.PENDING,
        source=Source.OCR,
    )
    line = Line.from_words([w1, w2, w3, w4, w5], height=36, role=LineRole.BODY, para_start=ParaStart.FORCED_ON)
    page = Page(number=1, pdf_index=0, width=1000, height=1400, lines=[line], status=PageStatus.PROCESSED)
    page.assign_ids()
    return Project(pdf_path="t.pdf", pdf_sha256="h", metadata=Metadata(title="T"), pages=[page])


# ---------------------------------------------------------------------------
# 4) PDF ÖNİZLEMESİ ETKİLEŞİMLİ (zoom korunumu, dirençli sayfa geçişi, tıkla->imleç)
# ---------------------------------------------------------------------------
