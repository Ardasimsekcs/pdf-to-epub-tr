from __future__ import annotations

import bisect
import uuid
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class Style(StrEnum):
    NORMAL = "normal"
    ITALIC = "italic"
    BOLD = "bold"
    BOLD_ITALIC = "bold_italic"


class StyleStatus(StrEnum):
    NONE = "none"
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class Source(StrEnum):
    OCR = "ocr"
    TEXTLAYER = "textlayer"
    MANUAL = "manual"


class ParaStart(StrEnum):
    AUTO = "auto"
    FORCED_ON = "forced_on"
    FORCED_OFF = "forced_off"


class SceneBreak(StrEnum):
    AUTO = "auto"
    FORCED_ON = "forced_on"
    FORCED_OFF = "forced_off"


SCENE_BREAK_STYLES: tuple[str, ...] = ("asterisks", "asterism", "space")
DEFAULT_SCENE_BREAK_STYLE = "asterisks"
SCENE_BREAK_KINDS: tuple[str, ...] = ("text", "code")


def _has_surrogate(text: str) -> bool:
    return any("\ud800" <= ch <= "\udfff" for ch in text)


@dataclass(frozen=True)
class SceneBreakMark:
    kind: str
    value: str

    def to_dict(self) -> dict[str, str]:
        return {"kind": self.kind, "value": self.value}

    @classmethod
    def from_dict(cls, data: Any) -> SceneBreakMark | None:
        if not isinstance(data, dict):
            return None
        kind = data.get("kind")
        value = data.get("value")
        if not isinstance(kind, str) or kind not in SCENE_BREAK_KINDS or not isinstance(value, str):
            return None
        if _has_surrogate(value):
            return None
        return cls(kind=kind, value=value)


class LineRole(StrEnum):
    BODY = "body"
    HEADER = "header"
    FOOTER = "footer"
    PAGE_NUMBER = "page_number"
    CHAPTER_TITLE = "chapter_title"
    SCENE_BREAK = "scene_break"
    DROPCAP = "dropcap"
    ORNAMENT = "ornament"


class SourceKind(StrEnum):
    SCANNED = "scanned"
    DIGITAL = "digital"
    MIXED = "mixed"


class PageStatus(StrEnum):
    NEW = "new"
    PROCESSED = "processed"
    REVIEWED = "reviewed"


class PageHalf(StrEnum):
    FULL = "full"
    LEFT = "left"
    RIGHT = "right"


@dataclass(frozen=True)
class BBox:
    x0: int
    y0: int
    x1: int
    y1: int

    @property
    def width(self) -> int:
        return self.x1 - self.x0

    @property
    def height(self) -> int:
        return self.y1 - self.y0

    @property
    def center_x(self) -> float:
        return (self.x0 + self.x1) / 2

    def union(self, other: BBox) -> BBox:
        return BBox(min(self.x0, other.x0), min(self.y0, other.y0), max(self.x1, other.x1), max(self.y1, other.y1))

    def scaled(self, factor: float) -> BBox:
        return BBox(round(self.x0 * factor), round(self.y0 * factor), round(self.x1 * factor), round(self.y1 * factor))

    def shifted(self, dx: int, dy: int) -> BBox:
        return BBox(self.x0 + dx, self.y0 + dy, self.x1 + dx, self.y1 + dy)

    def intersects(self, other: BBox) -> bool:
        return self.x0 < other.x1 and other.x0 < self.x1 and self.y0 < other.y1 and other.y0 < self.y1

    def contains_center_of(self, other: BBox) -> bool:
        cx = (other.x0 + other.x1) / 2
        cy = (other.y0 + other.y1) / 2
        return self.x0 <= cx <= self.x1 and self.y0 <= cy <= self.y1

    def to_list(self) -> list[int]:
        return [self.x0, self.y0, self.x1, self.y1]

    @classmethod
    def from_list(cls, values: list[int] | tuple[int, int, int, int]) -> BBox:
        x0, y0, x1, y1 = (int(v) for v in values)
        return cls(x0, y0, x1, y1)

    @classmethod
    def enclosing(cls, boxes: list[BBox]) -> BBox:
        if not boxes:
            raise ValueError("enclosing() needs at least one box")
        result = boxes[0]
        for box in boxes[1:]:
            result = result.union(box)
        return result


@dataclass
class Word:
    text: str
    bbox: BBox
    conf: float = 100.0
    style: Style = Style.NORMAL
    style_status: StyleStatus = StyleStatus.NONE
    source: Source = Source.OCR
    id: str = ""
    style_score: float = 0.0
    style_auto: bool = False

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "id": self.id,
            "text": self.text,
            "bbox": self.bbox.to_list(),
            "conf": round(self.conf, 2),
            "style": self.style.value,
            "style_status": self.style_status.value,
            "source": self.source.value,
        }
        if self.style_score > 0.0:
            data["style_score"] = round(self.style_score, 3)
        if self.style_auto:
            data["style_auto"] = True
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Word:
        return cls(
            id=data.get("id", ""),
            text=data["text"],
            bbox=BBox.from_list(data["bbox"]),
            conf=float(data.get("conf", 100.0)),
            style=Style(data.get("style", Style.NORMAL)),
            style_status=StyleStatus(data.get("style_status", StyleStatus.NONE)),
            source=Source(data.get("source", Source.OCR)),
            style_score=float(data.get("style_score", 0.0)),
            style_auto=bool(data.get("style_auto", False)),
        )


@dataclass
class Line:
    words: list[Word]
    bbox: BBox
    height: int = 0
    para_start: ParaStart = ParaStart.AUTO
    role: LineRole = LineRole.BODY
    id: str = ""
    scene_break: SceneBreak = SceneBreak.AUTO

    def __post_init__(self) -> None:
        if self.height <= 0:
            self.height = self.bbox.height

    @classmethod
    def from_words(cls, words: list[Word], **kwargs: Any) -> Line:
        return cls(words=words, bbox=BBox.enclosing([w.bbox for w in words]), **kwargs)

    def refresh_bbox(self) -> None:
        if self.words:
            self.bbox = BBox.enclosing([w.bbox for w in self.words])

    @property
    def mean_conf(self) -> float:
        if not self.words:
            return 0.0
        return sum(w.conf for w in self.words) / len(self.words)

    def plain_text(self) -> str:
        return " ".join(w.text for w in self.words)

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "id": self.id,
            "bbox": self.bbox.to_list(),
            "height": self.height,
            "para_start": self.para_start.value,
            "role": self.role.value,
            "words": [w.to_dict() for w in self.words],
        }
        if self.scene_break is not SceneBreak.AUTO:
            data["scene_break"] = self.scene_break.value
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Line:
        return cls(
            id=data.get("id", ""),
            words=[Word.from_dict(w) for w in data.get("words", [])],
            bbox=BBox.from_list(data["bbox"]),
            height=int(data.get("height", 0)),
            para_start=ParaStart(data.get("para_start", ParaStart.AUTO)),
            role=LineRole(data.get("role", LineRole.BODY)),
            scene_break=SceneBreak(data.get("scene_break", SceneBreak.AUTO)),
        )


@dataclass
class Page:
    number: int
    pdf_index: int
    width: int
    height: int
    half: PageHalf = PageHalf.FULL
    lines: list[Line] = field(default_factory=list)
    roi: BBox | None = None
    deskew_angle: float = 0.0
    source_kind: SourceKind = SourceKind.SCANNED
    status: PageStatus = PageStatus.NEW

    @property
    def key(self) -> str:
        return f"p{self.number:04d}"

    def assign_ids(self) -> None:
        for li, line in enumerate(self.lines, start=1):
            line.id = f"{self.key}-l{li:03d}"
            for wi, word in enumerate(line.words, start=1):
                word.id = f"{line.id}-w{wi:03d}"

    def word_by_id(self, word_id: str) -> Word | None:
        for line in self.lines:
            for word in line.words:
                if word.id == word_id:
                    return word
        return None

    def plain_text(self) -> str:
        return "\n".join(line.plain_text() for line in self.lines)

    def to_dict(self) -> dict[str, Any]:
        return {
            "number": self.number,
            "pdf_index": self.pdf_index,
            "half": self.half.value,
            "width": self.width,
            "height": self.height,
            "roi": self.roi.to_list() if self.roi else None,
            "deskew_angle": round(self.deskew_angle, 3),
            "source_kind": self.source_kind.value,
            "status": self.status.value,
            "lines": [line.to_dict() for line in self.lines],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Page:
        roi = data.get("roi")
        return cls(
            number=int(data["number"]),
            pdf_index=int(data["pdf_index"]),
            half=PageHalf(data.get("half", PageHalf.FULL)),
            width=int(data["width"]),
            height=int(data["height"]),
            lines=[Line.from_dict(line) for line in data.get("lines", [])],
            roi=BBox.from_list(roi) if roi else None,
            deskew_angle=float(data.get("deskew_angle", 0.0)),
            source_kind=SourceKind(data.get("source_kind", SourceKind.SCANNED)),
            status=PageStatus(data.get("status", PageStatus.NEW)),
        )


@dataclass
class Metadata:
    title: str = ""
    author: str = ""
    language: str = "tr"
    uuid: str = field(default_factory=lambda: str(uuid.uuid4()))
    cover: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"title": self.title, "author": self.author, "language": self.language, "uuid": self.uuid, "cover": self.cover}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Metadata:
        return cls(
            title=data.get("title", ""),
            author=data.get("author", ""),
            language=data.get("language", "tr"),
            uuid=data.get("uuid") or str(uuid.uuid4()),
            cover=data.get("cover"),
        )


@dataclass
class ProjectSettings:
    dpi: int = 300
    ocr_lang: str = "tr"
    ocr_engine: str = "tesseract"
    ocr_options: dict[str, Any] = field(default_factory=dict)
    reread_conf_threshold: float = 80.0
    text_layer_min_valid: float = 0.85
    use_text_layer: bool = True
    ocr_scans_with_text_layer: bool = True
    split_spreads: bool = True
    include_front_matter: bool = False
    scene_break_style: str = DEFAULT_SCENE_BREAK_STYLE
    scene_break: SceneBreakMark | None = None
    epub_template: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "dpi": self.dpi,
            "ocr_lang": self.ocr_lang,
            "ocr_engine": self.ocr_engine,
            "ocr_options": dict(self.ocr_options),
            "reread_conf_threshold": self.reread_conf_threshold,
            "text_layer_min_valid": self.text_layer_min_valid,
            "use_text_layer": self.use_text_layer,
            "ocr_scans_with_text_layer": self.ocr_scans_with_text_layer,
            "split_spreads": self.split_spreads,
            "include_front_matter": self.include_front_matter,
            "scene_break_style": self.scene_break_style,
        }
        if (
            self.scene_break is not None
            and self.scene_break.kind in SCENE_BREAK_KINDS
            and not _has_surrogate(self.scene_break.value)
        ):
            data["scene_break"] = self.scene_break.to_dict()
        if self.epub_template:
            data["epub_template"] = dict(self.epub_template)
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ProjectSettings:
        defaults = cls()
        raw_sb = str(data.get("scene_break_style", defaults.scene_break_style))
        scene_break_style = raw_sb if raw_sb in SCENE_BREAK_STYLES else defaults.scene_break_style
        scene_break = SceneBreakMark.from_dict(data.get("scene_break"))
        raw_tpl = data.get("epub_template")
        epub_template = {str(k): str(v) for k, v in raw_tpl.items()} if isinstance(raw_tpl, dict) else {}
        return cls(
            dpi=int(data.get("dpi", defaults.dpi)),
            ocr_lang=data.get("ocr_lang", defaults.ocr_lang),
            ocr_engine=data.get("ocr_engine", defaults.ocr_engine),
            ocr_options=dict(data.get("ocr_options", {})),
            reread_conf_threshold=float(data.get("reread_conf_threshold", defaults.reread_conf_threshold)),
            text_layer_min_valid=float(data.get("text_layer_min_valid", defaults.text_layer_min_valid)),
            use_text_layer=bool(data.get("use_text_layer", defaults.use_text_layer)),
            ocr_scans_with_text_layer=bool(data.get("ocr_scans_with_text_layer", defaults.ocr_scans_with_text_layer)),
            split_spreads=bool(data.get("split_spreads", defaults.split_spreads)),
            include_front_matter=bool(data.get("include_front_matter", defaults.include_front_matter)),
            scene_break_style=scene_break_style,
            scene_break=scene_break,
            epub_template=epub_template,
        )


@dataclass
class Chapter:
    title: str
    start_line_id: str
    level: int = 1

    def to_dict(self) -> dict[str, Any]:
        return {"title": self.title, "start_line_id": self.start_line_id, "level": self.level}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Chapter:
        return cls(title=data["title"], start_line_id=data["start_line_id"], level=int(data.get("level", 1)))


@dataclass
class Project:
    pdf_path: str
    pdf_sha256: str
    metadata: Metadata = field(default_factory=Metadata)
    settings: ProjectSettings = field(default_factory=ProjectSettings)
    pages: list[Page] = field(default_factory=list)
    chapters: list[Chapter] = field(default_factory=list)
    character_names: list[str] = field(default_factory=list)
    book_terms: dict[str, Any] = field(default_factory=dict)

    def page_by_number(self, number: int) -> Page | None:
        for page in self.pages:
            if page.number == number:
                return page
        return None

    def upsert_page(self, page: Page) -> None:
        for i, existing in enumerate(self.pages):
            if existing.number == page.number:
                self.pages[i] = page
                return
        bisect.insort(self.pages, page, key=lambda p: p.number)
