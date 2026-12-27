from __future__ import annotations

import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from pathlib import Path


from epubarchiver import epub_builder, text_flow
from epubarchiver.models import (
    BBox,
    LineRole,
    Metadata,
    PageStatus,
    Project,
    Style,
    StyleStatus,
)
from epubarchiver.style_detector import apply_box_decision, collect_style_boxes
from epubarchiver.turkish import WordList
from epubarchiver.jobs import StyleScanWorker
from conftest import make_page


@dataclass
class FakeStyleBox:
    page_number: int
    word_ids: list[str]
    text: str
    context: str
    style: Style
    bbox: BBox
    status: StyleStatus = StyleStatus.PENDING
    score: float = 0.9


def _sample_project_and_boxes() -> tuple[Project, list[FakeStyleBox]]:
    p1 = make_page(
        [
            "BÖLÜM 1",
            "O gün fısıldayan gölge sessizce geçti.",
            "Kalın sesli komutan dur diye bağırdı.",
        ],
        number=1,
    )
    p1.status = PageStatus.PROCESSED
    p1.lines[0].role = LineRole.CHAPTER_TITLE

    p2 = make_page(
        [
            "Son satırda vurgu ve bekleyen söz vardı.",
        ],
        number=2,
    )
    p2.status = PageStatus.PROCESSED

    w_italic_1 = p1.lines[1].words[2]  # fısıldayan
    w_italic_2 = p1.lines[1].words[3]  # gölge
    for w in (w_italic_1, w_italic_2):
        w.style = Style.ITALIC
        w.style_status = StyleStatus.PENDING

    w_bold = p1.lines[2].words[3]  # dur
    w_bold.style = Style.BOLD
    w_bold.style_status = StyleStatus.PENDING

    w_bi = p2.lines[0].words[2]  # vurgu
    w_bi.style = Style.BOLD_ITALIC
    w_bi.style_status = StyleStatus.PENDING

    w_pending = p2.lines[0].words[4]  # bekleyen
    w_pending.style = Style.ITALIC
    w_pending.style_status = StyleStatus.PENDING

    project = Project(
        pdf_path="kitap.pdf",
        pdf_sha256="",
        metadata=Metadata(title="Stil Testi", author="Yazar"),
        pages=[p1, p2],
    )
    boxes = [
        FakeStyleBox(
            page_number=1,
            word_ids=[w_italic_1.id, w_italic_2.id],
            text="fısıldayan gölge",
            context=p1.lines[1].plain_text(),
            style=Style.ITALIC,
            bbox=w_italic_1.bbox.union(w_italic_2.bbox),
        ),
        FakeStyleBox(
            page_number=1,
            word_ids=[w_bold.id],
            text="dur",
            context=p1.lines[2].plain_text(),
            style=Style.BOLD,
            bbox=w_bold.bbox,
        ),
        FakeStyleBox(
            page_number=2,
            word_ids=[w_bi.id],
            text="vurgu",
            context=p2.lines[0].plain_text(),
            style=Style.BOLD_ITALIC,
            bbox=w_bi.bbox,
        ),
        FakeStyleBox(
            page_number=2,
            word_ids=[w_pending.id],
            text="bekleyen",
            context=p2.lines[0].plain_text(),
            style=Style.ITALIC,
            bbox=w_pending.bbox,
        ),
    ]
    return project, boxes


def test_collect_style_boxes_groups_adjacent_words() -> None:
    project, boxes = _sample_project_and_boxes()
    collected = collect_style_boxes(project)
    assert len(collected) == 4
    assert collected[0].word_ids == boxes[0].word_ids
    assert collected[0].text == "fısıldayan gölge"
    assert collected[0].style is Style.ITALIC
    assert collected[1].style is Style.BOLD
    assert collected[2].style is Style.BOLD_ITALIC


def test_end_to_end_epub_xhtml_only_approved_styles_emitted(tmp_path: Path, small_wordlist: WordList) -> None:
    project, boxes = _sample_project_and_boxes()
    # Add one more bold word on page 2 to explicitly test REJECTED bold as well
    p2 = project.page_by_number(2)
    assert p2 is not None
    w_rejected_bold = p2.lines[0].words[0]  # Son
    w_rejected_bold.style = Style.BOLD
    w_rejected_bold.style_status = StyleStatus.PENDING
    boxes.append(
        FakeStyleBox(
            page_number=2,
            word_ids=[w_rejected_bold.id],
            text=w_rejected_bold.text,
            context=p2.lines[0].plain_text(),
            style=Style.BOLD,
            bbox=w_rejected_bold.bbox,
        )
    )

    approved, rejected = StyleStatus.APPROVED, StyleStatus.REJECTED
    for box, status in zip(boxes, (approved, approved, approved, None, rejected), strict=True):
        if status is not None:  # "bekleyen" stays pending
            apply_box_decision(project, box, status)

    document = text_flow.build_document(project, small_wordlist)
    epub_path = tmp_path / "stiller.epub"
    epub_builder.build_epub(document, project.metadata, epub_path)

    with zipfile.ZipFile(epub_path) as archive:
        names = archive.namelist()
        assert names[0] == "mimetype"
        chapter_files = [n for n in names if n.startswith("OEBPS/bolum_") and n.endswith(".xhtml")]
        assert chapter_files
        xhtml = archive.read(chapter_files[0]).decode("utf-8")

    # Must be well-formed XML
    ET.fromstring(xhtml)
    assert "<i>fısıldayan gölge</i>" in xhtml
    assert "<b>dur</b>" in xhtml
    assert "<b><i>vurgu</i></b>" in xhtml
    assert "<i>bekleyen</i>" not in xhtml
    assert "bekleyen" in xhtml
    assert "<b>Son</b>" not in xhtml
    assert "Son satırda" in xhtml


def test_style_scan_worker_progress_and_cancel() -> None:
    project, boxes = _sample_project_and_boxes()
    seen_progress: list[tuple[int, int, int]] = []
    results: list[tuple[list, bool]] = []

    def fake_scanner(proj: Project, *, progress=None, cancel=None, overwrite_decided=False):
        assert proj is project
        assert overwrite_decided is False
        if progress is not None:
            progress(1, 2, 1)
            progress(2, 2, 2)
        return boxes

    worker = StyleScanWorker(project, scanner=fake_scanner)
    worker.progress.connect(lambda d, t, n: seen_progress.append((d, t, n)))
    worker.finished.connect(lambda b, c: results.append((b, c)))
    worker.run()
    assert seen_progress == [(1, 2, 1), (2, 2, 2)]
    assert len(results) == 1 and results[0][0] == boxes and results[0][1] is False

    cancelled_results: list[tuple[list, bool]] = []

    def cancellable_scanner(proj: Project, *, progress=None, cancel=None, overwrite_decided=False):
        assert cancel is not None and cancel.is_set()
        return []

    worker2 = StyleScanWorker(project, scanner=cancellable_scanner)
    worker2.finished.connect(lambda b, c: cancelled_results.append((b, c)))
    worker2.cancel()
    worker2.run()
    assert cancelled_results == [([], True)]
