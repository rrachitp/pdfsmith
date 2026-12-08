"""Compress, OCR and Protect pages (single file in, single file out)."""
from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox, QHBoxLayout, QLineEdit, QSpinBox, QTableWidget, QTableWidgetItem, QTextBrowser,
)

from ...config import output_path
from ...core import compress, ocr, security
from ...core.document import human_size
from ..kit.charts import BarChart
from ..kit.forms import FormRow
from ..kit.widgets import SegmentedControl, StatCard, label
from .base import ToolPage


class CompressPage(ToolPage):
    def __init__(self, engine, shell):
        super().__init__(engine, shell, "Compress", "Shrink scans and photo-heavy PDFs for email and upload portals. "
                         "Images are downsampled and re-encoded; text and vectors stay sharp.", "Compress", "compress")
        self.options.add(label("Quality", "title"))
        self.preset = SegmentedControl([(k, v["label"].split(" (")[0]) for k, v in compress.PRESETS.items()],
                                       engine.settings.compress_preset)
        self.options.add(self.preset)
        self.preset_note = label("", "caption", wrap=True)
        self.options.add(self.preset_note)
        self.preset.changed.connect(self._note)
        self._note(self.preset.current)

    def _note(self, key):
        p = compress.PRESETS[key]
        self.preset_note.setText(p["label"] + (f" · JPEG quality {p['quality']}" if p["quality"] else
                                                " · only repacks objects and removes duplicates"))

    def job(self, w):
        src = self.picker.path
        self.result_path = output_path(src, "_compressed", self.engine.settings.output_folder)
        return compress.compress(src, self.result_path, self.preset.current, self.picker.password,
                                 lambda i, n, m: w.progress.emit(i, n, m))

    def show_result(self, r: compress.CompressReport):
        self.clear_results()
        row = QHBoxLayout()
        row.addWidget(StatCard("Before", human_size(r.before), "document"))
        row.addWidget(StatCard("After", human_size(r.after), "compress"))
        row.addWidget(StatCard("Saved", f"{r.saved_pct:.0f}%", "trend",
                               f"{r.images_recompressed} of {r.images_total} images re-encoded"))
        self.body_lay.addLayout(row)
        chart = BarChart("Size (MB)", value_fmt=lambda v: f"{v:.2f}")
        chart.setMinimumHeight(180)
        chart.set_data(["before", "after"], [r.before / 2 ** 20, r.after / 2 ** 20])
        self.body_lay.addWidget(chart)
        if r.skipped:
            self.body_lay.addWidget(label("Left unchanged: " + ", ".join(f"{n} {k}" for k, n in r.skipped.items()),
                                          "caption"))


class OcrPage(ToolPage):
    def __init__(self, engine, shell):
        super().__init__(engine, shell, "OCR", "Make scanned PDFs searchable and copyable. An invisible text layer is "
                         "added on top of each scanned page; the scan itself is untouched.", "Run OCR", "scan")
        s = engine.settings
        self.dpi = QSpinBox()
        self.dpi.setRange(100, 400)
        self.dpi.setSingleStep(50)
        self.dpi.setValue(s.ocr_dpi)
        self.dpi.setSuffix(" dpi")
        self.options.add(FormRow("Render resolution", self.dpi, "300 dpi is the standard for OCR; 200 is faster but can miss lines", 140))
        self.force = QCheckBox("Also OCR pages that already have text")
        self.force.setChecked(s.ocr_force)
        self.options.add(self.force)
        self.options.add(label("Recognises English (Latin script) and Chinese with the bundled PP-OCR models; other "
                               "scripts are not supported yet.", "caption", wrap=True))

    def job(self, w):
        src = self.picker.path
        self.result_path = output_path(src, "_ocr", self.engine.settings.output_folder)
        return ocr.ocr_pdf(src, self.result_path, self.dpi.value(), self.force.isChecked(), self.picker.password,
                           lambda i, n, m: w.progress.emit(i, n, m), w.stop_event)

    def show_result(self, r: ocr.OcrReport):
        self.clear_results()
        row = QHBoxLayout()
        row.addWidget(StatCard("Pages read", str(len(r.pages_ocrd)), "scan", f"{len(r.pages_skipped)} already had text"))
        row.addWidget(StatCard("Words found", str(r.words), "document", f"{r.lines} lines"))
        row.addWidget(StatCard("Time", f"{r.seconds:.1f} s", "clock",
                               f"{r.seconds / max(1, len(r.pages_ocrd)):.1f} s per page"))
        self.body_lay.addLayout(row)
        tb = QTextBrowser()
        tb.setMinimumHeight(220)
        tb.setPlainText("\n\n".join(f"— Page {i + 1} —\n{t}" for i, t in sorted(r.text.items())) or "No text found.")
        self.body_lay.addWidget(tb)


class ProtectPage(ToolPage):
    def __init__(self, engine, shell):
        super().__init__(engine, shell, "Protect & clean", "Add or remove a password, edit metadata, and strip "
                         "JavaScript, attachments and hidden author information before you share.", "Save", "lock")
        self.mode = SegmentedControl([("encrypt", "Add password"), ("decrypt", "Remove password"),
                                      ("sanitize", "Clean"), ("metadata", "Metadata")], "encrypt")
        self.options.add(self.mode)
        self.pw1 = QLineEdit()
        self.pw1.setEchoMode(QLineEdit.Password)
        self.pw1.setPlaceholderText("password to open the file")
        self.pw2 = QLineEdit()
        self.pw2.setEchoMode(QLineEdit.Password)
        self.pw2.setPlaceholderText("repeat")
        self.r_pw1 = FormRow("Password", self.pw1, "AES-256 (PDF 2.0 security handler)")
        self.r_pw2 = FormRow("Repeat", self.pw2)
        self.allow_print = QCheckBox("Allow printing")
        self.allow_print.setChecked(True)
        self.allow_copy = QCheckBox("Allow copying text")
        self.allow_edit = QCheckBox("Allow editing and filling forms")
        self.c_js = QCheckBox("JavaScript and auto-run actions")
        self.c_att = QCheckBox("Embedded files")
        self.c_meta = QCheckBox("Author, title, software and XMP metadata")
        self.c_links = QCheckBox("Links that launch programs or submit forms")
        for c in (self.c_js, self.c_att, self.c_meta, self.c_links):
            c.setChecked(True)
        self.meta_table = QTableWidget(0, 2)
        self.meta_table.setHorizontalHeaderLabels(["Field", "Value"])
        self.meta_table.horizontalHeader().setStretchLastSection(True)
        self.meta_table.verticalHeader().setVisible(False)
        self.meta_table.setMinimumHeight(180)
        self.groups = {
            "encrypt": [self.r_pw1, self.r_pw2, self.allow_print, self.allow_copy, self.allow_edit],
            "decrypt": [label("Saves an unprotected copy. You entered the password when opening the file.", "caption")],
            "sanitize": [label("Remove:", "subtitle"), self.c_js, self.c_att, self.c_meta, self.c_links],
            "metadata": [label("Edit values; clear a value to remove it.", "caption"), self.meta_table],
        }
        for ws in self.groups.values():
            for wdg in ws:
                self.options.add(wdg)
        self.mode.changed.connect(self._mode)
        self._mode("encrypt")

    def _mode(self, key):
        for k, ws in self.groups.items():
            for wdg in ws:
                wdg.setVisible(k == key)

    def on_loaded(self, path, password):
        super().on_loaded(path, password)
        meta = security.read_metadata(path, password)
        keys = ["Title", "Author", "Subject", "Keywords"] + [k for k in meta if k not in ("Title", "Author", "Subject",
                                                                                         "Keywords")]
        self.meta_table.setRowCount(len(keys))
        for i, k in enumerate(keys):
            it = QTableWidgetItem(k)
            self.meta_table.setItem(i, 0, it)
            self.meta_table.setItem(i, 1, QTableWidgetItem(meta.get(k, "")))
        if self.picker.info.encrypted:
            self.mode.set_current("decrypt", emit=True)

    def run(self):
        if self.mode.current == "encrypt" and (not self.pw1.text() or self.pw1.text() != self.pw2.text()):
            self.shell.toast("Enter the same password twice.", "warning")
            return
        super().run()

    def job(self, w):
        src, pw, mode = self.picker.path, self.picker.password, self.mode.current
        folder = self.engine.settings.output_folder
        if mode == "encrypt":
            self.result_path = output_path(src, "_protected", folder)
            security.encrypt(src, self.result_path, self.pw1.text(), "", self.allow_print.isChecked(),
                             self.allow_copy.isChecked(), self.allow_edit.isChecked(), pw)
            return "Password added. Keep it safe: it cannot be recovered."
        if mode == "decrypt":
            self.result_path = output_path(src, "_unlocked", folder)
            security.decrypt(src, self.result_path, pw)
            return "Saved a copy without a password."
        if mode == "sanitize":
            self.result_path = output_path(src, "_clean", folder)
            rep = security.sanitize(src, self.result_path, self.c_js.isChecked(), self.c_att.isChecked(),
                                    self.c_meta.isChecked(), self.c_links.isChecked(), pw)
            return ("Removed: " + ", ".join(f"{n} {k}" for k, n in rep.removed.items())) if rep.removed else \
                "Nothing risky was found."
        values = {self.meta_table.item(i, 0).text(): self.meta_table.item(i, 1).text()
                  for i in range(self.meta_table.rowCount())}
        self.result_path = output_path(src, "_meta", folder)
        security.write_metadata(src, self.result_path, values, pw)
        return "Metadata updated."

    def show_result(self, msg):
        self.clear_results()
        self.body_lay.addWidget(label(msg, "subtitle", wrap=True))
