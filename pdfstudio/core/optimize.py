"""Compression, clean-up and sanitising."""
from __future__ import annotations

import pymupdf as fitz

PRESETS = {
    # name: (image dpi target, jpeg quality)
    "Screen (smallest)": (72, 50),
    "eBook (balanced)": (120, 70),
    "Print (high quality)": (220, 85),
    "Lossless only": (None, None),
}


def compress_bytes(data: bytes, image_dpi: int | None = 120, quality: int | None = 70, grayscale: bool = False,
                   subset_fonts: bool = True, remove_metadata: bool = False) -> bytes:
    """Return a smaller copy of the PDF."""
    doc = fitz.open("pdf", data)
    try:
        if image_dpi:
            doc.rewrite_images(dpi_threshold=int(image_dpi * 1.3), dpi_target=image_dpi, quality=quality or 75,
                               lossy=True, lossless=True, bitonal=True, color=True, gray=True,
                               set_to_gray=grayscale)
        if subset_fonts:
            try:
                doc.subset_fonts()
            except Exception:
                pass
        if remove_metadata:
            doc.set_metadata({})
            doc.del_xml_metadata()
        doc.scrub(attached_files=False, clean_pages=True, embedded_files=False, hidden_text=False,
                  javascript=False, metadata=False, redactions=False, remove_links=False, reset_fields=False,
                  reset_responses=False, thumbnails=True, xml_metadata=False)
        return doc.tobytes(garbage=4, deflate=True, deflate_images=True, deflate_fonts=True,
                           use_objstms=1, clean=True)
    finally:
        doc.close()


def sanitize(doc: fitz.Document, *, metadata=True, javascript=True, attachments=True, hidden_text=True,
             links=False, comments=False, thumbnails=True) -> None:
    """Remove hidden or sensitive data (Acrobat's 'Remove hidden information')."""
    doc.scrub(attached_files=attachments, clean_pages=True, embedded_files=attachments, hidden_text=hidden_text,
              javascript=javascript, metadata=metadata, redactions=True, remove_links=links, reset_fields=False,
              reset_responses=comments, thumbnails=thumbnails, xml_metadata=metadata)
    if comments:
        for page in doc:
            for a in list(page.annots() or []):
                if a.type[0] != fitz.PDF_ANNOT_LINK:
                    page.delete_annot(a)


def stats(data: bytes) -> dict:
    doc = fitz.open("pdf", data)
    try:
        imgs = sum(len(p.get_images()) for p in doc)
        fonts_ = len({f[0] for p in doc for f in p.get_fonts()})
        return {"bytes": len(data), "pages": doc.page_count, "images": imgs, "fonts": fonts_}
    finally:
        doc.close()
