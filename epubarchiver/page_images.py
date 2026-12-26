"""Page images for the preview, rendered in a background thread."""

from __future__ import annotations

import logging
import threading
from collections import OrderedDict
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pymupdf

from .image_processing import PDF_LOCK, PageImageCache, enhance, estimate_skew, rotate
from .jobs import Post, user_message
from .pipeline import PageRef, display_image

log = logging.getLogger(__name__)

_MEM_CACHE_MAX = 16

Request = tuple[int, PageRef, float | None]


class PageImageLoader:
    """Prepares the page images of one open PDF with its own thread and PDF handle. Requests
    that arrive while one is being rendered replace each other: only the latest is served.
    Recent pages stay in memory, and neighbours can be prepared ahead at low priority.

    A page not read yet (angle ``None``) is straightened with the angle the OCR will
    find, so an ROI drawn on it lands where the OCR will crop.

    The callbacks go through ``post`` and receive the loader first, so results still on
    their way from a replaced loader can be told apart."""

    def __init__(
        self,
        pdf: Path,
        pdf_sha256: str,
        dpi: int,
        on_loaded: Callable[[PageImageLoader, int, np.ndarray, float], None],
        on_failed: Callable[[PageImageLoader, int, str], None],
        post: Post,
    ) -> None:
        self.pdf = pdf
        self.cache = PageImageCache(pdf_sha256)
        self.dpi = dpi
        self._on_loaded = on_loaded
        self._on_failed = on_failed
        self._post = post
        self._doc: pymupdf.Document | None = None
        self._pending: Request | None = None
        self._prefetch_queue: list[Request] = []
        self._mem_cache: OrderedDict[int, tuple[np.ndarray, float]] = OrderedDict()
        self._wake = threading.Condition()
        self._stopped = False
        self._thread = threading.Thread(target=self._run, name="PageImageLoader", daemon=True)
        self._thread.start()

    def get_cached(self, number: int) -> tuple[np.ndarray, float] | None:
        with self._wake:
            hit = None if self._stopped else self._mem_cache.get(number)
            if hit is not None:
                self._mem_cache.move_to_end(number)
            return hit

    def request(self, number: int, ref: PageRef, deskew_angle: float | None) -> None:
        with self._wake:
            self._pending = (number, ref, deskew_angle)
            self._prefetch_queue.clear()
            self._wake.notify()

    def prefetch(self, items: list[Request]) -> None:
        """Queue neighbour pages for low-priority rendering."""
        if not items:
            return
        with self._wake:
            self._prefetch_queue = [item for item in items if item[0] not in self._mem_cache]
            self._wake.notify()

    def stop(self, timeout_ms: int = 2000) -> None:
        with self._wake:
            if self._stopped:
                return
            self._stopped = True
            self._mem_cache.clear()
            self._wake.notify()
        self._thread.join(timeout_ms / 1000)
        if self._thread.is_alive():
            log.warning("Sayfa görüntü yükleyicisi %d ms içinde durmadı; ayrılıyor", timeout_ms)

    def _next(self) -> tuple[Request, bool] | None:
        """Wait for work; ``(request, is_prefetch)``, or ``None`` when stopped."""
        with self._wake:
            self._wake.wait_for(lambda: self._stopped or self._pending is not None or bool(self._prefetch_queue))
            if self._stopped:
                return None
            if self._pending is not None:
                item, self._pending = self._pending, None
                return item, False
            return self._prefetch_queue.pop(0), True

    def _run(self) -> None:
        try:
            while (task := self._next()) is not None:
                self._serve(*task)
        finally:
            if self._doc is not None:
                with PDF_LOCK:
                    self._doc.close()

    def _serve(self, item: Request, is_prefetch: bool) -> None:
        number, ref, angle = item
        cached = self.get_cached(number)
        if cached is None:
            try:
                cached = self._render(ref, angle)
            except Exception as exc:
                if not is_prefetch:
                    log.exception("Sayfa %d görüntüsü hazırlanamadı", number)
                    self._post(self._report, self._on_failed, number, user_message(exc))
                return
            with self._wake:
                self._mem_cache[number] = cached
                while len(self._mem_cache) > _MEM_CACHE_MAX:
                    self._mem_cache.popitem(last=False)
        if not is_prefetch:
            self._post(self._report, self._on_loaded, number, *cached)

    def _render(self, ref: PageRef, angle: float | None) -> tuple[np.ndarray, float]:
        if self._doc is None:
            with PDF_LOCK:
                self._doc = pymupdf.open(self.pdf)
        image: np.ndarray = display_image(self._doc, ref, self.dpi, self.cache, angle or 0.0)
        if angle is None:
            angle = estimate_skew(enhance(image))
            image = rotate(image, angle)
        return np.ascontiguousarray(image), float(angle)

    def _report(self, callback: Callable[..., None], *args: object) -> None:
        if not self._stopped:
            callback(self, *args)
