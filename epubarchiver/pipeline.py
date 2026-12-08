from __future__ import annotations

import logging
import re
import threading
from collections.abc import Iterable, Mapping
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
    find_dropcap,
    find_unread_marks,
    is_bar_ornament,
    isolate_glyph,
    PDF_LOCK,
    render_page,
    rotate,
    split_spread,
)
from .text_layer import TextLayerResult
from .models import BBox, Line, LineRole, Page, PageHalf, PageStatus, ProjectSettings, SourceKind, Word
from .ocr import OcrEngine, create_engine
from .ocr.postprocess import PostProcessor, TermDictionary, migrate_user_terms
from .paths import active_terms_path, resource_path, user_terms_path
from .turkish import WordList, select_missing_initial, tr_upper

log = logging.getLogger(__name__)

_SPREAD_PAGE_ASPECT = 1.15
_DROPCAP_MIN_CONF = 60.0
_FALLBACK_DROPCAP_CONF = 45.0
_MARK_MIN_CONF = 40.0
_CHAPTER_NUMBER = re.compile(r"^(\d{1,3}|(?=[IVXLC])(C{0,3})(X[CL]|L?X{0,3})(I[XV]|V?I{0,3}))\.?$")


@dataclass(frozen=True)
class PageRef:
    pdf_index: int
    half: PageHalf = PageHalf.FULL


def load_language_resources() -> tuple[WordList, TermDictionary]:
    migrate_user_terms(user_terms_path())
    return WordList.load(resource_path("tr_kelimeler.txt")), TermDictionary.load(active_terms_path())


def page_refs(doc: pymupdf.Document, split_spreads: bool = True) -> list[PageRef]:
    refs: list[PageRef] = []
    for index, page in enumerate(doc):
        rect = page.rect
        if split_spreads and rect.height > 0 and rect.width / rect.height >= _SPREAD_PAGE_ASPECT:
            refs += [PageRef(index, PageHalf.LEFT), PageRef(index, PageHalf.RIGHT)]
        else:
            refs.append(PageRef(index))
    return refs


def half_image(full: np.ndarray, half: PageHalf) -> tuple[np.ndarray, SpreadSplit | None]:
    if half is PageHalf.FULL:
        return full, None
    split = detect_spread(full)
    if split is None:
        mid = full.shape[1] // 2
        split = SpreadSplit(mid, mid)
    left, right = split_spread(full, split)
    return (left if half is PageHalf.LEFT else right), split


def display_image(doc: pymupdf.Document, ref: PageRef, dpi: int, cache: PageImageCache | None, deskew_angle: float = 0.0) -> np.ndarray:
    """The page image in the coordinates its words were stored in: the cached render,
    the page's half of a spread and the deskew rotation the OCR applied."""
    full = cache.get(ref.pdf_index, PageHalf.FULL, dpi) if cache is not None else None
    if full is None:
        with PDF_LOCK:
            full = render_page(doc, ref.pdf_index, dpi)
        if cache is not None:
            cache.put(ref.pdf_index, PageHalf.FULL, dpi, full)
    image, _ = half_image(full, ref.half)
    return rotate(image, deskew_angle)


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


def _padded(box: BBox, image: np.ndarray, ratio: float = 0.25) -> BBox:
    pad = max(2, round(box.height * ratio))
    height, width = image.shape[:2]
    return BBox(max(0, box.x0 - pad), max(0, box.y0 - pad), min(width, box.x1 + pad), min(height, box.y1 + pad))


class PageProcessor:
    """Turns one PDF page (or one half of a two-page scan) into a Page of tokens.

    Safe to share between worker threads: PyMuPDF access is serialised, OCR runs in
    parallel subprocesses.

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
        character_names: Iterable[str] | None = None,
        book_counts: Mapping[str, int] | None = None,
    ) -> None:
        self.doc = doc
        self.settings = settings
        self.wordlist = wordlist
        self.post = PostProcessor(wordlist, terms)
        self._extra_names: list[str] = list(terms.names) + list(character_names or ())
        self._book_counts = book_counts
        self.cache = cache
        self._engine = engine
        self._doc_lock = PDF_LOCK
        self._render_locks: dict[int, threading.Lock] = {}
        self._locks_guard = threading.Lock()
        self.reocr_count = 0

    @property
    def engine(self) -> OcrEngine:
        with self._locks_guard:
            if self._engine is None:
                self._engine = create_engine(self.settings.ocr_engine, self.settings.ocr_options, self.settings.reread_conf_threshold)
            return self._engine

    def full_render(self, pdf_index: int) -> np.ndarray:
        """Render once per PDF page even when both halves of a spread ask at the same time."""
        with self._locks_guard:
            lock = self._render_locks.setdefault(pdf_index, threading.Lock())
        with lock:
            return self._full_render(pdf_index)

    def _full_render(self, pdf_index: int) -> np.ndarray:
        dpi = self.settings.dpi
        if self.cache is not None:
            cached = self.cache.get(pdf_index, PageHalf.FULL, dpi)
            if cached is not None:
                return cached
        with self._doc_lock:
            image = render_page(self.doc, pdf_index, dpi)
        if self.cache is not None:
            self.cache.put(pdf_index, PageHalf.FULL, dpi, image)
        return image

    def page_image(self, ref: PageRef) -> tuple[np.ndarray, SpreadSplit | None]:
        return half_image(self.full_render(ref.pdf_index), ref.half)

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
                with self._locks_guard:
                    self.reocr_count += 1
                log.debug("Sayfa %d taramanın OCR katmanı yerine yeniden OCR ile okunuyor", number)
            elif layer.word_count:
                log.debug("Sayfa %d metin katmanı yetersiz (%.0f%% geçerli), OCR'a düşülüyor", number, layer.valid_ratio * 100)
        raw, angle = self.recognize(image, roi)
        lines = self.post.process_lines(raw)
        return self._page(number, ref, width, height, lines, roi, angle, SourceKind.SCANNED)

    def recognize(self, image: np.ndarray, roi: BBox | None = None) -> tuple[list[Line], float]:
        """Enhance, deskew, crop and OCR an image; raw engine lines in page coordinates."""
        straightened, angle = deskew(enhance(image))
        crop, used_roi = crop_roi(straightened, roi)
        lines = self.engine.recognize(crop, self.settings.ocr_lang)
        lines = self.mark_bar_ornaments(crop, lines)
        lines = self.recover_title_numbers(crop, self.recover_dropcap(crop, lines))
        return _shift_lines(lines, used_roi.x0, used_roi.y0), angle

    @staticmethod
    def mark_bar_ornaments(image: np.ndarray, lines: list[Line]) -> list[Line]:
        """Flag geometric vertical-bar ornament lines immediately after OCR so their
        garbled characters never leak into body text or chapter titles."""
        for line in lines:
            if line.role is LineRole.BODY and line.words and is_bar_ornament(image, line.bbox):
                line.role = LineRole.ORNAMENT
        return lines

    def recover_dropcap(self, image: np.ndarray, lines: list[Line]) -> list[Line]:
        """Line OCR drops or mangles an oversized initial. Read it alone as a ``dropcap``
        line (text_flow joins it to the first body line) and re-read the lines beside it
        without the initial, which otherwise garbles their first word (``K “öğün``).

        When single-character OCR fails or falls below confidence, fall back to Turkish
        dictionary + character-name lookup on the first word beside the drop cap."""
        box = find_dropcap(image, lines)
        if box is None:
            return lines
        text, conf = self.engine.recognize_glyph(isolate_glyph(image, box), self.settings.ocr_lang)
        text = text.strip()
        guess = tr_upper(text) if (len(text) == 1 and text.isalpha()) else ""
        used_fallback = False

        if not (guess and conf >= _DROPCAP_MIN_CONF):
            beside_line = next(
                (
                    ln
                    for ln in lines
                    if ln.role is LineRole.BODY
                    and ln.words
                    and (box.y0 <= (ln.bbox.y0 + ln.bbox.y1) / 2 <= box.y1 or any(box.contains_center_of(w.bbox) for w in ln.words))
                ),
                None,
            )
            if beside_line is None:
                return lines
            first_word = next((w for w in beside_line.words if not box.contains_center_of(w.bbox)), beside_line.words[0])
            chosen, cands = select_missing_initial(
                first_word.text,
                self.wordlist,
                self._extra_names,
                book_counts=self._book_counts,
                ocr_guess=guess,
            )
            if chosen is not None:
                guess = chosen
                conf = _FALLBACK_DROPCAP_CONF
                used_fallback = True
            else:
                if cands:
                    first_word.conf = min(first_word.conf, _FALLBACK_DROPCAP_CONF)
                return lines

        result: list[Line] = []
        marked_suspicious = False
        for line in lines:
            if not (box.y0 <= (line.bbox.y0 + line.bbox.y1) / 2 <= box.y1 or any(box.contains_center_of(w.bbox) for w in line.words)):
                result.append(line)
                continue
            rest = [w for w in line.words if not box.contains_center_of(w.bbox)]
            if not rest:
                continue
            touched = len(rest) != len(line.words) or rest[0].bbox.x0 < box.x1
            if touched:
                rest = self._read_beside(image, box, rest) or rest
            if used_fallback and not marked_suspicious and rest:
                rest[0].conf = min(rest[0].conf, _FALLBACK_DROPCAP_CONF)
                marked_suspicious = True
            result.append(Line.from_words(rest, height=Line.from_words(rest).bbox.height, para_start=line.para_start, role=line.role))
        dropcap = Line([Word(guess, box, conf)], box, role=LineRole.DROPCAP)
        position = next((i for i, line in enumerate(result) if line.bbox.y1 > box.y0), len(result))
        return result[:position] + [dropcap] + result[position:]

    def recover_title_numbers(self, image: np.ndarray, lines: list[Line]) -> list[Line]:
        """Line OCR skips big chapter numbers or misreads them (``31`` → ``öl``). Unread
        centred marks and short, tall, centred lines that are not numbers are read again
        alone; results that are numbers are kept."""
        for line in self._misread_number_lines(image, lines):
            text, conf = self.engine.recognize_glyph(isolate_glyph(image, _padded(line.bbox, image)), self.settings.ocr_lang, single_char=False)
            text = text.strip()
            if conf >= _MARK_MIN_CONF and _CHAPTER_NUMBER.match(text):
                line.words = [Word(text, line.bbox, conf)]
        added: list[Line] = []
        for box in find_unread_marks(image, lines):
            text, conf = self.engine.recognize_glyph(isolate_glyph(image, _padded(box, image)), self.settings.ocr_lang, single_char=False)
            text = text.strip()
            if conf >= _MARK_MIN_CONF and _CHAPTER_NUMBER.match(text):
                added.append(Line([Word(text, box, conf)], box))
        result = list(lines)
        for line in added:
            position = next((i for i, other in enumerate(result) if other.bbox.y0 > line.bbox.y0), len(result))
            result.insert(position, line)
        return result

    @staticmethod
    def _misread_number_lines(image: np.ndarray, lines: list[Line]) -> list[Line]:
        texts = [line for line in lines if line.words]
        if not texts:
            return []
        body_h = float(np.median([line.height for line in texts]))
        height, width = image.shape[:2]
        result = []
        for line in texts:
            text = line.plain_text().replace(" ", "")
            if not text or len(text) > 3 or _CHAPTER_NUMBER.match(text) or line.role is not LineRole.BODY:
                continue
            centre_y = (line.bbox.y0 + line.bbox.y1) / 2
            if line.height >= 1.4 * body_h and centre_y <= 0.45 * height and abs(line.bbox.center_x - width / 2) <= 0.15 * width:
                result.append(line)
        return result

    def _read_beside(self, image: np.ndarray, box: BBox, words: list[Word]) -> list[Word]:
        span = BBox.enclosing([w.bbox for w in words])
        pad = max(4, span.height // 4)
        x0, x1 = box.x1 + 2, min(image.shape[1], span.x1 + pad)
        y0, y1 = max(0, span.y0 - pad), min(image.shape[0], span.y1 + pad)
        if x1 - x0 < 10 or y1 - y0 < 5:
            return []
        lines = self.engine.recognize(image[y0:y1, x0:x1], self.settings.ocr_lang)
        words = [w for line in _shift_lines(lines, x0, y0) for w in line.words]
        return words

    def read_text_layer(self, ref: PageRef, split: SpreadSplit | None) -> TextLayerResult:
        with self._doc_lock:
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
