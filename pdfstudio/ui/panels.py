"""Side panels: pages, bookmarks, comments, search, forms, attachments and signatures."""
from __future__ import annotations

import os

import pymupdf as fitz
from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QHeaderView,
                               QInputDialog, QLabel, QLineEdit, QListView, QListWidget, QListWidgetItem, QMenu,
                               QMessageBox, QPlainTextEdit, QPushButton, QSizePolicy, QTableWidget, QTableWidgetItem,
                               QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from ..core import annotate, docinfo, forms
from . import common


def _bar(*buttons) -> QHBoxLayout:
    h = QHBoxLayout()
    h.setContentsMargins(0, 0, 0, 0)
    for b in buttons:
        h.addWidget(b)
    h.addStretch(1)
    return h


def _btn(text, slot, tip="") -> QToolButton:
    b = QToolButton()
    b.setText(text)
    b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
    b.clicked.connect(slot)
    if tip:
        b.setToolTip(tip)
    return b


# ---------------------------------------------------------------- pages
class ThumbList(QListWidget):
    orderChanged = Signal(list)

    def dropEvent(self, e):
        super().dropEvent(e)
        order = [self.item(r).data(Qt.ItemDataRole.UserRole) for r in range(self.count())]
        if order != sorted(order):
            QTimer.singleShot(0, lambda: self.orderChanged.emit(order))


class PagesPanel(QWidget):
    pageClicked = Signal(int)

    def __init__(self, main):
        super().__init__()
        self.main = main
        v = QVBoxLayout(self)
        v.setContentsMargins(6, 6, 6, 6)
        self.list = ThumbList()
        self.list.setViewMode(QListView.ViewMode.IconMode)
        self.list.setFlow(QListView.Flow.LeftToRight)
        self.list.setWrapping(True)
        self.list.setResizeMode(QListView.ResizeMode.Adjust)
        self.list.setMovement(QListView.Movement.Snap)
        self.list.setIconSize(QSize(110, 140))
        self.list.setGridSize(QSize(130, 176))
        self.list.setSpacing(4)
        self.list.setUniformItemSizes(True)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.list.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.list.itemClicked.connect(lambda it: self.pageClicked.emit(self.list.row(it)))
        self.list.orderChanged.connect(main.reorder_pages)
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._menu)
        v.addWidget(self.list)
        self._todo: list[int] = []
        self._timer = QTimer(self, interval=0, timeout=self._render_some)

    def selected_pages(self) -> list[int]:
        rows = sorted(self.list.row(it) for it in self.list.selectedItems())
        return rows or [self.main.view.current]

    def rebuild(self) -> None:
        doc = self.main.doc
        self.list.clear()
        if not doc:
            return
        blank = QPixmap(110, 140)
        blank.fill(QColor("white"))
        for i in range(doc.page_count):
            it = QListWidgetItem(QIcon(blank), str(i + 1))
            it.setData(Qt.ItemDataRole.UserRole, i)
            it.setTextAlignment(Qt.AlignmentFlag.AlignHCenter)
            self.list.addItem(it)
        self._todo = list(range(doc.page_count))
        self._timer.start()

    def refresh(self, pages: list[int]) -> None:
        if not self.main.doc or self.list.count() != self.main.doc.page_count:
            self.rebuild()
            return
        self._todo = sorted(set(self._todo) | set(pages))
        self._timer.start()

    def _render_some(self) -> None:
        doc = self.main.doc
        for _ in range(4):
            if not self._todo or not doc:
                self._timer.stop()
                return
            i = self._todo.pop(0)
            if i >= doc.page_count or i >= self.list.count():
                continue
            page = doc[i]
            z = min(110 / page.rect.width, 140 / page.rect.height) * self.devicePixelRatioF()
            pm = page.get_pixmap(matrix=fitz.Matrix(z, z), annots=True, alpha=False)
            img = QImage(pm.samples, pm.width, pm.height, pm.stride, QImage.Format.Format_RGB888).copy()
            px = QPixmap.fromImage(img)
            px.setDevicePixelRatio(self.devicePixelRatioF())
            self.list.item(i).setIcon(QIcon(px))

    def set_current(self, i: int) -> None:
        if 0 <= i < self.list.count():
            self.list.blockSignals(True)
            if len(self.list.selectedItems()) <= 1:
                self.list.setCurrentRow(i)
            self.list.scrollToItem(self.list.item(i))
            self.list.blockSignals(False)

    def _menu(self, pos):
        m = QMenu(self)
        for name in ("rotate_left", "rotate_right", None, "insert_blank", "insert_file", "duplicate_pages",
                     "extract_pages", "delete_pages", None, "crop_pages", "export_images"):
            if name is None:
                m.addSeparator()
            else:
                m.addAction(self.main.actions[name])
        m.exec(self.list.mapToGlobal(pos))


# ---------------------------------------------------------------- bookmarks
class BookmarksPanel(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        v = QVBoxLayout(self)
        v.setContentsMargins(6, 6, 6, 6)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.itemClicked.connect(self._go)
        self.tree.itemChanged.connect(lambda *_: self._commit())
        self.tree.setEditTriggers(QAbstractItemView.EditTrigger.EditKeyPressed |
                                  QAbstractItemView.EditTrigger.SelectedClicked)
        v.addWidget(self.tree)
        v.addLayout(_bar(_btn("Add", self.add, "Bookmark the current page"), _btn("Delete", self.delete)))
        v.addLayout(_bar(_btn("↑", lambda: self.move(-1), "Move up"), _btn("↓", lambda: self.move(1), "Move down"),
                         _btn("→", lambda: self.indent(1), "Make child"),
                         _btn("←", lambda: self.indent(-1), "Move out a level")))
        v.addLayout(_bar(_btn("From headings", self.generate, "Create bookmarks from large-font headings")))
        self._loading = False

    def rebuild(self) -> None:
        self._loading = True
        self.tree.clear()
        doc = self.main.doc
        parents = {0: self.tree.invisibleRootItem()}
        if doc:
            for lvl, title, page in docinfo.get_bookmarks(doc):
                parent = parents.get(lvl - 1, self.tree.invisibleRootItem())
                it = QTreeWidgetItem(parent, [title])
                it.setData(0, Qt.ItemDataRole.UserRole, page)
                it.setToolTip(0, f"Page {page}")
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsEditable)
                parents[lvl] = it
        self.tree.expandAll()
        self._loading = False

    def _toc(self) -> list[list]:
        out = []

        def walk(item, lvl):
            for k in range(item.childCount()):
                c = item.child(k)
                out.append([lvl, c.text(0), int(c.data(0, Qt.ItemDataRole.UserRole) or 1)])
                walk(c, lvl + 1)
        walk(self.tree.invisibleRootItem(), 1)
        return out

    def _commit(self) -> None:
        if not self._loading:
            self.main.apply_bookmarks(self._toc())

    def _go(self, it, _col=0):
        p = it.data(0, Qt.ItemDataRole.UserRole)
        if p:
            self.main.view.go_to(int(p) - 1)

    def add(self):
        title, ok = QInputDialog.getText(self, "Add bookmark", "Title:",
                                         text=f"Page {self.main.view.current + 1}")
        if not ok or not title:
            return
        self._loading = True
        cur = self.tree.currentItem()
        root = self.tree.invisibleRootItem()
        parent = (cur.parent() or root) if cur else root
        it = QTreeWidgetItem([title])
        it.setData(0, Qt.ItemDataRole.UserRole, self.main.view.current + 1)
        it.setFlags(it.flags() | Qt.ItemFlag.ItemIsEditable)
        idx = parent.indexOfChild(cur) + 1 if cur else parent.childCount()
        parent.insertChild(idx, it)
        self._loading = False
        self._commit()

    def delete(self):
        it = self.tree.currentItem()
        if not it:
            return
        (it.parent() or self.tree.invisibleRootItem()).removeChild(it)
        self._commit()

    def move(self, d):
        it = self.tree.currentItem()
        if not it:
            return
        par = it.parent() or self.tree.invisibleRootItem()
        i = par.indexOfChild(it)
        j = i + d
        if 0 <= j < par.childCount():
            self._loading = True
            par.takeChild(i)
            par.insertChild(j, it)
            self.tree.setCurrentItem(it)
            self._loading = False
            self._commit()

    def indent(self, d):
        it = self.tree.currentItem()
        if not it:
            return
        par = it.parent() or self.tree.invisibleRootItem()
        i = par.indexOfChild(it)
        self._loading = True
        if d > 0 and i > 0:
            par.takeChild(i)
            par.child(i - 1).addChild(it)
        elif d < 0 and it.parent():
            gp = par.parent() or self.tree.invisibleRootItem()
            par.takeChild(i)
            gp.insertChild(gp.indexOfChild(par) + 1, it)
        self.tree.expandAll()
        self.tree.setCurrentItem(it)
        self._loading = False
        self._commit()

    def generate(self):
        self.main.bookmarks_from_headings()


# ---------------------------------------------------------------- comments
class CommentsPanel(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        v = QVBoxLayout(self)
        v.setContentsMargins(6, 6, 6, 6)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filter comments")
        self.filter.textChanged.connect(self.rebuild)
        v.addWidget(self.filter)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Page", "Type", "Author", "Text"])
        self.tree.setRootIsDecorated(False)
        self.tree.header().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.tree.itemClicked.connect(self._go)
        self.tree.itemDoubleClicked.connect(lambda it, c: main.edit_annotation(*it.data(0, Qt.ItemDataRole.UserRole)))
        v.addWidget(self.tree)
        v.addLayout(_bar(_btn("Delete", self._delete), _btn("Export summary…", self._export)))

    def rebuild(self, *_):
        self.tree.clear()
        doc = self.main.doc
        if not doc:
            return
        f = self.filter.text().lower()
        for c in annotate.list_comments(doc):
            row = [str(c["page"] + 1), c["type"], c["author"], c["content"].replace("\n", " ")]
            if f and f not in " ".join(row).lower():
                continue
            it = QTreeWidgetItem(row)
            it.setData(0, Qt.ItemDataRole.UserRole, (c["page"], c["xref"]))
            self.tree.addTopLevelItem(it)
        for k in range(3):
            self.tree.resizeColumnToContents(k)

    def _go(self, it, _c=0):
        p, xref = it.data(0, Qt.ItemDataRole.UserRole)
        page = self.main.doc[p]
        a = annotate.get_annot(page, xref)
        if a:
            self.main.view.go_to(p, self.main.view.to_scene_rect(p, a.rect).top() - self.main.view.slots[p].rect.top())
            self.main.view.select_annot(p, xref)

    def _delete(self):
        it = self.tree.currentItem()
        if it:
            p, xref = it.data(0, Qt.ItemDataRole.UserRole)
            self.main.delete_annotation(p, xref)

    def _export(self):
        path, _ = QFileDialog.getSaveFileName(self, "Export comments", "comments.txt", "Text (*.txt);;CSV (*.csv)")
        if not path:
            return
        rows = annotate.list_comments(self.main.doc)
        import csv
        with open(path, "w", encoding="utf-8", newline="") as fh:
            if path.lower().endswith(".csv"):
                w = csv.writer(fh)
                w.writerow(["page", "type", "author", "date", "text"])
                for c in rows:
                    w.writerow([c["page"] + 1, c["type"], c["author"], c["date"], c["content"]])
            else:
                for c in rows:
                    fh.write(f"Page {c['page'] + 1} · {c['type']} · {c['author']}\n{c['content']}\n\n")


# ---------------------------------------------------------------- search
class SearchPanel(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        self.hits: list[tuple[int, fitz.Quad, str]] = []
        v = QVBoxLayout(self)
        v.setContentsMargins(6, 6, 6, 6)
        self.q = QLineEdit()
        self.q.setPlaceholderText("Find text (Enter)")
        self.q.returnPressed.connect(self.run)
        v.addWidget(self.q)
        self.case = QCheckBox("Match case")
        self.regex = QCheckBox("Regular expression")
        v.addLayout(_bar(self.case, self.regex))
        self.pattern = QComboBox()
        self.pattern.addItem("Common patterns…", "")
        for k, rx in annotate.REDACTION_PATTERNS.items():
            self.pattern.addItem(k, rx)
        self.pattern.activated.connect(self._pattern)
        v.addWidget(self.pattern)
        self.info = QLabel("")
        v.addWidget(self.info)
        self.list = QListWidget()
        self.list.currentRowChanged.connect(self._go)
        v.addWidget(self.list, 1)
        v.addLayout(_bar(_btn("Prev", lambda: self.step(-1)), _btn("Next", lambda: self.step(1))))
        v.addLayout(_bar(_btn("Highlight all", self.highlight_all)))
        v.addLayout(_bar(_btn("Mark all for redaction", self.redact_all)))

    def _pattern(self, idx):
        rx = self.pattern.itemData(idx)
        if rx:
            self.q.setText(rx)
            self.regex.setChecked(True)
            self.run()

    def focus(self):
        self.q.setFocus()
        self.q.selectAll()

    def run(self):
        doc = self.main.doc
        self.list.clear()
        self.hits = []
        if not doc or not self.q.text().strip():
            self.main.view.set_search_hits([])
            self.info.setText("")
            return
        try:
            self.hits = annotate.find_matches(doc, self.q.text(), regex=self.regex.isChecked(), case=self.case.isChecked())
        except Exception as e:
            self.info.setText(f"Search error: {e}")
            return
        for i, q, s in self.hits[:2000]:
            ctx = doc[i].get_textbox(fitz.Rect(q.rect.x0 - 120, q.rect.y0 - 1, q.rect.x1 + 120, q.rect.y1 + 1))
            self.list.addItem(f"p. {i + 1}   {' '.join(ctx.split())[:90]}")
        n = len(self.hits)
        self.info.setText(f"{n} match{'es' if n != 1 else ''}" if n else "No matches. Scanned pages need OCR first.")
        self.main.view.set_search_hits([(i, q) for i, q, _ in self.hits], 0 if n else -1)
        if n:
            self.list.blockSignals(True)
            self.list.setCurrentRow(0)
            self.list.blockSignals(False)

    def _go(self, row):
        if 0 <= row < len(self.hits):
            self.main.view.set_search_hits([(i, q) for i, q, _ in self.hits], row)

    def step(self, d):
        if self.hits:
            self.list.setCurrentRow((self.list.currentRow() + d) % len(self.hits))

    def highlight_all(self):
        if self.hits:
            self.main.markup_matches(self.hits, "highlight")

    def redact_all(self):
        if self.hits:
            self.main.redact_matches(self.hits)


# ---------------------------------------------------------------- forms
class FormsPanel(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        v = QVBoxLayout(self)
        v.setContentsMargins(6, 6, 6, 6)
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["Field", "Value"])
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.cellClicked.connect(self._go)
        v.addWidget(self.table)
        self.empty = QLabel("This document has no form fields.\nUse Forms > Add field to create some.")
        self.empty.setWordWrap(True)
        v.addWidget(self.empty)
        v.addLayout(_bar(_btn("Import data…", main.import_form_data), _btn("Export data…", main.export_form_data)))
        v.addLayout(_bar(_btn("Reset", main.reset_form), _btn("Flatten", main.flatten_forms)))
        self.fields: list[forms.Field] = []

    def rebuild(self):
        doc = self.main.doc
        self.fields = forms.list_fields(doc) if doc else []
        self.table.setRowCount(0)
        self.empty.setVisible(not self.fields)
        self.table.setVisible(bool(self.fields))
        for r, f in enumerate(self.fields):
            self.table.insertRow(r)
            name = QTableWidgetItem(f.name)
            name.setToolTip(f"{f.kind_name} · page {f.page + 1}")
            name.setFlags(name.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(r, 0, name)
            self.table.setCellWidget(r, 1, self._editor(f))
        self.table.resizeColumnToContents(0)

    def _editor(self, f: forms.Field) -> QWidget:
        k = f.kind
        if k == fitz.PDF_WIDGET_TYPE_CHECKBOX or k == fitz.PDF_WIDGET_TYPE_RADIOBUTTON:
            w = QCheckBox(f.on_state if k == fitz.PDF_WIDGET_TYPE_RADIOBUTTON else "")
            w.setChecked(f.value not in (None, "", "Off", False))
            w.toggled.connect(lambda v, f=f: self.main.set_field(f, v))
        elif k in (fitz.PDF_WIDGET_TYPE_COMBOBOX, fitz.PDF_WIDGET_TYPE_LISTBOX):
            w = QComboBox()
            w.setEditable(k == fitz.PDF_WIDGET_TYPE_COMBOBOX)
            w.addItem("")
            for c in f.choices:
                w.addItem(c[1] if isinstance(c, (list, tuple)) else str(c))
            w.setCurrentText(str(f.value or ""))
            w.activated.connect(lambda _i, w=w, f=f: self.main.set_field(f, w.currentText()))
        elif k == fitz.PDF_WIDGET_TYPE_TEXT:
            w = QLineEdit(str(f.value or ""))
            w.editingFinished.connect(lambda w=w, f=f: (w.text() != str(f.value or "")) and self.main.set_field(f, w.text()))
        else:
            w = QLabel(f.kind_name + (" (signed)" if f.value else ""))
        w.setEnabled(not f.readonly)
        return w

    def _go(self, row, _col):
        if 0 <= row < len(self.fields):
            f = self.fields[row]
            self.main.view.go_to(f.page)


# ---------------------------------------------------------------- attachments
class AttachmentsPanel(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        v = QVBoxLayout(self)
        v.setContentsMargins(6, 6, 6, 6)
        self.list = QTreeWidget()
        self.list.setHeaderLabels(["File", "Size", "Description"])
        self.list.setRootIsDecorated(False)
        self.list.itemDoubleClicked.connect(lambda *_: self.save())
        v.addWidget(self.list)
        v.addLayout(_bar(_btn("Add…", self.add), _btn("Save…", self.save), _btn("Remove", self.remove)))

    def rebuild(self):
        self.list.clear()
        if not self.main.doc:
            return
        for a in docinfo.list_attachments(self.main.doc):
            it = QTreeWidgetItem([a["filename"], common.human_size(a["size"]), a["desc"]])
            it.setData(0, Qt.ItemDataRole.UserRole, a["name"])
            self.list.addTopLevelItem(it)

    def add(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Attach files")
        if paths:
            self.main.add_attachments(paths)

    def save(self):
        it = self.list.currentItem()
        if not it:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save attachment", it.text(0))
        if path:
            docinfo.save_attachment(self.main.doc, it.data(0, Qt.ItemDataRole.UserRole), path)

    def remove(self):
        it = self.list.currentItem()
        if it:
            self.main.remove_attachment(it.data(0, Qt.ItemDataRole.UserRole))


# ---------------------------------------------------------------- signatures
class SignaturesPanel(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        v = QVBoxLayout(self)
        v.setContentsMargins(6, 6, 6, 6)
        self.list = QTreeWidget()
        self.list.setHeaderLabels(["Signature", "Status"])
        self.list.setRootIsDecorated(False)
        self.list.currentItemChanged.connect(self._show)
        self.list.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        v.addWidget(self.list, 1)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        v.addWidget(self.details, 1)
        self.online = QCheckBox("Check revocation online")
        v.addWidget(self.online)
        v.addLayout(_bar(_btn("Verify", self.verify), _btn("Trusted certificates…", self.trust)))
        self.results = []

    def clear(self):
        self.list.clear()
        self.details.clear()

    def verify(self):
        self.main.verify_signatures(self.online.isChecked())

    def show_results(self, results):
        self.results = results
        self.list.clear()
        for r in results:
            mark = "✔" if (r.intact and r.valid and r.trusted) else ("!" if r.intact and r.valid else "✖")
            it = QTreeWidgetItem([f"{mark} {r.field}", r.summary])
            it.setToolTip(1, r.summary)
            self.list.addTopLevelItem(it)
        if not results:
            self.details.setPlainText("This document has no digital signatures.")
        else:
            self.list.setCurrentItem(self.list.topLevelItem(0))

    def _show(self, cur, _prev):
        if not cur:
            return
        r = self.results[self.list.indexOfTopLevelItem(cur)]
        self.details.setPlainText(
            f"Signed by: {r.signer}\nSigned at: {r.signed_at}\nIntact: {r.intact}\nCryptographically valid: {r.valid}\n"
            f"Trusted: {r.trusted}\nTime-stamped: {r.timestamped}\nCoverage: {r.coverage}\n"
            f"Changes since signing: {r.modification}\n\n{r.summary}\n\n{r.details}")

    def trust(self):
        certs = common.setting("trusted_certs", [], list) or []
        msg = "\n".join(certs) or "No trusted certificates yet."
        box = QMessageBox(QMessageBox.Icon.NoIcon, "Trusted certificates",
                          "Signatures made with these certificates (or certificates they issued) are shown as trusted.\n\n" + msg,
                          parent=self)
        add = box.addButton("Add certificate…", QMessageBox.ButtonRole.ActionRole)
        clear = box.addButton("Clear list", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(QMessageBox.StandardButton.Close)
        box.exec()
        if box.clickedButton() is add:
            paths, _ = QFileDialog.getOpenFileNames(self, "Add trusted certificates", "",
                                                    "Certificates (*.cer *.crt *.pem *.der)")
            common.set_setting("trusted_certs", sorted(set(certs + paths)))
        elif box.clickedButton() is clear:
            common.set_setting("trusted_certs", [])
