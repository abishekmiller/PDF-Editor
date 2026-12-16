"""Edit existing page text: find the line under a point, remove it, and set new text in its place."""
from __future__ import annotations

import math
from dataclasses import dataclass

import pymupdf as fitz

from . import fonts


@dataclass
class TextLine:
    page: int
    bbox: fitz.Rect
    text: str
    origin: fitz.Point
    size: float
    color: tuple[float, float, float]
    font: str
    flags: int
    direction: tuple[float, float]


def _lines(page: fitz.Page):
    data = page.get_text("dict", flags=fitz.TEXT_PRESERVE_WHITESPACE | fitz.TEXT_MEDIABOX_CLIP)
    for block in data["blocks"]:
        if block.get("type") != 0:
            continue
        for line in block["lines"]:
            spans = [s for s in line["spans"] if s["text"].strip()]
            if spans:
                yield line, spans


def line_at(page: fitz.Page, point) -> TextLine | None:
    p = fitz.Point(point)
    best, best_d = None, 1e9
    for line, spans in _lines(page):
        r = fitz.Rect(line["bbox"])
        if r.contains(p):
            d = 0
        else:
            grow = r + (-2, -2, 2, 2)
            if not grow.contains(p):
                continue
            d = 1
        if d < best_d:
            best, best_d = (line, spans), d
    if not best:
        return None
    line, spans = best
    s0 = spans[0]
    text = "".join(s["text"] for s in line["spans"]).strip()
    return TextLine(page.number, fitz.Rect(line["bbox"]), text, fitz.Point(s0["origin"]), s0["size"],
                    fitz.sRGB_to_pdf(s0["color"]), s0["font"], s0["flags"], tuple(line["dir"]))


def lines_in_rect(page: fitz.Page, rect) -> list[TextLine]:
    r = fitz.Rect(rect)
    out = []
    for line, spans in _lines(page):
        if fitz.Rect(line["bbox"]).intersects(r):
            s0 = spans[0]
            out.append(TextLine(page.number, fitz.Rect(line["bbox"]),
                                "".join(s["text"] for s in line["spans"]).strip(), fitz.Point(s0["origin"]),
                                s0["size"], fitz.sRGB_to_pdf(s0["color"]), s0["font"], s0["flags"], tuple(line["dir"])))
    return out


def _remove_area(page: fitz.Page, rect: fitz.Rect) -> None:
    """Delete text in rect without touching images, drawings or other pending redactions."""
    saved = []
    for a in list(page.annots(types=[fitz.PDF_ANNOT_REDACT]) or []):
        saved.append((fitz.Rect(a.rect), a.vertices, a.info))
        page.delete_annot(a)
    page.add_redact_annot(rect, fill=False)
    page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE, graphics=fitz.PDF_REDACT_LINE_ART_NONE)
    for r, verts, info in saved:
        if verts and len(verts) >= 4:
            pts = [fitz.Point(v) for v in verts]
            for i in range(0, len(pts) - 3, 4):
                page.add_redact_annot(fitz.Quad(*pts[i:i + 4]), fill=(0, 0, 0))
        else:
            page.add_redact_annot(r, fill=(0, 0, 0))


def replace_line(page: fitz.Page, line: TextLine, new_text: str, *, size: float | None = None,
                 color=None, family: str | None = None, bold: bool | None = None,
                 italic: bool | None = None, fit_width: bool = False) -> None:
    """Replace a line of existing text. Uses the nearest standard font, or a Unicode
    font for characters outside Latin-1."""
    size = size or line.size
    color = color if color is not None else line.color
    flags = line.flags
    fam = family or fonts.family_of(line.font, flags)
    b = bold if bold is not None else (bool(flags & 16) or "bold" in line.font.lower())
    it = italic if italic is not None else (bool(flags & 2) or "italic" in line.font.lower())
    fontname = fonts.BASE14[fam][(1 if b else 0) + (2 if it else 0)]
    fontfile = None
    if not fonts.is_latin1(new_text):
        fontfile = fonts.unicode_font()
        fontname = "uni"
    # Shrink the removal box a little vertically so neighbouring lines are not clipped.
    r = fitz.Rect(line.bbox)
    pad = r.height * 0.12
    _remove_area(page, fitz.Rect(r.x0 - 0.5, r.y0 + pad, r.x1 + 0.5, r.y1 - pad))
    if not new_text:
        return
    lines = new_text.split("\n")
    # Text direction in unrotated space -> insert_text 'rotate' (multiples of 90, counter-clockwise)
    ang = round(math.degrees(math.atan2(-line.direction[1], line.direction[0])) / 90) * 90 % 360
    if fit_width:
        font = fitz.Font(fontfile=fontfile) if fontfile else fitz.Font(fontname)
        widest = max(font.text_length(l, fontsize=size) for l in lines)
        avail = r.width if ang in (0, 180) else r.height
        if widest > avail > 0:
            size = size * avail / widest
    kw = {"fontfile": fontfile} if fontfile else {}
    page.insert_text(line.origin, lines, fontsize=size, fontname=fontname, color=color, rotate=ang,
                     lineheight=1.2, **kw)
    fonts.ensure_page_fonts(page)


def delete_lines(page: fitz.Page, rect) -> int:
    lines = lines_in_rect(page, rect)
    for ln in lines:
        _remove_area(page, ln.bbox)
    return len(lines)
