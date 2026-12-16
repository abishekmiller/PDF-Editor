"""Continuous page viewer with editing tools.

Scene units are PDF points of the page *as displayed* (rotation applied). Pages are stacked
vertically and centred on x = 0. Positions are converted to PyMuPDF's unrotated page space with
page.derotation_matrix before calling the core modules.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import pymupdf as fitz
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (QBrush, QColor, QCursor, QGuiApplication, QImage, QKeySequence, QPainter, QPainterPath,
                           QPen, QPixmap)
from PySide6.QtWidgets import (QFrame, QGraphicsItem, QGraphicsPathItem, QGraphicsPixmapItem, QGraphicsRectItem,
                               QGraphicsScene, QGraphicsView, QMenu)

from ..core import annotate

GAP = 18.0
TOOLS_RECT = {"highlight", "underline", "strikeout", "rect", "ellipse", "redact", "textbox", "stamp", "image",
              "signature", "link", "field", "digisign", "deltext"}
TOOLS_LINE = {"line", "arrow"}
TOOLS_CLICK = {"note", "typewriter", "edittext"}
CURSORS = {"hand": Qt.CursorShape.OpenHandCursor, "select": Qt.CursorShape.ArrowCursor,
           "edittext": Qt.CursorShape.IBeamCursor, "typewriter": Qt.CursorShape.IBeamCursor}


@dataclass
class Slot:
    rect: QRectF                     # scene rect of the page
    bg: QGraphicsRectItem
    pix: QGraphicsPixmapItem
    zoom: float = 0.0                # zoom the pixmap was rendered at (0 = none)
    extra: list = field(default_factory=list)


class PageView(QGraphicsView):
    pageChanged = Signal(int)
    zoomChanged = Signal(float)
    selectionChanged = Signal(object)    # (page, xref) or None
    textSelectionChanged = Signal(str)
    # Requests to the main window, which owns undo and dialogs:
    rectAction = Signal(str, int, object)          # tool, page, fitz.Rect (unrotated)
    lineAction = Signal(str, int, object, object)  # tool, page, p1, p2
    pointAction = Signal(str, int, object)         # tool, page, fitz.Point
    inkAction = Signal(int, object)                # page, list of points
    moveAnnot = Signal(int, int, float, float)     # page, xref, dx, dy (unrotated)
    resizeAnnot = Signal(int, int, object)         # page, xref, rect
    annotDoubleClicked = Signal(int, int)
    contextRequested = Signal(object, object)      # QPoint (global), dict context

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setScene(QGraphicsScene(self))
        self.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.MinimalViewportUpdate)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.NoAnchor)
        self.setBackgroundBrush(QColor("#5b5753"))
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.doc: fitz.Document | None = None
        self.slots: list[Slot] = []
        self.zoom = 1.0
        self.tool = "select"
        self.current = 0
        self.selected: tuple[int, int] | None = None
        self.text_sel: tuple[int, fitz.Rect] | None = None
        self.search_hits: list[tuple[int, fitz.Quad]] = []
        self.hit_index = -1
        self._overlay: list[QGraphicsItem] = []
        self._sel_items: list[QGraphicsItem] = []
        self._hit_items: list[QGraphicsItem] = []
        self._drag = None
        self._pan = None
        self.draw_color = QColor("#c8371e")
        self.draw_width = 2.0
        self._timer = QTimer(self, singleShot=True, interval=25, timeout=self._render_visible)
        self.verticalScrollBar().valueChanged.connect(self._scrolled)
        self.horizontalScrollBar().valueChanged.connect(lambda _: self._timer.start())

    # ---------- document ----------
    def set_document(self, doc: fitz.Document | None, keep_position: bool = False) -> None:
        pos = self.verticalScrollBar().value() if keep_position else 0
        self.doc = doc
        self.selected = None
        self.text_sel = None
        self.rebuild()
        if keep_position:
            self.verticalScrollBar().setValue(pos)
        else:
            self.go_to(0)

    def rebuild(self) -> None:
        sc = self.scene()
        sc.clear()
        self.slots = []
        self._overlay, self._sel_items, self._hit_items = [], [], []
        if not self.doc:
            return
        y = GAP
        maxw = 0.0
        for page in self.doc:
            r = page.rect
            rect = QRectF(-r.width / 2, y, r.width, r.height)
            shadow = sc.addRect(rect.translated(2, 3), QPen(Qt.PenStyle.NoPen), QBrush(QColor(0, 0, 0, 70)))
            shadow.setZValue(-2)
            bg = sc.addRect(rect, QPen(Qt.PenStyle.NoPen), QBrush(Qt.GlobalColor.white))
            bg.setZValue(-1)
            pix = QGraphicsPixmapItem()
            pix.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
            pix.setPos(rect.topLeft())
            sc.addItem(pix)
            self.slots.append(Slot(rect, bg, pix, extra=[shadow]))
            y += r.height + GAP
            maxw = max(maxw, r.width)
        sc.setSceneRect(QRectF(-maxw / 2 - GAP, 0, maxw + GAP * 2, y))
        self._draw_selection()
        self._draw_hits()
        self._timer.start()

    def refresh_pages(self, pages: list[int] | None = None, layout_changed: bool = False) -> None:
        """Re-render pages after an edit. Rebuild the layout if sizes or page count changed."""
        if not self.doc:
            return
        if layout_changed or len(self.slots) != self.doc.page_count or any(
                abs(self.slots[i].rect.width() - self.doc[i].rect.width) > 0.5 or
                abs(self.slots[i].rect.height() - self.doc[i].rect.height) > 0.5 for i in range(len(self.slots))):
            pos = self.verticalScrollBar().value()
            self.rebuild()
            self.verticalScrollBar().setValue(pos)
            return
        for i in pages if pages is not None else range(len(self.slots)):
            if 0 <= i < len(self.slots):
                self.slots[i].zoom = 0
        self._draw_selection()
        self._draw_hits()
        self._render_visible()

    # ---------- rendering ----------
    def _visible_scene_rect(self) -> QRectF:
        return self.mapToScene(self.viewport().rect()).boundingRect()

    def _render_visible(self) -> None:
        if not self.doc:
            return
        vis = self._visible_scene_rect()
        margin = vis.height()
        near = vis.adjusted(0, -margin, 0, margin)
        far = vis.adjusted(0, -margin * 4, 0, margin * 4)
        dpr = self.devicePixelRatioF()
        for i, s in enumerate(self.slots):
            if s.rect.intersects(near):
                if abs(s.zoom - self.zoom) > 1e-6:
                    self._render(i, dpr)
            elif s.zoom and not s.rect.intersects(far):
                s.pix.setPixmap(QPixmap())
                s.zoom = 0

    def _render(self, i: int, dpr: float) -> None:
        s = self.slots[i]
        page = self.doc[i]
        scale = self.zoom * dpr
        area = page.rect.width * page.rect.height * scale * scale
        if area > 60e6:                    # cap memory for huge pages / zoom
            scale *= (60e6 / area) ** 0.5
        try:
            pm = page.get_pixmap(matrix=fitz.Matrix(scale, scale), annots=True, alpha=False)
        except Exception:
            return
        img = QImage(pm.samples, pm.width, pm.height, pm.stride, QImage.Format.Format_RGB888).copy()
        s.pix.setPixmap(QPixmap.fromImage(img))
        s.pix.setScale(1 / scale)
        s.zoom = self.zoom

    def _scrolled(self, _=None) -> None:
        self._timer.start()
        p = self.page_at_view_center()
        if p != self.current and p >= 0:
            self.current = p
            self.pageChanged.emit(p)

    def page_at_view_center(self) -> int:
        if not self.slots:
            return -1
        vis = self._visible_scene_rect()
        y = vis.top() + vis.height() * 0.35
        for i, s in enumerate(self.slots):
            if s.rect.bottom() + GAP >= y:
                return i
        return len(self.slots) - 1

    # ---------- navigation / zoom ----------
    def go_to(self, i: int, y_in_page: float | None = None) -> None:
        if not self.slots:
            return
        i = max(0, min(i, len(self.slots) - 1))
        r = self.slots[i].rect
        top = r.top() - GAP / 2 if y_in_page is None else r.top() + y_in_page - 80 / self.zoom
        self.verticalScrollBar().setValue(int(self.mapFromScene(QPointF(0, top)).y() + self.verticalScrollBar().value()))
        self.current = i
        self.pageChanged.emit(i)
        self._timer.start()

    def set_zoom(self, z: float, anchor: QPointF | None = None) -> None:
        z = max(0.1, min(8.0, z))
        if not self.slots:
            self.zoom = z
            return
        anchor_v = anchor if anchor is not None else QPointF(self.viewport().width() / 2, self.viewport().height() / 2)
        scene_pt = self.mapToScene(anchor_v.toPoint())
        self.zoom = z
        self.resetTransform()
        self.scale(z, z)
        new_v = self.mapFromScene(scene_pt)
        d = new_v - anchor_v.toPoint()
        self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() + d.x())
        self.verticalScrollBar().setValue(self.verticalScrollBar().value() + d.y())
        self._draw_selection()
        self.zoomChanged.emit(z)
        self._timer.start()

    def fit_width(self) -> None:
        if not self.slots:
            return
        w = max(s.rect.width() for s in self.slots)
        cur = self.current
        self.set_zoom((self.viewport().width() - 6) / (w + 2 * GAP))
        self.go_to(cur)
        self.center_x()

    def fit_page(self) -> None:
        if not self.slots:
            return
        s = self.slots[self.current]
        z = min((self.viewport().width() - 40) / s.rect.width(), (self.viewport().height() - 30) / s.rect.height())
        self.set_zoom(z)
        self.go_to(self.current)
        self.center_x()

    def center_x(self) -> None:
        hb = self.horizontalScrollBar()
        hb.setValue((hb.minimum() + hb.maximum()) // 2)

    def wheelEvent(self, e):
        if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            f = 1.0015 ** e.angleDelta().y()
            self.set_zoom(self.zoom * f, e.position())
            e.accept()
            return
        super().wheelEvent(e)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._timer.start()

    # ---------- coordinates ----------
    def page_at(self, scene_pt: QPointF, strict=True) -> int:
        for i, s in enumerate(self.slots):
            r = s.rect if strict else s.rect.adjusted(-GAP, -GAP / 2, GAP, GAP / 2)
            if r.contains(scene_pt):
                return i
        return -1

    def to_page(self, i: int, scene_pt: QPointF) -> fitz.Point:
        """Scene point -> unrotated page point."""
        r = self.slots[i].rect
        disp = fitz.Point(scene_pt.x() - r.left(), scene_pt.y() - r.top())
        return disp * self.doc[i].derotation_matrix

    def to_scene_rect(self, i: int, rect) -> QRectF:
        r = fitz.Rect(rect) * self.doc[i].rotation_matrix
        r.normalize()
        o = self.slots[i].rect.topLeft()
        return QRectF(o.x() + r.x0, o.y() + r.y0, r.width, r.height)

    def to_scene_point(self, i: int, pt) -> QPointF:
        p = fitz.Point(pt) * self.doc[i].rotation_matrix
        o = self.slots[i].rect.topLeft()
        return QPointF(o.x() + p.x, o.y() + p.y)

    def scene_rect_to_page(self, i: int, a: QPointF, b: QPointF) -> fitz.Rect:
        r = fitz.Rect(self.to_page(i, a), self.to_page(i, b))
        r.normalize()
        return r

    # ---------- tools ----------
    def set_tool(self, tool: str) -> None:
        self.tool = tool
        self._clear_overlay()
        if tool not in ("select",):
            self.clear_selection()
        self.viewport().setCursor(CURSORS.get(tool, Qt.CursorShape.CrossCursor))

    def _pen(self, dashed=False) -> QPen:
        p = QPen(self.draw_color, max(1.0, self.draw_width))
        p.setCosmetic(False)
        if dashed:
            p = QPen(QColor("#c8371e"), 1.2)
            p.setCosmetic(True)
            p.setStyle(Qt.PenStyle.DashLine)
        return p

    def _clear_overlay(self) -> None:
        for it in self._overlay:
            if it.scene():
                self.scene().removeItem(it)
        self._overlay = []

    def mousePressEvent(self, e):
        self.setFocus()
        if e.button() == Qt.MouseButton.MiddleButton or (e.button() == Qt.MouseButton.LeftButton and self.tool == "hand"):
            self._pan = e.position()
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            return
        if e.button() != Qt.MouseButton.LeftButton or not self.doc:
            return super().mousePressEvent(e)
        sp = self.mapToScene(e.position().toPoint())
        i = self.page_at(sp)
        if i < 0:
            if self.tool == "select":
                self.clear_selection()
                self.clear_text_selection()
            return
        page = self.doc[i]
        pt = self.to_page(i, sp)
        t = self.tool
        if t == "select":
            hit = annotate.hit_test(page, pt)
            if hit is not None:
                self.clear_text_selection()
                self.select_annot(i, hit.xref)
                srect = self.to_scene_rect(i, hit.rect)
                handle = QRectF(srect.right() - 8 / self.zoom, srect.bottom() - 8 / self.zoom, 16 / self.zoom, 16 / self.zoom)
                mode = "resize" if handle.contains(sp) and hit.type[0] in (
                    fitz.PDF_ANNOT_SQUARE, fitz.PDF_ANNOT_CIRCLE, fitz.PDF_ANNOT_FREE_TEXT,
                    fitz.PDF_ANNOT_STAMP, fitz.PDF_ANNOT_REDACT) else "move"
                ghost = self.scene().addRect(srect, self._pen(dashed=True))
                ghost.setZValue(10)
                self._overlay.append(ghost)
                self._drag = {"mode": mode, "page": i, "start": sp, "rect0": srect, "ghost": ghost, "xref": hit.xref,
                              "annot_rect": fitz.Rect(hit.rect)}
                return
            self.clear_selection()
            self.clear_text_selection()
            band = self.scene().addRect(QRectF(sp, sp), QPen(QColor(40, 110, 220), 0), QBrush(QColor(40, 110, 220, 40)))
            band.setZValue(10)
            self._overlay.append(band)
            self._drag = {"mode": "textsel", "page": i, "start": sp, "item": band}
            return
        if t in TOOLS_RECT:
            fill = QColor(self.draw_color)
            fill.setAlpha(60 if t in ("highlight", "redact") else 0)
            if t == "redact":
                fill = QColor(0, 0, 0, 120)
            item = self.scene().addRect(QRectF(sp, sp), self._pen(dashed=t not in ("rect",)), QBrush(fill))
            item.setZValue(10)
            self._overlay.append(item)
            self._drag = {"mode": "rect", "page": i, "start": sp, "item": item}
        elif t in TOOLS_LINE:
            path = QGraphicsPathItem()
            path.setPen(self._pen())
            path.setZValue(10)
            self.scene().addItem(path)
            self._overlay.append(path)
            self._drag = {"mode": "line", "page": i, "start": sp, "item": path}
        elif t == "ink":
            path = QGraphicsPathItem()
            pen = self._pen()
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            path.setPen(pen)
            path.setZValue(10)
            pp = QPainterPath(sp)
            path.setPath(pp)
            self.scene().addItem(path)
            self._overlay.append(path)
            self._drag = {"mode": "ink", "page": i, "pts": [sp], "item": path, "pp": pp}
        elif t in TOOLS_CLICK:
            self.pointAction.emit(t, i, pt)

    def mouseMoveEvent(self, e):
        if self._pan is not None:
            d = e.position() - self._pan
            self._pan = e.position()
            self.horizontalScrollBar().setValue(int(self.horizontalScrollBar().value() - d.x()))
            self.verticalScrollBar().setValue(int(self.verticalScrollBar().value() - d.y()))
            return
        if not self._drag:
            if self.tool == "select" and self.doc:
                sp = self.mapToScene(e.position().toPoint())
                i = self.page_at(sp)
                over = i >= 0 and annotate.hit_test(self.doc[i], self.to_page(i, sp)) is not None
                self.viewport().setCursor(Qt.CursorShape.SizeAllCursor if over else Qt.CursorShape.IBeamCursor
                                          if i >= 0 else Qt.CursorShape.ArrowCursor)
            return super().mouseMoveEvent(e)
        sp = self.mapToScene(e.position().toPoint())
        d = self._drag
        page_rect = self.slots[d["page"]].rect
        sp = QPointF(min(max(sp.x(), page_rect.left()), page_rect.right()),
                     min(max(sp.y(), page_rect.top()), page_rect.bottom()))
        if d["mode"] in ("rect", "textsel"):
            d["item"].setRect(QRectF(d["start"], sp).normalized())
        elif d["mode"] == "line":
            pp = QPainterPath(d["start"])
            pp.lineTo(sp)
            if self.tool == "arrow":
                import math
                a = math.atan2(sp.y() - d["start"].y(), sp.x() - d["start"].x())
                L = 6 + self.draw_width * 3
                for s in (-0.45, 0.45):
                    pp.moveTo(sp)
                    pp.lineTo(sp.x() - L * math.cos(a + s), sp.y() - L * math.sin(a + s))
            d["item"].setPath(pp)
            d["end"] = sp
        elif d["mode"] == "ink":
            d["pts"].append(sp)
            d["pp"].lineTo(sp)
            d["item"].setPath(d["pp"])
        elif d["mode"] == "move":
            delta = sp - d["start"]
            d["ghost"].setRect(d["rect0"].translated(delta))
            d["delta"] = delta
        elif d["mode"] == "resize":
            r = QRectF(d["rect0"].topLeft(), sp).normalized()
            d["ghost"].setRect(r)
            d["newrect"] = r

    def mouseReleaseEvent(self, e):
        if self._pan is not None:
            self._pan = None
            self.viewport().setCursor(CURSORS.get(self.tool, Qt.CursorShape.CrossCursor))
            return
        d = self._drag
        self._drag = None
        if not d:
            return super().mouseReleaseEvent(e)
        i = d["page"]
        sp = self.mapToScene(e.position().toPoint())
        try:
            if d["mode"] == "rect":
                r = d["item"].rect()
                if r.width() * self.zoom < 4 and r.height() * self.zoom < 4:
                    if self.tool in ("textbox", "stamp", "image", "signature", "field", "digisign"):
                        w, h = {"textbox": (180, 40), "stamp": (160, 50), "image": (160, 120), "signature": (170, 60),
                                "field": (180, 22), "digisign": (200, 60)}[self.tool]
                        r = QRectF(d["start"].x(), d["start"].y(), w, h)
                    else:
                        return
                rect = self.scene_rect_to_page(i, r.topLeft(), r.bottomRight())
                self.rectAction.emit(self.tool, i, rect)
            elif d["mode"] == "line" and "end" in d:
                self.lineAction.emit(self.tool, i, self.to_page(i, d["start"]), self.to_page(i, d["end"]))
            elif d["mode"] == "ink" and len(d["pts"]) > 2:
                self.inkAction.emit(i, [tuple(self.to_page(i, p)) for p in d["pts"]])
            elif d["mode"] == "move" and "delta" in d:
                a = self.to_page(i, d["start"])
                b = self.to_page(i, d["start"] + d["delta"])
                if abs(b.x - a.x) + abs(b.y - a.y) > 0.5:
                    self.moveAnnot.emit(i, d["xref"], b.x - a.x, b.y - a.y)
            elif d["mode"] == "resize" and "newrect" in d:
                r = d["newrect"]
                self.resizeAnnot.emit(i, d["xref"], self.scene_rect_to_page(i, r.topLeft(), r.bottomRight()))
            elif d["mode"] == "textsel":
                r = d["item"].rect()
                if r.width() * self.zoom > 3 or r.height() * self.zoom > 3:
                    self.set_text_selection(i, self.scene_rect_to_page(i, r.topLeft(), r.bottomRight()))
        finally:
            self._clear_overlay()

    def mouseDoubleClickEvent(self, e):
        if not self.doc or self.tool != "select":
            return super().mouseDoubleClickEvent(e)
        sp = self.mapToScene(e.position().toPoint())
        i = self.page_at(sp)
        if i < 0:
            return
        page = self.doc[i]
        hit = annotate.hit_test(page, self.to_page(i, sp))
        if hit is not None:
            self.annotDoubleClicked.emit(i, hit.xref)
        else:
            # Double-click a word selects it
            pt = self.to_page(i, sp)
            for w in self.doc[i].get_text("words"):
                if fitz.Rect(w[:4]).contains(pt):
                    self.set_text_selection(i, fitz.Rect(w[:4]))
                    break

    def contextMenuEvent(self, e):
        if not self.doc:
            return
        sp = self.mapToScene(e.pos())
        i = self.page_at(sp)
        ctx = {"page": i, "point": self.to_page(i, sp) if i >= 0 else None, "annot": None,
               "text": self.text_sel is not None}
        if i >= 0:
            page = self.doc[i]
            hit = annotate.hit_test(page, ctx["point"])
            if hit is not None:
                self.select_annot(i, hit.xref)
                ctx["annot"] = hit.xref
        self.contextRequested.emit(e.globalPos(), ctx)

    def keyPressEvent(self, e):
        if e.matches(QKeySequence.StandardKey.Copy) and self.text_sel:
            QGuiApplication.clipboard().setText(self.selected_text())
            return
        if e.key() == Qt.Key.Key_Escape:
            self.clear_selection()
            self.clear_text_selection()
            return
        if e.key() in (Qt.Key.Key_PageDown,):
            self.go_to(self.current + 1)
            return
        if e.key() in (Qt.Key.Key_PageUp,):
            self.go_to(self.current - 1)
            return
        super().keyPressEvent(e)

    # ---------- selection ----------
    def select_annot(self, i: int, xref: int) -> None:
        self.selected = (i, xref)
        self._draw_selection()
        self.selectionChanged.emit(self.selected)

    def clear_selection(self) -> None:
        if self.selected:
            self.selected = None
            self._draw_selection()
            self.selectionChanged.emit(None)

    def _draw_selection(self) -> None:
        for it in self._sel_items:
            if it.scene():
                self.scene().removeItem(it)
        self._sel_items = []
        if not self.doc:
            return
        if self.selected:
            i, xref = self.selected
            if i < self.doc.page_count:
                page = self.doc[i]
                a = annotate.get_annot(page, xref)
                if a is None:
                    self.selected = None
                else:
                    r = self.to_scene_rect(i, a.rect).adjusted(-2, -2, 2, 2)
                    pen = QPen(QColor("#c8371e"), 1.5)
                    pen.setCosmetic(True)
                    pen.setStyle(Qt.PenStyle.DashLine)
                    it = self.scene().addRect(r, pen)
                    it.setZValue(9)
                    hs = 8 / self.zoom
                    hpen = QPen(QColor("#c8371e"), 1.2)
                    hpen.setCosmetic(True)
                    h = self.scene().addRect(QRectF(r.right() - hs / 2, r.bottom() - hs / 2, hs, hs), hpen,
                                             QBrush(Qt.GlobalColor.white))
                    h.setZValue(9)
                    self._sel_items += [it, h]
        if self.text_sel:
            i, rect = self.text_sel
            if i < self.doc.page_count:
                for lr in annotate.line_rects(annotate.words_in_rect(self.doc[i], rect)):
                    it = self.scene().addRect(self.to_scene_rect(i, lr), QPen(Qt.PenStyle.NoPen),
                                              QBrush(QColor(40, 110, 220, 70)))
                    it.setZValue(8)
                    self._sel_items.append(it)

    def set_text_selection(self, i: int, rect: fitz.Rect) -> None:
        self.text_sel = (i, rect)
        self._draw_selection()
        self.textSelectionChanged.emit(self.selected_text())

    def clear_text_selection(self) -> None:
        if self.text_sel:
            self.text_sel = None
            self._draw_selection()
            self.textSelectionChanged.emit("")

    def selected_text(self) -> str:
        if not self.text_sel or not self.doc:
            return ""
        i, rect = self.text_sel
        return annotate.selected_text(self.doc[i], rect)

    # ---------- search hits ----------
    def set_search_hits(self, hits: list[tuple[int, fitz.Quad]], current: int = -1) -> None:
        self.search_hits = hits
        self.hit_index = current
        self._draw_hits()
        if 0 <= current < len(hits):
            i, q = hits[current]
            r = self.to_scene_rect(i, q.rect)
            self.go_to(i, r.top() - self.slots[i].rect.top())

    def _draw_hits(self) -> None:
        for it in self._hit_items:
            if it.scene():
                self.scene().removeItem(it)
        self._hit_items = []
        if not self.doc:
            return
        for k, (i, q) in enumerate(self.search_hits):
            if i >= self.doc.page_count:
                continue
            cur = k == self.hit_index
            it = self.scene().addRect(self.to_scene_rect(i, q.rect),
                                      QPen(QColor("#c8371e"), 0) if cur else QPen(Qt.PenStyle.NoPen),
                                      QBrush(QColor(255, 140, 0, 110) if cur else QColor(255, 220, 0, 90)))
            it.setZValue(7)
            self._hit_items.append(it)
