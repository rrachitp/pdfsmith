"""Redact: mark areas by dragging, by search, or with ID presets (Aadhaar, PAN...), then burn them in and verify."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QGridLayout, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QSplitter, QVBoxLayout, QWidget,
)

from ...config import output_path
from ...core import redact
from ..kit.widgets import Card, Chip, PageHeader, button, label, page_layout
from ..kit.worker import run_in_thread
from ..pdfview import PdfView
from .base import FilePicker


class RedactPage(QWidget):
    def __init__(self, engine, shell):
        super().__init__()
        self.engine, self.shell = engine, shell
        self.marks: list[tuple[int, tuple, str, str]] = []   # page, rects (tuple of rects), kind, text
        self.worker = None
        self.result_path = None
        lay = page_layout(self)
        lay.addWidget(PageHeader("Redact", "Remove personal data for real: marked pages are flattened to pixels, so "
                                           "the hidden text cannot be copied back out. Drag on the page to mark areas."))
        self.picker = FilePicker("Drop a PDF to redact")
        self.picker.loaded.connect(self._loaded)
        lay.addWidget(self.picker)
        split = QSplitter(Qt.Horizontal)
        self.view = PdfView()
        self.view.set_mode("draw", "Drag to mark an area")
        self.view.rect_drawn.connect(lambda pg, r: self._add([(pg, (r,), "area", "drawn area")]))
        split.addWidget(self.view)

        side = QWidget()
        sl = QVBoxLayout(side)
        sl.setContentsMargins(8, 0, 0, 0)
        find = Card("true", padding=14, spacing=8)
        find.add(label("Find text", "subtitle"))
        row = QHBoxLayout()
        self.query = QLineEdit()
        self.query.setPlaceholderText("Name, number, word…")
        self.query.returnPressed.connect(self.search)
        row.addWidget(self.query, 1)
        fb = button("Mark", "outlined", icon="search")
        fb.clicked.connect(self.search)
        row.addWidget(fb)
        find.add(row)
        self.regex = QCheckBox("Regular expression")
        find.add(self.regex)
        find.add(label("Personal data", "subtitle"))
        grid = QGridLayout()
        self.kinds: dict[str, QCheckBox] = {}
        for i, (k, p) in enumerate(redact.PATTERNS.items()):
            cb = QCheckBox(p.label)
            cb.setChecked(k in ("aadhaar", "pan", "phone", "email", "card", "account"))
            grid.addWidget(cb, i // 2, i % 2)
            self.kinds[k] = cb
        find.add(grid)
        pb = button("Mark personal data", "outlined", icon="shield")
        pb.clicked.connect(self.find_patterns)
        find.add(pb)
        sl.addWidget(find)

        mk = Card("true", padding=14, spacing=6)
        hr = QHBoxLayout()
        self.count = label("Marked: 0", "subtitle")
        hr.addWidget(self.count, 1)
        cb = button("Clear", "text")
        cb.clicked.connect(self.clear_marks)
        hr.addWidget(cb)
        mk.add(hr)
        self.list = QListWidget()
        self.list.itemDoubleClicked.connect(lambda it: self.view.show_page(it.data(Qt.UserRole)[0]))
        mk.add(self.list, 1)
        rb = button("Remove selected mark", "text", icon="delete")
        rb.clicked.connect(self.remove_selected)
        mk.add(rb)
        sl.addWidget(mk, 1)

        ap = Card("tonal", padding=14, spacing=6)
        self.searchable = QCheckBox("Keep redacted pages searchable (OCR)")
        self.searchable.setChecked(engine.settings.redact_searchable)
        self.scrub = QCheckBox("Also remove author and other metadata")
        self.scrub.setChecked(engine.settings.redact_scrub_metadata)
        ap.add(self.searchable)
        ap.add(self.scrub)
        self.apply_btn = button("Redact and save", "danger", icon="redact")
        self.apply_btn.clicked.connect(self.apply)
        ap.add(self.apply_btn)
        self.verdict = Chip("", "chip")
        self.verdict.setVisible(False)
        ap.add(self.verdict)
        sl.addWidget(ap)
        split.addWidget(side)
        split.setSizes([760, 420])
        lay.addWidget(split, 1)
        self._refresh()

    def _loaded(self, path, password):
        self.marks = []
        self.view.load(path, password)
        self.verdict.setVisible(False)
        self._refresh()

    # ---------------------------------------------------------- marks
    @staticmethod
    def _key(pg, rects):
        return pg, tuple(tuple(round(v, 1) for v in r) for r in rects)

    def _add(self, items):
        known = {self._key(p, rs) for p, rs, _k, _t in self.marks}
        for pg, rects, kind, text in items:
            key = self._key(pg, rects)
            if key not in known:
                self.marks.append((pg, tuple(rects), kind, text))
                known.add(key)
        self._refresh()

    def _matches_to_marks(self, matches):
        return [(m.page, tuple(m.rects), m.kind, m.text) for m in matches]

    def search(self):
        if not self.picker.path or not self.query.text().strip():
            return
        try:
            ms = redact.find(self.picker.path, self.query.text().strip(), regex=self.regex.isChecked(),
                             password=self.picker.password)
        except Exception as e:  # bad regex
            self.shell.toast(str(e), "error")
            return
        self._add(self._matches_to_marks(ms))
        self.shell.toast(f"Marked {len(ms)} match(es).")

    def find_patterns(self):
        if not self.picker.path:
            return
        kinds = [k for k, cb in self.kinds.items() if cb.isChecked()]
        ms = redact.find(self.picker.path, kinds=kinds, password=self.picker.password)
        self._add(self._matches_to_marks(ms))
        found = {}
        for m in ms:
            found[m.kind] = found.get(m.kind, 0) + 1
        self.shell.toast("Found " + (", ".join(f"{n} {redact.PATTERNS[k].label.lower()}" for k, n in found.items())
                                     or "nothing") + ".")
        if ms:
            self.view.show_page(ms[0].page)

    def remove_selected(self):
        rows = sorted({self.list.row(it) for it in self.list.selectedItems()}, reverse=True)
        for r in rows:
            self.marks.pop(r)
        self._refresh()

    def clear_marks(self):
        self.marks = []
        self._refresh()

    def _refresh(self):
        self.list.clear()
        for pg, _r, kind, text in self.marks:
            it = QListWidgetItem(f"p{pg + 1} · {kind} · {text[:40]}")
            it.setData(Qt.UserRole, (pg,))
            self.list.addItem(it)
        self.count.setText(f"Marked: {len(self.marks)} items on {len({m[0] for m in self.marks})} pages")
        ov: dict[int, list] = {}
        for pg, rects, _k, _t in self.marks:
            ov.setdefault(pg, []).extend((r, "error") for r in rects)
        self.view.set_overlays(ov)
        self.apply_btn.setEnabled(bool(self.marks))

    # ---------------------------------------------------------- apply
    def apply(self):
        if not self.marks or (self.worker and self.worker.isRunning()):
            return
        src, pw = self.picker.path, self.picker.password
        boxes: dict[int, list] = {}
        for pg, rects, _k, _t in self.marks:
            boxes.setdefault(pg, []).extend(rects)
        terms = sorted({t for _p, _r, k, t in self.marks if k != "area"})
        self.result_path = output_path(src, "_redacted", self.engine.settings.output_folder)
        out, dpi = self.result_path, self.engine.settings.redact_dpi
        searchable, scrub = self.searchable.isChecked(), self.scrub.isChecked()
        self.apply_btn.setEnabled(False)
        self.verdict.setVisible(True)
        self.verdict.setText("Redacting…")
        self.verdict.set_kind("chip")
        self.worker = run_in_thread(
            lambda w: redact.apply(src, out, boxes, dpi, searchable, scrub, terms, pw,
                                   lambda i, n, m: w.progress.emit(i, n, m)),
            on_result=self._done, on_error=self._failed)

    def _done(self, rep: redact.RedactReport):
        self.apply_btn.setEnabled(True)
        if rep.verified:
            self.verdict.setText(f"✓ Verified: none of the {len({m[3] for m in self.marks if m[2] != 'area'})} "
                                 f"searched items remain · {rep.boxes} areas on {len(rep.pages_redacted)} pages")
            self.verdict.set_kind("success")
        else:
            self.verdict.setText(f"⚠ Still found: {', '.join(rep.remaining)[:80]}")
            self.verdict.set_kind("error")
        self.shell.toast(f"Saved {self.result_path.name}", "success" if rep.verified else "warning")
        self.view.load(self.result_path)
        self.marks = []
        self._refresh()

    def _failed(self, err):
        self.apply_btn.setEnabled(True)
        self.verdict.setText("Failed")
        self.verdict.set_kind("error")
        self.shell.toast(err, "error", 7000)
