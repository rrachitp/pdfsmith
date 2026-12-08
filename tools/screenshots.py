"""Render the README screenshots off-screen.

    python tools/make_samples.py samples
    python tools/screenshots.py docs/screenshots
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def main() -> int:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "docs/screenshots")
    out.mkdir(parents=True, exist_ok=True)
    from pdfsmith.config import Settings
    from pdfsmith.core.engine import Engine
    from pdfsmith.ui.app import MainWindow
    from pdfsmith.ui.kit.shell import create_app

    work = Path(tempfile.mkdtemp(prefix="pdfsmith-shots-"))
    for f in ("rent-agreement.pdf", "scanned-letter.pdf", "admission-form.pdf"):
        shutil.copy(ROOT / "samples" / f, work / f)
    app, tm = create_app("rrachitp", "PDFSmithShots")
    win = MainWindow(Engine(Settings(), work / "home"))
    win.resize(1440, 900)
    win.show()

    def settle(n=40):
        for _ in range(n):
            app.processEvents()
            time.sleep(0.01)

    def wait(w):
        while w is not None and w.isRunning():
            settle(5)
        settle()

    def shot(name, mode, accent="#DC2626"):
        tm.set_accent(accent)
        tm.set_mode(mode)
        settle()
        win.grab().save(str(out / f"{name}.png"))
        print("saved", out / f"{name}.png")

    win.go("organize")
    win.organize.add_files([str(work / "scanned-letter.pdf"), str(work / "rent-agreement.pdf"),
                            str(work / "admission-form.pdf")])
    win.organize.grid.item(1).setSelected(True)
    win.organize.rotate(90)
    win.organize.grid.item(1).setSelected(False)
    shot("organize", "light")

    win.go("redact")
    win.redact.picker.open(work / "rent-agreement.pdf")
    win.redact.find_patterns()
    win.redact.query.setText("Priya Sharma")
    win.redact.search()
    settle(420)  # let the toasts fade
    shot("redact", "dark")

    win.go("sign")
    win.sign.picker.open(work / "admission-form.pdf")
    for i, v in enumerate(["Aarav Verma", "22BCE1042", "aarav.verma@example.com", "B.Tech Computer Science", "Yes"]):
        win.sign.fields.item(i, 2).setText(v)
    win.sign.kind.set_current("type", emit=True)
    win.sign.typed.setText("Aarav Verma")
    win.sign._start_place()
    win.sign._placed(0, (300, 408, 470, 452))
    settle(60)
    shot("sign", "light", "#2563EB")

    win.go("compress")
    win.compress.picker.open(work / "scanned-letter.pdf")
    win.compress.run()
    wait(win.compress.worker)
    shot("compress", "dark", "#0D9488")
    win.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
