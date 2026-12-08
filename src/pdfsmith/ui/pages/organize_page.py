"""Organize: combine PDFs and images, reorder by drag and drop, rotate, delete, split and export pages."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QPixmap, QTransform
from PySide6.QtWidgets import (
    QAbstractItemView, QFileDialog, QHBoxLayout, QInputDialog, QListView, QListWidget, QListWidgetItem, QWidget,
)

from ...core import organize
from ...core.document import PDFIUM, PasswordRequired, open_pdfium
from ..kit.widgets import DropZone, EmptyState, PageHeader, button, label, page_layout
from ..pdfview import pil_to_qimage
from .base import ask_password

IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff")


class OrganizePage(QWidget):
    def __init__(self, engine, shell):
        super().__init__()
        self.engine, self.shell = engine, shell
        self._tmp_images: list[Path] = []
        lay = page_layout(self)
        hdr = PageHeader("Organize", "Merge files, drag pages into order, rotate, delete or pull pages out. "
                                     "Images become PDF pages.")
        ab = hdr.add_action(button("Add files…", "outlined", icon="add"))
        ab.clicked.connect(self.browse)
        self.save_btn = hdr.add_action(button("Save PDF", "filled", icon="save"))
        self.save_btn.clicked.connect(self.save)
        lay.addWidget(hdr)
        tools = [("rotate", "Rotate left", lambda: self.rotate(-90)), ("rotate", "Rotate right", lambda: self.rotate(90)),
                 ("delete", "Delete", self.delete), ("scissors", "Extract selected", self.extract),
                 ("grid", "Split…", self.split), ("download", "Export images…", self.export_images),
                 ("close", "Clear", self.clear)]
        row = QHBoxLayout()
        self.tool_btns = []
        for icon, text, fn in tools:
            b = button(text, "text", icon=icon)
            b.clicked.connect(fn)
            row.addWidget(b)
            self.tool_btns.append(b)
        row.addStretch(1)
        self.count = label("", "caption")
        row.addWidget(self.count)
        lay.addLayout(row)
        self.empty = EmptyState("merge", "Start by adding files", "PDFs and images (PNG, JPG, WEBP…) in any mix. "
                                                                  "Then drag pages to reorder them.")
        lay.addWidget(self.empty)
        self.drop = DropZone("Drop PDFs or images", "they are added at the end", (".pdf",) + IMAGE_EXTS)
        self.drop.files_dropped.connect(self.add_files)
        lay.addWidget(self.drop)
        self.grid = QListWidget()
        self.grid.setViewMode(QListView.IconMode)
        self.grid.setIconSize(QSize(150, 200))
        self.grid.setGridSize(QSize(176, 246))
        self.grid.setResizeMode(QListView.Adjust)
        self.grid.setMovement(QListView.Snap)
        self.grid.setDragDropMode(QAbstractItemView.InternalMove)
        self.grid.setDefaultDropAction(Qt.MoveAction)
        self.grid.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.grid.setSpacing(8)
        self.grid.setWordWrap(True)
        lay.addWidget(self.grid, 1)
        self.grid.model().rowsMoved.connect(self._renumber)
        self.grid.model().rowsInserted.connect(self._renumber)
        self._refresh_state()

    # ---------------------------------------------------------- adding pages
    def browse(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Add files", "",
                                                "PDF and images (*.pdf " + " ".join(f"*{e}" for e in IMAGE_EXTS) + ")")
        if files:
            self.add_files(files)

    def add_files(self, files):
        for f in files:
            p = Path(f)
            if p.suffix.lower() in IMAGE_EXTS:
                tmp = self.engine.home / "tmp"
                tmp.mkdir(exist_ok=True)
                out = tmp / f"{p.stem}_{len(self._tmp_images)}.pdf"
                organize.images_to_pdf([p], out)
                self._tmp_images.append(out)
                self._add_pdf(out, "", label_name=p.name)
            elif p.suffix.lower() == ".pdf":
                pw = ""
                while True:
                    try:
                        doc = open_pdfium(p, pw)
                        with PDFIUM:
                            doc.close()
                        break
                    except PasswordRequired:
                        pw = ask_password(self, p)
                        if pw is None:
                            break
                if pw is not None:
                    self._add_pdf(p, pw)
        self._refresh_state()

    def _add_pdf(self, path: Path, password: str, label_name: str = ""):
        doc = open_pdfium(path, password)
        PDFIUM.acquire()
        try:
            for i in range(len(doc)):
                page = doc[i]
                w, h = page.get_size()
                img = page.render(scale=150 / max(w, h) * 1.3).to_pil()
                page.close()
                it = QListWidgetItem()
                it.setData(Qt.UserRole, organize.PageRef(path, i, 0, password))
                it.setData(Qt.UserRole + 1, QPixmap.fromImage(pil_to_qimage(img)))
                it.setData(Qt.UserRole + 2, label_name or path.name)
                self.grid.addItem(it)
                self._paint(it)
        finally:
            doc.close()
            PDFIUM.release()

    def _paint(self, it: QListWidgetItem):
        ref: organize.PageRef = it.data(Qt.UserRole)
        pm: QPixmap = it.data(Qt.UserRole + 1)
        if ref.rotation % 360:
            pm = pm.transformed(QTransform().rotate(ref.rotation))
        it.setIcon(QIcon(pm))
        src = it.data(Qt.UserRole + 2)
        it.setText(f"{self.grid.row(it) + 1} · {src[:18]} p{ref.index + 1}")
        it.setToolTip(f"{src}, page {ref.index + 1}" + (f", rotated {ref.rotation % 360}°" if ref.rotation % 360 else ""))

    def _renumber(self, *_):
        for i in range(self.grid.count()):
            self._paint(self.grid.item(i))

    def _refresh_state(self):
        n = self.grid.count()
        self.empty.setVisible(n == 0)
        self.grid.setVisible(n > 0)
        self.save_btn.setEnabled(n > 0)
        for b in self.tool_btns:
            b.setEnabled(n > 0)
        files = {str(self.grid.item(i).data(Qt.UserRole).path) for i in range(n)}
        self.count.setText(f"{n} pages from {len(files)} files" if n else "")

    # ---------------------------------------------------------- editing
    def _selected(self) -> list[QListWidgetItem]:
        return self.grid.selectedItems()

    def rotate(self, deg: int):
        for it in self._selected() or [self.grid.item(i) for i in range(self.grid.count())]:
            ref = it.data(Qt.UserRole)
            ref.rotation = (ref.rotation + deg) % 360
            it.setData(Qt.UserRole, ref)
            self._paint(it)

    def delete(self):
        for it in self._selected():
            self.grid.takeItem(self.grid.row(it))
        self._renumber()
        self._refresh_state()

    def clear(self):
        self.grid.clear()
        self._refresh_state()

    def refs(self, items=None) -> list[organize.PageRef]:
        items = items if items is not None else [self.grid.item(i) for i in range(self.grid.count())]
        return [it.data(Qt.UserRole) for it in items]

    def save(self, path: str | None = None, items=None):
        refs = self.refs(items)
        if not refs:
            return None
        if path is None:
            path, _ = QFileDialog.getSaveFileName(self, "Save PDF", "combined.pdf", "PDF (*.pdf)")
            if not path:
                return None
        out = organize.assemble(refs, path)
        self.shell.toast(f"Saved {len(refs)} pages to {Path(out).name}", "success")
        return out

    def extract(self):
        items = sorted(self._selected(), key=self.grid.row)
        if not items:
            self.shell.toast("Select pages first (Ctrl+click or Shift+click).", "warning")
            return
        self.save(items=items)

    def split(self):
        n = self.grid.count()
        spec, ok = QInputDialog.getText(self, "Split", f"Page ranges (1-{n}), e.g. 1-3, 4-6, 7-\n"
                                                       "or a single number N for files of N pages:", text="1")
        if not ok or not spec.strip():
            return
        folder = QFileDialog.getExistingDirectory(self, "Save the parts in…")
        if not folder:
            return
        refs = self.refs()
        groups = ([list(range(i, min(n, i + int(spec)))) for i in range(0, n, int(spec))] if spec.strip().isdigit()
                  else organize.parse_ranges(spec, n))
        for k, g in enumerate(groups, 1):
            organize.assemble([refs[i] for i in g], Path(folder) / f"part_{k:02d}_p{g[0] + 1}-{g[-1] + 1}.pdf")
        self.shell.toast(f"Saved {len(groups)} files.", "success")

    def export_images(self):
        folder = QFileDialog.getExistingDirectory(self, "Export pages as PNG to…")
        if not folder:
            return
        tmp = self.engine.home / "tmp" / "export.pdf"
        tmp.parent.mkdir(exist_ok=True)
        organize.assemble(self.refs(), tmp)
        outs = organize.pdf_to_images(tmp, folder, dpi=150)
        self.shell.toast(f"Exported {len(outs)} images.", "success")
