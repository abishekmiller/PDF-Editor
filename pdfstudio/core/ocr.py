"""OCR with Tesseract: adds an invisible, searchable text layer behind each scanned page."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from typing import Callable, Iterable

import pymupdf as fitz

from . import fonts

Progress = Callable[[int, int, str], bool]   # (done, total, message) -> keep going?

_WIN_DIRS = [r"C:\Program Files\Tesseract-OCR", r"C:\Program Files (x86)\Tesseract-OCR"]


def tesseract_exe() -> str | None:
    env = os.environ.get("PDFSTUDIO_TESSERACT")
    if env and os.path.exists(env):
        return env
    exe = shutil.which("tesseract")
    if exe:
        return exe
    for d in _WIN_DIRS + ["/opt/homebrew/bin", "/usr/local/bin"]:
        for name in ("tesseract.exe", "tesseract"):
            p = os.path.join(d, name)
            if os.path.exists(p):
                return p
    return None


def tessdata_dir() -> str | None:
    env = os.environ.get("TESSDATA_PREFIX")
    if env and os.path.isdir(env):
        return env
    try:
        d = fitz.get_tessdata()
        if d and os.path.isdir(d):
            return d
    except Exception:
        pass
    exe = tesseract_exe()
    if exe:
        try:
            out = subprocess.run([exe, "--list-langs"], capture_output=True, text=True, timeout=20).stdout
            m = re.search(r'"(.+?)"', out)
            if m and os.path.isdir(m.group(1)):
                return m.group(1)
        except Exception:
            pass
        d = os.path.join(os.path.dirname(exe), "tessdata")
        if os.path.isdir(d):
            return d
    return None


def available() -> bool:
    return tessdata_dir() is not None


def languages() -> list[str]:
    d = tessdata_dir()
    if not d:
        return []
    return sorted(f[:-12] for f in os.listdir(d) if f.endswith(".traineddata") and f != "osd.traineddata")


def page_needs_ocr(page: fitz.Page) -> bool:
    """True when a page has (almost) no extractable text but shows images."""
    text = page.get_text("text").strip()
    if len(text) > 20:
        return False
    return bool(page.get_images()) or bool(page.get_drawings())


def ocr_page(page: fitz.Page, language: str = "eng", dpi: int = 300, tessdata: str | None = None) -> int:
    """Add invisible OCR text to one page. Returns number of words added."""
    tessdata = tessdata or tessdata_dir()
    if not tessdata:
        raise RuntimeError("Tesseract OCR is not installed. See README for how to install it.")
    tp = page.get_textpage_ocr(language=language, dpi=dpi, full=True, tessdata=tessdata)
    words = page.get_text("words", textpage=tp)
    fontfile = None
    fontname = "helv"
    if any(not fonts.is_latin1(w[4]) for w in words):
        fontfile = fonts.unicode_font()
        if fontfile:
            fontname = "ocrf"
    font = fitz.Font(fontfile=fontfile) if fontfile else fitz.Font("helv")
    count = 0
    kw = {"fontfile": fontfile, "fontname": fontname} if fontfile else {"fontname": "helv"}
    for x0, y0, x1, y1, word, *_ in words:
        word = word.strip()
        h, w = y1 - y0, x1 - x0
        if not word or h <= 0 or w <= 0:
            continue
        size = h * 0.85
        tl = font.text_length(word, fontsize=size)
        if tl <= 0:
            continue
        origin = fitz.Point(x0, y1 - h * 0.2)
        # Stretch each word to the width Tesseract measured so selections line up with the scan.
        page.insert_text(origin, word, fontsize=size, render_mode=3,
                         morph=(origin, fitz.Matrix(w / tl, 1)), **kw)
        count += 1
    if count:
        fonts.ensure_page_fonts(page)
    return count


def ocr_document(doc: fitz.Document, language: str = "eng", dpi: int = 300, pages: Iterable[int] | None = None,
                 skip_text_pages: bool = True, progress: Progress | None = None) -> dict:
    tessdata = tessdata_dir()
    if not tessdata:
        raise RuntimeError("Tesseract OCR is not installed. See README for how to install it.")
    todo = list(pages) if pages is not None else list(range(doc.page_count))
    done = skipped = words = 0
    for k, i in enumerate(todo):
        if progress and not progress(k, len(todo), f"Reading page {i + 1} of {doc.page_count}"):
            break
        page = doc[i]
        if skip_text_pages and not page_needs_ocr(page):
            skipped += 1
            continue
        words += ocr_page(page, language, dpi, tessdata)
        done += 1
    if progress:
        progress(len(todo), len(todo), "Done")
    return {"pages": done, "skipped": skipped, "words": words}


def ocr_bytes(data: bytes, language: str = "eng", dpi: int = 300, skip_text_pages: bool = True,
              progress: Progress | None = None) -> tuple[bytes, dict]:
    """Thread-safe entry point: works on a private copy of the document."""
    doc = fitz.open("pdf", data)
    try:
        stats = ocr_document(doc, language, dpi, None, skip_text_pages, progress)
        return doc.tobytes(garbage=3, deflate=True), stats
    finally:
        doc.close()
