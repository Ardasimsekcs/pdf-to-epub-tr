from __future__ import annotations

from abc import ABC, abstractmethod

import numpy as np

from ..models import Line


class OcrError(RuntimeError):
    pass


class OcrEngine(ABC):
    name: str = "ocr"

    @abstractmethod
    def recognize(self, image: np.ndarray, lang: str) -> list[Line]:
        """Recognise a grayscale page image; bboxes are pixel coordinates of ``image``.

        ``lang`` is an ISO 639-1 code such as ``"tr"``; engines map it to their own models.
        """

    @abstractmethod
    def recognize_glyph(self, image: np.ndarray, lang: str, single_char: bool = True) -> tuple[str, float]:
        """Read an isolated glyph (a drop cap) or a short isolated mark such as a chapter
        number; returns the text and its confidence 0–100."""

    @abstractmethod
    def version(self) -> str:
        """Human-readable engine version, used in logs and measurement reports."""
