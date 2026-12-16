"""Annotations, markup, stamps, images and redaction.

All coordinates are in PyMuPDF's *unrotated* page space (origin top-left of the MediaBox).
The viewer converts screen positions with page.derotation_matrix before calling these.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, Sequence

import pymupdf as fitz

from .fonts import ensure_page_fonts

Color = tuple[float, float, float]

STAMPS = ["Approved", "AsIs", "Confidential", "Departmental", "Experimental", "Expired", "Final",
          "ForComment", "ForPublicRelease", "NotApproved", "NotForPublicRelease", "Sold",
          "TopSecret", "Draft"]

REDACTION_PATTERNS = {
    "Email addresses": r"[\w.+-]+@[\w-]+\.[\w.-]+",
    "Phone numbers": r"(?:\+?\d{1,3}[\s.-]?)?(?:\(\d{2,4}\)|\d{2,4})[\s.-]?\d{3,4}[\s.-]?\d{3,4}",
    "SSN (US Social Security numbers)": r"\b\d{3}-\d{2}-\d{4}\b",
    "Credit card numbers": r"\b(?:\d[ -]?){13,16}\b",
    "IBAN": r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,4})?\b",
    "Dates": r"\b(?:\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}|\d{4}-\d{2}-\d{2})\b",
    "URLs": r"https?://\S+",
}

MARKUP = {"highlight": "add_highlight_annot", "underline": "add_underline_annot",
          "strikeout": "add_strikeout_annot", "squiggly": "add_squiggly_annot"}

# Annotation types the "comments" list shows (skip links, widgets, popups).
COMMENT_TYPES = {fitz.PDF_ANNOT_TEXT, fitz.PDF_ANNOT_FREE_TEXT, fitz.PDF_ANNOT_LINE, fitz.PDF_ANNOT_SQUARE,
                 fitz.PDF_ANNOT_CIRCLE, fitz.PDF_ANNOT_POLYGON, fitz.PDF_ANNOT_POLY_LINE,
                 fitz.PDF_ANNOT_HIGHLIGHT, fitz.PDF_ANNOT_UNDERLINE, fitz.PDF_ANNOT_SQUIGGLY,
                 fitz.PDF_ANNOT_STRIKE_OUT, fitz.PDF_ANNOT_STAMP, fitz.PDF_ANNOT_CARET, fitz.PDF_ANNOT_INK,
                 fitz.PDF_ANNOT_FILE_ATTACHMENT, fitz.PDF_ANNOT_REDACT, fitz.PDF_ANNOT_SOUND}


@dataclass
class Style:
    color: Color = (0.78, 0.22, 0.12)
    fill: Color | None = None
    width: float = 2.0
    opacity: float = 1.0
    fontsize: float = 12.0
    author: str = ""


def _finish(annot: fitz.Annot, style: Style, stroke=True) -> fitz.Annot:
    if stroke:
        annot.set_colors(stroke=style.color, fill=style.fill)
        annot.set_border(width=style.width)
    if style.opacity < 1:
        annot.set_opacity(style.opacity)
    if style.author:
        annot.set_info(title=style.author)
    annot.update()
    return annot


# ---------- shapes ----------
def add_rect(page: fitz.Page, rect, style: Style) -> fitz.Annot:
    return _finish(page.add_rect_annot(fitz.Rect(rect)), style)


def add_ellipse(page: fitz.Page, rect, style: Style) -> fitz.Annot:
    return _finish(page.add_circle_annot(fitz.Rect(rect)), style)


def add_line(page: fitz.Page, p1, p2, style: Style, arrow: bool = False) -> fitz.Annot:
    a = page.add_line_annot(fitz.Point(p1), fitz.Point(p2))
    if arrow:
        a.set_line_ends(fitz.PDF_ANNOT_LE_NONE, fitz.PDF_ANNOT_LE_OPEN_ARROW)
    return _finish(a, style)


def add_ink(page: fitz.Page, strokes: Sequence[Sequence[tuple[float, float]]], style: Style) -> fitz.Annot:
    return _finish(page.add_ink_annot([list(map(tuple, s)) for s in strokes]), style)


def add_polygon(page: fitz.Page, points, style: Style, closed=True) -> fitz.Annot:
    a = page.add_polygon_annot(points) if closed else page.add_polyline_annot(points)
    return _finish(a, style)


# ---------- text ----------
def add_textbox(page: fitz.Page, rect, text: str, style: Style, border: bool = False) -> fitz.Annot:
    a = page.add_freetext_annot(
        fitz.Rect(rect), text, fontsize=style.fontsize, fontname="helv", text_color=style.color,
        fill_color=style.fill, border_color=style.color if border else None,
        border_width=1 if border else 0, opacity=style.opacity, rotate=page.rotation)
    if style.author:
        a.set_info(title=style.author)
        a.update()
    return a


def add_note(page: fitz.Page, point, text: str, style: Style, icon: str = "Comment") -> fitz.Annot:
    a = page.add_text_annot(fitz.Point(point), text, icon=icon)
    a.set_colors(stroke=style.color)
    if style.author:
        a.set_info(title=style.author)
    a.update()
    return a


def add_stamp(page: fitz.Page, rect, kind: str, style: Style) -> fitz.Annot:
    a = page.add_stamp_annot(fitz.Rect(rect), stamp=STAMPS.index(kind))
    if style.author:
        a.set_info(title=style.author)
    if style.opacity < 1:
        a.set_opacity(style.opacity)
    a.update()
    return a


def add_plain_text(page: fitz.Page, point, text: str, fontsize: float, color: Color,
                   fontname: str = "helv", fontfile: str | None = None) -> None:
    """Write real page text (not an annotation), upright on rotated pages."""
    kw = {"fontfile": fontfile, "fontname": "uni" if fontfile else fontname}
    page.insert_text(fitz.Point(point), text, fontsize=fontsize, color=color, rotate=page.rotation, **kw)
    ensure_page_fonts(page)


def add_image(page: fitz.Page, rect, data: bytes, keep_proportion: bool = True, overlay: bool = True) -> int:
    return page.insert_image(fitz.Rect(rect), stream=data, keep_proportion=keep_proportion,
                             overlay=overlay, rotate=-page.rotation % 360 if page.rotation else 0)


def add_attachment(page: fitz.Page, point, data: bytes, filename: str, desc: str = "") -> fitz.Annot:
    return page.add_file_annot(fitz.Point(point), data, filename, desc=desc)


def add_link(page: fitz.Page, rect, uri: str | None = None, target_page: int | None = None) -> None:
    if uri:
        page.insert_link({"kind": fitz.LINK_URI, "from": fitz.Rect(rect), "uri": uri})
    elif target_page is not None:
        page.insert_link({"kind": fitz.LINK_GOTO, "from": fitz.Rect(rect), "page": target_page,
                          "to": fitz.Point(0, 0)})


# ---------- markup on text ----------
def words_in_rect(page: fitz.Page, rect) -> list[tuple]:
    r = fitz.Rect(rect)
    return [w for w in page.get_text("words", sort=True) if fitz.Rect(w[:4]).intersects(r)]


def line_rects(words: Iterable[tuple]) -> list[fitz.Rect]:
    """Merge words into one rectangle per text line."""
    lines: dict[tuple[int, int], fitz.Rect] = {}
    for w in words:
        key = (w[5], w[6])
        r = fitz.Rect(w[:4])
        lines[key] = lines[key] | r if key in lines else r
    return list(lines.values())


def selected_text(page: fitz.Page, rect) -> str:
    out, last = [], None
    for w in words_in_rect(page, rect):
        key = (w[5], w[6])
        if last is not None and key != last:
            out.append("\n")
        elif out:
            out.append(" ")
        out.append(w[4])
        last = key
    return "".join(out)


def add_markup(page: fitz.Page, rect, kind: str, style: Style) -> fitz.Annot | None:
    """Highlight / underline / strike out the text inside rect (falls back to the area itself)."""
    rects = line_rects(words_in_rect(page, rect))
    fn = getattr(page, MARKUP[kind])
    a = fn(quads=[r.quad for r in rects]) if rects else (fn(fitz.Rect(rect)) if kind == "highlight" else None)
    if a is None:
        return None
    a.set_colors(stroke=style.color)
    if style.author:
        a.set_info(title=style.author)
    if style.opacity < 1:
        a.set_opacity(style.opacity)
    a.update()
    return a


def markup_quads(page: fitz.Page, quads, kind: str, style: Style) -> fitz.Annot:
    a = getattr(page, MARKUP[kind])(quads=quads)
    a.set_colors(stroke=style.color)
    if style.author:
        a.set_info(title=style.author)
    a.update()
    return a


# ---------- selection / editing ----------
def hit_test(page: fitz.Page, point, tolerance: float = 3) -> fitz.Annot | None:
    p = fitz.Point(point)
    best = None
    for a in page.annots() or []:
        if a.type[0] in (fitz.PDF_ANNOT_POPUP, fitz.PDF_ANNOT_LINK, fitz.PDF_ANNOT_WIDGET):
            continue
        r = fitz.Rect(a.rect) + (-tolerance, -tolerance, tolerance, tolerance)
        if r.contains(p):
            best = a          # last one is on top
    return best


def get_annot(page: fitz.Page, xref: int) -> fitz.Annot | None:
    for a in page.annots() or []:
        if a.xref == xref:
            return a
    return None


def move_annot(page: fitz.Page, xref: int, dx: float, dy: float) -> int:
    """Move an annotation; returns its (possibly new) xref."""
    a = get_annot(page, xref)
    if a is None:
        return xref
    t = a.type[0]
    if t in (fitz.PDF_ANNOT_INK, fitz.PDF_ANNOT_LINE, fitz.PDF_ANNOT_POLYGON, fitz.PDF_ANNOT_POLY_LINE,
             fitz.PDF_ANNOT_HIGHLIGHT, fitz.PDF_ANNOT_UNDERLINE, fitz.PDF_ANNOT_STRIKE_OUT, fitz.PDF_ANNOT_SQUIGGLY):
        return _recreate_shifted(page, a, dx, dy)
    a.set_rect(fitz.Rect(a.rect) + (dx, dy, dx, dy))
    a.update()
    return a.xref


def resize_annot(page: fitz.Page, xref: int, rect) -> None:
    a = get_annot(page, xref)
    if a and a.type[0] in (fitz.PDF_ANNOT_SQUARE, fitz.PDF_ANNOT_CIRCLE, fitz.PDF_ANNOT_FREE_TEXT,
                           fitz.PDF_ANNOT_STAMP, fitz.PDF_ANNOT_REDACT):
        a.set_rect(fitz.Rect(rect))
        a.update()


def _recreate_shifted(page: fitz.Page, a: fitz.Annot, dx: float, dy: float) -> int:
    t = a.type[0]
    info, colors, border, opacity = a.info, a.colors, a.border, a.opacity
    verts = a.vertices
    page.delete_annot(a)
    if t == fitz.PDF_ANNOT_INK:
        new = page.add_ink_annot([[(x + dx, y + dy) for x, y in s] for s in verts])
    elif t == fitz.PDF_ANNOT_LINE:
        new = page.add_line_annot(fitz.Point(verts[0]) + (dx, dy), fitz.Point(verts[1]) + (dx, dy))
    elif t in (fitz.PDF_ANNOT_POLYGON, fitz.PDF_ANNOT_POLY_LINE):
        pts = [(x + dx, y + dy) for x, y in verts]
        new = page.add_polygon_annot(pts) if t == fitz.PDF_ANNOT_POLYGON else page.add_polyline_annot(pts)
    else:  # text markup: vertices are quad points
        pts = [fitz.Point(x + dx, y + dy) for x, y in verts]
        quads = [fitz.Quad(*pts[i:i + 4]) for i in range(0, len(pts) - 3, 4)]
        fn = {fitz.PDF_ANNOT_HIGHLIGHT: page.add_highlight_annot, fitz.PDF_ANNOT_UNDERLINE: page.add_underline_annot,
              fitz.PDF_ANNOT_STRIKE_OUT: page.add_strikeout_annot, fitz.PDF_ANNOT_SQUIGGLY: page.add_squiggly_annot}[t]
        new = fn(quads=quads)
    new.set_colors(stroke=colors.get("stroke"), fill=colors.get("fill"))
    if border and border.get("width", -1) >= 0:
        new.set_border(width=border["width"])
    if opacity is not None and 0 <= opacity < 1:
        new.set_opacity(opacity)
    new.set_info(info)
    new.update()
    return new.xref


def set_props(page: fitz.Page, xref: int, *, color=None, fill="keep", width=None, opacity=None,
              content=None, author=None, fontsize=None) -> None:
    a = get_annot(page, xref)
    if a is None:
        return
    t = a.type[0]
    if t == fitz.PDF_ANNOT_FREE_TEXT:
        if color is not None or fontsize is not None:
            # FreeText keeps its text style in the appearance: rebuild it.
            da = a.get_text_font() if hasattr(a, "get_text_font") else None
            a.update(text_color=color, fontsize=fontsize or 12)
    else:
        if color is not None:
            a.set_colors(stroke=color, fill=a.colors.get("fill") if fill == "keep" else fill)
        elif fill != "keep":
            a.set_colors(stroke=a.colors.get("stroke"), fill=fill)
        if width is not None:
            a.set_border(width=width)
    if opacity is not None:
        a.set_opacity(opacity)
    info = {}
    if content is not None:
        info["content"] = content
    if author is not None:
        info["title"] = author
    if info:
        a.set_info(**info)
    if t != fitz.PDF_ANNOT_FREE_TEXT:
        a.update()
    elif content is not None or opacity is not None:
        a.update()


def delete_annot(page: fitz.Page, xref: int) -> None:
    a = get_annot(page, xref)
    if a:
        page.delete_annot(a)


def list_comments(doc: fitz.Document) -> list[dict]:
    out = []
    for page in doc:
        for a in page.annots() or []:
            if a.type[0] not in COMMENT_TYPES:
                continue
            info = a.info
            out.append({"page": page.number, "xref": a.xref, "type": a.type[1], "author": info.get("title", ""),
                        "content": info.get("content", ""), "date": info.get("modDate") or info.get("creationDate", ""),
                        "rect": tuple(a.rect)})
    return out


def delete_all_annotations(doc: fitz.Document, keep_links=True) -> int:
    n = 0
    for page in doc:
        for a in list(page.annots() or []):
            page.delete_annot(a)
            n += 1
        if not keep_links:
            for l in page.get_links():
                page.delete_link(l)
    return n


# ---------- redaction ----------
def mark_redaction(page: fitz.Page, rect_or_quad, overlay_text: str = "", fill=(0, 0, 0)) -> fitz.Annot:
    a = page.add_redact_annot(rect_or_quad, text=overlay_text or None, fill=fill,
                              text_color=(1, 1, 1) if overlay_text else None)
    return a


def find_matches(doc: fitz.Document, query: str, regex: bool = False, case: bool = False,
                 pages: Iterable[int] | None = None) -> list[tuple[int, fitz.Quad, str]]:
    """Find text; returns (page, quad, matched text). Regex works across words on a line."""
    out = []
    for i in pages if pages is not None else range(doc.page_count):
        page = doc[i]
        if not regex:
            for q in page.search_for(query, quads=True):
                if case:
                    got = page.get_textbox(q.rect + (-1, -1, 1, 1))
                    if query not in got:
                        continue
                out.append((i, q, query))
            continue
        flags = 0 if case else re.IGNORECASE
        text = page.get_text("text")
        seen = set()
        for m in re.finditer(query, text, flags):
            s = m.group(0).strip()
            if not s or s in seen:
                continue
            seen.add(s)
            for part in s.split("\n"):
                part = part.strip()
                if part:
                    for q in page.search_for(part, quads=True):
                        out.append((i, q, part))
    return out


def redact_matches(doc: fitz.Document, matches, overlay_text: str = "") -> int:
    for i, q, _ in matches:
        mark_redaction(doc[i], q, overlay_text)
    return len(matches)


def pending_redactions(doc: fitz.Document) -> int:
    return sum(1 for p in doc for a in (p.annots(types=[fitz.PDF_ANNOT_REDACT]) or []))


def apply_redactions(doc: fitz.Document, images: str = "pixels", remove_line_art: bool = True) -> int:
    """Permanently remove everything under redaction marks. Returns the number of pages changed."""
    img = {"none": fitz.PDF_REDACT_IMAGE_NONE, "remove": fitz.PDF_REDACT_IMAGE_REMOVE,
           "pixels": fitz.PDF_REDACT_IMAGE_PIXELS}[images]
    art = fitz.PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED if remove_line_art else fitz.PDF_REDACT_LINE_ART_NONE
    n = 0
    for page in doc:
        if any(True for _ in (page.annots(types=[fitz.PDF_ANNOT_REDACT]) or [])):
            page.apply_redactions(images=img, graphics=art)
            n += 1
    return n


def flatten_annotations(doc: fitz.Document, widgets: bool = True) -> None:
    """Burn annotations (and optionally form fields) into the page content."""
    doc.bake(annots=True, widgets=widgets)
