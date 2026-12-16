"""The command-line examples from the README, end to end."""
import pymupdf as fitz
import pytest

from pdfstudio.cli import main
from pdfstudio.core import ocr, pdfa
from tests.test_core import make_doc


@pytest.fixture
def src(tmp_path):
    p = tmp_path / "in.pdf"
    make_doc().save(p)
    return p


def run(*args):
    assert main([str(a) for a in args]) in (0, None)


def test_merge_split_info(src, tmp_path, capsys):
    out = tmp_path / "m.pdf"
    run("merge", out, src, src)
    assert fitz.open(out).page_count == 6
    run("split", "--every", 2, out, tmp_path / "parts")
    assert len(list((tmp_path / "parts").glob("*.pdf"))) == 3
    run("info", out)
    assert "Pages" in capsys.readouterr().out


def test_redact_named_patterns(src, tmp_path):
    out = tmp_path / "r.pdf"
    run("redact", "--pattern", "email", "--pattern", "phone", "--text", "lazy dog", src, out)
    text = fitz.open(out)[0].get_text()
    assert "jane.doe" not in text and "555-014" not in text and "lazy dog" not in text
    assert "quick brown fox" in text


def test_encrypt_number_watermark(src, tmp_path):
    run("number", "--template", "Page {n} of {N}", src, tmp_path / "n.pdf")
    assert "Page 2 of 3" in fitz.open(tmp_path / "n.pdf")[1].get_text()
    run("watermark", "--text", "DRAFT", tmp_path / "n.pdf", tmp_path / "w.pdf")
    run("encrypt", "--password", "secret", "--no-copy", tmp_path / "w.pdf", tmp_path / "e.pdf")
    d = fitz.open(tmp_path / "e.pdf")
    assert d.needs_pass and d.authenticate("secret")


def test_sign_verify(src, tmp_path, capsys):
    run("make-id", "--name", "Test Signer", "--password", "pw123456", tmp_path / "me.p12")
    run("sign", "--id", tmp_path / "me.p12", "--password", "pw123456", "--reason", "Approved",
        src, tmp_path / "s.pdf")
    capsys.readouterr()
    run("verify", "--trust", tmp_path / "me.cer", tmp_path / "s.pdf")
    out = capsys.readouterr().out.lower()
    assert "valid and trusted" in out


@pytest.mark.skipif(not ocr.available(), reason="Tesseract not installed")
def test_ocr(tmp_path):
    d = fitz.open()
    p = d.new_page()
    p.insert_text((72, 100), "Searchable invoice text", fontsize=28)
    pix = p.get_pixmap(dpi=200)
    scan = fitz.open()
    scan.new_page(width=p.rect.width, height=p.rect.height).insert_image(p.rect, pixmap=pix)
    scan.save(tmp_path / "scan.pdf")
    run("ocr", tmp_path / "scan.pdf", tmp_path / "o.pdf")
    assert "invoice" in fitz.open(tmp_path / "o.pdf")[0].get_text().lower()


@pytest.mark.skipif(not pdfa.ghostscript_exe(), reason="Ghostscript not installed")
def test_pdfa(src, tmp_path):
    run("pdfa", "--part", 2, src, tmp_path / "a.pdf")
    assert b"pdfaid" in (tmp_path / "a.pdf").read_bytes()
