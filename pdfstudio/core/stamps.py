"""Watermarks, headers/footers, page numbers and Bates numbering (written as page content)."""
from __future__ import annotations

import datetime as dt
import math
import os
from dataclasses import dataclass, field
from typing import Iterable

import pymupdf as fitz

from . import fonts


def _upright(page: fitz.Page, display_pt: fitz.Point) -> fitz.Point:
    """Convert a point on the page as shown on screen to unrotated page space."""
    return fitz.Point(display_pt) * page.derotation_matrix


def _font(text: str, base: str = "helv"):
    if fonts.is_latin1(text):
        return fitz.Font(base), {"fontname": base}
    ff = fonts.unicode_font()
    if not ff:
        return fitz.Font(base), {"fontname": base}
    return fitz.Font(fontfile=ff), {"fontname": "uniF", "fontfile": ff}


@dataclass
class Watermark:
    text: str = "CONFIDENTIAL"
    image: bytes | None = None
    fontsize: float = 64
    color: tuple[float, float, float] = (0.8, 0.1, 0.1)
    opacity: float = 0.15
    angle: float = 45            # degrees, counter-clockwise as seen on screen
    behind: bool = False         # draw under the page content
    scale: float = 0.5           # image width as a share of page width
    position: str = "center"     # center, top, bottom


def add_watermark(doc: fitz.Document, wm: Watermark, pages: Iterable[int] | None = None) -> None:
    for i in pages if pages is not None else range(doc.page_count):
        page = doc[i]
        disp = page.rect
        cy = {"top": disp.height * 0.18, "bottom": disp.height * 0.82}.get(wm.position, disp.height / 2)
        center = fitz.Point(disp.width / 2, cy)
        if wm.image:
            _image_watermark(page, wm, center)
            continue
        font, kw = _font(wm.text, "hebo")
        width = font.text_length(wm.text, fontsize=wm.fontsize)
        # Lay text out horizontally centred on the display point, then rotate on screen.
        a = math.radians(wm.angle)
        start_disp = fitz.Point(center.x - math.cos(a) * width / 2 + math.sin(a) * wm.fontsize * 0.35,
                                center.y + math.sin(a) * width / 2 + math.cos(a) * wm.fontsize * 0.35)
        origin = _upright(page, start_disp)
        total = (wm.angle + page.rotation) % 360
        page.insert_text(origin, wm.text, fontsize=wm.fontsize, color=wm.color, fill_opacity=wm.opacity,
                         overlay=not wm.behind, morph=(origin, fitz.Matrix(total)), **kw)
        fonts.ensure_page_fonts(page)


def _image_watermark(page: fitz.Page, wm: Watermark, center: fitz.Point) -> None:
    pix = fitz.Pixmap(wm.image)
    if pix.alpha == 0:
        pix = fitz.Pixmap(pix, 1)
    alpha = bytearray(pix.samples[pix.n - 1::pix.n])
    k = max(0.0, min(1.0, wm.opacity))
    pix.set_alpha(bytes(int(v * k) for v in alpha))
    w = page.rect.width * wm.scale
    h = w * pix.height / pix.width
    disp = fitz.Rect(center.x - w / 2, center.y - h / 2, center.x + w / 2, center.y + h / 2)
    r = disp * page.derotation_matrix
    page.insert_image(r, pixmap=pix, overlay=not wm.behind, rotate=-page.rotation % 360 if page.rotation else 0)


@dataclass
class HeaderFooter:
    """Templates may use {n} page number, {N} page count, {bates}, {date}, {file}, {title}."""
    header_left: str = ""
    header_center: str = ""
    header_right: str = ""
    footer_left: str = ""
    footer_center: str = ""
    footer_right: str = ""
    fontsize: float = 9
    color: tuple[float, float, float] = (0.25, 0.25, 0.25)
    margin: float = 28            # distance from page edge, points
    start_number: int = 1
    bates_prefix: str = ""
    bates_suffix: str = ""
    bates_start: int = 1
    bates_digits: int = 6
    date_format: str = "%Y-%m-%d"
    filename: str = ""
    skip_first: bool = False


def add_header_footer(doc: fitz.Document, hf: HeaderFooter, pages: Iterable[int] | None = None) -> None:
    idx = list(pages) if pages is not None else list(range(doc.page_count))
    total = len(idx)
    today = dt.date.today().strftime(hf.date_format)
    title = (doc.metadata or {}).get("title") or os.path.splitext(hf.filename)[0]
    for k, i in enumerate(idx):
        if hf.skip_first and k == 0:
            continue
        page = doc[i]
        values = {"n": hf.start_number + k, "N": total + hf.start_number - 1,
                  "bates": f"{hf.bates_prefix}{hf.bates_start + k:0{hf.bates_digits}d}{hf.bates_suffix}",
                  "date": today, "file": hf.filename, "title": title}
        w, h = page.rect.width, page.rect.height
        for tpl, align, y in ((hf.header_left, "l", hf.margin), (hf.header_center, "c", hf.margin),
                              (hf.header_right, "r", hf.margin), (hf.footer_left, "l", h - hf.margin + hf.fontsize),
                              (hf.footer_center, "c", h - hf.margin + hf.fontsize),
                              (hf.footer_right, "r", h - hf.margin + hf.fontsize)):
            if not tpl:
                continue
            text = tpl.format(**values)
            font, kw = _font(text)
            tw = font.text_length(text, fontsize=hf.fontsize)
            x = {"l": hf.margin, "c": (w - tw) / 2, "r": w - hf.margin - tw}[align]
            page.insert_text(_upright(page, fitz.Point(x, y)), text, fontsize=hf.fontsize, color=hf.color,
                             rotate=page.rotation, **kw)
        fonts.ensure_page_fonts(page)


def add_bates(doc: fitz.Document, prefix: str = "", start: int = 1, digits: int = 6, suffix: str = "",
              position: str = "footer_right", fontsize: float = 9) -> str:
    hf = HeaderFooter(fontsize=fontsize, bates_prefix=prefix, bates_start=start, bates_digits=digits,
                      bates_suffix=suffix)
    setattr(hf, position, "{bates}")
    add_header_footer(doc, hf)
    return f"{prefix}{start:0{digits}d}{suffix} to {prefix}{start + doc.page_count - 1:0{digits}d}{suffix}"


def add_background(doc: fitz.Document, color: tuple[float, float, float], pages: Iterable[int] | None = None) -> None:
    for i in pages if pages is not None else range(doc.page_count):
        page = doc[i]
        page.draw_rect(page.mediabox, color=None, fill=color, overlay=False)
