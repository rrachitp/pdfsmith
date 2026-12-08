"""Opens the real window off-screen and exercises every tool page with the sample files."""
import time

import pytest

pytest.importorskip("PySide6")

from conftest import ROOT  # noqa: E402


def _wait(app, cond, secs=60):
    deadline = time.time() + secs
    while not cond() and time.time() < deadline:
        app.processEvents()
        time.sleep(0.01)
    for _ in range(10):
        app.processEvents()


def test_main_window(tmp_path):
    import shutil

    from pdfsmith.config import Settings
    from pdfsmith.core.document import extract_text
    from pdfsmith.core.engine import Engine
    from pdfsmith.ui.app import MainWindow
    from pdfsmith.ui.kit.shell import create_app

    for f in ("rent-agreement.pdf", "scanned-letter.pdf", "admission-form.pdf"):
        shutil.copy(ROOT / "samples" / f, tmp_path / f)
    app, tm = create_app("rrachitp", "PDFSmithTest")
    win = MainWindow(Engine(Settings(), tmp_path / "home"))
    win.show()

    win.organize.add_files([str(tmp_path / "rent-agreement.pdf"), str(tmp_path / "admission-form.pdf")])
    assert win.organize.grid.count() == 3
    win.organize.grid.item(0).setSelected(True)
    win.organize.rotate(90)
    out = win.organize.save(str(tmp_path / "combined.pdf"))
    assert out and len(extract_text(out)) == 3

    win.go("compress")
    assert win.compress.picker.open(tmp_path / "scanned-letter.pdf")
    win.compress.preset.set_current("screen")
    win.compress.run()
    _wait(app, lambda: not win.compress.worker.isRunning())
    assert win.compress.result_path.exists() and win.compress.results.isVisible()

    win.go("redact")
    win.redact.picker.open(tmp_path / "rent-agreement.pdf")
    win.redact.find_patterns()
    assert len(win.redact.marks) >= 8
    win.redact.searchable.setChecked(False)
    win.redact.apply()
    _wait(app, lambda: not win.redact.worker.isRunning())
    assert "Verified" in win.redact.verdict.text()
    assert "ABCPS1234K" not in "".join(extract_text(win.redact.result_path))

    win.go("sign")
    win.sign.picker.open(tmp_path / "admission-form.pdf")
    assert win.sign.fields.rowCount() == 5
    win.sign.fields.item(0, 2).setText("Aarav Verma")
    win.sign.kind.set_current("type", emit=True)
    win.sign.typed.setText("Aarav Verma")
    win.sign._start_place()
    win.sign._placed(0, (300, 100, 480, 150))
    win.sign.save()
    _wait(app, lambda: not win.sign.worker.isRunning())
    from pdfsmith.core.sign import form_fields

    assert {f.name: f.value for f in form_fields(win.sign.result_path)}["full_name"] == "Aarav Verma"
    assert "Signature" not in "".join(extract_text(win.sign.result_path)[1:])

    win.go("protect")
    win.protect.picker.open(tmp_path / "rent-agreement.pdf")
    win.protect.mode.set_current("sanitize", emit=True)
    win.protect.run()
    _wait(app, lambda: not win.protect.worker.isRunning())
    assert win.protect.result_path.exists()

    for key in ("ocr", "settings", "organize"):
        win.go(key)
        app.processEvents()
    for mode in ("dark", "light"):
        tm.set_mode(mode)
        app.processEvents()
    win.close()
