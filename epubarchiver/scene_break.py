"""Validation and XHTML generation for per-book custom scene break marks."""
from __future__ import annotations

import logging
import unicodedata
from dataclasses import dataclass
from xml.parsers import expat
from xml.sax.saxutils import escape

from .models import DEFAULT_SCENE_BREAK_STYLE, SCENE_BREAK_STYLES, SceneBreakMark
from .turkish import kindle_risky_chars, kindle_safe

log = logging.getLogger(__name__)

MAX_TEXT_LENGTH = 40
MAX_CODE_LENGTH = 2000
FALLBACK_XHTML = '<p class="sahne">* * *</p>'

ALLOWED_TAGS: frozenset[str] = frozenset(
    {"p", "div", "span", "br", "hr", "b", "i", "em", "strong", "small", "sup", "sub"}
)
TOP_LEVEL_TAGS: frozenset[str] = frozenset({"p", "div", "hr"})
BLOCK_TAGS: frozenset[str] = frozenset({"p", "div", "hr"})
EMPTY_TAGS: frozenset[str] = frozenset({"br", "hr"})
ALLOWED_ATTRS: frozenset[str] = frozenset({"class", "style"})

_WRAP_ROOT = "__sb_root__"
_BLANK_GLYPHS = frozenset("\u2800\u3164\u115f\u1160\uffa0")
_LINE_BREAK_CHARS = frozenset("\r\n\x0b\x0c\x85\u2028\u2029")

_ERR_TAG_MISMATCH = expat.errors.codes[expat.errors.XML_ERROR_TAG_MISMATCH]
_ERR_UNDEFINED_ENTITY = expat.errors.codes[expat.errors.XML_ERROR_UNDEFINED_ENTITY]
_ERR_DUPLICATE_ATTRIBUTE = expat.errors.codes[expat.errors.XML_ERROR_DUPLICATE_ATTRIBUTE]
_ERR_UNCLOSED_TOKEN = expat.errors.codes[expat.errors.XML_ERROR_UNCLOSED_TOKEN]
_ERR_NO_ELEMENTS = expat.errors.codes[expat.errors.XML_ERROR_NO_ELEMENTS]
_ERR_JUNK_AFTER_DOC_ELEMENT = expat.errors.codes[expat.errors.XML_ERROR_JUNK_AFTER_DOC_ELEMENT]
_ERR_MISPLACED_XML_PI = expat.errors.codes[expat.errors.XML_ERROR_MISPLACED_XML_PI]
_ERR_INVALID_TOKEN = expat.errors.codes[expat.errors.XML_ERROR_INVALID_TOKEN]
_ERR_BAD_CHAR_REF = expat.errors.codes[expat.errors.XML_ERROR_BAD_CHAR_REF]


@dataclass(frozen=True)
class SceneBreakError:
    line: int
    message: str

    def format(self) -> str:
        return f"Satır {self.line}: {self.message}"


@dataclass(frozen=True)
class SceneBreakResult:
    xhtml: str | None
    errors: tuple[SceneBreakError, ...] = ()
    risky_chars: tuple[str, ...] = ()
    warning: str = ""

    @property
    def ok(self) -> bool:
        return not self.errors and self.xhtml is not None


def _has_surrogate(text: str) -> bool:
    return any("\ud800" <= ch <= "\udfff" for ch in text)


def _xml_safe(ch: str) -> bool:
    if ch < " ":
        return ch in "\t\n"
    return unicodedata.category(ch) not in ("Cn", "Cs", "Co")


def _is_visible_char(ch: str) -> bool:
    if ch in _BLANK_GLYPHS:
        return False
    return unicodedata.category(ch)[0] in ("L", "N", "P", "S")


def _kindle_warning(visible_text: str) -> tuple[tuple[str, ...], str]:
    risky = tuple(dict.fromkeys(kindle_risky_chars(visible_text)))
    if not risky:
        return (), ""
    return risky, f"Bazı Kindle'larda görünmeyebilir: {' '.join(risky)}"


def clean_text_value(value: str) -> str:
    return "".join(ch for ch in kindle_safe(value) if _xml_safe(ch)).strip()


def validate_text(value: str) -> SceneBreakResult:
    """Validate a single-line plain-text scene break mark without replacing ``⁂``."""
    if _has_surrogate(value):
        return SceneBreakResult(
            xhtml=None,
            errors=(SceneBreakError(1, "Geçersiz Unicode karakteri kullanılamaz."),),
        )
    if any(ch in _LINE_BREAK_CHARS for ch in value):
        return SceneBreakResult(
            xhtml=None,
            errors=(SceneBreakError(1, "Sahne geçişi yazısı tek satır olmalıdır."),),
        )
    cleaned = clean_text_value(value)
    if not cleaned or not any(_is_visible_char(ch) for ch in cleaned):
        return SceneBreakResult(
            xhtml=None,
            errors=(SceneBreakError(1, "Sahne geçişi yazısı boş olamaz; en az bir görünür karakter içermelidir."),),
        )
    if len(cleaned) > MAX_TEXT_LENGTH:
        return SceneBreakResult(
            xhtml=None,
            errors=(SceneBreakError(1, f"Sahne geçişi yazısı en çok {MAX_TEXT_LENGTH} karakter olabilir."),),
        )
    risky, warning = _kindle_warning(cleaned)
    return SceneBreakResult(
        xhtml=f'<p class="sahne">{escape(cleaned)}</p>',
        errors=(),
        risky_chars=risky,
        warning=warning,
    )


def _validate_style_attr(value: str, line: int) -> list[SceneBreakError]:
    errors: list[SceneBreakError] = []
    if "(" in value:
        errors.append(
            SceneBreakError(
                line,
                "'style' içinde '(' kullanılamaz; renk için #884422 gibi yazabilirsiniz.",
            )
        )
    if "\\" in value:
        errors.append(SceneBreakError(line, "'style' içinde ters eğik çizgi (\\) kullanılamaz."))
    if "/*" in value:
        errors.append(SceneBreakError(line, "'style' içinde CSS yorumu (/*) kullanılamaz."))
    if "@" in value:
        errors.append(SceneBreakError(line, "'style' içinde '@' kullanılamaz."))
    return errors


def validate_code(value: str) -> SceneBreakResult:
    """Validate a custom XHTML 1.1 scene break snippet with an explicit allowlist via expat."""
    if len(value) > MAX_CODE_LENGTH:
        return SceneBreakResult(
            xhtml=None,
            errors=(SceneBreakError(1, f"Sahne geçişi kodu en çok {MAX_CODE_LENGTH} karakter olabilir."),),
        )
    if _has_surrogate(value):
        norm_lines = value.replace("\r\n", "\n").replace("\r", "\n")
        first_idx = next(i for i, ch in enumerate(norm_lines) if "\ud800" <= ch <= "\udfff")
        err_line = norm_lines.count("\n", 0, first_idx) + 1
        return SceneBreakResult(
            xhtml=None,
            errors=(SceneBreakError(err_line, "Geçersiz Unicode karakteri kullanılamaz."),),
        )

    normalized = value.replace("\r\n", "\n").replace("\r", "\n").replace("&nbsp;", "&#160;")
    if not normalized.strip():
        return SceneBreakResult(
            xhtml=None,
            errors=(SceneBreakError(1, "Sahne geçişi kodu boş olamaz."),),
        )

    line_count = normalized.count("\n") + 1
    wrapped = f"<{_WRAP_ROOT}>\n{normalized}\n</{_WRAP_ROOT}>"

    stack: list[tuple[str, int]] = []
    errors: list[SceneBreakError] = []
    seen_errors: set[tuple[int, str]] = set()
    visible_chunks: list[str] = []
    has_content = False
    has_top_element = False

    def add_error(line: int, message: str) -> None:
        clamped = min(line_count, max(1, line))
        key = (clamped, message)
        if key not in seen_errors:
            seen_errors.add(key)
            errors.append(SceneBreakError(clamped, message))

    parser = expat.ParserCreate()

    def start_element(name: str, attrs: dict[str, str]) -> None:
        nonlocal has_content, has_top_element
        if not stack and name == _WRAP_ROOT:
            stack.append((_WRAP_ROOT, 0))
            return
        line = parser.CurrentLineNumber - 1
        parent = stack[-1][0] if stack else _WRAP_ROOT
        if name not in ALLOWED_TAGS:
            add_error(line, f"<{name}> etiketine izin verilmiyor.")
        else:
            if parent == _WRAP_ROOT:
                has_top_element = True
                if name not in TOP_LEVEL_TAGS:
                    add_error(line, f"En dışta yalnız <p>, <div> veya <hr> kullanılabilir (<{name}> değil).")
            elif parent in EMPTY_TAGS:
                add_error(line, f"<{parent}> etiketi kendi içinde kapatılmalıdır: <{parent}/> yazın.")
            elif parent in ALLOWED_TAGS and parent != "div" and name in BLOCK_TAGS:
                add_error(line, f"<{name}> etiketi <{parent}> içinde kullanılamaz.")
            if name == "hr":
                has_content = True
            for attr_name, attr_val in attrs.items():
                if attr_name not in ALLOWED_ATTRS:
                    add_error(
                        line,
                        f"'{attr_name}' niteliğine izin verilmiyor; yalnız 'class' ve 'style' kullanılabilir.",
                    )
                elif attr_name == "style":
                    for err in _validate_style_attr(attr_val, line):
                        add_error(err.line, err.message)
        stack.append((name, line))

    def end_element(_name: str) -> None:
        if stack:
            stack.pop()

    def char_data(data: str) -> None:
        nonlocal has_content
        line = parser.CurrentLineNumber - 1
        parent = stack[-1][0] if stack else _WRAP_ROOT
        if parent == _WRAP_ROOT:
            if any(ch not in " \t\r\n" for ch in data):
                add_error(line, "En dışta düz yazı kullanılamaz; metni <p> veya <div> içine alın.")
        elif parent in EMPTY_TAGS:
            if data:
                add_error(line, f"<{parent}> etiketi kendi içinde kapatılmalıdır: <{parent}/> yazın.")
        else:
            visible_chunks.append(data)
            if any(ch == "\u00a0" or _is_visible_char(ch) for ch in data):
                has_content = True

    def comment(_data: str) -> None:
        add_error(parser.CurrentLineNumber - 1, "XML yorumu (<!-- ... -->) kullanılamaz.")

    def start_cdata() -> None:
        add_error(parser.CurrentLineNumber - 1, "CDATA bölümü kullanılamaz.")

    def processing_instruction(_target: str, _data: str) -> None:
        add_error(parser.CurrentLineNumber - 1, "İşlem yönergesi (<?...?>) kullanılamaz.")

    def start_doctype(*_args: object) -> None:
        add_error(parser.CurrentLineNumber - 1, "DOCTYPE bildirimi kullanılamaz.")

    def entity_decl(*_args: object) -> None:
        add_error(parser.CurrentLineNumber - 1, "Varlık bildirimi kullanılamaz.")

    parser.StartElementHandler = start_element
    parser.EndElementHandler = end_element
    parser.CharacterDataHandler = char_data
    parser.CommentHandler = comment
    parser.StartCdataSectionHandler = start_cdata
    parser.ProcessingInstructionHandler = processing_instruction
    parser.StartDoctypeDeclHandler = start_doctype
    parser.EntityDeclHandler = entity_decl
    parser.UnparsedEntityDeclHandler = entity_decl

    try:
        parser.Parse(wrapped, True)
    except expat.ExpatError as exc:
        raw_line = (exc.lineno - 1) if exc.lineno else 1
        if exc.code == _ERR_TAG_MISMATCH:
            if len(stack) > 1 and stack[-1][0] in EMPTY_TAGS:
                open_tag, open_line = stack[-1]
                add_error(open_line, f"<{open_tag}> etiketi kendi içinde kapatılmalıdır: <{open_tag}/> yazın.")
            elif exc.lineno == line_count + 2 and len(stack) > 1:
                open_tag, open_line = stack[-1]
                add_error(open_line, f"<{open_tag}> etiketi kapatılmamış.")
            else:
                add_error(raw_line, "Açılan ve kapanan etiketler uyuşmuyor.")
        elif exc.code == _ERR_UNDEFINED_ENTITY:
            add_error(raw_line, "Tanımsız XML varlığı kullanılamaz.")
        elif exc.code == _ERR_DUPLICATE_ATTRIBUTE:
            add_error(raw_line, "Aynı nitelik bir etikette birden fazla kez kullanılamaz.")
        elif exc.code in (_ERR_UNCLOSED_TOKEN, _ERR_NO_ELEMENTS):
            add_error(raw_line, "Kapanmamış etiket veya eksik XHTML sözdizimi.")
        elif exc.code == _ERR_JUNK_AFTER_DOC_ELEMENT:
            add_error(raw_line, "Geçersiz XHTML yapısı (kök etiket dışında içerik).")
        elif exc.code == _ERR_MISPLACED_XML_PI:
            add_error(raw_line, "XML bildirimi burada kullanılamaz.")
        elif exc.code in (_ERR_INVALID_TOKEN, _ERR_BAD_CHAR_REF):
            add_error(raw_line, "Geçersiz karakter veya etiket biçimi.")
        else:
            add_error(raw_line, "Geçersiz XHTML sözdizimi.")

    if not errors and (not has_top_element or not has_content):
        add_error(1, "Kodda görünür içerik yok (boş etiket veya yalnız <br/> kullanılamaz).")

    if errors:
        return SceneBreakResult(xhtml=None, errors=tuple(errors))

    risky, warning = _kindle_warning("".join(visible_chunks))
    return SceneBreakResult(
        xhtml=normalized.strip(),
        errors=(),
        risky_chars=risky,
        warning=warning,
    )


def validate_scene_break(mark: SceneBreakMark) -> SceneBreakResult:
    if mark.kind == "text":
        return validate_text(mark.value)
    if mark.kind == "code":
        return validate_code(mark.value)
    return SceneBreakResult(
        xhtml=None,
        errors=(SceneBreakError(1, f"Geçersiz sahne geçişi türü: {mark.kind}"),),
    )


def code_nodes(xhtml: str) -> list[str | list[object]]:
    """Build a safe JSON-serializable node tree (only allowed tag names and text,
    with all attributes stripped) so the UI can render code without ``innerHTML``."""
    root: list[str | list[object]] = []
    stack: list[list[str | list[object]]] = [root]
    wrapped = f"<{_WRAP_ROOT}>\n{xhtml}\n</{_WRAP_ROOT}>"
    parser = expat.ParserCreate()

    def start_element(name: str, _attrs: dict[str, str]) -> None:
        if len(stack) == 1 and name == _WRAP_ROOT:
            return
        if name not in ALLOWED_TAGS:
            stack.append([])
            return
        children: list[str | list[object]] = []
        stack[-1].append([name, children])
        stack.append(children)

    def end_element(name: str) -> None:
        if len(stack) > 1:
            stack.pop()

    def char_data(data: str) -> None:
        if len(stack) == 1 and not data.strip():
            return
        parent = stack[-1]
        if parent and isinstance(parent[-1], str):
            parent[-1] += data
        else:
            parent.append(data)

    parser.StartElementHandler = start_element
    parser.EndElementHandler = end_element
    parser.CharacterDataHandler = char_data
    try:
        parser.Parse(wrapped, True)
    except (expat.ExpatError, UnicodeEncodeError):
        return ["* * *"]
    return root or ["* * *"]


def scene_separator_xhtml(
    scene_break_style: str = DEFAULT_SCENE_BREAK_STYLE,
    scene_break: SceneBreakMark | None = None,
    *,
    explicit_symbol: bool,
) -> str:
    """Return XHTML for a scene break. Custom ``scene_break`` applies to both printed
    symbols and empty gaps; if invalid on export, falls back to ``* * *``."""
    if scene_break is not None:
        result = validate_scene_break(scene_break)
        if result.ok and result.xhtml is not None:
            return result.xhtml
        detail = result.errors[0].format() if result.errors else "geçersiz değer"
        log.warning("Geçersiz sahne geçişi (%s), varsayılan '* * *' kullanılıyor: %s", scene_break.kind, detail)
        return FALLBACK_XHTML
    style = scene_break_style if scene_break_style in SCENE_BREAK_STYLES else DEFAULT_SCENE_BREAK_STYLE
    if style == "asterism":
        return '<p class="sahne">⁂</p>'
    if style == "space" and not explicit_symbol:
        return '<p class="sahne-bosluk">&#160;</p>'
    return FALLBACK_XHTML
