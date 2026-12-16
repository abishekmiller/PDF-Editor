"""Conversions: Office -> PDF (LibreOffice), PDF -> Word, Excel, images, text, HTML, Markdown."""
from __future__ import annotations

import glob
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Callable, Iterable

import pymupdf as fitz

Progress = Callable[[int, int, str], bool]

_SOFFICE = [r"C:\Program Files\LibreOffice\program\soffice.exe",
            r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
            "/Applications/LibreOffice.app/Contents/MacOS/soffice"]


def soffice_exe() -> str | None:
    env = os.environ.get("PDFSTUDIO_SOFFICE")
    if env and os.path.exists(env):
        return env
    for name in ("soffice", "libreoffice"):
        p = shutil.which(name)
        if p:
            return p
    for p in _SOFFICE:
        if os.path.exists(p):
            return p
    return None


def office_to_pdf_bytes(path: str | os.PathLike, timeout: int = 300) -> bytes:
    exe = soffice_exe()
    if not exe:
        raise RuntimeError("LibreOffice is not installed. It is needed to open Word, Excel and PowerPoint files.")
    with tempfile.TemporaryDirectory() as tmp:
        profile = Path(tmp, "profile").as_uri()
        cmd = [exe, f"-env:UserInstallation={profile}", "--headless", "--norestore",
               "--convert-to", "pdf", "--outdir", tmp, str(path)]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        out = os.path.join(tmp, Path(path).stem + ".pdf")
        if not os.path.exists(out):
            raise RuntimeError("LibreOffice could not convert the file:\n" + (proc.stderr or proc.stdout)[-1500:])
        return Path(out).read_bytes()


def to_docx(src_pdf: str, dst: str, pages: list[int] | None = None) -> str:
    from pdf2docx import Converter
    cv = Converter(src_pdf)
    try:
        cv.convert(dst, pages=pages)
    finally:
        cv.close()
    return dst


def to_office_via_libreoffice(src_pdf: str, dst: str, fmt: str) -> str:
    """Use LibreOffice for odt / rtf export of a Word file made by pdf2docx."""
    exe = soffice_exe()
    if not exe:
        raise RuntimeError("LibreOffice is not installed.")
    with tempfile.TemporaryDirectory() as tmp:
        docx = os.path.join(tmp, "doc.docx")
        to_docx(src_pdf, docx)
        subprocess.run([exe, "--headless", "--convert-to", fmt, "--outdir", tmp, docx], capture_output=True,
                       timeout=300, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        out = os.path.join(tmp, "doc." + fmt)
        if not os.path.exists(out):
            raise RuntimeError("LibreOffice could not export " + fmt)
        shutil.copy(out, dst)
    return dst


def tables_to_xlsx(doc: fitz.Document, dst: str, pages: Iterable[int] | None = None) -> int:
    """Find tables on each page and write each to its own worksheet. Returns tables found."""
    from openpyxl import Workbook
    from openpyxl.utils import get_column_letter
    wb = Workbook()
    wb.remove(wb.active)
    n = 0
    for i in pages if pages is not None else range(doc.page_count):
        try:
            tabs = doc[i].find_tables()
        except Exception:
            continue
        for k, t in enumerate(tabs.tables, 1):
            rows = t.extract()
            if not rows:
                continue
            n += 1
            ws = wb.create_sheet(f"p{i + 1}-t{k}"[:31])
            for row in rows:
                ws.append([_num(c) for c in row])
            for c in range(1, len(rows[0]) + 1):
                ws.column_dimensions[get_column_letter(c)].width = min(60, max(10, max(
                    len(str(r[c - 1] or "")) for r in rows) + 2))
    if n == 0:
        ws = wb.create_sheet("Text")
        for i in pages if pages is not None else range(doc.page_count):
            for line in doc[i].get_text("text").splitlines():
                ws.append([line])
    wb.save(dst)
    return n


def _num(v):
    if v is None:
        return None
    s = str(v).strip()
    t = s.replace(",", "").replace("$", "").replace("€", "").replace("£", "")
    try:
        if t and t.lstrip("-").replace(".", "", 1).isdigit():
            return float(t) if "." in t else int(t)
    except ValueError:
        pass
    return s


def to_images(doc: fitz.Document, outdir: str, stem: str, fmt: str = "png", dpi: int = 150,
              pages: Iterable[int] | None = None, progress: Progress | None = None) -> list[str]:
    fmt = fmt.lower()
    idx = list(pages) if pages is not None else list(range(doc.page_count))
    paths = []
    if fmt in ("tif", "tiff") and len(idx) > 1:
        from PIL import Image
        imgs = []
        for k, i in enumerate(idx):
            if progress and not progress(k, len(idx), f"Page {i + 1}"):
                break
            pix = doc[i].get_pixmap(dpi=dpi)
            imgs.append(Image.frombytes("RGB", (pix.width, pix.height), pix.samples))
        p = os.path.join(outdir, f"{stem}.tiff")
        imgs[0].save(p, save_all=True, append_images=imgs[1:], compression="tiff_lzw", dpi=(dpi, dpi))
        return [p]
    for k, i in enumerate(idx):
        if progress and not progress(k, len(idx), f"Page {i + 1}"):
            break
        pix = doc[i].get_pixmap(dpi=dpi, alpha=False)
        p = os.path.join(outdir, f"{stem}-{i + 1:03d}.{'jpg' if fmt in ('jpg', 'jpeg') else fmt}")
        if fmt in ("jpg", "jpeg"):
            pix.save(p, jpg_quality=90)
        else:
            pix.save(p)
        paths.append(p)
    return paths


def to_text(doc: fitz.Document, layout: bool = False) -> str:
    out = []
    for page in doc:
        out.append(f"--- Page {page.number + 1} ---")
        out.append(page.get_text("text", sort=True) if not layout else _layout_text(page))
    return "\n".join(out)


def _layout_text(page: fitz.Page) -> str:
    blocks = page.get_text("blocks", sort=True)
    return "\n\n".join(b[4].strip() for b in blocks if b[6] == 0)


def to_html(doc: fitz.Document) -> str:
    body = "\n".join(f'<section class="page" id="p{p.number + 1}">{p.get_text("xhtml")}</section>' for p in doc)
    title = (doc.metadata or {}).get("title") or "Document"
    return (f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>{title}</title>"
            "<style>body{max-width:900px;margin:auto;font-family:sans-serif}"
            ".page{border-bottom:1px solid #ccc;padding:1em 0}</style></head><body>" + body + "</body></html>")


def to_markdown(doc: fitz.Document) -> str:
    try:
        import pymupdf4llm
        return pymupdf4llm.to_markdown(doc)
    except Exception:
        return "\n\n".join(p.get_text("text") for p in doc)


def to_epub_or_svg(doc: fitz.Document, outdir: str, stem: str) -> list[str]:
    paths = []
    for page in doc:
        p = os.path.join(outdir, f"{stem}-{page.number + 1:03d}.svg")
        Path(p).write_text(page.get_svg_image(text_as_path=False), encoding="utf-8")
        paths.append(p)
    return paths


def images_to_pdf(paths: list[str], page_size: tuple[float, float] | None = None, margin: float = 0) -> fitz.Document:
    """Combine images into a PDF: one per page, optionally fitted onto a fixed paper size."""
    out = fitz.open()
    for p in paths:
        img = fitz.open(p)
        try:
            for i in range(img.page_count):
                rect = img[i].rect
                pdfbytes = img.convert_to_pdf(i, i)
                src = fitz.open("pdf", pdfbytes)
                if page_size:
                    w, h = page_size
                    if (rect.width > rect.height) != (w > h):
                        w, h = h, w
                    page = out.new_page(width=w, height=h)
                    page.show_pdf_page(page.rect + (margin, margin, -margin, -margin), src, 0)
                else:
                    page = out.new_page(width=rect.width, height=rect.height)
                    page.show_pdf_page(page.rect, src, 0)
                src.close()
        finally:
            img.close()
    return out
