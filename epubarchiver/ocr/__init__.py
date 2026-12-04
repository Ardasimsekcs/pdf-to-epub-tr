from __future__ import annotations

from typing import Any

from .base import OcrEngine, OcrError


def create_engine(name: str, options: dict[str, Any] | None = None, reread_threshold: float = 80.0) -> OcrEngine:
    options = options or {}
    if name == "tesseract":
        from .tesseract_engine import TesseractConfig, TesseractEngine

        return TesseractEngine(
            TesseractConfig(
                cmd=options.get("cmd"),
                psm=int(options.get("psm", 4)),
                reread_threshold=reread_threshold,
            )
        )
    raise OcrError(f"Bilinmeyen OCR motoru: {name}")


__all__ = ["OcrEngine", "OcrError", "create_engine"]
