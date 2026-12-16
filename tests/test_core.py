import os
from pathlib import Path

import pymupdf as fitz
import pytest

from pdfstudio.core import (annotate, convert, docinfo, document, forms, ocr, optimize, pages, pdfa,
                            signing, stamps, textedit)
from pdfstudio.core.document import PdfDoc


def make_doc(n=3) -> fitz.Document:
    d = fitz.open()
    for i in range(n):
        p = d.new_page(width=595, height=842)
        p.insert_text((72, 80), f"Chapter {i + 1}", fontsize=24)
        p.insert_text((72, 120), f"Contact jane.doe@example.com or 555-014-2233 on page {i + 1}.", fontsize=11)
        p.insert_text((72, 140), "The quick brown fox jumps over the lazy dog.", fontsize=11)
    return d


@pytest.fixture
def pdoc():
    return PdfDoc(make_doc())


@pytest.fixture
def pdf_path(tmp_path):
    p = tmp_path / "in.pdf"
    make_doc().save(p)
    return str(p)


def test_undo_redo(pdoc):
    with pdoc.edit("Rotate"):
        pages.rotate(pdoc.doc, [0], 90)
    assert pdoc.doc[0].rotation == 90
    pdoc.undo()
    assert pdoc.doc[0].rotation == 0
    pdoc.redo()
    assert pdoc.doc[0].rotation == 90


def test_edit_rolls_back_on_error(pdoc):
    with pytest.raises(ValueError):
        with pdoc.edit("Delete all"):
            pages.delete(pdoc.doc, [0, 1, 2])
    assert pdoc.page_count == 3 and not pdoc.can_undo


def test_page_ops(pdoc, tmp_path):
    d = pdoc.doc
    assert pages.parse_ranges("1-2,3", 3) == [0, 1, 2]
    assert pages.parse_ranges("", 3) == [0, 1, 2]
    with pytest.raises(ValueError):
        pages.parse_ranges("9", 3)
    pages.move(d, [2], 0)
    assert "Chapter 3" in d[0].get_text()
    pages.duplicate(d, [0])
    assert d.page_count == 4
    pages.insert_blank(d, 1, 612, 792)
    assert d[1].rect.width == 612
    pages.delete(d, [1])
    sub = pages.extract(d, [0, 1])
    assert sub.page_count == 2
    parts = pages.split_every(d, 2, str(tmp_path), "x")
    assert len(parts) == 2
    pages.crop(d, [0], 36, 36, 36, 36)
    assert round(d[0].rect.width) == 595 - 72
    up = pages.n_up(d, 4, pages.PAPER["A4"])
    assert up.page_count == 1
    pages.resize(d, [0], *pages.PAPER["Letter"])
    assert round(d[0].rect.width) == 612


def test_markup_and_move(pdoc):
    page = pdoc.doc[0]
    st = annotate.Style(color=(1, 1, 0))
    a = annotate.add_markup(page, fitz.Rect(60, 100, 300, 125), "highlight", st)
    assert a is not None
    assert "jane.doe" in annotate.selected_text(page, fitz.Rect(60, 105, 500, 125))
    r = annotate.add_rect(page, (100, 300, 200, 400), annotate.Style())
    x0 = r.rect.x0
    x = annotate.move_annot(page, r.xref, 10, 20)
    assert annotate.get_annot(page, x).rect.x0 == pytest.approx(x0 + 10, abs=1)
    ink = annotate.add_ink(page, [[(100, 500), (150, 520), (200, 500)]], annotate.Style())
    x2 = annotate.move_annot(page, ink.xref, 5, 5)
    assert annotate.get_annot(page, x2) is not None
    tb = annotate.add_textbox(page, (100, 600, 300, 640), "Hello", annotate.Style())
    annotate.set_props(page, tb.xref, content="Changed")
    assert annotate.get_annot(page, tb.xref).info["content"] == "Changed"
    annotate.add_note(page, (500, 50), "A note", annotate.Style(author="Me"))
    annotate.add_stamp(page, (300, 700, 500, 760), "Approved", annotate.Style())
    comments = annotate.list_comments(pdoc.doc)
    assert any(c["author"] == "Me" for c in comments)
    assert annotate.hit_test(page, (150, 350)) is not None


def test_redaction_removes_text(pdoc):
    m = annotate.find_matches(pdoc.doc, annotate.REDACTION_PATTERNS["Email addresses"], regex=True)
    assert len(m) == 3
    annotate.redact_matches(pdoc.doc, m)
    assert annotate.pending_redactions(pdoc.doc) == 3
    annotate.apply_redactions(pdoc.doc)
    assert "jane.doe" not in "".join(p.get_text() for p in pdoc.doc)
    assert "quick brown fox" in pdoc.doc[0].get_text()


def test_text_edit(pdoc):
    page = pdoc.doc[0]
    ln = textedit.line_at(page, (100, 137))
    assert ln and "quick brown fox" in ln.text
    textedit.replace_line(page, ln, "The slow red fox naps.")
    text = page.get_text()
    assert "slow red fox" in text and "quick brown" not in text
    assert "jane.doe" in text  # neighbouring line untouched


def test_text_edit_rotated(pdoc):
    page = pdoc.doc[1]
    page.set_rotation(90)
    ln = textedit.line_at(page, (100, 137))
    textedit.replace_line(page, ln, "Rotated edit")
    assert "Rotated edit" in page.get_text()


def test_encrypt_roundtrip(pdoc, tmp_path):
    pdoc.security = document.Security(user_pw="open", owner_pw="owner", permissions=int(fitz.PDF_PERM_PRINT))
    p = str(tmp_path / "enc.pdf")
    pdoc.save(p)
    with pytest.raises(document.PasswordRequired):
        PdfDoc.open(p)
    again = PdfDoc.open(p, "open")
    assert again.page_count == 3
    raw = fitz.open(p)
    assert raw.needs_pass
    raw.authenticate("open")
    assert "AES" in (raw.metadata["encryption"] or "")


def test_forms(tmp_path):
    d = make_doc(1)
    forms.add_field(d[0], (72, 200, 300, 222), "Text", "name")
    forms.add_field(d[0], (72, 240, 90, 258), "Check box", "agree")
    forms.add_field(d[0], (72, 280, 300, 302), "Drop-down", "plan", choices=["A", "B"])
    fs = forms.list_fields(d)
    assert {f.name for f in fs} == {"name", "agree", "plan"}
    forms.set_by_name(d, {"name": "Ana", "agree": True, "plan": "B"})
    v = forms.values(d)
    assert v["name"] == "Ana" and v["plan"] == "B" and v["agree"] not in ("Off", False, "")
    x = tmp_path / "f.xfdf"
    forms.export_xfdf(d, str(x))
    forms.reset(d)
    assert forms.values(d)["name"] == ""
    assert forms.import_xfdf(d, str(x)) == 3
    assert forms.values(d)["name"] == "Ana"
    forms.flatten(d)
    assert not list(d[0].widgets())
    assert "Ana" in d[0].get_text()


def test_stamps(pdoc):
    stamps.add_watermark(pdoc.doc, stamps.Watermark(text="DRAFT"))
    hf = stamps.HeaderFooter(footer_center="Page {n} of {N}", header_right="{bates}", bates_prefix="ACME")
    stamps.add_header_footer(pdoc.doc, hf)
    t = pdoc.doc[1].get_text()
    assert "DRAFT" in t and "Page 2 of 3" in t and "ACME000002" in t
    pdoc.doc[2].set_rotation(90)
    stamps.add_watermark(pdoc.doc, stamps.Watermark(text="ROT"), [2])
    assert "ROT" in pdoc.doc[2].get_text()


def test_compress(pdoc):
    big = make_doc(1)
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 2400, 2400), 0)
    pix.set_rect(pix.irect, (200, 120, 40))
    big[0].insert_image(fitz.Rect(0, 0, 595, 595), pixmap=pix)
    data = big.tobytes()
    small = optimize.compress_bytes(data, 72, 50)
    assert len(small) <= len(data)
    optimize.sanitize(pdoc.doc)
    assert not (pdoc.doc.metadata or {}).get("producer")


def test_docinfo(pdoc):
    docinfo.set_metadata(pdoc.doc, {"title": "T", "author": "A", "language": "en-US"})
    assert pdoc.doc.metadata["title"] == "T" and docinfo.get_language(pdoc.doc) == "en-US"
    assert docinfo.bookmarks_from_headings(pdoc.doc) == 3
    other = make_doc()
    other[1].insert_text((72, 400), "New paragraph added")
    report, s = docinfo.compare(pdoc.doc, other)
    assert s["pages_changed"] == 1 and "New paragraph added" in report
    assert docinfo.visual_diff(pdoc.doc, other).page_count == 3
    checks = docinfo.accessibility_check(pdoc.doc)
    assert any(name.startswith("Document title") and ok for name, ok, _ in checks)
    docinfo.fix_simple_accessibility(pdoc.doc)
    import tempfile
    with tempfile.NamedTemporaryFile(suffix=".txt", delete=False) as fh:
        fh.write(b"hello")
    name = docinfo.add_attachment(pdoc.doc, fh.name)
    assert docinfo.list_attachments(pdoc.doc)[0]["name"] == name


def test_convert(pdoc, pdf_path, tmp_path):
    out = convert.to_docx(pdf_path, str(tmp_path / "o.docx"))
    assert os.path.getsize(out) > 1000
    t = fitz.open()
    p = t.new_page()
    tab = [["Item", "Qty"], ["Pens", "4"], ["Paper", "10"]]
    for r, row in enumerate(tab):
        for c, val in enumerate(row):
            rect = fitz.Rect(72 + c * 120, 72 + r * 20, 192 + c * 120, 92 + r * 20)
            p.draw_rect(rect)
            p.insert_text(rect.bl + (4, -6), val)
    n = convert.tables_to_xlsx(t, str(tmp_path / "o.xlsx"))
    assert n >= 1
    imgs = convert.to_images(pdoc.doc, str(tmp_path), "pg", "png", 40)
    assert len(imgs) == 3
    assert "quick brown" in convert.to_text(pdoc.doc)
    assert "<section" in convert.to_html(pdoc.doc)
    assert "Chapter" in convert.to_markdown(pdoc.doc)


@pytest.mark.skipif(not convert.soffice_exe(), reason="LibreOffice not installed")
def test_office_import(tmp_path):
    from docx import Document as Docx  # installed with pdf2docx
    p = tmp_path / "w.docx"
    d = Docx()
    d.add_heading("Quarterly report", 1)
    d.add_paragraph("Revenue grew.")
    d.save(p)
    doc = document.load_any(p)
    assert "Quarterly report" in doc[0].get_text()


@pytest.mark.skipif(not ocr.available(), reason="Tesseract not installed")
def test_ocr(tmp_path):
    src = make_doc(1)
    pix = src[0].get_pixmap(dpi=200)
    scan = fitz.open()
    page = scan.new_page(width=595, height=842)
    page.insert_image(page.rect, pixmap=pix)
    assert ocr.page_needs_ocr(page)
    data, st = ocr.ocr_bytes(scan.tobytes(), "eng", 200)
    assert st["pages"] == 1 and st["words"] > 10
    text = fitz.open("pdf", data)[0].get_text().lower()
    assert "quick" in text and "fox" in text
    hits = fitz.open("pdf", data)[0].search_for("brown")
    assert hits and 60 < hits[0].x0 < 300   # text layer lines up with the scan


@pytest.mark.skipif(not pdfa.ghostscript_exe(), reason="Ghostscript not installed")
def test_pdfa(pdf_path, tmp_path):
    out = pdfa.convert(pdf_path, str(tmp_path / "a.pdf"), part=2)
    passed, tool, report = pdfa.validate(out)
    assert "FAIL" not in report.split("\n", 2)[-1].replace("No embedded files", ""), report
    assert "pdfaid" in fitz.open(out).get_xml_metadata()


def test_sign_and_verify(pdf_path, tmp_path):
    p12 = str(tmp_path / "me.p12")
    signing.create_self_signed(p12, "pw", "Test Signer", "t@example.com", "Acme", "US")
    out = str(tmp_path / "signed.pdf")
    signing.sign_file(pdf_path, out, signing.SignRequest(p12, "pw", page=0, rect=(350, 700, 550, 760),
                                                          reason="Approval", location="Office"))
    res = signing.verify_file(out)
    assert len(res) == 1 and res[0].intact and res[0].valid and not res[0].trusted
    trusted = signing.verify_file(out, trusted_certs=[str(tmp_path / "me.cer")])
    assert trusted[0].trusted
    # second signature keeps the first valid
    out2 = str(tmp_path / "signed2.pdf")
    signing.sign_file(out, out2, signing.SignRequest(p12, "pw", field_name="Signature2", page=0,
                                                     rect=(350, 620, 550, 680)))
    both = signing.verify_file(out2)
    assert len(both) == 2 and all(s.intact for s in both)
    # tampering is detected
    data = bytearray(Path(out).read_bytes())
    i = data.find(b"quick")
    if i < 0:  # content is compressed: rewrite the whole file instead
        d = fitz.open(out)
        d[0].insert_text((72, 300), "tampered")
        d.save(str(tmp_path / "t.pdf"), incremental=False)
        res = signing.verify_file(str(tmp_path / "t.pdf"))
        assert not res or not res[0].intact


def test_fonts_registered_after_resize(pdoc):
    """Text added on top of wrapped (resized / n-up) pages must have its font on the page itself."""
    import re as _re
    doc = pdoc.doc
    pages.resize(doc, range(doc.page_count), 842, 1191)
    stamps.add_header_footer(doc, stamps.HeaderFooter(footer_center="Page {n} of {N}"))
    stamps.add_watermark(doc, stamps.Watermark(text="DRAFT"))
    annotate.add_plain_text(doc[0], (50, 50), "Note", 12, (0, 0, 0))
    doc = fitz.open("pdf", doc.tobytes())
    for page in doc:
        res = doc.xref_get_key(page.xref, "Resources")
        rx = int(res[1].split()[0]) if res[0] == "xref" else None
        for x in page.get_contents():
            for name in set(_re.findall(rb"/(\w+)\s+[-\d.]+\s+Tf", doc.xref_stream(x))):
                key = f"Font/{name.decode()}"
                found = doc.xref_get_key(rx, key) if rx else doc.xref_get_key(page.xref, "Resources/" + key)
                assert found[0] != "null", f"page {page.number}: font /{name.decode()} missing"
