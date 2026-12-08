"""Create the sample PDFs in samples/ (all content is fictional).

    python tools/make_samples.py [samples]

* rent-agreement.pdf  - 2 text pages with a PAN, an Aadhaar number (valid checksum, not a real person), phone and
                        email: try Redact -> presets.
* scanned-letter.pdf  - a 2-page "scan" (300 dpi images with paper grain, no text layer): try OCR and Compress.
* admission-form.pdf  - a fillable AcroForm (text fields and a checkbox): try Sign & Fill.
"""
from __future__ import annotations

import io
import sys
from pathlib import Path

import numpy as np
import pikepdf
from PIL import Image, ImageDraw, ImageFilter, ImageFont


SCAN_PAGES = [
    ["Sunrise Public School", "", "Ref: SPS/ADM/2026/118          Date: 2 December 2026", "",
     "To whom it may concern,", "",
     "This is to certify that Aarav Verma, son of Mr. Rohit Verma,", "was a student of this school from April 2015 to March 2026", "and passed the Class XII examination with 91.4 percent.", "",
     "His conduct during this period was very good.", "We wish him success in his future studies.", "",
     "Principal", "Sunrise Public School, Pune"],
    ["Fee receipt", "", "Receipt no. 77219          Date: 15 April 2026", "",
     "Received from Rohit Verma the sum of Rs 48,500", "towards tuition fees for the year 2026-27.", "",
     "Mode of payment: UPI", "Transaction ID: 6123 4567 8901", "", "Accounts Office"],
]


def _esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _font(pdf, bold=False):
    return pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1,
                                                BaseFont=pikepdf.Name("/Helvetica-Bold" if bold else "/Helvetica"),
                                                Encoding=pikepdf.Name.WinAnsiEncoding))


def text_page(pdf, title: str, paras: list[str], fonts) -> pikepdf.Page:
    import textwrap

    ops = [f"BT /F2 18 Tf 72 770 Td ({_esc(title)}) Tj ET", "0.8 G 72 758 m 523 758 l S"]
    y = 730
    for para in paras:
        lines = textwrap.wrap(para, 88) or [""]
        for ln in lines:
            ops.append(f"BT /F1 11 Tf 72 {y} Td ({_esc(ln)}) Tj ET")
            y -= 15
        y -= 8
    return pikepdf.Page(pikepdf.Dictionary(
        Type=pikepdf.Name.Page, MediaBox=[0, 0, 595.28, 841.89],
        Resources=pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=fonts[0], F2=fonts[1])),
        Contents=pikepdf.Stream(pdf, "\n".join(ops).encode("cp1252"))))


def rent_agreement(out: Path) -> None:
    pdf = pikepdf.new()
    fonts = (_font(pdf), _font(pdf, True))
    pdf.pages.append(text_page(pdf, "Residential Rental Agreement", [
        "This agreement is made on 1 December 2026 at Bengaluru between Mr. Suresh Menon (the Owner) and "
        "Ms. Priya Sharma (the Tenant) for the flat at 14, Lakeview Residency, HSR Layout, Bengaluru 560102.",
        "Tenant details: PAN ABCPS1234K, Aadhaar 2345 6789 0124, mobile +91 98450 12345, email "
        "priya.sharma@example.com.",
        "Owner details: PAN AAKPM4321Q, mobile 9845067890, bank account 50100123456789 with IFSC HDFC0001234.",
        "1. Term. The tenancy is for eleven months starting 1 January 2027 and may be renewed by mutual consent.",
        "2. Rent. The monthly rent is Rs 28,000, payable on or before the 5th of every month by bank transfer.",
        "3. Security deposit. The Tenant has paid a refundable deposit of Rs 1,40,000 (five months' rent), to be "
        "returned within 30 days of vacating, after deducting unpaid dues and the cost of repairing damage "
        "beyond normal wear and tear.",
        "4. Lock-in. Neither party may end the agreement during the first six months, except for breach.",
    ], fonts))
    pdf.pages.append(text_page(pdf, "Rental Agreement (continued)", [
        "5. Notice. After the lock-in period either party may end the agreement with two months' written notice.",
        "6. Maintenance. Society maintenance of Rs 3,500 per month is included in the rent. Electricity and "
        "water are paid by the Tenant as per actual use.",
        "7. Repairs. Minor repairs up to Rs 2,000 are the Tenant's responsibility; structural repairs are the "
        "Owner's.",
        "For questions contact the Owner at suresh.menon@example.org or 080 4123 4567.",
        "Signed: ______________________ (Owner)          ______________________ (Tenant)",
    ], fonts))
    pdf.docinfo["/Author"] = "Suresh Menon"
    pdf.docinfo["/Title"] = "Rental agreement - Priya Sharma"
    pdf.save(str(out))


def scanned_letter(out: Path, dpi: int = 300) -> None:
    rng = np.random.default_rng(4)
    w, h = int(8.27 * dpi), int(11.69 * dpi)
    def load(names, size):
        for n in names:
            try:
                return ImageFont.truetype(n, size)
            except OSError:
                continue
        return ImageFont.load_default(size=size)

    font = load(("DejaVuSerif.ttf", "georgia.ttf", "times.ttf"), int(dpi * 0.16))
    big = load(("DejaVuSerif-Bold.ttf", "georgiab.ttf", "timesbd.ttf"), int(dpi * 0.22))
    pages = SCAN_PAGES
    imgs = []
    for lines in pages:
        base = rng.normal(242, 6, (h // 4, w // 4)).clip(0, 255).astype(np.uint8)
        paper = Image.fromarray(base).resize((w, h), Image.BILINEAR).convert("RGB")
        tint = Image.new("RGB", (w, h), (250, 244, 228))
        paper = Image.blend(paper, tint, 0.35)
        d = ImageDraw.Draw(paper)
        y = int(dpi * 0.9)
        for i, ln in enumerate(lines):
            d.text((int(dpi * 0.9), y), ln, fill=(25, 25, 35), font=big if i == 0 else font)
            y += int(dpi * (0.42 if i == 0 else 0.3))
        paper = paper.rotate(0.4, fillcolor=(240, 236, 225)).filter(ImageFilter.GaussianBlur(0.6))
        imgs.append(paper)
    pdf = pikepdf.new()
    for img in imgs:
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=92)
        x = pikepdf.Stream(pdf, buf.getvalue())
        x.Type, x.Subtype, x.Width, x.Height = pikepdf.Name.XObject, pikepdf.Name.Image, img.width, img.height
        x.ColorSpace, x.BitsPerComponent, x.Filter = pikepdf.Name.DeviceRGB, 8, pikepdf.Name.DCTDecode
        pdf.pages.append(pikepdf.Page(pikepdf.Dictionary(
            Type=pikepdf.Name.Page, MediaBox=[0, 0, 595.28, 841.89],
            Resources=pikepdf.Dictionary(XObject=pikepdf.Dictionary(Im0=x)),
            Contents=pikepdf.Stream(pdf, b"q 595.28 0 0 841.89 0 0 cm /Im0 Do Q"))))
    pdf.save(str(out))


def admission_form(out: Path) -> None:
    pdf = pikepdf.new()
    fonts = (_font(pdf), _font(pdf, True))
    page = text_page(pdf, "Hostel Admission Form 2027", [
        "Please fill in all fields. Fields can be typed in PDFSmith (Sign & Fill) or any PDF reader.",
        "", "Full name", "", "Roll number", "", "Email", "", "Course", "", "",
        "I agree to follow the hostel rules.", "", "Signature of student"], fonts)
    pdf.pages.append(page)
    page = pdf.pages[0]
    helv = fonts[0]
    acro_fields = []

    def text_field(name, rect):
        f = pdf.make_indirect(pikepdf.Dictionary(
            Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Widget, FT=pikepdf.Name.Tx, T=pikepdf.String(name),
            Rect=rect, F=4, DA=pikepdf.String("/Helv 11 Tf 0 g"), MK=pikepdf.Dictionary(BC=[0.6, 0.6, 0.6]),
            P=page.obj, V=pikepdf.String("")))
        acro_fields.append(f)

    for name, y in (("full_name", 680), ("roll_number", 634), ("email", 588), ("course", 542)):
        text_field(name, [200, y - 4, 500, y + 16])
    on = pikepdf.Stream(pdf, b"q 0 0 0 rg BT /ZaDb 12 Tf 2 3 Td (4) Tj ET Q")
    on.Type, on.Subtype, on.BBox = pikepdf.Name.XObject, pikepdf.Name.Form, [0, 0, 16, 16]
    on.Resources = pikepdf.Dictionary(Font=pikepdf.Dictionary(ZaDb=pikepdf.Dictionary(
        Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1, BaseFont=pikepdf.Name.ZapfDingbats)))
    off = pikepdf.Stream(pdf, b"")
    off.Type, off.Subtype, off.BBox = pikepdf.Name.XObject, pikepdf.Name.Form, [0, 0, 16, 16]
    cb = pdf.make_indirect(pikepdf.Dictionary(
        Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Widget, FT=pikepdf.Name.Btn, T=pikepdf.String("agree_rules"),
        Rect=[300, 476, 316, 492], F=4, V=pikepdf.Name.Off, AS=pikepdf.Name.Off, P=page.obj,
        MK=pikepdf.Dictionary(BC=[0.6, 0.6, 0.6]),
        AP=pikepdf.Dictionary(N=pikepdf.Dictionary(Yes=on, Off=off))))
    acro_fields.append(cb)
    page.obj.Annots = pdf.make_indirect(pikepdf.Array(acro_fields))
    pdf.Root.AcroForm = pdf.make_indirect(pikepdf.Dictionary(
        Fields=pikepdf.Array(acro_fields), NeedAppearances=True, DA=pikepdf.String("/Helv 11 Tf 0 g"),
        DR=pikepdf.Dictionary(Font=pikepdf.Dictionary(Helv=helv))))
    pdf.save(str(out))


def main() -> int:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "samples")
    out.mkdir(parents=True, exist_ok=True)
    rent_agreement(out / "rent-agreement.pdf")
    scanned_letter(out / "scanned-letter.pdf")
    admission_form(out / "admission-form.pdf")
    for p in sorted(out.glob("*.pdf")):
        print(f"{p.name}: {p.stat().st_size / 1024:.0f} KB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
