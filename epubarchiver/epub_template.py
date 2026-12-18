"""Custom XHTML/CSS chapter & part templates for EPUB 2.0.1 export (Advanced Mode)."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from xml.parsers import expat
from xml.sax.saxutils import escape

from .turkish import tr_upper

PLACEHOLDERS: tuple[tuple[str, str], ...] = (
    ("{{bolum_no}}", "Bölüm numarası (ör. 3)"),
    ("{{bolum_no_yazi}}", "Yazıyla sıra sayısı (ör. ÜÇÜNCÜ)"),
    ("{{bolum_adi}}", "Bölüm adı"),
    ("{{kisim_adi}}", "Üst kısım adı (varsa)"),
    ("{{icerik}}", "Bölüm metni (zorunlu)"),
    ("{{kitap_adi}}", "Kitap adı"),
    ("{{yazar}}", "Yazar"),
)

_KNOWN_KEYS = frozenset(p[0][2:-2] for p in PLACEHOLDERS)
_PLACEHOLDER_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}")
_FORBIDDEN_TAG_RE = re.compile(r"<\s*/?\s*(script|iframe|object|embed|applet|form)\b", re.IGNORECASE)
_EVENT_ATTR_RE = re.compile(r"""\bon[a-z]+\s*=""", re.IGNORECASE)
_JS_SCHEME_RE = re.compile(r"""javascript\s*:""", re.IGNORECASE)
_REMOTE_ATTR_RE = re.compile(
    r"""\b(?:href|src|action|data|poster|cite)\s*=\s*["']\s*(?:https?:|//|ftp:|data:)""",
    re.IGNORECASE,
)
_CSS_IMPORT_RE = re.compile(r"""@import\b""", re.IGNORECASE)
_CSS_REMOTE_URL_RE = re.compile(r"""url\s*\(\s*["']?\s*(?:https?:|//|ftp:|data:)""", re.IGNORECASE)
_CSS_EXPRESSION_RE = re.compile(r"""expression\s*\(""", re.IGNORECASE)

_XHTML_WRAP_HEAD = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    '<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.1//EN" "http://www.w3.org/TR/xhtml11/DTD/xhtml11.dtd">\n'
    '<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="tr">\n'
    "<head>\n"
    '  <meta http-equiv="Content-Type" content="application/xhtml+xml; charset=utf-8" />\n'
    "  <title>Doğrulama</title>\n"
    "</head>\n"
    "<body>\n"
)
_XHTML_WRAP_TAIL = "\n</body>\n</html>\n"
_WRAP_HEADER_LINES = _XHTML_WRAP_HEAD.count("\n")

_ORDINAL_ONES: dict[int, str] = {
    1: "BİRİNCİ",
    2: "İKİNCİ",
    3: "ÜÇÜNCÜ",
    4: "DÖRDÜNCÜ",
    5: "BEŞİNCİ",
    6: "ALTINCI",
    7: "YEDİNCİ",
    8: "SEKİZİNCİ",
    9: "DOKUZUNCU",
}
_ORDINAL_TENS: dict[int, str] = {
    10: "ONUNCU",
    20: "YİRMİNCİ",
    30: "OTUZUNCU",
    40: "KIRKINCI",
    50: "ELLİNCİ",
    60: "ALTMIŞINCI",
    70: "YETMİŞİNCİ",
    80: "SEKSENİNCİ",
    90: "DOKSANINCI",
    100: "YÜZÜNCÜ",
}
_CARDINAL_TENS: dict[int, str] = {
    10: "ON",
    20: "YİRMİ",
    30: "OTUZ",
    40: "KIRK",
    50: "ELLİ",
    60: "ALTMIŞ",
    70: "YETMİŞ",
    80: "SEKSEN",
    90: "DOKSAN",
}
_CARDINAL_ONES: dict[int, str] = {
    1: "BİR",
    2: "İKİ",
    3: "ÜÇ",
    4: "DÖRT",
    5: "BEŞ",
    6: "ALTI",
    7: "YEDİ",
    8: "SEKİZ",
    9: "DOKUZ",
}
_ROMAN_VALUES = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}


def number_to_turkish_ordinal(n: int) -> str:
    """Convert positive integer (1..999) to uppercase Turkish ordinal (e.g. 1 -> 'BİRİNCİ', 23 -> 'YİRMİ ÜÇÜNCÜ')."""
    if n <= 0:
        return ""
    parts: list[str] = []
    hundreds = n // 100
    rem = n % 100
    if hundreds > 0:
        if rem == 0:
            if hundreds == 1:
                return "YÜZÜNCÜ"
            return f"{_CARDINAL_ONES.get(hundreds, str(hundreds))} YÜZÜNCÜ"
        parts.append("YÜZ" if hundreds == 1 else f"{_CARDINAL_ONES.get(hundreds, str(hundreds))} YÜZ")
    if rem in _ORDINAL_TENS:
        parts.append(_ORDINAL_TENS[rem])
    elif rem in _ORDINAL_ONES:
        parts.append(_ORDINAL_ONES[rem])
    elif rem > 10:
        tens = (rem // 10) * 10
        ones = rem % 10
        parts.append(_CARDINAL_TENS[tens])
        parts.append(_ORDINAL_ONES[ones])
    return " ".join(parts)


def _parse_roman(token: str) -> int | None:
    up = token.strip().upper()
    if not up or any(ch not in _ROMAN_VALUES for ch in up):
        return None
    total = 0
    prev = 0
    for ch in reversed(up):
        val = _ROMAN_VALUES[ch]
        total += -val if val < prev else val
        prev = val
    return total if 1 <= total <= 399 else None


def split_chapter_title(title: str) -> tuple[str, str, str]:
    """Extract ``(bolum_no, bolum_no_yazi, bolum_adi)`` from a section title such as
    ``'3 — DEFNE'``, ``'BÖLÜM 12 — YENİ ŞAFAK'``, ``'IV — GÖLGE'``, or ``'GİRİŞ'``."""
    raw = title.strip()
    if not raw:
        return "", "", ""
    parts = [p.strip() for p in re.split(r"\s*[—–]\s*", raw, maxsplit=1)]
    first = parts[0]
    rest = parts[1] if len(parts) > 1 else ""

    m_num = re.match(r"^(?:BÖLÜM\s+|BOLUM\s+|KISIM\s+)?(\d+)\.?$", tr_upper(first))
    if m_num:
        num_str = m_num.group(1)
        return num_str, number_to_turkish_ordinal(int(num_str)), rest or first

    m_pref = re.match(r"^(\d+)\.\s*(?:KISIM|BÖLÜM|BOLUM)\s*$", tr_upper(first))
    if m_pref:
        num_str = m_pref.group(1)
        return num_str, number_to_turkish_ordinal(int(num_str)), rest or first

    roman_val = _parse_roman(re.sub(r"^(?:BÖLÜM|BOLUM|KISIM)\s+", "", tr_upper(first)).rstrip("."))
    if roman_val is not None:
        return first, number_to_turkish_ordinal(roman_val), rest or first

    return "", "", raw


@dataclass(frozen=True)
class TemplateValidationError:
    area: str  # "xhtml" | "part_xhtml" | "css"
    line: int
    message: str

    def format(self) -> str:
        area_tr = {"xhtml": "Bölüm XHTML", "part_xhtml": "Kısım XHTML", "css": "CSS"}.get(self.area, self.area)
        return f"{area_tr} (satır {self.line}): {self.message}"


@dataclass
class EpubTemplate:
    xhtml: str = ""
    part_xhtml: str = ""
    css: str = ""
    preset: str = "default"

    @property
    def is_default(self) -> bool:
        return not self.xhtml.strip() and not self.part_xhtml.strip() and not self.css.strip()

    def to_dict(self) -> dict[str, str]:
        if self.is_default:
            return {}
        return {
            "preset": self.preset,
            "xhtml": self.xhtml,
            "part_xhtml": self.part_xhtml,
            "css": self.css,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> EpubTemplate:
        if not isinstance(data, dict) or not data:
            return cls()
        return cls(
            xhtml=str(data.get("xhtml", "")),
            part_xhtml=str(data.get("part_xhtml", "")),
            css=str(data.get("css", "")),
            preset=str(data.get("preset", "custom")),
        )


DEFAULT_CHAPTER_XHTML = """<h2 id="baslik">{{bolum_no}} {{bolum_adi}}</h2>
{{icerik}}"""

DEFAULT_PART_XHTML = """<h1 id="baslik">{{bolum_adi}}</h1>
{{icerik}}"""

_ORNATE_CSS = """p {
  text-indent: 1.5em;
  margin: 0;
}
p.sahne {
  text-align: center;
  margin: 1.5em 0;
  text-indent: 0;
}
p.sahne-bosluk {
  margin: 0.75em 0;
  line-height: 1.5em;
  text-indent: 0;
}
p.ara {
  margin-top: 0;
  text-indent: 0;
}
div.bolum-baslik {
  text-align: center;
  margin: 2em 0 1.8em 0;
  padding: 0.8em 0;
  border-top: 1px solid currentColor;
  border-bottom: 1px solid currentColor;
}
p.bolum-no {
  font-size: 0.9em;
  letter-spacing: 0.15em;
  margin: 0 0 0.3em 0;
  text-indent: 0;
  text-align: center;
}
h2.bolum-adi {
  font-size: 1.35em;
  margin: 0;
  text-align: center;
  font-weight: bold;
}
div.kisim-baslik {
  text-align: center;
  margin: 3.5em 0 2em 0;
  padding: 1.2em 0;
  border-top: 2px solid currentColor;
  border-bottom: 2px solid currentColor;
}
h1.kisim-adi {
  font-size: 1.7em;
  margin: 0.3em 0 0 0;
  text-align: center;
  font-weight: bold;
}
div.kapak {
  text-align: center;
  margin: 0;
  padding: 0;
}
div.kapak img {
  height: 100%;
  max-width: 100%;
}
"""

_ORNATE_CHAPTER_XHTML = """<div class="bolum-baslik">
  <p class="bolum-no">{{bolum_no_yazi}} BÖLÜM</p>
  <h2 id="baslik" class="bolum-adi">{{bolum_adi}}</h2>
</div>
{{icerik}}"""

_ORNATE_PART_XHTML = """<div class="kisim-baslik">
  <p class="bolum-no">{{bolum_no_yazi}} KISIM</p>
  <h1 id="baslik" class="kisim-adi">{{bolum_adi}}</h1>
</div>
{{icerik}}"""

_BIG_NUM_CSS = """p {
  text-indent: 1.5em;
  margin: 0;
}
p.sahne {
  text-align: center;
  margin: 1.5em 0;
  text-indent: 0;
}
p.sahne-bosluk {
  margin: 0.75em 0;
  line-height: 1.5em;
  text-indent: 0;
}
p.ara {
  margin-top: 0;
  text-indent: 0;
}
div.bolum-baslik {
  text-align: center;
  margin: 2em 0 1.8em 0;
}
p.kisim-ust {
  font-size: 0.8em;
  letter-spacing: 0.12em;
  margin: 0 0 0.4em 0;
  text-indent: 0;
  text-align: center;
}
p.buyuk-no {
  font-size: 2.6em;
  font-weight: bold;
  margin: 0 0 0.2em 0;
  text-indent: 0;
  text-align: center;
}
h2.alt-baslik {
  font-size: 1.15em;
  letter-spacing: 0.08em;
  margin: 0;
  text-align: center;
  font-weight: normal;
}
div.kisim-baslik {
  text-align: center;
  margin: 4em 0 2em 0;
}
h1.kisim-adi {
  font-size: 1.8em;
  letter-spacing: 0.1em;
  margin: 0.3em 0 0 0;
  text-align: center;
  font-weight: bold;
}
div.kapak {
  text-align: center;
  margin: 0;
  padding: 0;
}
div.kapak img {
  height: 100%;
  max-width: 100%;
}
"""

_BIG_NUM_CHAPTER_XHTML = """<div class="bolum-baslik">
  <p class="kisim-ust">{{kisim_adi}}</p>
  <p class="buyuk-no">{{bolum_no}}</p>
  <h2 id="baslik" class="alt-baslik">{{bolum_adi}}</h2>
</div>
{{icerik}}"""

_BIG_NUM_PART_XHTML = """<div class="kisim-baslik">
  <p class="buyuk-no">{{bolum_no}}</p>
  <h1 id="baslik" class="kisim-adi">{{bolum_adi}}</h1>
</div>
{{icerik}}"""


PRESET_CHOICES: tuple[tuple[str, str], ...] = (
    ("default", "Varsayılan (Sade)"),
    ("ornate", "Ortalı Süslü Başlık"),
    ("big_num", "Büyük Numara + Alt Başlık"),
)


def get_preset(name: str) -> EpubTemplate:
    if name == "ornate":
        return EpubTemplate(
            xhtml=_ORNATE_CHAPTER_XHTML,
            part_xhtml=_ORNATE_PART_XHTML,
            css=_ORNATE_CSS,
            preset="ornate",
        )
    if name == "big_num":
        return EpubTemplate(
            xhtml=_BIG_NUM_CHAPTER_XHTML,
            part_xhtml=_BIG_NUM_PART_XHTML,
            css=_BIG_NUM_CSS,
            preset="big_num",
        )
    return EpubTemplate(xhtml="", part_xhtml="", css="", preset="default")


def _escape_text(value: str) -> str:
    return escape(value, {'"': "&quot;"})


def render_template_body(
    template_xhtml: str,
    *,
    bolum_no: str,
    bolum_no_yazi: str,
    bolum_adi: str,
    kisim_adi: str,
    icerik_xhtml: str,
    kitap_adi: str,
    yazar: str,
) -> str:
    """Substitute placeholders into ``template_xhtml``. All text placeholders are XML-escaped;
    ``{{icerik}}`` is inserted as pre-rendered XHTML."""
    values = {
        "bolum_no": _escape_text(bolum_no),
        "bolum_no_yazi": _escape_text(bolum_no_yazi),
        "bolum_adi": _escape_text(bolum_adi),
        "kisim_adi": _escape_text(kisim_adi),
        "icerik": icerik_xhtml,
        "kitap_adi": _escape_text(kitap_adi),
        "yazar": _escape_text(yazar),
    }

    def _replace(match: re.Match[str]) -> str:
        key = match.group(1)
        return values.get(key, match.group(0))

    return _PLACEHOLDER_RE.sub(_replace, template_xhtml)


def _line_of_offset(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def _validate_xhtml_snippet(snippet: str, area: str, *, require_content: bool) -> list[TemplateValidationError]:
    errors: list[TemplateValidationError] = []
    if not snippet.strip():
        return errors

    found_keys: set[str] = set()
    for m in _PLACEHOLDER_RE.finditer(snippet):
        key = m.group(1)
        found_keys.add(key)
        if key not in _KNOWN_KEYS:
            errors.append(
                TemplateValidationError(area, _line_of_offset(snippet, m.start()), f"Bilinmeyen yer tutucu: {{{{{key}}}}}")
            )

    if require_content and "icerik" not in found_keys:
        errors.append(TemplateValidationError(area, 1, "Zorunlu {{icerik}} yer tutucusu eksik."))

    for regex, msg in (
        (_FORBIDDEN_TAG_RE, "Yasaklı HTML etiketi (<script>, <iframe>, <object>, <embed> vb.) kullanılamaz."),
        (_EVENT_ATTR_RE, "Olay niteliği (onclick, onload vb.) kullanılamaz."),
        (_JS_SCHEME_RE, "javascript: bağlantısı kullanılamaz."),
        (_REMOTE_ATTR_RE, "Dış bağlantı veya uzaktan kaynak (http://, https://, data:) yasaktır."),
    ):
        for m in regex.finditer(snippet):
            errors.append(TemplateValidationError(area, _line_of_offset(snippet, m.start()), msg))

    sample_body = render_template_body(
        snippet,
        bolum_no="1",
        bolum_no_yazi="BİRİNCİ",
        bolum_adi="Örnek & Başlık",
        kisim_adi="1. KISIM",
        icerik_xhtml="<p>Örnek paragraf.</p>",
        kitap_adi="Örnek Kitap",
        yazar="Örnek Yazar",
    )
    wrapped = _XHTML_WRAP_HEAD + sample_body + _XHTML_WRAP_TAIL
    try:
        expat.ParserCreate().Parse(wrapped, True)
    except expat.ExpatError as exc:
        err_line = max(1, exc.lineno - _WRAP_HEADER_LINES) if exc.lineno else 1
        errors.append(TemplateValidationError(area, err_line, f"Geçersiz XHTML 1.1 sözdizimi: {exc}"))
    return errors


def _validate_css(css: str) -> list[TemplateValidationError]:
    errors: list[TemplateValidationError] = []
    if not css.strip():
        return errors
    for regex, msg in (
        (_CSS_IMPORT_RE, "CSS içinde @import kullanılamaz."),
        (_CSS_REMOTE_URL_RE, "CSS içinde uzaktan kaynak (url(http://...)) yasaktır."),
        (_CSS_EXPRESSION_RE, "CSS içinde expression() kullanılamaz."),
        (_JS_SCHEME_RE, "CSS içinde javascript: kullanılamaz."),
    ):
        for m in regex.finditer(css):
            errors.append(TemplateValidationError("css", _line_of_offset(css, m.start()), msg))
    if css.count("{") != css.count("}"):
        errors.append(TemplateValidationError("css", css.count("\n") + 1, "CSS süslü parantezleri ({ ve }) eşleşmiyor."))
    return errors


def validate_template(template: EpubTemplate) -> list[TemplateValidationError]:
    """Validate chapter XHTML, optional part XHTML, and CSS. Returns an empty list if valid."""
    errors: list[TemplateValidationError] = []
    if template.xhtml.strip():
        errors.extend(_validate_xhtml_snippet(template.xhtml, "xhtml", require_content=True))
    if template.part_xhtml.strip():
        errors.extend(_validate_xhtml_snippet(template.part_xhtml, "part_xhtml", require_content=True))
    if template.css.strip():
        errors.extend(_validate_css(template.css))
    return errors


def export_template_file(template: EpubTemplate, path: Path) -> None:
    payload = {
        "format": "epubarchiver-template",
        "version": 1,
        "preset": template.preset,
        "xhtml": template.xhtml,
        "part_xhtml": template.part_xhtml,
        "css": template.css,
    }
    Path(path).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def import_template_file(path: Path) -> EpubTemplate:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("Geçersiz şablon dosyası.")
    return EpubTemplate.from_dict(raw)
