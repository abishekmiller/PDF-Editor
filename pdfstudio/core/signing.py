"""Digital signatures (PAdES) with pyHanko: sign, certify, timestamp and verify.

Signing always writes a new file with an incremental update, which is what keeps earlier
signatures valid. Any later full re-save of the file breaks the signatures it contains.
"""
from __future__ import annotations

import datetime as dt
import io
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf as fitz


@dataclass
class SignRequest:
    p12_path: str
    p12_password: str
    field_name: str = "Signature1"
    page: int = 0                         # zero-based
    rect: tuple[float, float, float, float] | None = None   # PyMuPDF coords (unrotated, top-left origin)
    reason: str = ""
    location: str = ""
    contact: str = ""
    certify: bool = False                 # certification (DocMDP) signature
    docmdp: str = "fill_forms"            # no_changes | fill_forms | annotate
    tsa_url: str = ""                     # RFC 3161 time-stamp server -> PAdES B-T
    stamp_text: str = "Digitally signed by %(signer)s\nDate: %(ts)s"
    doc_password: str = ""                # if the PDF is encrypted
    image_path: str = ""                  # optional signature picture shown in the box


@dataclass
class SigStatus:
    field: str
    signer: str
    signed_at: str
    intact: bool
    valid: bool
    trusted: bool
    coverage: str
    modification: str
    timestamped: bool
    summary: str
    details: str = ""


def _to_pdf_box(path: str, page_no: int, rect) -> tuple[float, float, float, float]:
    doc = fitz.open(path)
    try:
        page = doc[page_no]
        r = fitz.Rect(rect) * ~page.transformation_matrix
        r.normalize()
        return (r.x0, r.y0, r.x1, r.y1)
    finally:
        doc.close()


def sign_file(src: str, dst: str, req: SignRequest) -> str:
    from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
    from pyhanko.sign import fields, signers, timestamps
    from pyhanko.sign.fields import MDPPerm, SigFieldSpec
    from pyhanko import stamp
    from pyhanko.pdf_utils import images as pdfimages

    signer = signers.SimpleSigner.load_pkcs12(pfx_file=req.p12_path,
                                              passphrase=req.p12_password.encode() if req.p12_password else None)
    if signer is None:
        raise ValueError("Could not open the certificate file. Check the file and its password.")
    box = _to_pdf_box(src, req.page, req.rect) if req.rect else None
    perm = {"no_changes": MDPPerm.NO_CHANGES, "fill_forms": MDPPerm.FILL_FORMS,
            "annotate": MDPPerm.ANNOTATE}[req.docmdp]
    with open(src, "rb") as inf:
        w = IncrementalPdfFileWriter(inf, strict=False)
        if w.prev.encrypted:
            w.encrypt(req.doc_password)
        existing = {f for f, _, _ in fields.enumerate_sig_fields(w.prev)}
        if req.field_name not in existing:
            fields.append_signature_field(w, SigFieldSpec(sig_field_name=req.field_name, on_page=req.page, box=box))
        meta = signers.PdfSignatureMetadata(
            field_name=req.field_name, reason=req.reason or None, location=req.location or None,
            contact_info=req.contact or None, certify=req.certify, docmdp_permissions=perm,
            subfilter=fields.SigSeedSubFilter.PADES, md_algorithm="sha256",
            use_pades_lta=False)
        ts = timestamps.HTTPTimeStamper(req.tsa_url) if req.tsa_url else None
        style_kw = {"stamp_text": req.stamp_text, "border_width": 1}
        if req.image_path:
            style_kw["background"] = pdfimages.PdfImage(req.image_path)
            style_kw["background_opacity"] = 0.9
        style = stamp.TextStampStyle(**style_kw)
        pdf_signer = signers.PdfSigner(meta, signer=signer, timestamper=ts, stamp_style=style)
        out = io.BytesIO()
        pdf_signer.sign_pdf(w, output=out)
    Path(dst).write_bytes(out.getvalue())
    return dst


def create_self_signed(p12_path: str, password: str, name: str, email: str = "", org: str = "",
                       country: str = "", years: int = 3) -> str:
    """Make a self-signed signing certificate (PKCS#12 .p12) for personal use or testing."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives.serialization import pkcs12
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    attrs = [x509.NameAttribute(NameOID.COMMON_NAME, name)]
    if org:
        attrs.append(x509.NameAttribute(NameOID.ORGANIZATION_NAME, org))
    if country:
        attrs.append(x509.NameAttribute(NameOID.COUNTRY_NAME, country[:2].upper()))
    if email:
        attrs.append(x509.NameAttribute(NameOID.EMAIL_ADDRESS, email))
    subject = x509.Name(attrs)
    now = dt.datetime.now(dt.timezone.utc)
    builder = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key())
               .serial_number(x509.random_serial_number()).not_valid_before(now - dt.timedelta(minutes=5))
               .not_valid_after(now + dt.timedelta(days=365 * years))
               .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=True, key_encipherment=False,
                                            data_encipherment=False, key_agreement=False, key_cert_sign=False,
                                            crl_sign=False, encipher_only=False, decipher_only=False), critical=True)
               .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.EMAIL_PROTECTION,
                                                     x509.ObjectIdentifier("1.3.6.1.4.1.311.10.3.12")]), critical=False)
               .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True))
    if email:
        builder = builder.add_extension(x509.SubjectAlternativeName([x509.RFC822Name(email)]), critical=False)
    cert = builder.sign(key, hashes.SHA256())
    enc = (serialization.BestAvailableEncryption(password.encode()) if password
           else serialization.NoEncryption())
    data = pkcs12.serialize_key_and_certificates(name.encode(), key, cert, None, enc)
    Path(p12_path).write_bytes(data)
    # Also write the public certificate so others can add it to their trusted list.
    Path(p12_path).with_suffix(".cer").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    return p12_path


def verify_file(path: str, trusted_certs: list[str] | None = None, online: bool = False,
                password: str = "") -> list[SigStatus]:
    from pyhanko.keys import load_cert_from_pemder
    from pyhanko.pdf_utils.reader import PdfFileReader
    from pyhanko.sign.validation import validate_pdf_signature
    from pyhanko_certvalidator import ValidationContext

    import logging
    for name in ("pyhanko", "pyhanko_certvalidator"):
        logging.getLogger(name).setLevel(logging.CRITICAL)   # untrusted IDs are reported in the result instead
    roots = [load_cert_from_pemder(p) for p in (trusted_certs or [])]
    out: list[SigStatus] = []
    with open(path, "rb") as fh:
        r = PdfFileReader(fh, strict=False)
        if r.encrypted:
            r.decrypt(password)
        for sig in r.embedded_signatures:
            vc = ValidationContext(trust_roots=roots or None, extra_trust_roots=roots or None,
                                   allow_fetching=online, revocation_mode="soft-fail")
            try:
                st = validate_pdf_signature(sig, vc)
            except Exception as e:  # malformed signature
                out.append(SigStatus(sig.field_name, "?", "", False, False, False, "", "", False,
                                     f"Could not check this signature: {e}"))
                continue
            signer = st.signing_cert.subject.human_friendly if st.signing_cert else "?"
            when = st.signer_reported_dt.strftime("%Y-%m-%d %H:%M %Z") if st.signer_reported_dt else ""
            cov = st.coverage.name if st.coverage else ""
            mod = st.modification_level.name if getattr(st, "modification_level", None) else ""
            ts = bool(getattr(st, "timestamp_validity", None))
            if not st.intact:
                summary = "Invalid: the document was changed after it was signed, or the signature is damaged."
            elif not st.valid:
                summary = "Invalid: the signature does not match the certificate."
            elif not st.trusted:
                summary = "Signature is intact, but the signer's certificate is not in your trusted list."
            else:
                summary = "Valid and trusted signature."
            if st.intact and cov and cov != "ENTIRE_FILE":
                summary += " The file was updated after signing (allowed changes: %s)." % (mod or "unknown")
            try:
                details = st.pretty_print_details()
            except Exception:
                details = ""
            out.append(SigStatus(sig.field_name, signer, when, st.intact, st.valid, st.trusted, cov, mod, ts,
                                 summary, details))
    return out


def list_signature_fields(path: str) -> list[str]:
    from pyhanko.pdf_utils.reader import PdfFileReader
    from pyhanko.sign import fields
    with open(path, "rb") as fh:
        r = PdfFileReader(fh, strict=False)
        return [name for name, _, _ in fields.enumerate_sig_fields(r)]
