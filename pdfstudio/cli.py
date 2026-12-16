"""Command line tools, for scripts and automation.

Examples:
    pdfstudio cli merge out.pdf a.pdf b.docx c.jpg
    pdfstudio cli ocr scan.pdf scan-ocr.pdf --lang eng+deu
    pdfstudio cli pdfa in.pdf archive.pdf --part 2
    pdfstudio cli sign in.pdf signed.pdf --id me.p12 --password secret --page 1 --box 350,700,550,760
    pdfstudio cli verify signed.pdf
    pdfstudio cli batch compress ./in ./out --param 120
"""
from __future__ import annotations

import argparse
import glob
import os
import sys

import pymupdf as fitz

from .core import (annotate, batch, convert, document, ocr, optimize, pages, pdfa, signing, stamps)


def _doc(path, password=None):
    return document.load_any(path, password)



def _pattern(name: str) -> str:
    """A built-in redaction pattern by (partial, case-insensitive) name, e.g. "email"; otherwise a regex."""
    key = name.lower().rstrip("s")
    for label, rx in annotate.REDACTION_PATTERNS.items():
        if label.lower().startswith(key) or key in label.lower().split():
            return rx
    return name

def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="pdfstudio cli", description="PDF Studio command line tools")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("merge", help="combine files (PDF, Office, images) into one PDF")
    s.add_argument("out")
    s.add_argument("inputs", nargs="+")

    s = sub.add_parser("split", help="split into parts of N pages")
    s.add_argument("input")
    s.add_argument("outdir")
    s.add_argument("--every", type=int, default=1)

    s = sub.add_parser("extract", help="copy selected pages to a new file")
    s.add_argument("input")
    s.add_argument("out")
    s.add_argument("--pages", required=True, help="e.g. 1-3,7")

    s = sub.add_parser("rotate")
    s.add_argument("input")
    s.add_argument("out")
    s.add_argument("--angle", type=int, default=90)
    s.add_argument("--pages", default="")

    s = sub.add_parser("ocr", help="add a searchable text layer")
    s.add_argument("input")
    s.add_argument("out")
    s.add_argument("--lang", default="eng")
    s.add_argument("--dpi", type=int, default=300)
    s.add_argument("--all", action="store_true", help="also pages that already have text")

    s = sub.add_parser("compress")
    s.add_argument("input")
    s.add_argument("out")
    s.add_argument("--dpi", type=int, default=120)
    s.add_argument("--quality", type=int, default=70)

    s = sub.add_parser("pdfa", help="convert to PDF/A")
    s.add_argument("input")
    s.add_argument("out")
    s.add_argument("--part", type=int, default=2, choices=[1, 2, 3])

    s = sub.add_parser("encrypt")
    s.add_argument("input")
    s.add_argument("out")
    s.add_argument("--password", required=True)
    s.add_argument("--owner-password", default="")
    s.add_argument("--no-print", action="store_true")
    s.add_argument("--no-copy", action="store_true")
    s.add_argument("--no-modify", action="store_true")

    s = sub.add_parser("decrypt")
    s.add_argument("input")
    s.add_argument("out")
    s.add_argument("--password", required=True)

    s = sub.add_parser("watermark")
    s.add_argument("input")
    s.add_argument("out")
    s.add_argument("--text", default="CONFIDENTIAL")
    s.add_argument("--opacity", type=float, default=0.15)

    s = sub.add_parser("number", help="page numbers or Bates numbers")
    s.add_argument("input")
    s.add_argument("out")
    s.add_argument("--template", default="Page {n} of {N}")
    s.add_argument("--bates", default=None, help="Bates prefix (switches to Bates numbering)")

    s = sub.add_parser("redact", help="find and permanently remove text")
    s.add_argument("input")
    s.add_argument("out")
    s.add_argument("--pattern", action="append", default=[], help="regex, or a built-in name such as email, phone, ssn, credit, iban, date, url: " +
                   ", ".join(annotate.REDACTION_PATTERNS))
    s.add_argument("--text", action="append", default=[])

    s = sub.add_parser("sign", help="sign with a .p12/.pfx digital ID")
    s.add_argument("input")
    s.add_argument("out")
    s.add_argument("--id", required=True)
    s.add_argument("--password", default="")
    s.add_argument("--page", type=int, default=1)
    s.add_argument("--box", default="", help="x0,y0,x1,y1 in points from top-left; empty for invisible")
    s.add_argument("--reason", default="")
    s.add_argument("--location", default="")
    s.add_argument("--tsa", default="")
    s.add_argument("--certify", action="store_true")

    s = sub.add_parser("verify", help="check digital signatures")
    s.add_argument("input")
    s.add_argument("--trust", action="append", default=[])

    s = sub.add_parser("make-id", help="create a self-signed digital ID")
    s.add_argument("out")
    s.add_argument("--name", required=True)
    s.add_argument("--password", required=True)
    s.add_argument("--email", default="")

    s = sub.add_parser("convert", help="convert to docx, xlsx, txt, html, md, png or jpg")
    s.add_argument("input")
    s.add_argument("out")

    s = sub.add_parser("info")
    s.add_argument("input")

    s = sub.add_parser("batch", help="apply an action to every file in a folder")
    s.add_argument("action", choices=["ocr", "compress", "pdfa", "watermark", "numbers", "bates", "encrypt",
                                      "sanitize", "flatten", "redact", "docx", "png", "txt", "topdf"])
    s.add_argument("indir")
    s.add_argument("outdir")
    s.add_argument("--param", default="")

    a = ap.parse_args(argv)
    try:
        return _run(a)
    except document.PasswordRequired:
        print("error: the file is password protected", file=sys.stderr)
        return 2
    except Exception as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


def _save(doc, out, **kw):
    doc.save(out, garbage=3, deflate=True, **kw)
    print(out)


def _run(a) -> int:
    c = a.cmd
    if c == "merge":
        out = fitz.open()
        for p in a.inputs:
            out.insert_pdf(_doc(p))
        _save(out, a.out)
    elif c == "split":
        os.makedirs(a.outdir, exist_ok=True)
        for p in pages.split_every(_doc(a.input), a.every, a.outdir, os.path.splitext(os.path.basename(a.input))[0]):
            print(p)
    elif c == "extract":
        d = _doc(a.input)
        _save(pages.extract(d, pages.parse_ranges(a.pages, d.page_count)), a.out)
    elif c == "rotate":
        d = _doc(a.input)
        pages.rotate(d, pages.parse_ranges(a.pages, d.page_count), a.angle)
        _save(d, a.out)
    elif c == "ocr":
        data, st = ocr.ocr_bytes(_doc(a.input).tobytes(), a.lang, a.dpi, not a.all,
                                 lambda d, t, m: (print(m, file=sys.stderr), True)[1])
        open(a.out, "wb").write(data)
        print(f"{a.out}: {st['words']} words on {st['pages']} pages")
    elif c == "compress":
        before = os.path.getsize(a.input)
        data = optimize.compress_bytes(_doc(a.input).tobytes(), a.dpi, a.quality)
        open(a.out, "wb").write(data)
        print(f"{a.out}: {before:,} -> {len(data):,} bytes")
    elif c == "pdfa":
        pdfa.convert(a.input, a.out, a.part)
        ok, tool, report = pdfa.validate(a.out)
        print(report)
    elif c == "encrypt":
        perms = int(fitz.PDF_PERM_ACCESSIBILITY | fitz.PDF_PERM_ANNOTATE | fitz.PDF_PERM_FORM | fitz.PDF_PERM_ASSEMBLE)
        if not a.no_print:
            perms |= int(fitz.PDF_PERM_PRINT | fitz.PDF_PERM_PRINT_HQ)
        if not a.no_copy:
            perms |= int(fitz.PDF_PERM_COPY)
        if not a.no_modify:
            perms |= int(fitz.PDF_PERM_MODIFY)
        sec = document.Security(a.password, a.owner_password or a.password + "-owner", perms)
        _save(_doc(a.input), a.out, **sec.save_kwargs())
    elif c == "decrypt":
        _save(_doc(a.input, a.password), a.out)
    elif c == "watermark":
        d = _doc(a.input)
        stamps.add_watermark(d, stamps.Watermark(text=a.text, opacity=a.opacity))
        _save(d, a.out)
    elif c == "number":
        d = _doc(a.input)
        if a.bates is not None:
            print(stamps.add_bates(d, a.bates))
        else:
            stamps.add_header_footer(d, stamps.HeaderFooter(footer_center=a.template))
        _save(d, a.out)
    elif c == "redact":
        d = _doc(a.input)
        m = []
        for p in a.pattern:
            m += annotate.find_matches(d, _pattern(p), regex=True)
        for t in a.text:
            m += annotate.find_matches(d, t)
        annotate.redact_matches(d, m)
        annotate.apply_redactions(d)
        _save(d, a.out)
        print(f"{len(m)} areas redacted")
    elif c == "sign":
        box = tuple(float(x) for x in a.box.split(",")) if a.box else None
        signing.sign_file(a.input, a.out, signing.SignRequest(a.id, a.password, page=a.page - 1, rect=box,
                                                              reason=a.reason, location=a.location, tsa_url=a.tsa,
                                                              certify=a.certify))
        print(a.out)
    elif c == "verify":
        res = signing.verify_file(a.input, a.trust)
        if not res:
            print("No signatures.")
        for r in res:
            print(f"{r.field}: {r.signer} at {r.signed_at}\n  {r.summary}")
        return 0 if res and all(r.intact and r.valid for r in res) else 3
    elif c == "make-id":
        signing.create_self_signed(a.out, a.password, a.name, a.email)
        print(a.out)
    elif c == "convert":
        ext = os.path.splitext(a.out)[1].lower()
        d = _doc(a.input)
        if ext == ".docx":
            src = a.input
            if not a.input.lower().endswith(".pdf"):
                import tempfile
                src = tempfile.mktemp(suffix=".pdf")
                d.save(src)
            convert.to_docx(src, a.out)
        elif ext == ".xlsx":
            convert.tables_to_xlsx(d, a.out)
        elif ext in (".txt", ".html", ".md"):
            fn = {".txt": convert.to_text, ".html": convert.to_html, ".md": convert.to_markdown}[ext]
            open(a.out, "w", encoding="utf-8").write(fn(d))
        elif ext in (".png", ".jpg", ".jpeg", ".tif", ".tiff"):
            outdir = os.path.dirname(os.path.abspath(a.out))
            for p in convert.to_images(d, outdir, os.path.splitext(os.path.basename(a.out))[0], ext[1:], 150):
                print(p)
            return 0
        elif ext == ".pdf":
            _save(d, a.out)
            return 0
        else:
            raise ValueError("Unsupported output type " + ext)
        print(a.out)
    elif c == "info":
        from .core import docinfo
        d = _doc(a.input)
        for k, v in docinfo.info_summary(d, a.input):
            print(f"{k:22} {v}")
    elif c == "batch":
        files = sorted(glob.glob(os.path.join(a.indir, "*")))
        files = [f for f in files if os.path.isfile(f)]
        os.makedirs(a.outdir, exist_ok=True)
        res = batch.run(files, a.action, a.param, a.outdir, lambda d, t, m: (print(m, file=sys.stderr), True)[1])
        for p in res["outputs"]:
            print(p)
        for f, e in res["failed"]:
            print(f"failed: {f}: {e}", file=sys.stderr)
        return 1 if res["failed"] else 0
    return 0
