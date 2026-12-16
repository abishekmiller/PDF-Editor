"""The main window: menus, toolbars, panels and every command."""
from __future__ import annotations

import os
import sys
import tempfile
from functools import partial
from pathlib import Path

import pymupdf as fitz
from PySide6.QtCore import QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QActionGroup, QDesktopServices, QGuiApplication, QImage, QKeySequence, QPainter
from PySide6.QtPrintSupport import QPrintDialog, QPrinter
from PySide6.QtWidgets import (QApplication, QComboBox, QDockWidget, QDoubleSpinBox, QFileDialog, QInputDialog,
                               QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox, QSpinBox, QTabWidget, QToolBar, QToolButton,
                               QWidget)

from .. import __version__
from ..core import (annotate, batch, convert, docinfo, document, fonts, forms, ocr, optimize, pages, pdfa, signing,
                    stamps, textedit)
from ..core.document import PasswordRequired, PdfDoc
from . import common, dialogs, panels
from .common import FormDialog, icon, run_task
from .viewer import PageView

WINDOWS: list["MainWindow"] = []

OPEN_FILTER = ("All supported (*.pdf *.xps *.oxps *.epub *.cbz *.fb2 *.svg *.png *.jpg *.jpeg *.tif *.tiff *.bmp "
               "*.gif *.webp *.jxr *.txt *.html *.htm *.doc *.docx *.odt *.rtf *.xls *.xlsx *.ods *.csv *.ppt *.pptx "
               "*.odp);;PDF (*.pdf);;Word and text (*.doc *.docx *.odt *.rtf *.txt);;Spreadsheets (*.xls *.xlsx *.ods "
               "*.csv);;Presentations (*.ppt *.pptx *.odp);;Images (*.png *.jpg *.jpeg *.tif *.tiff *.bmp *.gif *.webp);;"
               "E-books and other (*.epub *.xps *.oxps *.cbz *.fb2 *.svg *.html *.htm);;All files (*)")

TSA_PRESETS = ["", "http://timestamp.digicert.com", "http://timestamp.sectigo.com", "https://freetsa.org/tsr",
               "http://timestamp.globalsign.com/tsa/r6advanced1"]


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        WINDOWS.append(self)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.pdoc: PdfDoc | None = None
        self.stamp_kind = "Approved"
        self.field_kind = "Text"
        self.view = PageView(self)
        self.setCentralWidget(self.view)
        self.setAcceptDrops(True)
        self.actions: dict[str, QAction] = {}
        self._build_panels()
        self._build_actions()
        self._build_menus()
        self._build_toolbars()
        self._build_status()
        self._connect_view()
        geo = common.setting("geometry")
        if geo:
            self.restoreGeometry(geo)
        else:
            self.resize(1360, 900)
        state = common.setting("window_state")
        if state:
            self.restoreState(state)
        self.update_ui()

    # ================================================================ properties
    @property
    def doc(self) -> fitz.Document | None:
        return self.pdoc.doc if self.pdoc else None

    def style(self) -> annotate.Style:
        return annotate.Style(color=common.q_to_rgb(self.color_btn.color()), width=self.width_spin.value(),
                              opacity=self.opacity_spin.value() / 100, fontsize=self.size_spin.value(),
                              author=common.setting("author", "") or os.environ.get("USERNAME") or os.environ.get("USER", ""))

    # ================================================================ building
    def _act(self, name, text, slot=None, shortcut=None, ic=None, tip=None, checkable=False, needs_doc=True):
        a = QAction(text, self)
        if ic:
            a.setIcon(icon(ic))
        if shortcut:
            a.setShortcut(QKeySequence(shortcut) if isinstance(shortcut, str) else shortcut)
        if tip:
            a.setToolTip(tip)
            a.setStatusTip(tip)
        a.setCheckable(checkable)
        if slot:
            a.triggered.connect(lambda checked=False, s=slot: s())
        a.setProperty("needs_doc", needs_doc)
        self.actions[name] = a
        return a

    def _build_actions(self):
        A = self._act
        K = QKeySequence.StandardKey
        # file
        A("open", "&Open…", self.open_dialog, K.Open, "open", "Open PDF, Office, image or e-book files", needs_doc=False)
        A("new", "&New blank document", self.new_blank, K.New, needs_doc=False)
        A("new_window", "New &window", lambda: MainWindow().show(), "Ctrl+Shift+N", needs_doc=False)
        A("create", "&Create PDF from files…", self.create_from_files, None, None,
          "Combine images, Office documents and PDFs into one PDF", needs_doc=False)
        A("save", "&Save", self.save, K.Save, "save")
        A("save_as", "Save &as…", self.save_as, K.SaveAs)
        A("revert", "Revert to saved", self.revert)
        A("print", "&Print…", self.print_doc, K.Print, "print")
        A("properties", "Document p&roperties…", self.edit_properties, "Ctrl+D")
        A("close", "&Close window", self.close, K.Close, needs_doc=False)
        A("quit", "&Quit", QApplication.closeAllWindows, K.Quit, needs_doc=False)
        for key, label in (("docx", "Word document (.docx)…"), ("xlsx", "Excel workbook from tables (.xlsx)…"),
                           ("images", "Images (PNG, JPEG, TIFF)…"), ("txt", "Plain text (.txt)…"),
                           ("html", "Web page (.html)…"), ("md", "Markdown (.md)…"), ("svg", "SVG drawings…"),
                           ("odt", "OpenDocument text (.odt)…"), ("rtf", "Rich text (.rtf)…")):
            A("export_" + key, label, partial(self.export, key))
        # edit
        A("undo", "&Undo", self.undo, K.Undo, "undo")
        A("redo", "&Redo", self.redo, K.Redo, "redo")
        A("copy", "&Copy text", self.copy_text, K.Copy)
        A("select_all_text", "Copy all text on page", self.copy_page_text)
        A("find", "&Find…", self.show_find, K.Find, "search")
        A("delete_annot", "Delete selected annotation", self.delete_selected, K.Delete, "delete")
        A("prefs", "&Preferences…", self.preferences, K.Preferences, needs_doc=False)
        # view
        A("zoom_in", "Zoom &in", lambda: self.view.set_zoom(self.view.zoom * 1.2), K.ZoomIn, "zoomin")
        A("zoom_out", "Zoom &out", lambda: self.view.set_zoom(self.view.zoom / 1.2), K.ZoomOut, "zoomout")
        A("fit_width", "Fit &width", self.view.fit_width, "Ctrl+2", "fitw")
        A("fit_page", "Fit &page", self.view.fit_page, "Ctrl+0", "fitp")
        A("actual", "Actual size", lambda: self.view.set_zoom(1.0), "Ctrl+1")
        A("prev_page", "Previous page", lambda: self.view.go_to(self.view.current - 1), None, "prev")
        A("next_page", "Next page", lambda: self.view.go_to(self.view.current + 1), None, "next")
        A("first_page", "First page", lambda: self.view.go_to(0), "Home")
        A("last_page", "Last page", lambda: self.view.go_to(self.doc.page_count - 1), "End")
        A("goto", "Go to page…", self.goto_dialog, "Ctrl+G")
        A("fullscreen", "Full screen", self.toggle_fullscreen, K.FullScreen, checkable=True, needs_doc=False)
        # tools (modes)
        self.tool_group = QActionGroup(self)
        self.tool_group.setExclusionPolicy(QActionGroup.ExclusionPolicy.ExclusiveOptional)
        for key, label, sc, ic in [
            ("select", "Select and edit annotations", "V", "select"), ("hand", "Pan", "Space", "hand"),
            ("edittext", "Edit existing text", "E", "edittext"), ("typewriter", "Add text to the page", "T", "typewriter"),
            ("textbox", "Text box comment", "X", "textbox"), ("note", "Sticky note", "N", "note"),
            ("highlight", "Highlight text", "H", "highlight"), ("underline", "Underline text", "U", "underline"),
            ("strikeout", "Strike out text", "K", "strikeout"), ("ink", "Freehand pen", "P", "ink"),
            ("line", "Line", "L", "line"), ("arrow", "Arrow", "A", "arrow"), ("rect", "Rectangle", "R", "rect"),
            ("ellipse", "Ellipse", "O", "ellipse"), ("stamp", "Stamp", None, "stamp"), ("image", "Insert image", None, "image"),
            ("signature", "Place handwritten signature", "S", "signature"), ("redact", "Mark area for redaction", "D", "redact"),
            ("link", "Add link", None, "link"), ("field", "Add form field", None, "field"),
            ("deltext", "Delete text in an area", None, "delete")]:
            a = A("tool_" + key, label, partial(self.set_tool, key), sc, ic, f"{label} ({sc})" if sc else label,
                  checkable=True)
            a.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)   # single-letter keys only in the viewer
            self.view.addAction(a)
            self.tool_group.addAction(a)
        self.actions["tool_select"].setChecked(True)
        # pages
        A("rotate_left", "Rotate left", partial(self.rotate_pages, -90), "Ctrl+Shift+L", "rotatel")
        A("rotate_right", "Rotate right", partial(self.rotate_pages, 90), "Ctrl+Shift+R", "rotater")
        A("delete_pages", "Delete pages…", self.delete_pages, "Ctrl+Shift+D", "delete")
        A("insert_blank", "Insert blank pages…", self.insert_blank)
        A("insert_file", "Insert pages from file…", self.insert_file, "Ctrl+Shift+I")
        A("duplicate_pages", "Duplicate pages", self.duplicate_pages)
        A("extract_pages", "Extract pages…", self.extract_pages)
        A("split", "Split document…", self.split_document)
        A("crop_pages", "Crop pages…", self.crop_pages)
        A("resize_pages", "Change page size…", self.resize_pages)
        A("nup", "Print several pages per sheet (N-up)…", self.n_up)
        A("reverse", "Reverse page order", self.reverse_pages)
        A("page_labels", "Page numbering labels…", self.page_labels)
        # comments / redaction / tools
        A("apply_redactions", "Apply redactions…", self.apply_redactions, None, "redact")
        A("redact_patterns", "Find and redact…", self.redact_patterns)
        A("sanitize", "Remove hidden information…", self.sanitize)
        A("flatten", "Flatten comments and forms", self.flatten_all)
        A("delete_all_annots", "Delete all comments", self.delete_all_annots)
        A("ocr", "Recognise text (OCR)…", self.run_ocr, "Ctrl+Shift+O", "ocr")
        A("compress", "Reduce file size…", self.compress)
        A("pdfa", "Save as PDF/A (archival)…", self.save_pdfa)
        A("pdfa_check", "Check PDF/A compliance…", self.check_pdfa)
        A("watermark", "Add watermark…", self.add_watermark)
        A("header_footer", "Add header and footer…", self.add_header_footer)
        A("bates", "Bates numbering…", self.add_bates)
        A("background", "Page background colour…", self.add_background)
        A("compare", "Compare with another file…", self.compare)
        A("accessibility", "Accessibility check…", self.accessibility)
        A("batch", "Batch process files…", self.batch, None, None, None, needs_doc=False)
        A("bookmarks_auto", "Create bookmarks from headings", self.bookmarks_from_headings)
        # protect
        A("security", "Password and permissions…", self.security, None, "lock")
        A("sign", "Sign with digital ID…", self.start_digital_sign, None, "shield")
        A("certify", "Certify document…", partial(self.start_digital_sign, certify=True))
        A("verify", "Verify signatures", lambda: self.verify_signatures(False), None, "check")
        A("create_id", "Create a digital ID…", self.create_digital_id, needs_doc=False)
        # forms
        for kind in forms.CREATE_TYPES:
            A("field_" + kind, kind, partial(self.start_field, kind))
        A("form_import", "Import form data…", self.import_form_data)
        A("form_export", "Export form data…", self.export_form_data)
        A("form_reset", "Clear form", self.reset_form)
        A("form_flatten", "Flatten form fields", self.flatten_forms)
        # help
        A("tools_check", "External tools status…", self.tools_status, needs_doc=False)
        A("about", "About PDF Studio", self.about, needs_doc=False)

    def _build_menus(self):
        mb = self.menuBar()
        a = self.actions

        def menu(title, names):
            m = mb.addMenu(title)
            for n in names:
                if n is None:
                    m.addSeparator()
                elif isinstance(n, QMenu):
                    m.addMenu(n)
                else:
                    m.addAction(a[n])
            return m

        self.recent_menu = QMenu("Open &recent", self)
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        export = QMenu("&Export to", self)
        for k in ("docx", "xlsx", "odt", "rtf", "images", "txt", "html", "md", "svg"):
            export.addAction(a["export_" + k])
        menu("&File", ["new", "open", self.recent_menu, "new_window", "create", None, "save", "save_as", "revert",
                       export, None, "print", "properties", None, "close", "quit"])
        menu("&Edit", ["undo", "redo", None, "copy", "select_all_text", "find", None, "delete_annot", None, "prefs"])
        self.view_menu = menu("&View", ["zoom_in", "zoom_out", "actual", "fit_width", "fit_page", None, "first_page",
                                        "prev_page", "next_page", "last_page", "goto", None, "fullscreen", None])
        for d in self.docks:
            self.view_menu.addAction(d.toggleViewAction())
        tools = menu("&Comment", ["tool_select", "tool_hand", None, "tool_textbox", "tool_note", "tool_highlight",
                                  "tool_underline", "tool_strikeout", "tool_ink", "tool_line", "tool_arrow", "tool_rect",
                                  "tool_ellipse"])
        self.stamp_menu = QMenu("&Stamp", self)
        for s in annotate.STAMPS:
            self.stamp_menu.addAction(s, partial(self.choose_stamp, s))
        tools.addMenu(self.stamp_menu)
        tools.addSeparator()
        for n in ("delete_all_annots", "flatten"):
            tools.addAction(a[n])
        menu("&Edit PDF", ["tool_edittext", "tool_typewriter", "tool_deltext", "tool_image", "tool_link", None,
                           "watermark", "header_footer", "bates", "background", None, "bookmarks_auto"])
        menu("&Pages", ["rotate_left", "rotate_right", None, "insert_blank", "insert_file", "duplicate_pages",
                        "extract_pages", "delete_pages", None, "split", "reverse", "crop_pages", "resize_pages", "nup",
                        "page_labels"])
        fm = mb.addMenu("F&orms")
        add = fm.addMenu("Add field")
        for kind in forms.CREATE_TYPES:
            add.addAction(a["field_" + kind])
        for n in ("form_import", "form_export", "form_reset", "form_flatten"):
            fm.addAction(a[n])
        menu("P&rotect", ["security", None, "tool_signature", "sign", "certify", "verify", "create_id", None,
                          "tool_redact", "redact_patterns", "apply_redactions", "sanitize"])
        menu("&Tools", ["ocr", "compress", None, "pdfa", "pdfa_check", "accessibility", None, "compare", "batch"])
        menu("&Help", ["tools_check", "about"])

    def _build_toolbars(self):
        a = self.actions
        tb = QToolBar("Main", self)
        tb.setObjectName("main_toolbar")
        tb.setIconSize(QSize(20, 20))
        self.addToolBar(tb)
        for n in ("open", "save", "print", None, "undo", "redo", None, "zoom_out"):
            tb.addSeparator() if n is None else tb.addAction(a[n])
        self.zoom_box = QComboBox()
        self.zoom_box.setEditable(True)
        self.zoom_box.addItems(["50%", "75%", "100%", "125%", "150%", "200%", "300%", "400%", "Fit width", "Fit page"])
        self.zoom_box.setMinimumContentsLength(7)
        self.zoom_box.activated.connect(self._zoom_choice)
        self.zoom_box.lineEdit().returnPressed.connect(lambda: self._zoom_choice(-1))
        tb.addWidget(self.zoom_box)
        for n in ("zoom_in", "fit_width", None, "prev_page"):
            tb.addSeparator() if n is None else tb.addAction(a[n])
        self.page_spin = QSpinBox()
        self.page_spin.setMinimum(1)
        self.page_spin.setKeyboardTracking(False)
        self.page_spin.valueChanged.connect(lambda v: self.view.go_to(v - 1))
        tb.addWidget(self.page_spin)
        self.page_total = QLabel(" / 0 ")
        tb.addWidget(self.page_total)
        tb.addAction(a["next_page"])
        tb.addSeparator()
        for n in ("rotate_left", "rotate_right", None, "ocr", "security", "sign"):
            tb.addSeparator() if n is None else tb.addAction(a[n])

        tt = QToolBar("Tools", self)
        tt.setObjectName("tools_toolbar")
        tt.setIconSize(QSize(20, 20))
        self.addToolBarBreak()
        self.addToolBar(tt)
        for n in ("select", "hand", None, "edittext", "typewriter", None, "textbox", "note", "highlight", "underline",
                  "strikeout", "ink", "line", "arrow", "rect", "ellipse"):
            tt.addSeparator() if n is None else tt.addAction(a["tool_" + n])
        sb = QToolButton()
        sb.setDefaultAction(a["tool_stamp"])
        sb.setMenu(self.stamp_menu)
        sb.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        tt.addWidget(sb)
        for n in ("image", "signature", "redact", "link"):
            tt.addAction(a["tool_" + n])
        tt.addSeparator()
        self.color_btn = common.ColorButton(common.setting("color", common.ACCENT))
        self.color_btn.changed.connect(self._style_changed)
        tt.addWidget(self.color_btn)
        self.width_spin = QDoubleSpinBox()
        self.width_spin.setRange(0.5, 20)
        self.width_spin.setSingleStep(0.5)
        self.width_spin.setValue(2)
        self.width_spin.setSuffix(" pt")
        self.width_spin.setToolTip("Line width")
        self.width_spin.valueChanged.connect(self._style_changed)
        tt.addWidget(self.width_spin)
        self.opacity_spin = QSpinBox()
        self.opacity_spin.setRange(5, 100)
        self.opacity_spin.setValue(100)
        self.opacity_spin.setSuffix("%")
        self.opacity_spin.setToolTip("Opacity")
        tt.addWidget(self.opacity_spin)
        self.size_spin = QSpinBox()
        self.size_spin.setRange(4, 144)
        self.size_spin.setValue(12)
        self.size_spin.setSuffix(" pt text")
        self.size_spin.setToolTip("Text size for new text")
        tt.addWidget(self.size_spin)
        apply_btn = QToolButton()
        apply_btn.setText("Apply to selection")
        apply_btn.setToolTip("Apply colour, width and opacity to the selected annotation")
        apply_btn.clicked.connect(self.apply_style_to_selection)
        tt.addWidget(apply_btn)

    def _build_panels(self):
        self.pages_panel = panels.PagesPanel(self)
        self.pages_panel.pageClicked.connect(lambda i: self.view.go_to(i))
        self.bookmarks_panel = panels.BookmarksPanel(self)
        self.attach_panel = panels.AttachmentsPanel(self)
        self.comments_panel = panels.CommentsPanel(self)
        self.search_panel = panels.SearchPanel(self)
        self.forms_panel = panels.FormsPanel(self)
        self.sig_panel = panels.SignaturesPanel(self)
        left = QTabWidget()
        left.setUsesScrollButtons(True)
        left.tabBar().setExpanding(False)
        left.addTab(self.pages_panel, icon("pages"), "Pages")
        left.addTab(self.bookmarks_panel, icon("bookmark"), "Bookmarks")
        left.addTab(self.attach_panel, icon("attach"), "Attachments")
        right = QTabWidget()
        right.addTab(self.search_panel, icon("search"), "Find")
        right.addTab(self.comments_panel, icon("comment"), "Comments")
        right.addTab(self.forms_panel, icon("field"), "Forms")
        right.addTab(self.sig_panel, icon("shield"), "Signatures")
        self.left_tabs, self.right_tabs = left, right
        dl = QDockWidget("Navigation", self)
        dl.setObjectName("nav_dock")
        dl.setWidget(left)
        dr = QDockWidget("Review", self)
        dr.setObjectName("review_dock")
        dr.setWidget(right)
        for d in (dl, dr):
            d.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetMovable | QDockWidget.DockWidgetFeature.DockWidgetClosable |
                          QDockWidget.DockWidgetFeature.DockWidgetFloatable)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, dl)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dr)
        self.docks = [dl, dr]
        self._first_show = not common.setting("window_state")

    def showEvent(self, e):
        super().showEvent(e)
        if getattr(self, "_first_show", False):
            self._first_show = False
            QTimer.singleShot(0, lambda: self.resizeDocks(self.docks, [200, 300], Qt.Orientation.Horizontal))

    def _build_status(self):
        self.status_page = QLabel("")
        self.statusBar().addPermanentWidget(self.status_page)

    def _connect_view(self):
        v = self.view
        v.pageChanged.connect(self._page_changed)
        v.zoomChanged.connect(lambda z: self.zoom_box.setEditText(f"{round(z * 100)}%"))
        v.rectAction.connect(self.on_rect)
        v.lineAction.connect(self.on_line)
        v.pointAction.connect(self.on_point)
        v.inkAction.connect(self.on_ink)
        v.moveAnnot.connect(self.on_move_annot)
        v.resizeAnnot.connect(self.on_resize_annot)
        v.annotDoubleClicked.connect(self.edit_annotation)
        v.contextRequested.connect(self.context_menu)
        v.textSelectionChanged.connect(lambda t: self.statusBar().showMessage(
            f"{len(t.split())} words selected · Ctrl+C to copy, right-click for more" if t else "", 6000))

    # ================================================================ state
    def update_ui(self):
        has = self.pdoc is not None
        for a in self.actions.values():
            if a.property("needs_doc"):
                a.setEnabled(has)
        if has:
            self.actions["undo"].setEnabled(self.pdoc.can_undo)
            self.actions["redo"].setEnabled(self.pdoc.can_redo)
            self.actions["undo"].setText(f"&Undo {self.pdoc.undo_label()}".strip())
            self.actions["redo"].setText(f"&Redo {self.pdoc.redo_label()}".strip())
            self.actions["revert"].setEnabled(bool(self.pdoc.path) and self.pdoc.dirty)
            self.page_spin.blockSignals(True)
            self.page_spin.setMaximum(max(1, self.doc.page_count))
            self.page_spin.setValue(self.view.current + 1)
            self.page_spin.blockSignals(False)
            self.page_total.setText(f" / {self.doc.page_count} ")
            name = self.pdoc.title
            self.setWindowTitle(f"{name}[*] — PDF Studio")
            self.setWindowModified(self.pdoc.dirty)
            label = ""
            try:
                label = self.doc[self.view.current].get_label()
            except Exception:
                pass
            self.status_page.setText(f"Page {self.view.current + 1} of {self.doc.page_count}"
                                     + (f" ({label})" if label and label != str(self.view.current + 1) else "")
                                     + ("  ·  Protected" if self.pdoc.security else ""))
        else:
            self.setWindowTitle("PDF Studio")
            self.page_total.setText(" / 0 ")
            self.status_page.setText("Open a file or drop one here")

    def _page_changed(self, i):
        self.pages_panel.set_current(i)
        self.update_ui()

    def load(self, pdoc: PdfDoc):
        if self.pdoc:
            self.pdoc.close()
        self.pdoc = pdoc
        self.view.set_document(pdoc.doc)
        QTimer.singleShot(0, self.view.fit_width)
        self.pages_panel.rebuild()
        self.bookmarks_panel.rebuild()
        self.comments_panel.rebuild()
        self.forms_panel.rebuild()
        self.attach_panel.rebuild()
        self.sig_panel.clear()
        self.search_panel.run()
        if self.forms_panel.fields:
            self.right_tabs.setCurrentWidget(self.forms_panel)
        self.update_ui()
        if pdoc.path:
            self._add_recent(pdoc.path)
            if pdoc.has_signatures():
                self.right_tabs.setCurrentWidget(self.sig_panel)
                QTimer.singleShot(300, lambda: self.verify_signatures(False, quiet=True))

    def after_change(self, pages_: list[int] | None = None, structure: bool = False):
        self.view.doc = self.doc
        if structure:
            self.view.refresh_pages(None, layout_changed=True)
            self.pages_panel.rebuild()
            self.bookmarks_panel.rebuild()
        else:
            self.view.refresh_pages(pages_)
            self.pages_panel.refresh(pages_ if pages_ is not None else list(range(self.doc.page_count)))
        self.comments_panel.rebuild()
        self.forms_panel.rebuild()
        self.attach_panel.rebuild()
        self.update_ui()

    def modify(self, label: str, fn, pages_: list[int] | None = None, structure: bool = False):
        """Run fn(doc) as one undoable step and refresh what changed."""
        if not self.pdoc:
            return None
        try:
            with self.pdoc.edit(label):
                res = fn(self.doc)
        except Exception as e:
            common.error(self, label, e)
            self.after_change(None, True)
            return None
        self.after_change(pages_, structure)
        return res

    # ================================================================ files
    def open_dialog(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Open", common.setting("last_dir", os.path.expanduser("~")),
                                                OPEN_FILTER)
        for p in paths:
            open_path(p, self)

    def open_here(self, path: str) -> bool:
        password = None
        for attempt in range(4):
            try:
                QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
                try:
                    pd = PdfDoc.open(path, password)
                finally:
                    QApplication.restoreOverrideCursor()
            except PasswordRequired:
                password, ok = QInputDialog.getText(
                    self, "Password", ("Wrong password. " if attempt else "") +
                    f"“{os.path.basename(path)}” is protected. Enter the password to open it:",
                    QLineEdit.EchoMode.Password)
                if not ok:
                    return False
                continue
            except Exception as e:
                common.error(self, "Open", f"Could not open {os.path.basename(path)}:\n{e}")
                return False
            common.set_setting("last_dir", os.path.dirname(path))
            self.load(pd)
            if pd.security:
                self.statusBar().showMessage("This file is password-protected. It will stay protected (AES-256) "
                                             "when saved; change this in Protect > Password and permissions.", 10000)
            return True
        return False

    def new_blank(self):
        size, ok = QInputDialog.getItem(self, "New document", "Page size:", list(pages.PAPER), 1, False)
        if ok:
            w, h = pages.PAPER[size]
            target = self if not self.pdoc else MainWindow()
            target.load(PdfDoc.new(w, h))
            target.show()

    def create_from_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Choose files to combine", common.setting("last_dir", ""),
                                                OPEN_FILTER)
        if not paths:
            return

        def work(progress):
            out = fitz.open()
            for k, p in enumerate(paths):
                progress(k, len(paths), os.path.basename(p))
                d = document.load_any(p)
                out.insert_pdf(d)
                d.close()
            return out.tobytes(garbage=3, deflate=True)

        def done(data):
            target = self if not self.pdoc else MainWindow()
            pd = PdfDoc.from_bytes(data)
            pd.dirty = True
            target.load(pd)
            target.show()
        run_task(self, "Creating PDF", work, done)

    def maybe_save(self) -> bool:
        if not self.pdoc or not self.pdoc.dirty:
            return True
        r = QMessageBox.question(self, "Unsaved changes", f"Save changes to “{self.pdoc.title}”?",
                                 QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard |
                                 QMessageBox.StandardButton.Cancel)
        if r == QMessageBox.StandardButton.Save:
            return self.save()
        return r == QMessageBox.StandardButton.Discard

    def save(self) -> bool:
        if not self.pdoc:
            return False
        if not self.pdoc.path:
            return self.save_as()
        return self._write(self.pdoc.path)

    def save_as(self) -> bool:
        if not self.pdoc:
            return False
        start = self.pdoc.path or os.path.join(common.setting("last_dir", os.path.expanduser("~")), "Untitled.pdf")
        p, _ = QFileDialog.getSaveFileName(self, "Save as", start, "PDF (*.pdf)")
        if not p:
            return False
        if not p.lower().endswith(".pdf"):
            p += ".pdf"
        return self._write(p)

    def _write(self, path: str) -> bool:
        if self.pdoc.has_signatures():
            r = QMessageBox.warning(self, "Signed document",
                                    "This document is digitally signed. Saving your changes rewrites the file and the "
                                    "existing signatures will show as invalid.\n\nSave anyway?",
                                    QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Cancel)
            if r != QMessageBox.StandardButton.Save:
                return False
        try:
            self.pdoc.save(path)
        except Exception as e:
            common.error(self, "Save", f"Could not save:\n{e}")
            return False
        self._add_recent(path)
        self.statusBar().showMessage(f"Saved {path}", 5000)
        self.update_ui()
        return True

    def revert(self):
        if self.pdoc and self.pdoc.path and QMessageBox.question(
                self, "Revert", "Discard all changes since the last save?") == QMessageBox.StandardButton.Yes:
            self.pdoc.dirty = False
            self.open_here(self.pdoc.path)

    def _add_recent(self, path):
        rec = [p for p in (common.setting("recent", [], list) or []) if p != path]
        common.set_setting("recent", [path] + rec[:14])

    def _fill_recent(self):
        self.recent_menu.clear()
        for p in common.setting("recent", [], list) or []:
            if os.path.exists(p):
                self.recent_menu.addAction(os.path.basename(p), partial(open_path, p, self)).setToolTip(p)
        if self.recent_menu.isEmpty():
            self.recent_menu.addAction("No recent files").setEnabled(False)

    def closeEvent(self, e):
        if not self.maybe_save():
            e.ignore()
            return
        common.set_setting("geometry", self.saveGeometry())
        common.set_setting("window_state", self.saveState())
        common.set_setting("color", self.color_btn.color().name())
        if self.pdoc:
            self.pdoc.close()
            self.pdoc = None
        if self in WINDOWS:
            WINDOWS.remove(self)
        e.accept()

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if not paths:
            return
        if self.pdoc and e.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self._insert_paths(paths, self.doc.page_count)
            return
        if self.pdoc:
            m = QMenu(self)
            op = m.addAction("Open in a new window")
            ins = m.addAction("Insert after current page")
            app = m.addAction("Append at the end")
            att = m.addAction("Attach to this PDF")
            ch = m.exec(self.mapToGlobal(e.position().toPoint()))
            if ch is op:
                for p in paths:
                    open_path(p, None)
            elif ch is ins:
                self._insert_paths(paths, self.view.current + 1)
            elif ch is app:
                self._insert_paths(paths, self.doc.page_count)
            elif ch is att:
                self.add_attachments(paths)
            return
        for p in paths:
            open_path(p, self)

    # ================================================================ printing
    def print_doc(self):
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setFromTo(1, self.doc.page_count)
        printer.setDocName(self.pdoc.title)
        dlg = QPrintDialog(printer, self)
        dlg.setMinMax(1, self.doc.page_count)
        dlg.setOption(QPrintDialog.PrintDialogOption.PrintPageRange, True)
        dlg.setOption(QPrintDialog.PrintDialogOption.PrintCurrentPage, True)
        if dlg.exec() != QPrintDialog.DialogCode.Accepted:
            return
        if printer.printRange() == QPrinter.PrintRange.CurrentPage:
            idx = [self.view.current]
        elif printer.printRange() == QPrinter.PrintRange.PageRange:
            idx = list(range(printer.fromPage() - 1, printer.toPage()))
        else:
            idx = list(range(self.doc.page_count))
        dpi = min(printer.resolution(), 300)
        painter = QPainter()
        if not painter.begin(printer):
            common.error(self, "Print", "Could not start printing.")
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            for k, i in enumerate(idx):
                if k:
                    printer.newPage()
                pm = self.doc[i].get_pixmap(dpi=dpi, annots=True, alpha=False)
                img = QImage(pm.samples, pm.width, pm.height, pm.stride, QImage.Format.Format_RGB888)
                target = painter.viewport()
                size = img.size().scaled(target.size(), Qt.AspectRatioMode.KeepAspectRatio)
                painter.setViewport(target.x() + (target.width() - size.width()) // 2,
                                    target.y() + (target.height() - size.height()) // 2, size.width(), size.height())
                painter.setWindow(img.rect())
                painter.drawImage(0, 0, img)
                painter.setViewport(target)
        finally:
            painter.end()
            QApplication.restoreOverrideCursor()

    # ================================================================ edit / view
    def undo(self):
        if self.pdoc and self.pdoc.undo():
            self.after_change(None, True)

    def redo(self):
        if self.pdoc and self.pdoc.redo():
            self.after_change(None, True)

    def copy_text(self):
        t = self.view.selected_text()
        if t:
            QGuiApplication.clipboard().setText(t)
            self.statusBar().showMessage("Copied", 2000)

    def copy_page_text(self):
        QGuiApplication.clipboard().setText(self.doc[self.view.current].get_text("text", sort=True))
        self.statusBar().showMessage("Copied the text of this page", 3000)

    def show_find(self):
        self.docks[1].show()
        self.right_tabs.setCurrentWidget(self.search_panel)
        t = self.view.selected_text()
        if t and len(t) < 80:
            self.search_panel.q.setText(t)
        self.search_panel.focus()

    def goto_dialog(self):
        n, ok = QInputDialog.getInt(self, "Go to page", "Page:", self.view.current + 1, 1, self.doc.page_count)
        if ok:
            self.view.go_to(n - 1)

    def toggle_fullscreen(self):
        self.showNormal() if self.isFullScreen() else self.showFullScreen()

    def _zoom_choice(self, idx):
        t = self.zoom_box.currentText().strip()
        if t == "Fit width":
            self.view.fit_width()
        elif t == "Fit page":
            self.view.fit_page()
        else:
            try:
                self.view.set_zoom(float(t.rstrip("%")) / 100)
            except ValueError:
                pass

    def preferences(self):
        d = FormDialog(self, "Preferences")
        d.text("author", "Your name (for comments)", common.setting("author", ""))
        d.note("External tools are found automatically. Set a path only if they are installed somewhere unusual.")
        d.file("paths/tesseract", "Tesseract program", common.setting("paths/tesseract", ""))
        d.file("paths/tessdata", "Tesseract language folder", common.setting("paths/tessdata", ""), folder=True)
        d.file("paths/ghostscript", "Ghostscript program", common.setting("paths/ghostscript", ""))
        d.file("paths/soffice", "LibreOffice program (soffice)", common.setting("paths/soffice", ""))
        d.file("paths/unicode_font", "Font for non-Latin text (.ttf)", common.setting("paths/unicode_font", ""),
               "Fonts (*.ttf *.otf *.ttc)")
        if d.finish().exec():
            for k, v in d.values().items():
                common.set_setting(k, v)
            common.apply_tool_paths()

    # ================================================================ tools & annotations
    def set_tool(self, tool):
        if tool == "signature" and not dialogs.saved_signature():
            dlg = dialogs.SignatureDialog(self)
            if not dlg.exec():
                self.actions["tool_select"].setChecked(True)
                self.view.set_tool("select")
                return
            self._sig_png = dlg.png
        if "tool_" + tool in self.actions:
            self.actions["tool_" + tool].setChecked(True)
        else:
            checked = self.tool_group.checkedAction()
            if checked:
                checked.setChecked(False)
        self.view.set_tool(tool)
        hints = {"edittext": "Click a line of text to change it.", "typewriter": "Click where the new text should go.",
                 "textbox": "Drag a box, then type.", "note": "Click to place a sticky note.",
                 "highlight": "Drag across text to highlight it.", "redact": "Drag over content to mark it. Use "
                 "Protect > Apply redactions to remove it permanently.", "signature": "Click or drag where to sign.",
                 "image": "Drag a box for the image.", "stamp": f"Click or drag to place the “{self.stamp_kind}” stamp.",
                 "link": "Drag a box for the link.", "field": f"Drag a box for the new {self.field_kind.lower()} field.",
                 "deltext": "Drag over text to delete it from the page.", "hand": "Drag to scroll."}
        self.statusBar().showMessage(hints.get(tool, ""), 8000)

    def back_to_select(self):
        self.set_tool("select")

    def choose_stamp(self, kind):
        self.stamp_kind = kind
        self.set_tool("stamp")

    def start_field(self, kind):
        self.field_kind = kind
        self.set_tool("field")

    def _style_changed(self, *_):
        self.view.draw_color = self.color_btn.color()
        self.view.draw_width = self.width_spin.value()

    def on_rect(self, tool, i, rect):
        st = self.style()
        if tool in ("highlight", "underline", "strikeout"):
            if tool == "highlight" and self.color_btn.color().name() == common.ACCENT:
                st.color = (1.0, 0.85, 0.0)
            self.modify(tool.capitalize(), lambda d: annotate.add_markup(d[i], rect, tool, st), [i])
        elif tool == "rect":
            self.modify("Rectangle", lambda d: annotate.add_rect(d[i], rect, st), [i])
        elif tool == "ellipse":
            self.modify("Ellipse", lambda d: annotate.add_ellipse(d[i], rect, st), [i])
        elif tool == "redact":
            self.modify("Mark redaction", lambda d: annotate.mark_redaction(d[i], rect), [i])
        elif tool == "deltext":
            n = self.modify("Delete text", lambda d: textedit.delete_lines(d[i], rect), [i])
            self.statusBar().showMessage(f"Deleted {n or 0} line(s) of text", 4000)
        elif tool == "textbox":
            text, ok = QInputDialog.getMultiLineText(self, "Text box", "Text:")
            if ok and text:
                self.modify("Text box", lambda d: annotate.add_textbox(d[i], rect, text, st), [i])
            self.back_to_select()
        elif tool == "stamp":
            self.modify("Stamp", lambda d: annotate.add_stamp(d[i], rect, self.stamp_kind, st), [i])
            self.back_to_select()
        elif tool == "image":
            p, _ = QFileDialog.getOpenFileName(self, "Insert image", common.setting("last_dir", ""),
                                               "Images (*.png *.jpg *.jpeg *.bmp *.gif *.tif *.tiff *.webp)")
            if p:
                data = Path(p).read_bytes()
                self.modify("Insert image", lambda d: annotate.add_image(d[i], rect, data), [i])
            self.back_to_select()
        elif tool == "signature":
            png = getattr(self, "_sig_png", None) or dialogs.saved_signature()
            if png:
                self.modify("Signature", lambda d: annotate.add_image(d[i], rect, png), [i])
            self.back_to_select()
        elif tool == "link":
            self.add_link(i, rect)
            self.back_to_select()
        elif tool == "field":
            self.add_field(i, rect)
            self.back_to_select()
        elif tool == "digisign":
            self.back_to_select()
            self.digital_sign(i, rect, getattr(self, "_certify", False))

    def on_line(self, tool, i, p1, p2):
        st = self.style()
        self.modify(tool.capitalize(), lambda d: annotate.add_line(d[i], p1, p2, st, arrow=tool == "arrow"), [i])

    def on_ink(self, i, pts):
        st = self.style()
        self.modify("Pen", lambda d: annotate.add_ink(d[i], [pts], st), [i])

    def on_point(self, tool, i, pt):
        st = self.style()
        if tool == "note":
            text, ok = QInputDialog.getMultiLineText(self, "Sticky note", "Comment:")
            if ok:
                st.color = (0.95, 0.76, 0.19) if self.color_btn.color().name() == common.ACCENT else st.color
                self.modify("Note", lambda d: annotate.add_note(d[i], pt, text, st), [i])
            self.back_to_select()
        elif tool == "typewriter":
            d = FormDialog(self, "Add text")
            d.multiline("text", "Text", "", 100)
            d.number("size", "Size", self.size_spin.value(), 4, 144)
            d.choice("font", "Font", [("Sans (Helvetica)", "helv"), ("Serif (Times)", "tiro"), ("Mono (Courier)", "cour"),
                                      ("Sans bold", "hebo"), ("Serif bold", "tibo")])
            d.color("color", "Colour", "#000000")
            if d.finish().exec() and d.value("text"):
                v = d.values()
                ff = None if fonts.is_latin1(v["text"]) else fonts.unicode_font()
                self.modify("Add text", lambda doc: annotate.add_plain_text(doc[i], pt, v["text"], v["size"],
                                                                             v["color"] or (0, 0, 0), v["font"], ff), [i])
            self.back_to_select()
        elif tool == "edittext":
            self.edit_text_at(i, pt)

    def edit_text_at(self, i, pt):
        line = textedit.line_at(self.doc[i], pt)
        if not line:
            self.statusBar().showMessage("No text there. Scanned pages need OCR before their text can be edited.", 6000)
            return
        d = FormDialog(self, "Edit text", "The line is replaced with the closest standard font. Embedded fonts in the "
                                          "original are not reused, so the look can change slightly.")
        d.multiline("text", "Text", line.text, 80)
        d.number("size", "Size", round(line.size, 1), 2, 300, 0.5, 1)
        d.color("color", "Colour", common.rgb_to_q(line.color))
        d.choice("family", "Font", [("Keep style", None), ("Sans", "sans"), ("Serif", "serif"), ("Mono", "mono")])
        d.check("fit", "", True, "Shrink to fit the original width")
        if not d.finish().exec():
            return
        v = d.values()
        self.modify("Edit text", lambda doc: textedit.replace_line(doc[i], line, v["text"], size=v["size"],
                                                                   color=v["color"], family=v["family"],
                                                                   fit_width=v["fit"]), [i])

    def on_move_annot(self, i, xref, dx, dy):
        new = self.modify("Move", lambda d: annotate.move_annot(d[i], xref, dx, dy), [i])
        if new:
            self.view.select_annot(i, new)

    def on_resize_annot(self, i, xref, rect):
        self.modify("Resize", lambda d: annotate.resize_annot(d[i], xref, rect), [i])
        self.view.select_annot(i, xref)

    def delete_selected(self):
        if self.view.selected:
            self.delete_annotation(*self.view.selected)

    def delete_annotation(self, i, xref):
        self.modify("Delete annotation", lambda d: annotate.delete_annot(d[i], xref), [i])
        self.view.clear_selection()

    def apply_style_to_selection(self):
        if not self.view.selected:
            self.statusBar().showMessage("Select an annotation first", 3000)
            return
        i, xref = self.view.selected
        st = self.style()
        self.modify("Change style", lambda d: annotate.set_props(d[i], xref, color=st.color, width=st.width,
                                                                 opacity=st.opacity, fontsize=st.fontsize), [i])

    def edit_annotation(self, i, xref):
        page = self.doc[i]  # keep the page alive while using the annotation
        a = annotate.get_annot(page, xref)
        if a is None:
            return
        info = a.info
        t = a.type[0]
        d = FormDialog(self, f"{a.type[1]} properties")
        d.multiline("content", "Comment" if t != fitz.PDF_ANNOT_FREE_TEXT else "Text", info.get("content", ""), 90)
        d.text("author", "Author", info.get("title", ""))
        stroke = a.colors.get("stroke") or (0, 0, 0)
        d.color("color", "Colour", common.rgb_to_q(stroke))
        if t not in (fitz.PDF_ANNOT_TEXT, fitz.PDF_ANNOT_STAMP, fitz.PDF_ANNOT_FREE_TEXT, fitz.PDF_ANNOT_HIGHLIGHT):
            d.number("width", "Line width", float(a.border.get("width", 1) or 1), 0, 50, 0.5, 1)
        if t == fitz.PDF_ANNOT_FREE_TEXT:
            d.number("fontsize", "Text size", 12, 4, 144)
        d.number("opacity", "Opacity %", int(round((a.opacity if a.opacity is not None and a.opacity >= 0 else 1) * 100)),
                 5, 100)
        if not d.finish().exec():
            return
        v = d.values()
        self.modify("Edit annotation", lambda doc: annotate.set_props(
            doc[i], xref, color=v["color"], width=v.get("width"), opacity=v["opacity"] / 100, content=v["content"],
            author=v["author"], fontsize=v.get("fontsize")), [i])

    def context_menu(self, gpos, ctx):
        m = QMenu(self)
        i = ctx["page"]
        if ctx["annot"]:
            xref = ctx["annot"]
            m.addAction("Properties…", lambda: self.edit_annotation(i, xref))
            m.addAction("Delete", lambda: self.delete_annotation(i, xref))
            m.addSeparator()
        if ctx["text"]:
            m.addAction("Copy", self.copy_text)
            ti, rect = self.view.text_sel
            st = self.style()
            for kind, label in (("highlight", "Highlight"), ("underline", "Underline"), ("strikeout", "Strike out")):
                def mk(kind=kind):
                    s = annotate.Style(**vars(st))
                    if kind == "highlight":
                        s.color = (1.0, 0.85, 0.0)
                    self.modify(kind.capitalize(), lambda d: annotate.add_markup(d[ti], rect, kind, s), [ti])
                    self.view.clear_text_selection()
                m.addAction(label, mk)
            m.addAction("Mark for redaction", lambda: (self.modify("Mark redaction", lambda d: [
                annotate.mark_redaction(d[ti], r) for r in annotate.line_rects(annotate.words_in_rect(d[ti], rect))], [ti]),
                self.view.clear_text_selection()))
            m.addAction("Delete this text", lambda: self.modify("Delete text", lambda d: textedit.delete_lines(d[ti], rect), [ti]))
            m.addAction("Search for this", self.show_find)
            m.addSeparator()
        if i >= 0 and ctx["point"] is not None:
            pt = ctx["point"]
            m.addAction("Edit text here…", lambda: self.edit_text_at(i, pt))
            m.addAction("Add note here…", lambda: self.on_point("note", i, pt))
            m.addSeparator()
            m.addAction(self.actions["rotate_left"])
            m.addAction(self.actions["rotate_right"])
            m.addAction(self.actions["delete_pages"])
        m.exec(gpos)

    def add_link(self, i, rect):
        d = FormDialog(self, "Add link")
        d.text("url", "Web address", "https://")
        d.number("page", "or go to page", 0, 0, self.doc.page_count)
        d.note("Leave the address empty and choose a page number to link inside this document.")
        if not d.finish().exec():
            return
        url, page = d.value("url").strip(), d.value("page")
        if url and url != "https://":
            self.modify("Link", lambda doc: annotate.add_link(doc[i], rect, uri=url), [i])
        elif page:
            self.modify("Link", lambda doc: annotate.add_link(doc[i], rect, target_page=page - 1), [i])

    def add_field(self, i, rect):
        existing = {f.name for f in forms.list_fields(self.doc)}
        n = 1
        while f"{self.field_kind.replace(' ', '')}{n}" in existing:
            n += 1
        d = FormDialog(self, f"New {self.field_kind.lower()} field")
        d.text("name", "Field name", f"{self.field_kind.replace(' ', '')}{n}")
        if self.field_kind in ("Drop-down", "List box"):
            d.text("choices", "Choices (comma separated)", "Option 1, Option 2")
        if self.field_kind == "Text":
            d.text("value", "Default value", "")
        d.text("tip", "Tooltip", "")
        d.check("required", "", False, "Required")
        d.validator = lambda: "That name is already used" if d.value("name") in existing else (
            "Enter a name" if not d.value("name") else None)
        if not d.finish().exec():
            return
        v = d.values()
        choices = [c.strip() for c in v.get("choices", "").split(",") if c.strip()] if "choices" in v else None
        if self.field_kind == "Radio button" or self.field_kind == "Check box":
            rect = fitz.Rect(rect.x0, rect.y0, rect.x0 + 14, rect.y0 + 14)
        self.modify("Add field", lambda doc: forms.add_field(doc[i], rect, self.field_kind, v["name"], choices,
                                                             v.get("value") or None, required=v["required"],
                                                             tooltip=v["tip"]), [i])

    # ================================================================ pages
    def _sel(self) -> list[int]:
        return self.pages_panel.selected_pages()

    def rotate_pages(self, delta):
        idx = self._sel()
        self.modify("Rotate", lambda d: pages.rotate(d, idx, delta), idx, structure=True)

    def delete_pages(self):
        idx = self._sel()
        spec, ok = QInputDialog.getText(self, "Delete pages", f"Pages to delete (document has {self.doc.page_count}):",
                                        text=_spec(idx))
        if not ok:
            return
        try:
            idx = pages.parse_ranges(spec, self.doc.page_count)
        except ValueError as e:
            common.error(self, "Delete pages", e)
            return
        self.modify("Delete pages", lambda d: pages.delete(d, idx), structure=True)

    def duplicate_pages(self):
        idx = self._sel()
        self.modify("Duplicate pages", lambda d: pages.duplicate(d, idx), structure=True)

    def reorder_pages(self, order):
        self.modify("Reorder pages", lambda d: pages.reorder(d, order), structure=True)

    def reverse_pages(self):
        self.modify("Reverse pages", pages.reverse, structure=True)

    def insert_blank(self):
        d = FormDialog(self, "Insert blank pages")
        cur = self.doc[self.view.current].rect
        d.choice("size", "Size", [("Same as current page", (cur.width, cur.height))] +
                 [(k, v) for k, v in pages.PAPER.items()])
        d.choice("orient", "Orientation", [("Portrait", "p"), ("Landscape", "l")])
        d.number("count", "How many", 1, 1, 500)
        d.choice("where", "Where", [("After current page", "after"), ("Before current page", "before"),
                                    ("At the end", "end")])
        if not d.finish().exec():
            return
        v = d.values()
        w, h = v["size"]
        if (v["orient"] == "l") != (w > h) and v["size"] != (cur.width, cur.height):
            w, h = h, w
        at = {"after": self.view.current + 1, "before": self.view.current, "end": self.doc.page_count}[v["where"]]
        self.modify("Insert pages", lambda doc: pages.insert_blank(doc, at, w, h, v["count"]), structure=True)
        self.view.go_to(at)

    def insert_file(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Insert pages from", common.setting("last_dir", ""), OPEN_FILTER)
        if paths:
            self._insert_paths(paths, self.view.current + 1)

    def _insert_paths(self, paths, at):
        def fn(d):
            pos = at
            for p in paths:
                pos += pages.insert_file(d, p, pos)
        self.modify("Insert pages", fn, structure=True)
        self.view.go_to(at)

    def extract_pages(self):
        d = FormDialog(self, "Extract pages")
        d.text("pages", "Pages", _spec(self._sel()), "e.g. 1-3, 7")
        d.check("each", "", False, "Save each page as a separate file")
        d.check("delete", "", False, "Delete the pages from this document afterwards")
        if not d.finish().exec():
            return
        v = d.values()
        try:
            idx = pages.parse_ranges(v["pages"], self.doc.page_count)
        except ValueError as e:
            common.error(self, "Extract", e)
            return
        stem = Path(self.pdoc.title).stem
        if v["each"]:
            folder = QFileDialog.getExistingDirectory(self, "Folder for the pages", common.setting("last_dir", ""))
            if not folder:
                return
            for i in idx:
                sub = pages.extract(self.doc, [i])
                sub.save(os.path.join(folder, f"{stem}-page{i + 1}.pdf"), garbage=3, deflate=True)
        else:
            p, _ = QFileDialog.getSaveFileName(self, "Save extracted pages", f"{stem}-extract.pdf", "PDF (*.pdf)")
            if not p:
                return
            pages.extract(self.doc, idx).save(p, garbage=3, deflate=True)
        if v["delete"]:
            self.modify("Delete pages", lambda doc: pages.delete(doc, idx), structure=True)
        self.statusBar().showMessage(f"Extracted {len(idx)} page(s)", 5000)

    def split_document(self):
        d = FormDialog(self, "Split document")
        d.choice("how", "Split", [("Every N pages", "n"), ("At each top-level bookmark", "bm"),
                                  ("By maximum file size", "size")])
        d.number("n", "N pages", 1, 1, 10000)
        d.number("mb", "Maximum size", 10, 1, 2000, suffix=" MB")
        if not d.finish().exec():
            return
        folder = QFileDialog.getExistingDirectory(self, "Folder for the parts", common.setting("last_dir", ""))
        if not folder:
            return
        v = d.values()
        stem = Path(self.pdoc.title).stem
        try:
            if v["how"] == "n":
                out = pages.split_every(self.doc, v["n"], folder, stem)
            elif v["how"] == "bm":
                out = pages.split_by_bookmarks(self.doc, folder, stem)
            else:
                out = pages.split_by_size(self.doc, v["mb"] * 1024 * 1024, folder, stem)
        except Exception as e:
            common.error(self, "Split", e)
            return
        common.info(self, "Split", f"Saved {len(out)} files in {folder}.")

    def crop_pages(self):
        d = FormDialog(self, "Crop pages", "Trim the margins of the visible page area. The hidden content stays in "
                                           "the file; use redaction to remove content.")
        d.text("pages", "Pages", _spec(self._sel()))
        for k in ("left", "top", "right", "bottom"):
            d.number(k, k.capitalize(), 10, 0, 500, 1, 1, " mm")
        d.check("reset", "", False, "Remove cropping instead")
        d.check("auto", "", False, "Crop to content automatically (ignores the margins above)")
        if not d.finish().exec():
            return
        v = d.values()
        try:
            idx = pages.parse_ranges(v["pages"], self.doc.page_count)
        except ValueError as e:
            common.error(self, "Crop", e)
            return
        mm = 72 / 25.4
        if v["reset"]:
            self.modify("Reset crop", lambda doc: pages.reset_crop(doc, idx), structure=True)
        elif v["auto"]:
            def auto(doc):
                for i in idx:
                    page = doc[i]
                    bbox = fitz.Rect()
                    for b in page.get_bboxlog():
                        bbox |= fitz.Rect(b[1])
                    if not bbox.is_empty:
                        page.set_cropbox((bbox + (-12, -12, 12, 12)) & page.mediabox)
            self.modify("Auto crop", auto, structure=True)
        else:
            self.modify("Crop", lambda doc: pages.crop(doc, idx, v["left"] * mm, v["top"] * mm, v["right"] * mm,
                                                        v["bottom"] * mm), structure=True)

    def resize_pages(self):
        d = FormDialog(self, "Change page size", "Content is scaled to fit the new size.")
        d.text("pages", "Pages", "")
        d.choice("size", "New size", list(pages.PAPER.items()))
        d.choice("orient", "Orientation", [("Portrait", "p"), ("Landscape", "l")])
        if not d.finish().exec():
            return
        v = d.values()
        w, h = v["size"]
        if v["orient"] == "l":
            w, h = h, w
        idx = pages.parse_ranges(v["pages"], self.doc.page_count)
        self.modify("Page size", lambda doc: pages.resize(doc, idx, w, h), structure=True)

    def n_up(self):
        d = FormDialog(self, "Pages per sheet")
        d.choice("n", "Pages per sheet", [2, 4, 6, 9, 16], 4)
        d.choice("paper", "Paper", list(pages.PAPER.items()), pages.PAPER["A4"])
        if not d.finish().exec():
            return
        out = pages.n_up(self.doc, d.value("n"), d.value("paper"))
        w = MainWindow()
        pd = PdfDoc(out)
        pd.dirty = True
        w.load(pd)
        w.show()

    def page_labels(self):
        d = FormDialog(self, "Page labels", "Number pages the way the printed book does, e.g. i, ii, iii for the "
                                            "front matter and 1, 2, 3 from the first chapter.")
        d.number("start", "Starting at page", self.view.current + 1, 1, self.doc.page_count)
        d.choice("style", "Style", [("1, 2, 3", "D"), ("i, ii, iii", "r"), ("I, II, III", "R"), ("a, b, c", "a"),
                                    ("A, B, C", "A"), ("No number (prefix only)", "")])
        d.text("prefix", "Prefix", "")
        d.number("first", "First number", 1, 1, 100000)
        d.check("clear", "", False, "Remove all page labels")
        if not d.finish().exec():
            return
        v = d.values()

        def fn(doc):
            if v["clear"]:
                doc.set_page_labels([])
                return
            rules = [r for r in doc.get_page_labels() if r["startpage"] != v["start"] - 1]
            if not rules and v["start"] > 1:
                rules.append({"startpage": 0, "prefix": "", "style": "D", "firstpagenum": 1})
            rules.append({"startpage": v["start"] - 1, "prefix": v["prefix"], "style": v["style"],
                          "firstpagenum": v["first"]})
            doc.set_page_labels(sorted(rules, key=lambda r: r["startpage"]))
        self.modify("Page labels", fn)

    # ================================================================ document
    def edit_properties(self):
        m = docinfo.get_metadata(self.doc)
        d = FormDialog(self, "Document properties")
        for k in ("title", "author", "subject", "keywords"):
            d.text(k, k.capitalize(), m.get(k, ""))
        d.text("language", "Language", m.get("language", ""), "e.g. en-US")
        d.text("creator", "Created with", m.get("creator", ""))
        d.note("\n".join(f"{a}: {b}" for a, b in docinfo.info_summary(self.doc, self.pdoc.path)))
        if d.finish().exec():
            v = d.values()
            self.modify("Properties", lambda doc: docinfo.set_metadata(doc, v))

    def apply_bookmarks(self, toc):
        self.modify("Bookmarks", lambda d: docinfo.set_bookmarks(d, toc))

    def bookmarks_from_headings(self):
        n = self.modify("Bookmarks from headings", docinfo.bookmarks_from_headings)
        self.bookmarks_panel.rebuild()
        self.statusBar().showMessage(f"Created {n or 0} bookmarks", 5000)

    def add_attachments(self, paths):
        self.modify("Attach files", lambda d: [docinfo.add_attachment(d, p) for p in paths])
        self.docks[0].show()
        self.left_tabs.setCurrentWidget(self.attach_panel)

    def remove_attachment(self, name):
        self.modify("Remove attachment", lambda d: docinfo.remove_attachment(d, name))

    def add_watermark(self):
        d = FormDialog(self, "Add watermark")
        d.text("text", "Text", "CONFIDENTIAL")
        d.file("image", "or image", "", "Images (*.png *.jpg *.jpeg)")
        d.number("size", "Text size", 64, 6, 400)
        d.color("color", "Colour", "#c8371e")
        d.number("opacity", "Opacity", 15, 1, 100, suffix=" %")
        d.number("angle", "Angle", 45, -180, 180, suffix=" °")
        d.number("scale", "Image width", 50, 5, 100, suffix=" % of page")
        d.choice("pos", "Position", [("Centre", "center"), ("Top", "top"), ("Bottom", "bottom")])
        d.check("behind", "", False, "Place behind page content")
        d.text("pages", "Pages", "", "All pages")
        if not d.finish().exec():
            return
        v = d.values()
        img = Path(v["image"]).read_bytes() if v["image"] else None
        wm = stamps.Watermark(text=v["text"], image=img, fontsize=v["size"], color=v["color"], opacity=v["opacity"] / 100,
                              angle=v["angle"], behind=v["behind"], scale=v["scale"] / 100, position=v["pos"])
        idx = pages.parse_ranges(v["pages"], self.doc.page_count)
        self.modify("Watermark", lambda doc: stamps.add_watermark(doc, wm, idx))

    def add_header_footer(self, bates=False):
        d = FormDialog(self, "Header and footer", "Use {n} for the page number, {N} for the total, {date}, {file}, "
                                                  "{title} and {bates}.")
        for k, label, val in (("header_left", "Header left", ""), ("header_center", "Header centre", ""),
                              ("header_right", "Header right", ""), ("footer_left", "Footer left", ""),
                              ("footer_center", "Footer centre", "Page {n} of {N}"), ("footer_right", "Footer right", "")):
            d.text(k, label, val)
        d.number("fontsize", "Text size", 9, 5, 48)
        d.color("color", "Colour", "#404040")
        d.number("margin", "Distance from edge", 10, 2, 60, suffix=" mm")
        d.number("start", "First page number", 1, 0, 100000)
        d.text("date_format", "Date format", "%Y-%m-%d")
        d.check("skip_first", "", False, "Skip the first page")
        d.text("pages", "Pages", "", "All pages")
        if not d.finish().exec():
            return
        v = d.values()
        hf = stamps.HeaderFooter(**{k: v[k] for k in ("header_left", "header_center", "header_right", "footer_left",
                                                     "footer_center", "footer_right", "fontsize", "date_format",
                                                     "skip_first")},
                                 color=v["color"], margin=v["margin"] * 72 / 25.4, start_number=v["start"],
                                 filename=self.pdoc.title)
        idx = pages.parse_ranges(v["pages"], self.doc.page_count)
        self.modify("Header and footer", lambda doc: stamps.add_header_footer(doc, hf, idx))

    def add_bates(self):
        d = FormDialog(self, "Bates numbering", "Adds a unique legal identifier to every page.")
        d.text("prefix", "Prefix", "ABC-")
        d.number("start", "Start number", 1, 0, 10 ** 9)
        d.number("digits", "Digits", 6, 1, 12)
        d.text("suffix", "Suffix", "")
        d.choice("pos", "Position", [("Bottom right", "footer_right"), ("Bottom left", "footer_left"),
                                     ("Bottom centre", "footer_center"), ("Top right", "header_right"),
                                     ("Top left", "header_left")])
        if not d.finish().exec():
            return
        v = d.values()
        rng = self.modify("Bates numbering", lambda doc: stamps.add_bates(doc, v["prefix"], v["start"], v["digits"],
                                                                         v["suffix"], v["pos"]))
        if rng:
            self.statusBar().showMessage(f"Numbered {rng}", 8000)

    def add_background(self):
        d = FormDialog(self, "Page background")
        d.color("color", "Colour", "#fff8e6")
        d.text("pages", "Pages", "", "All pages")
        if d.finish().exec():
            v = d.values()
            idx = pages.parse_ranges(v["pages"], self.doc.page_count)
            self.modify("Background", lambda doc: stamps.add_background(doc, v["color"], idx))

    # ================================================================ redaction / clean-up
    def redact_matches(self, matches):
        n = self.modify("Mark redactions", lambda d: annotate.redact_matches(d, matches))
        self.statusBar().showMessage(f"Marked {n or 0} areas. Review them, then use Protect > Apply redactions.", 8000)

    def markup_matches(self, matches, kind):
        st = self.style()
        st.color = (1.0, 0.85, 0.0)
        self.modify("Highlight matches", lambda d: [annotate.markup_quads(d[i], [q], kind, st) for i, q, _ in matches])

    def redact_patterns(self):
        d = FormDialog(self, "Find and redact", "Mark every match for redaction. You can review the marks before "
                                                "applying them.")
        for k in annotate.REDACTION_PATTERNS:
            d.check("p:" + k, "", False, k)
        d.text("words", "Words or phrases", "", "comma separated")
        d.text("regex", "Custom pattern", "", "regular expression")
        d.text("overlay", "Text on the black box", "", "e.g. REDACTED")
        d.check("apply", "", False, "Apply immediately (cannot be reviewed)")
        if not d.finish().exec():
            return
        v = d.values()

        def fn(doc):
            matches = []
            for k, rx in annotate.REDACTION_PATTERNS.items():
                if v["p:" + k]:
                    matches += annotate.find_matches(doc, rx, regex=True)
            for w in [w.strip() for w in v["words"].split(",") if w.strip()]:
                matches += annotate.find_matches(doc, w)
            if v["regex"]:
                matches += annotate.find_matches(doc, v["regex"], regex=True)
            annotate.redact_matches(doc, matches, v["overlay"])
            if v["apply"]:
                annotate.apply_redactions(doc)
            return len(matches)
        n = self.modify("Find and redact", fn, structure=bool(v["apply"]))
        self.statusBar().showMessage(f"{n or 0} matches {'redacted' if v['apply'] else 'marked for redaction'}", 8000)

    def apply_redactions(self):
        n = annotate.pending_redactions(self.doc)
        if not n:
            common.info(self, "Redaction", "There are no areas marked for redaction. Use the redaction tool or Find "
                                           "and redact first.")
            return
        d = FormDialog(self, "Apply redactions", f"{n} marked area(s) will be removed permanently: text, image pixels "
                                                 "and drawings under them are deleted, not just hidden.")
        d.choice("images", "Images under marks", [("Black out the covered pixels", "pixels"),
                                                   ("Remove whole images that touch a mark", "remove"),
                                                   ("Leave images", "none")])
        d.check("art", "", True, "Remove vector drawings under the marks")
        d.check("meta", "", True, "Also remove hidden information (metadata, hidden text, scripts)")
        if not d.finish().exec():
            return
        v = d.values()

        def fn(doc):
            annotate.apply_redactions(doc, v["images"], v["art"])
            if v["meta"]:
                optimize.sanitize(doc, attachments=False)
        self.modify("Apply redactions", fn, structure=True)
        self.statusBar().showMessage("Redactions applied. Save to keep them.", 8000)

    def sanitize(self):
        d = FormDialog(self, "Remove hidden information")
        opts = [("metadata", "Metadata (author, title, XMP)"), ("javascript", "Scripts"), ("attachments", "Attached files"),
                ("hidden_text", "Hidden text"), ("comments", "Comments and markup"), ("links", "Links"),
                ("thumbnails", "Embedded thumbnails")]
        for k, label in opts:
            d.check(k, "", k not in ("comments", "links"), label)
        if d.finish().exec():
            v = d.values()
            self.modify("Remove hidden information", lambda doc: optimize.sanitize(doc, **v), structure=True)

    def flatten_all(self):
        if QMessageBox.question(self, "Flatten", "Turn all comments and form fields into fixed page content? "
                                                 "They can no longer be edited.") == QMessageBox.StandardButton.Yes:
            self.modify("Flatten", lambda d: annotate.flatten_annotations(d, True), structure=True)

    def delete_all_annots(self):
        if QMessageBox.question(self, "Delete comments", "Delete every comment and markup in this document?") == \
                QMessageBox.StandardButton.Yes:
            self.modify("Delete all comments", annotate.delete_all_annotations, structure=True)

    # ================================================================ forms
    def set_field(self, f, value):
        self.modify("Fill form", lambda d: forms.set_value(d, f.page, f.xref, value), [f.page])

    def import_form_data(self):
        p, _ = QFileDialog.getOpenFileName(self, "Import form data", "", "Form data (*.xfdf *.json)")
        if p:
            n = self.modify("Import form data", lambda d: forms.import_json(d, p) if p.lower().endswith(".json")
                            else forms.import_xfdf(d, p))
            self.statusBar().showMessage(f"Filled {n or 0} fields", 5000)

    def export_form_data(self):
        p, _ = QFileDialog.getSaveFileName(self, "Export form data", Path(self.pdoc.title).stem + ".xfdf",
                                           "XFDF (*.xfdf);;JSON (*.json)")
        if p:
            (forms.export_json if p.lower().endswith(".json") else forms.export_xfdf)(self.doc, p)

    def reset_form(self):
        self.modify("Clear form", forms.reset)

    def flatten_forms(self):
        if QMessageBox.question(self, "Flatten forms", "Turn the form fields into fixed page content?") == \
                QMessageBox.StandardButton.Yes:
            self.modify("Flatten forms", forms.flatten, structure=True)

    # ================================================================ heavy tools (background)
    def _snapshot(self) -> bytes:
        return self.doc.tobytes(garbage=1)

    def _temp_pdf(self) -> str:
        fd, p = tempfile.mkstemp(suffix=".pdf")
        with os.fdopen(fd, "wb") as fh:
            fh.write(self._snapshot())
        return p

    def run_ocr(self):
        if not ocr.available():
            common.error(self, "OCR", "Tesseract OCR was not found. Install it (see Help > External tools status), "
                                      "then try again.")
            return
        langs = ocr.languages()
        d = FormDialog(self, "Recognise text (OCR)", "Adds an invisible text layer so scanned pages can be searched, "
                                                     "selected and copied. The page images are not changed.")
        d.choice("lang", "Language", [(l, l) for l in langs], "eng" if "eng" in langs else None)
        d.text("extra", "More languages", "", "e.g. deu+fra")
        d.choice("dpi", "Resolution", [("300 dpi (recommended)", 300), ("200 dpi (faster)", 200), ("400 dpi (small print)", 400)])
        d.check("skip", "", True, "Skip pages that already have text")
        if not d.finish().exec():
            return
        v = d.values()
        lang = "+".join([v["lang"]] + [x for x in v["extra"].replace(",", "+").split("+") if x.strip()])
        data = self._snapshot()

        def done(res):
            out, st = res
            self.pdoc.replace_bytes(out, "OCR")
            self.after_change(None, True)
            common.info(self, "OCR", f"Recognised {st['words']:,} words on {st['pages']} page(s). "
                                     f"{st['skipped']} page(s) already had text.")
        run_task(self, "Recognising text", lambda prog: ocr.ocr_bytes(data, lang, v["dpi"], v["skip"], prog), done)

    def compress(self):
        d = FormDialog(self, "Reduce file size")
        d.choice("preset", "Quality", [(k, v) for k, v in optimize.PRESETS.items()], optimize.PRESETS["eBook (balanced)"])
        d.check("gray", "", False, "Convert images to greyscale")
        d.check("meta", "", False, "Remove metadata")
        if not d.finish().exec():
            return
        v = d.values()
        dpi, q = v["preset"]
        data = self._snapshot()
        before = len(self.pdoc.save_bytes())

        def done(out):
            after = len(out)
            if after >= before:
                common.info(self, "Reduce file size", "The file is already well optimised; no smaller version was made.")
                return
            self.pdoc.replace_bytes(out, "Reduce file size")
            self.after_change(None, True)
            common.info(self, "Reduce file size", f"{common.human_size(before)} → {common.human_size(after)} "
                                                  f"({100 - after * 100 // max(before, 1)}% smaller). Save to keep it.")
        run_task(self, "Reducing file size",
                 lambda prog: optimize.compress_bytes(data, dpi, q, v["gray"], True, v["meta"]), done)

    def save_pdfa(self):
        if not pdfa.ghostscript_exe():
            common.error(self, "PDF/A", "Ghostscript was not found. Install it (see Help > External tools status).")
            return
        d = FormDialog(self, "Save as PDF/A", "PDF/A is the ISO standard for long-term archiving: fonts are embedded, "
                                              "colours are defined and nothing depends on outside resources.")
        d.choice("part", "Version", [("PDF/A-2b (recommended)", 2), ("PDF/A-1b (oldest, widest support)", 1),
                                     ("PDF/A-3b (allows attachments)", 3)])
        if not d.finish().exec():
            return
        part = d.value("part")
        dst, _ = QFileDialog.getSaveFileName(self, "Save PDF/A", Path(self.pdoc.title).stem + "-pdfa.pdf", "PDF (*.pdf)")
        if not dst:
            return
        src = self._temp_pdf()
        title = (self.doc.metadata or {}).get("title", "") or Path(self.pdoc.title).stem

        def work(prog):
            prog(0, 2, "Converting with Ghostscript")
            pdfa.convert(src, dst, part, title)
            prog(1, 2, "Checking the result")
            return pdfa.validate(dst)

        def done(res):
            os.remove(src)
            passed, tool, report = res
            head = {True: "The file passed validation.", False: "The validator found problems.",
                    None: "Saved. A full validation needs veraPDF; the basic check below covers the main rules."}[passed]
            dialogs.ReportDialog(self, "PDF/A", text=f"{head}\n\nSaved to {dst}\n\n{report}").exec()
        run_task(self, "Creating PDF/A", work, done)

    def check_pdfa(self):
        path = self.pdoc.path if self.pdoc.path and not self.pdoc.dirty else self._temp_pdf()
        run_task(self, "Checking PDF/A", lambda prog: pdfa.validate(path),
                 lambda res: dialogs.ReportDialog(self, f"PDF/A check ({res[1]})", text=res[2]).exec())

    def export(self, kind):
        stem = Path(self.pdoc.title).stem
        folder = common.setting("last_dir", os.path.expanduser("~"))
        if kind in ("images", "svg"):
            d = FormDialog(self, "Export images")
            if kind == "images":
                d.choice("fmt", "Format", [("PNG", "png"), ("JPEG", "jpg"), ("TIFF (one file)", "tiff")])
                d.choice("dpi", "Resolution", [("150 dpi", 150), ("300 dpi", 300), ("72 dpi", 72), ("600 dpi", 600)])
            d.text("pages", "Pages", "", "All pages")
            if not d.finish().exec():
                return
            v = d.values()
            out = QFileDialog.getExistingDirectory(self, "Export to folder", folder)
            if not out:
                return
            idx = pages.parse_ranges(v["pages"], self.doc.page_count)
            if kind == "svg":
                sub = pages.extract(self.doc, idx)
                res = convert.to_epub_or_svg(sub, out, stem)
            else:
                data = self._snapshot()
                run_task(self, "Exporting images", lambda prog: convert.to_images(
                    fitz.open("pdf", data), out, stem, v["fmt"], v["dpi"], idx, prog),
                         lambda res: self.statusBar().showMessage(f"Saved {len(res)} file(s) to {out}", 8000))
                return
            self.statusBar().showMessage(f"Saved {len(res)} file(s) to {out}", 8000)
            return
        ext = {"docx": "docx", "xlsx": "xlsx", "txt": "txt", "html": "html", "md": "md", "odt": "odt", "rtf": "rtf"}[kind]
        dst, _ = QFileDialog.getSaveFileName(self, "Export", os.path.join(folder, f"{stem}.{ext}"), f"*.{ext}")
        if not dst:
            return
        if kind in ("txt", "html", "md"):
            text = {"txt": convert.to_text, "html": convert.to_html, "md": convert.to_markdown}[kind](self.doc)
            Path(dst).write_text(text, encoding="utf-8")
            self.statusBar().showMessage(f"Saved {dst}", 6000)
            return
        if kind == "xlsx":
            n = convert.tables_to_xlsx(self.doc, dst)
            common.info(self, "Excel", f"Saved {n} table(s) to {dst}." if n else
                        "No tables were found, so the text was saved one line per row.")
            return
        src = self._temp_pdf()

        def work(prog):
            prog(0, 1, "Converting… this can take a while for long documents")
            if kind == "docx":
                return convert.to_docx(src, dst)
            return convert.to_office_via_libreoffice(src, dst, kind)
        run_task(self, "Converting", work, lambda _: (os.remove(src), self._offer_open(dst)))

    def _offer_open(self, path):
        if QMessageBox.question(self, "Done", f"Saved {os.path.basename(path)}. Open it now?") == \
                QMessageBox.StandardButton.Yes:
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def compare(self):
        p, _ = QFileDialog.getOpenFileName(self, "Compare with", common.setting("last_dir", ""), "PDF (*.pdf)")
        if not p:
            return
        try:
            other = document.load_any(p)
        except PasswordRequired:
            common.error(self, "Compare", "That file is password protected. Open it and remove the password first.")
            return
        html, summary = docinfo.compare(self.doc, other, self.pdoc.title, os.path.basename(p))
        dlg = dialogs.ReportDialog(self, "Comparison", html=html, save_name="comparison.html")
        dlg.exec()
        if summary["pages_changed"] and QMessageBox.question(
                self, "Compare", "Also open a visual comparison with the changed areas marked in red?") == \
                QMessageBox.StandardButton.Yes:
            w = MainWindow()
            pd = PdfDoc(docinfo.visual_diff(self.doc, other))
            pd.dirty = True
            w.load(pd)
            w.show()

    def accessibility(self):
        checks = docinfo.accessibility_check(self.doc)
        rows = "".join(f"<tr><td style='color:{'#1a7f37' if ok else '#c8371e'};font-weight:bold'>{'Pass' if ok else 'Fix'}"
                       f"</td><td><b>{name}</b><br><span style='color:#666'>{note}</span></td></tr>"
                       for name, ok, note in checks)
        html = (f"<h2>Accessibility check</h2><p>Checks that can be read from the file (part of PDF/UA and WCAG). "
                f"A full PDF/UA check needs a tagged source document and a tool such as PAC.</p>"
                f"<table cellpadding='6'>{rows}</table>")
        dlg = dialogs.ReportDialog(self, "Accessibility", html=html, save_name="accessibility.html")
        dlg.exec()
        if any(not ok for name, ok, _ in checks[1:4]) and QMessageBox.question(
                self, "Accessibility", "Fix the title, language and window-title settings now?") == \
                QMessageBox.StandardButton.Yes:
            title, ok1 = QInputDialog.getText(self, "Title", "Document title:",
                                              text=(self.doc.metadata or {}).get("title") or Path(self.pdoc.title).stem)
            lang, ok2 = QInputDialog.getText(self, "Language", "Language code:", text=docinfo.get_language(self.doc) or "en-US")
            if ok1 and ok2:
                self.modify("Accessibility fixes", lambda d: docinfo.fix_simple_accessibility(d, title, lang))

    def batch(self):
        dlg = dialogs.BatchDialog(self)
        if not dlg.exec():
            return
        files, op, param, out = dlg.job()

        def done(res):
            msg = f"Created {len(res['outputs'])} file(s) in {out}."
            if res["failed"]:
                msg += "\n\nProblems:\n" + "\n".join(f"{os.path.basename(f)}: {e}" for f, e in res["failed"][:20])
            common.info(self, "Batch", msg)
        run_task(self, "Batch processing", lambda prog: batch.run(files, op, param, out, prog), done)

    # ================================================================ security & signatures
    def security(self):
        dlg = dialogs.SecurityDialog(self, self.pdoc.security)
        if dlg.exec():
            self.pdoc.security = dlg.result_security
            self.pdoc.dirty = True
            self.update_ui()
            self.statusBar().showMessage("Security removed. Save to apply." if dlg.removed else
                                         "Security set. It is applied when you save.", 8000)

    def create_digital_id(self):
        d = FormDialog(self, "Create a digital ID", "Makes a self-signed certificate for signing. Others will see your "
                                                    "signature as intact but not trusted until they add your .cer file "
                                                    "to their trusted list. For legally recognised signatures, use an ID "
                                                    "from a certificate authority (a .p12 or .pfx file).")
        d.text("name", "Your name", common.setting("author", ""))
        d.text("email", "Email", "")
        d.text("org", "Organisation", "")
        d.text("country", "Country code", "", "e.g. US")
        d.text("pw", "Password", "", password=True)
        d.text("pw2", "Confirm password", "", password=True)
        d.number("years", "Valid for", 5, 1, 30, suffix=" years")
        d.file("path", "Save as", os.path.join(os.path.expanduser("~"), "my-digital-id.p12"), "Digital ID (*.p12)", save=True)
        d.validator = lambda: ("Enter your name" if not d.value("name") else
                               "Passwords do not match" if d.value("pw") != d.value("pw2") else
                               "Use a password of at least 6 characters" if len(d.value("pw")) < 6 else None)
        if not d.finish().exec():
            return
        v = d.values()
        try:
            signing.create_self_signed(v["path"], v["pw"], v["name"], v["email"], v["org"], v["country"], v["years"])
        except Exception as e:
            common.error(self, "Digital ID", e)
            return
        common.set_setting("p12", v["path"])
        common.info(self, "Digital ID", f"Created {v['path']}\nand the public certificate "
                                        f"{Path(v['path']).with_suffix('.cer')} to share with people who check your signatures.")

    def start_digital_sign(self, certify=False):
        self._certify = certify
        self.set_tool("digisign")
        self.statusBar().showMessage("Drag a box where the signature should appear (or click for a default size).", 10000)

    def digital_sign(self, i, rect, certify=False):
        if self.pdoc.dirty or not self.pdoc.path:
            if QMessageBox.question(self, "Sign", "The document must be saved before signing. Save now?") != \
                    QMessageBox.StandardButton.Yes or not self.save():
                return
        stem = Path(self.pdoc.path).stem
        d = FormDialog(self, "Certify document" if certify else "Sign with digital ID")
        d.file("p12", "Digital ID (.p12/.pfx)", common.setting("p12", ""), "Digital ID (*.p12 *.pfx)")
        d.text("pw", "ID password", "", password=True)
        d.text("reason", "Reason", "I approve this document" if not certify else "I am the author of this document")
        d.text("location", "Location", "")
        d.text("contact", "Contact", "")
        if certify:
            d.choice("docmdp", "Allowed after certifying", [("Filling in forms and signing", "fill_forms"),
                                                            ("Forms, signing and comments", "annotate"),
                                                            ("No changes", "no_changes")])
        tsa = d.choice("tsa", "Time-stamp server", [("None", "")] + [(u, u) for u in TSA_PRESETS[1:]])
        tsa.setEditable(True)
        d.check("image", "", bool(dialogs.saved_signature()), "Show my handwritten signature in the box")
        d.file("out", "Save signed file as", os.path.join(os.path.dirname(self.pdoc.path), f"{stem}-signed.pdf"),
               "PDF (*.pdf)", save=True)
        d.note("A time-stamp server proves when you signed (PAdES B-T) and needs internet access.")
        if not d.finish().exec():
            return
        v = d.values()
        common.set_setting("p12", v["p12"])
        existing = signing.list_signature_fields(self.pdoc.path)
        n = 1
        while f"Signature{n}" in existing:
            n += 1
        img = ""
        if v["image"] and dialogs.saved_signature():
            fd, img = tempfile.mkstemp(suffix=".png")
            with os.fdopen(fd, "wb") as fh:
                fh.write(dialogs.saved_signature())
        tsa_url = d.w["tsa"].currentText().strip() if d.w["tsa"].currentText() != "None" else ""
        req = signing.SignRequest(v["p12"], v["pw"], f"Signature{n}", i, tuple(rect), v["reason"], v["location"],
                                  v["contact"], certify, v.get("docmdp") or "fill_forms", tsa_url,
                                  doc_password=(self.pdoc.security.owner_pw if self.pdoc.security else ""),
                                  image_path=img)
        src, dst = self.pdoc.path, v["out"]

        def done(_):
            if img:
                os.remove(img)
            self.pdoc.dirty = False
            self.open_here(dst)
            self.docks[1].show()
            self.right_tabs.setCurrentWidget(self.sig_panel)
            self.statusBar().showMessage(f"Signed and saved as {dst}", 10000)
        run_task(self, "Signing", lambda prog: signing.sign_file(src, dst, req), done)

    def verify_signatures(self, online=False, quiet=False):
        if not self.pdoc.path:
            if not quiet:
                common.info(self, "Signatures", "Save the document first.")
            return
        path = self.pdoc.path
        trusted = common.setting("trusted_certs", [], list) or []
        pw = self.pdoc.security.user_pw if self.pdoc.security else ""

        def done(res):
            self.sig_panel.show_results(res)
            if not quiet:
                self.docks[1].show()
                self.right_tabs.setCurrentWidget(self.sig_panel)
            if self.pdoc.dirty and res:
                self.statusBar().showMessage("Checked the saved file; unsaved changes are not included.", 8000)
        run_task(self, "Checking signatures", lambda prog: signing.verify_file(path, trusted, online, pw), done,
                 (lambda m: None) if quiet else None)

    # ================================================================ help
    def tools_status(self):
        rows = [("Tesseract OCR", ocr.tesseract_exe(), "Text recognition. Windows: install from github.com/UB-Mannheim/"
                 "tesseract/wiki · macOS: brew install tesseract · Linux: apt install tesseract-ocr"),
                ("OCR languages", ", ".join(ocr.languages()) or None, "Add more language files (e.g. tesseract-ocr-deu)."),
                ("Ghostscript", pdfa.ghostscript_exe(), "PDF/A. Windows/macOS: ghostscript.com · Linux: apt install ghostscript"),
                ("LibreOffice", convert.soffice_exe(), "Open Word, Excel, PowerPoint. libreoffice.org"),
                ("veraPDF", pdfa.verapdf_exe(), "Optional: full PDF/A validation. verapdf.org"),
                ("Unicode font", fonts.unicode_font(),
                 "For editing text in non-Latin scripts.")]
        html = "<h3>External tools</h3><table cellpadding='6'>" + "".join(
            f"<tr><td><b>{n}</b></td><td style='color:{'#1a7f37' if p else '#c8371e'}'>{p or 'Not found'}</td></tr>"
            f"<tr><td></td><td style='color:#666'>{hint}</td></tr>" for n, p, hint in rows) + "</table>"
        dialogs.ReportDialog(self, "External tools", html=html).exec()

    def about(self):
        QMessageBox.about(self, "About PDF Studio",
                          f"<h3>PDF Studio {__version__}</h3><p>A desktop PDF editor.</p>"
                          f"<p>Engine: MuPDF {fitz.mupdf_version} via PyMuPDF {fitz.version[0]} · Qt {__import__('PySide6').__version__}"
                          f" · pyHanko for signatures · Tesseract for OCR · Ghostscript for PDF/A.</p>"
                          "<p>Licensed under the GNU AGPL v3 (required by MuPDF).</p>")


def _spec(idx: list[int]) -> str:
    if not idx:
        return ""
    idx = sorted(idx)
    out, start, prev = [], idx[0], idx[0]
    for i in idx[1:] + [None]:
        if i is not None and i == prev + 1:
            prev = i
            continue
        out.append(f"{start + 1}" if start == prev else f"{start + 1}-{prev + 1}")
        if i is not None:
            start = prev = i
    return ",".join(out)


def open_path(path: str, origin: MainWindow | None) -> None:
    for w in WINDOWS:
        if w.pdoc and w.pdoc.path and os.path.abspath(w.pdoc.path) == os.path.abspath(path):
            w.raise_()
            w.activateWindow()
            return
    if origin is not None and (origin.pdoc is None or (not origin.pdoc.dirty and not origin.pdoc.path)):
        origin.open_here(path)
        return
    w = MainWindow()
    if w.open_here(path):
        w.show()
    else:
        w.close()
