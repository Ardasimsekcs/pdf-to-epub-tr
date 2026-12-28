from __future__ import annotations

import os
import tempfile
import unicodedata
import zipfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

from .epub_template import EpubTemplate, render_template_body, split_chapter_title
from .models import DEFAULT_SCENE_BREAK_STYLE, Metadata, Project, SceneBreakMark, Style
from .scene_break import scene_separator_xhtml
from .text_flow import Block, Document, Run, Section
from .turkish import kindle_safe, tr_upper

_XHTML_DOCTYPE = '<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.1//EN" "http://www.w3.org/TR/xhtml11/DTD/xhtml11.dtd">'
_NCX_DOCTYPE = '<!DOCTYPE ncx PUBLIC "-//NISO//DTD ncx 2005-1//EN" "http://www.daisy.org/z3986/2005/ncx-2005-1.dtd">'
_KINDLE_REPLACEMENTS = {"⁂": "* * *"}
_START_TITLE = "Başlangıç"

CSS = """p {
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
h1, h2 {
  text-align: center;
  margin: 2em 0 1.5em 0;
  font-weight: bold;
}
h1 {
  font-size: 1.6em;
}
h2 {
  font-size: 1.3em;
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

CONTAINER = """<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>
"""


@dataclass
class _Chapter:
    file: str
    id: str
    title: str
    level: int
    section: Section


def clean_text(text: str) -> str:
    text = kindle_safe(text)
    for old, new in _KINDLE_REPLACEMENTS.items():
        text = text.replace(old, new)
    return "".join(ch for ch in text if _xml_safe(ch))


def _xml_safe(ch: str) -> bool:
    """Unassigned, surrogate, private-use and C0 control characters are invalid XML or
    unrenderable on Kindle; OCR and text layers occasionally emit them."""
    if ch < " ":
        return ch in "\t\n"
    return unicodedata.category(ch) not in ("Cn", "Cs", "Co")


def _run_xhtml(run: Run) -> str:
    text = escape(clean_text(run.text))
    if run.style is Style.ITALIC:
        return f"<i>{text}</i>"
    if run.style is Style.BOLD:
        return f"<b>{text}</b>"
    if run.style is Style.BOLD_ITALIC:
        return f"<b><i>{text}</i></b>"
    return text


def _runs_xhtml(runs: list[Run]) -> str:
    return " ".join(_run_xhtml(run) for run in runs if run.text)


def _blocks_xhtml(
    blocks: list[Block],
    scene_break_style: str = DEFAULT_SCENE_BREAK_STYLE,
    scene_break: SceneBreakMark | None = None,
) -> list[str]:
    """Emit visible, Kindle-safe scene breaks between paragraphs.

    Empty ``<p></p>`` and ``margin-top`` alone are dropped by Kindle at page breaks,
    so every mid-section ``gap`` emits either a visible symbol (``* * *`` / ``⁂``) or
    a non-breaking space spacer (``&#160;``) before the unindented ``<p class="ara">``.
    Leading and trailing gaps are ignored.
    """
    parts: list[str] = []
    pending_gap = False
    after_scene = False
    for block in blocks:
        if block.kind == "gap":
            if parts and not after_scene:
                pending_gap = True
        elif block.kind == "scene":
            parts.append(scene_separator_xhtml(scene_break_style, scene_break, explicit_symbol=True))
            pending_gap = False
            after_scene = True
        elif block.runs:
            if pending_gap:
                parts.append(scene_separator_xhtml(scene_break_style, scene_break, explicit_symbol=False))
                pending_gap = False
                after_scene = True
            opening = '<p class="ara">' if after_scene else "<p>"
            parts.append(f"{opening}{_runs_xhtml(block.runs)}</p>")
            after_scene = False
    return parts


def _xhtml_page(title: str, body: str) -> str:
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        f"{_XHTML_DOCTYPE}\n"
        '<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="tr">\n'
        "<head>\n"
        '  <meta http-equiv="Content-Type" content="application/xhtml+xml; charset=utf-8" />\n'
        f"  <title>{escape(clean_text(title))}</title>\n"
        '  <link rel="stylesheet" type="text/css" href="stil.css" />\n'
        "</head>\n"
        f"<body>\n{body}\n</body>\n"
        "</html>\n"
    )


def _is_part_section(section: Section) -> bool:
    return section.level == 1 and any(
        "KISIM" in tr_upper("".join(r.text for r in ln)) for ln in section.title_lines
    )


def section_xhtml(
    section: Section,
    title: str,
    *,
    scene_break_style: str = DEFAULT_SCENE_BREAK_STYLE,
    scene_break: SceneBreakMark | None = None,
    template: EpubTemplate | None = None,
    metadata: Metadata | None = None,
    part_title: str = "",
) -> str:
    is_part = _is_part_section(section)
    if template is not None:
        snippet = template.part_xhtml if is_part else template.xhtml
        if snippet.strip():
            content_xhtml = "\n".join(
                _blocks_xhtml(section.blocks, scene_break_style=scene_break_style, scene_break=scene_break)
            )
            bolum_no, bolum_no_yazi, bolum_adi = split_chapter_title(clean_text(title))
            body = render_template_body(
                snippet,
                bolum_no=bolum_no,
                bolum_no_yazi=bolum_no_yazi,
                bolum_adi=bolum_adi,
                kisim_adi=clean_text(part_title),
                icerik_xhtml=content_xhtml,
                kitap_adi=clean_text(metadata.title if metadata else ""),
                yazar=clean_text(metadata.author if metadata else ""),
            )
            return _xhtml_page(title, body)

    parts: list[str] = []
    if section.title_lines:
        tag = "h1" if is_part else "h2"
        heading = "<br />".join(_runs_xhtml(line) for line in section.title_lines)
        parts.append(f'<{tag} id="baslik">{heading}</{tag}>')
    parts += _blocks_xhtml(section.blocks, scene_break_style=scene_break_style, scene_break=scene_break)
    return _xhtml_page(title, "\n".join(parts))


def preview_samples(project: Project | None) -> list[tuple[str, Section, str]]:
    """Build lightweight preview sections: ``(label, Section, part_title)``."""
    samples: list[tuple[str, Section, str]] = []
    if project is not None and project.chapters:
        current_part = ""
        for ch in project.chapters[:30]:
            is_part = ch.level == 1 and "KISIM" in tr_upper(ch.title)
            part_for_ch = "" if is_part else current_part
            if is_part:
                current_part = ch.title
            blocks: list[Block] = []
            # Grab first few body lines from the chapter's starting page for a quick preview
            start_page = next(
                (pg for pg in project.pages if any(ln.id == ch.start_line_id for ln in pg.lines)),
                None,
            )
            if start_page is not None:
                after = False
                collected: list[str] = []
                for ln in start_page.lines:
                    if ln.id == ch.start_line_id:
                        after = True
                        continue
                    if after and ln.words:
                        collected.append(ln.plain_text())
                        if len(collected) >= 6:
                            break
                if collected:
                    mid = max(1, len(collected) // 2)
                    blocks.append(Block("paragraph", [Run(" ".join(collected[:mid]))]))
                    if collected[mid:]:
                        blocks.append(Block("paragraph", [Run(" ".join(collected[mid:]))]))
            if not blocks:
                blocks = [
                    Block("paragraph", [Run("Karanlık koridorun ucunda soluk bir ışık belirdi. Adımlarını yavaşlattı.")]),
                    Block("gap"),
                    Block("paragraph", [Run("Ertesi sabah rüzgâr dinmişti; şehir yeni bir güne uyanıyordu.")]),
                ]
            title_lines = [[Run(part.strip())] for part in ch.title.split("—") if part.strip()] or [[Run(ch.title)]]
            sec = Section(title=ch.title, title_lines=title_lines, level=ch.level, blocks=blocks)
            samples.append((ch.title, sec, part_for_ch))
    if not samples:
        part_sec = Section(
            title="1. KISIM — BOYUNDURUK",
            title_lines=[[Run("1. KISIM")], [Run("BOYUNDURUK")]],
            level=1,
            blocks=[Block("paragraph", [Run("“Gökyüzü demirden, yer ise kızıldı.”", Style.ITALIC)])],
        )
        ch_sec = Section(
            title="3 — DEFNE",
            title_lines=[[Run("3")], [Run("DEFNE")]],
            level=2,
            blocks=[
                Block("paragraph", [Run("İlk paragraf burada başlar. Rüzgâr vadiden aşağı doğru uğulduyordu.")]),
                Block("gap"),
                Block("paragraph", [Run("Sahne geçişinden sonraki yeni paragraf girintisiz başlar.")]),
            ],
        )
        samples.append(("3 — DEFNE (örnek bölüm)", ch_sec, "1. KISIM — BOYUNDURUK"))
        samples.append(("1. KISIM — BOYUNDURUK (örnek kısım)", part_sec, ""))
    return samples


_SCENE_BREAK_PREVIEW = Section(
    title="Örnek",
    title_lines=[],
    level=2,
    blocks=[
        Block("paragraph", [Run("Karanlık koridorun ucunda soluk bir ışık belirdi. Adımlarını yavaşlatıp dinledi.")]),
        Block("gap"),
        Block("paragraph", [Run("Ertesi sabah rüzgâr dinmişti; şehir yeni bir güne uyanıyordu.")]),
    ],
)


def preview_html(
    section: Section,
    template: EpubTemplate,
    metadata: Metadata,
    part_title: str,
    scene_break_style: str,
    scene_break: SceneBreakMark | None = None,
) -> str:
    """One section with its style sheet inside, to be looked at in the program."""
    xhtml = section_xhtml(
        section,
        section.title,
        scene_break_style=scene_break_style,
        scene_break=scene_break,
        template=None if template.is_default else template,
        metadata=metadata,
        part_title=part_title,
    )
    body = xhtml[xhtml.index("<body>") + 6 : xhtml.rindex("</body>")]
    return f"<html><head><style>{template.css if template.css.strip() else CSS}</style></head><body>{body}</body></html>"


def scene_break_preview_html(
    template: EpubTemplate,
    metadata: Metadata,
    scene_break_style: str,
    scene_break: SceneBreakMark | None = None,
) -> str:
    """Preview HTML for the scene-break dialog: two paragraphs and a break styled with
    the book's template CSS."""
    css_only = EpubTemplate(css=template.css) if template.css.strip() else EpubTemplate()
    return preview_html(_SCENE_BREAK_PREVIEW, css_only, metadata, "", scene_break_style, scene_break)


def _cover_xhtml(title: str) -> str:
    body = f'<div class="kapak"><img src="kapak.jpg" alt={quoteattr(clean_text(title))} /></div>'
    return _xhtml_page(title, body)


def _chapters(document: Document) -> list[_Chapter]:
    result: list[_Chapter] = []
    for i, section in enumerate(document.sections, start=1):
        title = clean_text(section.title or _START_TITLE)
        result.append(_Chapter(f"bolum_{i:03d}.xhtml", f"bolum_{i:03d}", title, max(1, section.level), section))
    return result


def opf(metadata: Metadata, chapters: list[_Chapter], has_cover: bool) -> str:
    title = escape(clean_text(metadata.title or "Adsız"))
    creator = f'\n    <dc:creator opf:role="aut">{escape(clean_text(metadata.author))}</dc:creator>' if metadata.author else ""
    cover_meta = '\n    <meta name="cover" content="kapak-resmi" />' if has_cover else ""
    manifest = [
        '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml" />',
        '<item id="stil" href="stil.css" media-type="text/css" />',
    ]
    spine: list[str] = []
    guide: list[str] = []
    if has_cover:
        manifest += [
            '<item id="kapak-resmi" href="kapak.jpg" media-type="image/jpeg" />',
            '<item id="kapak" href="kapak.xhtml" media-type="application/xhtml+xml" />',
        ]
        spine.append('<itemref idref="kapak" linear="no" />')
        guide.append('<reference type="cover" title="Kapak" href="kapak.xhtml" />')
    for chapter in chapters:
        manifest.append(f'<item id="{chapter.id}" href="{chapter.file}" media-type="application/xhtml+xml" />')
        spine.append(f'<itemref idref="{chapter.id}" />')
    if chapters:
        guide.append(f'<reference type="text" title="Metin" href="{chapters[0].file}" />')
    nl = "\n    "
    guide_xml = f"  <guide>\n    {nl.join(guide)}\n  </guide>\n" if guide else ""
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<package xmlns="http://www.idpf.org/2007/opf" version="2.0" unique-identifier="BookId">\n'
        '  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:opf="http://www.idpf.org/2007/opf">\n'
        f"    <dc:title>{title}</dc:title>{creator}\n"
        f"    <dc:language>{escape(metadata.language or 'tr')}</dc:language>\n"
        f'    <dc:identifier id="BookId" opf:scheme="UUID">urn:uuid:{escape(metadata.uuid)}</dc:identifier>\n'
        f"    <dc:date>{date.today().isoformat()}</dc:date>{cover_meta}\n"
        "  </metadata>\n"
        f"  <manifest>\n    {nl.join(manifest)}\n  </manifest>\n"
        f'  <spine toc="ncx">\n    {nl.join(spine)}\n  </spine>\n'
        f"{guide_xml}"
        "</package>\n"
    )


@dataclass
class _NavNode:
    chapter: _Chapter
    children: list[_NavNode]


def _nav_tree(chapters: list[_Chapter]) -> list[_NavNode]:
    """A level-2 chapter goes under the nearest preceding part (a titled level-1
    section); the untitled opening section is never a parent."""
    roots: list[_NavNode] = []
    for chapter in chapters:
        node = _NavNode(chapter, [])
        parent = roots[-1].chapter if roots else None
        if chapter.level > 1 and parent is not None and parent.level == 1 and parent.section.title_lines:
            roots[-1].children.append(node)
        else:
            roots.append(node)
    return roots


def _nav_points(nodes: list[_NavNode], counter: list[int], indent: str) -> list[str]:
    lines: list[str] = []
    for node in nodes:
        counter[0] += 1
        order = counter[0]
        lines.append(f'{indent}<navPoint id="nav_{order:03d}" playOrder="{order}">')
        lines.append(f"{indent}  <navLabel><text>{escape(node.chapter.title)}</text></navLabel>")
        lines.append(f'{indent}  <content src="{node.chapter.file}" />')
        lines += _nav_points(node.children, counter, indent + "  ")
        lines.append(f"{indent}</navPoint>")
    return lines


def ncx(metadata: Metadata, chapters: list[_Chapter]) -> str:
    tree = _nav_tree(chapters)
    depth = 2 if any(node.children for node in tree) else 1
    body = "\n".join(_nav_points(tree, [0], "    "))
    title = escape(clean_text(metadata.title or "Adsız"))
    uid = escape(metadata.uuid)
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        f"{_NCX_DOCTYPE}\n"
        '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1" xml:lang="tr">\n'
        "  <head>\n"
        f'    <meta name="dtb:uid" content="urn:uuid:{uid}" />\n'
        f'    <meta name="dtb:depth" content="{depth}" />\n'
        '    <meta name="dtb:totalPageCount" content="0" />\n'
        '    <meta name="dtb:maxPageNumber" content="0" />\n'
        "  </head>\n"
        f"  <docTitle><text>{title}</text></docTitle>\n"
        f"  <navMap>\n{body}\n  </navMap>\n"
        "</ncx>\n"
    )


def build_epub(
    document: Document,
    metadata: Metadata,
    output: Path,
    cover: bytes | None = None,
    *,
    scene_break_style: str = DEFAULT_SCENE_BREAK_STYLE,
    scene_break: SceneBreakMark | None = None,
    template: EpubTemplate | None = None,
) -> Path:
    """Write an EPUB 2.0.1 file; ``mimetype`` is first and stored, the rest deflated.
    The archive is written to a temporary file and swapped in, so a failed export never
    leaves a half-written book behind."""
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    chapters = _chapters(document)
    css_text = template.css if (template is not None and template.css.strip()) else CSS
    files: list[tuple[str, bytes]] = [
        ("META-INF/container.xml", CONTAINER.encode("utf-8")),
        ("OEBPS/content.opf", opf(metadata, chapters, cover is not None).encode("utf-8")),
        ("OEBPS/toc.ncx", ncx(metadata, chapters).encode("utf-8")),
        ("OEBPS/stil.css", css_text.encode("utf-8")),
    ]
    if cover is not None:
        files += [("OEBPS/kapak.jpg", cover), ("OEBPS/kapak.xhtml", _cover_xhtml(metadata.title or "Kapak").encode("utf-8"))]
    current_part = ""
    for chapter in chapters:
        is_part = _is_part_section(chapter.section)
        if is_part:
            current_part = chapter.title
            part_for_section = ""
        else:
            part_for_section = current_part
        files.append(
            (
                f"OEBPS/{chapter.file}",
                section_xhtml(
                    chapter.section,
                    chapter.title,
                    scene_break_style=scene_break_style,
                    scene_break=scene_break,
                    template=template,
                    metadata=metadata,
                    part_title=part_for_section,
                ).encode("utf-8"),
            )
        )
    fd, tmp_name = tempfile.mkstemp(prefix=output.name + ".", suffix=".tmp", dir=output.parent)
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        with zipfile.ZipFile(tmp, "w") as archive:
            archive.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip", compress_type=zipfile.ZIP_STORED)
            for name, data in files:
                archive.writestr(name, data, compress_type=zipfile.ZIP_DEFLATED)
        os.replace(tmp, output)
    finally:
        tmp.unlink(missing_ok=True)
    return output
