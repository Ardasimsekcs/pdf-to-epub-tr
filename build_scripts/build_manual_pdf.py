"""KULLANIM.md dosyasından okunaklı, içindekilerli KULLANIM.pdf üretir.

Kullanım:
    python build_scripts/build_manual_pdf.py [--input KULLANIM.md] [--output KULLANIM.pdf]
"""
from __future__ import annotations

import argparse
import html
import io
import os
import re
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parent.parent

_HEADING_RE = re.compile(r"^(#{1,4})\s+(.+?)\s*$")
_ORDERED_RE = re.compile(r"^\s*(\d+)\.\s+(.+?)\s*$")
_UNORDERED_RE = re.compile(r"^\s*[-*]\s+(.+?)\s*$")
_PLACEHOLDER_RE = re.compile(r"^\[Görsel:\s*(.+?)\]\s*$")
_IMAGE_RE = re.compile(r"^!\[(.*?)\]\((.+?)\)\s*$")
_INLINE_CODE_RE = re.compile(r"`([^`]+)`")
_BOLD_RE = re.compile(r"\*\*([^*]+)\*\*")
_ITALIC_RE = re.compile(r"(?<!\*)\*([^*]+)\*(?!\*)")
_URL_RE = re.compile(r"(https?://[^\s<>)]+)")


@dataclass(frozen=True)
class HeadingEntry:
    level: int
    title: str
    anchor: str


def _format_inline(text: str) -> str:
    """Format inline markdown (code, bold, italic, bare URLs) into escaped HTML."""
    tokens: list[str] = []

    def hold(snippet: str) -> str:
        idx = len(tokens)
        tokens.append(snippet)
        return f"\x00T{idx}\x00"

    def repl_code(match: re.Match[str]) -> str:
        return hold(f"<code>{html.escape(match.group(1))}</code>")

    text = _INLINE_CODE_RE.sub(repl_code, text)
    text = html.escape(text)
    text = _BOLD_RE.sub(r"<b>\1</b>", text)
    text = _ITALIC_RE.sub(r"<i>\1</i>", text)
    text = _URL_RE.sub(r'<a href="\1">\1</a>', text)
    for idx, snippet in enumerate(tokens):
        text = text.replace(f"\x00T{idx}\x00", snippet)
    return text


def _strip_markdown(text: str) -> str:
    text = _INLINE_CODE_RE.sub(r"\1", text)
    text = _BOLD_RE.sub(r"\1", text)
    text = _ITALIC_RE.sub(r"\1", text)
    return text.strip()


@dataclass(frozen=True)
class _KeepRule:
    """When ``anchor`` and ``end_id`` land on different pages, push ``anchor`` to a new page."""

    anchor: str
    end_id: str


def _parse_markdown(md_text: str) -> tuple[str, str, list[HeadingEntry], list[_KeepRule]]:
    """Convert KULLANIM.md to HTML body, document title, TOC headings, and layout keep-rules."""
    lines = md_text.splitlines()
    title = "EPUBArchiver Kullanım Kılavuzu"
    headings: list[HeadingEntry] = []
    rules: list[_KeepRule] = []
    out: list[str] = []

    list_tag: str | None = None
    in_quote = False
    para_lines: list[str] = []
    quote_lines: list[str] = []
    block_idx = 0
    ol_idx = 0
    ol_items: list[str] = []
    ol_owner: str | None = None
    pending_head: str | None = None
    last_head: str | None = None
    prev_h2: str | None = None
    h2_just_seen = False

    def next_id(prefix: str) -> str:
        nonlocal block_idx
        block_idx += 1
        return f"{prefix}-{block_idx}"

    def note_content(elem_id: str) -> None:
        nonlocal pending_head, h2_just_seen
        if pending_head is not None:
            rules.append(_KeepRule(anchor=pending_head, end_id=elem_id))
            pending_head = None
        h2_just_seen = False

    def flush_para() -> None:
        nonlocal para_lines
        if para_lines:
            joined = " ".join(part.strip() for part in para_lines)
            pid = next_id("b")
            out.append(f'<p id="{pid}">{_format_inline(joined)}</p>')
            note_content(pid)
            para_lines = []

    def flush_quote() -> None:
        nonlocal in_quote, quote_lines
        if quote_lines:
            body = "<br/>".join(_format_inline(q) for q in quote_lines)
            qid = next_id("b")
            out.append(f'<blockquote id="{qid}">{body}</blockquote>')
            note_content(qid)
            quote_lines = []
        in_quote = False

    def close_list() -> None:
        nonlocal list_tag, ol_items, ol_owner
        if list_tag is not None:
            if list_tag == "ol" and len(ol_items) >= 2:
                anchor = ol_owner or ol_items[0]
                rules.append(_KeepRule(anchor=anchor, end_id=ol_items[-1]))
            ol_items = []
            ol_owner = None
            out.append(f"</{list_tag}>")
            list_tag = None

    anchor_idx = 0
    for raw in lines:
        stripped = raw.strip()
        if not stripped:
            flush_para()
            flush_quote()
            close_list()
            continue

        if stripped == "---":
            flush_para()
            flush_quote()
            close_list()
            continue

        if stripped.startswith(">"):
            flush_para()
            close_list()
            in_quote = True
            quote_text = stripped[1:].strip()
            if quote_text:
                quote_lines.append(quote_text)
            continue
        if in_quote:
            flush_quote()

        placeholder = _PLACEHOLDER_RE.match(stripped)
        if placeholder:
            flush_para()
            close_list()
            caption = html.escape(placeholder.group(1))
            fid = next_id("b")
            out.append(f'<div id="{fid}" class="figure"><b>[Görsel]</b> {caption}</div>')
            note_content(fid)
            continue

        img_match = _IMAGE_RE.match(stripped)
        if img_match:
            flush_para()
            close_list()
            alt = html.escape(img_match.group(1).strip())
            src = html.escape(img_match.group(2).strip().replace("\\", "/"))
            sid = next_id("shot")
            cap_html = f'<div class="fig-cap">{alt}</div>' if alt else ""
            out.append(f'<div id="{sid}" class="shot"><img src="{src}" alt="{alt}"/>{cap_html}</div>')
            if last_head is not None:
                rules.append(_KeepRule(anchor=last_head, end_id=sid))
            note_content(sid)
            continue

        heading = _HEADING_RE.match(stripped)
        if heading:
            flush_para()
            close_list()
            level = len(heading.group(1))
            raw_title = heading.group(2).strip()
            plain = _strip_markdown(raw_title)
            if level == 1 and not headings:
                title = plain
                continue
            anchor_idx += 1
            anchor = f"h-{anchor_idx}"
            if level in (2, 3):
                headings.append(HeadingEntry(level=level, title=plain, anchor=anchor))
            out.append(f'<h{level} id="{anchor}">{_format_inline(raw_title)}</h{level}>')
            if level == 3 and h2_just_seen and prev_h2 is not None:
                # Keep h2 + immediately following h3 (and its first content) together
                rules.append(_KeepRule(anchor=prev_h2, end_id=anchor))
                pending_head = prev_h2
                last_head = prev_h2
                h2_just_seen = False
            else:
                pending_head = anchor
                last_head = anchor
                prev_h2 = anchor if level == 2 else None
                h2_just_seen = level == 2
            continue

        ordered = _ORDERED_RE.match(raw)
        if ordered:
            flush_para()
            if list_tag != "ol":
                close_list()
                list_tag = "ol"
                ol_idx += 1
                ol_items = []
                ol_owner = last_head
                out.append(f'<ol id="ol-{ol_idx}">')
            lid = next_id("li")
            ol_items.append(lid)
            out.append(f'<li id="{lid}">{_format_inline(ordered.group(2))}</li>')
            note_content(lid)
            continue

        unordered = _UNORDERED_RE.match(raw)
        if unordered:
            flush_para()
            if list_tag != "ul":
                close_list()
                list_tag = "ul"
                out.append("<ul>")
            lid = next_id("li")
            out.append(f'<li id="{lid}">{_format_inline(unordered.group(1))}</li>')
            note_content(lid)
            continue

        close_list()
        para_lines.append(stripped)

    flush_para()
    flush_quote()
    close_list()
    return title, "\n".join(out), headings, rules


def markdown_to_html(md_text: str) -> tuple[str, str, list[HeadingEntry]]:
    """Convert KULLANIM.md to HTML body, document title and heading list for TOC."""
    title, body_html, headings, _ = _parse_markdown(md_text)
    return title, body_html, headings


def _build_toc_html(headings: list[HeadingEntry], page_map: dict[str, int]) -> str:
    rows: list[str] = ['<div class="toc"><h2>İçindekiler</h2><table class="toc-table">']
    for entry in headings:
        if entry.level > 2:
            continue
        pno = page_map.get(entry.anchor)
        pno_text = str(pno) if pno is not None else "—"
        rows.append(
            f'<tr><td class="toc-title"><a href="#{entry.anchor}">{html.escape(entry.title)}</a></td>'
            f'<td class="toc-page">{pno_text}</td></tr>'
        )
    rows.append("</table></div>")
    return "\n".join(rows)


def _font_css(base_dir: Path | None = None) -> tuple[str, pymupdf.Archive | None]:
    archive = pymupdf.Archive()
    has_archive = False
    css = ""
    noto_dir = ROOT / "resources" / "fonts"
    fonts_dir = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    if (noto_dir / "NotoSans-Regular.ttf").is_file():
        archive.add(str(noto_dir))
        has_archive = True
        bold = "NotoSans-Bold.ttf" if (noto_dir / "NotoSans-Bold.ttf").is_file() else "NotoSans-Regular.ttf"
        ital = "NotoSans-Italic.ttf" if (noto_dir / "NotoSans-Italic.ttf").is_file() else "NotoSans-Regular.ttf"
        bita = "NotoSans-BoldItalic.ttf" if (noto_dir / "NotoSans-BoldItalic.ttf").is_file() else bold
        css = f"""
@font-face {{ font-family: "ManualSans"; src: url("NotoSans-Regular.ttf"); font-weight: normal; font-style: normal; }}
@font-face {{ font-family: "ManualSans"; src: url("{bold}"); font-weight: bold; font-style: normal; }}
@font-face {{ font-family: "ManualSans"; src: url("{ital}"); font-weight: normal; font-style: italic; }}
@font-face {{ font-family: "ManualSans"; src: url("{bita}"); font-weight: bold; font-style: italic; }}
"""
    elif (fonts_dir / "segoeui.ttf").is_file():
        archive.add(str(fonts_dir))
        has_archive = True
        css = """
@font-face { font-family: "ManualSans"; src: url("segoeui.ttf"); font-weight: normal; font-style: normal; }
@font-face { font-family: "ManualSans"; src: url("segoeuib.ttf"); font-weight: bold; font-style: normal; }
@font-face { font-family: "ManualSans"; src: url("segoeuii.ttf"); font-weight: normal; font-style: italic; }
@font-face { font-family: "ManualSans"; src: url("segoeuiz.ttf"); font-weight: bold; font-style: italic; }
@font-face { font-family: "ManualMono"; src: url("consola.ttf"); font-weight: normal; font-style: normal; }
"""
    if base_dir is not None and base_dir.is_dir():
        archive.add(str(base_dir))
        has_archive = True
    return css, (archive if has_archive else None)


_BASE_CSS = """
body {
    font-family: "ManualSans", sans-serif;
    font-size: 10.5pt;
    line-height: 1.5;
    color: #1f2328;
}
.cover-title {
    font-size: 22pt;
    font-weight: bold;
    color: #163a5f;
    margin: 0 0 6pt 0;
}
.cover-sub {
    font-size: 10.5pt;
    color: #57606a;
    margin: 0 0 14pt 0;
}
.toc {
    border: 1pt solid #d0d7de;
    padding: 10pt 14pt;
    margin: 0 0 16pt 0;
}
.toc h2 {
    margin: 0 0 8pt 0;
    padding: 0;
    border: none;
    font-size: 13pt;
    color: #163a5f;
}
.toc-table {
    width: 100%;
    border-collapse: collapse;
}
.toc-table td {
    padding: 2.5pt 0;
    border-bottom: 0.5pt dotted #d0d7de;
}
.toc-title a {
    color: #1f2328;
    text-decoration: none;
}
.toc-page {
    text-align: right;
    color: #57606a;
    width: 32pt;
}
h2 {
    font-size: 14.5pt;
    font-weight: bold;
    color: #163a5f;
    margin: 18pt 0 7pt 0;
    padding-bottom: 3pt;
    border-bottom: 1pt solid #d0d7de;
}
h3 {
    font-size: 11.8pt;
    font-weight: bold;
    color: #244b73;
    margin: 13pt 0 5pt 0;
}
h4 {
    font-size: 10.8pt;
    font-weight: bold;
    color: #2c3e50;
    margin: 10pt 0 4pt 0;
}
.page-break {
    page-break-before: always;
}
p {
    margin: 0 0 7pt 0;
}
ol, ul {
    margin: 3pt 0 8pt 16pt;
    padding: 0;
}
li {
    margin: 0 0 4pt 0;
}
code {
    font-family: "ManualMono", monospace;
    font-size: 9.2pt;
    background-color: #f0f3f6;
    padding: 1pt 3pt;
}
blockquote {
    margin: 8pt 0 10pt 0;
    padding: 6pt 10pt;
    border-left: 3pt solid #2a6ea6;
    color: #24292f;
}
.figure {
    margin: 8pt 0 10pt 0;
    padding: 8pt 10pt;
    border: 1pt dashed #8c959f;
    color: #57606a;
    font-size: 9.5pt;
}
.shot {
    text-align: center;
    margin: 8pt 0 12pt 0;
    page-break-inside: avoid;
}
.shot img {
    width: 100%;
    max-width: 100%;
    max-height: 320pt;
    border: 0.75pt solid #d0d7de;
}
.fig-cap {
    font-size: 8.8pt;
    color: #57606a;
    margin-top: 4pt;
    font-style: italic;
}
hr {
    border: none;
    border-top: 0.5pt solid #d8dee4;
    margin: 12pt 0;
}
a {
    color: #1a5fb4;
}
"""


def _render_story(
    html_doc: str,
    css: str,
    archive: pymupdf.Archive | None,
    headings: list[HeadingEntry],
    track_ids: set[str] | None = None,
) -> tuple[bytes, dict[str, int], dict[str, tuple[int, float]]]:
    page_rect = pymupdf.paper_rect("a4")
    content_rect = page_rect + (48, 48, -48, -56)
    wanted_anchors = {h.anchor for h in headings}
    all_tracked = wanted_anchors | (track_ids or set())
    page_map: dict[str, int] = {}
    elem_pos: dict[str, tuple[int, float]] = {}
    current_page_no = 0

    def record_position(pos: object) -> None:
        anchor = getattr(pos, "id", None)
        if not anchor or anchor not in all_tracked:
            return
        if anchor in wanted_anchors and anchor not in page_map:
            page_map[anchor] = current_page_no
        if anchor not in elem_pos:
            rect = getattr(pos, "rect", None)
            y0 = float(rect[1]) if rect is not None else 0.0
            elem_pos[anchor] = (current_page_no, y0)

    story = pymupdf.Story(html=html_doc, user_css=css, archive=archive)
    buf = io.BytesIO()
    writer = pymupdf.DocumentWriter(buf)
    while True:
        current_page_no += 1
        dev = writer.begin_page(page_rect)
        more, _ = story.place(content_rect)
        story.element_positions(record_position)
        story.draw(dev)
        writer.end_page()
        if not more:
            break
    writer.close()
    raw_pdf = buf.getvalue()

    doc = pymupdf.open(stream=raw_pdf, filetype="pdf")
    total_pages = len(doc)
    fonts_dir = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    segoe = fonts_dir / "segoeui.ttf"
    footer_fontname = "f_segoe" if segoe.is_file() else "helv"
    footer_fontfile = str(segoe) if segoe.is_file() else None
    footer_title = "EPUBArchiver Kullanım Kılavuzu" if segoe.is_file() else "EPUBArchiver Kullanim Kilavuzu"

    for idx, page in enumerate(doc, start=1):
        footer_y = page_rect.height - 28
        page.draw_line(
            pymupdf.Point(48, footer_y - 10),
            pymupdf.Point(page_rect.width - 48, footer_y - 10),
            color=(0.82, 0.85, 0.88),
            width=0.5,
        )
        page.insert_text(
            pymupdf.Point(48, footer_y),
            footer_title,
            fontsize=8.5,
            fontname=footer_fontname,
            fontfile=footer_fontfile,
            color=(0.42, 0.46, 0.50),
        )
        right_label = f"{idx} / {total_pages}"
        page.insert_text(
            pymupdf.Point(page_rect.width - 48 - len(right_label) * 4.5, footer_y),
            right_label,
            fontsize=8.5,
            fontname=footer_fontname,
            fontfile=footer_fontfile,
            color=(0.42, 0.46, 0.50),
        )

    for h in headings:
        if h.anchor not in page_map:
            page_map[h.anchor] = 1

    toc = [[h.level - 1, h.title, page_map.get(h.anchor, 1)] for h in headings if h.level in (2, 3)]
    if toc:
        doc.set_toc(toc)

    try:
        doc.subset_fonts()
    except Exception:
        pass

    pdf_bytes = doc.tobytes(deflate=True, garbage=4)
    doc.close()
    return pdf_bytes, page_map, elem_pos


def _apply_page_breaks(body_html: str, break_before: set[str]) -> str:
    if not break_before:
        return body_html
    result = body_html
    for elem_id in break_before:
        result = result.replace(f' id="{elem_id}"', f' id="{elem_id}" class="page-break"', 1)
    return result


def build_manual_pdf(source: Path = ROOT / "KULLANIM.md", output: Path = ROOT / "KULLANIM.pdf") -> Path:
    """Render ``KULLANIM.md`` into an indexed, readable ``KULLANIM.pdf`` atomically."""
    source = Path(source).resolve()
    output = Path(output).resolve()
    if not source.is_file():
        raise FileNotFoundError(f"Kullanım kılavuzu bulunamadı: {source}")

    md_text = source.read_text(encoding="utf-8")
    title, body_html, headings, rules = _parse_markdown(md_text)
    font_css, archive = _font_css(source.parent)
    css = font_css + _BASE_CSS
    track_ids = {r.anchor for r in rules} | {r.end_id for r in rules}

    def compose(page_map: dict[str, int], break_before: set[str]) -> str:
        toc_html = _build_toc_html(headings, page_map)
        body = _apply_page_breaks(body_html, break_before)
        return (
            "<!DOCTYPE html><html><head><meta charset='utf-8'/></head><body>"
            f'<div class="cover-title">{html.escape(title)}</div>'
            '<div class="cover-sub">Türkçe PDF → EPUB Dönüştürücü · Son Kullanıcı Rehberi</div>'
            f"{toc_html}"
            f"{body}"
            "</body></html>"
        )

    # Iteratively push headings/steps/images that split across a page boundary to a fresh page.
    break_before: set[str] = set()
    page_map: dict[str, int] = {}
    for _ in range(12):
        _, page_map, elem_pos = _render_story(compose(page_map, break_before), css, archive, headings, track_ids)
        added = False
        for rule in rules:
            if rule.anchor in break_before:
                continue
            start = elem_pos.get(rule.anchor)
            end = elem_pos.get(rule.end_id)
            if start is None or end is None:
                continue
            if start[0] != end[0] and start[1] > 80.0:
                break_before.add(rule.anchor)
                added = True
                break
        if not added:
            break

    pdf_bytes, _, _ = _render_story(compose(page_map, break_before), css, archive, headings, track_ids)

    output.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(dir=output.parent, prefix=".manual-", suffix=".tmp", delete=False) as handle:
            tmp_path = Path(handle.name)
            handle.write(pdf_bytes)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, output)
    except BaseException:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise
    return output


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="KULLANIM.md dosyasından KULLANIM.pdf üretir.")
    parser.add_argument("--input", type=Path, default=ROOT / "KULLANIM.md", help="Kaynak Markdown dosyası")
    parser.add_argument("--output", type=Path, default=ROOT / "KULLANIM.pdf", help="Hedef PDF dosyası")
    args = parser.parse_args(argv)
    out = build_manual_pdf(args.input, args.output)
    print(f"Kılavuz PDF oluşturuldu: {out} ({out.stat().st_size:,} bayt)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
