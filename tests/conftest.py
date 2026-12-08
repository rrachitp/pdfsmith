import os
import sys
from pathlib import Path

import pikepdf
import pytest
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

AADHAAR = "2345 6789 0124"   # passes the Verhoeff check (fictional)
PAN = "ABCPE1234F"


def _esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def text_pdf(path: Path, pages: list[list[str]], size=(595, 842)) -> Path:
    """A real text PDF (Helvetica) with one list of lines per page."""
    pdf = pikepdf.new()
    font = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1,
                                                BaseFont=pikepdf.Name.Helvetica, Encoding=pikepdf.Name.WinAnsiEncoding))
    for lines in pages:
        ops = ["BT /F1 12 Tf 72 770 Td 16 TL"] + [f"({_esc(ln)}) Tj T*" for ln in lines] + ["ET"]
        page = pikepdf.Dictionary(Type=pikepdf.Name.Page, MediaBox=[0, 0, *size],
                                  Resources=pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=font)),
                                  Contents=pikepdf.Stream(pdf, "\n".join(ops).encode("cp1252")))
        pdf.pages.append(pikepdf.Page(page))
    pdf.docinfo["/Author"] = "Secret Author"
    pdf.docinfo["/Title"] = "Test document"
    pdf.save(str(path))
    return path


def scan_image(lines: list[str], size=(1654, 2339)) -> Image.Image:
    """A white 'scanned' A4 page at 200 dpi with black text."""
    img = Image.new("RGB", size, "white")
    d = ImageDraw.Draw(img)
    font = _font(44)
    for i, ln in enumerate(lines):
        d.text((150, 200 + i * 90), ln, fill="black", font=font)
    return img


def _font(size: int):
    for name in ("DejaVuSans.ttf", "arial.ttf", "Arial.ttf", "/System/Library/Fonts/Supplemental/Arial.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)  # Pillow >= 10.1 ships a scalable default font


@pytest.fixture()
def tpdf(tmp_path):
    return text_pdf(tmp_path / "doc.pdf", [
        ["Rental agreement between Ravi Kumar and Asha Rao.", f"Tenant PAN: {PAN}",
         f"Aadhaar: {AADHAAR}", "Phone: +91 98765 43210", "Email: ravi.kumar@example.com"],
        ["Page two has no secrets.", "Rent is Rs 25,000 per month."],
        ["Page three.", "Contact asha@example.org for keys."],
    ])
