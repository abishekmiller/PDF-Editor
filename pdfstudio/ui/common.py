"""Shared UI helpers: icons, settings, form dialogs, colour buttons, background tasks."""
from __future__ import annotations

import os
import traceback
from typing import Any, Callable

from PySide6.QtCore import QByteArray, QObject, QSettings, QSize, Qt, QThread, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (QApplication, QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox,
                               QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                               QMessageBox, QPlainTextEdit, QProgressDialog, QPushButton, QSpinBox, QToolButton,
                               QVBoxLayout, QWidget)

ORG, APP = "PDFStudio", "PDF Studio"
ACCENT = "#c8371e"


def settings() -> QSettings:
    return QSettings(ORG, APP)


def setting(key: str, default: Any = None, typ=None):
    s = settings()
    if typ is None:
        return s.value(key, default)
    return s.value(key, default, type=typ)


def set_setting(key: str, value: Any) -> None:
    settings().setValue(key, value)


def apply_tool_paths() -> None:
    """Push external tool paths from Preferences into the environment the core reads."""
    for key, env in (("paths/ghostscript", "PDFSTUDIO_GS"), ("paths/soffice", "PDFSTUDIO_SOFFICE"),
                     ("paths/tesseract", "PDFSTUDIO_TESSERACT"), ("paths/tessdata", "TESSDATA_PREFIX"),
                     ("paths/unicode_font", "PDFSTUDIO_UNICODE_FONT")):
        v = setting(key, "")
        if v:
            os.environ[env] = v
        elif env in os.environ and env != "TESSDATA_PREFIX":
            os.environ.pop(env, None)
    from ..core import fonts
    fonts.unicode_font.cache_clear()


# ---------- icons (Feather-style strokes drawn from SVG paths, tinted for light/dark) ----------
ICONS = {
    "open": "M3 7h6l2 2h10v10H3z", "save": "M5 3h11l3 3v15H5zM8 3v5h7V3M8 21v-7h8v7",
    "print": "M6 9V3h12v6M6 17H4v-7h16v7h-2M7 14h10v7H7z", "undo": "M9 14L4 9l5-5M4 9h11a5 5 0 0 1 0 10h-3",
    "redo": "M15 14l5-5-5-5M20 9H9a5 5 0 0 0 0 10h3", "zoomin": "M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM21 21l-5-5M8 11h6M11 8v6",
    "zoomout": "M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM21 21l-5-5M8 11h6", "fitw": "M3 12h18M7 8l-4 4 4 4M17 8l4 4-4 4",
    "fitp": "M5 3h14v18H5zM9 8h6M9 12h6", "prev": "M15 5l-7 7 7 7", "next": "M9 5l7 7-7 7",
    "select": "M5 3l13 7.5-6 1.8-3 6.2z", "hand": "M8 13V5a1.5 1.5 0 0 1 3 0v6M11 11V4a1.5 1.5 0 0 1 3 0v7M14 11V5a1.5 1.5 0 0 1 3 0v7M17 12V8a1.5 1.5 0 0 1 3 0v6a7 7 0 0 1-7 7h-1a7 7 0 0 1-6-3l-3-5a1.5 1.5 0 0 1 2.5-1.5L8 14",
    "edittext": "M4 20h4L19 9l-4-4L4 16zM13 7l4 4", "typewriter": "M5 5h14M12 5v14M9 19h6",
    "textbox": "M3 5h18v14H3zM7 9h10M12 9v7", "note": "M5 4h14v11l-5 5H5zM14 20v-5h5",
    "highlight": "M4 20h16M7 15l9-9 3 3-9 9H7z", "underline": "M7 4v6a5 5 0 0 0 10 0V4M5 20h14",
    "strikeout": "M5 12h14M16 6.5C15 5 13.5 4.5 12 4.5 9.5 4.5 8 6 8 7.5c0 4 8 2.5 8 7.5 0 2-2 3.5-4.5 3.5-2 0-3.5-1-4.5-2.5",
    "ink": "M3 17c3-6 6 4 9-2s6-6 9-2", "line": "M5 19L19 5", "arrow": "M5 19L19 5M10 5h9v9",
    "rect": "M4 6h16v12H4z", "ellipse": "M4 12a8 6 0 1 0 16 0a8 6 0 1 0-16 0",
    "stamp": "M9 3h6l-1 8h4l2 4H4l2-4h4zM4 19h16", "image": "M4 5h16v14H4zM4 16l5-5 4 4 3-3 4 4M15 9h.01",
    "signature": "M3 17c3 0 4-9 7-9s-2 9 2 9 3-4 5-4 2 3 4 3M3 21h18", "redact": "M3 8h18v8H3zM7 12h10",
    "link": "M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1",
    "field": "M3 7h18v10H3zM7 12h4", "rotatel": "M4 4v5h5M4.5 9A8 8 0 1 1 6 18", "rotater": "M20 4v5h-5M19.5 9A8 8 0 1 0 18 18",
    "delete": "M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3", "search": "M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM21 21l-5-5",
    "pages": "M7 3h10v14H7zM4 7v14h10", "bookmark": "M6 3h12v18l-6-5-6 5z", "comment": "M4 5h16v11H9l-5 4z",
    "attach": "M20 11l-8.5 8.5a5 5 0 0 1-7-7L13 4a3.5 3.5 0 0 1 5 5l-8.5 8.5a2 2 0 0 1-3-3L14 7",
    "lock": "M6 11h12v10H6zM8 11V7a4 4 0 0 1 8 0v4", "ocr": "M4 8V4h4M16 4h4v4M20 16v4h-4M8 20H4v-4M8 12h8",
    "shield": "M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z", "check": "M5 12l5 5 9-10",
}


def icon(name: str, color: str | None = None) -> QIcon:
    d = ICONS.get(name)
    if not d:
        return QIcon()
    if color is None:
        pal = QApplication.palette()
        color = pal.color(pal.ColorRole.WindowText).name()
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" '
           f'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="{d}"/></svg>')
    r = QSvgRenderer(QByteArray(svg.encode()))
    ic = QIcon()
    for size in (16, 20, 24, 32, 48):
        img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
        p = QPainter(img)
        r.render(p)
        p.end()
        ic.addPixmap(QPixmap.fromImage(img))
    return ic


# ---------- colours ----------
def rgb_to_q(c) -> QColor:
    return QColor.fromRgbF(*c) if c else QColor()


def q_to_rgb(q: QColor) -> tuple[float, float, float]:
    return (q.redF(), q.greenF(), q.blueF())


class ColorButton(QToolButton):
    changed = Signal(QColor)

    def __init__(self, color: QColor | str = ACCENT, allow_none=False, parent=None):
        super().__init__(parent)
        self._color = QColor(color) if color is not None else QColor()
        self.allow_none = allow_none
        self.setToolTip("Colour")
        self.clicked.connect(self.pick)
        self.setMinimumSize(32, 28)
        self._paint()

    def color(self) -> QColor:
        return self._color

    def rgb(self):
        return q_to_rgb(self._color) if self._color.isValid() else None

    def set_color(self, c: QColor) -> None:
        self._color = QColor(c)
        self._paint()

    def pick(self) -> None:
        opts = QColorDialog.ColorDialogOption.ShowAlphaChannel if False else QColorDialog.ColorDialogOption(0)
        c = QColorDialog.getColor(self._color if self._color.isValid() else QColor(ACCENT), self, "Choose colour", opts)
        if c.isValid():
            self.set_color(c)
            self.changed.emit(c)
        elif self.allow_none:
            pass

    def _paint(self) -> None:
        pm = QPixmap(22, 22)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._color.isValid():
            p.setBrush(self._color)
            p.setPen(QColor(0, 0, 0, 90))
            p.drawRoundedRect(2, 2, 18, 18, 4, 4)
        else:
            p.setPen(QColor(150, 150, 150))
            p.drawRoundedRect(2, 2, 18, 18, 4, 4)
            p.drawLine(4, 18, 18, 4)
        p.end()
        self.setIcon(QIcon(pm))
        self.setIconSize(QSize(22, 22))


# ---------- form dialog builder ----------
class FormDialog(QDialog):
    """Small helper to build settings dialogs quickly and read their values."""

    def __init__(self, parent, title: str, intro: str = "", ok_text: str = "OK"):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(460)
        self.lay = QVBoxLayout(self)
        if intro:
            lab = QLabel(intro)
            lab.setWordWrap(True)
            self.lay.addWidget(lab)
        self.form = QFormLayout()
        self.form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        self.lay.addLayout(self.form)
        self.w: dict[str, QWidget] = {}
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText(ok_text)
        self.buttons.accepted.connect(self._accept)
        self.buttons.rejected.connect(self.reject)
        self.validator: Callable[[], str | None] | None = None

    def finish(self) -> "FormDialog":
        self.lay.addStretch(1)
        self.lay.addWidget(self.buttons)
        return self

    def _accept(self):
        if self.validator:
            err = self.validator()
            if err:
                QMessageBox.warning(self, self.windowTitle(), err)
                return
        self.accept()

    def add(self, key: str, label: str, widget: QWidget, tip: str = "") -> QWidget:
        if tip:
            widget.setToolTip(tip)
        self.form.addRow(label, widget)
        self.w[key] = widget
        return widget

    def text(self, key, label, value="", placeholder="", password=False, tip=""):
        e = QLineEdit(str(value or ""))
        e.setPlaceholderText(placeholder)
        if password:
            e.setEchoMode(QLineEdit.EchoMode.Password)
        return self.add(key, label, e, tip)

    def multiline(self, key, label, value="", height=90):
        e = QPlainTextEdit(value)
        e.setFixedHeight(height)
        return self.add(key, label, e)

    def number(self, key, label, value=0, lo=0, hi=10000, step=1, decimals=0, suffix=""):
        if decimals:
            e = QDoubleSpinBox()
            e.setDecimals(decimals)
        else:
            e = QSpinBox()
        e.setRange(lo, hi)
        e.setSingleStep(step)
        e.setValue(value)
        if suffix:
            e.setSuffix(suffix)
        return self.add(key, label, e)

    def choice(self, key, label, options, current=None):
        e = QComboBox()
        for o in options:
            if isinstance(o, tuple):
                e.addItem(o[0], o[1])
            else:
                e.addItem(str(o), o)
        if current is not None:
            i = e.findData(current)
            e.setCurrentIndex(max(0, i))
        return self.add(key, label, e)

    def check(self, key, label, value=False, text=""):
        e = QCheckBox(text)
        e.setChecked(bool(value))
        return self.add(key, label, e)

    def color(self, key, label, value=ACCENT):
        return self.add(key, label, ColorButton(value))

    def file(self, key, label, value="", filt="All files (*)", save=False, folder=False):
        box = QWidget()
        h = QHBoxLayout(box)
        h.setContentsMargins(0, 0, 0, 0)
        e = QLineEdit(value)
        b = QPushButton("Browse…")

        def browse():
            if folder:
                p = QFileDialog.getExistingDirectory(self, label, e.text() or os.path.expanduser("~"))
            elif save:
                p, _ = QFileDialog.getSaveFileName(self, label, e.text(), filt)
            else:
                p, _ = QFileDialog.getOpenFileName(self, label, e.text(), filt)
            if p:
                e.setText(p)
        b.clicked.connect(browse)
        h.addWidget(e, 1)
        h.addWidget(b)
        self.form.addRow(label, box)
        self.w[key] = e
        return e

    def note(self, text: str):
        lab = QLabel(text)
        lab.setWordWrap(True)
        lab.setStyleSheet("color: palette(placeholder-text);")
        self.form.addRow(lab)

    def value(self, key):
        w = self.w[key]
        if isinstance(w, QLineEdit):
            return w.text()
        if isinstance(w, QPlainTextEdit):
            return w.toPlainText()
        if isinstance(w, (QSpinBox, QDoubleSpinBox)):
            return w.value()
        if isinstance(w, QComboBox):
            return w.currentData()
        if isinstance(w, QCheckBox):
            return w.isChecked()
        if isinstance(w, ColorButton):
            return w.rgb()
        return None

    def values(self) -> dict:
        return {k: self.value(k) for k in self.w}


# ---------- background tasks ----------
class _Worker(QThread):
    progressed = Signal(int, int, str)
    finished_ok = Signal(object)
    failed = Signal(str, str)

    def __init__(self, fn: Callable):
        super().__init__()
        self.fn = fn
        self.cancelled = False

    def report(self, done: int, total: int, msg: str = "") -> bool:
        self.progressed.emit(done, total, msg)
        return not self.cancelled

    def run(self):
        try:
            self.finished_ok.emit(self.fn(self.report))
        except Exception as e:  # noqa: BLE001 - shown to the user
            self.failed.emit(str(e) or e.__class__.__name__, traceback.format_exc())


_running: list[_Worker] = []


def run_task(parent: QWidget, title: str, fn: Callable[[Callable], Any], on_done: Callable[[Any], None],
             on_fail: Callable[[str], None] | None = None) -> None:
    """Run fn(progress) in a thread with a progress dialog. fn must not touch the open document."""
    dlg = QProgressDialog(title, "Cancel", 0, 0, parent)
    dlg.setWindowTitle(title)
    dlg.setWindowModality(Qt.WindowModality.WindowModal)
    dlg.setMinimumDuration(300)
    dlg.setAutoClose(False)
    dlg.setAutoReset(False)
    w = _Worker(fn)
    _running.append(w)

    def prog(done, total, msg):
        if total:
            dlg.setMaximum(total)
            dlg.setValue(done)
        if msg:
            dlg.setLabelText(msg)

    def finish():
        dlg.close()
        if w in _running:
            _running.remove(w)

    def ok(res):
        finish()
        if not w.cancelled:
            on_done(res)

    def bad(msg, tb):
        finish()
        if on_fail:
            on_fail(msg)
        else:
            box = QMessageBox(QMessageBox.Icon.Warning, title, msg, parent=parent)
            box.setDetailedText(tb)
            box.exec()

    w.progressed.connect(prog)
    w.finished_ok.connect(ok)
    w.failed.connect(bad)
    dlg.canceled.connect(lambda: setattr(w, "cancelled", True))
    w.start()


def error(parent, title: str, err: Exception | str) -> None:
    QMessageBox.warning(parent, title, str(err))


def info(parent, title: str, text: str) -> None:
    QMessageBox.information(parent, title, text)


def human_size(n: int) -> str:
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:,.0f} {unit}" if unit == "bytes" else f"{n:,.1f} {unit}"
        n /= 1024
    return str(n)
