from __future__ import annotations

import math
import threading
from pathlib import Path

import cv2
import numpy as np
import pymupdf
import pytest

from epubarchiver import project_store
from epubarchiver.models import BBox, Chapter, Line, LineRole, Page, PageStatus, Project, Source, SourceKind, Style, StyleStatus, Word
from epubarchiver.style_detector import (
    StyleBox,
    apply_box_decision,
    collect_style_boxes,
    detect_page_styles,
    excluded_style_pages,
    scan_project_styles,
)


def _draw_word(
    canvas: np.ndarray,
    text: str,
    x: int,
    baseline_y: int,
    *,
    font_scale: float = 1.4,
    bold: bool = False,
    slant_deg: float = 0.0,
) -> BBox:
    """Draw a synthetic ASCII word on a white grayscale canvas and return its tight ink BBox."""
    font = cv2.FONT_HERSHEY_SIMPLEX
    thickness = 2 if bold else 1
    (tw, th), baseline = cv2.getTextSize(text, font, font_scale, thickness)
    pad = int(math.ceil(abs(math.tan(math.radians(slant_deg))) * (th + baseline + 16))) + 14
    patch_h = th + baseline + 28
    patch_w = tw + 2 * pad
    patch = np.full((patch_h, patch_w), 255, dtype=np.uint8)
    cv2.putText(patch, text, (pad, th + 12), font, font_scale, 0, thickness, cv2.LINE_AA)
    if bold:
        patch = cv2.erode(patch, np.ones((3, 3), np.uint8), iterations=1)
    if abs(slant_deg) > 0.1:
        # Positive slant_deg leans the top to the right (italic).
        tan_a = math.tan(math.radians(slant_deg))
        cy = patch_h / 2.0
        matrix = np.array([[1.0, -tan_a, cy * tan_a], [0.0, 1.0, 0.0]], dtype=np.float32)
        patch = cv2.warpAffine(patch, matrix, (patch_w, patch_h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=255)

    ys, xs = np.nonzero(patch < 200)
    assert ys.size > 0
    py0, py1 = int(ys.min()), int(ys.max()) + 1
    px0, px1 = int(xs.min()), int(xs.max()) + 1
    tight = patch[py0:py1, px0:px1]
    h, w = tight.shape[:2]
    top_y = max(0, baseline_y - h)
    canvas[top_y : top_y + h, x : x + w] = np.minimum(canvas[top_y : top_y + h, x : x + w], tight)
    return BBox(x, top_y, x + w, top_y + h)


def _make_synthetic_page(
    specs: list[list[tuple[str, float, bool, float]]],
    *,
    source_kind: SourceKind = SourceKind.SCANNED,
    roles: list[LineRole] | None = None,
) -> tuple[Page, np.ndarray]:
    """Build a synthetic Page + grayscale image from lines of (text, font_scale, bold, slant_deg)."""
    canvas = np.full((1200, 1600), 255, dtype=np.uint8)
    lines: list[Line] = []
    y = 120
    for idx, line_spec in enumerate(specs):
        x = 80
        words: list[Word] = []
        max_h = 0
        for text, fscale, is_bold, slant in line_spec:
            box = _draw_word(canvas, text, x, y, font_scale=fscale, bold=is_bold, slant_deg=slant)
            words.append(Word(text=text, bbox=box))
            x = box.x1 + 28
            max_h = max(max_h, box.height)
        role = roles[idx] if roles is not None else LineRole.BODY
        lines.append(Line.from_words(words, role=role))
        y += max(80, max_h + 45)
    page = Page(
        number=1,
        pdf_index=0,
        width=canvas.shape[1],
        height=canvas.shape[0],
        lines=lines,
        source_kind=source_kind,
        status=PageStatus.PROCESSED,
    )
    page.assign_ids()
    return page, canvas


def test_detects_synthetic_italic_and_groups_neighbors() -> None:
    page, img = _make_synthetic_page(
        [
            [("Normal", 1.4, False, 0.0), ("metin", 1.4, False, 0.0), ("satir", 1.4, False, 0.0), ("burada", 1.4, False, 0.0)],
            [("Duz", 1.4, False, 0.0), ("italik", 1.4, False, 15.0), ("kelime", 1.4, False, 15.0), ("sonra", 1.4, False, 0.0)],
            [("Baska", 1.4, False, 0.0), ("normal", 1.4, False, 0.0), ("satir", 1.4, False, 0.0), ("devam", 1.4, False, 0.0)],
        ]
    )
    boxes = detect_page_styles(page, img)

    assert len(boxes) == 1
    box = boxes[0]
    assert box.style is Style.ITALIC
    assert box.status is StyleStatus.PENDING
    assert box.text == "italik kelime"
    assert box.page_number == 1
    assert box.context == "Duz italik kelime sonra"
    assert box.word_ids == [page.lines[1].words[1].id, page.lines[1].words[2].id]
    assert box.bbox == page.lines[1].words[1].bbox.union(page.lines[1].words[2].bbox)
    assert box.score > 1.0

    # Normal words stay untouched
    assert page.lines[0].words[0].style is Style.NORMAL
    assert page.lines[0].words[0].style_status is StyleStatus.NONE
    assert page.lines[1].words[0].style is Style.NORMAL
    assert page.lines[1].words[3].style is Style.NORMAL


def test_detects_synthetic_bold_and_bold_italic() -> None:
    page, img = _make_synthetic_page(
        [
            [("Normal", 1.4, False, 0.0), ("satir", 1.4, False, 0.0), ("kelime", 1.4, False, 0.0), ("metin", 1.4, False, 0.0)],
            [("Normal", 1.4, False, 0.0), ("kalin", 1.4, True, 0.0), ("yazi", 1.4, True, 0.0), ("normal", 1.4, False, 0.0)],
            [("Normal", 1.4, False, 0.0), ("vurgulu", 1.4, True, 15.0), ("normal", 1.4, False, 0.0), ("bitis", 1.4, False, 0.0)],
        ]
    )
    boxes = detect_page_styles(page, img)

    assert [(b.text, b.style) for b in boxes] == [
        ("kalin yazi", Style.BOLD),
        ("vurgulu", Style.BOLD_ITALIC),
    ]
    assert all(b.status is StyleStatus.PENDING for b in boxes)


def test_digital_page_preserves_text_layer_styles() -> None:
    page, img = _make_synthetic_page(
        [
            [("Normal", 1.4, False, 0.0), ("italik", 1.4, False, 15.0), ("metin", 1.4, False, 0.0)],
        ],
        source_kind=SourceKind.DIGITAL,
    )
    # Born-digital page already has trusted APPROVED bold on word 0, nothing on word 1
    page.lines[0].words[0].style = Style.BOLD
    page.lines[0].words[0].style_status = StyleStatus.APPROVED
    page.lines[0].words[0].source = Source.TEXTLAYER

    boxes = detect_page_styles(page, img)

    assert boxes == []
    assert page.lines[0].words[0].style is Style.BOLD
    assert page.lines[0].words[0].style_status is StyleStatus.APPROVED
    assert page.lines[0].words[1].style is Style.NORMAL
    assert page.lines[0].words[1].style_status is StyleStatus.NONE


def test_mixed_page_runs_image_detection() -> None:
    page, img = _make_synthetic_page(
        [
            [("Normal", 1.4, False, 0.0), ("metin", 1.4, False, 0.0), ("satir", 1.4, False, 0.0)],
            [("Normal", 1.4, False, 0.0), ("egik", 1.4, False, 15.0), ("bitis", 1.4, False, 0.0)],
        ],
        source_kind=SourceKind.MIXED,
    )
    boxes = detect_page_styles(page, img)

    assert len(boxes) == 1
    assert boxes[0].text == "egik"
    assert boxes[0].style is Style.ITALIC
    assert boxes[0].status is StyleStatus.PENDING


def test_overwrite_decided_respects_approved_and_rejected() -> None:
    page, img = _make_synthetic_page(
        [
            [("Normal", 1.4, False, 0.0), ("metin", 1.4, False, 0.0), ("satir", 1.4, False, 0.0)],
            [("Normal", 1.4, False, 0.0), ("italik", 1.4, False, 15.0), ("kalin", 1.4, True, 0.0)],
        ]
    )
    w_italic = page.lines[1].words[1]
    w_bold = page.lines[1].words[2]
    w_italic.style = Style.ITALIC
    w_italic.style_status = StyleStatus.REJECTED
    w_bold.style = Style.BOLD
    w_bold.style_status = StyleStatus.APPROVED

    # Default overwrite_decided=False leaves both decided words untouched
    boxes = detect_page_styles(page, img, overwrite_decided=False)
    assert boxes == []
    assert w_italic.style_status is StyleStatus.REJECTED
    assert w_bold.style_status is StyleStatus.APPROVED

    # overwrite_decided=True resets them back to PENDING
    boxes_forced = detect_page_styles(page, img, overwrite_decided=True)
    assert [(b.text, b.style, b.status) for b in boxes_forced] == [
        ("italik", Style.ITALIC, StyleStatus.PENDING),
        ("kalin", Style.BOLD, StyleStatus.PENDING),
    ]


def test_apply_box_decision_and_collect_style_boxes() -> None:
    page, img = _make_synthetic_page(
        [
            [("Normal", 1.4, False, 0.0), ("metin", 1.4, False, 0.0), ("satir", 1.4, False, 0.0)],
            [("Ilk", 1.4, False, 15.0), ("grup", 1.4, False, 15.0), ("duz", 1.4, False, 0.0), ("ikinci", 1.4, True, 0.0)],
        ]
    )
    detect_page_styles(page, img)
    project = Project(pdf_path="dummy.pdf", pdf_sha256="abc", pages=[page])

    pending = collect_style_boxes(project, statuses=(StyleStatus.PENDING,))
    assert len(pending) == 2
    assert pending[0].text == "Ilk grup"
    assert pending[1].text == "ikinci"

    updated_approve = apply_box_decision(project, pending[0], StyleStatus.APPROVED)
    assert updated_approve == 2
    assert pending[0].status is StyleStatus.APPROVED
    assert page.lines[1].words[0].style_status is StyleStatus.APPROVED
    assert page.lines[1].words[1].style_status is StyleStatus.APPROVED

    updated_reject = apply_box_decision(project, pending[1], StyleStatus.REJECTED)
    assert updated_reject == 1
    assert page.lines[1].words[3].style_status is StyleStatus.REJECTED

    assert collect_style_boxes(project, statuses=(StyleStatus.PENDING,)) == []
    assert len(collect_style_boxes(project, statuses=(StyleStatus.APPROVED,))) == 1
    assert len(collect_style_boxes(project, statuses=(StyleStatus.REJECTED,))) == 1

    # Missing page returns 0 safely
    missing_box = StyleBox(page_number=99, word_ids=["p0099-l001-w001"], text="x", context="x", style=Style.ITALIC, bbox=BBox(0, 0, 1, 1))
    assert apply_box_decision(project, missing_box, StyleStatus.APPROVED) == 0


def test_margin_ornament_and_dropcap_roles_excluded_from_style_boxes() -> None:
    page, img = _make_synthetic_page(
        [
            [("USTBILGI", 1.1, True, 0.0), ("42", 1.1, True, 0.0)],
            [("Normal", 1.4, False, 0.0), ("metin", 1.4, False, 0.0), ("satir", 1.4, False, 0.0)],
            [("SUS", 1.4, True, 0.0)],
            [("D", 2.0, True, 0.0)],
            [("Vurgulu", 1.4, False, 15.0), ("normal", 1.4, False, 0.0), ("bitis", 1.4, False, 0.0)],
        ],
        roles=[LineRole.HEADER, LineRole.BODY, LineRole.ORNAMENT, LineRole.DROPCAP, LineRole.BODY],
    )
    boxes = detect_page_styles(page, img)

    assert [(b.text, b.style) for b in boxes] == [("Vurgulu", Style.ITALIC)]
    # Ornament and dropcap were never styled
    assert page.lines[2].words[0].style is Style.NORMAL
    assert page.lines[3].words[0].style is Style.NORMAL


def test_scan_project_styles_with_pdf_progress_and_cancel(tmp_path: Path) -> None:
    page1, img1 = _make_synthetic_page(
        [
            [("Normal", 1.4, False, 0.0), ("metin", 1.4, False, 0.0), ("satir", 1.4, False, 0.0)],
            [("Normal", 1.4, False, 0.0), ("italik", 1.4, False, 15.0), ("son", 1.4, False, 0.0)],
        ]
    )
    # Embed synthetic 300-DPI image into a real 2-page PDF
    pdf_path = tmp_path / "ornek_kitap.pdf"
    ok, encoded = cv2.imencode(".png", img1)
    assert ok
    png_bytes = encoded.tobytes()
    h, w = img1.shape[:2]
    pt_w, pt_h = w * 72.0 / 300.0, h * 72.0 / 300.0
    doc = pymupdf.open()
    for _ in range(2):
        p = doc.new_page(width=pt_w, height=pt_h)
        p.insert_image(p.rect, stream=png_bytes)
    doc.save(pdf_path)
    doc.close()

    page2 = Page(
        number=2,
        pdf_index=1,
        width=w,
        height=h,
        lines=[Line.from_words([Word(w_.text, w_.bbox) for w_ in ln.words]) for ln in page1.lines],
        source_kind=SourceKind.SCANNED,
        status=PageStatus.PROCESSED,
    )
    page2.assign_ids()

    project = Project(pdf_path=str(pdf_path), pdf_sha256="", pages=[page1, page2])
    seen_progress: list[tuple[int, int, int]] = []
    boxes = scan_project_styles(project, progress=lambda d, t, n: seen_progress.append((d, t, n)), auto_approve=False)

    assert seen_progress == [(1, 2, 1), (2, 2, 2)]
    assert len(boxes) == 2
    assert {b.page_number for b in boxes} == {1, 2}
    assert all(b.text == "italik" and b.style is Style.ITALIC and b.score > 1.0 for b in boxes)

    # Cancel before page 1 runs -> stops cleanly
    cancel = threading.Event()
    cancel.set()
    page1.lines[1].words[1].style = Style.NORMAL
    page1.lines[1].words[1].style_status = StyleStatus.NONE
    page2.lines[1].words[1].style = Style.NORMAL
    page2.lines[1].words[1].style_status = StyleStatus.NONE
    cancelled_boxes = scan_project_styles(project, cancel=cancel)
    assert cancelled_boxes == []


def test_boundary_empty_and_rgb_pages() -> None:
    empty_page = Page(number=1, pdf_index=0, width=100, height=100, lines=[], status=PageStatus.PROCESSED)
    blank = np.full((100, 100), 255, dtype=np.uint8)
    assert detect_page_styles(empty_page, blank) == []
    assert detect_page_styles(empty_page, np.empty((0, 0), dtype=np.uint8)) == []

    # Page with lines but blank image -> no crash, no styles
    word_page = Page(
        number=1,
        pdf_index=0,
        width=200,
        height=100,
        lines=[Line.from_words([Word("İSTANBUL", BBox(10, 10, 90, 40)), Word("ışık", BBox(100, 10, 160, 40))])],
        status=PageStatus.PROCESSED,
    )
    word_page.assign_ids()
    assert detect_page_styles(word_page, blank) == []

    # 3-channel RGB image works seamlessly
    page, gray = _make_synthetic_page(
        [
            [("Normal", 1.4, False, 0.0), ("metin", 1.4, False, 0.0), ("satir", 1.4, False, 0.0)],
            [("Normal", 1.4, False, 0.0), ("kalin", 1.4, True, 0.0), ("son", 1.4, False, 0.0)],
        ]
    )
    rgb = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)
    boxes = detect_page_styles(page, rgb)
    assert len(boxes) == 1
    assert boxes[0].text == "kalin"
    assert boxes[0].style is Style.BOLD

    # Digital-only project skips PDF opening entirely
    digital_page = Page(
        number=1,
        pdf_index=0,
        width=200,
        height=100,
        lines=[Line.from_words([Word("Test", BBox(10, 10, 60, 40), style=Style.ITALIC, style_status=StyleStatus.APPROVED)])],
        source_kind=SourceKind.DIGITAL,
        status=PageStatus.PROCESSED,
    )
    digital_page.assign_ids()
    digital_proj = Project(pdf_path="nonexistent_file.pdf", pdf_sha256="", pages=[digital_page])
    assert scan_project_styles(digital_proj) == []


def test_real_times_fonts_rendered_via_pymupdf() -> None:
    """Verify italic, bold, bold-italic and large non-bold title on real serif typography."""
    doc = pymupdf.open()
    pdf_page = doc.new_page(width=595, height=842)
    dpi = 300
    scale = dpi / 72.0

    # Large non-bold chapter title + normal body + italic phrase + bold phrase
    entries: list[list[tuple[str, str, float]]] = [
        [("DARROW", "tiro", 26.0)],
        [("Normal", "tiro", 12.0), ("roman", "tiro", 12.0), ("metin", "tiro", 12.0), ("satiri", "tiro", 12.0), ("burada", "tiro", 12.0)],
        [("Diger", "tiro", 12.0), ("bir", "tiro", 12.0), ("normal", "tiro", 12.0), ("cumle", "tiro", 12.0), ("devam", "tiro", 12.0)],
        [("Bazen", "tiro", 12.0), ("vurgulu", "tiit", 12.0), ("italik", "tiit", 12.0), ("kelime", "tiro", 12.0), ("gelir", "tiro", 12.0)],
        [("Burada", "tiro", 12.0), ("kalin", "tibo", 12.0), ("duyuru", "tibo", 12.0), ("olabilir", "tiro", 12.0), ("son", "tiro", 12.0)],
    ]

    lines: list[Line] = []
    y = 90.0
    for idx, row in enumerate(entries):
        x = 72.0
        words: list[Word] = []
        for text, fontname, size in row:
            pdf_page.insert_text((x, y), text, fontname=fontname, fontsize=size, color=(0, 0, 0))
            tw = pymupdf.get_text_length(text, fontname=fontname, fontsize=size)
            box = BBox(
                round((x - 1) * scale),
                round((y - size * 0.9) * scale),
                round((x + tw + 1) * scale),
                round((y + size * 0.3) * scale),
            )
            words.append(Word(text=text, bbox=box))
            x += tw + size * 0.45
        role = LineRole.CHAPTER_TITLE if idx == 0 else LineRole.BODY
        lines.append(Line.from_words(words, role=role))
        y += 38.0 if idx == 0 else 22.0

    pix = pdf_page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY, alpha=False)
    image = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.stride)[:, : pix.width].copy()
    doc.close()

    page = Page(number=1, pdf_index=0, width=image.shape[1], height=image.shape[0], lines=lines, source_kind=SourceKind.SCANNED, status=PageStatus.PROCESSED)
    page.assign_ids()

    boxes = detect_page_styles(page, image)
    assert [(b.text, b.style) for b in boxes] == [
        ("vurgulu italik", Style.ITALIC),
        ("kalin duyuru", Style.BOLD),
    ]
    # Large non-bold title must NOT be flagged bold
    assert page.lines[0].words[0].style is Style.NORMAL


def test_style_score_persists_through_collect_and_project_store() -> None:
    page, img = _make_synthetic_page(
        [
            [("Normal", 1.4, False, 0.0), ("metin", 1.4, False, 0.0), ("satir", 1.4, False, 0.0)],
            [("Normal", 1.4, False, 0.0), ("italik", 1.4, False, 15.0), ("bitis", 1.4, False, 0.0)],
        ]
    )
    detect_page_styles(page, img, auto_approve=False)
    word = page.lines[1].words[1]
    assert word.style_score > 1.0

    project = Project(pdf_path="dummy.pdf", pdf_sha256="abc", pages=[page])
    boxes = collect_style_boxes(project, statuses=(StyleStatus.PENDING,))
    assert len(boxes) == 1
    assert boxes[0].score == pytest.approx(word.style_score, rel=1e-3)

    # Round-trip through project_store serialization preserves style_score and style_auto
    word.style_auto = True
    word.style_status = StyleStatus.APPROVED
    raw = project_store.project_to_dict(project)
    loaded = project_store.project_from_dict(raw)
    loaded_word = loaded.pages[0].lines[1].words[1]
    assert loaded_word.style_score == pytest.approx(word.style_score, rel=1e-3)
    assert loaded_word.style_auto is True
    auto_boxes = collect_style_boxes(loaded, statuses=(StyleStatus.APPROVED,), auto_only=True)
    assert len(auto_boxes) == 1
    assert auto_boxes[0].score == pytest.approx(word.style_score, rel=1e-3)


def test_cover_back_cover_and_front_matter_excluded() -> None:
    pages: list[Page] = []
    for idx in range(5):
        ln = Line.from_words(
            [Word(f"Kelime{idx}", BBox(10, 10, 80, 40), style=Style.ITALIC, style_status=StyleStatus.PENDING)]
        )
        pg = Page(number=idx + 1, pdf_index=idx, width=200, height=300, lines=[ln], status=PageStatus.PROCESSED)
        pg.assign_ids()
        pages.append(pg)

    # Even with no chapters, cover (pdf_index 0 -> page 1) and back cover (pdf_index 4 -> page 5) are excluded
    proj_no_ch = Project(pdf_path="dummy.pdf", pdf_sha256="abc", pages=pages, chapters=[])
    assert excluded_style_pages(proj_no_ch) == {1, 5}
    assert [b.page_number for b in collect_style_boxes(proj_no_ch)] == [2, 3, 4]

    # With chapters starting at page 3 and include_front_matter=False, page 2 is also excluded
    ch = Chapter(title="1 — BAŞLANGIÇ", start_line_id=pages[2].lines[0].id, level=1)
    proj_ch = Project(pdf_path="dummy.pdf", pdf_sha256="abc", pages=pages, chapters=[ch])
    proj_ch.settings.include_front_matter = False
    assert excluded_style_pages(proj_ch) == {1, 2, 5}
    assert [b.page_number for b in collect_style_boxes(proj_ch)] == [3, 4]

    # With include_front_matter=True, page 2 returns, but cover (1) and back cover (5) remain excluded
    proj_ch.settings.include_front_matter = True
    assert excluded_style_pages(proj_ch) == {1, 5}
    assert [b.page_number for b in collect_style_boxes(proj_ch)] == [2, 3, 4]


def test_ocr_gibberish_and_single_char_suppressed_and_hyphen_joint() -> None:
    page, img = _make_synthetic_page(
        [
            [("Normal", 1.4, False, 0.0), ("metin", 1.4, False, 0.0), ("satir", 1.4, False, 0.0), ("devam", 1.4, False, 0.0)],
            [("Normal", 1.4, False, 0.0), ("bDb0oO", 1.4, True, 0.0), ("r", 1.4, True, 0.0), ("Az-", 1.4, True, 0.0)],
            [("sonra", 1.4, False, 0.0), ("normal", 1.4, False, 0.0), ("kalin", 1.4, False, 0.0), ("metin", 1.4, False, 0.0)],
            [("Duz", 1.4, False, 0.0), ("italik", 1.4, False, 15.0), ("O", 1.4, False, 15.0), ("kelime", 1.4, False, 15.0)],
        ]
    )
    boxes = detect_page_styles(page, img, auto_approve=False)

    # bDb0oO (gibberish), r (standalone 1-char), Az- (hyphen fragment with normal continuation) are all suppressed;
    # "O" between two italic words is kept as part of the italic phrase.
    assert [(b.text, b.style) for b in boxes] == [("italik O kelime", Style.ITALIC)]


def test_auto_approve_high_conf_and_chapter_title() -> None:
    page, img = _make_synthetic_page(
        [
            [("BOLUM", 1.6, True, 0.0), ("3", 1.6, True, 0.0)],
            [("Normal", 1.4, False, 0.0), ("metin", 1.4, False, 0.0), ("satir", 1.4, False, 0.0), ("devam", 1.4, False, 0.0)],
            [("Duz", 1.4, False, 0.0), ("italik", 1.4, False, 15.0), ("kelime", 1.4, False, 15.0), ("sonra", 1.4, False, 0.0)],
        ],
        roles=[LineRole.CHAPTER_TITLE, LineRole.BODY, LineRole.BODY],
    )
    pending = detect_page_styles(page, img, auto_approve=True)
    # Chapter title bold is auto-approved
    assert all(w.style_status is StyleStatus.APPROVED and w.style_auto for w in page.lines[0].words)
    # High-confidence synthetic 15° italic is also auto-approved
    assert all(w.style_status is StyleStatus.APPROVED and w.style_auto for w in page.lines[2].words[1:3])
    assert pending == []

    # Manual rejection clears style_auto
    project = Project(pdf_path="dummy.pdf", pdf_sha256="abc", pages=[page])
    auto_boxes = collect_style_boxes(project, statuses=(StyleStatus.APPROVED,), auto_only=True)
    assert len(auto_boxes) == 2
    apply_box_decision(project, auto_boxes[1], StyleStatus.REJECTED)
    assert all(w.style_status is StyleStatus.REJECTED and not w.style_auto for w in page.lines[2].words[1:3])
