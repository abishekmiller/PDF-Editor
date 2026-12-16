"""Document model: wraps a PyMuPDF document with undo/redo, safe saving and security settings."""
from __future__ import annotations

import os
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf as fitz

# Formats MuPDF opens natively (converted to PDF on open when not already PDF).
NATIVE_EXT = {".pdf", ".xps", ".oxps", ".epub", ".mobi", ".fb2", ".cbz", ".cbr", ".svg",
              ".png", ".jpg", ".jpeg", ".jpx", ".jp2", ".bmp", ".gif", ".tif", ".tiff",
              ".pnm", ".pgm", ".pbm", ".ppm", ".pam", ".psd", ".webp", ".jxr",
              ".txt", ".html", ".htm", ".xhtml", ".xml"}
# Formats converted through LibreOffice.
OFFICE_EXT = {".doc", ".docx", ".odt", ".rtf", ".xls", ".xlsx", ".ods", ".csv",
              ".ppt", ".pptx", ".odp", ".odg", ".vsd", ".vsdx", ".pub", ".wpd", ".pages", ".numbers", ".key"}


class PasswordRequired(Exception):
    """Raised when a document is encrypted and no (or a wrong) password was given."""


@dataclass
class Security:
    """Encryption settings applied when the document is saved."""
    user_pw: str = ""
    owner_pw: str = ""
    permissions: int = -1          # -1 = all allowed
    method: int = fitz.PDF_ENCRYPT_AES_256

    def save_kwargs(self) -> dict:
        perms = self.permissions if self.permissions != -1 else int(
            fitz.PDF_PERM_ACCESSIBILITY | fitz.PDF_PERM_PRINT | fitz.PDF_PERM_COPY | fitz.PDF_PERM_ANNOTATE
            | fitz.PDF_PERM_MODIFY | fitz.PDF_PERM_FORM | fitz.PDF_PERM_ASSEMBLE | fitz.PDF_PERM_PRINT_HQ)
        return {"encryption": self.method, "user_pw": self.user_pw,
                "owner_pw": self.owner_pw or self.user_pw, "permissions": perms}


def load_any(path: str | os.PathLike, password: str | None = None) -> fitz.Document:
    """Open any supported file and return it as a PDF document."""
    p = Path(path)
    ext = p.suffix.lower()
    if ext in OFFICE_EXT:
        from . import convert
        data = convert.office_to_pdf_bytes(p)
        return fitz.open("pdf", data)
    doc = fitz.open(str(p))
    if doc.needs_pass:
        if not password or not doc.authenticate(password):
            doc.close()
            raise PasswordRequired(str(p))
    if not doc.is_pdf:
        data = doc.convert_to_pdf()
        doc.close()
        doc = fitz.open("pdf", data)
    return doc


class PdfDoc:
    """An open document with an undo history made of full-document snapshots."""

    MAX_UNDO = 40

    def __init__(self, doc: fitz.Document, path: str | None = None):
        self.doc = doc
        self.path = path
        self.dirty = False
        self.security: Security | None = None
        self._undo: list[tuple[str, bytes]] = []
        self._redo: list[tuple[str, bytes]] = []

    # ---------- construction ----------
    @classmethod
    def open(cls, path: str, password: str | None = None) -> "PdfDoc":
        doc = load_any(path, password)
        is_pdf_file = Path(path).suffix.lower() == ".pdf"
        pd = cls(doc, path if is_pdf_file else None)
        if password:
            # Re-encrypt with the same password on save (AES-256) unless the user changes it.
            pd.security = Security(user_pw=password, owner_pw=password)
        if not is_pdf_file:
            pd.dirty = True
        return pd

    @classmethod
    def new(cls, width: float = 595.28, height: float = 841.89, pages: int = 1) -> "PdfDoc":
        doc = fitz.open()
        for _ in range(pages):
            doc.new_page(width=width, height=height)
        pd = cls(doc)
        pd.dirty = True
        return pd

    @classmethod
    def from_bytes(cls, data: bytes, path: str | None = None) -> "PdfDoc":
        return cls(fitz.open("pdf", data), path)

    # ---------- history ----------
    def snapshot(self) -> bytes:
        return self.doc.tobytes(garbage=0)

    def checkpoint(self, label: str) -> None:
        self._undo.append((label, self.snapshot()))
        if len(self._undo) > self.MAX_UNDO:
            self._undo.pop(0)
        self._redo.clear()
        self.dirty = True

    @contextmanager
    def edit(self, label: str):
        """Record an undo step; roll back if the block raises."""
        self.checkpoint(label)
        try:
            yield self.doc
        except Exception:
            _, data = self._undo.pop()
            self._load_bytes(data)
            raise

    def replace_bytes(self, data: bytes, label: str) -> None:
        """Replace the whole document with new PDF bytes as one undo step."""
        self.checkpoint(label)
        self._load_bytes(data)

    def _load_bytes(self, data: bytes) -> None:
        old = self.doc
        self.doc = fitz.open("pdf", data)
        old.close()

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    def undo_label(self) -> str:
        return self._undo[-1][0] if self._undo else ""

    def redo_label(self) -> str:
        return self._redo[-1][0] if self._redo else ""

    def undo(self) -> str | None:
        if not self._undo:
            return None
        label, data = self._undo.pop()
        self._redo.append((label, self.snapshot()))
        self._load_bytes(data)
        self.dirty = True
        return label

    def redo(self) -> str | None:
        if not self._redo:
            return None
        label, data = self._redo.pop()
        self._undo.append((label, self.snapshot()))
        self._load_bytes(data)
        self.dirty = True
        return label

    # ---------- saving ----------
    def save_bytes(self, compress: bool = True) -> bytes:
        kw = dict(garbage=3 if compress else 1, deflate=compress, deflate_images=compress,
                  deflate_fonts=compress, use_objstms=1 if compress else 0)
        if self.security:
            kw.update(self.security.save_kwargs())
        return self.doc.tobytes(**kw)

    def save(self, path: str | None = None, compress: bool = True) -> str:
        """Write the document atomically (temp file then rename)."""
        target = path or self.path
        if not target:
            raise ValueError("No file name given")
        data = self.save_bytes(compress)
        folder = os.path.dirname(os.path.abspath(target))
        fd, tmp = tempfile.mkstemp(suffix=".pdf", dir=folder)
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            os.replace(tmp, target)
        except Exception:
            if os.path.exists(tmp):
                os.remove(tmp)
            raise
        self.path = target
        self.dirty = False
        return target

    # ---------- info ----------
    @property
    def page_count(self) -> int:
        return self.doc.page_count

    @property
    def title(self) -> str:
        if self.path:
            return os.path.basename(self.path)
        return "Untitled.pdf"

    def has_signatures(self) -> bool:
        for page in self.doc:
            for w in page.widgets() or []:
                if w.field_type == fitz.PDF_WIDGET_TYPE_SIGNATURE and w.field_value:
                    return True
        try:
            return bool(self.doc.get_sigflags() > 0) and any(
                w.field_type == fitz.PDF_WIDGET_TYPE_SIGNATURE for p in self.doc for w in (p.widgets() or []))
        except Exception:
            return False

    def close(self) -> None:
        self.doc.close()
