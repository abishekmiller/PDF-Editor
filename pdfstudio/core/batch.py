"""Batch processing and the command line interface share these operations."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Callable

import pymupdf as fitz

from . import annotate, convert, document, ocr, optimize, pdfa, stamps

Progress = Callable[[int, int, str], bool]


def _out(outdir: str, src: str, suffix: str, ext: str = ".pdf") -> str:
    stem = Path(src).stem
    p = os.path.join(outdir, f"{stem}{suffix}{ext}")
    n = 2
    while os.path.exists(p):
        p = os.path.join(outdir, f"{stem}{suffix}-{n}{ext}")
        n += 1
    return p


def process_one(src: str, op: str, param: str, outdir: str) -> list[str]:
    if op == "topdf":
        doc = document.load_any(src)
        p = _out(outdir, src, "")
        doc.save(p, garbage=3, deflate=True)
        return [p]
    if op == "pdfa":
        return [pdfa.convert(src, _out(outdir, src, "-pdfa"), part=2)]
    if op == "docx":
        return [convert.to_docx(src, _out(outdir, src, "", ".docx"))]
    doc = document.load_any(src)
    try:
        if op == "png":
            return convert.to_images(doc, outdir, Path(src).stem, "png", int(param or 150))
        if op == "txt":
            p = _out(outdir, src, "", ".txt")
            Path(p).write_text(convert.to_text(doc), encoding="utf-8")
            return [p]
        kw = dict(garbage=3, deflate=True)
        if op == "ocr":
            data, _ = ocr.ocr_bytes(doc.tobytes(), param or "eng")
            p = _out(outdir, src, "-ocr")
            Path(p).write_bytes(data)
            return [p]
        if op == "compress":
            dpi = int(param or 120)
            data = optimize.compress_bytes(doc.tobytes(), dpi, 70)
            p = _out(outdir, src, "-compressed")
            Path(p).write_bytes(data)
            return [p]
        if op == "watermark":
            stamps.add_watermark(doc, stamps.Watermark(text=param or "CONFIDENTIAL"))
        elif op == "numbers":
            stamps.add_header_footer(doc, stamps.HeaderFooter(footer_center=param or "Page {n} of {N}",
                                                              filename=os.path.basename(src)))
        elif op == "bates":
            stamps.add_bates(doc, prefix=param)
        elif op == "encrypt":
            if not param:
                raise ValueError("Enter a password")
            kw.update(document.Security(user_pw=param, owner_pw=param + "-owner").save_kwargs())
        elif op == "sanitize":
            optimize.sanitize(doc)
        elif op == "flatten":
            annotate.flatten_annotations(doc, widgets=True)
        elif op == "redact":
            rx = annotate.REDACTION_PATTERNS.get(param, param)
            if not rx:
                raise ValueError("Enter a pattern")
            annotate.redact_matches(doc, annotate.find_matches(doc, rx, regex=True))
            annotate.apply_redactions(doc)
        else:
            raise ValueError(f"Unknown action {op}")
        p = _out(outdir, src, "-" + op)
        doc.save(p, **kw)
        return [p]
    finally:
        doc.close()


def run(files: list[str], op: str, param: str, outdir: str, progress: Progress | None = None) -> dict:
    done, failed = [], []
    for k, f in enumerate(files):
        if progress and not progress(k, len(files), f"{os.path.basename(f)} ({k + 1} of {len(files)})"):
            break
        try:
            done.extend(process_one(f, op, param, outdir))
        except Exception as e:  # keep going with the other files
            failed.append((f, str(e)))
    if progress:
        progress(len(files), len(files), "Done")
    return {"outputs": done, "failed": failed}
