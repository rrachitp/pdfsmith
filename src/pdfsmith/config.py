"""Settings and the app data folder."""
from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, fields
from pathlib import Path


def app_home() -> Path:
    """%APPDATA%\\PDFSmith on Windows, ~/.pdfsmith elsewhere (override: PDFSMITH_HOME)."""
    if os.environ.get("PDFSMITH_HOME"):
        p = Path(os.environ["PDFSMITH_HOME"])
    elif sys.platform == "win32" and os.environ.get("APPDATA"):
        p = Path(os.environ["APPDATA"]) / "PDFSmith"
    else:
        p = Path.home() / ".pdfsmith"
    p.mkdir(parents=True, exist_ok=True)
    return p


def resource_dir() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parents[2]


@dataclass
class Settings:
    compress_preset: str = "ebook"
    ocr_dpi: int = 300
    ocr_force: bool = False
    redact_dpi: int = 200
    redact_searchable: bool = True
    redact_scrub_metadata: bool = True
    open_after_save: bool = False
    output_folder: str = ""          # "" = next to the input file
    signer_name: str = ""
    certificate: str = ""            # path to the last used .pfx
    recent: list[str] | None = None

    @classmethod
    def load(cls, path: Path) -> Settings:
        if path.exists():
            try:
                d = json.loads(path.read_text(encoding="utf-8"))
                names = {f.name for f in fields(cls)}
                return cls(**{k: v for k, v in d.items() if k in names})
            except (ValueError, TypeError):
                pass
        return cls()

    def save(self, path: Path) -> None:
        path.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")


def output_path(src: Path | str, suffix: str, folder: str = "") -> Path:
    """'report.pdf' + '_compressed' -> 'report_compressed.pdf' (numbered if it exists). Never overwrites input."""
    src = Path(src)
    base = Path(folder) if folder else src.parent
    p = base / f"{src.stem}{suffix}.pdf"
    i = 2
    while p.exists():
        p = base / f"{src.stem}{suffix} ({i}).pdf"
        i += 1
    return p
