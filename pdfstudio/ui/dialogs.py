"""Dialogs that need more than the generic FormDialog."""
from __future__ import annotations

import base64
import os

import pymupdf as fitz
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRect, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                               QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QMessageBox,
                               QPlainTextEdit, QPushButton, QSpinBox, QTabWidget, QTextBrowser, QVBoxLayout, QWidget)

from ..core import annotate, document
from . import common


# ---------------------------------------------------------------- handwritten signature
class _Pad(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumSize(520, 200)
        self.strokes: list[list[QPointF]] = []
        self.color = QColor("#1a2a6c")
        self.setCursor(Qt.CursorShape.CrossCursor)

    def mousePressEvent(self, e):
        self.strokes.append([e.position()])

    def mouseMoveEvent(self, e):
        if self.strokes:
            self.strokes[-1].append(e.position())
            self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor("white"))
        p.setPen(QPen(QColor(200, 200, 200), 1, Qt.PenStyle.DashLine))
        p.drawLine(20, self.height() - 40, self.width() - 20, self.height() - 40)
        self.draw(p, 1.0)

    def draw(self, p: QPainter, scale: float):
        pen = QPen(self.color, 3 * scale, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        for s in self.strokes:
            if len(s) < 2:
                continue
            path = QPainterPath(s[0] * scale)
            for q in s[1:]:
                path.lineTo(q * scale)
            p.drawPath(path)


class SignatureDialog(QDialog):
    """Draw, type or import a signature image. Result: PNG bytes with transparent background."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Signature")
        self.png: bytes | None = None
        v = QVBoxLayout(self)
        self.tabs = QTabWidget()
        v.addWidget(self.tabs)
        # draw
        self.pad = _Pad()
        w = QWidget()
        lv = QVBoxLayout(w)
        lv.addWidget(self.pad)
        row = QHBoxLayout()
        self.color = common.ColorButton("#1a2a6c")
        self.color.changed.connect(lambda c: (setattr(self.pad, "color", c), self.pad.update()))
        clear = QPushButton("Clear")
        clear.clicked.connect(lambda: (self.pad.strokes.clear(), self.pad.update()))
        row.addWidget(QLabel("Ink"))
        row.addWidget(self.color)
        row.addStretch(1)
        row.addWidget(clear)
        lv.addLayout(row)
        self.tabs.addTab(w, "Draw")
        # type
        t = QWidget()
        tf = QFormLayout(t)
        self.typed = QLineEdit(common.setting("author", ""))
        self.font = QComboBox()
        self.font.addItems(["Brush Script MT", "Segoe Script", "Lucida Handwriting", "Snell Roundhand", "URW Chancery L",
                            "Z003", "serif"])
        self.font.setEditable(True)
        tf.addRow("Name", self.typed)
        tf.addRow("Font", self.font)
        self.tabs.addTab(t, "Type")
        # image
        im = QWidget()
        il = QVBoxLayout(im)
        self.img_path = QLineEdit()
        b = QPushButton("Choose image…")
        b.clicked.connect(self._choose)
        il.addWidget(QLabel("Use a scan or photo of your signature (PNG with transparency works best)."))
        il.addWidget(self.img_path)
        il.addWidget(b)
        il.addStretch(1)
        self.tabs.addTab(im, "Image")
        self.remember = QCheckBox("Remember this signature on this computer")
        self.remember.setChecked(True)
        v.addWidget(self.remember)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

    def _choose(self):
        p, _ = QFileDialog.getOpenFileName(self, "Signature image", "", "Images (*.png *.jpg *.jpeg *.bmp *.webp)")
        if p:
            self.img_path.setText(p)

    def _ok(self):
        tab = self.tabs.currentIndex()
        if tab == 0:
            if not self.pad.strokes:
                QMessageBox.information(self, "Signature", "Draw your signature first.")
                return
            img = QImage(self.pad.width() * 3, self.pad.height() * 3, QImage.Format.Format_ARGB32)
            img.fill(Qt.GlobalColor.transparent)
            p = QPainter(img)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            self.pad.draw(p, 3.0)
            p.end()
        elif tab == 1:
            text = self.typed.text().strip()
            if not text:
                return
            f = QFont(self.font.currentText(), 96)
            f.setItalic(True)
            img = QImage(1600, 260, QImage.Format.Format_ARGB32)
            img.fill(Qt.GlobalColor.transparent)
            p = QPainter(img)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setFont(f)
            p.setPen(self.color.color())
            p.drawText(img.rect(), Qt.AlignmentFlag.AlignCenter, text)
            p.end()
        else:
            img = QImage(self.img_path.text())
            if img.isNull():
                QMessageBox.warning(self, "Signature", "That image could not be read.")
                return
        img = _trim(img)
        self.png = _png(img)
        if self.remember.isChecked():
            common.set_setting("signature_png", base64.b64encode(self.png).decode())
        self.accept()


def _trim(img: QImage) -> QImage:
    img = img.convertToFormat(QImage.Format.Format_ARGB32)
    w, h = img.width(), img.height()
    x0, y0, x1, y1 = w, h, 0, 0
    step = 2
    for y in range(0, h, step):
        for x in range(0, w, step):
            if img.pixelColor(x, y).alpha() > 10:
                x0, y0, x1, y1 = min(x0, x), min(y0, y), max(x1, x), max(y1, y)
    if x1 <= x0:
        return img
    pad = 8
    return img.copy(QRect(max(0, x0 - pad), max(0, y0 - pad), min(w, x1 - x0 + 2 * pad), min(h, y1 - y0 + 2 * pad)))


def _png(img: QImage) -> bytes:
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(ba)


def saved_signature() -> bytes | None:
    s = common.setting("signature_png", "")
    return base64.b64decode(s) if s else None


# ---------------------------------------------------------------- security
PERMS = [("Printing", "PRINT"), ("High-quality printing", "PRINT_HQ"), ("Copying text and images", "COPY"),
         ("Changing the document", "MODIFY"), ("Adding comments", "ANNOTATE"), ("Filling forms", "FORM"),
         ("Inserting, deleting and rotating pages", "ASSEMBLE"), ("Screen readers (accessibility)", "ACCESSIBILITY")]


class SecurityDialog(QDialog):
    def __init__(self, parent, current: document.Security | None):
        super().__init__(parent)
        self.setWindowTitle("Password protection")
        self.result_security: document.Security | None = current
        self.removed = False
        v = QVBoxLayout(self)
        g1 = QGroupBox("Require a password to open the document")
        g1.setCheckable(True)
        g1.setChecked(bool(current and current.user_pw))
        f1 = QFormLayout(g1)
        self.u1 = QLineEdit(current.user_pw if current else "")
        self.u2 = QLineEdit(current.user_pw if current else "")
        for e in (self.u1, self.u2):
            e.setEchoMode(QLineEdit.EchoMode.Password)
        f1.addRow("Password", self.u1)
        f1.addRow("Confirm", self.u2)
        v.addWidget(g1)
        self.g1 = g1
        g2 = QGroupBox("Restrict what others can do (permissions password)")
        g2.setCheckable(True)
        g2.setChecked(bool(current and current.permissions != -1))
        f2 = QGridLayout(g2)
        self.o1 = QLineEdit(current.owner_pw if current else "")
        self.o2 = QLineEdit(current.owner_pw if current else "")
        for e in (self.o1, self.o2):
            e.setEchoMode(QLineEdit.EchoMode.Password)
        f2.addWidget(QLabel("Permissions password"), 0, 0)
        f2.addWidget(self.o1, 0, 1)
        f2.addWidget(QLabel("Confirm"), 1, 0)
        f2.addWidget(self.o2, 1, 1)
        self.checks = {}
        perms = current.permissions if current and current.permissions != -1 else -1
        for k, (label, key) in enumerate(PERMS):
            c = QCheckBox("Allow " + label.lower())
            flag = int(getattr(fitz, "PDF_PERM_" + key))
            c.setChecked(perms == -1 or bool(perms & flag))
            self.checks[key] = c
            f2.addWidget(c, 2 + k // 2, k % 2)
        v.addWidget(g2)
        self.g2 = g2
        row = QHBoxLayout()
        row.addWidget(QLabel("Encryption"))
        self.method = QComboBox()
        self.method.addItem("AES 256-bit (recommended)", fitz.PDF_ENCRYPT_AES_256)
        self.method.addItem("AES 128-bit (Acrobat 7 and later)", fitz.PDF_ENCRYPT_AES_128)
        self.method.addItem("RC4 128-bit (old readers only)", fitz.PDF_ENCRYPT_RC4_128)
        row.addWidget(self.method, 1)
        v.addLayout(row)
        note = QLabel("Note: permission limits are honoured by well-behaved PDF readers but are not strong protection. "
                      "Only the open password actually encrypts the content against people who do not know it.")
        note.setWordWrap(True)
        v.addWidget(note)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        rm = bb.addButton("Remove all security", QDialogButtonBox.ButtonRole.DestructiveRole)
        rm.clicked.connect(self._remove)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

    def _remove(self):
        self.removed = True
        self.result_security = None
        self.accept()

    def _ok(self):
        if not self.g1.isChecked() and not self.g2.isChecked():
            self._remove()
            return
        if self.g1.isChecked() and (not self.u1.text() or self.u1.text() != self.u2.text()):
            QMessageBox.warning(self, "Password", "The open passwords are empty or do not match.")
            return
        if self.g2.isChecked() and (not self.o1.text() or self.o1.text() != self.o2.text()):
            QMessageBox.warning(self, "Password", "The permissions passwords are empty or do not match.")
            return
        if self.g1.isChecked() and self.g2.isChecked() and self.u1.text() == self.o1.text():
            QMessageBox.warning(self, "Password", "Use different passwords for opening and for permissions.")
            return
        perms = -1
        if self.g2.isChecked():
            perms = 0
            for key, c in self.checks.items():
                if c.isChecked():
                    perms |= int(getattr(fitz, "PDF_PERM_" + key))
        user = self.u1.text() if self.g1.isChecked() else ""
        owner = self.o1.text() if self.g2.isChecked() else (user or os.urandom(12).hex())
        self.result_security = document.Security(user_pw=user, owner_pw=owner, permissions=perms,
                                                 method=self.method.currentData())
        self.accept()


# ---------------------------------------------------------------- report viewer
class ReportDialog(QDialog):
    def __init__(self, parent, title: str, text: str = "", html: str = "", save_name: str = ""):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(720, 560)
        v = QVBoxLayout(self)
        view = QTextBrowser()
        view.setOpenExternalLinks(True)
        if html:
            view.setHtml(html)
        else:
            view.setPlainText(text)
        v.addWidget(view)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        if save_name:
            sb = bb.addButton("Save…", QDialogButtonBox.ButtonRole.ActionRole)

            def save():
                p, _ = QFileDialog.getSaveFileName(self, "Save report", save_name)
                if p:
                    with open(p, "w", encoding="utf-8") as fh:
                        fh.write(html or text)
            sb.clicked.connect(save)
        bb.rejected.connect(self.reject)
        bb.accepted.connect(self.accept)
        v.addWidget(bb)


# ---------------------------------------------------------------- batch
BATCH_OPS = [
    ("Make searchable (OCR)", "ocr", "Language code, e.g. eng or eng+deu"),
    ("Compress", "compress", "Image resolution in dpi, e.g. 120"),
    ("Convert to PDF/A-2b", "pdfa", ""),
    ("Add text watermark", "watermark", "Watermark text"),
    ("Add page numbers", "numbers", "Template, e.g. Page {n} of {N}"),
    ("Add Bates numbers", "bates", "Prefix, e.g. ACME-"),
    ("Protect with password", "encrypt", "Password"),
    ("Remove hidden information", "sanitize", ""),
    ("Flatten forms and comments", "flatten", ""),
    ("Apply redaction pattern", "redact", "Regular expression or pattern name, e.g. Email addresses"),
    ("Convert to Word (.docx)", "docx", ""),
    ("Convert to images (PNG)", "png", "Resolution in dpi, e.g. 150"),
    ("Convert to text (.txt)", "txt", ""),
    ("Convert Office/images to PDF", "topdf", ""),
]


class BatchDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Batch process files")
        self.resize(640, 520)
        v = QVBoxLayout(self)
        v.addWidget(QLabel("Apply one action to many files. Originals are not changed: results go to the output folder."))
        self.files = QListWidget()
        v.addWidget(self.files, 1)
        row = QHBoxLayout()
        add = QPushButton("Add files…")
        add.clicked.connect(self._add)
        addf = QPushButton("Add folder…")
        addf.clicked.connect(self._add_folder)
        clr = QPushButton("Clear")
        clr.clicked.connect(self.files.clear)
        for b in (add, addf, clr):
            row.addWidget(b)
        row.addStretch(1)
        v.addLayout(row)
        f = QFormLayout()
        self.op = QComboBox()
        for label, key, hint in BATCH_OPS:
            self.op.addItem(label, (key, hint))
        self.param = QLineEdit()
        self.op.currentIndexChanged.connect(self._hint)
        self.out = QLineEdit(common.setting("batch_out", os.path.expanduser("~")))
        ob = QPushButton("Browse…")
        ob.clicked.connect(lambda: self.out.setText(QFileDialog.getExistingDirectory(self, "Output folder", self.out.text())
                                                    or self.out.text()))
        orow = QHBoxLayout()
        orow.addWidget(self.out, 1)
        orow.addWidget(ob)
        f.addRow("Action", self.op)
        f.addRow("Setting", self.param)
        f.addRow("Output folder", orow)
        v.addLayout(f)
        self._hint()
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setText("Run")
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

    def _hint(self):
        key, hint = self.op.currentData()
        self.param.setPlaceholderText(hint or "No setting needed")
        self.param.setEnabled(bool(hint))

    def _add(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Add files", "", "Documents (*.pdf *.docx *.doc *.xlsx *.pptx *.odt "
                                                "*.png *.jpg *.jpeg *.tif *.tiff);;All files (*)")
        self.files.addItems(paths)

    def _add_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Add folder")
        if d:
            for name in sorted(os.listdir(d)):
                if name.lower().endswith(".pdf"):
                    self.files.addItem(os.path.join(d, name))

    def _ok(self):
        if not self.files.count():
            QMessageBox.information(self, "Batch", "Add some files first.")
            return
        if not os.path.isdir(self.out.text()):
            QMessageBox.warning(self, "Batch", "Choose an output folder that exists.")
            return
        common.set_setting("batch_out", self.out.text())
        self.accept()

    def job(self):
        return ([self.files.item(i).text() for i in range(self.files.count())], self.op.currentData()[0],
                self.param.text().strip(), self.out.text())
