"""Font helpers: map PDF fonts to standard fonts and find a Unicode font on this computer."""
from __future__ import annotations

import os
import re
import sys
from functools import lru_cache

import pymupdf as fitz

# PyMuPDF base-14 short names: (regular, bold, italic, bold-italic)
BASE14 = {
    "sans": ("helv", "hebo", "heit", "hebi"),
    "serif": ("tiro", "tibo", "tiit", "tibi"),
    "mono": ("cour", "cobo", "coit", "cobi"),
}

_CANDIDATES = [
    # Windows
    r"C:\Windows\Fonts\arial.ttf", r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\arialuni.ttf",
    # macOS
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf", "/Library/Fonts/Arial Unicode.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    # Linux
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/TTF/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf", "/usr/share/fonts/noto/NotoSans-Regular.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
]


def family_of(fontname: str, flags: int) -> str:
    n = fontname.lower()
    if flags & 8 or any(k in n for k in ("courier", "mono", "consol")):
        return "mono"
    if flags & 4 or any(k in n for k in ("times", "serif", "georgia", "garamond", "cambria", "minion")) and "sans" not in n:
        return "serif"
    return "sans"


def base14_for(fontname: str, flags: int) -> str:
    fam = family_of(fontname, flags)
    bold = bool(flags & 16) or "bold" in fontname.lower() or "black" in fontname.lower()
    italic = bool(flags & 2) or "italic" in fontname.lower() or "oblique" in fontname.lower()
    return BASE14[fam][(1 if bold else 0) + (2 if italic else 0)]


def is_latin1(text: str) -> bool:
    return all(ord(c) < 256 or c in "\u2013\u2014\u2018\u2019\u201c\u201d\u2022\u2026\u20ac" for c in text)


@lru_cache(maxsize=1)
def unicode_font() -> str | None:
    """Path of a TrueType font with wide Unicode coverage, if one is installed."""
    env = os.environ.get("PDFSTUDIO_UNICODE_FONT")
    if env and os.path.exists(env):
        return env
    for p in _CANDIDATES:
        if os.path.exists(p):
            return p
    return None


_TF = re.compile(rb"/([^\s/\[\]<>(){}%]+)\s+[-\d.]+\s+Tf")


def ensure_page_fonts(page: fitz.Page) -> None:
    """Register on the page every font name its own content streams use.

    MuPDF skips adding a font to the page resources when a font with the same
    name exists anywhere in the page's font listing, including inside a Form
    XObject (as after resize or n-up).  The page text then references a font
    the page does not define, which strict readers reject."""
    doc = page.parent
    used = set()
    for x in page.get_contents():
        used.update(m.decode("latin-1") for m in _TF.findall(doc.xref_stream(x) or b""))
    if not used:
        return
    target, prefix = page.xref, "Resources/"
    t, v = doc.xref_get_key(page.xref, "Resources")
    if t == "xref":
        target, prefix = int(v.split()[0]), ""
    t, v = doc.xref_get_key(target, prefix + "Font")
    if t == "xref":
        target, prefix = int(v.split()[0]), ""
    else:
        prefix += "Font/"
    known = {f[4]: f[0] for f in page.get_fonts(full=True) if f[0]}
    for name in used:
        if doc.xref_get_key(target, prefix + name)[0] == "null" and name in known:
            doc.xref_set_key(target, prefix + name, f"{known[name]} 0 R")
