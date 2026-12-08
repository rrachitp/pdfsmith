"""PDFSmith desktop application."""
from __future__ import annotations

import sys
from pathlib import Path

from ..core.engine import Engine
from .kit.shell import AppShell, create_app
from .pages.organize_page import OrganizePage
from .pages.redact_page import RedactPage
from .pages.settings_page import SettingsPage
from .pages.sign_page import SignPage
from .pages.tools_pages import CompressPage, OcrPage, ProtectPage


class MainWindow(AppShell):
    def __init__(self, engine: Engine):
        super().__init__("PDFSmith - private PDF toolkit", "PDF\nSmith", "P")
        self.engine = engine
        self.organize = OrganizePage(engine, self)
        self.compress = CompressPage(engine, self)
        self.ocr = OcrPage(engine, self)
        self.redact = RedactPage(engine, self)
        self.sign = SignPage(engine, self)
        self.protect = ProtectPage(engine, self)
        self.settings_page = SettingsPage(engine, self)
        self.add_page("organize", "grid", "Organize", self.organize)
        self.add_page("compress", "compress", "Compress", self.compress)
        self.add_page("ocr", "scan", "OCR", self.ocr)
        self.add_page("redact", "redact", "Redact", self.redact)
        self.add_page("sign", "signature", "Sign & Fill", self.sign)
        self.add_page("protect", "lock", "Protect", self.protect)
        self.add_page("settings", "settings", "Settings", self.settings_page, bottom=True)


def main() -> int:
    app, _ = create_app("rrachitp", "PDFSmith")
    win = MainWindow(Engine())
    win.show()
    if len(sys.argv) > 1 and sys.argv[1].lower().endswith(".pdf"):  # "Open with PDFSmith"
        win.go("compress")
        win.compress.picker.open(Path(sys.argv[1]))
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
