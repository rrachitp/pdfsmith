"""Settings: appearance, defaults for the tools, where results are saved."""
from __future__ import annotations

from PySide6.QtCore import QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QCheckBox, QFileDialog, QHBoxLayout, QLineEdit, QSpinBox, QWidget

from ... import __version__
from ..kit.appearance import AppearanceCard
from ..kit.forms import FormRow
from ..kit.widgets import Card, PageHeader, button, label, page_layout, scroll_page


class SettingsPage(QWidget):
    saved = Signal()

    def __init__(self, engine, shell):
        super().__init__()
        self.engine, self.shell = engine, shell
        outer = page_layout(self, margins=0, spacing=0)
        inner = QWidget()
        lay = page_layout(inner)
        outer.addWidget(scroll_page(inner))
        s = engine.settings
        hdr = PageHeader("Settings", "Every tool works offline. Files are never uploaded anywhere.")
        sb = hdr.add_action(button("Save changes", "filled", icon="save"))
        sb.clicked.connect(self.save)
        lay.addWidget(hdr)
        lay.addWidget(AppearanceCard())

        o = Card("true", padding=20, spacing=6)
        o.add(label("Output", "title"))
        o.add(label("Results are saved as new files (for example report_compressed.pdf). The original is never "
                    "changed.", "muted", wrap=True))
        row = QHBoxLayout()
        self.folder = QLineEdit(s.output_folder)
        self.folder.setPlaceholderText("Next to the original file")
        row.addWidget(self.folder, 1)
        fb = button("Choose…", "text")
        fb.clicked.connect(self._pick)
        row.addWidget(fb)
        host = QWidget()
        host.setLayout(row)
        o.add(FormRow("Save results in", host, "", 360))
        self.open_after = QCheckBox("Open each result in my PDF reader after saving")
        self.open_after.setChecked(s.open_after_save)
        o.add(self.open_after)
        lay.addWidget(o)

        t = Card("true", padding=20, spacing=6)
        t.add(label("Tools", "title"))
        self.ocr_dpi = QSpinBox()
        self.ocr_dpi.setRange(100, 400)
        self.ocr_dpi.setSingleStep(50)
        self.ocr_dpi.setValue(s.ocr_dpi)
        t.add(FormRow("OCR resolution (dpi)", self.ocr_dpi, "", 120))
        self.red_dpi = QSpinBox()
        self.red_dpi.setRange(100, 400)
        self.red_dpi.setSingleStep(50)
        self.red_dpi.setValue(s.redact_dpi)
        t.add(FormRow("Redacted page resolution (dpi)", self.red_dpi, "Higher keeps small print readable", 120))
        lay.addWidget(t)

        a = Card("true", padding=20, spacing=6)
        a.add(label("About", "title"))
        a.add(label("Built on pikepdf (qpdf), PDFium, pypdf, pyHanko and RapidOCR.", "muted", wrap=True))
        row = QHBoxLayout()
        ob = button("Open app folder", "outlined", icon="folder")
        ob.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(engine.home))))
        row.addWidget(ob)
        row.addStretch(1)
        row.addWidget(label(f"PDFSmith {__version__} · MIT © rrachitp", "caption"))
        a.add(row)
        lay.addWidget(a)
        lay.addStretch(1)

    def _pick(self):
        d = QFileDialog.getExistingDirectory(self, "Save results in")
        if d:
            self.folder.setText(d)

    def save(self):
        s = self.engine.settings
        s.output_folder = self.folder.text().strip()
        s.open_after_save = self.open_after.isChecked()
        s.ocr_dpi, s.redact_dpi = self.ocr_dpi.value(), self.red_dpi.value()
        self.engine.save_settings()
        self.saved.emit()
        self.shell.toast("Settings saved.", "success")
