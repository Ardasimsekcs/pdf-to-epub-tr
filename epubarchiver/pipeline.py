from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pymupdf

from . import text_layer
from .image_processing import (
    PageImageCache,
    SpreadSplit,
    crop_roi,
    deskew,
    detect_spread,
    enhance,
    render_page,
    split_spread,
)
from .text_layer import TextLayerResult
from .models import BBox, Line, Page, PageHalf, PageStatus, ProjectSettings, SourceKind
from .ocr import OcrEngine, create_engine
from .ocr.postprocess import PostProcessor, TermDictionary
from .paths import resource_path
from .turkish import WordList

log = logging.getLogger(__name__)

_SPREAD_PAGE_ASPECT = 1.15


@dataclass(frozen=True)
class PageRef:
    pdf_index: int
    half: PageHalf = PageHalf.FULL


def load_language_resources() -> tuple[WordList, TermDictionary]:
    return WordList.load(resource_path("tr_kelimeler.txt")), TermDictionary.load(resource_path("terim_sozlugu.json"))


def page_refs(doc: pymupdf.Document, split_spreads: bool = True) -> list[PageRef]:
    refs: list[PageRef] = []
    for index, page in enumerate(doc):
        rect = page.rect
        if split_spreads and rect.height > 0 and rect.width / rect.height >= _SPREAD_PAGE_ASPECT:
            refs += [PageRef(index, PageHalf.LEFT), PageRef(index, PageHalf.RIGHT)]
        else:
            refs.append(PageRef(index))
    return refs


def _shift_lines(lines: list[Line], dx: int, dy: int) -> list[Line]:
    if dx == 0 and dy == 0:
        return lines
    for line in lines:
        for word in line.words:
            word.bbox = word.bbox.shifted(dx, dy)
        line.refresh_bbox()
    return lines


def _inside_roi(lines: list[Line], roi: BBox | None) -> list[Line]:
    if roi is None:
        return lines
    kept: list[Line] = []
    for line in lines:
        words = [w for w in line.words if roi.contains_center_of(w.bbox)]
        if words:
            kept.append(Line.from_words(words, height=line.height, para_start=line.para_start, role=line.role))
    return kept


class PageProcessor:
    """Turns one PDF page (or one half of a two-page scan) into a Page of tokens.

    The text layer is used when it passes the Turkish word-ratio check; otherwise the
    page is rendered, enhanced, deskewed, cropped to the ROI and sent to the OCR engine.
    """

    def __init__(
        self,
        doc: pymupdf.Document,
        settings: ProjectSettings,
        wordlist: WordList,
        terms: TermDictionary,
        cache: PageImageCache | None = None,
        engine: OcrEngine | None = None,
    ) -> None:
        self.doc = doc
        self.settings = settings
        self.wordlist = wordlist
        self.post = PostProcessor(wordlist, terms)
        self.cache = cache
        self._engine = engine

    @property
    def engine(self) -> OcrEngine:
        if self._engine is None:
            self._engine = create_engine(self.settings.ocr_engine, self.settings.ocr_options, self.settings.reread_conf_threshold)
        return self._engine

    def full_render(self, pdf_index: int) -> np.ndarray:
        dpi = self.settings.dpi
        if self.cache is not None:
            cached = self.cache.get(pdf_index, PageHalf.FULL, dpi)
            if cached is not None:
                return cached
        image = render_page(self.doc, pdf_index, dpi)
        if self.cache is not None:
            self.cache.put(pdf_index, PageHalf.FULL, dpi, image)
        return image

    def page_image(self, ref: PageRef) -> tuple[np.ndarray, SpreadSplit | None]:
        full = self.full_render(ref.pdf_index)
        if ref.half is PageHalf.FULL:
            return full, None
        split = detect_spread(full)
        if split is None:
            mid = full.shape[1] // 2
            split = SpreadSplit(mid, mid)
        left, right = split_spread(full, split)
        return (left if ref.half is PageHalf.LEFT else right), split

    def process(self, ref: PageRef, number: int, roi: BBox | None = None, force_ocr: bool = False) -> Page:
        image, split = self.page_image(ref)
        height, width = image.shape[:2]
        if self.settings.use_text_layer and not force_ocr:
            layer = self.read_text_layer(ref, split)
            kind = layer.source_kind
            skip_scan_layer = kind is SourceKind.MIXED and self.settings.ocr_scans_with_text_layer
            if layer.usable and not skip_scan_layer:
                lines = self.post.process_lines(_inside_roi(layer.lines, roi), correct=kind is not SourceKind.DIGITAL)
                return self._page(number, ref, width, height, lines, roi, 0.0, kind)
            if skip_scan_layer:
                log.info("Sayfa %d taramanın OCR katmanı yerine yeniden OCR ile okunuyor", number)
            else:
                log.info("Sayfa %d metin katmanı yetersiz (%.0f%% geçerli), OCR'a düşülüyor", number, layer.valid_ratio * 100)
        raw, angle = self.recognize(image, roi)
        lines = self.post.process_lines(raw)
        return self._page(number, ref, width, height, lines, roi, angle, SourceKind.SCANNED)

    def recognize(self, image: np.ndarray, roi: BBox | None = None) -> tuple[list[Line], float]:
        """Enhance, deskew, crop and OCR an image; raw engine lines in page coordinates."""
        straightened, angle = deskew(enhance(image))
        crop, used_roi = crop_roi(straightened, roi)
        lines = self.engine.recognize(crop, self.settings.ocr_lang)
        return _shift_lines(lines, used_roi.x0, used_roi.y0), angle

    def read_text_layer(self, ref: PageRef, split: SpreadSplit | None) -> TextLayerResult:
        return text_layer.extract(
            self.doc,
            ref.pdf_index,
            self.wordlist,
            dpi=self.settings.dpi,
            half=ref.half,
            split=split,
            min_valid=self.settings.text_layer_min_valid,
        )

    @staticmethod
    def _page(
        number: int,
        ref: PageRef,
        width: int,
        height: int,
        lines: list[Line],
        roi: BBox | None,
        angle: float,
        kind: SourceKind,
    ) -> Page:
        page = Page(
            number=number,
            pdf_index=ref.pdf_index,
            width=width,
            height=height,
            half=ref.half,
            lines=lines,
            roi=roi,
            deskew_angle=angle,
            source_kind=kind,
            status=PageStatus.PROCESSED,
        )
        page.assign_ids()
        return page


def open_processor(pdf: Path, settings: ProjectSettings, cache_sha: str | None = None) -> tuple[pymupdf.Document, PageProcessor]:
    doc = pymupdf.open(pdf)
    wordlist, terms = load_language_resources()
    cache = PageImageCache(cache_sha) if cache_sha else None
    return doc, PageProcessor(doc, settings, wordlist, terms, cache)
