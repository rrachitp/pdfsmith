"""Shared building blocks for single-file tool pages: pick a PDF, set options, run in the background, show results."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QFileDialog, QHBoxLayout, QInputDialog, QLineEdit, QProgressBar, QSizePolicy, QVBoxLayout, QWidget,
)

from ...core.document import PasswordRequired, human_size, info
from ..kit.widgets import Card, Chip, DropZone, PageHeader, button, label, page_layout, scroll_page
from ..kit.worker import run_in_thread


def ask_password(parent, path: Path) -> str | None:
    pw, ok = QInputDialog.getText(parent, "Password required", f"{path.name} is protected. Password:",
                                  QLineEdit.Password)
    return pw if ok else None


class FilePicker(Card):
    """Drop zone + file summary chips. Emits ``loaded(path, password)``."""

    loaded = Signal(object, str)

    def __init__(self, title: str = "Drop a PDF here", exts=(".pdf",)):
        super().__init__("true", padding=16, spacing=8)
        self.path: Path | None = None
        self.password = ""
        self.drop = DropZone(title, "or click Open…", exts)
        self.drop.setMinimumHeight(96)
        self.drop.files_dropped.connect(lambda fs: self.open(Path(fs[0])))
        self.add(self.drop)
        row = QHBoxLayout()
        ob = button("Open…", "outlined", icon="folder")
        ob.clicked.connect(self.browse)
        row.addWidget(ob)
        self.name = label("No file selected", "subtitle")
        row.addWidget(self.name)
        self.chips = QHBoxLayout()
        row.addLayout(self.chips)
        row.addStretch(1)
        self.add(row)

    def browse(self):
        p, _ = QFileDialog.getOpenFileName(self, "Open PDF", "", "PDF files (*.pdf)")
        if p:
            self.open(Path(p))

    def open(self, path: Path, password: str = "") -> bool:
        while True:
            try:
                d = info(path, password)
                break
            except PasswordRequired:
                pw = ask_password(self, path)
                if pw is None:
                    return False
                password = pw
        self.path, self.password = path, password
        self.name.setText(path.name)
        while self.chips.count():
            w = self.chips.takeAt(0).widget()
            if w:
                w.deleteLater()
        self.drop.setVisible(False)  # the Open button stays; give the space to the page preview
        bits = [(f"{d.pages} page{'s' if d.pages != 1 else ''}", "chip"), (human_size(d.size_bytes), "chip")]
        if d.text_pages < d.pages:
            bits.append((f"{d.pages - d.text_pages} without text", "chip-warning"))
        if d.encrypted:
            bits.append(("encrypted", "chip-primary"))
        if d.form_fields:
            bits.append((f"{d.form_fields} form fields", "chip-primary"))
        if d.signatures:
            bits.append((f"{d.signatures} signatures", "chip-success"))
        if d.has_javascript:
            bits.append(("JavaScript", "chip-error"))
        for text, kind in bits:
            self.chips.addWidget(Chip(text, kind))
        self.info = d
        self.loaded.emit(path, password)
        return True


class ToolPage(QWidget):
    """Header + FilePicker + options card + Run button + progress + results card."""

    done = Signal(object)

    def __init__(self, engine, shell, title: str, subtitle: str, run_text: str, run_icon: str = "play"):
        super().__init__()
        self.engine, self.shell = engine, shell
        self.worker = None
        self.result_path: Path | None = None
        outer = page_layout(self, margins=0, spacing=0)
        inner = QWidget()
        self.lay = page_layout(inner)
        outer.addWidget(scroll_page(inner))
        self.lay.addWidget(PageHeader(title, subtitle))
        self.picker = FilePicker()
        self.picker.loaded.connect(self.on_loaded)
        self.lay.addWidget(self.picker)
        self.options = Card("true", padding=20, spacing=8)
        self.lay.addWidget(self.options)
        row = QHBoxLayout()
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(6)
        self.progress.setVisible(False)
        row.addWidget(self.progress, 1)
        self.status = label("", "caption")
        row.addWidget(self.status)
        self.run_btn = button(run_text, "filled", icon=run_icon)
        self.run_btn.clicked.connect(self.run)
        self.run_btn.setEnabled(False)
        self.run_btn.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        row.addStretch(1)
        row.addWidget(self.run_btn)
        self.lay.addLayout(row)
        self.results = Card("tonal", padding=20, spacing=8)
        self.results.setVisible(False)
        self.body = QWidget()
        self.body_lay = QVBoxLayout(self.body)
        self.body_lay.setContentsMargins(0, 0, 0, 0)
        self.body_lay.setSpacing(8)
        self.results.add(self.body)
        rr = QHBoxLayout()
        self.result_label = label("", "caption")
        rr.addWidget(self.result_label, 1)
        self.folder_btn = button("Show folder", "text", icon="folder")
        self.folder_btn.clicked.connect(lambda: self.result_path and QDesktopServices.openUrl(
            QUrl.fromLocalFile(str(self.result_path.parent))))
        rr.addWidget(self.folder_btn)
        self.open_btn = button("Open result", "outlined", icon="open")
        self.open_btn.clicked.connect(lambda: self.result_path and QDesktopServices.openUrl(
            QUrl.fromLocalFile(str(self.result_path))))
        rr.addWidget(self.open_btn)
        self.results.add(rr)
        self.lay.addWidget(self.results)
        self.lay.addStretch(1)

    def on_loaded(self, path, password):
        self.run_btn.setEnabled(True)
        self.results.setVisible(False)

    def job(self, worker):  # pragma: no cover - overridden
        raise NotImplementedError

    def show_result(self, result):  # pragma: no cover - overridden
        pass

    def run(self):
        if self.picker.path is None or (self.worker and self.worker.isRunning()):
            return
        self.progress.setVisible(True)
        self.progress.setRange(0, 0)
        self.status.setText("Working…")
        self.run_btn.setEnabled(False)

        def prog(i, n, msg):
            self.progress.setRange(0, max(1, n))
            self.progress.setValue(i)
            self.status.setText(msg)

        self.worker = run_in_thread(self.job, on_result=self._ok, on_error=self._err, on_progress=prog)

    def _ok(self, result):
        self.progress.setVisible(False)
        self.run_btn.setEnabled(True)
        self.status.setText("")
        self.results.setVisible(True)
        self.show_result(result)
        if self.result_path:
            self.result_label.setText(f"Saved as {self.result_path}")
            if self.engine.settings.open_after_save:
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.result_path)))
        self.done.emit(result)

    def _err(self, err):
        self.progress.setVisible(False)
        self.run_btn.setEnabled(True)
        self.status.setText("")
        self.shell.toast(err, "error", 7000)

    def clear_results(self):
        while self.body_lay.count():
            it = self.body_lay.takeAt(0)
            w = it.widget()
            if w is not None:
                w.setParent(None)
            elif it.layout() is not None:
                lay = it.layout()
                while lay.count():
                    c = lay.takeAt(0).widget()
                    if c is not None:
                        c.setParent(None)
