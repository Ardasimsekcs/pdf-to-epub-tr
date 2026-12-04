from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from ..models import BBox, Line, Source, Word
from ..paths import bundle_root, resource_path
from .base import OcrEngine, OcrError

log = logging.getLogger(__name__)

LANG_MAP = {"tr": "tur", "en": "eng"}
DEFAULT_INSTALL = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")
_CREATE_NO_WINDOW = 0x08000000


def locate_tesseract(explicit: str | Path | None = None) -> Path:
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit))
    env = os.environ.get("TESSERACT_CMD")
    if env:
        candidates.append(Path(env))
    if getattr(sys, "_MEIPASS", None):
        candidates.append(bundle_root() / "tesseract" / "tesseract.exe")
    candidates.append(DEFAULT_INSTALL)
    found = shutil.which("tesseract")
    if found:
        candidates.append(Path(found))
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise OcrError("Tesseract bulunamadı. Ayarlardan tesseract.exe yolunu seçin veya TESSERACT_CMD ortam değişkenini tanımlayın.")


def locate_tessdata() -> Path:
    path = resource_path("tessdata")
    if not path.is_dir():
        raise OcrError(f"Tesseract dil dosyaları bulunamadı: {path}")
    return path


def ansi_safe_path(path: Path) -> str:
    """Tesseract on Windows reads TESSDATA_PREFIX through the ANSI code page; a folder name
    the code page cannot represent is passed as its 8.3 short form instead."""
    text = str(path)
    if sys.platform != "win32":
        return text
    try:
        text.encode("mbcs", errors="strict")
        return text
    except UnicodeEncodeError:
        pass
    import ctypes

    buffer = ctypes.create_unicode_buffer(32768)
    length = ctypes.windll.kernel32.GetShortPathNameW(text, buffer, len(buffer))
    short = buffer.value if 0 < length < len(buffer) else ""
    try:
        short.encode("mbcs", errors="strict")
    except UnicodeEncodeError:
        short = ""
    if not short:
        log.warning("tessdata yolu ANSI kod sayfasına çevrilemiyor ve kısa adı yok: %s", text)
        return text
    return short


_SINGLE_CHAR_PSM = 10
_SINGLE_LINE_PSM = 7


@dataclass
class TesseractConfig:
    cmd: str | Path | None = None
    tessdata: Path | None = None
    psm: int = 4
    reread_threshold: float = 80.0
    reread_scales: tuple[float, ...] = (1.5, 2.0)
    max_rereads_per_page: int = 12
    timeout: float = 180.0
    extra_config: dict[str, str] = field(default_factory=dict)


def parse_tsv(tsv: str, scale: float = 1.0, offset: tuple[int, int] = (0, 0)) -> list[Line]:
    """Turn Tesseract TSV output into lines of words.

    Coordinates are divided by ``scale`` and shifted by ``offset`` so that a crop that was
    enlarged before recognition maps back onto the original page.
    """
    rows = tsv.splitlines()
    if not rows:
        return []
    header = rows[0].split("\t")
    try:
        idx = {name: header.index(name) for name in ("level", "block_num", "par_num", "line_num", "left", "top", "width", "height", "conf", "text")}
    except ValueError as exc:
        raise OcrError(f"Beklenmeyen Tesseract TSV başlığı: {rows[0]!r}") from exc
    grouped: dict[tuple[int, int, int], list[Word]] = {}
    order: list[tuple[int, int, int]] = []
    dx, dy = offset
    for row in rows[1:]:
        cols = row.split("\t")
        if len(cols) < len(header) or cols[idx["level"]] != "5":
            continue
        text = cols[idx["text"]].strip()
        conf = float(cols[idx["conf"]])
        if not text or conf < 0:
            continue
        left, top = int(cols[idx["left"]]), int(cols[idx["top"]])
        width, height = int(cols[idx["width"]]), int(cols[idx["height"]])
        bbox = BBox(
            round(left / scale) + dx,
            round(top / scale) + dy,
            round((left + width) / scale) + dx,
            round((top + height) / scale) + dy,
        )
        key = (int(cols[idx["block_num"]]), int(cols[idx["par_num"]]), int(cols[idx["line_num"]]))
        if key not in grouped:
            grouped[key] = []
            order.append(key)
        grouped[key].append(Word(text=text, bbox=bbox, conf=conf, source=Source.OCR))
    return [Line.from_words(grouped[key]) for key in order]


class TesseractEngine(OcrEngine):
    name = "tesseract"

    def __init__(self, config: TesseractConfig | None = None) -> None:
        self.config = config or TesseractConfig()
        self.cmd = locate_tesseract(self.config.cmd)
        self.tessdata = self.config.tessdata or locate_tessdata()

    def _env(self) -> dict[str, str]:
        env = dict(os.environ)
        env["TESSDATA_PREFIX"] = ansi_safe_path(self.tessdata)
        env.setdefault("OMP_THREAD_LIMIT", "1")
        return env

    def _run(self, args: list[str], stdin: bytes | None = None) -> str:
        try:
            completed = subprocess.run(
                [str(self.cmd), *args],
                input=stdin,
                capture_output=True,
                env=self._env(),
                timeout=self.config.timeout,
                creationflags=_CREATE_NO_WINDOW if sys.platform == "win32" else 0,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise OcrError(f"Tesseract çalıştırılamadı: {exc}") from exc
        if completed.returncode != 0:
            message = completed.stderr.decode("utf-8", errors="replace").strip()
            raise OcrError(f"Tesseract hata verdi ({completed.returncode}): {message}")
        return completed.stdout.decode("utf-8", errors="replace")

    def version(self) -> str:
        first = self._run(["--version"]).splitlines()
        return first[0].strip() if first else "tesseract"

    def available_languages(self) -> list[str]:
        lines = self._run(["--list-langs"]).splitlines()
        return [ln.strip() for ln in lines[1:] if ln.strip()]

    def _tsv(self, image: np.ndarray, lang: str, psm: int) -> str:
        ok, encoded = cv2.imencode(".png", image)
        if not ok:
            raise OcrError("Görüntü PNG olarak kodlanamadı")
        args = ["stdin", "stdout", "-l", lang, "--oem", "1", "--psm", str(psm), "-c", "tessedit_create_txt=0", "-c", "tessedit_create_tsv=1"]
        for key, value in self.config.extra_config.items():
            args += ["-c", f"{key}={value}"]
        return self._run(args, stdin=encoded.tobytes())

    def recognize(self, image: np.ndarray, lang: str) -> list[Line]:
        tess_lang = LANG_MAP.get(lang, lang)
        lines = parse_tsv(self._tsv(image, tess_lang, self.config.psm))
        weak = sorted(
            (i for i, line in enumerate(lines) if line.words and line.mean_conf < self.config.reread_threshold),
            key=lambda i: lines[i].mean_conf,
        )[: self.config.max_rereads_per_page]
        for i in weak:
            lines[i] = self._reread(image, lines[i], tess_lang)
        return lines

    def recognize_glyph(self, image: np.ndarray, lang: str, single_char: bool = True) -> tuple[str, float]:
        psm = _SINGLE_CHAR_PSM if single_char else _SINGLE_LINE_PSM
        lines = parse_tsv(self._tsv(image, LANG_MAP.get(lang, lang), psm))
        words = [word for line in lines for word in line.words]
        if not words:
            return "", 0.0
        return "".join(w.text for w in words), min(w.conf for w in words)

    def _reread(self, image: np.ndarray, line: Line, lang: str) -> Line:
        h, w = image.shape[:2]
        pad = max(4, line.bbox.height // 4)
        x0, y0 = max(0, line.bbox.x0 - pad), max(0, line.bbox.y0 - pad)
        x1, y1 = min(w, line.bbox.x1 + pad), min(h, line.bbox.y1 + pad)
        crop = image[y0:y1, x0:x1]
        if crop.size == 0:
            return line
        best = line
        for scale in self.config.reread_scales:
            enlarged = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
            candidates = parse_tsv(self._tsv(enlarged, lang, _SINGLE_LINE_PSM), scale=scale, offset=(x0, y0))
            words = [word for cand in candidates for word in cand.words]
            if not words:
                continue
            candidate = Line.from_words(words, para_start=line.para_start, role=line.role)
            if candidate.mean_conf > best.mean_conf:
                best = candidate
        if best is not line:
            log.debug("Satır yeniden okundu: %.1f → %.1f", line.mean_conf, best.mean_conf)
        return best
