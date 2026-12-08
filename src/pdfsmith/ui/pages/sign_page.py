"""Sign & Fill: draw / type / import a signature and place it, fill form fields, sign digitally, verify."""
from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from PIL import Image
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QHeaderView, QInputDialog, QLineEdit, QSplitter, QTableWidget,
    QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)

from ...config import output_path
from ...core import sign
from ..kit.forms import FormRow, LabeledSlider
from ..kit.theme import ThemeManager
from ..kit.widgets import Chip, PageHeader, SegmentedControl, button, label, page_layout
from ..kit.worker import run_in_thread
from ..pdfview import PdfView
from .base import FilePicker


class SignaturePad(QWidget):
    """Draw a signature with the mouse or a pen; exported as a transparent, cropped PIL image."""

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(150)
        self.paths: list[QPainterPath] = []
        self.setCursor(Qt.CrossCursor)
        ThemeManager.instance().changed.connect(lambda *_: self.update())

    def clear(self):
        self.paths = []
        self.update()

    def is_empty(self) -> bool:
        return not self.paths

    def mousePressEvent(self, e):
        p = QPainterPath(e.position())
        self.paths.append(p)
        self.update()

    def mouseMoveEvent(self, e):
        if self.paths and e.buttons() & Qt.LeftButton:
            self.paths[-1].lineTo(e.position())
            self.update()

    def _draw(self, p: QPainter, color: QColor, offset=QPointF(0, 0), width: float = 2.6):
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(color, width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        for path in self.paths:
            p.drawPath(path.translated(offset))

    def paintEvent(self, _):
        s = ThemeManager.instance().scheme
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(s.outline), 1, Qt.DashLine))
        p.setBrush(QColor(s.surface_lowest))
        p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 12, 12)
        p.setPen(QPen(QColor(s.outline_variant), 1))
        y = self.height() * 0.72
        p.drawLine(20, int(y), self.width() - 20, int(y))
        if not self.paths:
            p.setPen(QColor(s.on_surface_variant))
            p.drawText(self.rect(), Qt.AlignCenter, "Sign here with your mouse, touchpad or pen")
        self._draw(p, QColor("#14286E"))
        p.end()

    def to_image(self, scale: int = 3) -> Image.Image | None:
        if not self.paths:
            return None
        box = self.paths[0].boundingRect()
        for path in self.paths[1:]:
            box = box.united(path.boundingRect())
        box = box.adjusted(-6, -6, 6, 6)
        img = QImage(int(box.width() * scale), int(box.height() * scale), QImage.Format_RGBA8888)
        img.fill(Qt.transparent)
        p = QPainter(img)
        p.scale(scale, scale)
        self._draw(p, QColor("#14286E"), QPointF(-box.left(), -box.top()), 2.6)
        p.end()
        ptr = img.constBits()
        return Image.frombuffer("RGBA", (img.width(), img.height()), bytes(ptr), "raw", "RGBA", img.bytesPerLine(), 1)


class SignPage(QWidget):
    def __init__(self, engine, shell):
        super().__init__()
        self.engine, self.shell = engine, shell
        self.stamps: list[tuple[int, tuple, Image.Image]] = []
        self.imported: Image.Image | None = None
        self.sig_rect: tuple[int, tuple] | None = None
        self.worker = None
        self.result_path = None
        lay = page_layout(self)
        lay.addWidget(PageHeader("Sign & Fill", "Fill in forms, add your handwritten signature, and optionally sign "
                                                "digitally so any later change is detectable."))
        self.picker = FilePicker("Drop a PDF to sign or fill")
        self.picker.loaded.connect(self._loaded)
        lay.addWidget(self.picker)
        split = QSplitter(Qt.Horizontal)
        self.view = PdfView()
        self.view.rect_drawn.connect(self._placed)
        split.addWidget(self.view)

        side = QWidget()
        sl = QVBoxLayout(side)
        sl.setContentsMargins(8, 0, 0, 0)
        self.tabs = QTabWidget()

        # -- signature tab
        st = QWidget()
        stl = QVBoxLayout(st)
        self.kind = SegmentedControl([("draw", "Draw"), ("type", "Type"), ("image", "Image")], "draw")
        self.kind.changed.connect(self._kind)
        stl.addWidget(self.kind)
        self.pad = SignaturePad()
        stl.addWidget(self.pad)
        self.typed = QLineEdit(engine.settings.signer_name)
        self.typed.setPlaceholderText("Your full name")
        stl.addWidget(self.typed)
        self.img_btn = button("Choose signature image…", "outlined", icon="upload")
        self.img_btn.clicked.connect(self._choose_image)
        stl.addWidget(self.img_btn)
        row = QHBoxLayout()
        clr = button("Clear", "text")
        clr.clicked.connect(self.pad.clear)
        row.addWidget(clr)
        row.addStretch(1)
        self.place_btn = button("Place on page", "filled", icon="signature")
        self.place_btn.clicked.connect(self._start_place)
        row.addWidget(self.place_btn)
        stl.addLayout(row)
        self.size = LabeledSlider(80, 300, 180, scale=1, fmt="{:.0f} pt")
        stl.addWidget(FormRow("Width", self.size, "", 200))
        self.stamp_info = label("No signatures placed yet.", "caption", wrap=True)
        stl.addWidget(self.stamp_info)
        ub = button("Remove last placed", "text", icon="history")
        ub.clicked.connect(self._undo_stamp)
        stl.addWidget(ub)
        stl.addStretch(1)
        self.tabs.addTab(st, "Signature")

        # -- form tab
        ft = QWidget()
        ftl = QVBoxLayout(ft)
        self.fields = QTableWidget(0, 3)
        self.fields.setHorizontalHeaderLabels(["Field", "Type", "Value"])
        self.fields.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.fields.verticalHeader().setVisible(False)
        ftl.addWidget(self.fields, 1)
        self.flatten = QCheckBox("Flatten (make the filled form non-editable)")
        ftl.addWidget(self.flatten)
        self.no_fields = label("This PDF has no fillable fields. Use Type mode on the Signature tab to place text.",
                               "caption", wrap=True)
        ftl.addWidget(self.no_fields)
        self.tabs.addTab(ft, "Form")

        # -- digital tab
        dt = QWidget()
        dtl = QVBoxLayout(dt)
        self.digital = QCheckBox("Sign digitally with a certificate")
        dtl.addWidget(self.digital)
        dtl.addWidget(label("A digital signature seals the file: any later change shows up as a broken signature. "
                            "Use a certificate from your organisation (.pfx / .p12), or create your own (other people "
                            "will see it as 'not trusted' unless they add it).", "caption", wrap=True))
        row = QHBoxLayout()
        self.cert = QComboBox()
        self.cert.setEditable(True)
        self.cert.setMinimumWidth(180)
        row.addWidget(self.cert, 1)
        cb = button("Browse…", "text")
        cb.clicked.connect(self._browse_cert)
        row.addWidget(cb)
        dtl.addLayout(row)
        self.cert_pw = QLineEdit()
        self.cert_pw.setEchoMode(QLineEdit.Password)
        self.cert_pw.setPlaceholderText("certificate password")
        dtl.addWidget(self.cert_pw)
        self.reason = QLineEdit()
        self.reason.setPlaceholderText("Reason (e.g. I agree to the terms)")
        dtl.addWidget(self.reason)
        self.visible = QCheckBox("Show a signature box (click on the page to place it)")
        self.visible.toggled.connect(lambda on: on and self.view.set_mode("place", "Click to place the signature box"))
        dtl.addWidget(self.visible)
        mk = button("Create my certificate…", "outlined", icon="shield")
        mk.clicked.connect(self._create_cert)
        dtl.addWidget(mk)
        dtl.addWidget(label("Signatures in this file", "subtitle"))
        self.sig_status = label("—", "caption", wrap=True)
        dtl.addWidget(self.sig_status)
        dtl.addStretch(1)
        self.tabs.addTab(dt, "Digital")
        sl.addWidget(self.tabs, 1)

        self.save_btn = button("Save signed copy", "filled", icon="save")
        self.save_btn.clicked.connect(self.save)
        sl.addWidget(self.save_btn)
        self.result_chip = Chip("", "chip")
        self.result_chip.setVisible(False)
        sl.addWidget(self.result_chip)
        split.addWidget(side)
        split.setSizes([760, 420])
        lay.addWidget(split, 1)
        self._kind("draw")
        self._load_certs()
        self.save_btn.setEnabled(False)

    # ---------------------------------------------------------- file
    def _loaded(self, path, password):
        self.stamps, self.sig_rect = [], None
        self.view.load(path, password)
        self.save_btn.setEnabled(True)
        self.result_chip.setVisible(False)
        flds = sign.form_fields(path) if not password else []
        self.fields.setRowCount(len(flds))
        for i, f in enumerate(flds):
            a = QTableWidgetItem(f.name)
            a.setFlags(a.flags() & ~Qt.ItemIsEditable)
            b = QTableWidgetItem(f.kind + (f" ({', '.join(o for o in f.options if o != '/Off')})" if f.options else ""))
            b.setFlags(b.flags() & ~Qt.ItemIsEditable)
            self.fields.setItem(i, 0, a)
            self.fields.setItem(i, 1, b)
            val = f.value if f.value not in ("/Off",) else ""
            self.fields.setItem(i, 2, QTableWidgetItem(val.lstrip("/") if f.kind in ("checkbox", "radio") else val))
        self.no_fields.setVisible(not flds)
        if flds:
            self.tabs.setCurrentIndex(1)
        try:
            sigs = sign.verify(path)
        except Exception as e:  # damaged or exotic signatures
            sigs = []
            self.sig_status.setText(f"Could not check signatures: {e}")
        if sigs:
            self.sig_status.setText("\n".join(
                f"• {s.signer} — {'intact' if s.intact else 'MODIFIED'}, "
                f"{'valid' if s.valid else 'invalid'}, {'trusted' if s.trusted else 'not trusted'}"
                f"{'' if s.covers_whole_file else ', later changes exist'}" for s in sigs))
        elif not self.sig_status.text().startswith("Could"):
            self.sig_status.setText("No digital signatures.")
        self._overlays()

    # ---------------------------------------------------------- signature
    def _kind(self, k):
        self.pad.setVisible(k == "draw")
        self.typed.setVisible(k == "type")
        self.img_btn.setVisible(k == "image")

    def _choose_image(self):
        p, _ = QFileDialog.getOpenFileName(self, "Signature image", "", "Images (*.png *.jpg *.jpeg *.webp)")
        if p:
            img = Image.open(p).convert("RGBA")
            # make near-white pixels transparent so scanned signatures blend in
            px = img.load()
            for y in range(img.height):
                for x in range(img.width):
                    r, g, b, a = px[x, y]
                    if r > 225 and g > 225 and b > 225:
                        px[x, y] = (r, g, b, 0)
            self.imported = img
            self.img_btn.setText(f"✓ {Path(p).name}")

    def current_image(self) -> Image.Image | None:
        k = self.kind.current
        if k == "draw":
            return self.pad.to_image()
        if k == "type":
            return sign.typed_signature(self.typed.text().strip()) if self.typed.text().strip() else None
        return self.imported

    def _start_place(self):
        img = self.current_image()
        if img is None:
            self.shell.toast("Draw, type or choose a signature first.", "warning")
            return
        w = self.size.value()
        self.view.place_size = (w, w * img.height / img.width)
        self._pending = img
        self.view.set_mode("place", "Click where the signature should go")

    def _placed(self, page, rect):
        if self.view.mode != "place":
            return
        if self.visible.isChecked() and self.tabs.currentIndex() == 2:
            self.sig_rect = (page, rect)
        elif getattr(self, "_pending", None) is not None:
            self.stamps.append((page, rect, self._pending))
            self._pending = None
        self.view.set_mode("view")
        self._overlays()

    def _undo_stamp(self):
        if self.stamps:
            self.stamps.pop()
            self._overlays()

    def _overlays(self):
        ov: dict[int, list] = {}
        for pg, r, img in self.stamps:
            ov.setdefault(pg, []).append((r, img))
        if self.sig_rect:
            ov.setdefault(self.sig_rect[0], []).append((self.sig_rect[1], "tertiary"))
        self.view.set_overlays(ov)
        self.stamp_info.setText(f"{len(self.stamps)} signature(s) placed." if self.stamps else
                                "No signatures placed yet.")

    # ---------------------------------------------------------- certificates
    def _cert_dir(self) -> Path:
        d = self.engine.home / "certificates"
        d.mkdir(exist_ok=True)
        return d

    def _load_certs(self):
        self.cert.clear()
        for p in sorted(self._cert_dir().glob("*.pfx")):
            self.cert.addItem(p.stem, str(p))
        if self.engine.settings.certificate:
            self.cert.setCurrentText(Path(self.engine.settings.certificate).stem)

    def _browse_cert(self):
        p, _ = QFileDialog.getOpenFileName(self, "Certificate", "", "PKCS#12 (*.pfx *.p12)")
        if p:
            self.cert.addItem(Path(p).stem, p)
            self.cert.setCurrentIndex(self.cert.count() - 1)

    def _create_cert(self):
        name, ok = QInputDialog.getText(self, "Create certificate", "Your name", text=self.typed.text())
        if not ok or not name.strip():
            return
        email, ok = QInputDialog.getText(self, "Create certificate", "Email (optional)")
        if not ok:
            return
        pw, ok = QInputDialog.getText(self, "Create certificate", "Password to protect the certificate",
                                      QLineEdit.Password)
        if not ok or not pw:
            return
        out = self._cert_dir() / f"{name.strip().replace(' ', '_')}.pfx"
        sign.create_self_signed(name.strip(), out, pw, email.strip())
        self._load_certs()
        self.cert.setCurrentText(out.stem)
        self.cert_pw.setText(pw)
        self.digital.setChecked(True)
        self.shell.toast(f"Certificate saved in {out.parent}. Back it up: it is your signing key.", "success", 5000)

    # ---------------------------------------------------------- save
    def save(self):
        src = self.picker.path
        if src is None or (self.worker and self.worker.isRunning()):
            return
        values = {}
        for i in range(self.fields.rowCount()):
            name, kind, val = (self.fields.item(i, c).text() for c in range(3))
            if val:
                values[name] = ("/" + val if kind.startswith(("checkbox", "radio")) and not val.startswith("/") else val)
        digital = self.digital.isChecked()
        cert = self.cert.currentData() or (self.cert.currentText() if Path(self.cert.currentText()).exists() else "")
        if digital and not cert:
            self.shell.toast("Choose or create a certificate first.", "warning")
            return
        self.result_path = output_path(src, "_signed", self.engine.settings.output_folder)
        out, stamps, flatten = self.result_path, list(self.stamps), self.flatten.isChecked()
        pw, reason = self.cert_pw.text(), self.reason.text().strip()
        sig_rect = self.sig_rect
        self.engine.settings.signer_name = self.typed.text().strip()
        if cert:
            self.engine.settings.certificate = cert

        def job(_w):
            tmp = Path(tempfile.mkdtemp())
            cur = tmp / "0.pdf"
            shutil.copy(src, cur)
            if values:
                nxt = tmp / "form.pdf"
                sign.fill_form(cur, nxt, values, flatten)
                cur = nxt
            for k, (pg, rect, img) in enumerate(stamps):
                nxt = tmp / f"stamp{k}.pdf"
                sign.stamp_image(cur, nxt, pg, rect, img)
                cur = nxt
            if digital:
                pg, rect = sig_rect if sig_rect else (0, None)
                sign.sign_digital(cur, out, cert, pw, reason, page=pg, rect=rect)
                return sign.verify(out)
            shutil.copy(cur, out)
            return []

        self.save_btn.setEnabled(False)
        self.worker = run_in_thread(job, on_result=self._saved, on_error=self._failed)

    def _saved(self, sigs):
        self.save_btn.setEnabled(True)
        self.result_chip.setVisible(True)
        if sigs:
            s = sigs[-1]
            self.result_chip.setText(f"✓ Signed by {s.signer[:40]} · intact · " + ("trusted" if s.trusted else
                                                                                    "self-signed"))
            self.result_chip.set_kind("success")
        else:
            self.result_chip.setText(f"✓ Saved {self.result_path.name}")
            self.result_chip.set_kind("success")
        self.engine.save_settings()
        self.view.load(self.result_path)
        self.stamps, self.sig_rect = [], None
        self._overlays()
        self.shell.toast(f"Saved {self.result_path.name}", "success")

    def _failed(self, err):
        self.save_btn.setEnabled(True)
        self.shell.toast(err, "error", 7000)
