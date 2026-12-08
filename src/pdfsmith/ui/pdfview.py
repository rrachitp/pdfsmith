"""PDF page viewer with rectangle overlays (drawn by dragging, or placed by clicking), in PDF coordinates."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QGraphicsPixmapItem, QGraphicsRectItem, QGraphicsScene, QGraphicsView, QHBoxLayout, QVBoxLayout, QWidget,
)

from ..core.document import PDFIUM, open_pdfium
from .kit.theme import ThemeManager
from .kit.widgets import button, label


def pil_to_qimage(img) -> QImage:
    img = img.convert("RGB")
    data = img.tobytes("raw", "RGB")
    q = QImage(data, img.width, img.height, img.width * 3, QImage.Format_RGB888)
    return q.copy()


def pil_rgba_to_qimage(img) -> QImage:
    img = img.convert("RGBA")
    q = QImage(img.tobytes("raw", "RGBA"), img.width, img.height, img.width * 4, QImage.Format_RGBA8888)
    return q.copy()


class _View(QGraphicsView):
    pressed = Signal(QPointF)
    dragged = Signal(QPointF)
    released = Signal(QPointF)
    resized = Signal()

    def __init__(self, scene):
        super().__init__(scene)
        self.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        self.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        self.setFrameShape(QGraphicsView.NoFrame)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.pressed.emit(self.mapToScene(e.position().toPoint()))
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if e.buttons() & Qt.LeftButton:
            self.dragged.emit(self.mapToScene(e.position().toPoint()))
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.released.emit(self.mapToScene(e.position().toPoint()))
        super().mouseReleaseEvent(e)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.resized.emit()


class PdfView(QWidget):
    """``mode``: "view" | "draw" (drag a rectangle) | "place" (click to drop a ``place_size`` box)."""

    rect_drawn = Signal(int, tuple)       # page, (x0, y0, x1, y1) in PDF points
    page_changed = Signal(int)

    def __init__(self):
        super().__init__()
        self.path: Path | None = None
        self.password = ""
        self.doc = None
        self.page = 0
        self.n = 0
        self.scale = 1.0
        self.page_size = (595.0, 842.0)
        self.mode = "view"
        self.place_size = (180.0, 60.0)
        self.overlays: dict[int, list[tuple[tuple, str]]] = {}   # page -> [(rect, colour role)]
        self._start = None
        self._rubber = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        bar = QHBoxLayout()
        self.prev = button("‹  Previous", "text", tooltip="Previous page")
        self.prev.clicked.connect(lambda: self.show_page(self.page - 1))
        self.next = button("Next  ›", "text", tooltip="Next page")
        self.next.clicked.connect(lambda: self.show_page(self.page + 1))
        self.lbl = label("No file", "caption")
        bar.addWidget(self.prev)
        bar.addWidget(self.lbl)
        bar.addWidget(self.next)
        bar.addStretch(1)
        self.hint = label("", "caption")
        bar.addWidget(self.hint)
        lay.addLayout(bar)
        self.scene = QGraphicsScene(self)
        self.view = _View(self.scene)
        self.view.pressed.connect(self._press)
        self.view.dragged.connect(self._drag)
        self.view.released.connect(self._release)
        self.view.resized.connect(self._render)
        lay.addWidget(self.view, 1)
        ThemeManager.instance().changed.connect(lambda *_: self._render())

    # ---------------------------------------------------------- loading
    def load(self, path: Path | str | None, password: str = "") -> None:
        if self.doc is not None:
            with PDFIUM:
                self.doc.close()
            self.doc = None
        self.path = Path(path) if path else None
        self.password = password
        self.overlays = {}
        if self.path:
            self.doc = open_pdfium(self.path, password)
            with PDFIUM:
                try:
                    self.doc.init_forms()  # so filled form fields are drawn
                except Exception:
                    pass
                self.n = len(self.doc)
        else:
            self.n = 0
        self.show_page(0)

    def show_page(self, i: int) -> None:
        if not self.n:
            self.scene.clear()
            self.lbl.setText("No file")
            return
        self.page = max(0, min(self.n - 1, i))
        self._render()
        self.page_changed.emit(self.page)

    def set_mode(self, mode: str, hint: str = "") -> None:
        self.mode = mode
        self.hint.setText(hint)
        self.view.setCursor(Qt.CrossCursor if mode in ("draw", "place") else Qt.ArrowCursor)

    def set_overlays(self, overlays: dict[int, list[tuple[tuple, str]]]) -> None:
        self.overlays = overlays
        self._render()

    # ---------------------------------------------------------- rendering
    def _render(self):
        if self.doc is None or not self.n:
            return
        s = ThemeManager.instance().scheme
        with PDFIUM:
            page = self.doc[self.page]
            w_pt, h_pt = page.get_size()
            self.page_size = (w_pt, h_pt)
            avail = max(200, self.view.viewport().width() - 24)
            self.scale = min(avail / w_pt, 2.5)
            img = page.render(scale=self.scale * self.devicePixelRatioF(), may_draw_forms=True).to_pil()
            page.close()
        pm = QPixmap.fromImage(pil_to_qimage(img))
        pm.setDevicePixelRatio(self.devicePixelRatioF())
        self.scene.clear()
        self._rubber = None
        shadow = QGraphicsRectItem(QRectF(4, 4, w_pt * self.scale, h_pt * self.scale))
        shadow.setBrush(QColor(0, 0, 0, 40))
        shadow.setPen(Qt.NoPen)
        self.scene.addItem(shadow)
        self.scene.addItem(QGraphicsPixmapItem(pm))
        for rect, role in self.overlays.get(self.page, []):
            if not isinstance(role, str):  # a PIL image (signature preview), fitted into the rectangle
                r = self._to_scene(rect)
                pm = QPixmap.fromImage(pil_rgba_to_qimage(role))
                pm = pm.scaled(int(r.width()), int(r.height()), Qt.KeepAspectRatio, Qt.SmoothTransformation)
                it = QGraphicsPixmapItem(pm)
                it.setPos(r.left() + (r.width() - pm.width()) / 2, r.top() + (r.height() - pm.height()) / 2)
                self.scene.addItem(it)
                frame = QGraphicsRectItem(r)
                frame.setPen(QPen(QColor(s.primary), 1, Qt.DashLine))
                self.scene.addItem(frame)
                continue
            item = QGraphicsRectItem(self._to_scene(rect))
            col = QColor(getattr(s, role, role) if not role.startswith("#") else role)
            fill = QColor(col)
            fill.setAlphaF(0.85 if role == "black" or role == "#000000" else 0.28)
            item.setBrush(QBrush(fill))
            item.setPen(QPen(col, 1.5))
            self.scene.addItem(item)
        self.scene.setSceneRect(QRectF(0, 0, w_pt * self.scale + 8, h_pt * self.scale + 8))
        self.lbl.setText(f"Page {self.page + 1} of {self.n}")
        self.prev.setEnabled(self.page > 0)
        self.next.setEnabled(self.page < self.n - 1)

    def _to_scene(self, r) -> QRectF:
        x0, y0, x1, y1 = r
        h = self.page_size[1]
        return QRectF(x0 * self.scale, (h - y1) * self.scale, (x1 - x0) * self.scale, (y1 - y0) * self.scale)

    def _to_pdf(self, a: QPointF, b: QPointF) -> tuple:
        h = self.page_size[1]
        xs = sorted((a.x() / self.scale, b.x() / self.scale))
        ys = sorted((h - a.y() / self.scale, h - b.y() / self.scale))
        w, hh = self.page_size
        return (max(0.0, xs[0]), max(0.0, ys[0]), min(w, xs[1]), min(hh, ys[1]))

    # ---------------------------------------------------------- mouse
    def _press(self, p: QPointF):
        if self.doc is None:
            return
        if self.mode == "place":
            w, h = self.place_size
            cx, cy = p.x() / self.scale, self.page_size[1] - p.y() / self.scale
            self.rect_drawn.emit(self.page, (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2))
        elif self.mode == "draw":
            self._start = p
            s = ThemeManager.instance().scheme
            self._rubber = QGraphicsRectItem(QRectF(p, p))
            self._rubber.setPen(QPen(QColor(s.error), 1.5, Qt.DashLine))
            self.scene.addItem(self._rubber)

    def _drag(self, p: QPointF):
        if self.mode == "draw" and self._start is not None and self._rubber is not None:
            self._rubber.setRect(QRectF(self._start, p).normalized())

    def _release(self, p: QPointF):
        if self.mode == "draw" and self._start is not None:
            r = self._to_pdf(self._start, p)
            self._start = None
            if r[2] - r[0] > 3 and r[3] - r[1] > 3:
                self.rect_drawn.emit(self.page, r)
            else:
                self._render()
